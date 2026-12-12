"""Slow: the package dev tools with the real uv, PyPI and python.org builds, in a copy of this project.

Runs only with PYAPP_SLOW_TESTS=1 (run_slow.bat sets it). It downloads packages and a second
Python and takes minutes, so the normal runs skip it. The copy holds the files Git would commit
(tracked and new, not ignored ones), in a folder whose path has a space; the project is never touched.
"""

from __future__ import annotations

import ast
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from typing import List, Optional

from project_location import PROJECT_ROOT

SLOW = os.environ.get("PYAPP_SLOW_TESTS") == "1"
STEP_TIMEOUT_SECONDS = 900
# Small pure-Python packages with a known older version, so an upgrade has something to do.
PACKAGE, OLD_LIMIT, OLD_VERSION = "six", "six<1.17", "1.16.0"
OTHER_PACKAGE = "idna"
SECOND_PYTHON = "3.13"


@unittest.skipUnless(
    SLOW and os.name == "nt" and shutil.which("uv") and shutil.which("git"), "slow test: set PYAPP_SLOW_TESTS=1"
)
class RealUvDevToolsTest(unittest.TestCase):
    """add, remove, clear-packages, sync, upgrade and change-python, one after another like a user."""

    def setUp(self):  # pyrefly: ignore[missing-override-decorator]
        folder = tempfile.TemporaryDirectory(prefix="pyapp slow ")
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name) / "project"
        _copy_working_tree(self.root)
        self.settings = self.root / "code" / "pyapp" / "developer_settings.py"
        self.generated = self.root / "code" / "pyapp" / "generated"

    def test_package_and_python_tools(self):
        self.dev("add", OLD_LIMIT)
        self.assertEqual(self.packages(), [OLD_LIMIT])
        self.assertEqual(self.locked(PACKAGE), OLD_VERSION)
        self.assertEqual(self.installed(PACKAGE), OLD_VERSION)

        # Dropping the limit by hand keeps the locked version; sync only makes the environment match.
        self.edit_settings(OLD_LIMIT, PACKAGE)
        self.dev("sync")
        self.assertEqual(self.installed(PACKAGE), OLD_VERSION)
        self.dev("upgrade", PACKAGE)
        upgraded = self.locked(PACKAGE)
        self.assertNotEqual(upgraded, OLD_VERSION)
        self.assertEqual(self.installed(PACKAGE), upgraded)

        self.dev("add", OTHER_PACKAGE)
        self.dev("remove", PACKAGE)
        # uv add records a lower bound (idna>=3.x); the name is what counts.
        self.assertEqual([re.split(r"[<>=!~;\[ ]", entry)[0] for entry in self.packages()], [OTHER_PACKAGE])
        self.assertIsNone(self.locked(PACKAGE))
        self.assertIsNone(self.installed(PACKAGE))
        self.assertIsNotNone(self.installed(OTHER_PACKAGE))

        self.dev("clear-packages", answers="y\n")
        self.assertEqual(self.packages(), [])
        self.assertIsNone(self.installed(OTHER_PACKAGE))

        # 1 in the migration menu: switch, keeping package versions where possible.
        self.dev("change-python", SECOND_PYTHON, answers="1\n")
        python_version_file = (self.generated / ".python-version").read_text(encoding="utf-8").strip()
        self.assertTrue(python_version_file.startswith(SECOND_PYTHON), python_version_file)
        self.assertTrue(self.venv_python_version().startswith(SECOND_PYTHON + "."))

    def dev(self, *arguments: str, answers: str = "") -> str:
        """Run a dev tool in the copy through run.bat, as a user's terminal would; its output."""
        run_bat = self.root / "code" / "pyapp" / "DONT_CHANGE" / "B" / "run.bat"
        # Quoted, so cmd.exe keeps "six<1.17" an argument instead of a redirection.
        quoted = "".join(f' "{argument}"' for argument in arguments)
        command = f'cmd.exe /d /s /c ""{run_bat}" dev{quoted}"'
        # The launcher of this checkout must not leak its own bootstrap variables into the copy's.
        env = {key: value for key, value in os.environ.items() if not key.upper().startswith("PYAPP_")}
        env["PYAPP_ENTRYPOINT_NO_PAUSE"] = "1"
        # A fixed command line built from this test's own arguments.
        completed = subprocess.run(  # noqa: S603
            command,
            cwd=str(self.root),
            env=env,
            input=answers.encode("utf-8"),
            capture_output=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            timeout=STEP_TIMEOUT_SECONDS,
            check=False,
        )
        output = (completed.stdout + completed.stderr).decode("utf-8", "replace")
        self.assertEqual(completed.returncode, 0, f"dev {' '.join(arguments)} failed:\n{output}")
        return output

    def edit_settings(self, old: str, new: str) -> None:
        raw = self.settings.read_bytes()
        self.assertEqual(raw.count(old.encode()), 1)
        self.settings.write_bytes(raw.replace(old.encode(), new.encode()))

    def packages(self) -> List[str]:
        """The requirements in "packages" of the copy's developer_settings.py."""
        tree = ast.parse(self.settings.read_text(encoding="utf-8"))
        value = next(
            node.value
            for node in tree.body
            if isinstance(node, ast.Assign) and any(getattr(t, "id", "") == "packages" for t in node.targets)
        )
        text = ast.literal_eval(value)
        lines = (line.split("#", 1)[0].strip() for line in text.splitlines())
        return [line for line in lines if line]

    def locked(self, name: str) -> Optional[str]:
        lock = (self.generated / "uv.lock").read_text(encoding="utf-8")
        match = re.search(rf'(?m)^\[\[package\]\]\nname = "{re.escape(name)}"\nversion = "([^"]+)"', lock)
        return match.group(1) if match else None

    def installed(self, name: str) -> Optional[str]:
        code = (
            "import importlib.metadata as m, sys\n"
            "try:\n    print(m.version(sys.argv[1]))\n"
            "except m.PackageNotFoundError:\n    print('')\n"
        )
        return self.venv_python(code, name) or None

    def venv_python_version(self) -> str:
        return self.venv_python("import platform; print(platform.python_version())")

    def venv_python(self, code: str, *arguments: str) -> str:
        python = self.generated / ".venv" / "Scripts" / "python.exe"
        # The copy's own environment runs a fixed snippet of this test.
        completed = subprocess.run(  # noqa: S603
            [str(python), "-c", code, *arguments], capture_output=True, text=True, timeout=60, check=True
        )
        return completed.stdout.strip()


# --- Private helpers ---


def _copy_working_tree(target: Path) -> None:
    """Copy what Git would commit (tracked and new files, not ignored ones) into target."""
    # Fixed, read-only Git command in this checkout.
    listed = subprocess.run(  # noqa: S603
        ["git", "-C", str(PROJECT_ROOT), "ls-files", "-z", "--cached", "--others", "--exclude-standard"],  # noqa: S607
        capture_output=True,
        check=True,
    ).stdout.decode("utf-8")
    for name in filter(None, listed.split("\0")):
        source = PROJECT_ROOT / name
        if source.is_file():  # a tracked file deleted in the working tree is left out
            destination = target / name
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(str(source), str(destination))


if __name__ == "__main__":
    unittest.main()
