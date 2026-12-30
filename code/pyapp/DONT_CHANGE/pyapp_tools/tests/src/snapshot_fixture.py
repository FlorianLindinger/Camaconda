"""A disposable Git repository with the launcher's checkers, for the tests of the submitted snapshots."""

from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from project_location import DONT_CHANGE

with mock.patch.object(sys, "path", [str(DONT_CHANGE / "pyapp_tools/src"), *sys.path]):
    import git_snapshot as snapshots


class SnapshotCase(unittest.TestCase):
    def prepare(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.git("init", "-q")
        self.git("config", "core.autocrlf", "false")
        self.write("value.txt", "committed\n")
        self.write(".gitattributes", "*.txt text eol=crlf\n")
        for name in ("check_git_leaks", "check_staged_ruff", "check_protected"):
            self.write(f"code/pyapp/DONT_CHANGE/pyapp_tools/src/{name}.py", "raise SystemExit(0)\n")
        self.write("code/pyapp/DONT_CHANGE/scripts/settings/settings_defaults.py", "raise SystemExit(0)\n")
        self.write("code/pyapp/DONT_CHANGE/pyapp_tools/src/check_all.py", "raise SystemExit(0)\n")
        self.git("add", ".")
        self.commit()

    def git(self, *args: str, data: bytes = b"") -> bytes:
        # All writes are confined to this disposable fixture.
        result = subprocess.run(  # noqa: S603
            ["git", "-C", str(self.root), "-c", "core.hooksPath=", *args],  # noqa: S607
            input=data,
            capture_output=True,
            check=True,
            env=snapshots.clean_environment(),
        )
        return result.stdout

    def write(self, name: str, text: str) -> None:
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8"))

    def copy_app_checker(self):
        for name in (
            "pyapp_tools/src/check_app.py",
            "pyapp_tools/src/verify_launcher.py",
            "pyapp_tools/src/_paths.py",
            "pyapp_tools/src/_ui.py",
            "pyapp_tools/src/_github_summary.py",
            "pyapp_settings.py",
            "data/developer_settings_default.py",
            "scripts/settings/config.py",
            "scripts/dev_tools/pytest_support.py",
            "scripts/env/uv.py",
            "scripts/diagnostics.py",
            "scripts/entrypoint.py",
            "scripts/errors.py",
            "scripts/standalone/python_request.py",
            "scripts/standalone/file_tools.py",
            "scripts/standalone/user_state.py",
        ):
            self.write(f"code/pyapp/DONT_CHANGE/{name}", (DONT_CHANGE / name).read_text(encoding="utf-8"))
        self.write("code/pyapp/developer_settings.py", "# Optional developer settings use defaults.\n")

    def commit(self) -> str:
        self.git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid", "commit", "-q", "-m", "fixture")
        return self.git("rev-parse", "HEAD").decode().strip()
