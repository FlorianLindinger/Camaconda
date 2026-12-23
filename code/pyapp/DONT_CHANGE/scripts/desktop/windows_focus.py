"""Bring a running app instance's window to the front, also one hidden in the system tray.

Used by instance_policy "focus" and the dialog's "Show the running app".
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from typing import Any, Dict, List, Set

from pyapp.DONT_CHANGE.scripts.standalone.processes import process_tree

SW_SHOW = 5
SW_RESTORE = 9
GW_OWNER = 4
GWL_EXSTYLE = -20
WS_EX_TOOLWINDOW = 0x00000080
VK_MENU = 0x12
KEYEVENTF_KEYUP = 0x0002
ASFW_ANY = -1
# Window property set on the app's windows once they have been visible. Frameworks also create
# windows that never show; a hidden window with this mark was hidden later, e.g. into the tray by
# the launcher, the app or another program (RBTray), and may be shown again.
SHOWN_PROPERTY = "PyAppWindowWasShown"
# Consoles, and what Windows adds to every program on a desktop other than the usual one.
NOT_THE_APPS = ("ConsoleWindowClass", "PseudoConsoleWindow", "UAC_InputIndicatorOverlayWnd", "UAC Input Indicator")


def app_windows(pids: Set[int], hidden: bool = False) -> List[int]:
    """Visible top-level application windows (not consoles) owned by these processes.

    With hidden=True instead the ones that were visible before and are hidden now.
    """
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.GetPropW.argtypes = [wintypes.HWND, wintypes.LPCWSTR]
    user32.GetPropW.restype = wintypes.HANDLE
    found = []
    callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def callback(hwnd: int, _: int) -> bool:
        if bool(user32.IsWindowVisible(hwnd)) == hidden or user32.GetWindow(hwnd, GW_OWNER):
            return True
        if hidden and not user32.GetPropW(hwnd, SHOWN_PROPERTY):
            return True
        if user32.GetWindowLongW(hwnd, GWL_EXSTYLE) & WS_EX_TOOLWINDOW:
            return True
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value in pids:
            name = ctypes.create_unicode_buffer(256)
            user32.GetClassNameW(hwnd, name, 256)
            if name.value not in NOT_THE_APPS:
                found.append(hwnd)
        return True

    user32.EnumWindows(callback_type(callback), 0)
    return found


def mark_shown(hwnd: int) -> None:
    """Remember on the window itself that it has been visible (see SHOWN_PROPERTY)."""
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.SetPropW.argtypes = [wintypes.HWND, wintypes.LPCWSTR, wintypes.HANDLE]
    user32.SetPropW(hwnd, SHOWN_PROPERTY, 1)


def focus_window(hwnd: int) -> bool:
    """Restore and activate a window; Windows may only flash its taskbar button."""
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.IsWindow.argtypes = [wintypes.HWND]
    user32.IsIconic.argtypes = [wintypes.HWND]
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.IsZoomed.argtypes = [wintypes.HWND]
    user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    user32.FlashWindow.argtypes = [wintypes.HWND, wintypes.BOOL]
    if not hwnd or not user32.IsWindow(hwnd):
        return False
    if user32.IsIconic(hwnd) or not user32.IsWindowVisible(hwnd):
        # SW_RESTORE would shrink a window that was hidden while maximized.
        maximized = not user32.IsIconic(hwnd) and user32.IsZoomed(hwnd)
        user32.ShowWindow(hwnd, SW_SHOW if maximized else SW_RESTORE)
    user32.AllowSetForegroundWindow(ASFW_ANY)
    if user32.SetForegroundWindow(hwnd):
        return True
    # A short Alt key press lifts the foreground lock for this process.
    user32.keybd_event(VK_MENU, 0, 0, 0)
    user32.keybd_event(VK_MENU, 0, KEYEVENTF_KEYUP, 0)
    if user32.SetForegroundWindow(hwnd):
        return True
    user32.FlashWindow(hwnd, True)
    return True


def _browser_terminal_window(record: Dict[str, Any]) -> int:
    """The browser window of an instance in the browser terminal, or 0.

    Its console is an invisible pseudoconsole, so console_hwnd cannot be shown; the terminal's
    host stores the browser window it found in the run's folder.
    """
    import json
    from pathlib import Path

    from pyapp.DONT_CHANGE.pyapp_settings import BROWSER_WINDOW_FILE_NAME

    run_dir = record.get("run_dir")
    if not run_dir:
        return 0
    try:
        hwnd = json.loads((Path(run_dir) / BROWSER_WINDOW_FILE_NAME).read_text(encoding="utf-8"))["hwnd"]
    except (OSError, ValueError, KeyError, TypeError):
        return 0
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    return hwnd if isinstance(hwnd, int) and user32.IsWindow(hwnd) and user32.IsWindowVisible(hwnd) else 0


def instance_window(record: Dict[str, Any]) -> int:
    """The window that stands for a running instance, or 0.

    In this order: a visible app window, the largest hidden one (e.g. in the system tray), the
    browser terminal's window, the console.
    """
    child = (record.get("child") or {}).get("pid") if isinstance(record.get("child"), dict) else None
    processes = process_tree([record.get("pid"), child])
    visible = app_windows(processes)
    if visible:
        return visible[0]
    hidden = app_windows(processes, hidden=True)
    if hidden:
        return max(hidden, key=_normal_area)
    console = int(record.get("console_hwnd") or 0)
    if console and not ctypes.windll.user32.IsWindow(wintypes.HWND(console)):
        console = 0
    return _browser_terminal_window(record) or console


def focus_instance(record: Dict[str, Any]) -> str:
    """Return "focused", or "no_window" when the instance has neither app nor console window."""
    return "focused" if focus_window(instance_window(record)) else "no_window"


# --- Private helpers ---


def _normal_area(hwnd: int) -> int:
    """The window's size in pixels when neither minimized nor maximized."""
    from pyapp.DONT_CHANGE.scripts.desktop.app_window_settings import _get_placement

    placement = _get_placement(hwnd)
    if placement is None:
        return 0
    left, top, right, bottom = placement[0]
    return max(0, right - left) * max(0, bottom - top)
