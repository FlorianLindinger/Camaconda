"""Keep automatic Windows idle timers awake while the managed application runs, and notice battery power.

Standalone: copy this file anywhere. Standard library only (ctypes); does nothing outside Windows.
"""

from __future__ import annotations

import ctypes
import os
from ctypes import wintypes

ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001
ES_DISPLAY_REQUIRED = 0x00000002


def set_awake(prevent_sleep: bool, keep_display_awake: bool) -> None:
    """Set/reset this thread's request; explicit Sleep, lid actions and policy still apply.

    Call from the same watchdog thread for acquisition and release. Thread/process exit also
    releases the request, including termination that cannot reach Python's finally blocks.
    """
    if os.name != "nt":
        return
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.SetThreadExecutionState.argtypes = [wintypes.DWORD]
    kernel.SetThreadExecutionState.restype = wintypes.DWORD
    flags = ES_CONTINUOUS
    if prevent_sleep:
        flags |= ES_SYSTEM_REQUIRED
    if keep_display_awake:
        flags |= ES_DISPLAY_REQUIRED
    if not kernel.SetThreadExecutionState(flags):
        raise ctypes.WinError(ctypes.get_last_error())


def on_battery() -> bool:
    """Whether the computer runs on its battery; False if that is unknown."""
    if os.name != "nt":
        return False
    status = _PowerStatus()
    kernel = ctypes.WinDLL("kernel32")
    return bool(kernel.GetSystemPowerStatus(ctypes.byref(status))) and status.ac_line == 0


class _PowerStatus(ctypes.Structure):
    """SYSTEM_POWER_STATUS of the Windows API."""

    _fields_ = [
        ("ac_line", ctypes.c_ubyte),  # 0: battery, 1: plugged in, 255: unknown
        ("battery_flag", ctypes.c_ubyte),
        ("battery_percent", ctypes.c_ubyte),
        ("battery_saver", ctypes.c_ubyte),
        ("seconds_left", wintypes.DWORD),
        ("seconds_full", wintypes.DWORD),
    ]
