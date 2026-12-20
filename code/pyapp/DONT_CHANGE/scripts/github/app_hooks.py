"""The app's Git hooks: Setup points the project's Git repository at DONT_CHANGE/data/git_hooks.

git_hooks in developer_settings.py chooses the launcher's checks (pyapp_tools/src/run_app_hooks.py);
an app's own hooks go in code/git_hooks (run after them). Setup sets core.hooksPath in the
repository's local configuration when either is wanted, and removes it again when neither is.

Left alone: a folder that is not a Git repository (a downloaded copy), the template itself and
its forks (their maintainers have their own hooks, see pyapp_tools/src/enable_git_hooks.py), and
a core.hooksPath that something else set (Husky, another tool): Setup then only reports it.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from typing import Callable, Iterable, List, Optional, Tuple

from pyapp.DONT_CHANGE.pyapp_settings import SHORTCUT_OUTPUT_DIR

# Relative to the repository root, so the setting keeps working when the folder moves.
HOOKS_PATH = "code/pyapp/DONT_CHANGE/data/git_hooks"
APP_HOOKS_DIR = "code/git_hooks"
CHOICES = ("leaks", "ruff", "pyrefly", "tests")

# (exit code, output) of `git -C root <arguments>`.
GitRunner = Callable[[List[str]], Tuple[int, str]]


def sync_git_hooks(wanted: Iterable[str], root: str = SHORTCUT_OUTPUT_DIR, git: Optional[GitRunner] = None) -> str:
    """Make core.hooksPath match the setting. Returns what changed, for Setup's output:
    "on", "off", "other:<path>" (set by something else, left alone), "no git" or "" (nothing to do)."""
    project = Path(root)
    if not (project / ".git").is_dir():
        return ""  # not a repository, or a worktree/submodule whose configuration is elsewhere
    from pyapp.DONT_CHANGE.scripts.github.template_workflows import is_template_repository

    if is_template_repository(root):
        return ""
    needed = bool(list(wanted)) or any((project / APP_HOOKS_DIR).glob("pre-*"))
    if git is None:
        executable = shutil.which("git")
        if executable is None:
            return "no git" if needed else ""
        git = _runner(executable, root)
    code, current = git(["config", "--local", "--get", "core.hooksPath"])
    current = current if code == 0 else ""
    if current and current != HOOKS_PATH:
        return f"other:{current}" if needed else ""
    if needed and not current:
        return "on" if git(["config", "--local", "core.hooksPath", HOOKS_PATH])[0] == 0 else ""
    if not needed and current:
        return "off" if git(["config", "--local", "--unset", "core.hooksPath"])[0] == 0 else ""
    return ""


def _runner(executable: str, root: str) -> GitRunner:
    def run(arguments: List[str]) -> Tuple[int, str]:
        # Fixed Git configuration commands in the project's own repository.
        completed = subprocess.run(  # noqa: S603
            [executable, "-C", root, *arguments], capture_output=True, text=True, check=False
        )
        return completed.returncode, completed.stdout.strip()

    return run
