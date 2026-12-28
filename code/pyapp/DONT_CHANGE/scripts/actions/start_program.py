"""Prepare the app environment and hand the run to its watchdog.

The launcher waits for the watchdog to acknowledge startup before exiting.
The watchdog then owns the app process and reports its outcome.
"""

from __future__ import annotations

from types import ModuleType, SimpleNamespace
from typing import TYPE_CHECKING, Dict, List, Optional, Union

fail_message = "Failed to start the program: {e}"

import contextlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path

from pyapp.DONT_CHANGE import pyapp_settings as paths

# Popen became subscriptable in 3.9; runtime inspection on 3.8 uses the class.
if TYPE_CHECKING:
    BinaryProcess = subprocess.Popen[bytes]
else:
    BinaryProcess = subprocess.Popen


def new_run_dir() -> Path:
    """Create a folder for one run (DONT_CHANGE\\tmp\\runs\\<random name>).

    The processes of the run exchange files there, such as the startup status and the crash report.
    """
    # Keep run paths short; mkdir reserves the name even with concurrent launches.
    while True:
        run_dir = Path(paths.RUNS_DIR) / os.urandom(6).hex()
        try:
            run_dir.mkdir(parents=True)
        except FileExistsError:
            continue
        return run_dir


def watchdog_command(app_id: str, mode: str) -> List[str]:
    """The command that runs the watchdog, before any wrapping for the chosen window."""
    # -I -S: ignore installed packages (the launcher uses only Python's standard library);
    # -X faulthandler: print a Python traceback even on a hard crash.
    return [
        sys.executable,
        "-I",
        "-S",
        "-X",
        "utf8",
        "-X",
        "faulthandler",
        paths.WATCHDOG_PATH,
        app_id or paths.EMPTY_ARG_INDICATOR,
        mode,
    ]


class PrestartedWatchdog:
    """A hidden watchdog started before the launcher's own work; it runs once released.

    Its interpreter start and imports overlap this process's imports, the settings check and the
    environment check. It waits for launch.json in its run folder (see bg_watchdog.wait_for_launcher).
    """

    def __init__(self, app_id: str) -> None:
        self.run_dir = new_run_dir()
        self.env = dict(os.environ)
        self.env["PYAPP_RUN_DIR"] = str(self.run_dir)
        self.env["PYAPP_START_DIR"] = self.env.get("PYAPP_START_DIR", str(Path.cwd()))
        self.env["PYAPP_LAUNCHER_PID"] = str(os.getpid())
        self.decided = False
        with (self.run_dir / "bootstrap.log").open("w", encoding="utf-8") as diagnostics:
            # The launcher's own interpreter and watchdog script, with separate arguments.
            self.process = subprocess.Popen(  # noqa: S603
                watchdog_command(app_id, "no_terminal"),
                env=self.env,
                creationflags=subprocess.CREATE_NO_WINDOW,
                stdout=diagnostics,
                stderr=diagnostics,
            )

    def release(self, env: Dict[str, str]) -> None:
        """Let the watchdog run with `env`, the environment a watchdog started now would get."""
        changed = {name: value for name, value in env.items() if self.env.get(name) != value}
        removed = [name for name in self.env if name not in env]
        self._decide({"go": True, "set": changed, "unset": removed})

    def cancel(self) -> None:
        """Tell the watchdog to end without starting the app (no effect after release)."""
        # On failure it still ends on its own once this process has ended.
        with contextlib.suppress(OSError):
            self._decide({"go": False})

    def _decide(self, payload: Dict[str, object]) -> None:
        if self.decided:
            return
        self.decided = True
        from pyapp.DONT_CHANGE.scripts.standalone.file_tools import atomic_json

        atomic_json(self.run_dir / paths.LAUNCH_DECISION_FILE_NAME, payload)


def prestart_watchdog() -> Optional[PrestartedWatchdog]:
    """Start the watchdog of a no-terminal launch at once; None for other launches or on failure."""
    if (os.environ.get("PYAPP_LAUNCH_MODE", "") or (sys.argv[2] if len(sys.argv) > 2 else "")) != "no_terminal":
        return None
    try:
        return PrestartedWatchdog(sys.argv[1] if len(sys.argv) > 1 else "")
    except OSError:
        return None  # main() starts it the usual way and reports a real problem there


# Before the imports below: entrypoint.py runs this file as "_pyapp_entry", while tests and tools
# that import it start nothing. Only the hidden no-terminal watchdog may start before the settings
# are checked; a terminal window must not appear for a launch that then fails or is cancelled.
_prestarted = prestart_watchdog() if __name__ == "_pyapp_entry" else None

from pyapp.DONT_CHANGE.scripts.config import settings, terminal_color_code
from pyapp.DONT_CHANGE.scripts.console_tools import print_warn
from pyapp.DONT_CHANGE.scripts.desktop.splash import startup_splash
from pyapp.DONT_CHANGE.scripts.diagnostics import note_ignored
from pyapp.DONT_CHANGE.scripts.env.venv import ensure_environment
from pyapp.DONT_CHANGE.scripts.instance_policy import decide
from pyapp.DONT_CHANGE.scripts.launcher_ui import (
    delete_finished_run_folders,
    set_terminal_appearance_once,
)
from pyapp.DONT_CHANGE.scripts.runtime_state import ProcessRegistry
from pyapp.DONT_CHANGE.scripts.settings_validation import validate


def resolve_mode(s: Union[ModuleType, SimpleNamespace], requested: str) -> str:
    """Map the shortcut's request to conhost / wt / browser / no_terminal (with a Windows Terminal fallback)."""
    mode = requested
    if mode == "terminal":
        mode = "conhost" if s.use_classic_terminal else "wt"
    if mode not in {"conhost", "wt", "browser", "no_terminal"}:
        raise ValueError("Unknown launch mode: " + mode)
    if mode == "wt" and not _wt_installed():
        print_warn("Windows Terminal (wt.exe) is not installed; using the classic terminal instead.")
        mode = "conhost"
    return mode


def wt_command(title: str, tab_color: Optional[str], command: List[str], dedicated_window: bool = False) -> List[str]:
    """The wt.exe command line that runs `command` in a new Windows Terminal tab.

    wt.exe splits its own command line at ";" into several subcommands, so a ";" in the title or
    in a path (e.g. a project folder "R;D") is escaped as "\\;", which wt.exe passes on as ";".
    """
    arguments = [title, *(["--tabColor", tab_color] if tab_color else []), *command]
    # Window-wide styles must never affect another app's tabs. Application titles let the
    # watchdog identify its window by a temporary random title before app startup.
    window = ["--window", "new", "new-tab", "--useApplicationTitle"] if dedicated_window else []
    return ["wt.exe", *window, "--title", *(argument.replace(";", "\\;") for argument in arguments)]


def _python_version_note() -> str:
    """The environment's Python version from its pyvenv.cfg, as " (3.14.2)", or "" if unknown."""
    try:
        for line in (Path(paths.VENV_DIR) / "pyvenv.cfg").read_text(encoding="utf-8").splitlines():
            key, _, value = line.partition("=")
            if key.strip() in ("version", "version_info"):
                return f" ({value.strip()})"
    except OSError:
        pass
    return ""


def browser_command(
    s: Union[ModuleType, SimpleNamespace], run_dir: Path, command: List[str], *, installed: Optional[Path] = None
) -> List[str]:
    """The command line that runs `command` in the browser terminal, after writing its settings.

    The browser_terminal package fills in everything not set here (see its host.complete_config).
    """
    from pyapp.DONT_CHANGE.browser_terminal.ui import colors_from_code
    from pyapp.DONT_CHANGE.scripts import browser_links
    from pyapp.DONT_CHANGE.scripts.desktop.shortcuts import project_app_id, read_start_link, shortcut_targets
    from pyapp.DONT_CHANGE.scripts.launcher_ui import get_log_folder_path

    colors = colors_from_code(terminal_color_code(s.terminal_bg_color, s.terminal_text_color))
    # The same address on every start (and the one Setup shows), so it can be bookmarked.
    app_id = project_app_id(s.program_name)
    host_name, port, key = browser_links.address(s, app_id)
    start_link = read_start_link()
    if start_link != browser_links.scheme(app_id):
        start_link = ""  # recorded for an earlier program name; Setup has not run since
    # The page's open buttons match the shortcuts: each only if its shortcut is wanted.
    targets = shortcut_targets(s, installed=installed)
    log_folder = (
        get_log_folder_path(
            s.log_path,
            s.log_path_is_relative_to_start_folder_if_relative,
            folder=installed / "logs" if installed is not None else None,
        )
        or ""
    )
    crash_folder = (
        get_log_folder_path(
            s.crash_log_path,
            s.crash_log_path_is_relative_to_start_folder_if_relative,
            folder=installed / "crash logs" if installed is not None else None,
        )
        or ""
    )
    info = [
        ["Program", targets["open_code"]],
        ["Python", paths.VENV_PYTHON_EXE + _python_version_note()],
        ["Environment", paths.VENV_DIR],
        ["Project", str(Path(paths.BACKEND_DIR).parents[1])],
        ["Working folder", "starting..."],
        ["Settings file", targets["settings"] or "off"],
        ["Developer settings", paths.DEV_SETTINGS_PATH],
        ["Logs", log_folder or "off"],
        ["Crash logs", crash_folder or "off"],
        ["Current log file", "starting..."],
        ["Launcher", "PyApp-Template " + paths.LAUNCHER_VERSION],
        ["Browser terminal", str(Path(paths.DONT_CHANGE_DIR) / "browser_terminal")],
        ["Browser terminal settings", str(Path(paths.DONT_CHANGE_DIR) / "browser_terminal" / "settings.py")],
    ]
    config = {
        "start_maximized": getattr(s, "start_maximized", False),
        "confirm_on_close": s.confirm_on_close,
        "wrap_output": s.wrap_terminal_output,
        "prefix_controls": True,
        "title": s.terminal_title,
        "info": info,
        "code_file": targets["open_code"] if s.open_code_shortcut_name else "",
        "settings_file": targets["settings"] if s.open_settings_shortcut_name else "",
        "log_path": log_folder if s.open_log_folder_shortcut_name else "",
        "crash_log_path": crash_folder if s.open_crash_log_folder_shortcut_name else "",
        "host_name": host_name,
        "port": port,
        "key": key,
        # Offered by the page's bookmark hint, if Setup registered it.
        "start_link": f"{start_link}://start" if start_link else "",
        "icon": paths.ICON_PATH,
        "theme": {**colors, "cursor": colors["foreground"]},
        "state_dir": str(run_dir),
        "ui_file": str(run_dir / paths.BROWSER_UI_FILE_NAME),
        "window_file": str(run_dir / paths.BROWSER_WINDOW_FILE_NAME),
        "ui_env_var": paths.BROWSER_UI_ENV_VAR,
        # The watchdog starts while the browser opens and waits for the console (wait_for_browser_console).
        "ready_env_var": paths.BROWSER_READY_ENV_VAR,
        # The browser may outlive this run (when it was not running yet).
        "hidden_env_prefixes": ["PYAPP_"],
    }
    config_path = run_dir / paths.BROWSER_CONFIG_FILE_NAME
    config_path.write_text(json.dumps(config), encoding="utf-8")
    python = [sys.executable, "-I", "-S", "-X", "utf8"]
    return [*python, paths.BROWSER_TERMINAL_PATH, "--config", str(config_path), "--", *command]


def main() -> int:
    """Apply the instance policy, prepare the environment, start the watchdog and wait for it."""
    prestarted = _prestarted
    try:
        return launch(prestarted)
    finally:
        if prestarted is not None:
            prestarted.cancel()  # cancelled, failed or stopped before the watchdog was released


def launch(prestarted: Optional[PrestartedWatchdog] = None) -> int:
    """The steps of main(); `prestarted` is a no-terminal watchdog already waiting to be released."""
    # --- 1. What to start and how. sys.argv is the list of command-line arguments: [script, app ID, ...].
    # The app ID is the taskbar identity Setup wrote into the shortcut. os.environ holds the
    # environment variables; PYAPP_LAUNCH_MODE was set by the B\*.bat file (terminal, no_terminal, ...).
    app_id = sys.argv[1] if len(sys.argv) > 1 else ""
    requested = os.environ.pop("PYAPP_LAUNCH_MODE", "") or (sys.argv[2] if len(sys.argv) > 2 else "terminal")
    # Set by scripts\bootstrap\run.bat for a no-terminal start that may have no console window: it
    # only takes the fast path, and run.bat starts again in a visible window for anything else.
    # Removed here, so the app's own starts (pyapp_api.restart) decide again.
    hidden = os.environ.pop("PYAPP_HIDDEN_START", "") == "1"
    os.environ.pop("PYAPP_VISIBLE_RESTART", None)
    # Load developer_settings.py (s.program_name, s.instance_policy, ...) and check every value.
    s = settings()
    validate(s)
    mode = resolve_mode(s, requested)
    from pyapp.DONT_CHANGE.scripts.desktop.terminal_window import needs_window, validate_close_mode

    validate_close_mode(s, mode)
    if mode == "wt" and (
        s.hide_minimize_button or s.hide_maximize_button or not s.allow_minimize or not s.allow_maximize
    ):
        print_warn(
            "Windows Terminal owns its caption actions; hide/allow minimize/maximize settings apply only to conhost."
        )
    # This (minimized) window shows progress while the environment is prepared: give it the
    # app's title, icon and taskbar group.
    set_terminal_appearance_once(app_id)

    # --- 2. Is the app running already? Each running copy has a small record file in
    # DONT_CHANGE\tmp\running. instance_policy decides: start another, show the old one, refuse,
    # replace it, or ask.
    # Quick check before any environment work; the watchdog repeats it under the registry lock.
    registry = ProcessRegistry(paths.PROCESS_REGISTRY_DIR)
    records, _ = registry.records()
    decision = decide(s.instance_policy, records, s.program_name)
    if decision == "cancel":
        # pyapp_api.on_new_start: a running copy that listens gets this start's arguments instead.
        from pyapp.DONT_CHANGE.scripts.app_api_support import forward_start

        try:
            arguments = sys.argv[2:] if os.environ.get("PYAPP_BATCH_ARGUMENTS", "") == "1" else []
            forward_start(arguments, os.environ.get("PYAPP_START_DIR", str(Path.cwd())))
        except OSError:
            note_ignored("forward a start to the running instance")
        return 0
    if decision == "replace":
        _, _, errors = registry.stop(s.stop_timeout_seconds, report=print)
        if errors:
            raise RuntimeError("Could not stop the running instance(s): " + "; ".join(errors))

    from pyapp.DONT_CHANGE.scripts.app_data import DATA_DIR, DATA_MODE, prepare_settings, select_storage
    from pyapp.DONT_CHANGE.scripts.standalone.user_state import UserStateCancelled

    try:
        storage = select_storage(s, interactive=True)
    except UserStateCancelled:
        return 0
    installed = storage.installed if storage.mode == "installed" else None

    with startup_splash(s, mode) as splash_shown:
        # --- 3. Housekeeping, then the environment: ensure_environment() creates code/pyapp/generated/.venv
        # and installs the packages from uv.lock when something changed; usually it only checks and returns.
        delete_finished_run_folders()
        from pyapp.DONT_CHANGE.scripts.hidden_caches import apply_root_visibility, hide_cache_folders

        hide_cache_folders()  # e.g. code\__pycache__ from the previous run
        apply_root_visibility(s.hide_root_items)  # files created or replaced since Setup, e.g. by Git
        if os.environ.get("PYAPP_STARTUP_PROFILE"):
            from pyapp.DONT_CHANGE.scripts.startup_profile import mark

            mark("environment")
        app = ensure_environment(interactive=True, fast_only=hidden)
        prepare_settings(s, installed)
        if os.environ.get("PYAPP_STARTUP_PROFILE"):
            from pyapp.DONT_CHANGE.scripts.startup_profile import mark

            mark("prepared")

        # --- 4. A folder for this run (DONT_CHANGE\tmp\runs\<random name>): the processes of this run
        # exchange files there, such as the startup status and the crash report.
        if prestarted is not None and mode != "no_terminal":
            prestarted.cancel()
            prestarted = None
        run_dir = prestarted.run_dir if prestarted is not None else new_run_dir()
        # Information for the watchdog travels as environment variables, which a started process inherits.
        env = os.environ.copy()
        env[DATA_MODE] = storage.mode
        env[DATA_DIR] = str(installed) if installed is not None else ""
        env["PYAPP_RUN_DIR"] = str(run_dir)
        env["PYAPP_START_DIR"] = env.get("PYAPP_START_DIR", str(Path.cwd()))
        env.pop(paths.INSTANCE_DECISION_ENV_VAR, None)
        if records and decision == "start":
            env[paths.INSTANCE_DECISION_ENV_VAR] = "start"
        env["PYAPP_APP_PYTHON"] = json.dumps({"exe": app.exe, "flags": list(app.flags)})
        # Shortcut argument 1 is the app ID. Batch launchers use the same protocol and append
        # application arguments; JSON preserves empty strings and quoted spaces across hosts.
        extra = sys.argv[2:] if os.environ.pop("PYAPP_BATCH_ARGUMENTS", "") == "1" else []
        env["PYAPP_EXTRA_ARGS"] = env.pop("PYAPP_RESTART_ARGS", "") or json.dumps(extra)
        if prestarted is not None:
            # Already running hidden; it continues with the environment it would have been started with.
            prestarted.release(env)
            return wait_for_watchdog(prestarted.process, run_dir, mode, until_window=splash_shown)
        # --- 5. The command that starts the watchdog.
        args = watchdog_command(app_id, mode)
        # Window options for the new process; 7 means "minimized, without taking the focus".
        startup = subprocess.STARTUPINFO()
        if s.start_minimized and not s.start_maximized:
            startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            startup.wShowWindow = 7
        # Wrap the command for the chosen window: Windows Terminal (wt), the classic console (conhost),
        # or the browser terminal's host. Without a terminal the command runs as it is, hidden.
        if mode == "wt":
            args = wt_command(s.terminal_title, s.windows_terminal_tab_color, args, dedicated_window=needs_window(s))
        elif mode == "conhost":
            args = [paths.CONHOST_EXE, *args]
        elif mode == "browser":
            args = browser_command(s, run_dir, args, installed=installed)
            # Windows lets the process started by the click bring windows to the front; the browser
            # opens later from the hidden host, so this process passes that right on (ASFW_ANY).
            try:
                import ctypes

                ctypes.windll.user32.AllowSetForegroundWindow(-1)
            except Exception:
                note_ignored("AllowSetForegroundWindow for the browser terminal")
        # The browser terminal's host has no window of its own, like the watchdog without a terminal.
        hidden = mode in ("no_terminal", "browser")
        # --- 6. Start it, then wait until the watchdog writes startup.json ("started" or an error).
        # subprocess.Popen starts a program and returns at once, without waiting for it to end.
        with Path(run_dir / "bootstrap.log").open("w", encoding="utf-8") as diagnostics:
            # The configured launcher/interpreter is intentional; program arguments remain separate.
            child = subprocess.Popen(  # noqa: S603
                args,
                env=env,
                startupinfo=startup,
                creationflags=subprocess.CREATE_NO_WINDOW if hidden else subprocess.CREATE_NEW_CONSOLE,
                stdout=diagnostics if hidden else None,
                stderr=diagnostics if hidden else None,
            )
        return wait_for_watchdog(child, run_dir, mode, until_window=splash_shown)


def wait_for_watchdog(child: BinaryProcess, run_dir: Path, mode: str, until_window: bool = False) -> int:
    """Wait until the watchdog writes startup.json: 0 for "started" or "cancelled", else raise.

    With until_window, a start also waits for the app's first window (or its end, or a time limit),
    so the splash stays until the app shows something.
    """
    deadline = time.monotonic() + paths.STARTUP_ACKNOWLEDGEMENT_TIMEOUT_SECONDS
    while time.monotonic() < deadline:
        # Before reading the status: a watchdog that cancels the launch writes "cancelled" and
        # exits at once, which must not look like an exit before startup.
        # wt.exe may exit after handing its command to an existing terminal window.
        exited = mode != "wt" and child.poll() is not None
        try:
            status = json.loads((run_dir / "startup.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):  # not written yet, or being replaced right now
            status = None
        if status:
            if status["status"] == "started" and until_window:
                _wait_for_app_window(child, run_dir)
            if status["status"] in {"started", "cancelled"}:
                return 0
            raise RuntimeError(status.get("message", "Watchdog startup failed"))
        if exited:
            raise RuntimeError("The watchdog exited before startup. See " + str(run_dir / "bootstrap.log"))
        time.sleep(0.01)  # this window, and the splash after its minimum time, close once acknowledged
    raise TimeoutError("No startup acknowledgement. See " + str(run_dir))


# --- Private helpers ---


def _wait_for_app_window(watchdog: BinaryProcess, run_dir: Path) -> None:
    # The watchdog writes the file at the first window or the app's end; it may also end itself.
    deadline = time.monotonic() + paths.SPLASH_APP_WINDOW_WAIT_SECONDS
    marker = run_dir / paths.APP_WINDOW_SHOWN_FILE_NAME
    while not marker.exists() and watchdog.poll() is None and time.monotonic() < deadline:
        time.sleep(0.02)


def _wt_installed() -> bool:
    # shutil pulls in the compression modules; import it only for Windows Terminal starts.
    import shutil

    return shutil.which("wt.exe") is not None
