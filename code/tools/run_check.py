"""Run a git-hook check with the Python environment that runs Camaconda.

Git hooks don't see an activated environment: started from an editor, ``python`` on
PATH can be another installation without the app's packages. This uses the Python
that installed the hooks (``install_hooks.py``) instead.

    run_check.py pyrefly check ...    pyrefly, querying that Python for packages
    run_check.py pytest ...           ``<that python> -m pytest ...``
"""

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__)
        return 2
    python = project_python()
    tool, *args = argv
    if tool == "pyrefly":
        command = [_pyrefly(python), *args, "--python-interpreter-path", python]
    else:
        command = [python, "-m", tool, *args]
    return subprocess.run(command, check=False).returncode


def project_python() -> str:
    """``CAMACONDA_PYTHON``, else the Python the git hooks were installed with."""
    if override := os.environ.get("CAMACONDA_PYTHON"):
        return override
    hook = _repository_root() / ".git" / "hooks" / "pre-commit"
    try:
        text = hook.read_text(encoding="utf-8")
    except OSError:
        text = ""
    match = re.search(r"^INSTALL_PYTHON='?(.+?)'?$", text, re.MULTILINE)
    if match and Path(match.group(1)).exists():
        return match.group(1)
    return sys.executable


# --- Private helpers ---


def _repository_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _pyrefly(python: str) -> str:
    """pyrefly next to ``python`` (installed with ``.[dev]``), else the one on PATH."""
    scripts = Path(python).parent
    for name in ("pyrefly.exe", "pyrefly"):
        if (scripts / name).exists():
            return str(scripts / name)
    found = shutil.which("pyrefly")
    if found is None:
        raise SystemExit("pyrefly is missing: pip install -e .[dev]")
    return found


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
