"""The jump list's "Minimize to tray": hide the running instances' windows into the system tray.

Run by B\\minimize_to_tray.bat (taskbar_jump_list entry "minimize_to_tray") started minimized; it hides its console at once. Each running
watchdog waits on a named event (bg_watchdog.listen_for_tray_requests); this sets them. With
nothing to minimize, a Windows notification says so, since there is no window to print to.
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from typing import Any, Dict, List

from pyapp.DONT_CHANGE.pyapp_settings import PROCESS_REGISTRY_DIR, TRAY_REQUEST_EVENT_NAME
from pyapp.DONT_CHANGE.scripts.settings.config import settings

fail_message = "Failed to minimize to the system tray: {e}"
pause_on_success = False

EVENT_MODIFY_STATE = 0x0002


def signal_instances(records: List[Dict[str, Any]]) -> int:
    """Set each instance's request event; returns how many were listening."""
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenEventW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
    kernel.OpenEventW.restype = wintypes.HANDLE
    kernel.SetEvent.argtypes = [wintypes.HANDLE]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    signalled = 0
    for record in records:
        handle = kernel.OpenEventW(EVENT_MODIFY_STATE, False, TRAY_REQUEST_EVENT_NAME.format(pid=int(record["pid"])))
        if not handle:
            continue  # not listening: the browser terminal, or started before the setting
        try:
            signalled += bool(kernel.SetEvent(handle))
        finally:
            kernel.CloseHandle(handle)
    return signalled


def notify(title: str, message: str) -> None:
    """Tell the user in a Windows notification; this helper has no visible window."""
    from pyapp.DONT_CHANGE.scripts.desktop.shortcuts import project_app_id
    from pyapp.DONT_CHANGE.scripts.desktop.win_notifications import show

    s = settings()
    problem = show(title, message, project_app_id(s.program_name), display_name=s.program_name)
    if problem:
        print(problem)


def main() -> None:
    from pyapp.DONT_CHANGE.scripts.runtime_state import ProcessRegistry

    console = ctypes.windll.kernel32.GetConsoleWindow()
    if console:
        ctypes.windll.user32.ShowWindow(console, 0)  # SW_HIDE: there is nothing to read here
    s = settings()
    records, _stale = ProcessRegistry(PROCESS_REGISTRY_DIR).records()
    if records and signal_instances(records):
        return
    if records:
        notify(s.program_name, "Its window cannot go to the system tray from here (e.g. in the browser terminal).")
    else:
        notify(s.program_name, f"{s.program_name} is not running, so there is nothing to minimize to the tray.")
