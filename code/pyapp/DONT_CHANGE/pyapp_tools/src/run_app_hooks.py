"""The launcher's checks in the app's Git hooks: git_hooks in developer_settings.py chooses them.

    pre-commit  "leaks"  secrets and personal data in the staged changes (check_git_leaks.py)
                "ruff"   Ruff lint and format check of the staged app files (check_staged_ruff.py --app)
                "pyrefly" Pyrefly errors in the app's files, with the app's environment and the project's
                         pyrefly-baseline.json if there is one (check_app.py --app-hook; working files)
    pre-push    "tests"  the app's tests, like the dev tool run-tests (working files)

DONT_CHANGE/data/git_hooks/run_hook.sh runs this; Setup points Git there (scripts/github/app_hooks.py).

Usage: run_app_hooks.py pre-commit|pre-push   (exit code 1: a check failed)
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import List, Sequence

import _ui
from _paths import CODE_DIR, DONT_CHANGE_DIR, VENV_PYTHON

sys.path.insert(0, str(CODE_DIR))

SOURCE = Path(__file__).resolve().parent
DEFAULT = ("leaks",)  # when developer_settings.py cannot be read: never skip the leak check


def wanted_checks() -> Sequence[str]:
    """git_hooks from developer_settings.py."""
    try:
        from pyapp.DONT_CHANGE.scripts.config import settings

        value = getattr(settings(), "git_hooks", DEFAULT)
        return [name for name in value if isinstance(name, str)] if isinstance(value, (list, tuple)) else DEFAULT
    except Exception as error:  # a broken settings file must not let a secret through
        _ui.warn(f"git_hooks not read from developer_settings.py ({error}); running the leak check only.")
        return DEFAULT


def commands(hook: str, wanted: Sequence[str]) -> List[List[str]]:
    """The commands of one hook, in order."""
    python = [sys.executable, "-B"]
    result: List[List[str]] = []
    if hook == "pre-commit":
        if "leaks" in wanted:
            result.append([*python, str(SOURCE / "check_git_leaks.py"), "--committing"])
        if "ruff" in wanted:
            result.append([*python, str(SOURCE / "check_staged_ruff.py"), "--app"])
        if "pyrefly" in wanted:
            # Warnings show in the editor; only errors block a commit.
            checker = [str(SOURCE / "check_app.py"), str(VENV_PYTHON), "False", "project", "--allow-warnings"]
            result.append([*python, *checker, "--app-hook"])
    elif hook == "pre-push" and "tests" in wanted:
        result.append(["cmd", "/d", "/c", str(DONT_CHANGE_DIR / "B" / "run.bat"), "dev", "run-tests"])
    return result


def launcher_uv() -> str:
    """The uv the launcher last used (tmp/runtime.cmd); "" if unknown."""
    try:
        lines = (DONT_CHANGE_DIR / "tmp" / "runtime.cmd").read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return ""
    for line in lines:
        if line.startswith('set "PYAPP_UV=') and line.rstrip().endswith('"'):
            path = line.rstrip()[len('set "PYAPP_UV=') : -1]
            return path if Path(path).is_file() else ""
    return ""


def main(arguments: Sequence[str]) -> int:
    if len(arguments) != 1 or arguments[0] not in ("pre-commit", "pre-push"):
        _ui.error("Usage: run_app_hooks.py pre-commit|pre-push")
        return 2
    hook = arguments[0]
    action = "Commit" if hook == "pre-commit" else "Push"
    environment = {**os.environ, "PYAPP_ENTRYPOINT_NO_PAUSE": "1"}
    # Hooks start outside the launcher: the uv it found lets the checkers fetch Ruff and Pyrefly.
    uv = environment.get("PYAPP_UV") or launcher_uv()
    if uv:
        environment["PYAPP_UV"] = uv
    for command in commands(hook, wanted_checks()):
        # Fixed launcher tools; no input, so a tool that would ask a question cancels instead.
        code = subprocess.run(command, stdin=subprocess.DEVNULL, env=environment, check=False).returncode  # noqa: S603
        if code:
            option = "git commit --no-verify" if hook == "pre-commit" else "git push --no-verify"
            print(
                f"{action} blocked by the app's Git hook ({hook}). To skip the hooks once: {option}. "
                "git_hooks in developer_settings.py chooses the checks.",
                file=sys.stderr,
            )
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(_ui.run(lambda: main(sys.argv[1:]), "The app's Git hook could not complete."))
