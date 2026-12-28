"""What can end or hide a running app: Stop, the time limit, the tray and closing its window."""

from __future__ import annotations

import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import TYPE_CHECKING, Any, Callable, List, Optional, Union

from pyapp.DONT_CHANGE import pyapp_settings as paths
from pyapp.DONT_CHANGE.scripts.diagnostics import note_ignored
from pyapp.DONT_CHANGE.scripts.runtime.run_outcome import duration_text, log_note
from pyapp.DONT_CHANGE.scripts.standalone.processes import process_tree, terminate_tree

# Popen became subscriptable in 3.9; runtime inspection (typing.get_type_hints) on 3.8 uses the class.
if TYPE_CHECKING:
    BinaryProcess = subprocess.Popen[bytes]
else:
    BinaryProcess = subprocess.Popen


def end_started_app(child: Optional[BinaryProcess]) -> None:
    """End an app this watchdog started but can no longer supervise, with its child processes.

    Without this, a watchdog error after the start would leave the app running unregistered, so
    Stop could not find it and a retry would start a second copy. The process tree is used, not
    the job: the watchdog is in the job itself and must survive to report the error.
    """
    if child is None or child.poll() is not None:
        return
    try:
        terminate_tree(child.pid)
        child.wait(timeout=10)
    except Exception:
        note_ignored("end the app after a watchdog error")


def stop_this_run(child: Optional[BinaryProcess], run_dir: Path, timeout: float, marker: str) -> None:
    """Stop only this run, keeping the watchdog alive to report and unregister it.

    marker: the file written into the run folder first, which tells the rest of the watchdog why
    the app ended (STOP_REQUEST_FILE_NAME: quietly; TIMEOUT_FILE_NAME: as a failure). The app is
    asked to close like with the Stop shortcut and terminated after timeout seconds.
    """
    if child is None or child.poll() is not None:
        return
    try:
        if timeout <= 0 or marker != paths.STOP_REQUEST_FILE_NAME:
            (run_dir / marker).write_text("stop", encoding="utf-8")
        if timeout > 0:
            from pyapp.DONT_CHANGE.scripts.runtime_state import ShutdownWait, request_close

            if marker == paths.STOP_REQUEST_FILE_NAME:
                wait = ShutdownWait(
                    {"pid": os.getpid(), "child": {"pid": child.pid}, "run_dir": str(run_dir)},
                    timeout,
                    print if sys.stdout is not None else None,
                )
                while child.poll() is None and wait.waiting():
                    time.sleep(0.05)
                if child.poll() is None:
                    end_started_app(child)
                return
            request_close({"pid": os.getpid(), "child": {"pid": child.pid}})
            try:
                child.wait(timeout=timeout)
                return
            except subprocess.TimeoutExpired:
                pass
        end_started_app(child)
    except Exception:
        note_ignored("stop this run")


def stop_from_tray(child: Optional[BinaryProcess], run_dir: Path, timeout: float) -> None:
    """The tray menu's Stop: like the Stop shortcut, for this run only."""
    stop_this_run(child, run_dir, timeout, paths.STOP_REQUEST_FILE_NAME)


def listen_for_tray_requests(
    settings: Union[ModuleType, SimpleNamespace],
    launch_mode: str,
    child: Optional[BinaryProcess],
    on_stop: Callable[[], None],
) -> List[Any]:
    """The jump list's "Minimize to tray": hide this run's window into the tray on request.

    scripts/actions/tray_program.py sets a named event per watchdog; this thread waits on it (no
    polling). All of the run's windows go behind one tray icon: the terminal and the app's own
    windows, or without a terminal just the app's windows. The browser terminal is left alone,
    since hiding the browser would hide every tab. Returns the list that collects the tray
    controllers it creates; the caller closes them at the end of the run.
    """
    created: List[Any] = []
    entries = settings.taskbar_jump_list
    tray_enabled = (
        entries.get("minimize_to_tray", "off") != "off" if isinstance(entries, dict) else "minimize_to_tray" in entries
    )
    if os.name != "nt" or launch_mode == "browser" or not tray_enabled:
        return created
    import ctypes
    from ctypes import wintypes

    from pyapp.DONT_CHANGE.scripts.standalone.system_tray import MinimizeToTray

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateEventW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]
    kernel.CreateEventW.restype = wintypes.HANDLE
    kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel.WaitForSingleObject.restype = wintypes.DWORD
    handle = kernel.CreateEventW(None, False, False, paths.TRAY_REQUEST_EVENT_NAME.format(pid=os.getpid()))
    if not handle:
        note_ignored("create the minimize-to-tray request event")
        return created

    def windows() -> List[int]:
        """The run's visible windows; the first one carries the tray icon."""
        from pyapp.DONT_CHANGE.scripts.desktop.windows_focus import app_windows

        found = app_windows(process_tree([child.pid])) if child is not None else []
        if launch_mode in ("conhost", "wt"):
            from pyapp.DONT_CHANGE.scripts.desktop.taskbar_status import terminal_window

            terminal = terminal_window() or 0
            found = ([terminal] if terminal else []) + [hwnd for hwnd in found if hwnd != terminal]
        return found

    def run() -> None:
        while kernel.WaitForSingleObject(handle, 0xFFFFFFFF) == 0:  # WAIT_OBJECT_0; the event resets itself
            try:
                found = windows()
                if not found:
                    continue
                hwnd = found[0]
                tray = next((t for t in created if t.target == hwnd and t.thread.is_alive()), None)
                if tray is None:
                    tray = MinimizeToTray(hwnd, settings.program_name, paths.ICON_PATH, on_stop, note_ignored)
                    tray.minimize_on_iconic = False  # an ordinary minimize stays ordinary
                    tray.notify = settings.notify_when_hidden_in_tray
                    tray.start()
                    created.append(tray)
                tray.extra_windows = found[1:]
                tray.request_minimize()
            except Exception:
                note_ignored("minimize to tray from the jump list")

    threading.Thread(target=run, name="PyApp tray requests", daemon=True).start()
    return created


def start_execution_timer(
    settings: Union[ModuleType, SimpleNamespace], child: Optional[BinaryProcess], run_dir: Path
) -> Optional[threading.Timer]:
    """execution_timeout_seconds: stop the run after that long; None when there is no limit."""
    seconds = getattr(settings, "execution_timeout_seconds", None)
    if seconds is None or child is None:
        return None
    timer = threading.Timer(
        float(seconds),
        stop_this_run,
        args=(child, run_dir, float(settings.stop_timeout_seconds), paths.TIMEOUT_FILE_NAME),
    )
    timer.daemon = True
    timer.start()
    return timer


def note_window_close(log_path: str, launch_mode: str, run_dir: Path, started: float) -> Optional[object]:
    """Write "Window closed with X" into the log when the user closes the terminal window.

    Closing a console window sends CTRL_CLOSE_EVENT to every process in it, this watchdog
    included, and Windows ends them all a few seconds later: nothing after that can run, so the
    note is written right in the handler. Returns the handler, which must stay referenced for the
    whole run (ctypes would free it otherwise).
    """
    if os.name != "nt" or launch_mode == "no_terminal" or not log_path:
        return None
    import ctypes

    def handle(event: int) -> int:
        # 2 = CTRL_CLOSE_EVENT. Stop ends a run on purpose (it writes the stop request first).
        if event == 2 and not (run_dir / paths.STOP_REQUEST_FILE_NAME).exists():
            log_note(
                log_path, f"Window closed with X after {duration_text(time.monotonic() - started)}; the app was ended."
            )
        return 0  # not handled: the next handler (Python's own) and Windows' default still run

    handler = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_uint)(handle)
    if not ctypes.windll.kernel32.SetConsoleCtrlHandler(handler, True):
        return None
    return handler
