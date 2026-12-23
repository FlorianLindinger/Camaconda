"""The app checks of a submitted snapshot: when they run on main, and what makes them fail."""

from __future__ import annotations

import io
import shutil
import subprocess
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from typing import List, Sequence, Tuple
from unittest import mock

from snapshot_fixture import SnapshotCase, snapshots


@unittest.skipUnless(shutil.which("git"), "Git required")
class AppGateTests(SnapshotCase):
    def test_optional_app_gate_on_main_uses_staged_code_and_app_configuration(self):
        self.prepare()
        self.git("checkout", "-q", "-B", "main")
        self.copy_app_checker()
        self.write("code/main.py", "import os\n\nvalue: str = 123\n")
        self.git("add", ".")
        self.write("code/main.py", 'value: str = "unstaged fix"\n')

        self.assertEqual(snapshots.commit_checks(self.root), 0)
        self.git("config", "--local", "pyapp.checkAppOnMain", "true")
        with mock.patch("sys.stderr", io.StringIO()) as output:
            self.assertEqual(snapshots.commit_checks(self.root), 1)
            self.assertIn("Commit blocked on main", output.getvalue())
            self.assertIn("F401", output.getvalue())
            self.assertIn("bad-assignment", output.getvalue())
        self.assertEqual((self.root / "code/main.py").read_text(encoding="utf-8"), 'value: str = "unstaged fix"\n')

        self.git("config", "--local", "pyapp.appCheckTiming", "pre-push")
        self.assertEqual(snapshots.commit_checks(self.root), 0)
        self.git("config", "--local", "pyapp.appCheckTiming", "both")
        self.git("config", "--local", "pyapp.checkAppRuff", "false")
        with mock.patch("sys.stderr", io.StringIO()) as output:
            self.assertEqual(snapshots.commit_checks(self.root), 1)
            self.assertIn("bad-assignment", output.getvalue())
            self.assertNotIn("F401", output.getvalue())
        self.git("config", "--local", "pyapp.checkAppRuff", "true")
        self.git("config", "--local", "pyapp.appPyreflyPreset", "off")
        with mock.patch("sys.stderr", io.StringIO()) as output:
            self.assertEqual(snapshots.commit_checks(self.root), 1)
            self.assertIn("F401", output.getvalue())
            self.assertNotIn("bad-assignment", output.getvalue())
        self.git("config", "--local", "pyapp.appPyreflyPreset", "project")

        self.git("symbolic-ref", "HEAD", "refs/heads/dev")
        self.git("update-ref", "refs/heads/dev", "refs/heads/main")
        self.assertEqual(snapshots.commit_checks(self.root), 0)
        self.git("symbolic-ref", "HEAD", "refs/heads/main")
        self.write("code/main.py", 'value: str = "good"\n')
        self.write("code/ignored.py", "value: str = 123\n")
        self.write("pyrefly.toml", 'project-includes = ["code/main.py"]\n')
        self.git("add", ".")
        self.write("pyrefly.toml", 'project-includes = ["code/**/*.py"]\n')
        self.assertEqual(snapshots.commit_checks(self.root), 0)

    def test_app_checks_report_warnings_and_fail_only_on_errors_by_default(self):
        self.prepare()
        self.copy_app_checker()
        self.write("code/main.py", "value: str = 123\n")
        self.write("pyrefly.toml", 'project-includes = ["code/main.py"]\n[errors]\nbad-assignment = "warn"\n')
        checker = self.root / "code/pyapp/DONT_CHANGE/pyapp_tools/src/check_app.py"

        def check(*options: str) -> subprocess.CompletedProcess[str]:
            return subprocess.run(  # noqa: S603
                [sys.executable, "-B", str(checker), sys.executable, "False", "project", *options],
                cwd=self.root,
                capture_output=True,
                text=True,
                check=False,
            )

        cases: List[Tuple[Sequence[str], int]] = [
            (["--working"], 0),
            (["--working", "--fail-on-warnings"], 1),
            (["--working", "--allow-warnings"], 0),
            (["--ci"], 0),
            (["--app-hook"], 0),
            ((), 0),
            (["--pushing"], 0),
        ]
        with ThreadPoolExecutor(4) as pool:  # they only read, and each takes a second or two
            started = [pool.submit(check, *options) for options, _ in cases]
            results = [job.result() for job in started]
        for (options, expected), result in zip(cases, results):
            with self.subTest(options=options):
                self.assertEqual(result.returncode, expected, result.stderr)
                self.assertIn("WARN", result.stdout + result.stderr)
                self.assertIn("bad-assignment", result.stdout + result.stderr)

        self.write("code/main.py", "value: str = 'ok'\n")
        clean = check("--app-hook")
        self.assertEqual(clean.returncode, 0, clean.stderr)
        self.assertEqual(clean.stdout + clean.stderr, "")

        self.write("code/main.py", "value: str = 123\nother = undefined_name\n")
        for mode in ("--working", "--ci", "--app-hook"):
            with self.subTest(mode=mode):
                result = check(mode)
                self.assertEqual(result.returncode, 1)
                self.assertIn("WARN", result.stderr)
                self.assertIn("ERROR", result.stderr)


if __name__ == "__main__":
    unittest.main()
