# Step 4 of a start (see B/W.bat for steps 1-3). scripts/actions/start_program.py started this process in
# the chosen window. It stays alive for the whole run: it registers the run (so Stop can find it),
# starts code/main.py through scripts/runtime/script_wrapper.py with the app's Python, copies the app's output
# into the log, waits until the app ends, and then starts scripts/runtime/process_exit.py, which shows the
# result (report, crash log, sounds, notification). Read main() at the bottom first.
"""Own one application run: instance policy, logging, the app process and completion handling."""

from __future__ import annotations

import contextlib
import io
import json
import os
import re
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import TYPE_CHECKING, Any, Callable, Dict, List, Optional, Tuple, Union

# Last, so app modules named like standard-library modules (code/random.py, ...) cannot shadow them.
sys.path.append(str(Path(__file__).resolve().parents[4]))
from pyapp.DONT_CHANGE import pyapp_settings as paths
from pyapp.DONT_CHANGE.scripts.app_data import installed_data, settings_defaults, settings_file
from pyapp.DONT_CHANGE.scripts.config import app_version_text, main_script_path
from pyapp.DONT_CHANGE.scripts.config import settings as load_settings
from pyapp.DONT_CHANGE.scripts.console_tools import (
    print_info,
    set_terminal_app_id,
    set_terminal_icon,
    set_terminal_title,
)
from pyapp.DONT_CHANGE.scripts.diagnostics import note_ignored
from pyapp.DONT_CHANGE.scripts.instance_policy import decide
from pyapp.DONT_CHANGE.scripts.launcher_ui import (
    OUTPUT_LOG_SUFFIX,
    get_log_folder_path,
    get_log_path,
    set_settings_colors,
)
from pyapp.DONT_CHANGE.scripts.runtime._pyapp_exit import (
    EXIT_MODE_FOR_WRAPPER_EXIT,
    ExitMode,
    exit_code_is_success,
)
from pyapp.DONT_CHANGE.scripts.runtime_state import ProcessRegistry, clean_python_environment, unique_log_path
from pyapp.DONT_CHANGE.scripts.standalone.file_tools import atomic_json, make_abs_path_relative_to_file
from pyapp.DONT_CHANGE.scripts.standalone.processes import (
    create_own_job,
    exit_code_looks_like_interpreter_crash,
    job_process_ids,
    own_job_name,
    process_tree,
    terminate_tree,
)

# Popen became subscriptable in 3.9; runtime inspection (typing.get_type_hints) on 3.8 uses the class.
if TYPE_CHECKING:
    from pyapp.DONT_CHANGE.scripts.standalone.system_tray import MinimizeToTray

    BinaryProcess = subprocess.Popen[bytes]
else:
    BinaryProcess = subprocess.Popen


def app_working_folder(settings: Union[ModuleType, SimpleNamespace], script: str) -> str:
    """An explicit directory wins; otherwise retain the existing shortcut/script-folder choice."""
    configured = getattr(settings, "working_directory", "")
    if configured:
        folder = make_abs_path_relative_to_file(configured, paths.DEV_SETTINGS_PATH)
        if not Path(folder).is_dir():
            raise FileNotFoundError(f'working_directory does not exist or is not a folder: "{folder}"')
        return folder
    if settings.use_shortcut_start_folder:
        return os.environ.get("PYAPP_START_DIR", str(Path.cwd()))
    return str(Path(script).parent)


def venv_interpreter(exe: str) -> Tuple[str, Dict[str, str]]:
    """The interpreter that runs `exe`, a venv's python.exe, without its redirector process.

    A venv's Scripts\\python.exe only starts the base python.exe with __PYVENV_LAUNCHER__ set to its
    own path and waits for it. Doing that here saves a process start; the app sees the same
    sys.executable, sys.prefix and sys.path, and Python removes the variable at startup.
    Returns (exe, {}) unless pyvenv.cfg names this launcher's own CPython as the venv's base.
    """
    path = Path(exe)
    unchanged: Tuple[str, Dict[str, str]] = (exe, {})
    if path.name.lower() != "python.exe" or path.parent.name.lower() != "scripts":
        return unchanged
    config: Dict[str, str] = {}
    try:
        for line in (path.parent.parent / "pyvenv.cfg").read_text(encoding="utf-8").splitlines():
            key, separator, value = line.partition("=")
            if separator:
                config[key.strip().lower()] = value.strip()
    except OSError:
        return unchanged
    home = config.get("home", "")
    if not home or config.get("implementation", "CPython").lower() != "cpython":
        return unchanged
    # Only the launcher's own interpreter is known to be the one the redirector would start.
    base = str(Path(home, "python.exe"))
    if os.path.normcase(os.path.realpath(base)) != os.path.normcase(os.path.realpath(sys.executable)):
        return unchanged
    return base, {"__PYVENV_LAUNCHER__": str(path)}


def app_environment(
    settings: Union[ModuleType, SimpleNamespace], has_terminal: bool, log_path: str, app_id: str
) -> Dict[str, str]:
    """Build the app's public environment without creating the folders its paths describe."""
    env = clean_python_environment()
    for key in list(env):
        if key.startswith("PYAPP_"):
            env.pop(key)
    env.update(settings.main_environment)
    if os.environ.get("CRASH_RECOVERY") == "1":
        env["CRASH_RECOVERY"] = "1"
    script_directory = not settings.use_shortcut_start_folder
    if getattr(settings, "working_directory", ""):
        main_script = main_script_path(settings)
        script_directory = os.path.normcase(app_working_folder(settings, main_script)) == os.path.normcase(
            str(Path(main_script).parent)
        )
    installed = installed_data(settings)
    env["APP_VERSION"] = app_version_text(settings) or ""
    env.update(
        PROGRAM_NAME=settings.program_name,
        ICON_PATH=paths.ICON_PATH,
        SUCCESS_ICON_PATH=paths.SUCCESS_ICON_PATH,
        FAILURE_ICON_PATH=paths.FAILURE_ICON_PATH,
        SETTINGS_ICON_PATH=paths.SETTINGS_ICON_PATH,
        LOG_ICON_PATH=paths.LOG_ICON_PATH,
        CRASH_LOG_ICON_PATH=paths.CRASH_LOG_ICON_PATH,
        OPEN_CODE_ICON_PATH=paths.OPEN_CODE_ICON_PATH,
        TITLE_AFTER_SUCCESS=settings.title_after_success,
        TITLE_AFTER_FAILURE=settings.title_after_failure,
        USER_SETTINGS_PATH=settings_file(
            settings.user_settings_path, installed, developer_file=paths.DEV_SETTINGS_PATH
        ),
        LOG_DIR=str(Path(log_path).parent) if log_path else "",
        CRASH_LOG_DIR=(
            get_log_folder_path(
                settings.crash_log_path,
                settings.crash_log_path_is_relative_to_start_folder_if_relative,
                folder=installed / "crash logs" if installed is not None else None,
            )
            or ""
        )
        if settings.enable_crash_log
        else "",
        PROJECT_DIR=str(Path(paths.BACKEND_DIR).parents[1]),
        START_DIR=os.environ.get("PYAPP_START_DIR", str(Path.cwd())),
        PROGRAM_HAS_TERMINAL="1" if has_terminal else "0",
        LOG_PATH=log_path,
        APP_ID=app_id,
        WDIR_IS_SCRIPT_DIR=str(int(script_directory)),
        CLOSE_AFTER_FAILURE="1" if settings.close_after_failure else "0",
        CLOSE_AFTER_SUCCESS="1" if settings.close_after_success else "0",
    )
    jump_list_icons = Path(paths.DEFAULT_ICON_DIR)
    env.update(
        {
            f"JUMP_LIST_{entry.upper()}_ICON_PATH": str(jump_list_icons / f"{entry}.ico")
            for entry in paths.JUMP_LIST_ICON_SOURCES
        }
    )
    # Without a real console, Qt (PySide6/PyQt) sends its messages, including the reason for a
    # qFatal() crash, to the debugger output instead of stderr, so they never reach the log.
    env.setdefault("QT_FORCE_STDERR_LOGGING", "1")
    return env


LAUNCH_MODE_NAMES = {
    "wt": "Windows Terminal",
    "conhost": "the classic console",
    "browser": "the browser terminal",
    "no_terminal": "no terminal",
}


def log_note(log_path: str, text: str) -> None:
    """Append one marked line about the run to the log, e.g. how it ended; never raises.

    The lines start with "----" and the time, so they stand out from the app's own prints.
    """
    if not log_path:
        return
    try:
        Path(log_path).parent.mkdir(parents=True, exist_ok=True)
        with Path(log_path).open("a", encoding="utf-8") as stream:
            stream.write(f"---- {time.strftime('%Y-%m-%d %H:%M:%S')}  {text}\n")
    except OSError:
        note_ignored("write a run note into the log")


LOG_NOTE = re.compile(r"---- \d{4}-\d\d-\d\d \d\d:\d\d:\d\d  ")


def remove_log_without_prints(log_path: str) -> bool:
    """Delete the log if it holds nothing but the launcher's own notes (log_note); True if it did."""
    try:
        with Path(log_path).open(encoding="utf-8", errors="replace") as stream:
            if not all(LOG_NOTE.match(line) for line in stream):
                return False
        Path(log_path).unlink()
        return True
    except OSError:
        note_ignored("remove a log without prints")
        return False


def duration_text(seconds: float) -> str:
    """3.2 s, 2 min 10 s, 1 h 5 min."""
    if seconds < 60:
        return f"{seconds:.1f} s"
    minutes, seconds = divmod(int(seconds), 60)
    if minutes < 60:
        return f"{minutes} min {seconds} s"
    hours, minutes = divmod(minutes, 60)
    return f"{hours} h {minutes} min"


def exit_summary(run_dir: Path, mode: int) -> Dict[str, Any]:
    """Read the small outcome first, falling back for late background errors and old wrappers."""
    with contextlib.suppress(OSError, ValueError):
        result = json.loads((run_dir / "result.json").read_text(encoding="utf-8"))
        if (
            isinstance(result, dict)
            and result.get("kind")
            and EXIT_MODE_FOR_WRAPPER_EXIT.get(result.get("wrapper_exit_code", -1)) == mode
        ):
            return result
    if mode != ExitMode.SUCCESS:
        with contextlib.suppress(OSError, ValueError):
            report = json.loads((run_dir / "traceback.json").read_text(encoding="utf-8"))
            if isinstance(report, dict):
                return report
    return {}


def end_note(mode: int, run_dir: Path, native: Optional[int], seconds: float, hard_exit: bool = False) -> str:
    """How the run ended, in words, for the log: normal end, exit code, error, Ctrl+C, Stop, crash.

    ``hard_exit``: a success with exit code 0 but without the wrapper's report, e.g. os._exit(0).
    """
    after = f"after {duration_text(seconds)}"
    if (run_dir / paths.STOP_REQUEST_FILE_NAME).exists():
        return f"Stopped by the Stop shortcut (or a replacing start) {after}."
    if (run_dir / paths.TIMEOUT_FILE_NAME).exists():
        return f"Stopped by execution_timeout_seconds {after}."
    if mode == ExitMode.SUCCESS:
        if hard_exit:
            return f"Ended with exit code 0 {after} but without the launcher's report, e.g. os._exit(0): counted as a normal end."
        outcome = exit_summary(run_dir, mode)
        if outcome.get("kind") == "SystemExit":
            return f"Ended with sys.exit({outcome.get('system_exit_code')!r}) {after}."
        return f"Ended normally {after} (exit code 0)."
    if mode == ExitMode.NO_REPORT:
        code = (native or 0) & 0xFFFFFFFF
        return f"Python ended without finishing its report {after}: exit code {code} ({code:#010x}), e.g. a hard crash, a forced end or os._exit()."
    report = exit_summary(run_dir, mode)
    kind = report.get("kind", report.get("exception_type", ""))
    if kind == "KeyboardInterrupt":
        return f"Stopped with Ctrl+C {after}."
    if kind == "SystemExit":
        return f"Ended with sys.exit({report.get('system_exit_code')!r}) {after}."
    if report.get("summary"):
        return f"Ended with an error {after}: {report['summary']}"
    if kind:
        chain = report.get("chain") or [{}]
        lines = [line for line in (chain[-1].get("exception_only") or []) if line.strip()]
        return f"Ended with an error {after}: " + (lines[-1].strip() if lines else kind)
    return f"Ended with a problem in the launcher {after}; see the crash log."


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


def acknowledge(run_dir: Path, **payload: object) -> None:
    """Atomically publish watchdog startup status for the waiting launcher."""
    atomic_json(run_dir / "startup.json", payload)


def wait_for_launcher(run_dir: Path, poll_seconds: float = 0.01) -> bool:
    """Wait for start_program.py's decision when it started this watchdog early; True: run the app.

    start_program.py starts the no-terminal watchdog before checking the settings and the
    environment (PrestartedWatchdog), so this process's start overlaps that work. It then writes
    launch.json: go, with the environment changes since this process started, or cancel. If the
    launcher ends without a decision (killed, crashed), this watchdog ends too.
    """
    launcher_pid = os.environ.pop("PYAPP_LAUNCHER_PID", "")
    if not launcher_pid:
        return True  # started by the launcher after its checks, with the final environment
    decision_path = run_dir / paths.LAUNCH_DECISION_FILE_NAME
    launcher = _open_for_waiting(int(launcher_pid))
    try:
        while True:
            decision = _read_launch_decision(decision_path)
            if decision is None and not _wait_for_exit(launcher, poll_seconds):
                continue
            # The launcher may have decided just before it ended.
            decision = decision or _read_launch_decision(decision_path) or {"go": False}
            break
    finally:
        _close_handle(launcher)
    if not decision.get("go"):
        return False
    os.environ.update(decision.get("set", {}))
    for name in decision.get("unset", []):
        os.environ.pop(name, None)
    return True


def wait_for_browser_console(poll_seconds: float = 0.01, limit_seconds: float = 120) -> None:
    """In the browser terminal, wait until its console has the page's size, before any output.

    The browser terminal starts this watchdog while the browser opens (its ready_env_var), so this
    process's start overlaps the page's loading. Output written before the console is resized to
    the page would be partly overwritten. The host ends this process if no page ever connects;
    after limit_seconds it continues anyway.
    """
    ready = os.environ.pop(paths.BROWSER_READY_ENV_VAR, "")
    if not ready:
        return
    deadline = time.monotonic() + limit_seconds
    while not Path(ready).exists() and time.monotonic() < deadline:
        time.sleep(poll_seconds)


def exit_mode_for(run_dir: Path, code: int) -> Tuple[int, Optional[int], bool]:
    """How the app ended, from its exit code and the wrapper's result.json: (mode, native, hard_exit).

    native is the exit code for NO_REPORT, else None. hard_exit: exit code 0 without a report.
    """
    try:
        result = json.loads((run_dir / "result.json").read_text(encoding="utf-8"))
        if result["wrapper_exit_code"] != code:
            raise ValueError("Abrupt exit during shutdown")
        return EXIT_MODE_FOR_WRAPPER_EXIT[code], None, False
    except FileNotFoundError:
        if code == 0:
            # main.py ended Python itself with exit code 0, e.g. os._exit(0) past hanging threads:
            # a normal end, only without the report (and without atexit handlers).
            return ExitMode.SUCCESS, None, True
        return ExitMode.NO_REPORT, code, False  # native crash, os._exit(1), killed, ...
    except (OSError, ValueError, KeyError):
        # No matching completion report: e.g. ended abruptly while shutting down.
        return ExitMode.NO_REPORT, code, False


def successful_application_exit(mode: int, run_dir: Path) -> bool:
    """Normal return, or SystemExit with None/integer zero."""
    if mode == ExitMode.SUCCESS:
        return True
    if mode == ExitMode.APP_EXIT:
        report = exit_summary(run_dir, mode)
        return report.get("kind", report.get("exception_type")) == "SystemExit" and exit_code_is_success(
            report.get("system_exit_code")
        )
    return False


# The last part of what the app printed before its wrapper took over the output (see save_early_output).
EARLY_OUTPUT_LIMIT = 1_048_576


def save_early_output(raw_path: str, early_output: bytes) -> None:
    """Keep what the app printed if its wrapper never set up the raw output file.

    That happens when the interpreter or the wrapper fails right at the start; the wrapper then
    cannot merge the output into the log, and the console may be gone (no terminal).
    """
    if raw_path and early_output and not Path(raw_path).exists():
        try:
            Path(raw_path).write_bytes(early_output)
        except OSError:
            note_ignored("save the early output")


def keep_raw_output(raw_path: str, log_path: str, mode: int, run_dir: Path) -> None:
    """Move the raw output next to the log as evidence of a failure, or delete it.

    While the app runs it lives in the run folder (tmp/runs/<id>), out of the log folder. After a
    normal end the log contains all of it, and an empty one is evidence of nothing (Ctrl+C, a
    closed window); only a failure with output leaves <log>.output.log next to the log.
    """
    if not raw_path:
        return
    raw = Path(raw_path)
    try:
        if not raw.is_file():
            return
        if successful_application_exit(mode, run_dir) or raw.stat().st_size == 0 or not log_path:
            raw.unlink()
            return
        target = Path(log_path + OUTPUT_LOG_SUFFIX)
        try:
            raw.replace(target)
        except OSError:
            # A child program of the app may still have it open, which forbids moving it on
            # Windows: keep a copy as evidence; the run folder is deleted with the next launch.
            import shutil

            shutil.copyfile(raw, target)
    except OSError:
        note_ignored("keep or remove the raw output")


def launch_crash_cleanup(
    settings: Union[ModuleType, SimpleNamespace],
    mode: int,
    native_code: Optional[int],
    python: List[str],
    env: Dict[str, str],
    cwd: str,
    log_path: str,
    run_dir: Path,
    extra_args: Optional[List[str]] = None,
) -> str:
    """Launch one optional cleanup after a recognized hard crash, never after an ordinary error.

    It is deliberately a direct, non-interactive script, not a replacement app: no wrapper,
    recursive recovery or blocking of the original crash report. A daemon waiter reaps it while
    this watchdog lives; the Windows job intentionally does not kill children on normal exit.
    """
    configured = getattr(settings, "after_interpreter_crash_script", "")
    if not configured or mode != ExitMode.NO_REPORT or not exit_code_looks_like_interpreter_crash(native_code):
        return ""
    if env.get("CRASH_RECOVERY") == "1":
        return ""  # A recovery script may invoke the launcher; never recover that child again.
    if (run_dir / paths.STOP_REQUEST_FILE_NAME).exists() or (run_dir / paths.TIMEOUT_FILE_NAME).exists():
        return ""  # ended on purpose, not crashed
    script = Path(make_abs_path_relative_to_file(configured, paths.DEV_SETTINGS_PATH))
    output = Path(log_path).with_suffix(".recovery.log") if log_path else run_dir / "crash-recovery.log"
    try:
        if not script.is_file():
            raise FileNotFoundError(f'after_interpreter_crash_script does not exist: "{script}"')
        output.parent.mkdir(parents=True, exist_ok=True)
        recovery_env = {
            **env,
            "CRASH_EXIT_CODE": str(native_code),
            "CRASH_MAIN_SCRIPT": main_script_path(settings),
            "CRASH_RECOVERY_LOG": str(output),
            "CRASH_RECOVERY": "1",
        }
        with output.open("ab") as stream:
            child = subprocess.Popen(  # noqa: S603 - explicit developer-configured Python script, no shell
                [*python, str(script), *getattr(settings, "main_args", []), *(extra_args or []), "crashed"],
                cwd=cwd,
                env=recovery_env,
                stdin=subprocess.DEVNULL,
                stdout=stream,
                stderr=subprocess.STDOUT,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        threading.Thread(target=child.wait, name="PyApp crash cleanup", daemon=True).start()
        return f'Interpreter-crash cleanup started (PID {child.pid}). Output: "{output}"'
    except (OSError, ValueError):
        note_ignored("launch interpreter-crash cleanup")
        return f'Interpreter-crash cleanup could not start: "{script}". See code/pyapp/DONT_CHANGE/tmp/diagnostics.log.'


def handle_exit(
    settings: Union[ModuleType, SimpleNamespace],
    mode: int,
    app_id: str,
    has_terminal: bool,
    log_path: str,
    script: str,
    run_dir: Path,
    native_code: Optional[int] = None,
) -> None:
    """Run completion handling in the current, a hidden, or a new console as needed."""
    env = os.environ.copy()
    env["PYAPP_RUN_DIR"] = str(run_dir)
    if native_code is not None:
        env["PYAPP_UNEXPECTED_EXIT"] = str(native_code)
    if (run_dir / paths.TIMEOUT_FILE_NAME).exists():
        env["PYAPP_EXECUTION_TIMEOUT"] = str(getattr(settings, "execution_timeout_seconds", "") or "")
    args = [
        sys.executable,
        "-I",
        "-S",
        "-X",
        "utf8",
        paths.PROCESS_EXIT_PATH,
        str(mode),
        app_id,
        "false" if has_terminal else "true",
        log_path,
        script,
    ]
    success = successful_application_exit(mode, run_dir) and "PYAPP_EXECUTION_TIMEOUT" not in env
    if not has_terminal and success and settings.close_after_success:
        # Successful hidden runs perform their completion actions without a console. Nobody can
        # type into that console, so stdin is NUL: a prompt (e.g. after an error in the handler)
        # ends at once instead of keeping both processes alive, invisible to Stop.
        # Run the launcher helper or configured app interpreter with a controlled argument list.
        hidden = subprocess.run(  # noqa: S603
            args, env=env, check=False, stdin=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW
        )
        if hidden.returncode == 0:
            return
        # The handler itself failed (e.g. developer_settings.py was broken while the app ran):
        # run it again in a window below, so the error is seen.
    if has_terminal:
        # Run the launcher helper or configured app interpreter with a controlled argument list.
        subprocess.run(args, env=env, check=False)  # noqa: S603
    else:
        # Run the launcher helper or configured app interpreter with a controlled argument list.
        subprocess.run(  # noqa: S603
            # Run the launcher helper or configured app interpreter with a controlled argument list.
            [paths.CONHOST_EXE, *args],
            env=env,
            check=False,
            creationflags=subprocess.CREATE_NEW_CONSOLE,
        )


def register_with_policy(
    settings: Union[ModuleType, SimpleNamespace], registry: ProcessRegistry, run_dir: Path
) -> bool:
    """Apply instance_policy and register.

    Dialogs and stopping other instances happen without holding the registry lock (a stopping
    watchdog needs it to unregister); the check is then repeated under the lock.
    """
    policy = settings.instance_policy
    # Removed here, so the app's own later starts (pyapp_api.restart) decide again.
    if os.environ.pop(paths.INSTANCE_DECISION_ENV_VAR, "") == "start":
        policy = "allow"
    for _ in range(5):
        with registry.lock():
            records, _ = registry.records()
            if not records or policy == "allow":
                registry.register()
                return True
        if policy != "replace":
            decision = decide(policy, records, settings.program_name)
            if decision == "cancel":
                acknowledge(run_dir, status="cancelled")
                return False
            policy = "replace" if decision == "replace" else "allow"
        if policy == "allow":
            continue
        _, _, errors = registry.stop(settings.stop_timeout_seconds, report=print)
        if errors:
            raise RuntimeError("Could not stop existing instances: " + "; ".join(errors))
    raise RuntimeError("Other instances keep starting; could not replace them.")


def main() -> None:
    """Own registration, launch, logging and completion handling for one application run."""
    # --- 1. What start_program.py passed on: the app ID (taskbar identity), the window kind, and
    # the run folder in DONT_CHANGE\tmp\runs where the processes of this run exchange small files.
    if not wait_for_launcher(Path(os.environ["PYAPP_RUN_DIR"])):
        return  # the launcher cancelled the start, failed or ended before releasing this watchdog
    profiling = bool(os.environ.get("PYAPP_STARTUP_PROFILE"))

    def profile_stage(stage: str) -> None:
        from pyapp.DONT_CHANGE.scripts.startup_profile import mark

        mark(stage)

    if profiling:
        profile_stage("watchdog")
    wait_for_browser_console()
    app_id, launch_mode = sys.argv[1:3]
    os.environ.pop("CRASH_RECOVERY_NOTICE", None)
    if app_id == paths.EMPTY_ARG_INDICATOR:
        app_id = ""
    run_dir = Path(os.environ["PYAPP_RUN_DIR"])
    # developer_settings, loaded here (not at import time); start_program.py validated it, but it
    # can change in between. The waiting launcher then shows why instead of a bare timeout.
    try:
        settings = load_settings()
        extra_args = json.loads(os.environ.pop("PYAPP_EXTRA_ARGS", "[]"))
    except Exception as error:
        acknowledge(run_dir, status="failed", message=f"developer_settings.py could not be loaded: {error}")
        raise
    # Discard inherited launch state: only this run may provide a terminal handle to completion.
    os.environ.pop("PYAPP_TERMINAL_WINDOW", None)
    os.environ.pop("PYAPP_TASKBAR_ACTIVITY", None)
    has_terminal = launch_mode in ("wt", "conhost", "browser")
    registry = ProcessRegistry(paths.PROCESS_REGISTRY_DIR)
    try:
        # Before anything is started: the app and all its processes then belong to this job.
        create_own_job()
    except Exception:
        note_ignored("create_own_job (Stop falls back to the process tree)")
    script = ""
    log_path = ""
    registered = False
    exit_handled = False
    child: Optional[BinaryProcess] = None
    requested_trays: List[MinimizeToTray] = []
    power_requested = False
    from pyapp.DONT_CHANGE.scripts.standalone.power import set_awake

    # Everything below runs inside "try": whatever goes wrong, the "except" part at the end still
    # writes a report and ends the app, so nothing keeps running unnoticed.
    try:
        # --- 2. Prepare the window: title, colors, icon, taskbar group.
        script = main_script_path(settings)
        _prepare_window(settings, launch_mode, app_id)
        # --- 3. Register this run in DONT_CHANGE\tmp\running (instance_policy decides what happens
        # when another copy runs already). From here on, Stop can find and end it.
        if not register_with_policy(settings, registry, run_dir):
            return
        registered = True
        # Windows groups a window with the pinned shortcut whose System.AppUserModel.ID matches.
        window_app_id = app_id + paths.NO_TERMINAL_APP_ID_SUFFIX if app_id and launch_mode == "no_terminal" else app_id
        app_python = json.loads(os.environ.pop("PYAPP_APP_PYTHON"))
        if not Path(script).is_file():
            raise FileNotFoundError(script)
        installed = installed_data(settings)
        if (has_terminal and settings.enable_log_for_terminal_start) or (
            not has_terminal and settings.enable_log_for_no_terminal_start
        ):
            log_path = unique_log_path(
                get_log_path(
                    settings.log_path,
                    settings.log_path_is_relative_to_start_folder_if_relative,
                    folder=installed / "logs" if installed is not None else None,
                ),
                run_dir.name,
            )
        # In the run folder while the app runs; next to the log only if kept (keep_raw_output).
        raw_path = str(run_dir / paths.RAW_OUTPUT_FILE_NAME) if log_path else ""
        cwd = app_working_folder(settings, script)
        if launch_mode == "browser":
            from pyapp.DONT_CHANGE.browser_terminal import ui

            try:
                ui.request(
                    env_var=paths.BROWSER_UI_ENV_VAR,
                    info={"Working folder": cwd, "Current log file": log_path or "off"},
                    log_file=log_path or None,
                )
            except (OSError, KeyError):
                note_ignored("browser terminal: report working folder and current log")
        started = time.monotonic()
        log_note(log_path, f"Started {settings.program_name} in {LAUNCH_MODE_NAMES.get(launch_mode, launch_mode)}.")
        # Kept in a variable for the whole run: a freed handler would crash the process.
        _close_handler = note_window_close(log_path, launch_mode, run_dir, started)
        # --- 4. Everything the wrapper needs, written as wrapper.json into the run folder.
        config = _wrapper_config(
            settings,
            script=script,
            extra_args=extra_args,
            launch_mode=launch_mode,
            run_dir=run_dir,
            shortcut_app_id=app_id,
            app_id=window_app_id,
            log_path=log_path,
            raw_path=raw_path,
            installed=installed,
        )
        atomic_json(run_dir / "wrapper.json", config)
        env = app_environment(settings, has_terminal, log_path, window_app_id)
        pump = None
        early_output = bytearray()
        if log_path:
            Path(log_path).parent.mkdir(parents=True, exist_ok=True)
        # From before the app exists: a Ctrl+C during its start-up must not end this watchdog.
        previous = signal.signal(signal.SIGINT, signal.SIG_IGN)
        if settings.prevent_sleep or settings.keep_display_awake:
            set_awake(settings.prevent_sleep, settings.keep_display_awake)
            power_requested = True
        # Run the launcher helper or configured app interpreter with a controlled argument list.
        # --- 5. Start the app: the app's Python runs script_wrapper.py, which runs main.py. With a
        # log, the app's output comes back here through a pipe and is copied to the window and the log.
        interpreter, venv_variables = venv_interpreter(app_python["exe"])
        if profiling:
            profile_stage("spawn")
        child = subprocess.Popen(  # noqa: S603
            [
                interpreter,
                *app_python["flags"],
                "-X",
                "faulthandler",
                paths.SCRIPT_WRAPPER_PATH,
                "--config",
                str(run_dir / "wrapper.json"),
            ],
            cwd=cwd,
            env={**env, **venv_variables},
            stdout=subprocess.PIPE if log_path else None,
            stderr=subprocess.STDOUT if log_path else None,
        )
        registry.register(child.pid)
        window_watcher = _watch_app_windows(
            settings, launch_mode, child, app_id, run_dir, (lambda: profile_stage("window")) if profiling else None
        )
        if log_path:
            pump = _copy_app_output(child, early_output, show=has_terminal)
        # --- 6. Wait until the wrapper has started main.py (it creates the file "ready"), then tell
        # the waiting start_program.py "started" through startup.json, so its small window closes.
        _wait_until_ready(child, run_dir)
        if profiling and (run_dir / "ready").exists():
            profile_stage("ready")
        acknowledge(
            run_dir,
            status="started" if (run_dir / "ready").exists() else "failed",
            child_pid=child.pid,
            message="The application wrapper failed before it was ready; see the run logs.",
        )
        if has_terminal:
            try:
                set_terminal_icon(paths.ICON_PATH)
            except Exception:
                note_ignored("set_terminal_icon")
        stopping = threading.Event()

        def stop_run() -> None:
            if not stopping.is_set():
                stopping.set()
                threading.Thread(
                    target=stop_from_tray, args=(child, run_dir, settings.stop_timeout_seconds), daemon=True
                ).start()

        requested_trays = listen_for_tray_requests(settings, launch_mode, child, stop_run)
        # --- 7. The app runs. child.wait() returns when it has ended, with its exit code.
        execution_timer = start_execution_timer(settings, child, run_dir)
        try:
            code = child.wait()
        finally:
            if execution_timer is not None:
                execution_timer.cancel()
            signal.signal(signal.SIGINT, previous)
            if power_requested:
                try:
                    set_awake(False, False)
                except OSError:
                    note_ignored("release power request after application completion")
                power_requested = False
        if profiling:
            profile_stage("exit")
        # Give the window watcher time to save its last placement before Stop or restart can exit.
        window_watcher.join(timeout=2)
        if pump:
            pump.join(timeout=5)
        save_early_output(raw_path, bytes(early_output))
        # --- 8. How did it end? The wrapper writes result.json when main.py returned or raised an
        # error. Without it, Python itself crashed or was killed ("no report").
        mode, native, hard_exit = exit_mode_for(run_dir, code)
        # Worker threads can fail after main.py returned, while Python waits for them.
        background = run_dir / "traceback.json.background"
        if background.is_file() and successful_application_exit(mode, run_dir):
            atomic_json(
                run_dir / "traceback.json",
                json.loads(background.read_text(encoding="utf-8")),
            )
            mode = ExitMode.APP_EXIT
        log_note(log_path, end_note(mode, run_dir, native, time.monotonic() - started, hard_exit))
        keep_raw_output(raw_path, log_path, mode, run_dir)
        if (
            log_path
            and not settings.keep_log_without_prints
            and not settings.open_log_file_after_success
            and not early_output  # also what bypassed Python's streams and may be missing in the log
            and successful_application_exit(mode, run_dir)
            and not (run_dir / paths.STOP_REQUEST_FILE_NAME).exists()
            and remove_log_without_prints(log_path)
        ):
            log_path = ""  # nothing that follows may link to it
        from pyapp.DONT_CHANGE.scripts.hidden_caches import hide_cache_folders

        hide_cache_folders()  # the run may just have created code\__pycache__
        # Remove the registration before recovery can start a new instance.
        registry.remove()
        registered = False
        exit_handled = True
        if launch_mode == "conhost" and settings.confirm_on_close == "block":
            _allow_closing_again()
        if (run_dir / paths.STOP_REQUEST_FILE_NAME).exists():
            # Stopped by the Stop shortcut or a replacing launch: no sounds, menus or prompts.
            print_info("Stopped on request.")
            return
        recovery_notice = launch_crash_cleanup(
            settings, mode, native, [app_python["exe"], *app_python["flags"]], env, cwd, log_path, run_dir, extra_args
        )
        if recovery_notice:
            os.environ["PYAPP_CRASH_RECOVERY_NOTICE"] = recovery_notice
        # --- 9. Show the result: process_exit.py prints the report, writes the crash log, plays the
        # sound, sends the notification and closes or keeps the window, as the settings say.
        handle_exit(settings, mode, app_id, has_terminal, log_path, script, run_dir, native)
    except Exception as error:
        import traceback

        try:
            from pyapp.DONT_CHANGE.scripts.runtime._pyapp import save_report

            save_report(error, __file__, str(run_dir / "traceback.json"))
        except Exception:
            note_ignored("save_report after a watchdog error")
        if not (run_dir / "startup.json").exists():
            acknowledge(run_dir, status="failed", message=str(error))
        (run_dir / "watchdog-error.txt").write_text(traceback.format_exc(), encoding="utf-8")
        # Before unregistering: until it has ended, the app must stay findable for Stop.
        end_started_app(child)
        if registered:
            registry.remove()
            registered = False
        if not exit_handled:
            handle_exit(settings, ExitMode.WATCHDOG_ERROR, app_id, has_terminal, log_path, script, run_dir)
    finally:
        if power_requested:
            try:
                set_awake(False, False)
            except OSError:
                note_ignored("release power request after watchdog failure")
        for tray in requested_trays:
            tray.close(activate=False)
        if registered:
            registry.remove()


# --- Private helpers ---


def _prepare_window(settings: Union[ModuleType, SimpleNamespace], launch_mode: str, app_id: str) -> None:
    """Give the run's window its title, colors and taskbar group and print the banner."""
    has_terminal = launch_mode in ("wt", "conhost", "browser")
    if launch_mode not in ("wt", "conhost", "browser", "no_terminal"):
        raise ValueError("Unknown launch mode: " + launch_mode)
    from pyapp.DONT_CHANGE.scripts.desktop.terminal_window import configure, validate_close_mode

    validate_close_mode(settings, launch_mode)
    configure(settings, launch_mode)
    if has_terminal:
        set_settings_colors()
        if launch_mode in ("conhost", "wt"):
            from pyapp.DONT_CHANGE.scripts.console_tools import set_terminal_wrap

            set_terminal_wrap(settings.wrap_terminal_output)
        set_terminal_title(settings.terminal_title)
        set_terminal_app_id(app_id)
        from pyapp.DONT_CHANGE.scripts.banner import print_banner

        print_banner()  # above the app's first output; not in the log (it comes from the app's pipe)
        if launch_mode in ("wt", "conhost"):
            from pyapp.DONT_CHANGE.scripts.desktop.taskbar_status import start

            start(settings)


def _wrapper_config(
    settings: Union[ModuleType, SimpleNamespace],
    *,
    script: str,
    extra_args: List[str],
    launch_mode: str,
    run_dir: Path,
    shortcut_app_id: str,
    app_id: str,
    log_path: str,
    raw_path: str,
    installed: Optional[Path],
) -> Dict[str, Any]:
    """Everything script_wrapper.py needs to run main.py."""
    from pyapp.DONT_CHANGE.scripts.github.issues import update_repository as find_update_repository

    update_repository = find_update_repository(settings)
    has_terminal = launch_mode in ("wt", "conhost", "browser")
    return {
        "script": script,
        "args": [*settings.main_args, *extra_args],
        "extra_args": extra_args,
        # For pyapp_api.restart(): how this run was started (the shortcut's app ID and window kind).
        "launch_mode": launch_mode,
        "instance_id": run_dir.name,
        "shortcut_app_id": shortcut_app_id,
        "app_id": app_id,
        "close_to_tray": settings.close_app_window_to_tray,
        "tray_notification": settings.notify_when_hidden_in_tray,
        "confirm_on_close": settings.confirm_on_close,
        "issue_log_lines": settings.issue_log_lines,
        # check_for_app_updates: the wrapper checks for a newer release of the app in the background.
        "app_update": {"repository": update_repository, "version": settings.app_version or ""}
        if update_repository
        else {},
        "app_root": paths.PYTHON_SCRIPTS_DIR,
        # "import settings" takes from here what the user's settings file does not name.
        "settings_defaults": str(settings_defaults(Path(settings_file(settings.user_settings_path, None))))
        if settings.user_settings_path
        else "",
        "traceback_lines_before": paths.traceback_lines_before,
        "traceback_lines_after": paths.traceback_lines_after,
        "print_prefix": settings.print_prefix,
        "input_prefix": settings.input_prefix,
        "print_postfix": settings.print_postfix,
        "input_postfix": settings.input_postfix,
        # The browser terminal's UI request file: input() announces itself there.
        "browser_ui": os.environ.get(paths.BROWSER_UI_ENV_VAR, "") if launch_mode == "browser" else "",
        "bring_to_front_on_first_print": settings.bring_to_front_on_first_print and has_terminal,
        "keyboard_interrupt_action": settings.keyboard_interrupt_action,
        "program_name": settings.program_name,
        "stop_request": str(run_dir / paths.STOP_REQUEST_FILE_NAME),
        "log_print_prefix": settings.log_print_prefix,
        "log_input_prefix": settings.log_input_prefix,
        "log_print_postfix": settings.log_print_postfix,
        "log_input_postfix": settings.log_input_postfix,
        "log_path": log_path,
        "data_mode": "installed" if installed is not None else "portable",
        "data_folder": str(installed) if installed is not None else "",
        # Output that bypasses Python's streams is captured here and merged into the log.
        "native_output": raw_path,
        "traceback": str(run_dir / "traceback.json"),
        "result": str(run_dir / "result.json"),
        "ready": str(run_dir / "ready"),
    }


def _watch_app_windows(
    settings: Union[ModuleType, SimpleNamespace],
    launch_mode: str,
    child: BinaryProcess,
    app_id: str,
    run_dir: Path,
    on_first_window: Optional[Callable[[], None]],
) -> threading.Thread:
    """Look after the app's own windows in a thread: the project icon, and without a terminal also the
    start state and the taskbar animation."""
    from pyapp.DONT_CHANGE.scripts.desktop.app_window_settings import manage_app_windows

    job = own_job_name()
    watchdog_pid = os.getpid()

    def signal_window_shown() -> None:
        # Without a terminal the start's splash waits for this file: the first window, or the app's end.
        with contextlib.suppress(OSError):
            (run_dir / paths.APP_WINDOW_SHOWN_FILE_NAME).touch()

    window_shown = signal_window_shown if launch_mode == "no_terminal" else None

    def follow_windows() -> None:
        try:
            manage_app_windows(
                settings,
                launch_mode,
                # Without venv_interpreter, the venv's python.exe only starts the real Python as a child.
                lambda: (job_process_ids(job) or set(process_tree([child.pid]))) - {watchdog_pid},
                lambda: child.poll() is None,
                app_id=app_id,
                on_first_window=on_first_window or window_shown,
            )
        finally:
            if window_shown is not None:
                window_shown()  # the app ended without a window: no splash in front of what follows

    window_watcher = threading.Thread(target=follow_windows, daemon=True)
    window_watcher.start()
    return window_watcher


def _copy_app_output(child: BinaryProcess, early_output: bytearray, *, show: bool) -> threading.Thread:
    """Copy the app's piped output to this window (`show`) in a thread; its last part goes to early_output."""
    output = child.stdout
    if not isinstance(output, io.BufferedReader):
        raise TypeError("The child process did not provide a buffered output pipe.")

    def copy_output() -> None:
        """Copy combined child output to the terminal, keeping its last part for save_early_output."""
        try:
            while True:
                chunk = output.read1(65536)
                if not chunk:
                    break
                early_output.extend(chunk)
                del early_output[:-EARLY_OUTPUT_LIMIT]
                if show and sys.stdout is not None:
                    try:
                        sys.stdout.buffer.write(chunk)
                        sys.stdout.buffer.flush()
                    except OSError:
                        pass
        finally:
            output.close()

    pump = threading.Thread(target=copy_output, daemon=True)
    pump.start()
    return pump


def _wait_until_ready(child: BinaryProcess, run_dir: Path) -> None:
    """Wait until the wrapper has started main.py, or has ended; ends it when it takes too long."""
    deadline = time.monotonic() + paths.WRAPPER_READY_TIMEOUT_SECONDS
    while not (run_dir / "ready").exists():
        if child.poll() is not None:
            break  # completion handling shows the wrapper's failure
        if time.monotonic() >= deadline:
            child.terminate()
            child.wait(timeout=10)
            raise TimeoutError("The application wrapper did not become ready")
        time.sleep(0.01)  # short: the launcher's start window closes only after the acknowledgement


def _allow_closing_again() -> None:
    """Enable the classic console's X, which confirm_on_close = "block" disabled during the run."""
    try:
        from pyapp.DONT_CHANGE.scripts.desktop.taskbar_status import terminal_window
        from pyapp.DONT_CHANGE.scripts.desktop.terminal_window import enable_close

        hwnd = terminal_window(include_hidden=True)
        if hwnd:
            enable_close(hwnd)
    except Exception:
        note_ignored("restore Close after application completion")


def _read_launch_decision(path: Path) -> Optional[Dict[str, Any]]:
    try:
        decision = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):  # not written yet (it is replaced atomically)
        return None
    return decision if isinstance(decision, dict) else None


def _open_for_waiting(pid: int) -> int:
    """A handle to wait for the process (0 if it has ended); a PID alone could be reused."""
    import ctypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.restype = ctypes.c_void_p
    return kernel.OpenProcess(0x00100000, False, pid) or 0  # SYNCHRONIZE


def _wait_for_exit(handle: int, seconds: float) -> bool:
    """True when the process has ended (or no handle), after waiting at most `seconds`."""
    if not handle:
        return True
    import ctypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    kernel.WaitForSingleObject.restype = ctypes.c_uint32
    return kernel.WaitForSingleObject(handle, int(seconds * 1000)) != 0x102  # not WAIT_TIMEOUT


def _close_handle(handle: int) -> None:
    if handle:
        import ctypes

        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.CloseHandle.argtypes = [ctypes.c_void_p]
        kernel.CloseHandle(handle)


if __name__ == "__main__":
    main()
