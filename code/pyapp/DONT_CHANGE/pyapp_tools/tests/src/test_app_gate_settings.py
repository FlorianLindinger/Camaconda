"""The app checks of a submitted snapshot use its excluded folders, the chosen Pyrefly preset and timing."""

from __future__ import annotations

import io
import shutil
import unittest
from unittest import mock

from snapshot_fixture import SnapshotCase, snapshots


@unittest.skipUnless(shutil.which("git"), "Git required")
class AppGateSettingsTests(SnapshotCase):
    def test_app_pre_push_gate_uses_remote_main_and_the_submitted_tip(self):
        if not shutil.which("ruff"):
            self.skipTest("Ruff required for app push integration check")
        self.prepare()
        self.git("checkout", "-q", "-B", "main")
        self.copy_app_checker()
        self.write("code/main.py", "value = 1\n")
        self.git("add", ".")
        self.commit()
        self.git("checkout", "-q", "-b", "dev")
        self.write("code/main.py", "import os\n")
        self.git("add", "code/main.py")
        dev_tip = self.commit()
        self.git("checkout", "-q", "main")

        self.git("config", "--local", "pyapp.checkAppOnMain", "true")
        self.git("config", "--local", "pyapp.appPyreflyPreset", "off")
        zero = "0" * 40
        to_dev = f"refs/heads/dev {dev_tip} refs/heads/dev {zero}\n"
        to_main = f"refs/heads/dev {dev_tip} refs/heads/main {zero}\n"
        to_tag = f"refs/heads/dev {dev_tip} refs/tags/main {zero}\n"
        with mock.patch("sys.stderr", io.StringIO()):
            self.assertEqual(snapshots.push_checks(to_main, self.root), 0)
            self.git("config", "--local", "pyapp.appCheckTiming", "pre-push")
            self.assertEqual(snapshots.push_checks(to_dev + to_tag, self.root), 0)

        for timing in ("pre-push", "both"):
            with self.subTest(timing=timing), mock.patch("sys.stderr", io.StringIO()) as output:
                self.git("config", "--local", "pyapp.appCheckTiming", timing)
                self.assertEqual(snapshots.push_checks(to_dev + to_main, self.root), 1)
                self.assertIn("Push blocked on main", output.getvalue())
                self.assertIn("F401", output.getvalue())
                self.assertEqual(output.getvalue().count("Checked submitted commit"), 1)

    def test_app_gate_overrides_the_staged_pyrefly_preset(self):
        self.prepare()
        self.git("checkout", "-q", "-B", "main")
        self.copy_app_checker()
        self.write("code/main.py", "def identity(value):\n    return value\n")
        self.write("pyrefly.toml", 'preset = "basic"\nproject-includes = ["code/main.py"]\n')
        self.git("add", ".")
        self.git("config", "--local", "pyapp.checkAppOnMain", "true")
        self.git("config", "--local", "pyapp.checkAppRuff", "false")
        self.assertEqual(snapshots.commit_checks(self.root), 0)
        self.git("config", "--local", "pyapp.appPyreflyPreset", "strict")
        with mock.patch("sys.stderr", io.StringIO()) as output:
            self.assertEqual(snapshots.commit_checks(self.root), 1)
            self.assertIn("Commit blocked on main: app checks failed (Pyrefly)", output.getvalue())

    def test_app_folder_excludes_add_to_pyrefly_config_and_use_staged_settings(self):
        self.prepare()
        self.git("checkout", "-q", "-B", "main")
        self.copy_app_checker()
        self.write("code/main.py", "value = 1\n")
        self.write("code/ignored/nested/bad.py", "import os\n\nvalue: str = 123\n")
        self.write("code/ignored_other.py", "value = 2\n")
        self.write("code/project_excluded.py", "value: str = 123\n")
        self.write(
            "code/pyrefly.toml",
            'project-includes = ["**/*.py"]\nproject-excludes = ["project_excluded.py", "pyapp/DONT_CHANGE/**"]\n',
        )
        setting = "code/pyapp/developer_settings.py"
        self.write(setting, 'app_check_exclude_folders = ["code/ignored"]\n')
        self.git("add", ".")
        self.write(setting, "app_check_exclude_folders = []\n")
        self.git("config", "--local", "pyapp.checkAppOnMain", "true")
        with mock.patch("sys.stderr", io.StringIO()) as output:
            self.assertEqual(snapshots.commit_checks(self.root), 0, output.getvalue())

        self.write("code/ignored_other.py", "import os\n\nvalue: str = 123\n")
        self.git("add", "code/ignored_other.py")
        with mock.patch("sys.stderr", io.StringIO()) as output:
            self.assertEqual(snapshots.commit_checks(self.root), 1)
            diagnostics = output.getvalue()
            self.assertIn("ignored_other.py", diagnostics)
            self.assertIn("F401", diagnostics)
            self.assertIn("bad-assignment", diagnostics)
            self.assertNotIn("bad.py", diagnostics)
            self.assertNotIn("project_excluded.py", diagnostics)


if __name__ == "__main__":
    unittest.main()
