"""Install the Git hooks of .pre-commit-config.yaml (checks before commit and push).

Run once per clone, with the Python that runs Camaconda:

    py -3.12 code/tools/install_hooks.py          (Windows)
    python code/tools/install_hooks.py --run      (also check all files now)

Installs the ``pre-commit`` package into this Python if it is missing (with pip, or
``uv pip`` in environments made by uv), then registers the pre-commit and pre-push hooks.
"""

import argparse
import importlib.util
import shutil
import subprocess
import sys
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--run", action="store_true", help="afterwards check all files once"
    )
    args = parser.parse_args()
    root = _repository_root()
    if root is None:
        print("Not inside a Git repository.")
        return 1
    if not (root / ".pre-commit-config.yaml").exists():
        print(f"No .pre-commit-config.yaml in {root}.")
        return 1
    if importlib.util.find_spec("pre_commit") is None:
        print("Installing pre-commit ...")
        if _call(_pip_install("pre-commit"), root) != 0:
            print("Could not install pre-commit (see above).")
            return 1
    hooks = [sys.executable, "-m", "pre_commit", "install"]
    if _call([*hooks, "-t", "pre-commit", "-t", "pre-push"], root) != 0:
        return 1
    _check_test_python()
    if args.run:
        print("Checking all files (the first run downloads the hook tools) ...")
        return _call([sys.executable, "-m", "pre_commit", "run", "--all-files"], root)
    print("Done. Commits and pushes are now checked; see README, 'Development'.")
    return 0


# --- Private helpers ---


def _repository_root() -> Path | None:
    result = subprocess.run(
        ["git", "rev-parse", "--show-toplevel"],
        capture_output=True,
        text=True,
        cwd=Path(__file__).resolve().parent,
        check=False,
    )
    return Path(result.stdout.strip()) if result.returncode == 0 else None


def _pip_install(package: str) -> list[str]:
    """pip of this Python, or uv for environments without pip (made by uv)."""
    if importlib.util.find_spec("pip") is None and (uv := shutil.which("uv")):
        return [uv, "pip", "install", "--python", sys.executable, package]
    return [sys.executable, "-m", "pip", "install", package]


def _call(command: list[str], root: Path) -> int:
    return subprocess.run(command, cwd=root, check=False).returncode


def _check_test_python() -> None:
    """The type check and push tests use this Python (``run_check.py``): warn if it
    lacks Camaconda's packages or pyrefly."""
    imports = subprocess.run(
        [sys.executable, "-c", "import PySide6, numpy, scipy, cv2"],
        capture_output=True,
        check=False,
    )
    if imports.returncode != 0:
        print(
            "Note: this Python can't import Camaconda's packages, so the type check "
            "and the tests before each push will fail. Run this script with the "
            "Python that runs Camaconda."
        )
    if shutil.which("pyrefly") is None and importlib.util.find_spec("pyrefly") is None:
        print("Note: pyrefly is missing for the type check: pip install -e .[dev]")


if __name__ == "__main__":
    sys.exit(main())
