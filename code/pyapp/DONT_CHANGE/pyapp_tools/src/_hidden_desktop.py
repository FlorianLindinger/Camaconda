"""Run a test again on a Windows desktop nobody sees, so that its windows do not get in the way.

Windows gives every desktop its own windows, focus and message boxes, and a process passes its desktop
on to the ones it starts. The hidden desktop has no Explorer: no taskbar and no tray icons. Sounds,
notifications and pages in an open browser still reach the user.
"""

from __future__ import annotations

import ctypes
import os
import subprocess
import sys
import uuid
from ctypes import wintypes
from typing import Callable, List, Optional

SHOW_VARIABLE = "PYAPP_TEST_VISIBLE_WINDOWS"  # "1": keep every window on the user's desktop
PREFIX = "PyAppTests-"
GENERIC_ALL = 0x10000000
UOI_NAME = 2
STARTF_USESTDHANDLES = 0x100
WAIT_TIMEOUT = 0x102


def is_hidden() -> bool:
    """Whether this process runs on a desktop made by run_hidden."""
    if os.name != "nt":
        return False
    user = ctypes.WinDLL("user32")
    user.GetThreadDesktop.restype = wintypes.HANDLE
    name = ctypes.create_unicode_buffer(256)
    desktop = wintypes.HANDLE(user.GetThreadDesktop(ctypes.windll.kernel32.GetCurrentThreadId()))
    user.GetUserObjectInformationW(desktop, UOI_NAME, name, ctypes.sizeof(name), None)
    return name.value.startswith(PREFIX)


def run_hidden() -> Optional[int]:
    """Run this script again on a hidden desktop, with the same arguments, console and output.

    Returns
    -------
    Its exit code, or None if the caller should go on itself: it already runs there, the user wants to
    see the windows, nobody watches (CI), or Windows refuses another desktop.
    """
    if os.name != "nt" or os.environ.get(SHOW_VARIABLE) == "1" or os.environ.get("CI") or is_hidden():
        return None
    user = ctypes.WinDLL("user32", use_last_error=True)
    user.CreateDesktopW.restype = wintypes.HANDLE
    user.CreateDesktopW.argtypes = (
        *(wintypes.LPCWSTR, wintypes.LPCWSTR, ctypes.c_void_p),
        *(wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p),
    )
    name = PREFIX + uuid.uuid4().hex[:12]
    desktop = user.CreateDesktopW(name, None, None, 0, GENERIC_ALL, None)
    if not desktop:
        return None
    try:
        return _run_on(name)
    finally:
        user.CloseDesktop(wintypes.HANDLE(desktop))


def run_visible() -> Optional[int]:
    """The opposite of run_hidden, for a test that needs Explorer; None if it is not hidden."""
    return _run_on("Default") if is_hidden() else None


def hidden(main: Callable[[], Optional[int]]) -> Callable[[], Optional[int]]:
    """A tool's main function that runs on the hidden desktop where that is possible."""

    def run() -> Optional[int]:
        code = run_hidden()
        return main() if code is None else code

    return run


# --- Private helpers ---


class _StartupInfo(ctypes.Structure):
    # subprocess.STARTUPINFO has no lpDesktop.
    _fields_ = (
        ("cb", wintypes.DWORD),
        ("lpReserved", wintypes.LPWSTR),
        ("lpDesktop", wintypes.LPWSTR),
        ("lpTitle", wintypes.LPWSTR),
        ("position_and_size", wintypes.DWORD * 7),
        ("dwFlags", wintypes.DWORD),
        ("wShowWindow", wintypes.WORD),
        ("cbReserved2", wintypes.WORD),
        ("lpReserved2", ctypes.c_void_p),
        ("standard_handles", wintypes.HANDLE * 3),
    )


class _ProcessInformation(ctypes.Structure):
    _fields_ = (
        ("hProcess", wintypes.HANDLE),
        ("hThread", wintypes.HANDLE),
        ("dwProcessId", wintypes.DWORD),
        ("dwThreadId", wintypes.DWORD),
    )


def _run_on(desktop: str) -> Optional[int]:
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.GetStdHandle.restype = wintypes.HANDLE
    startup = _StartupInfo(lpDesktop=f"winsta0\\{desktop}", dwFlags=STARTF_USESTDHANDLES)
    startup.cb = ctypes.sizeof(startup)
    for index, handle_id in enumerate((-10, -11, -12)):  # stdin, stdout, stderr
        handle = kernel.GetStdHandle(handle_id)
        if handle and handle != wintypes.HANDLE(-1).value:
            os.set_handle_inheritable(handle, True)
            startup.standard_handles[index] = handle
    process = _ProcessInformation()
    command = ctypes.create_unicode_buffer(subprocess.list2cmdline(_command()))
    for stream in (sys.stdout, sys.stderr):
        if stream is not None:
            stream.flush()
    if not kernel.CreateProcessW(
        *(sys.executable, command, None, None, True, 0, None, None),
        *(ctypes.byref(startup), ctypes.byref(process)),
    ):
        return None
    kernel.CloseHandle(wintypes.HANDLE(process.hThread))
    handle = wintypes.HANDLE(process.hProcess)
    try:
        while True:
            try:
                # In steps: Python handles Ctrl+C only between them.
                if kernel.WaitForSingleObject(handle, 200) != WAIT_TIMEOUT:
                    break
            except KeyboardInterrupt:
                pass  # the other process gets it too, cleans up and ends
        code = wintypes.DWORD()
        kernel.GetExitCodeProcess(handle, ctypes.byref(code))
        return code.value
    finally:
        kernel.CloseHandle(handle)


def _command() -> List[str]:
    """This Python command again. The options are the ones the test tools are started with."""
    options = ["-B"] if sys.dont_write_bytecode else []
    if sys.flags.utf8_mode:
        options += ["-X", "utf8"]
    return [sys.executable, *options, *sys.argv]
