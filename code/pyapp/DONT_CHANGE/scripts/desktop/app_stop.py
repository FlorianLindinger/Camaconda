"""Shared shutdown signal handlers for folder launches and compiled Windows apps."""

from __future__ import annotations

import os
import sys
import threading
from pathlib import Path
from types import FrameType
from typing import Callable, Optional


def confirm_keyboard_interrupt(program_name: str) -> bool:
    """Ask through Windows UI, avoiding reentrant stdin/stdout operations inside a signal handler."""
    if os.name != "nt":
        return True  # The managed launcher is Windows-only; do not strand a direct non-Windows run.
    import ctypes
    from ctypes import wintypes

    user = ctypes.WinDLL("user32", use_last_error=True)
    user.MessageBoxW.argtypes = [wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.UINT]
    answer = user.MessageBoxW(None, f"Stop {program_name}?", program_name, 4 | 0x20 | 0x100 | 0x10000)
    if not answer:
        raise ctypes.WinError(ctypes.get_last_error())
    return answer == 6  # IDYES; No is the default button.


def install_keyboard_interrupt_policy(
    action: str,
    program_name: str,
    stop_request: str = "",
    *,
    on_interrupt: Optional[Callable[[], None]] = None,
    confirm: Callable[[str], bool] = confirm_keyboard_interrupt,
) -> None:
    """Apply Ctrl+C policy before app code; explicit Stop requests bypass ignore/confirmation.

    Only SIGINT is handled: explicit raise KeyboardInterrupt and app-installed handlers retain
    their normal meaning. A second Ctrl+C while the native dialog is open does not open another.
    """
    import signal

    if action == "interrupt" and on_interrupt is None:
        signal.signal(signal.SIGINT, signal.default_int_handler)
        return
    if action not in ("interrupt", "ignore", "confirm"):
        raise ValueError("Unknown keyboard_interrupt_action: " + action)
    prompting = False

    def interrupt() -> None:
        if on_interrupt is not None:
            on_interrupt()
        raise KeyboardInterrupt

    def handle(_signum: int, _frame: Optional[FrameType]) -> None:
        nonlocal prompting
        if action == "interrupt" or (stop_request and Path(stop_request).is_file()):
            interrupt()
        if action == "ignore" or prompting:
            return
        prompting = True
        try:
            try:
                confirmed = confirm(program_name)
            except OSError:
                confirmed = True  # A failed dialog must not make it impossible to interrupt.
            if confirmed:
                interrupt()
        finally:
            prompting = False

    signal.signal(signal.SIGINT, handle)


def install_windows_stop_handlers(cleanup: Callable[[], None]) -> None:
    """Run on_stop when the console closes or the user ends the Windows session."""
    if os.name == "nt":
        try:
            import ctypes

            def on_close(event: int) -> int:
                # 2 = CTRL_CLOSE_EVENT (the window's X), 5/6 = sign-out/shutdown (only delivered to
                # processes without a GUI): Windows ends this process a few seconds after this
                # returns, so the callbacks run here, in the handler's own thread.
                if event in (2, 5, 6):
                    cleanup()
                return 0

            global _close_handler
            _close_handler = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_uint)(on_close)
            ctypes.windll.kernel32.SetConsoleCtrlHandler(_close_handler, True)
        except Exception:  # noqa: S110 - nothing to report to the app; on_stop then covers Stop and Ctrl+C
            pass
        watch_session_end(cleanup)


_close_handler: Optional[object] = None  # kept referenced: ctypes would free a collected callback


def watch_session_end(cleanup: Callable[[], None]) -> None:
    """Run the on_stop callbacks when Windows signs out or shuts down, for apps with or without a GUI.

    Windows announces the end of the session to every top-level window (WM_ENDSESSION) and ends the
    process about five seconds later, so a hidden window of this process listens. While the
    callbacks run, Windows lists the app as "saving" on its shutdown screen.
    """

    def run() -> None:
        import ctypes
        from ctypes import wintypes

        user = ctypes.WinDLL("user32", use_last_error=True)
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        procedure_type = ctypes.WINFUNCTYPE(
            ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM
        )

        class WindowClass(ctypes.Structure):
            _fields_ = (
                ("style", wintypes.UINT),
                ("lpfnWndProc", procedure_type),
                ("cbClsExtra", ctypes.c_int),
                ("cbWndExtra", ctypes.c_int),
                ("hInstance", wintypes.HINSTANCE),
                ("hIcon", wintypes.HICON),
                ("hCursor", wintypes.HANDLE),
                ("hbrBackground", wintypes.HBRUSH),
                ("lpszMenuName", wintypes.LPCWSTR),
                ("lpszClassName", wintypes.LPCWSTR),
            )

        user.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        user.DefWindowProcW.restype = ctypes.c_ssize_t
        user.RegisterClassW.argtypes = [ctypes.POINTER(WindowClass)]
        user.CreateWindowExW.restype = wintypes.HWND
        user.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD]
        user.CreateWindowExW.argtypes += [ctypes.c_int] * 4
        user.CreateWindowExW.argtypes += [wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, ctypes.c_void_p]
        user.ShutdownBlockReasonCreate.argtypes = [wintypes.HWND, wintypes.LPCWSTR]
        user.ShutdownBlockReasonDestroy.argtypes = [wintypes.HWND]
        user.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
        user.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
        kernel.GetModuleHandleW.restype = wintypes.HMODULE

        def procedure(hwnd: int, message: int, wparam: int, lparam: int) -> int:
            if message == 0x0011:  # WM_QUERYENDSESSION: never refuse the end of the session
                return 1
            if message == 0x0016 and wparam:  # WM_ENDSESSION, and it really ends
                user.ShutdownBlockReasonCreate(hwnd, "Saving ...")
                try:
                    cleanup()
                finally:
                    user.ShutdownBlockReasonDestroy(hwnd)
                return 0
            return user.DefWindowProcW(hwnd, message, wparam, lparam)

        callback = procedure_type(procedure)  # referenced for the thread's lifetime
        window_class = WindowClass()
        window_class.lpfnWndProc = callback
        window_class.hInstance = kernel.GetModuleHandleW(None)
        window_class.lpszClassName = "PyAppSessionEnd"
        user.RegisterClassW(ctypes.byref(window_class))
        # A hidden top-level window: message-only windows do not receive the session broadcasts.
        if not user.CreateWindowExW(0, "PyAppSessionEnd", "", 0, 0, 0, 0, 0, None, None, window_class.hInstance, None):
            return
        message = wintypes.MSG()
        while user.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
            user.DispatchMessageW(ctypes.byref(message))

    threading.Thread(target=run, name="PyApp session end", daemon=True).start()


def run_stop_callbacks() -> None:
    """Run the callbacks main.py registered with pyapp_api.on_stop (after a requested stop)."""
    app_api = sys.modules.get("pyapp.DONT_CHANGE.app_api") or sys.modules.get("pyapp_api")
    if app_api is not None and hasattr(app_api, "_run_stop_callbacks"):
        app_api._run_stop_callbacks()
