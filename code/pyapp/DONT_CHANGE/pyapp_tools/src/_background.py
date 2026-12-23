"""Keep long checks out of the way of the programs that somebody uses on this PC meanwhile."""

from __future__ import annotations

import ctypes
import os
from ctypes import wintypes
from typing import Tuple

FULL_SPEED = "PYAPP_CHECKS_FULL_SPEED"  # "1": use every processor at normal priority
_BELOW_NORMAL = 0x4000


def stay_in_background() -> None:
    """Give this process and the ones it starts a low priority and half of the processors.

    Every other program then goes first, and the first half of the processors stays free. Does nothing
    on GitHub, outside Windows and with PYAPP_CHECKS_FULL_SPEED=1.
    """
    if os.name != "nt" or os.environ.get("CI") or os.environ.get(FULL_SPEED) == "1":
        return
    kernel, this = _kernel()
    kernel.SetPriorityClass(this, _BELOW_NORMAL)
    own, system = _affinity()
    if own == system:  # else a check that started this one has limited it already
        kernel.SetProcessAffinityMask(this, second_half(system))


def processors() -> int:
    """How many processors this process may use; os.cpu_count() counts all of the PC."""
    return bin(_affinity()[0]).count("1") or os.cpu_count() or 1


def second_half(mask: int) -> int:
    """The mask with the later half of its processors; on mixed processors the first ones are the fast ones."""
    bits = [bit for bit in range(mask.bit_length()) if mask >> bit & 1]
    return sum(1 << bit for bit in bits[len(bits) // 2 :])


# --- Private helpers ---


def _kernel() -> Tuple[ctypes.CDLL, wintypes.HANDLE]:
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    kernel.SetPriorityClass.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel.SetProcessAffinityMask.argtypes = [wintypes.HANDLE, ctypes.c_size_t]
    kernel.GetProcessAffinityMask.argtypes = [wintypes.HANDLE, *[ctypes.POINTER(ctypes.c_size_t)] * 2]
    return kernel, wintypes.HANDLE(kernel.GetCurrentProcess())


def _affinity() -> Tuple[int, int]:
    """The processors of this process and of the PC as bit masks; zeros when unknown, e.g. above 64 processors."""
    if os.name != "nt":
        return 0, 0
    kernel, this = _kernel()
    own, system = ctypes.c_size_t(), ctypes.c_size_t()
    kernel.GetProcessAffinityMask(this, ctypes.byref(own), ctypes.byref(system))
    return own.value, system.value
