"""Show which launcher lines the regression tests run. For information: no result fails this tool.

uv adds coverage for this run only. Processes the tests start are measured too, except those that run with
-I or another Python, so a low number can also mean "tested from outside".

Usage: coverage_report.bat [groups or files]
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import List

import _ui
from _paths import DONT_CHANGE_DIR

CONFIG = """[run]
parallel = true
patch = subprocess
data_file = {data}
source =
    {source}
[report]
ignore_errors = true
skip_empty = true
"""


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("names", nargs="*", help="test groups or files (default: all)")
    arguments = parser.parse_args()
    uv = os.environ.get("PYAPP_UV") or shutil.which("uv")
    if not uv:
        raise FileNotFoundError("The coverage report needs uv.")
    _ui.heading("Coverage of the launcher tests")
    with tempfile.TemporaryDirectory(prefix="pyapp-coverage-", ignore_cleanup_errors=True) as folder:
        config = Path(folder) / "coverage.ini"
        config.write_text(
            CONFIG.format(data=Path(folder) / "data", source=DONT_CHANGE_DIR / "scripts"), encoding="utf-8"
        )
        # patch = subprocess needs 7.10.
        python = [uv, "run", "--no-project", "--python", sys.executable, "--with", "coverage>=7.10", "python"]

        def coverage(command: str, *options: str) -> int:
            return _run([*python, "-m", "coverage", command, f"--rcfile={config}", *options])

        tests = DONT_CHANGE_DIR / "pyapp_tools" / "tests" / "src" / "run_regressions.py"
        if coverage("run", str(tests), "-q", "-j", "0", *arguments.names):
            _ui.warn("Some tests failed. The numbers below may be too low.")
        if coverage("combine", "-q") or coverage("report", "--sort=cover", "--skip-covered"):
            raise RuntimeError("No coverage was measured.")
    return 0


# --- Private helpers ---


def _run(command: List[str]) -> int:
    return subprocess.run(command, cwd=DONT_CHANGE_DIR, check=False).returncode  # noqa: S603


if __name__ == "__main__":
    raise SystemExit(_ui.run(main))
