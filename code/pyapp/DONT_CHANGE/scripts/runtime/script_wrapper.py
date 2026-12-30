"""Run the app in its managed Python interpreter and report the outcome.

The watchdog starts this module to configure logging and run the app script.
It writes the exit status to result.json and any traceback to traceback.json.
The wrapper uses only the standard library and supports Python 3.8+.
"""

from __future__ import annotations

import importlib.util
import io
import json
import os
import runpy
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, TextIO, Tuple, TypeVar

# The protocol module lives next to this file; import it before sys.path[0]
# is switched to the application's folder. It stays in sys.modules as "_pyapp",
# a name that cannot shadow the application's own modules.
try:
    import _pyapp as protocol
    import _pyapp_output as output
    from _pyapp_output import PipeSplitter, first_output_callback, install_input_prefix
except Exception:  # the watchdog shows this output, also for launches without a terminal
    import traceback

    traceback.print_exc()
    sys.exit(3)  # WrapperExit.INIT_FAILED: the protocol module itself failed to load


def _load_app_stop() -> Any:
    """Load the shared stop handlers by path: the app's import path may not contain the launcher."""
    path = Path(__file__).resolve().parents[1] / "desktop" / "app_stop.py"
    spec = importlib.util.spec_from_file_location("_pyapp_app_stop", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"Could not load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


app_stop = _load_app_stop()

log_file = None
report_path = None
result_path = None

# ------------------------------------------------------------ logging


class NativeOutput:
    """Output that bypasses sys.stdout/sys.stderr: C extensions, os.write, child processes.

    Such output goes to the process's file descriptors 1 and 2 (and the Windows standard handles,
    which os.dup2 updates), not through the Python streams that write the log. They are pointed at
    the raw output file next to the log, and new bytes from it are passed on to the console and
    the log: right before every Python write, so the log keeps the order of both, and every
    50 ms otherwise. The file is on disk, so it still holds the last output after a hard crash.
    """

    def __init__(self, raw_path: str) -> None:
        sys.stdout.flush()
        sys.stderr.flush()
        # Copies of the console (the watchdog's pipe), for Python's own output and to restore later.
        self.console_fds = (os.dup(1), os.dup(2))
        with Path(raw_path).open("wb", buffering=0) as raw:
            os.dup2(raw.fileno(), 1)
            os.dup2(raw.fileno(), 2)
        self.reader = Path(raw_path).open("rb")  # noqa: SIM115 - closed by finish()
        self.target: Optional[PipeSplitter] = None
        self.pending = b""  # an incomplete last line, held back from the log until it ends
        self.lock = threading.Lock()
        self.stopped = threading.Event()
        self.thread = threading.Thread(target=self._poll, name="pyapp-native-output", daemon=True)

    def console_stream(self, index: int) -> TextIO:
        """A text stream to the console like the original sys.stdout/sys.stderr (with \\r\\n line ends)."""
        return io.TextIOWrapper(
            io.open(self.console_fds[index], "wb", closefd=False),  # noqa: UP020 - a raw descriptor
            encoding="utf-8",
            errors="backslashreplace",
        )

    def start(self, target: PipeSplitter) -> None:
        self.target = target
        self.thread.start()

    def _poll(self) -> None:
        while not self.stopped.wait(0.05):
            self.take()

    def take(self, final: bool = False) -> None:
        """Pass on what was written since the last call; final: also an unfinished last line."""
        with self.lock:
            if self.reader.closed:  # after finish(): a late write through a kept reference to the splitter
                return
            data = self.reader.read()
            if self.target is None or not (data or (final and self.pending)):
                return
            text = self.pending + data
            end = text.rfind(b"\n") + 1
            if final:
                end = len(text)
            self.pending = text[end:]
            self.target.write_native(data, _decode_native(text[:end]))

    def finish(self) -> None:
        """Pass on the rest, then give the console back to the file descriptors."""
        self.stopped.set()
        self.take(final=True)
        self.reader.close()
        os.dup2(self.console_fds[0], 1)
        os.dup2(self.console_fds[1], 2)


def _decode_native(data: bytes) -> str:
    """Native output has no declared encoding: UTF-8 if it is valid, else the Windows ANSI code page.

    Line ends become "\\n", like Python's own prints: the log is a text stream that writes each
    "\\n" as "\\r\\n" itself, so a native "\\r\\n" would otherwise end up as "\\r\\r\\n".
    """
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        text = data.decode("mbcs" if os.name == "nt" else "latin-1", "replace")
    return text.replace("\r\n", "\n")


native_output: Optional[NativeOutput] = None


def setup_log_prints(
    log_path: Optional[str],
    print_prefix: Optional[str],
    log_print_prefix: Optional[str],
    input_prefix: Optional[str],
    log_input_prefix: Optional[str],
    native_output_path: Optional[str] = None,
    print_postfix: str = "",
    log_print_postfix: str = "",
    input_postfix: str = "",
    log_input_postfix: str = "",
) -> None:
    """Install stdout/stderr splitters and point faulthandler at the log.

    With native_output_path (only together with a log), output that bypasses the Python streams
    is captured there and merged into the log as well (see NativeOutput).
    """
    import atexit
    import faulthandler

    global log_file, native_output
    if log_path:
        folder = str(Path(log_path).parent)
        if folder:
            Path(folder).mkdir(parents=True, exist_ok=True)
        # The application-wide log stream is closed by _finish_logging after all exit callbacks.
        # Appending: the watchdog has already written its "Started ..." note (each run has its own log).
        log_file = Path(log_path).open("a", encoding="utf-8", buffering=1)  # noqa: SIM115
    # Registered before the application's callbacks, so it runs after them.
    atexit.register(_finish_logging)
    common = {
        "print_timestamp_format": print_prefix,
        "log_timestamp_format": log_print_prefix,
        "input_timestamp_format": input_prefix,
        "log_input_timestamp_format": log_input_prefix,
        "print_postfix": print_postfix,
        "log_print_postfix": log_print_postfix,
        "input_postfix": input_postfix,
        "log_input_postfix": log_input_postfix,
    }
    console_out: Optional[TextIO] = sys.__stdout__
    console_err: Optional[TextIO] = sys.__stderr__
    if log_file is not None and native_output_path:
        native_output = NativeOutput(native_output_path)
        console_out, console_err = native_output.console_stream(0), native_output.console_stream(1)
    sys.stdout = PipeSplitter(console_out, log_file, **common)
    sys.stderr = PipeSplitter(console_err, log_file, print_red=True, **common)
    if native_output is not None:
        output.take_native_output = native_output.take
        native_output.start(sys.stdout)
    if log_file is not None:
        faulthandler.enable(file=log_file, all_threads=True)
    else:
        faulthandler.enable(all_threads=True)


def _finish_logging() -> None:
    import faulthandler

    try:
        sys.stdout.flush()
        sys.stderr.flush()
        if native_output is not None:
            native_output.finish()
    finally:
        sys.stdout = sys.__stdout__
        sys.stderr = sys.__stderr__
        if log_file is not None:
            faulthandler.disable()
            log_file.close()


# ------------------------------------------------------------ reports

_ExitFunction = TypeVar("_ExitFunction", bound=Callable[..., object])


def capture_legacy_atexit_errors(record: Callable[[BaseException], None]) -> None:
    """Record errors from callbacks registered after setup on Python 3.8/3.9.

    Keep execution in the native atexit registry so shutdown ordering is unchanged.
    Wrapped callbacks compare like their originals because unregister() uses equality.
    """
    import atexit
    from functools import wraps

    original_register = atexit.register

    class ExitCallback:
        def __init__(self, function: Callable[..., object]) -> None:
            self.function = function

        def __call__(self, *args: object, **kwargs: object) -> object:
            try:
                return self.function(*args, **kwargs)
            except BaseException as error:
                record(error)
                raise

        def __eq__(self, other: object) -> bool:
            return self.function == other

        def __hash__(self) -> int:
            return hash(self.function)

        def __repr__(self) -> str:
            return repr(self.function)

    @wraps(original_register)
    def register(function: _ExitFunction, /, *args: object, **kwargs: object) -> _ExitFunction:
        if not callable(function):
            raise TypeError("the first argument must be callable")
        original_register(ExitCallback(function), *args, **kwargs)
        return function

    # Python 3.8 cannot annotate the ParamSpec signature used by modern atexit stubs.
    # Install the compatibility shim through the module namespace; its return identity and
    # native callback argument handling are preserved above.
    vars(atexit)["register"] = register


def save_result(code: int, report: Optional[Dict[str, Any]] = None) -> None:
    """Atomic completion marker; its absence tells the watchdog the interpreter died abruptly."""
    if result_path:
        import json

        with Path(result_path + ".tmp").open("w", encoding="utf-8") as stream:
            json.dump(protocol.process_outcome(code, report), stream)
        Path(result_path + ".tmp").replace(result_path)


def capture_background_errors(
    script_path: str, output_path: str, app_root: Optional[str], context_lines: Tuple[int, int]
) -> Callable[[], Optional[BaseException]]:
    """Record the first unhandled worker-thread, Tkinter callback or atexit callback error."""
    first_error: List[Optional[BaseException]] = [None]
    lock = threading.Lock()
    previous_last = getattr(sys, "last_exc", getattr(sys, "last_value", None))

    def record(error: BaseException) -> None:
        if isinstance(error, SystemExit) and protocol.exit_code_is_success(error.code):
            return
        with lock:
            if first_error[0] is not None:
                return
            first_error[0] = error
            protocol.save_report(error, script_path, output_path, app_root, context_lines)

    previous_hook = getattr(threading, "excepthook", None)
    if previous_hook is not None:

        def thread_hook(args: threading.ExceptHookArgs) -> None:
            try:
                if args.exc_value is not None:
                    record(args.exc_value)
            finally:
                previous_hook(args)

        threading.excepthook = thread_hook

    # An exception in an atexit callback (e.g. a final save) leaves the exit code at 0. Python 3.10+
    # passes it to sys.unraisablehook, so it can be recorded like a late worker-thread error, which
    # the watchdog then reports as a failure. Older versions need registration wrappers instead.
    # Other ignored errors (e.g. in __del__) stay non-fatal, as before.
    if sys.version_info < (3, 10):
        capture_legacy_atexit_errors(record)
    previous_unraisable_hook = getattr(sys, "unraisablehook", None)
    if previous_unraisable_hook is not None:

        def unraisable_hook(unraisable: sys.UnraisableHookArgs) -> None:
            try:
                in_atexit = (unraisable.err_msg or "").startswith("Exception ignored in atexit callback")
                if in_atexit and unraisable.exc_value is not None:
                    record(unraisable.exc_value)
            finally:
                previous_unraisable_hook(unraisable)

        sys.unraisablehook = unraisable_hook

    def pending_error() -> Optional[BaseException]:
        # Tkinter's default report_callback_exception stores the error in sys.last_*.
        last = getattr(sys, "last_exc", getattr(sys, "last_value", None))
        if isinstance(last, BaseException) and last is not previous_last:
            record(last)
        return first_error[0]

    return pending_error


# ------------------------------------------------------------ main


def confirm_keyboard_interrupt(program_name: str) -> bool:
    return app_stop.confirm_keyboard_interrupt(program_name)


def install_keyboard_interrupt_policy(action: str, program_name: str, stop_request: str = "") -> None:
    def confirm(name: str) -> bool:
        return confirm_keyboard_interrupt(name)  # looked up at Ctrl+C, so tests never open the real dialog

    app_stop.install_keyboard_interrupt_policy(
        action,
        program_name,
        stop_request,
        confirm=confirm,
    )


def register_app_api(config: Dict[str, Any], script_path: str, app_root: str, context_lines: Tuple[int, int]) -> None:
    """Make "import pyapp_api" give main.py the launcher's helpers (DONT_CHANGE/app_api.py).

    Registered in sys.modules under that name, so it works from any folder and needs no file in
    the app. Missing (e.g. a test copy without the launcher): main.py simply cannot import it.
    """
    try:
        from pyapp.DONT_CHANGE import app_api
    except Exception:
        return
    app_api._launched = True
    app_api._launch.update(
        launch_mode=config.get("launch_mode", ""),
        extra_args=tuple(config.get("extra_args", ())),
        app_name=config.get("program_name") or os.environ.get("PROGRAM_NAME"),
        app_version=os.environ.get("APP_VERSION"),
        project_dir=os.environ.get("PROJECT_DIR"),
        start_directory=os.environ.get("START_DIR"),
        log_path=os.environ.get("LOG_PATH"),
        settings_defaults=config.get("settings_defaults"),
        crash_log_dir=os.environ.get("CRASH_LOG_DIR"),
        instance_id=config.get("instance_id"),
        started_at=datetime.now(timezone.utc).isoformat(),
        app_id=config.get("shortcut_app_id", ""),
        script=script_path,
        app_root=app_root,
        context_lines=list(context_lines),
        stop_request=config.get("stop_request", ""),
        confirm_on_close=config.get("confirm_on_close", ""),
        data_mode=config.get("data_mode", ""),
        data_folder=config.get("data_folder", ""),
    )
    sys.modules.setdefault("pyapp_api", app_api)
    if os.name == "nt":
        app_stop.install_windows_stop_handlers(run_stop_callbacks)


def close_first_window_to_tray(program_name: str, stop_request: str, notify: bool = True) -> None:
    """close_app_window_to_tray: wait for the app's first own window, then make its X hide it into the tray."""

    def wait_and_apply() -> None:
        from pyapp.DONT_CHANGE import pyapp_settings as paths
        from pyapp.DONT_CHANGE.scripts.app_api import app_api_support as support

        while True:
            hwnd = support.own_gui_window()
            if hwnd:
                try:
                    support.close_to_tray(hwnd, program_name, paths.ICON_PATH, stop_request, notify)
                except Exception as error:
                    print(f"Warning: could not make the window close into the tray: {error}")
                return
            time.sleep(0.25)

    threading.Thread(target=wait_and_apply, name="PyApp close to tray", daemon=True).start()


class RecordingStream:
    """Passes everything to the stream and keeps a copy of the text for issue reports."""

    def __init__(self, stream: TextIO, record: Callable[[str], None]) -> None:
        self._stream = stream
        self._record = record

    def write(self, data: str) -> int:
        self._record(data)
        return self._stream.write(data)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._stream, name)


def record_recent_output(lines: int) -> None:
    """issue_log_lines: keep the last printed lines in memory for pyapp_api.report_issue()."""
    if not lines:
        return
    from pyapp.DONT_CHANGE.scripts.app_api import app_api_support

    app_api_support.record_output_lines(lines)
    output.record_output = app_api_support.record_output
    # The PipeSplitters of a log or prefixes record themselves; plain console streams get a thin wrapper.
    for name in ("stdout", "stderr"):
        stream = getattr(sys, name)
        if stream is not None and not isinstance(stream, PipeSplitter):
            setattr(sys, name, RecordingStream(stream, app_api_support.record_output))


def finish_requested_stop(config: Dict[str, Any]) -> None:
    """Let cleanup finish before normal return or a GUI's successful sys.exit()."""
    if config.get("stop_request") and Path(config["stop_request"]).is_file():
        api = sys.modules.get("pyapp_api")
        if api is not None and hasattr(api, "support"):
            api.support.wait_for_shutdown()
        run_stop_callbacks()


def use_python_home(home: str) -> None:
    """Make up for running as a copy of python.exe (run_setup.start_app_python); "" does nothing.

    home: the folder of the real python.exe and its DLLs.
    """
    if not home or sys.platform != "win32":
        return
    import ctypes

    ctypes.WinDLL("kernel32").SetDllDirectoryW(None)  # programs that the app starts would take it over
    os.add_dll_directory(home)  # packages find e.g. vcruntime140_1.dll there, as next to python.exe
    # Not public, so type checkers do not know it.
    vars(sys)["_base_executable"] = str(Path(home, "python.exe"))  # multiprocessing and venv start this one


def run_stop_callbacks() -> None:
    app_stop.run_stop_callbacks()


def main() -> None:
    """Load the launch configuration, prepare logging and argv, then run main.py as __main__."""
    global report_path, result_path

    # --- 1. Read wrapper.json, which the watchdog wrote into the run folder.
    if len(sys.argv) != 3 or sys.argv[1] != "--config":
        raise SystemExit("script_wrapper.py is started by the launcher with --config <file>.")
    with Path(sys.argv[2]).open(encoding="utf-8") as stream:
        config = json.load(stream)
    script_path = config["script"]
    report_path = config["traceback"]
    result_path = config["result"]
    ready_path = config.get("ready")
    app_root = config.get("app_root") or str(Path(script_path).parent)
    context_lines = (int(config.get("traceback_lines_before", 3)), int(config.get("traceback_lines_after", 3)))
    print_prefix = config.get("print_prefix") or ""
    input_prefix = config.get("input_prefix") or ""
    log_print_prefix = config.get("log_print_prefix") or ""
    log_input_prefix = config.get("log_input_prefix") or ""
    postfixes = {
        name: str(config.get(name) or "")
        for name in ("print_postfix", "log_print_postfix", "input_postfix", "log_input_postfix")
    }
    log_path = config.get("log_path") or ""
    use_python_home(os.environ.get("PYAPP_PYTHON_HOME", ""))
    for key in list(os.environ):  # launcher protocol is not an application API
        if key.startswith("PYAPP_"):
            os.environ.pop(key, None)

    # --- 2. Make main.py see the world as if it had been started directly: its own path and
    # arguments in sys.argv, the launcher's private variables removed, output prepared for the log.
    sys.argv = [script_path, *list(config.get("args", []))]
    # With logging, stdout/stderr are pipes that would use the legacy ANSI code page and fail on
    # characters like "\u65e5"; the watchdog reads them as UTF-8.
    for stream in (sys.stdout, sys.stderr):
        try:
            if isinstance(stream, io.TextIOWrapper) and not stream.isatty():
                stream.reconfigure(encoding="utf-8", errors="backslashreplace")
        except (ValueError, OSError):
            pass
    bring_to_front_on_first_print = bool(config.get("bring_to_front_on_first_print"))
    if (
        log_path
        or print_prefix
        or log_print_prefix
        or input_prefix
        or log_input_prefix
        or any(postfixes.values())
        or bring_to_front_on_first_print
    ):
        setup_log_prints(
            log_path,
            print_prefix,
            log_print_prefix,
            input_prefix,
            log_input_prefix,
            config.get("native_output") or None,
            **postfixes,
        )
    if config.get("close_to_tray") and os.name == "nt":
        close_first_window_to_tray(
            str(config.get("program_name", "")),
            str(config.get("stop_request", "")),
            config.get("tray_notification", True) is not False,
        )
    if config.get("app_id"):
        # Taskbar grouping of windows created by main.py with the pinned shortcut.
        try:
            import ctypes

            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(config["app_id"])
        except Exception as error:
            print(f"Warning: could not set the taskbar identity of this window: {error}")
    browser_ui = config.get("browser_ui") or ""
    # The public browser_terminal.ui API is usable by main.py; private PYAPP_* protocol
    # variables stay hidden. Clear an inherited channel when this is not a browser run.
    if browser_ui:
        os.environ["BROWSER_TERMINAL_UI"] = browser_ui
    else:
        os.environ.pop("BROWSER_TERMINAL_UI", None)
    if browser_ui:
        for stream in (sys.stdout, sys.stderr):
            if isinstance(stream, PipeSplitter):
                stream.browser_preferences = Path(browser_ui).with_suffix(".preferences.json")
    if input_prefix or log_input_prefix or browser_ui or hasattr(sys.stdout, "complete_input_line"):
        install_input_prefix(input_prefix, browser_ui, postfixes["input_postfix"])

    # --- 3. Import paths: main.py's own folder first, then the code folder.
    # Keep script-local imports first; code-root modules remain importable from nested entry scripts.
    sys.path[0] = str(Path(os.path.normpath(str(Path(script_path).absolute()))).parent)
    code_folder = os.path.normpath(str(Path(app_root).absolute()))
    if os.path.normcase(code_folder) != os.path.normcase(sys.path[0]):
        sys.path.insert(1, code_folder)
    record_recent_output(int(config.get("issue_log_lines") or 0))  # needs the code folder for its import

    register_app_api(config, script_path, app_root, context_lines)
    app_update = config.get("app_update") or {}
    if app_update.get("repository") and os.name == "nt":
        try:
            from pyapp.DONT_CHANGE.scripts.github.app_update import announce_in_background

            announce_in_background(
                str(app_update["repository"]), str(app_update.get("version", "")), str(config.get("program_name", ""))
            )
        except Exception as error:
            print(f"Warning: could not check for a newer version of the app: {error}")
    pending_background_error = capture_background_errors(
        script_path, report_path + ".background", app_root, context_lines
    )
    if ready_path:
        with Path(ready_path).open("w", encoding="utf-8") as stream:
            stream.write("ready")
    if bring_to_front_on_first_print:
        on_output = first_output_callback(browser_ui)
        for stream in (sys.stdout, sys.stderr):
            if isinstance(stream, PipeSplitter):
                stream.on_output = on_output
    try:
        if os.environ.get("USER_SETTINGS_PATH"):
            from pyapp.DONT_CHANGE.scripts.standalone.settings_module import use_settings_file

            defaults = config.get("settings_defaults")
            use_settings_file(
                Path(os.environ["USER_SETTINGS_PATH"]),
                defaults=Path(defaults) if defaults else None,
                spawn_workers=True,
            )
        install_keyboard_interrupt_policy(
            config.get("keyboard_interrupt_action", "interrupt"),
            config.get("program_name", Path(script_path).stem),
            config.get("stop_request", ""),
        )
        # --- 4. Run main.py. runpy runs a file as the main program, so its
        # 'if __name__ == "__main__":' block runs too. This line returns when main.py has finished.
        runpy.run_path(script_path, run_name="__main__")
        finish_requested_stop(config)
        background_error = pending_background_error()
        if background_error is not None:
            raise background_error
        save_result(protocol.WrapperExit.SUCCESS)
    # --- 5. main.py raised an error (or called sys.exit): save the crash report for process_exit.py.
    except BaseException as error:  # includes SystemExit (also successful ones) and KeyboardInterrupt
        if isinstance(error, SystemExit) and protocol.exit_code_is_success(error.code):
            finish_requested_stop(config)
            background_error = pending_background_error()
            if background_error is None:
                save_result(protocol.WrapperExit.SUCCESS, {"kind": "SystemExit", "system_exit_code": error.code})
                return
            error = background_error
        if isinstance(error, KeyboardInterrupt):
            run_stop_callbacks()  # pyapp_api.on_stop: Ctrl+C or the Stop shortcut ended the app
        report = protocol.save_report(error, script_path, report_path, app_root, context_lines)
        save_result(protocol.WrapperExit.APP_FAILED, report)
        sys.exit(protocol.WrapperExit.APP_FAILED)


if __name__ == "__main__":
    try:
        main()
    except Exception as wrapper_error:
        if report_path:
            protocol.save_report(wrapper_error, os.path.normpath(str(Path(__file__).absolute())), report_path)
        save_result(protocol.WrapperExit.WRAPPER_FAILED)
        sys.exit(protocol.WrapperExit.WRAPPER_FAILED)
