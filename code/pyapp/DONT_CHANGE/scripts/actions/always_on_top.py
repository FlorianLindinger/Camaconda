"""The jump list's "Always on top (on/off)": keep the running app's windows above other windows, or end that.

Run by B\\always_on_top.bat (taskbar_jump_list entry "always_on_top") started minimized; it hides its
console at once. It acts on every running copy: on its own windows, whatever GUI framework made
them, or, when it has none, on its classic terminal (not a Windows Terminal or browser tab, which
other tabs share). When some of these windows are not on top, all go on top; when all are, all go
back to normal. The choice is remembered on this PC for the next start, separately for app windows
and terminal (generated/always_on_top.json); clicked while the app is not running, it switches both.
"""

from __future__ import annotations

import ctypes
from typing import Any, Dict, List, Tuple

from pyapp.DONT_CHANGE.pyapp_settings import PROCESS_REGISTRY_DIR
from pyapp.DONT_CHANGE.scripts.settings.config import settings

fail_message = "Failed to switch always on top: {e}"
pause_on_success = False

CLASSIC_CONSOLE_CLASS = "ConsoleWindowClass"


def instance_windows(records: List[Dict[str, Any]]) -> Dict[str, List[int]]:
    """The windows to switch, by part: each running instance's visible app windows, else its terminal.

    Returns {"windows": [...], "terminal": [...]}; "terminal" holds only classic terminals of
    instances without an app window.
    """
    from pyapp.DONT_CHANGE.scripts.desktop.windows_focus import app_windows
    from pyapp.DONT_CHANGE.scripts.standalone.processes import job_process_ids, process_tree

    user32 = ctypes.windll.user32
    parts: Dict[str, List[int]] = {"windows": [], "terminal": []}
    for record in records:
        pids = job_process_ids(record.get("job")) or process_tree([record.get("pid"), _child_pid(record)])
        windows = app_windows(set(pids) - {record.get("pid")})
        console = int(record.get("console_hwnd") or 0)
        if windows:
            parts["windows"] += windows
        elif console and user32.IsWindowVisible(console) and _class_name(console) == CLASSIC_CONSOLE_CLASS:
            parts["terminal"].append(console)
    return parts


def toggle(windows: List[int]) -> bool:
    """Put all windows on top unless all already are; then none. Returns the new state.

    Each window goes above the ones before it, so the last one ends up frontmost.
    """
    from pyapp.DONT_CHANGE.scripts.desktop.app_window_settings import is_topmost, set_topmost

    on = not all(is_topmost(hwnd) for hwnd in windows)
    for hwnd in windows:
        set_topmost(hwnd, on)
    return on


def notice(program_name: str, on: bool, switched: str) -> Tuple[str, str]:
    """Title and text of the notification after a switch.

    Parameters
    ----------
    program_name
        The app's name, shown in the text.
    on
        The new state.
    switched
        "windows" or "terminal" (running app), or "" when the app is not running.
    """
    title = "Always on top: ON" if on else "Always on top: OFF"
    if not switched:
        state = "on top of all other windows" if on else "like other windows (not on top)"
        return title, f"{program_name} is not running. Its next start opens {state}."
    what = f"{program_name}'s window" if switched == "windows" else f"{program_name}'s terminal"
    if on:
        return title, f"{what} now stays above all other windows. Click the same entry again to turn it off."
    return title, f"{what} no longer stays on top; other windows can cover it again."


def main() -> None:
    from pyapp.DONT_CHANGE.scripts.actions.tray_program import notify
    from pyapp.DONT_CHANGE.scripts.desktop.app_window_settings import on_top_at_start, remember_on_top
    from pyapp.DONT_CHANGE.scripts.runtime_state import ProcessRegistry

    console = ctypes.windll.kernel32.GetConsoleWindow()
    if console:
        ctypes.windll.user32.ShowWindow(console, 0)  # SW_HIDE: a notification tells the result
    s = settings()
    records, _stale = ProcessRegistry(PROCESS_REGISTRY_DIR).records()
    parts = instance_windows(records)
    windows = parts["windows"] + parts["terminal"]
    if windows:
        switched = [part for part, found in parts.items() if found]
        on = toggle(windows)
        remember_on_top(on, switched)
        notify(*notice(s.program_name, on, switched[0]))
    elif records:
        notify(
            "Always on top: not possible",
            f"{s.program_name} has no window that can stay on top (a Windows Terminal or browser tab cannot).",
        )
    else:
        on = not on_top_at_start(s.app_window_always_on_top)
        remember_on_top(on)
        notify(*notice(s.program_name, on, ""))


# --- Private helpers ---


def _child_pid(record: Dict[str, Any]) -> Any:
    child = record.get("child")
    return child.get("pid") if isinstance(child, dict) else None


def _class_name(hwnd: int) -> str:
    name = ctypes.create_unicode_buffer(256)
    ctypes.windll.user32.GetClassNameW(hwnd, name, 256)
    return name.value
