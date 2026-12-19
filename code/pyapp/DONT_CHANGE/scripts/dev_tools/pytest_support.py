"""Project pytest detection and temporary runners for app tests and type checks."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path
from typing import List, Optional, Sequence

from pyapp.DONT_CHANGE import pyapp_settings as paths

# pytest's configuration files in the order pytest looks for them, each with the section that
# makes it one ("": the file alone is enough).
PYTEST_CONFIG_FILES = (
    ("pytest.ini", ""),
    (".pytest.ini", ""),
    ("pyproject.toml", "[tool.pytest]"),
    ("tox.ini", "[pytest]"),
    ("setup.cfg", "[tool:pytest]"),
)


def pytest_config(folder: Optional[Path] = None) -> Optional[Path]:
    """The project's own pytest configuration file, in the project or else the code folder; None if it has none."""
    project = folder or Path(paths.PYTHON_SCRIPTS_DIR).parent
    candidates = [
        (parent / name, section) for parent in (project, project / "code") for name, section in PYTEST_CONFIG_FILES
    ]
    for path, section in candidates:
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if path.name == "pyproject.toml":
            if re.search(r"(?m)^[ \t]*\[[ \t]*tool[ \t]*\.[ \t]*pytest[ \t]*(?:\.[^]\n]+)?\][ \t]*(?:#.*)?$", text):
                return path
        elif not section or any(line.strip().startswith(section) for line in text.splitlines()):
            return path
    return None


def has_pytest(python: str) -> bool:
    # The app's own interpreter, asked whether pytest is installed in its environment.
    return subprocess.run([python, "-c", "import pytest"], capture_output=True, check=False).returncode == 0  # noqa: S603


def pytest_for_this_run(uv: str, python: str, packages: Sequence[str] = ("pytest",)) -> List[str]:
    """A command prefix that runs the app's Python with pytest added by uv for this run only.

    uv layers a temporary environment with the packages over the app's; the app's stays unchanged.
    """
    added = [part for package in packages for part in ("--with", package)]
    return [uv, "run", "--no-project", "--python", python, *added, "python"]


def pytest_requirement(python: str) -> str:
    """The app's own pytest version as a requirement ("pytest==8.4.2"), or "pytest" if it has none."""
    code = "from importlib.metadata import version; print(version('pytest'))"
    result = subprocess.run([python, "-c", code], capture_output=True, text=True, check=False)  # noqa: S603
    version = result.stdout.strip()
    return f"pytest=={version}" if result.returncode == 0 and version else "pytest"
