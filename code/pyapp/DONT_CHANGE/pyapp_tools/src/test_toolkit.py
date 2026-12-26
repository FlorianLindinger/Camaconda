"""Test the optional PySide6 toolkit (DONT_CHANGE/toolkit), and the launcher with PySide6, on two Pythons.

    test_toolkit.bat              Python 3.8 and 3.13, one after the other, and the types
    test_toolkit.bat 3.12         only the tests on this Python

uv supplies PySide6, NumPy, pytest and Pyrefly for the run; no environment is changed. The regression tests need no
packages, so they only check what the toolkit imports (test_files.py). Needs uv, and internet for the first run.

The toolkit's own tests are in its folder, which also works without the launcher. tests/qt has those that need both:
the launcher's saved state with real windows, and the starter app of the toolkit's README.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
from pathlib import Path
from typing import List, Sequence

import _ui
from _paths import DONT_CHANGE_DIR
from verify_launcher import LAUNCHER_PYREFLY_MINIMUM, version_text

TOOLKIT = DONT_CHANGE_DIR / "toolkit"
QT_TESTS = DONT_CHANGE_DIR / "pyapp_tools" / "tests" / "qt"
PYTHONS = ("3.8", "3.13")
TYPES_PYTHON = "3.10"  # as in toolkit/pyrefly.toml
PACKAGES = ("PySide6-Essentials", "numpy", "pytest")
PYREFLY = f"pyrefly>={version_text(LAUNCHER_PYREFLY_MINIMUM)}"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("python", nargs="*", help=f"Python versions (default: {' '.join(PYTHONS)}, and the types)")
    chosen = parser.parse_args().python
    _ui.heading("Toolkit tests")
    uv = os.environ.get("PYAPP_UV") or shutil.which("uv")
    if not uv:
        _ui.error("uv was not found, so the toolkit was not tested.")
        return 1
    tests = ["python", "-B", "-m", "pytest", "-q", "-p", "no:cacheprovider", "--rootdir", "."]
    failed: List[str] = []
    for python in chosen or PYTHONS:
        for name, folder in (
            (f"Toolkit on Python {python}", TOOLKIT),
            (f"Launcher and Qt on Python {python}", QT_TESTS),
        ):
            if not run_step(name, uv, python, PACKAGES, tests, folder):
                failed.append(name)
    for name, folder in () if chosen else (("Types: toolkit", TOOLKIT), ("Types: launcher and Qt", QT_TESTS)):
        if not run_step(name, uv, TYPES_PYTHON, (*PACKAGES, PYREFLY), ["pyrefly", "check"], folder):
            failed.append(name)
    _ui.blank_line()
    if failed:
        _ui.error(f"Failed: {', '.join(failed)}.")
        return 1
    _ui.success("The toolkit passed.")
    return 0


def run_step(name: str, uv: str, python: str, packages: Sequence[str], command: Sequence[str], folder: Path) -> bool:
    """Run ``command`` in ``folder``, on this Python with these packages."""
    _ui.heading(name)
    options = ["--no-project", "--isolated", "--python", python]
    for package in packages:
        options += ["--with", package]
    env = {**os.environ, "QT_QPA_PLATFORM": "offscreen", "PYTHONUTF8": "1"}
    # uv, and tools that it installs for this run.
    done = subprocess.run(  # noqa: S603
        [uv, "run", *options, *command], cwd=folder, env=env, stdin=subprocess.DEVNULL, check=False
    )
    return done.returncode == 0


if __name__ == "__main__":
    raise SystemExit(_ui.run(main))
