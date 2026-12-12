"""The jump list's "Check for updates": ask GitHub now for a newer release of the app; never updates anything.

Run by B\\check_for_updates.bat (taskbar_jump_list entry "check_for_updates", offered only with
check_for_app_updates) started minimized; it hides its console at once and answers in a Windows
notification. A click on "... is available" opens the release page.
"""

from __future__ import annotations

import ctypes
import time
from types import ModuleType, SimpleNamespace
from typing import Any, Dict, Optional, Tuple, Union

from pyapp.DONT_CHANGE.scripts.config import settings

fail_message = "Could not check for updates: {e}"
pause_on_success = False


def main() -> None:
    """Hide the console, check for a newer release and tell the result in a notification."""
    console = ctypes.windll.kernel32.GetConsoleWindow()
    if console:
        ctypes.windll.user32.ShowWindow(console, 0)  # SW_HIDE: the answer comes as a notification
    s = settings()
    title, message, url = update_message(s)
    _notify(s, title, message, url)


def update_message(s: Union[ModuleType, SimpleNamespace]) -> Tuple[str, str, Optional[str]]:
    """(title, message, release page or None) for a check made now, without the once-a-day limit."""
    from pyapp.DONT_CHANGE.scripts.github import app_update
    from pyapp.DONT_CHANGE.scripts.github.issues import update_repository
    from pyapp.DONT_CHANGE.scripts.github.update_check import fetch_latest, version_key

    name, current = s.program_name, str(s.app_version).lstrip("v")
    repository = update_repository(s)
    if not repository:
        return name, "Update checks are off for this app.", None
    latest = fetch_latest(repository)
    # Remembered like the daily check, so the next start does not ask GitHub again.
    state: Dict[str, Any] = app_update.read_state()
    if state.get("repository") != repository:
        state = {"repository": repository}
    state.update(checked=time.time(), latest=latest)
    if latest is None:
        app_update.write_state(state)
        return name, "Could not reach GitHub, or there is no release yet. Try again later.", None
    if version_key(latest["version"]) > version_key(current):
        state["announced"] = latest["version"]  # the start of the app need not announce it again
        app_update.write_state(state)
        message = f"You have version {current}. Click to open the release page."
        return f"{name} {latest['version']} is available", message, latest["url"]
    app_update.write_state(state)
    return name, f"You have the latest version ({current}).", None


# --- Private helpers ---


def _notify(s: Union[ModuleType, SimpleNamespace], title: str, message: str, url: Optional[str]) -> None:
    """Show the answer under the app's name; this helper has no visible window to print to."""
    from pyapp.DONT_CHANGE.scripts.desktop.shortcuts import project_app_id
    from pyapp.DONT_CHANGE.scripts.desktop.win_notifications import show

    problem = show(title, message, project_app_id(s.program_name), open_path=url, display_name=s.program_name)
    if problem:
        print(problem)
