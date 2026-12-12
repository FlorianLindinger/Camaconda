"""The Windows side of the browser terminal: the pseudoconsole that runs the command, and windows.

PseudoConsole starts the command in a ConPTY session (Windows 10 1809+); the window functions
find a top-level window by its title or program and bring it to the front.
"""

from __future__ import annotations

import contextlib
import ctypes
import msvcrt
import os
import subprocess
import threading
from ctypes import wintypes
from pathlib import Path
from typing import Dict, List, Optional, Set

kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
user32 = ctypes.WinDLL("user32", use_last_error=True)

EXTENDED_STARTUPINFO_PRESENT = 0x00080000
CREATE_UNICODE_ENVIRONMENT = 0x00000400
STARTF_USESTDHANDLES = 0x00000100
PROC_THREAD_ATTRIBUTE_PSEUDOCONSOLE = 0x00020016
INFINITE = 0xFFFFFFFF
WAIT_OBJECT_0 = 0
SW_RESTORE = 9
VK_MENU = 0x12  # Alt
KEYEVENTF_KEYUP = 0x0002
MB_ICONERROR = 0x10


class COORD(ctypes.Structure):
    _fields_ = (("X", wintypes.SHORT), ("Y", wintypes.SHORT))


class STARTUPINFOW(ctypes.Structure):
    _fields_ = (
        ("cb", wintypes.DWORD),
        ("lpReserved", wintypes.LPWSTR),
        ("lpDesktop", wintypes.LPWSTR),
        ("lpTitle", wintypes.LPWSTR),
        ("dwX", wintypes.DWORD),
        ("dwY", wintypes.DWORD),
        ("dwXSize", wintypes.DWORD),
        ("dwYSize", wintypes.DWORD),
        ("dwXCountChars", wintypes.DWORD),
        ("dwYCountChars", wintypes.DWORD),
        ("dwFillAttribute", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("wShowWindow", wintypes.WORD),
        ("cbReserved2", wintypes.WORD),
        ("lpReserved2", ctypes.c_void_p),
        ("hStdInput", wintypes.HANDLE),
        ("hStdOutput", wintypes.HANDLE),
        ("hStdError", wintypes.HANDLE),
    )


class STARTUPINFOEXW(ctypes.Structure):
    _fields_ = (("StartupInfo", STARTUPINFOW), ("lpAttributeList", ctypes.c_void_p))


class PROCESS_INFORMATION(ctypes.Structure):
    _fields_ = (
        ("hProcess", wintypes.HANDLE),
        ("hThread", wintypes.HANDLE),
        ("dwProcessId", wintypes.DWORD),
        ("dwThreadId", wintypes.DWORD),
    )


kernel32.CreatePipe.argtypes = [
    ctypes.POINTER(wintypes.HANDLE),
    ctypes.POINTER(wintypes.HANDLE),
    ctypes.c_void_p,
    wintypes.DWORD,
]
kernel32.CreatePipe.restype = wintypes.BOOL
kernel32.CreatePseudoConsole.argtypes = [
    COORD,
    wintypes.HANDLE,
    wintypes.HANDLE,
    wintypes.DWORD,
    ctypes.POINTER(wintypes.HANDLE),
]
kernel32.CreatePseudoConsole.restype = ctypes.c_long  # HRESULT
kernel32.ResizePseudoConsole.argtypes = [wintypes.HANDLE, COORD]
kernel32.ResizePseudoConsole.restype = ctypes.c_long
kernel32.ClosePseudoConsole.argtypes = [wintypes.HANDLE]
kernel32.ClosePseudoConsole.restype = None
kernel32.InitializeProcThreadAttributeList.argtypes = [
    ctypes.c_void_p,
    wintypes.DWORD,
    wintypes.DWORD,
    ctypes.POINTER(ctypes.c_size_t),
]
kernel32.InitializeProcThreadAttributeList.restype = wintypes.BOOL
kernel32.UpdateProcThreadAttribute.argtypes = [
    ctypes.c_void_p,
    wintypes.DWORD,
    ctypes.c_size_t,
    ctypes.c_void_p,
    ctypes.c_size_t,
    ctypes.c_void_p,
    ctypes.c_void_p,
]
kernel32.UpdateProcThreadAttribute.restype = wintypes.BOOL
kernel32.DeleteProcThreadAttributeList.argtypes = [ctypes.c_void_p]
kernel32.DeleteProcThreadAttributeList.restype = None
kernel32.CreateProcessW.argtypes = [
    wintypes.LPCWSTR,
    wintypes.LPWSTR,
    ctypes.c_void_p,
    ctypes.c_void_p,
    wintypes.BOOL,
    wintypes.DWORD,
    ctypes.c_void_p,
    wintypes.LPCWSTR,
    ctypes.c_void_p,
    ctypes.POINTER(PROCESS_INFORMATION),
]
kernel32.CreateProcessW.restype = wintypes.BOOL
kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
kernel32.WaitForSingleObject.restype = wintypes.DWORD
kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
kernel32.GetExitCodeProcess.restype = wintypes.BOOL
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
kernel32.CloseHandle.restype = wintypes.BOOL
kernel32.SetConsoleCtrlHandler.argtypes = [ctypes.c_void_p, wintypes.BOOL]
kernel32.SetConsoleCtrlHandler.restype = wintypes.BOOL
kernel32.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
kernel32.TerminateProcess.restype = wintypes.BOOL

WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
user32.EnumWindows.argtypes = [WNDENUMPROC, wintypes.LPARAM]
user32.EnumWindows.restype = wintypes.BOOL
user32.IsWindowVisible.argtypes = [wintypes.HWND]
user32.IsWindowVisible.restype = wintypes.BOOL
user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
user32.GetWindowTextLengthW.restype = ctypes.c_int
user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetWindowTextW.restype = ctypes.c_int
user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
user32.ShowWindow.restype = wintypes.BOOL
user32.IsIconic.argtypes = [wintypes.HWND]
user32.IsIconic.restype = wintypes.BOOL
user32.SetForegroundWindow.argtypes = [wintypes.HWND]
user32.SetForegroundWindow.restype = wintypes.BOOL
user32.keybd_event.argtypes = [wintypes.BYTE, wintypes.BYTE, wintypes.DWORD, ctypes.c_size_t]
user32.keybd_event.restype = None
user32.MessageBoxW.argtypes = [wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.UINT]
user32.MessageBoxW.restype = ctypes.c_int
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user32.GetWindowThreadProcessId.restype = wintypes.DWORD
kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
kernel32.OpenProcess.restype = wintypes.HANDLE
kernel32.QueryFullProcessImageNameW.argtypes = [
    wintypes.HANDLE,
    wintypes.DWORD,
    wintypes.LPWSTR,
    ctypes.POINTER(wintypes.DWORD),
]
kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000


class PseudoConsole:
    """A ConPTY session running one command. read()/write() carry UTF-8 text with VT sequences."""

    def __init__(
        self, command: List[str], env: Dict[str, str], columns: int, rows: int, cwd: Optional[str] = None
    ) -> None:
        input_read, input_write = wintypes.HANDLE(), wintypes.HANDLE()
        output_read, output_write = wintypes.HANDLE(), wintypes.HANDLE()
        _check(kernel32.CreatePipe(ctypes.byref(input_read), ctypes.byref(input_write), None, 0), "CreatePipe")
        _check(kernel32.CreatePipe(ctypes.byref(output_read), ctypes.byref(output_write), None, 0), "CreatePipe")
        self._console = wintypes.HANDLE()
        result = kernel32.CreatePseudoConsole(
            COORD(columns, rows), input_read, output_write, 0, ctypes.byref(self._console)
        )
        # The pseudoconsole holds its own copies of its ends of the pipes.
        kernel32.CloseHandle(input_read)
        kernel32.CloseHandle(output_write)
        if result != 0:
            kernel32.CloseHandle(input_write)
            kernel32.CloseHandle(output_read)
            raise OSError(f"CreatePseudoConsole failed (HRESULT 0x{result & 0xFFFFFFFF:08X}); Windows 10 1809+ needed")
        # File descriptors make reading and writing plain os.read/os.write calls; closing them
        # closes the handles.
        self._input = msvcrt.open_osfhandle(input_write.value or 0, os.O_WRONLY | os.O_BINARY)
        self._output = msvcrt.open_osfhandle(output_read.value or 0, os.O_RDONLY | os.O_BINARY)
        self._closed = False
        self._write_lock = threading.Lock()
        self.process = self._start(command, env, cwd)

    def _start(self, command: List[str], env: Dict[str, str], cwd: Optional[str]) -> int:
        size = ctypes.c_size_t()
        kernel32.InitializeProcThreadAttributeList(None, 1, 0, ctypes.byref(size))  # asks for the size
        attributes = ctypes.create_string_buffer(size.value)
        _check(
            kernel32.InitializeProcThreadAttributeList(attributes, 1, 0, ctypes.byref(size)),
            "InitializeProcThreadAttributeList",
        )
        try:
            # The attribute's value is the HPCON itself, not a pointer to it.
            _check(
                kernel32.UpdateProcThreadAttribute(
                    attributes,
                    0,
                    PROC_THREAD_ATTRIBUTE_PSEUDOCONSOLE,
                    self._console.value,
                    ctypes.sizeof(wintypes.HANDLE),
                    None,
                    None,
                ),
                "UpdateProcThreadAttribute",
            )
            startup = STARTUPINFOEXW()
            startup.StartupInfo.cb = ctypes.sizeof(STARTUPINFOEXW)
            # Empty standard handles: without them the child would use this host's (a log file),
            # because Windows hands a redirected parent's handles on even to a pseudoconsole child.
            # Left empty, the console attaches its own input and output.
            startup.StartupInfo.dwFlags = STARTF_USESTDHANDLES
            startup.lpAttributeList = ctypes.cast(attributes, ctypes.c_void_p)
            info = PROCESS_INFORMATION()
            # Processes inherit "ignore Ctrl+C" from their parent (some shells and launchers set
            # it); the command must react to the Ctrl+C typed in the page like in a console window.
            kernel32.SetConsoleCtrlHandler(None, False)
            command_line = ctypes.create_unicode_buffer(subprocess.list2cmdline(command))
            environment = ctypes.create_unicode_buffer(_environment_block(env))
            _check(
                kernel32.CreateProcessW(
                    None,
                    command_line,
                    None,
                    None,
                    False,
                    EXTENDED_STARTUPINFO_PRESENT | CREATE_UNICODE_ENVIRONMENT,
                    ctypes.cast(environment, ctypes.c_void_p),
                    cwd,
                    ctypes.byref(startup),
                    ctypes.byref(info),
                ),
                "CreateProcessW",
            )
        finally:
            kernel32.DeleteProcThreadAttributeList(attributes)
        kernel32.CloseHandle(info.hThread)
        self.pid = int(info.dwProcessId)
        return int(info.hProcess or 0)

    def read(self) -> bytes:
        """The next output (blocking); b"" once the pseudoconsole is closed."""
        try:
            return os.read(self._output, 65536)
        except OSError:  # broken pipe: the pseudoconsole is gone
            return b""

    def write(self, data: bytes) -> None:
        """Send keyboard input (UTF-8, VT sequences for special keys)."""
        with self._write_lock:
            if self._closed:
                return
            view = memoryview(data)
            while view:
                written = os.write(self._input, view[:65536])
                view = view[written:]

    def resize(self, columns: int, rows: int) -> None:
        columns = max(2, min(columns, 1000))
        rows = max(2, min(rows, 500))
        if not self._closed:
            kernel32.ResizePseudoConsole(self._console, COORD(columns, rows))

    def wait(self, timeout: Optional[float] = None) -> Optional[int]:
        """The command's exit code, or None while it still runs after timeout seconds."""
        milliseconds = INFINITE if timeout is None else int(timeout * 1000)
        if kernel32.WaitForSingleObject(self.process, milliseconds) != WAIT_OBJECT_0:
            return None
        code = wintypes.DWORD()
        kernel32.GetExitCodeProcess(self.process, ctypes.byref(code))
        return code.value

    def close(self) -> None:
        """Close the pseudoconsole: its processes get CTRL_CLOSE_EVENT, like a closed console window.

        On older Windows 10, ClosePseudoConsole waits until its last output was read, so read()
        must keep running in another thread meanwhile.
        """
        with self._write_lock:
            if self._closed:
                return
            self._closed = True
            with contextlib.suppress(OSError):
                os.close(self._input)
        kernel32.ClosePseudoConsole(self._console)


# ---------------------------------------------------------------- windows


def window_with_title_containing(text: str) -> int:
    """A visible top-level window whose title contains text (a browser adds its own name), or 0."""
    found: List[int] = []

    def visit(hwnd: int, _: int) -> bool:
        if user32.IsWindowVisible(hwnd) and text in _window_title(hwnd):
            found.append(hwnd)
            return False
        return True

    user32.EnumWindows(WNDENUMPROC(visit), 0)
    return found[0] if found else 0


def window_of_program(title_part: str, images: Set[str]) -> int:
    """A visible top-level window of one of these programs whose title contains title_part, or 0."""
    found: List[int] = []
    wanted = title_part.lower()

    def visit(hwnd: int, _: int) -> bool:
        if (
            user32.IsWindowVisible(hwnd)
            and wanted in _window_title(hwnd).lower()
            and _program_of_window(hwnd) in images
        ):
            found.append(hwnd)
            return False
        return True

    user32.EnumWindows(WNDENUMPROC(visit), 0)
    return found[0] if found else 0


def bring_to_front(hwnd: int) -> None:
    """Restore and activate the browser window that shows the new tab.

    Windows lets only the foreground process activate windows; this host runs hidden, so the
    browser would at most flash in the taskbar. A short Alt key press lifts that lock for the
    next SetForegroundWindow, as when the user clicks.
    """
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, SW_RESTORE)
    if user32.SetForegroundWindow(hwnd):
        return
    user32.keybd_event(VK_MENU, 0, 0, 0)
    user32.keybd_event(VK_MENU, 0, KEYEVENTF_KEYUP, 0)
    user32.SetForegroundWindow(hwnd)


# --- Private helpers ---


def _check(ok: object, what: str) -> None:
    if not ok:
        raise ctypes.WinError(ctypes.get_last_error(), what)


def _environment_block(env: Dict[str, str]) -> str:
    """CreateProcessW's environment: NAME=value strings, sorted case-insensitively as Windows expects."""
    items = sorted(env.items(), key=lambda item: item[0].upper())
    return "".join(f"{key}={value}\0" for key, value in items) + "\0"


def _window_title(hwnd: int) -> str:
    length = user32.GetWindowTextLengthW(hwnd)
    buffer = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, buffer, length + 1)
    return buffer.value


def _program_of_window(hwnd: int) -> str:
    """The lower-case file name of the program that owns the window ("" if it cannot be read)."""
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
    if not handle:
        return ""
    try:
        size = wintypes.DWORD(1024)
        buffer = ctypes.create_unicode_buffer(size.value)
        if not kernel32.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(size)):
            return ""
        return Path(buffer.value).name.lower()
    finally:
        kernel32.CloseHandle(handle)
