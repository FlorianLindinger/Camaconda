"""Gives the windows of a compiled program the icon of its .exe.

GUI toolkits show their own icon until the program sets one. start() returns at once and never raises;
a window whose program sets an icon itself keeps that one.

Standalone: copy this file anywhere. Standard library only (ctypes); Windows only.
"""

from __future__ import annotations

import contextlib
import ctypes
import os
import sys
import threading
import time
from ctypes import wintypes
from typing import List, Optional

LONGEST_SECONDS = 60.0  # waits this long for the first window
# New kinds of windows still get the icon this long after the first one.
AFTER_FIRST_SECONDS = 10.0
_WM_GETICON, _WM_SETICON = 0x7F, 0x80
# (icon kind for WM_SETICON, index of the same icon in the window class)
_SIZES = ((1, -14), (0, -34))  # big (taskbar, Alt+Tab), small (title bar)


def start(longest: float = LONGEST_SECONDS) -> Optional[threading.Thread]:
    """Wait for the program's windows in the background; returns the thread, None for worker processes.

    Parameters
    ----------
    longest
        Give up after this many seconds without a window.
    """
    if os.name != "nt" or "--multiprocessing-fork" in sys.argv:
        return None
    thread = threading.Thread(target=_watch, args=(longest,), name="window icon", daemon=True)
    thread.start()
    return thread


# --- Private helpers ---


def _watch(longest: float) -> None:
    with contextlib.suppress(Exception):
        icons = _program_icons()
        if not any(icons):
            return
        user = _user32()
        done: List[str] = []
        end = time.monotonic() + longest
        while time.monotonic() < end:
            for window in _windows(user):
                kind = _class_name(user, window)
                if kind in done or kind == "#32770":  # Windows' own message boxes have no icon
                    continue
                if not done:
                    end = time.monotonic() + AFTER_FIRST_SECONDS
                done.append(kind)
                _set_icon(user, window, icons)
            time.sleep(0.1)


def _set_icon(user: ctypes.WinDLL, window: int, icons: List[int]) -> None:
    """Replace the icon of the window's class, which later windows of that class use too."""
    for (size, index), icon in zip(_SIZES, icons):
        if not icon:
            continue
        before = user.SetClassLongPtrW(window, index, icon)
        # Also sent to the window itself, so the taskbar notices. Qt sends the class's icon to every
        # window; any other icon is the program's own.
        if _ask(user, window, _WM_GETICON, size, 0) in (0, before):
            _ask(user, window, _WM_SETICON, size, icon)


def _ask(user: ctypes.WinDLL, window: int, message: int, size: int, icon: int) -> int:
    """SendMessage that does not wait for a busy window for long."""
    answer = ctypes.c_size_t()
    abort_if_hung = 0x2
    sent = user.SendMessageTimeoutW(window, message, size, icon, abort_if_hung, 2000, ctypes.byref(answer))
    return answer.value if sent else -1


def _program_icons() -> List[int]:
    """The first icon in this .exe, big and small; 0 for a missing one."""
    kernel = ctypes.WinDLL("kernel32")
    kernel.GetModuleFileNameW.argtypes = [wintypes.HMODULE, wintypes.LPWSTR, wintypes.DWORD]
    path = ctypes.create_unicode_buffer(32768)
    kernel.GetModuleFileNameW(None, path, len(path))
    extract = ctypes.WinDLL("shell32").ExtractIconExW
    handle = ctypes.POINTER(wintypes.HICON)
    extract.argtypes = [wintypes.LPCWSTR, ctypes.c_int, handle, handle, wintypes.UINT]
    big, small = wintypes.HICON(), wintypes.HICON()
    extract(path.value, 0, ctypes.byref(big), ctypes.byref(small), 1)
    return [big.value or 0, small.value or 0]


def _user32() -> ctypes.WinDLL:
    """user32 with the argument types set: handles are longer than a C int."""
    user = ctypes.WinDLL("user32")
    size = ctypes.c_size_t
    user.SetClassLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, size]
    user.SetClassLongPtrW.restype = size
    user.SendMessageTimeoutW.argtypes = [
        wintypes.HWND,
        wintypes.UINT,
        size,
        size,
        wintypes.UINT,
        wintypes.UINT,
        ctypes.POINTER(size),
    ]
    user.IsWindowVisible.argtypes = [wintypes.HWND]
    user.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    return user


def _windows(user: ctypes.WinDLL) -> List[int]:
    """This process's visible top-level windows."""
    found: List[int] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def visit(window: int, _data: int) -> bool:
        owner = wintypes.DWORD()
        user.GetWindowThreadProcessId(window, ctypes.byref(owner))
        if owner.value == os.getpid() and user.IsWindowVisible(window):
            found.append(window)
        return True

    user.EnumWindows(visit, 0)
    return found


def _class_name(user: ctypes.WinDLL, window: int) -> str:
    name = ctypes.create_unicode_buffer(257)
    user.GetClassNameW(window, name, len(name))
    return name.value
