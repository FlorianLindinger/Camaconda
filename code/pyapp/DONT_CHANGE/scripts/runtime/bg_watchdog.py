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
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import TYPE_CHECKING, Any, Callable, Dict, List, Optional, Union

# Last, so app modules named like standard-library modules (code/random.py, ...) cannot shadow them.
sys.path.append(str(Path(__file__).resolve().parents[4]))
from pyapp.DONT_CHANGE import pyapp_settings as paths
from pyapp.DONT_CHANGE.scripts.app_data import installed_data
from pyapp.DONT_CHANGE.scripts.config import main_script_path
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
    get_log_path,
    set_settings_colors,
)
from pyapp.DONT_CHANGE.scripts.runtime._pyapp_exit import ExitMode
from pyapp.DONT_CHANGE.scripts.runtime.run_control import (
    BinaryProcess,
    end_started_app,
    listen_for_tray_requests,
    note_window_close,
    start_execution_timer,
    stop_from_tray,
)
from pyapp.DONT_CHANGE.scripts.runtime.run_outcome import (
    EARLY_OUTPUT_LIMIT,
    end_note,
    exit_mode_for,
    keep_raw_output,
    log_note,
    remove_log_without_prints,
    save_early_output,
    successful_application_exit,
)
from pyapp.DONT_CHANGE.scripts.runtime.run_setup import (
    app_environment,
    app_working_folder,
    start_app_python,
    wrapper_config,
)
from pyapp.DONT_CHANGE.scripts.runtime_state import ProcessRegistry, unique_log_path
from pyapp.DONT_CHANGE.scripts.standalone.file_tools import atomic_json, make_abs_path_relative_to_file
from pyapp.DONT_CHANGE.scripts.standalone.processes import (
    create_own_job,
    exit_code_looks_like_interpreter_crash,
    job_process_ids,
    own_job_name,
    process_tree,
)

if TYPE_CHECKING:
    from pyapp.DONT_CHANGE.scripts.standalone.system_tray import MinimizeToTray


LAUNCH_MODE_NAMES = {
    "wt": "Windows Terminal",
    "conhost": "the classic console",
    "browser": "the browser terminal",
    "no_terminal": "no terminal",
}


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
        config = wrapper_config(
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
        if profiling:
            profile_stage("spawn")
        child = start_app_python(
            app_python["exe"],
            [
                *app_python["flags"],
                "-X",
                "faulthandler",
                paths.SCRIPT_WRAPPER_PATH,
                "--config",
                str(run_dir / "wrapper.json"),
            ],
            settings.program_name,
            cwd=cwd,
            env=env,
            capture=bool(log_path),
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
