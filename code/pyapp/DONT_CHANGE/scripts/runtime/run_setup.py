"""What bg_watchdog.py starts the app with: its folder, interpreter, environment and the wrapper's configuration."""

from __future__ import annotations

import contextlib
import os
import shutil
import subprocess
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import TYPE_CHECKING, Any, Dict, Generator, List, Mapping, Optional, Sequence, Tuple, Union

from pyapp.DONT_CHANGE import pyapp_settings as paths
from pyapp.DONT_CHANGE.scripts.app_api.app_data import installed_data, settings_defaults, settings_file
from pyapp.DONT_CHANGE.scripts.diagnostics import note_ignored
from pyapp.DONT_CHANGE.scripts.launcher_ui import get_log_folder_path
from pyapp.DONT_CHANGE.scripts.runtime_state import clean_python_environment
from pyapp.DONT_CHANGE.scripts.settings.config import SHORTCUT_START_FOLDER, app_version_text, main_script_path
from pyapp.DONT_CHANGE.scripts.standalone.file_tools import make_abs_path_relative_to_file, sanitize_filename

# Popen became subscriptable in 3.9; runtime inspection (typing.get_type_hints) on 3.8 uses the class.
if TYPE_CHECKING:
    BinaryProcess = subprocess.Popen[bytes]
else:
    BinaryProcess = subprocess.Popen


def app_working_folder(settings: Union[ModuleType, SimpleNamespace], script: str) -> str:
    """The folder of working_directory: the shortcut's start folder, a chosen one or the main script's."""
    configured = getattr(settings, "working_directory", "")
    if configured == SHORTCUT_START_FOLDER:
        return os.environ.get("PYAPP_START_DIR", str(Path.cwd()))
    if configured:
        folder = make_abs_path_relative_to_file(configured, paths.DEV_SETTINGS_PATH)
        if not Path(folder).is_dir():
            raise FileNotFoundError(f'working_directory does not exist or is not a folder: "{folder}"')
        return folder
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


def start_app_python(
    exe: str, arguments: Sequence[str], program_name: str, *, cwd: str, env: Mapping[str, str], capture: bool
) -> BinaryProcess:
    """Start the app's Python, as "<program_name>.exe" in Task Manager where that is possible.

    Parameters
    ----------
    exe
        The app's python.exe, usually that of its venv.
    arguments
        Its command line without the program.
    program_name
        The name for the process.
    cwd, env
        The working folder and the environment.
    capture
        Pipe the output (both streams in one) instead of showing it in this window.
    """
    interpreter, variables = venv_interpreter(exe)
    stdout, stderr = (subprocess.PIPE, subprocess.STDOUT) if capture else (None, None)
    # Only a base Python that finds its venv through a variable can run from a copy elsewhere.
    named = _named_python(interpreter, program_name) if variables else ""
    if named:
        home = str(Path(interpreter).parent)
        try:
            with _dll_folder(home):
                # The app's own Python, with the launcher's argument list.
                return subprocess.Popen(  # noqa: S603
                    [named, *arguments],
                    cwd=cwd,
                    env={**env, **variables, "PYAPP_PYTHON_HOME": home},
                    stdout=stdout,
                    stderr=stderr,
                )
        except OSError:  # e.g. a company policy or a virus scanner refuses the copy
            note_ignored("start the app under its own process name")
    return subprocess.Popen([interpreter, *arguments], cwd=cwd, env={**env, **variables}, stdout=stdout, stderr=stderr)  # noqa: S603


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
    configured = getattr(settings, "working_directory", "")
    script_directory = not configured
    if configured and configured != SHORTCUT_START_FOLDER:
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
        TITLE_AFTER_SUCCESS=settings.terminal_title_after_success,
        TITLE_AFTER_FAILURE=settings.terminal_title_after_failure,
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


def wrapper_config(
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


# --- Private helpers ---


def _named_python(interpreter: str, program_name: str) -> str:
    """A copy of this python.exe named after the app; "" if it cannot be made.

    Only the small .exe is copied: _dll_folder() lets it find the DLLs next to the original.
    """
    if (
        os.name != "nt"
        or not Path(interpreter).with_name(f"python{sys.version_info[0]}{sys.version_info[1]}.dll").is_file()
    ):
        return ""
    copy = Path(paths.APP_PYTHON_DIR) / (sanitize_filename(program_name, max_length=100) + ".exe")
    try:
        original = Path(interpreter).stat()
        if not copy.is_file() or (copy.stat().st_size, int(copy.stat().st_mtime)) != (
            original.st_size,
            int(original.st_mtime),
        ):
            copy.parent.mkdir(parents=True, exist_ok=True)
            temporary = copy.with_name(f"{os.urandom(8).hex()}.tmp")
            try:
                shutil.copy2(interpreter, str(temporary))
                temporary.replace(copy)
            finally:
                temporary.unlink(missing_ok=True)
            for old in copy.parent.glob("*.exe"):  # the app had another name
                if old != copy:
                    with contextlib.suppress(OSError):  # still running
                        old.unlink()
    except OSError:  # e.g. the old copy still runs after a Python update
        note_ignored("copy python.exe under the app's name")
        return ""
    return str(copy)


@contextlib.contextmanager
def _dll_folder(folder: str) -> Generator[None, None, None]:
    """Let a process started within the block find DLLs in ``folder``.

    It takes over this process's setting, which counts before the working folder and PATH.
    script_wrapper.py ends it there, so programs that the app starts do not get it.
    """
    import ctypes

    set_folder = ctypes.WinDLL("kernel32").SetDllDirectoryW
    set_folder(ctypes.c_wchar_p(folder))
    try:
        yield
    finally:
        set_folder(None)
