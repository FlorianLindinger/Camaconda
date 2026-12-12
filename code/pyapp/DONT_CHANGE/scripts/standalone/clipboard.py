"""Put text on the Windows clipboard.

Standalone: copy this file anywhere. Standard library only (ctypes); Windows only.
"""

from __future__ import annotations

import os


def copy_to_clipboard(text: str) -> bool:
    """Put text on the Windows clipboard as Unicode text; False if the clipboard is unavailable.

    The clipboard API directly, not clip.exe: clip.exe keeps an invisible byte-order mark at the
    start of the pasted text.
    """
    if os.name != "nt":
        return False
    import ctypes
    import time
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
    kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalFree.argtypes = [wintypes.HGLOBAL]
    user32.OpenClipboard.argtypes = [wintypes.HWND]
    user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
    user32.SetClipboardData.restype = wintypes.HANDLE
    data = text.replace("\r\n", "\n").replace("\n", "\r\n").encode("utf-16-le") + b"\0\0"
    for _ in range(20):  # another program may hold the clipboard for a moment
        if user32.OpenClipboard(None):
            break
        time.sleep(0.05)
    else:
        return False
    try:
        user32.EmptyClipboard()
        memory = kernel32.GlobalAlloc(0x0002, len(data))  # GMEM_MOVEABLE: Windows owns it once set
        if not memory:
            return False
        pointer = kernel32.GlobalLock(memory)
        if not pointer:
            kernel32.GlobalFree(memory)
            return False
        ctypes.memmove(pointer, data, len(data))
        kernel32.GlobalUnlock(memory)
        if not user32.SetClipboardData(13, memory):  # CF_UNICODETEXT
            kernel32.GlobalFree(memory)
            return False
        return True
    finally:
        user32.CloseClipboard()
