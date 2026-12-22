"""Paths for the development tools in this folder; the launcher never imports it."""

import shutil
import tempfile
from pathlib import Path

RELEASES_FOLDER = "pyapp_tools/maintain/zip_releases"  # relative to DONT_CHANGE

DONT_CHANGE_DIR = Path(__file__).resolve().parents[2]
CODE_DIR = DONT_CHANGE_DIR.parents[1]
PROJECT_ROOT = CODE_DIR.parent
VENV_PYTHON = CODE_DIR / "pyapp" / "generated" / ".venv" / "Scripts" / "python.exe"
# get_startup_time.py: temporary project copies, outside the project to keep their paths short.
STARTUP_BENCHMARK_WORK_DIR = Path(tempfile.gettempdir()) / "pyapp_startup_benchmark"


def check_temp_dir() -> Path:
    """Prefer system temp unless space is tight and the launcher drive has more room."""
    system = Path(tempfile.gettempdir())
    try:
        minimum = 8 * 1024**3
        if shutil.disk_usage(system).free < minimum <= shutil.disk_usage(DONT_CHANGE_DIR).free:
            local = DONT_CHANGE_DIR / "tmp"
            local.mkdir(exist_ok=True)
            return local
    except OSError:
        pass  # The checkout may be read-only.
    return system
