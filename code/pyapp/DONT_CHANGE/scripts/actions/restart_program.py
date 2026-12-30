"""The jump list's "Restart": stop the running instances of the app, then start it again.

Run by B\\restart.bat (taskbar_jump_list entry "restart") started minimized, with the shortcut target
and its argument of the taskbar button it was clicked on, so the app comes back the same way. It hides
its console at once; a problem is told in a Windows notification.
"""

from __future__ import annotations

import ctypes
import os
import subprocess
import sys
from typing import List

from pyapp.DONT_CHANGE.scripts.settings.config import settings
from pyapp.DONT_CHANGE.scripts.standalone.processes import batch_command

fail_message = "Failed to restart: {e}"
pause_on_success = False

CREATE_NO_WINDOW = 0x08000000
CREATE_NEW_PROCESS_GROUP = 0x00000200
CREATE_BREAKAWAY_FROM_JOB = 0x01000000


def main() -> None:
    """Hide the console, stop every instance, then run the given shortcut target again."""
    from pyapp.DONT_CHANGE.scripts.launcher_ui import delete_finished_run_folders, stop_running_instances

    if len(sys.argv) < 2:
        raise SystemExit("Usage: restart_program.py <shortcut target .bat> [argument]")
    console = ctypes.windll.kernel32.GetConsoleWindow()
    if console:
        ctypes.windll.user32.ShowWindow(console, 0)  # SW_HIDE: nothing to read while it works
    s = settings()
    _stopped, _stale, failed = stop_running_instances(s.stop_timeout_seconds)
    if failed:
        _notify(s, f"{s.program_name} could not be restarted", "It did not stop:\n" + "\n".join(failed))
        return
    delete_finished_run_folders()
    start(sys.argv[1:])


def start(command: List[str]) -> None:
    """Run a shortcut target the way its shortcut does, outside this helper's process group.

    Parameters
    ----------
    command
        The target .bat and its arguments, e.g. ["...\\W.bat", "<app id>"].
    """
    folder = os.environ.get("PYAPP_START_DIR") or None
    arguments = batch_command(command[0], command[1:])
    flags = CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP
    try:
        # Out of the launcher's job, so the new start survives this helper's exit.
        subprocess.Popen(arguments, cwd=folder, creationflags=flags | CREATE_BREAKAWAY_FROM_JOB)  # noqa: S603
    except OSError:
        subprocess.Popen(arguments, cwd=folder, creationflags=flags)  # noqa: S603  # a job that forbids breaking away


# --- Private helpers ---


def _notify(s: object, title: str, message: str) -> None:
    """Tell the user in a Windows notification; this helper has no visible window."""
    from pyapp.DONT_CHANGE.scripts.desktop.shortcuts import project_app_id
    from pyapp.DONT_CHANGE.scripts.desktop.win_notifications import show

    name = str(getattr(s, "program_name", ""))
    problem = show(title, message, project_app_id(name), display_name=name)
    if problem:
        print(problem)
