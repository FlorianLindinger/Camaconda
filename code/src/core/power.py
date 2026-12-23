"""Windows power: keeping the computer awake, and whether it runs on battery."""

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


def on_battery() -> bool:
    """Whether the computer runs on its battery; False if unknown."""
    if os.name != "nt":
        return False

    import ctypes
    from ctypes import wintypes

    class PowerStatus(ctypes.Structure):
        _fields_ = [
            ("ac_line", ctypes.c_ubyte),  # 0: battery, 1: plugged in, 255: unknown
            ("battery_flag", ctypes.c_ubyte),
            ("battery_percent", ctypes.c_ubyte),
            ("battery_saver", ctypes.c_ubyte),
            ("seconds_left", wintypes.DWORD),
            ("seconds_full", wintypes.DWORD),
        ]

    status = PowerStatus()
    if not ctypes.WinDLL("kernel32").GetSystemPowerStatus(ctypes.byref(status)):
        return False
    return status.ac_line == 0
