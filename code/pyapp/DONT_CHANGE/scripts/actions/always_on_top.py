"""The jump list's "Always on top (on/off)": keep the running app's windows above other windows, or end that.

Run by B\\always_on_top.bat (taskbar_jump_list entry "always_on_top") started minimized; it hides its
console at once. It acts on every running copy: their own windows, whatever GUI framework made
them, and the classic terminal (not a Windows Terminal or browser tab, which other tabs share).
When some of these windows are not on top, all go on top, the app's windows above the terminal;
when all are, all go back to normal. The choice is remembered on this PC for the next start
(generated/always_on_top.json); clicked while the app is not running, it only switches that.
"""

from __future__ import annotations

import ctypes
from typing import Any, Dict, List

from pyapp.DONT_CHANGE.pyapp_settings import PROCESS_REGISTRY_DIR
from pyapp.DONT_CHANGE.scripts.config import settings

fail_message = "Failed to switch always on top: {e}"
pause_on_success = False

CLASSIC_CONSOLE_CLASS = "ConsoleWindowClass"


def instance_windows(records: List[Dict[str, Any]]) -> List[int]:
    """The classic terminal windows, then the visible app windows, of these running instances.

    In this order, the app's windows end up above the terminal when all go on top.
    """
    from pyapp.DONT_CHANGE.scripts.desktop.windows_focus import app_windows
    from pyapp.DONT_CHANGE.scripts.standalone.processes import job_process_ids, process_tree

    user32 = ctypes.windll.user32
    consoles: List[int] = []
    windows: List[int] = []
    for record in records:
        pids = job_process_ids(record.get("job")) or process_tree([record.get("pid"), _child_pid(record)])
        windows += app_windows(set(pids) - {record.get("pid")})
        console = int(record.get("console_hwnd") or 0)
        if console and user32.IsWindowVisible(console) and _class_name(console) == CLASSIC_CONSOLE_CLASS:
            consoles.append(console)
    return consoles + windows


def toggle(windows: List[int]) -> bool:
    """Put all windows on top unless all already are; then none. Returns the new state.

    Each window goes above the ones before it, so the last one ends up frontmost.
    """
    from pyapp.DONT_CHANGE.scripts.desktop.app_window_settings import is_topmost, set_topmost

    on = not all(is_topmost(hwnd) for hwnd in windows)
    for hwnd in windows:
        set_topmost(hwnd, on)
    return on


def main() -> None:
    from pyapp.DONT_CHANGE.scripts.actions.tray_program import notify
    from pyapp.DONT_CHANGE.scripts.desktop.app_window_settings import on_top_at_start, remember_on_top
    from pyapp.DONT_CHANGE.scripts.runtime_state import ProcessRegistry

    console = ctypes.windll.kernel32.GetConsoleWindow()
    if console:
        ctypes.windll.user32.ShowWindow(console, 0)  # SW_HIDE: the windows themselves show the result
    s = settings()
    records, _stale = ProcessRegistry(PROCESS_REGISTRY_DIR).records()
    windows = instance_windows(records)
    if windows:
        remember_on_top(toggle(windows))
    elif records:
        notify(s.program_name, "It has no window that can stay on top (e.g. in a Windows Terminal or browser tab).")
    else:
        on = not on_top_at_start(s.app_window_always_on_top)
        remember_on_top(on)
        state = "on top of other windows" if on else "like other windows"
        notify(s.program_name, f"{s.program_name} is not running. Its next start opens {state}.")


# --- Private helpers ---


def _child_pid(record: Dict[str, Any]) -> Any:
    child = record.get("child")
    return child.get("pid") if isinstance(child, dict) else None


def _class_name(hwnd: int) -> str:
    name = ctypes.create_unicode_buffer(256)
    ctypes.windll.user32.GetClassNameW(hwnd, name, 256)
    return name.value
