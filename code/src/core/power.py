"""Keeping Windows awake, also when the app runs without the launcher."""

import os


def set_windows_awake(active: bool) -> None:
    """Set or clear the calling thread's request to keep Windows and the display awake."""
    if os.name != "nt":
        return

    import ctypes
    from ctypes import wintypes

    continuous = 0x80000000
    system_required = 0x00000001
    display_required = 0x00000002
    request = ctypes.WinDLL("kernel32").SetThreadExecutionState
    request.argtypes = [wintypes.DWORD]
    request.restype = wintypes.DWORD
    flags = continuous | system_required | display_required if active else continuous
    if not request(flags):
        raise OSError("Windows rejected the sleep and display request")
