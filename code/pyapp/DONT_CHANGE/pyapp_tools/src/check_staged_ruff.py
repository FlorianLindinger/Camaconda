"""Ruff lint and format check of the staged launcher files, for git_hooks/pre-commit.

With --app: the staged app files instead (code/ without the launcher, generated files and
app_check_exclude_folders), for the app's "ruff" Git hook (run_app_hooks.py).

Checks the staged content (what the commit will contain), not the files on disk, so changes that
are not staged cannot hide or cause a problem. Only Python files in code/pyapp/DONT_CHANGE, with
its own ruff.toml. The hook runs this in a staged checkout, so Ruff configuration and exclusions
also come from the index. Direct invocation uses working configuration. Ruff comes from PATH,
else uvx (see verify_launcher.py); without either, the
commit is not stopped, because a missing tool is not a problem in the code.

Usage: check_staged_ruff.py [--app]   (exit code 1: problems found)
"""

from __future__ import annotations

import re
import subprocess
import sys
from typing import List, Optional, Sequence, Tuple

import _git
import _ui
from _paths import PROJECT_ROOT
from check_git_leaks import redacted_source
from verify_launcher import tool_command

LAUNCHER_PREFIX = "code/pyapp/DONT_CHANGE/"
# App files: code/ without these (as in check_app.py), plus app_check_exclude_folders.
APP_PREFIX = "code/"
APP_EXCLUDED = (
    "code/pyapp/DONT_CHANGE/",
    "code/pyapp/generated/",
    "code/pyapp/compiled/",
    "code/pyapp/compilation/output/",
    "code/pyapp_api.py",
)
# What fixes the files, in the messages.
LAUNCHER_FIX = "code\\pyapp\\DONT_CHANGE\\pyapp_tools\\checks\\single\\verify_launcher.bat --fix"
APP_FIX = "uvx ruff check --fix code && uvx ruff format code"


def git(*arguments: str) -> bytes:
    # Fixed Git commands in the project folder.
    return _git.output(PROJECT_ROOT, *arguments, readable_paths=False)


def staged_python_files(app: bool = False, excluded: Sequence[str] = ()) -> List[str]:
    """Staged launcher (or app) .py files that the commit adds or changes (deleted ones need no check)."""
    names = git("diff", "--cached", "--name-only", "--diff-filter=ACMR", "-z").decode("utf-8").split("\0")
    if not app:
        return [name for name in names if name.startswith(LAUNCHER_PREFIX) and name.endswith(".py")]
    skipped = (*APP_EXCLUDED, *(folder.rstrip("/") + "/" for folder in excluded))
    return [
        name for name in names if name.startswith(APP_PREFIX) and name.endswith(".py") and not name.startswith(skipped)
    ]


def app_excluded_folders() -> List[str]:
    """app_check_exclude_folders from developer_settings.py ([] when it cannot be read)."""
    sys.path.insert(0, str(PROJECT_ROOT / "code"))
    try:
        from pyapp.DONT_CHANGE.scripts.settings.config import app_check_excludes, settings

        return app_check_excludes(getattr(settings(), "app_check_exclude_folders", [])) or []
    except Exception as error:  # a broken settings file must not skip the Ruff check
        _ui.warn(f"app_check_exclude_folders not read ({error}); checking every staged app file.")
        return []


def run_ruff(ruff: List[str], arguments: List[str], name: str, content: bytes) -> Tuple[int, str]:
    """Ruff on content passed as the file `name` (so it finds that file's ruff.toml and exclusions)."""
    # Execute the Ruff command resolved from local PATH or uvx.
    completed = subprocess.run(  # noqa: S603
        [*ruff, *arguments, "--force-exclude", "--stdin-filename", name, "-"],
        cwd=str(PROJECT_ROOT),
        input=content,
        capture_output=True,
        check=False,
    )
    return completed.returncode, (completed.stdout + completed.stderr).decode("utf-8", "replace").strip()


def problems_in(ruff: List[str], name: str, content: bytes) -> List[str]:
    """Readable problems of one staged file ([] if it passes)."""
    found: List[str] = []
    code, output = run_ruff(ruff, ["check", "--no-fix", "--output-format", "concise"], name, content)
    if code:
        source_lines = content.decode("utf-8", "replace").splitlines()
        details: List[str] = []
        for diagnostic in output.splitlines():
            details.append(diagnostic)
            location = re.match(r"^.+:(\d+):\d+: ", _ui.strip_ansi(diagnostic))
            if location and 1 <= int(location.group(1)) <= len(source_lines):
                number = int(location.group(1))
                details.append("    | " + redacted_source(source_lines[number - 1]))
                # Clickable in VS Code's "Show Command Output", where the relative path is only text.
                details.append("    " + _ui.file_link(PROJECT_ROOT / name, number))
        found.append("\n".join(details) or f"{name}: Ruff lint failed (exit code {code})")
    code, output = run_ruff(ruff, ["format", "--check"], name, content)
    if code:
        format_details = "\n".join(redacted_source(line) for line in output.splitlines())
        found.append(
            f"{name}: not formatted\n    {_ui.file_link(PROJECT_ROOT / name)}"
            + ("\n" + format_details if format_details else "")
            if code == 1
            else output or f"{name}: Ruff format could not complete (exit code {code})"
        )
    return found


def main(ruff: Optional[List[str]] = None, app: bool = False) -> int:
    names = staged_python_files(app, app_excluded_folders() if app else ())
    if not names:
        return 0
    if ruff is None:
        try:
            ruff = tool_command("ruff")
        except FileNotFoundError as error:
            _ui.warn(f"Ruff check before this commit skipped: {error}")
            return 0
    problems = [problem for name in names for problem in problems_in(ruff, name, git("show", ":" + name))]
    if not problems:
        return 0  # silent: this runs on every commit
    format_only = all(problem.splitlines()[0].endswith(": not formatted") for problem in problems)
    if format_only:
        count = len(problems)
        reason = f"{count} staged Python {'file needs' if count == 1 else 'files need'} formatting."
    else:
        # Keep the exact location for lint errors; formatting alone needs only a short count.
        diagnostic = next(problem for problem in problems if not problem.splitlines()[0].endswith(": not formatted"))
        reason = "Ruff: " + _ui.strip_ansi(diagnostic.splitlines()[0]) + "."
    fixer = APP_FIX if app else LAUNCHER_FIX
    action = f"Run {fixer}, review and stage the files." if format_only else "Fix and stage the reported code."
    _ui.info(f'Commit blocked: {reason} {action} Click "Show Command Output" for details.')
    _ui.heading(
        "Formatting required" if format_only else f"Ruff diagnostics in staged {'app' if app else 'launcher'} files"
    )
    for problem in problems:
        _ui.info(problem)
    _ui.heading("How to fix")
    _ui.info("1. Format the files above." if format_only else "1. Fix the diagnostics above.")
    _ui.info(f"   Safe lint fixes and formatting: {fixer}\n2. Review and stage the corrected files.\n3. Commit again.")
    _ui.blank_line()
    _ui.info(
        "Ctrl+click a file:/// link to open the file. Line numbers refer to staged content.\n"
        "This check does not change files or staging."
    )
    return 1


if __name__ == "__main__":
    raise SystemExit(
        _ui.run(
            lambda: main(app="--app" in sys.argv[1:]),
            "Commit blocked: Ruff check could not complete. Check Git/Ruff availability.",
        )
    )
