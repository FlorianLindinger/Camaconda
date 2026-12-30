"""The jump list's "Check for updates" and "Change version": ask GitHub now for a newer release of the app.

Run by B\\check_for_updates.bat (taskbar_jump_list entry "check_for_updates", offered only with
check_for_app_updates) in a terminal window that shows the answer, or why there is none. With a
newer release it shows its release notes and offers to install it or to open the release page. A Git
checkout only gets the page. With the argument "choose" (entry "change_version") it lists all releases
to install another one, newer or older (the dev tool update-app).
"""

from __future__ import annotations

import os
import sys
import time
from types import ModuleType, SimpleNamespace
from typing import Any, Dict, Optional, Tuple, Union

from pyapp.DONT_CHANGE.scripts.settings.config import settings

fail_message = "Could not check for updates: {e}"
# Without a newer release the answer stays on screen until Enter.
pause_on_success = True
# Longer release notes are cut here; the release page has all of them.
NOTES_LINES = 30


def main() -> None:
    """Check for a newer release, show the answer and offer to install it."""
    global pause_on_success
    from pyapp.DONT_CHANGE.pyapp_settings import ICON_PATH
    from pyapp.DONT_CHANGE.scripts.console_tools import (
        print_heading,
        print_info,
        print_success,
        print_warn,
        set_terminal_app_id,
        set_terminal_icon,
    )
    from pyapp.DONT_CHANGE.scripts.desktop.shortcuts import project_app_id

    s = settings()
    set_terminal_icon(ICON_PATH)
    set_terminal_app_id(project_app_id(s.program_name))  # grouped with the app's taskbar button
    if sys.argv[1:2] == ["choose"]:
        _change_version()
        return
    print_info(f"Asking GitHub for the newest release of {s.program_name}...")
    title, message, url, ok, notes = _check(s)
    print_heading(title)
    if not ok:
        print_warn(message)
        return
    print_success(message.replace(" Click to open the release page.", ""))
    from pyapp.DONT_CHANGE.scripts.dev_tools.update_app import cmd_update_app, install_problem

    can_install = not install_problem()
    if not url:
        if can_install and _answer("Enter = close, v = install another version:") == "v":
            pause_on_success = not cmd_update_app(["--choose"], window_closes=True)
        return
    if notes:
        print_heading("Release notes")
        print(_shortened(notes))
    print()
    print_info(url)
    pause_on_success = False  # the question below already waits
    if can_install:
        answer = _answer("i = install it, v = choose another version, Enter = open the release page, n = close:")
        if answer in ("i", "v"):
            pause_on_success = not cmd_update_app(["--choose"] if answer == "v" else [], window_closes=True)
            return
    else:
        answer = _answer("Open the release page? Enter = yes, n = no:")
    if answer not in ("n", "no"):
        os.startfile(url)  # noqa: S606 - an https address from GitHub's API: the default browser opens it


def update_message(s: Union[ModuleType, SimpleNamespace]) -> Tuple[str, str, Optional[str]]:
    """(title, message, release page or None) for a check made now, without the once-a-day limit."""
    return _check(s)[:3]


# --- Private helpers ---


def _answer(question: str) -> str:
    from pyapp.DONT_CHANGE.scripts.console_tools import ask

    try:
        return ask(question).strip().lower()
    except (EOFError, KeyboardInterrupt):
        return "n"


def _change_version() -> None:
    global pause_on_success
    from pyapp.DONT_CHANGE.scripts.console_tools import print_info
    from pyapp.DONT_CHANGE.scripts.dev_tools.update_app import cmd_update_app, install_problem

    problem = install_problem()
    # The new window waits for this one, which therefore closes by itself.
    pause_on_success = not cmd_update_app(["--list" if problem else "--choose"], window_closes=True)
    if problem:
        print()
        print_info(problem)


def _check(s: Union[ModuleType, SimpleNamespace]) -> Tuple[str, str, Optional[str], bool, str]:
    """update_message, whether the check worked (False: the message says what is missing), and the new release's notes."""
    from pyapp.DONT_CHANGE.scripts.github import app_update
    from pyapp.DONT_CHANGE.scripts.github.issues import update_repository
    from pyapp.DONT_CHANGE.scripts.github.update_check import fetch_release, version_key

    name, current = s.program_name, str(s.app_version).lstrip("v")
    title = f"{name}: could not check for updates"
    repository = update_repository(s)
    if not repository:
        return title, _why_no_repository(s), None, False, ""
    latest, problem = fetch_release(repository)
    # Remembered like the daily check, so the next start does not ask GitHub again.
    state: Dict[str, Any] = app_update.read_state()
    if state.get("repository") != repository:
        state = {"repository": repository}
    state.update(checked=time.time(), latest=latest)
    if latest is None:
        app_update.write_state(state)
        return title, problem, None, False, ""
    if version_key(latest["version"]) > version_key(current):
        state["announced"] = latest["version"]  # the start of the app need not announce it again
        app_update.write_state(state)
        message = f"You have version {current}. Click to open the release page."
        return f"{name} {latest['version']} is available", message, latest["url"], True, latest.get("notes", "")
    app_update.write_state(state)
    return name, f"You have the latest version ({current}).", None, True, ""


def _shortened(notes: str) -> str:
    """The release notes, at most NOTES_LINES lines, without blank lines at the ends."""
    lines = notes.replace("\r\n", "\n").strip("\n").split("\n")
    if len(lines) <= NOTES_LINES:
        return "\n".join(lines)
    return "\n".join([*lines[:NOTES_LINES], f"... {len(lines) - NOTES_LINES} more lines on the release page"])


def _why_no_repository(s: Union[ModuleType, SimpleNamespace]) -> str:
    """Which developer setting keeps update checks from knowing where to look."""
    if not getattr(s, "check_for_app_updates", False):
        return "Update checks are off for this app (check_for_app_updates in developer_settings.py)."
    if not getattr(s, "app_version", None):
        return 'This app has no version to compare: set app_version (e.g. "1.0.0") in developer_settings.py.'
    return (
        'No GitHub repository to ask: set github_repository ("owner/name") in developer_settings.py, '
        'or give the project folder a GitHub remote "origin".'
    )
