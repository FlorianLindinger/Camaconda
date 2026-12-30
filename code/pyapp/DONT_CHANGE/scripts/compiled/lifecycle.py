"""Window and process lifecycle for a Windows compiled app."""

from __future__ import annotations

import atexit
import contextlib
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable, Dict, List, Optional, Sequence, Set, Tuple

from ..runtime_state import ProcessRegistry
from ..standalone.processes import matches_identity, process_identity

# First argument of a start from the taskbar menu's Restart: end the running copies first.
RESTART_ARGUMENT = "--pyapp-restart"
_REPLACE = "PYAPP_COMPILED_REPLACE"
RESTART_FROM = "PYAPP_COMPILED_RESTART_FROM"
RECOVERY_STAGE = "PYAPP_COMPILED_RECOVERY_STAGE"
EXIT_WATCH = "PYAPP_COMPILED_EXIT_WATCH"  # set for the start that waits for another one's exit code
_FAULT_LOCATION = "PYAPP_COMPILED_FAULT_LOCATION"
# Set by the supervising process: the run folder of this attempt, and how many restarts are left.
_RUN_FOLDER = "PYAPP_COMPILED_RUN_FOLDER"
_RESTARTS_LEFT = "PYAPP_COMPILED_RESTARTS_LEFT"
_RESTARTED = "PYAPP_COMPILED_RESTARTED"
_NO_RESTART = "no-restart"  # file in the run folder
_RESTART_TIMEOUT = 30.0
_FOCUS_TIMEOUT = 5.0
_EXIT_WATCH_TIMEOUT = 60.0
_QUERY_AND_WAIT = 0x1000 | 0x100000  # access rights to a process
RESTART_DELAY_SECONDS = 3.0
_CONTROL_C_EXIT = 0xC000013A  # also a closed console window

_registry: Optional[ProcessRegistry] = None
_supervised_run: Optional[Path] = None
_restarts_left = 0
_restarted = False


def take_restart_argument(arguments: List[str]) -> None:
    """Remove the taskbar menu's restart argument and let this start replace the running copies."""
    if arguments[1:2] == [RESTART_ARGUMENT]:
        del arguments[1]
        os.environ[_REPLACE] = "1"  # the process that runs the main script can be a child of this one


def instance_folder(program: Path) -> Path:
    """Where the running copies of this .exe are recorded; also for the taskbar menu's requests."""
    # The outer EXE's path. One-file builds unpack into a fresh directory per run.
    executable = os.path.normcase(str(program.resolve()))
    identity = hashlib.sha256(os.fsencode(executable)).hexdigest()
    return Path(os.environ["LOCALAPPDATA"]) / "PyApp" / "instances" / identity


def start(program: Path, name: str, policy: str, stop_timeout: float) -> Tuple[str, Path]:
    """Wait for a restarting instance and claim this executable's single-instance slot."""
    global _registry
    _take_supervision()
    _wait_for_restart()
    if os.environ.pop(_REPLACE, ""):
        policy = "replace"

    from ..app_api.app_api_support import forward_start
    from ..desktop.windows_focus import focus_instance
    from ..instance_policy import decide

    registry = _registry = ProcessRegistry(instance_folder(program))
    until = time.monotonic() + _FOCUS_TIMEOUT
    allowed: Set[int] = set()
    while True:
        with registry.lock():
            records, _ = registry.records()
            if policy == "allow" or all(record["pid"] in allowed for record in records):
                if _supervised_run is not None:
                    directory = _supervised_run
                else:
                    run = tempfile.TemporaryDirectory(prefix="pyapp-run-")
                    atexit.register(run.cleanup)
                    directory = Path(run.name)
                registry.register(run_dir=str(directory), compiled=True)
                atexit.register(_remove, registry)
                from pyapp.DONT_CHANGE.pyapp_settings import STOP_REQUEST_FILE_NAME

                return str(directory / STOP_REQUEST_FILE_NAME), directory
        if policy == "focus":
            # A concurrent start can register before it has created its first window.
            if not any(focus_instance(record) == "focused" for record in records) and time.monotonic() < until:
                time.sleep(0.1)
                continue
            decision = "cancel"
        else:
            decision = decide(policy, records, name)
        if decision == "cancel":
            for record in records:
                if record.get("run_dir"):
                    with contextlib.suppress(OSError):  # the other app may close while a start is being forwarded
                        forward_start(sys.argv[1:], str(Path.cwd()), Path(record["run_dir"]))
            raise SystemExit(0)
        if decision == "replace":
            _, _, failures = registry.stop(stop_timeout)
            if failures:
                raise RuntimeError("\n".join(failures))
        else:
            allowed.update(record["pid"] for record in records)


def manage_windows(
    name: str,
    options: Dict[str, Any],
    mode: str,
    icon: Path,
    placement: Path,
    stop_request: str,
) -> None:
    """Apply the folder launcher's GUI defaults to windows owned by the frozen program."""
    from ..app_api.app_api_support import close_to_tray
    from ..desktop.app_window_settings import manage_app_windows
    from ..desktop.windows_focus import app_windows

    def apply_first_window() -> None:
        pids = {os.getpid()}
        windows = app_windows(pids) + app_windows(pids, hidden=True)
        if not windows:
            return
        if options["close_to_tray"]:
            close_to_tray(windows[0], name, str(icon), stop_request, options["tray_notification"])

    settings = SimpleNamespace(program_name=name, **options)
    threading.Thread(
        target=manage_app_windows,
        args=(settings, mode, lambda: {os.getpid()}, lambda: True),
        kwargs={
            "compiled_icon": str(icon),
            "compiled_placement": str(placement),
            "on_first_window": apply_first_window if options["close_to_tray"] else None,
            "poll_seconds": 0.1,
        },
        name="PyApp compiled windows",
        daemon=True,
    ).start()


def watch_stop(stop_request: str, cleanup: Callable[[], None]) -> None:
    """Handle a replace request once the optional cooperative cleanup phase finishes."""
    import _thread
    import ctypes

    from ..desktop.windows_focus import app_windows

    def stop() -> None:
        path = Path(stop_request)
        while True:
            with contextlib.suppress(OSError):
                if path.read_text(encoding="utf-8") == "stop":
                    break
            time.sleep(0.1)
        cleanup()
        pids = {os.getpid()}
        windows = app_windows(pids) + app_windows(pids, hidden=True)
        if not windows:
            _thread.interrupt_main()
            return
        from ctypes import wintypes

        post = ctypes.WinDLL("user32").PostMessageW
        post.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        for hwnd in windows:
            post(hwnd, 0x0010, 0, 0)  # WM_CLOSE, with the stop request bypassing close prompts

    threading.Thread(target=stop, name="PyApp compiled Stop", daemon=True).start()


def stop_this_run(stop_request: str, timeout: float) -> None:
    """The taskbar menu's Stop: close like the Stop shortcut does, and end the process when that takes too long."""
    from ..runtime_state import ShutdownWait
    from ..standalone.processes import terminate_tree

    record: Dict[str, Any] = {"pid": os.getpid(), "run_dir": str(Path(stop_request).parent), "compiled": True}
    closing = ShutdownWait(record, timeout, None)
    while closing.waiting():  # a program that closes in time ends this thread
        time.sleep(0.05)
    terminate_tree(os.getpid())


def limit_run_time(
    seconds: float,
    stop_request: str,
    timeout: float,
    on_timeout: Callable[[float], bool],
    finish: Callable[[], bool],
) -> None:
    """execution_timeout_seconds: stop this run after that long, as the taskbar menu's Stop does.

    Parameters
    ----------
    seconds
        The time limit.
    stop_request
        The file of this run that asks it to stop.
    timeout
        stop_timeout_seconds: how long the program may take to close before its process is ended.
    on_timeout
        Called with ``seconds`` before the program is asked to close; False when it is ending already.
    finish
        Runs the end actions of a program that did not close; False when it is ending by itself.
    """
    from ..runtime_state import ShutdownWait
    from ..standalone.processes import terminate_tree

    def stop() -> None:
        if not on_timeout(seconds):
            return
        record: Dict[str, Any] = {"pid": os.getpid(), "run_dir": str(Path(stop_request).parent), "compiled": True}
        closing = ShutdownWait(record, timeout, None)
        while closing.waiting():
            time.sleep(0.05)
        if finish():
            terminate_tree(os.getpid())

    timer = threading.Timer(seconds, stop)
    timer.name, timer.daemon = "PyApp time limit", True
    timer.start()


def watch_exit_code(program: Path, request: Dict[str, Any], window: bool) -> None:
    """Start the program again to act on this process's exit code (exit_code_to_act_on).

    ``window``: let it use this console, which then stays open until it ends.
    """
    import _winapi

    this = _winapi.GetCurrentProcess()
    # While another process holds this handle, Windows keeps the exit code of the ended process.
    handle = _winapi.DuplicateHandle(this, this, this, _QUERY_AND_WAIT, True, 0)
    env = _outer_environment()
    env[EXIT_WATCH] = json.dumps({**request, "pid": os.getpid(), "window": window})
    env["PYINSTALLER_SUPPRESS_SPLASH_SCREEN"] = "1"
    try:
        # Only that handle: whoever reads this program's output would otherwise wait for the second process, too.
        subprocess.Popen(  # noqa: S603
            [str(program)],
            env=env,
            startupinfo=subprocess.STARTUPINFO(lpAttributeList={"handle_list": [handle]}),
            close_fds=True,
            creationflags=0 if window else subprocess.CREATE_NO_WINDOW,
        )
    finally:
        _winapi.CloseHandle(handle)


def exit_code_to_act_on() -> Tuple[Dict[str, Any], int]:
    """In the start of watch_exit_code: its request and the exit code, once the first process has ended."""
    import _winapi

    request: Dict[str, Any] = json.loads(os.environ.pop(EXIT_WATCH))
    handle = _winapi.OpenProcess(_QUERY_AND_WAIT, False, int(request["pid"]))
    try:
        if _winapi.WaitForSingleObject(handle, int(_EXIT_WATCH_TIMEOUT * 1000)) != _winapi.WAIT_OBJECT_0:
            raise TimeoutError("The program did not end.")
        return request, _winapi.GetExitCodeProcess(handle)
    finally:
        _winapi.CloseHandle(handle)


def release_instance() -> None:
    """Forget this run as a running copy, although its process still shows something."""
    if _registry is not None:
        _remove(_registry)


def instance_count() -> int:
    """How many copies of this .exe are running, this one included."""
    return 1 + (len(_registry.records()[0]) if _registry is not None else 0)


def no_restart() -> None:
    """Tell the supervising process that this run must not be started again after a crash."""
    if _supervised_run is not None:
        with contextlib.suppress(OSError):
            (_supervised_run / _NO_RESTART).touch()


def will_restart() -> bool:
    """Whether restart_after_crash starts the program again when it ends with an error now."""
    return _supervised_run is not None and _restarts_left > 0 and not (_supervised_run / _NO_RESTART).exists()


def was_restarted() -> bool:
    """Whether restart_after_crash started this run."""
    return _restarted


def restart(program: Path, arguments: Sequence[str], directory: str) -> None:
    """Start the outer EXE again, with the original arguments and working directory."""
    with process_identity(os.getpid()) as identity:
        if identity is None:
            raise RuntimeError("Cannot identify the running process to restart.")
    env = _outer_environment()
    env[RESTART_FROM] = json.dumps(identity)
    subprocess.Popen([str(program), *arguments], cwd=directory, env=env, close_fds=True)  # noqa: S603


def supervise(
    program: Path,
    script: Optional[Path],
    folder: str,
    main_args: Sequence[str],
    close_splash: Callable[[], object],
    restarts: int = 0,
) -> None:
    """Run the app in a child process and react to its crash; returns at once in that child.

    Parameters
    ----------
    program
        The .exe file.
    script
        after_interpreter_crash_script, run once after a native interpreter crash; None: no script.
    folder
        Name of the folder for the script's logs.
    main_args
        Configured arguments, passed to the script.
    close_splash
        Closes the splash screen of this process.
    restarts
        restart_after_crash: how often a crashed app is started again.
    """
    from ..standalone.processes import exit_code_looks_like_interpreter_crash

    stage = os.environ.pop(RECOVERY_STAGE, "")
    if stage == "child" or (not stage and os.environ.get("CRASH_RECOVERY") == "1"):
        return
    close_splash()
    if stage == "recover" and script is not None:
        import runpy

        sys.argv = [str(script), *main_args, *sys.argv[1:], "crashed"]
        log = Path(os.environ["CRASH_RECOVERY_LOG"])
        with log.open("a", encoding="utf-8") as stream, contextlib.redirect_stdout(stream), contextlib.redirect_stderr(
            stream
        ):
            try:
                runpy.run_path(str(script), run_name="__main__")
            except Exception:
                import traceback

                traceback.print_exc()
                raise SystemExit(1) from None
        raise SystemExit(0)
    arguments = [str(program), *sys.argv[1:]]
    env = _outer_environment()
    env[RECOVERY_STAGE] = "child"
    attempt = 0
    while True:
        run = Path(tempfile.mkdtemp(prefix="pyapp-run-"))
        try:
            location = run / "location"
            supervision = {
                _FAULT_LOCATION: str(location),
                _RUN_FOLDER: str(run),
                _RESTARTS_LEFT: str(restarts - attempt),
                _RESTARTED: "1" if attempt else "",
            }
            code = _wait_for_app(arguments, {**env, **supervision})
            crashed = exit_code_looks_like_interpreter_crash(code) or _has_fault(location)
            stopped = _ended_on_request(run, code)
        finally:
            shutil.rmtree(run, ignore_errors=True)  # a program the app started can still use a file in it
        env.pop(_REPLACE, None)
        env.pop(RESTART_FROM, None)
        if crashed and script is not None:
            _start_recovery(arguments, env, program, folder, code)
            break
        if not code or stopped or attempt >= restarts:
            break
        attempt += 1
        time.sleep(RESTART_DELAY_SECONDS)
    raise SystemExit(code - 2**32 if code >= 2**31 else code)


def record_fault_location(log_file: str) -> None:
    """Tell the supervisor where faulthandler writes, even for a console build without redirected logs."""
    location = os.environ.pop(_FAULT_LOCATION, "")
    if not location:
        return
    pointer = Path(location)
    if log_file:
        pointer.write_text(log_file, encoding="utf-8")
        return
    import faulthandler

    fault_file = pointer.with_suffix(".log")
    stream = fault_file.open("w", encoding="utf-8")
    atexit.register(stream.close)
    faulthandler.enable(stream)
    atexit.register(faulthandler.disable)
    pointer.write_text(str(fault_file), encoding="utf-8")


def _ended_on_request(run: Path, code: int) -> bool:
    from pyapp.DONT_CHANGE.pyapp_settings import STOP_REQUEST_FILE_NAME

    return code & 0xFFFFFFFF == _CONTROL_C_EXIT or any(
        (run / name).exists() for name in (STOP_REQUEST_FILE_NAME, _NO_RESTART)
    )


def _has_fault(location: Path) -> bool:
    from ..standalone.app_logs import native_fault_text

    try:
        return bool(native_fault_text(Path(location.read_text(encoding="utf-8"))))
    except (OSError, ValueError):
        return False


def _wait_for_app(arguments: Sequence[str], env: Dict[str, str]) -> int:
    # Ctrl+C is delivered to both processes. The app handles it according to developer settings.
    child = subprocess.Popen(arguments, env=env, close_fds=True)  # noqa: S603
    while True:
        try:
            return child.wait()
        except KeyboardInterrupt:
            continue


def _start_recovery(arguments: Sequence[str], env: Dict[str, str], program: Path, folder: str, code: int) -> None:
    recovery = Path(os.environ["LOCALAPPDATA"]) / "PyApp" / "recovery" / folder
    recovery.mkdir(parents=True, exist_ok=True)
    env.update(
        {
            RECOVERY_STAGE: "recover",
            "CRASH_RECOVERY": "1",
            "CRASH_EXIT_CODE": str(code),
            "CRASH_MAIN_SCRIPT": str(program),
            "CRASH_RECOVERY_LOG": str(recovery / f"{time.time_ns()}.log"),
            "PYINSTALLER_SUPPRESS_SPLASH_SCREEN": "1",
        }
    )
    subprocess.Popen(arguments, env=env, stdin=subprocess.DEVNULL, close_fds=True)  # noqa: S603


def _outer_environment() -> Dict[str, str]:
    # The new bootloader must extract fresh files and must not reuse this run's temp directory.
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.upper().startswith(("_PYI", "_MEI", "NUITKA_ONEFILE"))
    }
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    return env


# --- Private helpers ---


def _take_supervision() -> None:
    """Read what the supervising process passed; removed, so programs started by the app do not get it."""
    global _supervised_run, _restarts_left, _restarted
    _restarted = bool(os.environ.pop(_RESTARTED, ""))
    folder, left = os.environ.pop(_RUN_FOLDER, ""), os.environ.pop(_RESTARTS_LEFT, "")
    if folder and Path(folder).is_dir():
        _supervised_run, _restarts_left = Path(folder), int(left or 0)


def _wait_for_restart() -> None:
    data = os.environ.pop(RESTART_FROM, "")
    if not data:
        return
    try:
        record = json.loads(data)
        pid = int(record["pid"])
    except (ValueError, KeyError, TypeError):
        return
    until = time.monotonic() + _RESTART_TIMEOUT
    while True:
        with process_identity(pid) as current:
            if current is None or not matches_identity(record, current):
                return
        if time.monotonic() >= until:
            # The original run is still alive. Starting anyway could open a second copy.
            no_restart()
            raise SystemExit(1)
        time.sleep(0.1)


def _remove(registry: ProcessRegistry) -> None:
    with contextlib.suppress(OSError):
        registry.remove()
        if not any(registry.directory.glob("*.json")):  # the last copy also removes the menu's requests
            for path in registry.directory.glob("menu *"):
                path.unlink()
            registry.directory.rmdir()
