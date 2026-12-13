"""Project pytest detection and temporary runners for app tests and type checks."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import List, Optional

from pyapp.DONT_CHANGE import pyapp_settings as paths

# pytest's configuration files in the order pytest looks for them, each with the section that
# makes it one ("": the file alone is enough).
PYTEST_CONFIG_FILES = (
    ("pytest.ini", ""),
    (".pytest.ini", ""),
    ("pyproject.toml", "[tool.pytest"),
    ("tox.ini", "[pytest]"),
    ("setup.cfg", "[tool:pytest]"),
)


def pytest_config(folder: Optional[Path] = None) -> Optional[Path]:
    """The project's own pytest configuration file; None if it has none."""
    for name, section in PYTEST_CONFIG_FILES:
        path = (folder or Path(paths.PYTHON_SCRIPTS_DIR).parent) / name
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if not section or any(line.strip().startswith(section) for line in text.splitlines()):
            return path
    return None


def has_pytest(python: str) -> bool:
    # The app's own interpreter, asked whether pytest is installed in its environment.
    return subprocess.run([python, "-c", "import pytest"], capture_output=True, check=False).returncode == 0  # noqa: S603


def pytest_for_this_run(uv: str, python: str) -> List[str]:
    """A command prefix that runs the app's Python with pytest added by uv for this run only.

    uv layers a temporary environment with pytest over the app's; the app's stays unchanged.
    """
    return [uv, "run", "--no-project", "--python", python, "--with", "pytest", "python"]
