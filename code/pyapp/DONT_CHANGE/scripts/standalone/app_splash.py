"""Closes the start picture of a single-file program when the program's first window shows.

PyInstaller (--splash) and Nuitka (--onefile-windows-splash-screen-image) show a picture while the
.exe unpacks itself, and leave closing it to the program. start() returns at once and never raises.

Standalone: copy this file anywhere. Standard library only (ctypes); Windows only.
"""

from __future__ import annotations

import contextlib
import importlib
import os
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Callable, Optional

LONGEST_SECONDS = 30.0  # a program without a window must not keep the picture


def start(longest: float = LONGEST_SECONDS) -> Optional[threading.Thread]:
    """Wait for the first window in the background; returns the thread, None without a picture.

    Parameters
    ----------
    longest
        Close the picture after this many seconds even without a window.
    """
    if os.name != "nt" or "--multiprocessing-fork" in sys.argv:
        return None
    close = _closer()
    if close is None:
        return None
    thread = threading.Thread(target=_wait, args=(close, longest), name="start picture", daemon=True)
    thread.start()
    return thread


# --- Private helpers ---


def _closer() -> Optional[Callable[[], object]]:
    """What closes the picture of this program's compiler."""
    if "_PYI_SPLASH_IPC" in os.environ:  # PyInstaller
        try:
            # Imported here: its connection also closes the picture when the program ends early.
            close: Callable[[], object] = importlib.import_module("pyi_splash").close
        except Exception:
            return None
        return close
    parent = os.environ.get("NUITKA_ONEFILE_PARENT", "")
    if parent.isdecimal():
        signal = Path(tempfile.gettempdir(), f"onefile_{parent}_splash_feedback.tmp")
        if signal.is_file():
            return signal.unlink
    return None


def _wait(close: Callable[[], object], longest: float) -> None:
    end = time.monotonic() + longest
    with contextlib.suppress(Exception):
        while time.monotonic() < end and not _has_window():
            time.sleep(0.05)
    with contextlib.suppress(Exception):  # the program closed it itself
        close()


def _has_window() -> bool:
    """Whether this process shows a window."""
    import ctypes
    from ctypes import wintypes

    user = ctypes.WinDLL("user32")
    user.IsWindowVisible.argtypes = [wintypes.HWND]
    user.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    found = False

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def visit(window: int, _data: int) -> bool:
        nonlocal found
        owner, area = wintypes.DWORD(), wintypes.RECT()
        user.GetWindowThreadProcessId(window, ctypes.byref(owner))
        if owner.value == os.getpid() and user.IsWindowVisible(window):
            user.GetWindowRect(window, ctypes.byref(area))
            found = area.right > area.left and area.bottom > area.top
        return not found

    user.EnumWindows(visit, 0)
    return found
