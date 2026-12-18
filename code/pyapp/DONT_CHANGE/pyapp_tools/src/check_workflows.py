"""Check the syntax of the GitHub workflow files with actionlint: the template's own and those for apps.

GitHub rejects a broken workflow file only after the push, and the ones for apps (data/workflows) never
run in the template. Needs uv, which downloads actionlint the first time.

Usage: check_workflows.bat
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from typing import List

import _ui
from _paths import DONT_CHANGE_DIR, PROJECT_ROOT

# Fixed, so that a new actionlint cannot fail an unchanged commit. Raise it when GitHub adds syntax it lacks.
ACTIONLINT = "actionlint-py==1.7.12.25"
FOLDERS = (PROJECT_ROOT / ".github" / "workflows", DONT_CHANGE_DIR / "data" / "workflows")


def workflow_files() -> List[Path]:
    return [path for folder in FOLDERS for path in sorted(folder.glob("*.yml"))]


def main() -> int:
    uv = os.environ.get("PYAPP_UV") or shutil.which("uv")
    if not uv:
        raise FileNotFoundError("The workflow check needs uv, which downloads actionlint.")
    files = workflow_files()
    if not files:
        raise RuntimeError("No workflow files found.")
    # shellcheck and pyflakes are used only where they happen to be installed: off, for the same result everywhere.
    command = [uv, "tool", "run", "--from", ACTIONLINT, "actionlint", "-shellcheck=", "-pyflakes=", *map(str, files)]
    if subprocess.run(command, cwd=str(PROJECT_ROOT), check=False).returncode:  # noqa: S603
        _ui.error("A workflow file is invalid. See above.")
        return 1
    _ui.success(f"{len(files)} workflow files are valid.")
    return 0


if __name__ == "__main__":
    raise SystemExit(_ui.run(main))
