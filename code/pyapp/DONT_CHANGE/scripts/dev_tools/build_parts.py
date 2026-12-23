"""What a build gets from the launcher: logs, the splash screen, license texts and the taskbar menu.

A compiled app runs without the launcher, so these parts come as a small package (PACKAGE) that the
program starts before its main script. The parts themselves are in scripts/standalone.
"""

from __future__ import annotations

import contextlib
import os
import re
import shutil
import subprocess
from pathlib import Path, PureWindowsPath
from types import ModuleType, SimpleNamespace
from typing import Any, Dict, List, NamedTuple, Optional, Sequence, Tuple, Union

from pyapp.DONT_CHANGE import pyapp_settings as paths
from pyapp.DONT_CHANGE.scripts.app_data import settings_defaults, settings_file
from pyapp.DONT_CHANGE.scripts.compiled.console import OUTCOME_ICON_PREFIX
from pyapp.DONT_CHANGE.scripts.compiled.lifecycle import EXIT_WATCH, RESTART_ARGUMENT
from pyapp.DONT_CHANGE.scripts.compiled.update import ARGUMENT as UPDATE_ARGUMENT
from pyapp.DONT_CHANGE.scripts.compiled.update import REQUEST as UPDATE_REQUEST
from pyapp.DONT_CHANGE.scripts.console_tools import print_info, print_warn
from pyapp.DONT_CHANGE.scripts.dev_tools.build_jump_list import (
    DATA_FOLDER,
    LICENSES,
    LICENSES_TARGET,
    ON_TOP,
    SETTINGS_TARGET,
    STOP,
    SYSTEM,
    TRAY,
    menu_entries,
)
from pyapp.DONT_CHANGE.scripts.dev_tools.license_texts import INTRODUCTION, section
from pyapp.DONT_CHANGE.scripts.standalone.app_jump_list import Entry
from pyapp.DONT_CHANGE.scripts.standalone.app_logs import CRASH_LOG_NAME, LOG_NAME
from pyapp.DONT_CHANGE.scripts.standalone.file_tools import sanitize_filename

PACKAGE = "pyapp_build"
LICENSE_PLACEHOLDER = "[Replace this notice with the complete text of your chosen project license."
THIRD_PARTY_NOTICES = "THIRD_PARTY_NOTICES.md"  # in the project folder, beside LICENSE
BROWSER_CHILD = "PYAPP_COMPILED_BROWSER_CHILD"
# Own splash screens in extra_args win.
SPLASH_OPTIONS = {"nuitka": "--onefile-windows-splash-screen-image", "pyinstaller": "--splash"}

START_CODE = f"""try:
    import {PACKAGE}
    {PACKAGE}.start()
except Exception:
    pass
"""
NUITKA_START_CODE = f"""try:
    import {PACKAGE}
    {PACKAGE}.start()
except SystemExit as error:
    # Nuitka can continue to the main module after an exception in a pre-load hook.
    import os

    os._exit(error.code if isinstance(error.code, int) else int(error.code is not None))
except Exception:
    pass
"""
# Runs only when the main script reaches its end: PyInstaller gets it as a second script, Nuitka below the first.
END_SCRIPT = "pyapp_build_end.py"
END_CODE = f"__import__({PACKAGE!r}).main_finished()\n"
PACKAGE_CODE = '''"""Started before the main script of this program; written by PyApp-Template's compile-app."""

import os
import shutil
import sys
from pathlib import Path

NAME = {name!r}
INFO = {info!r}  # read by pyapp_api
OPTIONS = {options!r}  # developer settings that compiled/extras.py applies
SETTINGS_NAME = {settings_name!r}
SETTINGS_CONTENTS = {settings_contents!r}
FOLDER = Path()
DATA_MODE = ""
SETTINGS_PATH = ""
LOG_DIR = CRASH_LOG_DIR = LOG_FILE = ""
START_ARGS = ()
START_DIR = ""
STOP_REQUEST = ""
FORWARD_FOLDER = None
_window = None
_end = None
MAIN_ARGS = {main_args!r}
MAIN_ENVIRONMENT = {main_environment!r}


def start():
    global FOLDER, DATA_MODE, SETTINGS_PATH, START_ARGS, START_DIR, STOP_REQUEST, FORWARD_FOLDER
    worker = "--multiprocessing-fork" in sys.argv
    if not worker:
        if "PYAPP_UNINSTALL" in os.environ:
            _finish_uninstall()
        if {exit_watch!r} in os.environ:
            _finish_after_exit()
{update_start}
        if {restart!r} in sys.argv:
            from pyapp.DONT_CHANGE.scripts.compiled.lifecycle import take_restart_argument

            take_restart_argument(sys.argv)
{browser_start}
        START_ARGS, START_DIR = tuple(sys.argv[1:]), os.getcwd()
    os.environ.update(MAIN_ENVIRONMENT)
    os.environ.update(PROGRAM_NAME=NAME, APP_VERSION={version!r})
    if not worker and (getattr(sys, "frozen", False) or "__compiled__" in globals()):
        from pyapp.DONT_CHANGE.scripts.compiled.lifecycle import start as start_lifecycle

        try:
            if {supervised!r}:
                from pyapp.DONT_CHANGE.scripts.compiled.lifecycle import supervise
                from .app_splash import start as close_splash

                script = Path(__file__).with_name("crash_recovery.txt")
                supervise(
                    program_file(), script if script.is_file() else None, {folder!r}, MAIN_ARGS,
                    lambda: close_splash(0), OPTIONS["restart_after_crash"],
                )
            STOP_REQUEST, FORWARD_FOLDER = start_lifecycle(program_file(), NAME, {instance_policy!r}, {stop_timeout!r})
        except (OSError, RuntimeError) as error:
            from pyapp.DONT_CHANGE.scripts.compiled.lifecycle import no_restart
            from .text_dialog import show

            no_restart()
            show(NAME, str(error), ("Close",))
            raise SystemExit(1) from error
        os.environ.pop({browser_child!r}, None)
        sys.argv[1:1] = MAIN_ARGS
        os.environ["START_DIR"] = START_DIR
        _working_directory()
    try:
        _packages()  # worker processes need them too
    except Exception:
        pass
    from .settings_module import use_settings_file
    from .user_state import PROMPT_MODES, UserStateCancelled, data_storage, installed_directory, locations, seed_file

    installed = installed_directory(NAME, INFO["user_data_folder"])
    portable = user_state_root()
    generated = portable / "generated"
    settings_files = (portable / SETTINGS_NAME, installed / SETTINGS_NAME) if SETTINGS_NAME else None
    log_folders = (
        (portable / "logs", portable / "crash logs"),
        (installed / "logs", installed / "crash logs"),
    ) if {logs!r} else ((), ())
    mode = INFO["user_state_mode"]
    worker_mode = os.environ.get("PYAPP_BUILD_DATA_MODE", "") if worker else ""
    if worker_mode in ("installed", "portable"):
        mode = worker_mode
    try:
        storage = data_storage(
            locations(INFO["user_state_id"] or NAME, mode, generated, installed, app_name=NAME),
            interactive=not worker, settings_files=settings_files, compare_profiles=bool(INFO["user_state_id"]),
            log_folders=log_folders, default_settings=SETTINGS_CONTENTS,
        )
    except UserStateCancelled:
        raise SystemExit(0) from None
    DATA_MODE = storage.mode
    if DATA_MODE in PROMPT_MODES:
        DATA_MODE = "portable" if DATA_MODE == "prompt_portable" else "installed"
    os.environ["PYAPP_BUILD_DATA_MODE"] = DATA_MODE
    FOLDER = installed if DATA_MODE == "installed" else portable
    if settings_files is not None:
        settings, other = settings_files if DATA_MODE == "portable" else tuple(reversed(settings_files))
        if not settings.exists():
            contents = other.read_bytes() if INFO["user_state_mode"] in PROMPT_MODES and other.is_file() else SETTINGS_CONTENTS
            if contents is not None:
                seed_file(settings, contents)
        SETTINGS_PATH = str(settings)
        use_settings_file(settings, defaults=SETTINGS_CONTENTS)
    if worker:
        return
    os.environ.update(USER_SETTINGS_PATH=SETTINGS_PATH, PROJECT_DIR=str(portable))
    parts = (
        _console, _end_actions, _logs, _output, _record_fault, _splash, _windows, _time_limit, _menu, _updates, _system,
    )
    for part in parts:
        try:
            part()
        except Exception:  # an extra must not stop the program
            pass
    os.environ.update(LOG_DIR=LOG_DIR, CRASH_LOG_DIR=CRASH_LOG_DIR, LOG_PATH=LOG_FILE)


def main_finished():
    """Called when the main script reached its end."""
    if _end is not None:
        _end.main_finished()


def _working_directory():
    if not OPTIONS["working_directory"]:
        return
    folder = program_file().parent / os.path.expandvars(OPTIONS["working_directory"])
    if folder.is_dir():
        os.chdir(folder)
        return
    from pyapp.DONT_CHANGE.scripts.compiled.lifecycle import no_restart
    from .text_dialog import show

    no_restart()
    show(NAME, f'working_directory does not exist or is not a folder: "{{folder}}"', ("Close",))
    raise SystemExit(1)


def _console():
    global _window
    from pyapp.DONT_CHANGE.scripts.compiled.extras import TEST_START, remembered_on_top

    options = OPTIONS["console"]
    if options is None or not STOP_REQUEST or os.environ.get(TEST_START):
        return
    from pyapp.DONT_CHANGE.scripts.compiled.console import ConsoleWindow, has_own_window

    if has_own_window(program_file()):
        _window = ConsoleWindow(options, Path(__file__).parent)
        _window.prepare(remembered_on_top(FOLDER / "always_on_top.json", options["always_on_top"]))


def _end_actions():
    global _end
    if STOP_REQUEST:
        from pyapp.DONT_CHANGE.scripts.compiled.extras import EndActions

        _end = EndActions(
            NAME, OPTIONS["end"], Path(__file__).parent, STOP_REQUEST, lambda: LOG_FILE, _window, program_file()
        )


def _finish_after_exit():
    from pyapp.DONT_CHANGE.scripts.compiled.extras import finish_after_exit
    from .app_splash import start as close_splash

    close_splash(0)
    try:
        finish_after_exit(NAME, OPTIONS["end"], Path(__file__).parent, OPTIONS["console"])
    finally:
        os._exit(0)  # the main script must not start


def _output():
    if STOP_REQUEST:
        from pyapp.DONT_CHANGE.scripts.compiled.console import prefix_output

        prefix_output(OPTIONS["output"], LOG_FILE, {console!r}, _window is not None)


def _time_limit():
    seconds = OPTIONS["execution_timeout_seconds"]
    if seconds is not None and _end is not None:
        from pyapp.DONT_CHANGE.scripts.compiled.lifecycle import limit_run_time

        limit_run_time(seconds, STOP_REQUEST, {stop_timeout!r}, _end.timed_out, _end.finish)


def _system():
    if STOP_REQUEST:
        from pyapp.DONT_CHANGE.scripts.compiled import extras

        extras.keep_awake(OPTIONS["prevent_sleep"], OPTIONS["keep_display_awake"])
        extras.start_with_windows(program_file(), {folder!r}, OPTIONS["start_with_windows"])


    issues = INFO["issues"]
    if issues and issues["issue_log_lines"]:
        from pyapp.DONT_CHANGE.scripts.app_api_support import record_printed_output

        record_printed_output(issues["issue_log_lines"])


def _record_fault():
    if {supervised!r}:
        from pyapp.DONT_CHANGE.scripts.compiled.lifecycle import record_fault_location

        record_fault_location(LOG_FILE)


def _windows():
    if not STOP_REQUEST:
        from .app_icon import start

        start()
        return
    from pyapp.DONT_CHANGE.scripts.compiled.lifecycle import manage_windows, watch_stop
    from pyapp.DONT_CHANGE.scripts.desktop.app_stop import (
        install_keyboard_interrupt_policy, install_windows_stop_handlers, run_stop_callbacks,
    )

    window_options = {window_settings!r}
    if window_options:
        from pyapp.DONT_CHANGE.scripts.compiled.extras import remembered_on_top

        window_options["app_window_always_on_top"] = remembered_on_top(
            FOLDER / "always_on_top.json", window_options["app_window_always_on_top"]
        )
        manage_windows(
            NAME, window_options, {launch_mode!r}, Path(__file__).with_name("app.ico"),
            FOLDER / "window-placement.json", STOP_REQUEST,
        )
    else:
        from .app_icon import start

        start()
    install_keyboard_interrupt_policy({interrupt_action!r}, NAME, STOP_REQUEST, on_interrupt=run_stop_callbacks)
    watch_stop(STOP_REQUEST, run_stop_callbacks)
    install_windows_stop_handlers(run_stop_callbacks)


def _menu_actions():
    """The taskbar menu's entries for the running program; the files that they write."""
    from pyapp.DONT_CHANGE.scripts.compiled.extras import MenuRequests, WindowActions
    from pyapp.DONT_CHANGE.scripts.compiled.lifecycle import instance_folder, stop_this_run

    def stop():
        stop_this_run(STOP_REQUEST, {stop_timeout!r})

    windows = WindowActions(
        NAME, str(program_file()), FOLDER / "always_on_top.json", OPTIONS["tray_notification"], stop
    )
    actions = {{{tray!r}: windows.minimize_to_tray, {on_top!r}: windows.toggle_on_top, {stop!r}: stop}}
    names = {{{tray!r}: "tray", {on_top!r}: "on-top", {stop!r}: "stop"}}
    wanted = [address for _, kind, address, _ in {entries!r} if kind == "signal"]
    requests = MenuRequests(instance_folder(program_file()))
    requests.watch({{names[each]: actions[each] for each in wanted}})
    return {{each: str(requests.path(names[each])) for each in wanted}}


def uninstall(places):
    """pyapp_api.uninstall: the program's files and the given ones."""
    from .app_uninstall import uninstall as ask

    local = Path(os.environ["LOCALAPPDATA"], {folder!r})
    own = [*local.glob("packages*"), local / "update_check.json"]
    own += [local / "icons", local / "update"]
    own += [FOLDER / name for name in ("logs", "crash logs", {licenses!r}, "always_on_top.json", "window-placement.json")]
    agreed = ask(NAME, [*own, *places], [local, FOLDER], True)
    if agreed:
        from pyapp.DONT_CHANGE.scripts.compiled.extras import start_with_windows

        start_with_windows(program_file(), {folder!r}, False)
    return agreed


def program_file():
    from .app_uninstall import program_path

    return program_path().resolve()


def user_state_root():
    return program_file().parent


def restart():
    from pyapp.DONT_CHANGE.scripts.compiled.lifecycle import restart as relaunch

    relaunch(program_file(), START_ARGS, START_DIR)


def _finish_uninstall():
    from .app_splash import start as close_splash
    from .app_uninstall import finish

    close_splash(0)
    finish(NAME)


def _packages():
    from .app_packages import start

    start(str(Path(os.environ["LOCALAPPDATA"], {folder!r}, "packages")), {built_with!r})


def _logs():
    global LOG_DIR, CRASH_LOG_DIR, LOG_FILE
    if {logs!r}:
        from .app_logs import CRASH_LOGS, LOGS, start

        LOG_DIR, CRASH_LOG_DIR = str(FOLDER / LOGS), str(FOLDER / CRASH_LOGS)
        from pyapp.DONT_CHANGE.scripts.compiled.extras import variable_values
        from pyapp.DONT_CHANGE.scripts.compiled.lifecycle import was_restarted

        log = start(
            NAME, str(FOLDER), {version!r}, console={console!r}, report_url={report_url!r}, build={build!r},
            file_names=OPTIONS["log_file_names"], on_crash=_end.crashed if _end is not None else None,
            quiet=was_restarted(), variables=variable_values,
        )
        LOG_FILE = str(log) if log is not None else ""


{updates}


def _splash():
    from .app_splash import start

    start()


def _license_path():
    source = Path(__file__).with_name({licenses!r})
    if not source.is_file():
        return None
    # The taskbar entry can be opened after the temporary files are gone.
    target = FOLDER / {licenses!r}
    if not target.is_file() or source.read_bytes() != target.read_bytes():
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
    return target


def _menu():
    from urllib.parse import quote

    from .app_jump_list import start
    from .app_logs import system_line

    if not {entries!r}:
        return
    signals = _menu_actions() if STOP_REQUEST else {{}}
    texts = {{{marker!r}: str(FOLDER), {system!r}: quote(system_line(NAME, {version!r}, {build!r}))}}
    entries = []
    for title, kind, address, icon in {entries!r}:
        if address == {settings_target!r}:
            if not SETTINGS_PATH or not Path(SETTINGS_PATH).is_file():
                continue
            address = SETTINGS_PATH
        elif address == {licenses_target!r}:
            try:
                license_path = _license_path()
            except OSError:
                license_path = None
            if license_path is None:
                continue
            address = str(license_path)
        elif kind == "signal":
            address = signals.get(address, "")
            if not address:
                continue
        else:
            for marker, text in texts.items():
                address = address.replace(marker, text)
        if kind != "separator" or (entries and entries[-1][1] != "separator"):
            entries.append((title, kind, address, icon))
    if entries and entries[-1][1] == "separator":
        entries.pop()
    from pyapp.DONT_CHANGE.scripts.compiled.extras import install_menu_icons, menu_identity

    try:
        icons = str(install_menu_icons(Path(__file__).parent, Path(os.environ["LOCALAPPDATA"], {folder!r}, "icons")))
    except OSError:
        icons = ""  # the menu then shows the program's icon
    menu_identity(program_file())
    start(entries, icons, program=str(program_file()))
'''
BROWSER_START = """        if os.environ.get({child!r}, "") != "1":
            try:
                from .browser_terminal.compiled import run

                exit_code = run(program_file(), NAME, {child!r}, {ui_env!r}, {close!r})
            except Exception:
                import traceback

                from .text_dialog import show

                show(NAME, traceback.format_exc(), ("Close",))
                exit_code = 1
            raise SystemExit(exit_code)
""".rstrip()
UPDATE_START = """        if {request!r} in os.environ:
            _take_over()
        if sys.argv[1:2] == [{argument!r}]:
            _update_now()
""".rstrip()
NO_UPDATES = """def _updates():
    pass"""
# Apart from the rest: only builds with a repository need the network modules.
UPDATES = """def _updates():
    from pyapp.DONT_CHANGE.scripts.compiled.update import install, remove_old_downloads

    folder = _update_folder()
    if folder.is_dir():
        remove_old_downloads(folder)
    if {hint!r}:
        from pyapp.DONT_CHANGE.scripts.standalone.app_update_hint import start

        start(
            NAME, {version!r}, {repository!r}, str(folder.with_name("update_check.json")), preset={preset!r},
            install=lambda release: install(NAME, program_file(), folder, release, START_ARGS, START_DIR),
        )


def _update_folder():
    return Path(os.environ["LOCALAPPDATA"], {folder!r}, "update")


def _update_now():
    from pyapp.DONT_CHANGE.scripts.compiled.update import check_now
    from .app_splash import start as close_splash

    close_splash(0)
    try:
        check_now(NAME, {version!r}, {repository!r}, {preset!r}, program_file(), _update_folder())
    finally:
        os._exit(0)  # the main script must not start


def _take_over():
    from pyapp.DONT_CHANGE.scripts.compiled.update import take_over
    from .app_splash import start as close_splash

    close_splash(0)
    try:
        take_over(NAME, program_file(), {stop_timeout!r})
    finally:
        os._exit(0)"""
NUITKA_PLUGIN = f"""from nuitka.plugins.PluginBase import NuitkaPluginBase


class PyAppBuild(NuitkaPluginBase):
    plugin_name = "pyapp-build"
    plugin_desc = "Starts the launcher's parts before the main script."

    @staticmethod
    def createPreModuleLoadCode(module):
        if module.getFullName() == "__main__":
            return {NUITKA_START_CODE!r}, "Logs, splash screen and taskbar menu."

    def onModuleSourceCode(self, module_name, source_filename, source_code):
        return source_code + {chr(10) + END_CODE!r} if module_name == "__main__" else source_code
"""
# PyInstaller runs hook files itself. Its splash screen is a fixed picture, so this one adds the
# moving loading bar to the script that shows it; without it the picture still shows.
PYINSTALLER_HOOK = """try:
    from PyInstaller.building.splash import Splash

    if not hasattr(Splash, "pyapp_original"):
        Splash.pyapp_original = Splash.generate_script
        Splash.generate_script = lambda self: self.pyapp_original() + {script!r}
except Exception:
    pass
"""


class Parts(NamedTuple):
    """What one build gets."""

    name: str  # the app's name, also the .exe's
    version: str = ""
    entries: Sequence[Entry] = ()  # the taskbar menu
    logs: bool = False
    console: bool = False
    splash: bool = False
    report_url: str = ""  # where the crash message reports a problem
    update_repository: str = ""  # "owner/name" to install newer releases from
    update_hint: bool = False  # whether the program looks for them itself, once a day
    preset: str = ""  # the build preset, which is part of the file's name in a release with several
    copyright: str = ""  # for the file's details in Explorer
    build: str = ""  # how it was built, for logs and problem reports
    help_url: str = ""  # what pyapp_api.open_help opens
    github_page: str = ""  # what pyapp_api.open_github_page opens
    built_with: Sequence[str] = ()  # "name==version" of the app's packages
    user_state_id: str = ""
    user_state_mode: str = "prompt_installed"
    user_data_folder: str = ""
    user_settings_file: Optional[Path] = None
    user_settings_defaults: Optional[Path] = None
    focus: bool = False
    browser: bool = False
    instance_policy: str = "allow"
    stop_timeout: float = 5.0
    main_args: Sequence[str] = ()
    main_environment: Optional[Dict[str, str]] = None
    window_settings: Optional[Dict[str, object]] = None
    interrupt_action: str = "interrupt"
    recovery_script: Optional[Path] = None
    issues: Optional[Dict[str, Any]] = None  # where pyapp_api.report_issue sends reports
    options: Optional[Dict[str, Any]] = None  # OPTIONS of the package


def file_name(program_name: str) -> str:
    """The .exe's name without its ending, and that of its folder in Documents."""
    return sanitize_filename(program_name, max_length=100)


def parts_for(
    s: Union[ModuleType, SimpleNamespace],
    variant: str,
    jump_list: bool = True,
    logs: bool = True,
    compiler: str = "",
    preset: str = "",
) -> Parts:
    """What a build with these options gets, from the developer settings.

    GitHub addresses need an explicit github_repository, like in the taskbar menu (build_jump_list).
    """
    from pyapp.DONT_CHANGE.scripts.config import help_target
    from pyapp.DONT_CHANGE.scripts.github.issues import github_page, new_issue_url, update_repository

    console = variant != "no_terminal"
    version = (getattr(s, "app_version", None) or "").strip()
    named = bool((s.github_repository or "").strip())
    help_address = help_target(s)
    repository = update_repository(s) if named and version else ""
    hint = bool(repository and getattr(s, "check_for_app_updates", False))
    configured = getattr(s, "user_settings_path", "")
    portable = Path(settings_file(configured, None)) if configured else None
    entries = menu_entries(s, True, logs and not console, logs, variant == "browser") if jump_list else []
    # A console program may run in scripts: no message that waits for a click, unless its menu entry asks for one.
    hint = hint and not console
    in_menu = any(address == UPDATE_ARGUMENT for _, _, address, _ in entries)
    return Parts(
        name=s.program_name,
        version=version,
        entries=entries,
        logs=logs,
        console=console,
        splash=splash_wanted(s, variant),
        report_url=new_issue_url(s, "bug") if named and logs else "",
        update_repository=repository if hint or in_menu else "",
        update_hint=hint,
        preset=preset,
        copyright=_copyright(),
        user_state_id=getattr(s, "user_state_id", ""),
        user_state_mode=getattr(s, "user_state_mode", "prompt_installed"),
        user_data_folder=getattr(s, "user_data_folder", ""),
        user_settings_file=portable,
        user_settings_defaults=settings_defaults(portable) if portable is not None else None,
        instance_policy=getattr(s, "instance_policy", "allow"),
        stop_timeout=getattr(s, "stop_timeout_seconds", 5.0),
        main_args=getattr(s, "main_args", ()),
        main_environment=getattr(s, "main_environment", {}),
        window_settings={
            "set_app_window_title": getattr(s, "set_app_window_title", True),
            "set_app_window_icon": getattr(s, "set_app_window_icon", True),
            "app_window_title_bar": getattr(s, "app_window_title_bar", ""),
            "app_window_always_on_top": getattr(s, "app_window_always_on_top", False),
            "remember_app_window_placement": getattr(s, "remember_app_window_placement", False),
            "start_maximized": getattr(s, "start_maximized", False),
            "start_minimized": getattr(s, "start_minimized", False),
            "have_running_animation_in_taskbar": getattr(s, "have_running_animation_in_taskbar", False),
            "close_to_tray": getattr(s, "close_app_window_to_tray", False),
            "tray_notification": getattr(s, "notify_when_hidden_in_tray", True),
        },
        interrupt_action=getattr(s, "keyboard_interrupt_action", "interrupt"),
        recovery_script=Path(paths.DEV_SETTINGS_PATH).parent / s.after_interpreter_crash_script
        if getattr(s, "after_interpreter_crash_script", "")
        else None,
        options=_options(s, logs, variant),
        issues={
            "github_repository": s.github_repository.strip(),
            "problem_reports": getattr(s, "problem_reports", True),
            "feature_requests": getattr(s, "feature_requests", True),
            "issue_log_lines": getattr(s, "issue_log_lines", 0),
        }
        if named
        else None,
        browser=variant == "browser",
        # Only a web address: the project's files are not part of the build.
        help_url=help_address if re.match(r"https?://", help_address) else "",
        github_page=github_page(s) if named else "",
        build=", ".join(
            part
            for part in (
                compiler,
                "single file",
                "browser terminal" if variant == "browser" else "with console" if console else "no console",
            )
            if part
        ),
    )


def add_to_build(
    parts: Parts, folder: Path, python: str, backend: str, env: Dict[str, str], extra_args: Sequence[str]
) -> List[str]:
    """Write the package into ``folder``, put it on the compiler's import path; returns the compiler options.

    Parameters
    ----------
    parts
        What the build gets.
    folder
        An existing folder that stays until the compiler finished.
    python
        The app's Python: the license texts are those of its packages.
    backend
        "nuitka" or "pyinstaller".
    env
        The compiler's environment; changed here.
    extra_args
        The other compiler options: a splash screen of the app's own replaces this one.
    """
    package = folder / PACKAGE
    package.mkdir()
    modules = ["app_logs.py", "leak_patterns.py", "app_splash.py", "app_icon.py", "app_packages.py"]
    modules += ["app_uninstall.py", "text_dialog.py", "user_state.py", "file_tools.py", "settings_module.py"]
    modules += ["app_jump_list.py", "jump_list.py", "com_tools.py", "clipboard.py"]
    for name in modules:
        shutil.copyfile(Path(paths.SCRIPTS_DIR) / "standalone" / name, package / name)
    if parts.browser:
        shutil.copytree(
            Path(paths.SCRIPTS_DIR).parent / "browser_terminal",
            package / "browser_terminal",
            ignore=shutil.ignore_patterns("web", "tests", "__pycache__", "README.md", "LICENSE.txt"),
        )
    settings_target = parts.user_settings_file
    defaults = parts.user_settings_defaults or settings_target
    options_value, data = _bundled_options(parts, folder)
    code = PACKAGE_CODE.format(
        options=options_value,
        supervised=parts.recovery_script is not None or options_value["restart_after_crash"] > 0,
        tray=TRAY,
        on_top=ON_TOP,
        stop=STOP,
        restart=RESTART_ARGUMENT,
        exit_watch=EXIT_WATCH,
        update_start=UPDATE_START.format(request=UPDATE_REQUEST, argument=UPDATE_ARGUMENT)
        if parts.update_repository
        else "",
        updates=UPDATES.format(
            hint=parts.update_hint,
            version=parts.version,
            repository=parts.update_repository,
            preset=parts.preset,
            folder=file_name(parts.name),
            stop_timeout=parts.stop_timeout,
        )
        if parts.update_repository
        else NO_UPDATES,
        settings_name=settings_target.name if settings_target is not None else "",
        settings_contents=defaults.read_bytes() if defaults is not None and defaults.is_file() else None,
        name=parts.name,
        folder=file_name(parts.name),
        logs=parts.logs,
        instance_policy="focus" if parts.focus else parts.instance_policy,
        stop_timeout=parts.stop_timeout,
        main_args=list(parts.main_args),
        main_environment=parts.main_environment or {},
        window_settings=parts.window_settings or {},
        launch_mode="browser" if parts.browser else "conhost" if parts.console else "no_terminal",
        interrupt_action=parts.interrupt_action,
        browser_child=BROWSER_CHILD,
        version=parts.version,
        console=parts.console,
        browser_start=BROWSER_START.format(
            child=BROWSER_CHILD,
            ui_env=paths.BROWSER_UI_ENV_VAR,
            close=(options_value["console"] or {}).get("confirm_on_close", "close"),
        )
        if parts.browser
        else "",
        report_url=parts.report_url,
        licenses=LICENSES,
        licenses_target=LICENSES_TARGET,
        settings_target=SETTINGS_TARGET,
        entries=list(parts.entries),
        marker=DATA_FOLDER,
        system=SYSTEM,
        build=parts.build,
        built_with=list(parts.built_with),
        info={
            "version": parts.version,
            "build": parts.build,
            "help": parts.help_url,
            "github": parts.github_page,
            "user_state_id": parts.user_state_id,
            "user_state_mode": parts.user_state_mode,
            "user_data_folder": parts.user_data_folder,
            "name": parts.name,
            "issues": parts.issues or {},
        },
    )
    (package / "__init__.py").write_text(code, encoding="utf-8")
    env["PYTHONPATH"] = str(folder) + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    data += _menu_icons(parts.entries, folder)
    if parts.window_settings and Path(paths.ICON_PATH).is_file():
        icon = folder / "app.ico"
        shutil.copyfile(paths.ICON_PATH, icon)
        data.append(icon)
    if parts.recovery_script is not None:
        # Nuitka skips .py files in data mappings. runpy can execute this source resource.
        recovery = folder / "crash_recovery.txt"
        shutil.copyfile(parts.recovery_script, recovery)
        data.append(recovery)
    (folder / LICENSES).write_text(_licenses(parts, folder, python), encoding="utf-8")
    data.append(folder / LICENSES)
    own_splash = any(argument.startswith(SPLASH_OPTIONS[backend]) for argument in extra_args)
    options = _splash_options(parts, folder, backend) if parts.splash and not own_splash else []
    options += _details_options(parts, folder, backend, extra_args)
    if parts.browser:
        terminal = Path(paths.SCRIPTS_DIR).parent / "browser_terminal"
        destination = f"{PACKAGE}/browser_terminal"
        if backend == "pyinstaller":
            options += [
                f"--add-data={terminal / 'web'}{os.pathsep}{destination}/web",
                f"--add-data={terminal / 'LICENSE.txt'}{os.pathsep}{destination}",
            ]
        else:
            options += [
                f"--include-data-dir={terminal / 'web'}={destination}/web",
                f"--include-data-files={terminal / 'LICENSE.txt'}={destination}/LICENSE.txt",
            ]
    if backend == "pyinstaller":
        if parts.splash or own_splash:
            options.append("--hidden-import=pyi_splash")  # closes it, see app_splash.py
        hook = folder / "start_pyapp_build.py"
        hook.write_text(START_CODE, encoding="utf-8")
        (folder / END_SCRIPT).write_text(END_CODE, encoding="utf-8")
        return [
            f"--runtime-hook={hook}",
            f"--hidden-import={PACKAGE}",
            *(f"--add-data={path}{os.pathsep}{PACKAGE}" for path in data),
            *options,
        ]
    plugin = folder / "nuitka_plugin.py"
    plugin.write_text(NUITKA_PLUGIN, encoding="utf-8")
    return [
        f"--user-plugin={plugin}",
        f"--include-package={PACKAGE}",
        *(f"--include-data-files={path}={PACKAGE}/{path.name}" for path in data),
        *options,
    ]


def end_scripts(folder: Path, backend: str) -> List[str]:
    """What the compiler gets after the main script, once add_to_build filled ``folder``."""
    return [str(folder / END_SCRIPT)] if backend == "pyinstaller" else []


def splash_wanted(s: Union[ModuleType, SimpleNamespace], variant: str) -> bool:
    """A single .exe without a console shows the splash while it unpacks, if normal starts show it too."""
    shown = getattr(s, "show_splash_screen_for_no_terminal_start", False)
    return variant == "no_terminal" and bool(shown)


# --- Private helpers ---


def _copyright() -> str:
    """The first copyright line of the app's license file; "" without one."""
    for path in sorted(Path(paths.SHORTCUT_OUTPUT_DIR).glob("LICEN[CS]E*")):
        with contextlib.suppress(OSError):
            match = re.search(r"(?mi)^\W*(Copyright\b.*\d{4}.*)$", path.read_text(encoding="utf-8", errors="replace"))
            if match:
                return match.group(1).strip()
    return ""


def _options(s: Union[ModuleType, SimpleNamespace], logs: bool, variant: str = "no_terminal") -> Dict[str, Any]:
    """The developer settings that the program applies itself, with sound files as they are configured."""
    from pyapp.DONT_CHANGE.scripts.config import EVENT_ACTIONS

    def name(setting: str, default: str) -> str:
        return PureWindowsPath(str(getattr(s, setting, "") or default)).name

    possible = ["sound", "notify", "open_log", "open_crash_log"]
    if variant != "no_terminal":  # these need a window that stays open after the end
        possible += ["close", "flash", "highlight", "to_front"]
    end: Dict[str, Any] = {"logs": logs, "sounds": {}, "texts": {}}
    end["texts"]["title"] = getattr(s, "windows_notification_title", s.program_name)
    for outcome in ("success", "failure"):
        names = EVENT_ACTIONS["on_" + outcome]
        end[outcome] = [each for each in possible if each in names and getattr(s, names[each], False)]
        end["sounds"][outcome] = getattr(s, "sound_after_" + outcome, "") if "sound" in end[outcome] else ""
        end["texts"][outcome] = getattr(s, "windows_notification_message_on_" + outcome, "{message}")
    names = EVENT_ACTIONS["on_ctrl_c"]
    end["keyboard_interrupt"] = [each for each in possible if each in names and getattr(s, names[each], False)]
    output = ("print_prefix", "input_prefix", "print_postfix", "input_postfix", "log_print_prefix", "log_print_postfix")
    return {
        "restart_after_crash": getattr(s, "restart_after_crash", 0),
        "prevent_sleep": getattr(s, "prevent_sleep", False),
        "keep_display_awake": getattr(s, "keep_display_awake", False),
        "start_with_windows": getattr(s, "start_with_windows", False),
        "tray_notification": getattr(s, "notify_when_hidden_in_tray", True),
        "execution_timeout_seconds": getattr(s, "execution_timeout_seconds", None),
        "working_directory": getattr(s, "working_directory", ""),
        "output": {
            **{each: getattr(s, each, "") or "" for each in output},
            "bring_to_front_on_first_print": getattr(s, "bring_to_front_on_first_print", False),
        },
        "console": _console_options(s, variant) if variant != "no_terminal" else None,
        "log_file_names": (name("log_path", LOG_NAME), name("crash_log_path", CRASH_LOG_NAME)),
        "end": end,
    }


def _console_options(s: Union[ModuleType, SimpleNamespace], variant: str) -> Dict[str, Any]:
    """The look of the console window (compiled/console.py)."""
    from pyapp.DONT_CHANGE.scripts.banner import render, version_label
    from pyapp.DONT_CHANGE.scripts.config import OUTCOMES, app_version_text, terminal_color_code
    from pyapp.DONT_CHANGE.scripts.desktop.terminal_window import validate_close_mode
    from pyapp.DONT_CHANGE.scripts.errors import SettingsError

    defaults: Dict[str, Any] = {
        "terminal_title": s.program_name,
        "wrap_terminal_output": True,
        "terminal_opacity": None,
        "always_on_top": False,
        "hide_minimize_button": False,
        "hide_maximize_button": False,
        "allow_minimize": True,
        "allow_maximize": True,
        "start_maximized": False,
        "have_running_animation_in_taskbar": False,
        "confirm_on_close": "close",
        **{f"title_after_{outcome}": None for outcome in OUTCOMES},
    }
    options = {name: getattr(s, name, default) for name, default in defaults.items()}
    try:
        validate_close_mode(SimpleNamespace(**options), "browser" if variant == "browser" else "conhost")
    except SettingsError as error:
        print_warn(f'{error} The compiled app uses "close".')
        options["confirm_on_close"] = "close"
    version = app_version_text(s) if getattr(s, "app_version", None) else ""
    return {
        **options,
        "program_name": s.program_name,
        "colors": terminal_color_code(getattr(s, "terminal_bg_color", ""), getattr(s, "terminal_text_color", "")),
        "banner": render(s.program_name) if getattr(s, "show_program_name_banner", False) else [],
        "below_banner": (version_label(version) + "\n" if version else "") + "\n",
    }


def _bundled_options(parts: Parts, folder: Path) -> Tuple[Dict[str, Any], List[Path]]:
    """The options with sounds that exist on every PC, and the sound files to add to the build."""
    from pyapp.DONT_CHANGE.scripts.standalone.file_tools import make_abs_path_relative_to_file

    variant = "browser" if parts.browser else "terminal" if parts.console else "no_terminal"
    options = parts.options or _options(SimpleNamespace(program_name=parts.name), parts.logs, variant)
    sounds: Dict[str, str] = {}
    data: List[Path] = []
    windows = Path(os.environ.get("WINDIR", r"C:\Windows"))
    for outcome, sound in options["end"]["sounds"].items():
        path = (
            Path(make_abs_path_relative_to_file(os.path.expandvars(sound), paths.DEV_SETTINGS_PATH)) if sound else None
        )
        if path is None:
            continue
        if windows in path.parents:
            sounds[outcome] = str(PureWindowsPath("%WINDIR%") / path.relative_to(windows))
        elif path.is_file():
            data.append(folder / f"sound-{outcome}{path.suffix}")
            shutil.copyfile(path, data[-1])
            sounds[outcome] = data[-1].name
        else:
            print_warn(f"{parts.name} plays no sound after a {outcome}: {path} does not exist.")
    if options["console"] is not None:
        for outcome, icon in (("success", paths.SUCCESS_ICON_PATH), ("failure", paths.FAILURE_ICON_PATH)):
            if Path(icon).is_file():
                data.append(folder / f"{OUTCOME_ICON_PREFIX}{outcome}.ico")
                shutil.copyfile(icon, data[-1])
    return {**options, "end": {**options["end"], "sounds": sounds}}, data


def _menu_icons(entries: Sequence[Entry], folder: Path) -> List[Path]:
    """The icons of the taskbar menu, as in the launcher's: the app's own, else the bundled ones."""
    from pyapp.DONT_CHANGE.scripts.compiled.extras import MENU_ICON_PREFIX
    from pyapp.DONT_CHANGE.scripts.desktop.shortcuts import jump_list_icon

    copies: List[Path] = []
    for name in sorted({icon for _, _, _, icon in entries if icon}):
        source = jump_list_icon(name, "")
        if source and Path(source).is_file():
            copies.append(folder / f"{MENU_ICON_PREFIX}{name}.ico")
            shutil.copyfile(source, copies[-1])
    return copies


def _details_options(parts: Parts, folder: Path, backend: str, extra_args: Sequence[str]) -> List[str]:
    """Name, version and copyright for Explorer's Properties > Details; own options in extra_args win."""
    numbers = re.match(r"\d+(?:\.\d+){0,3}", parts.version.lstrip("v"))
    four = ([int(part) for part in numbers.group().split(".")] + [0, 0, 0])[:4] if numbers else [0, 0, 0, 0]
    if backend == "nuitka":
        own = ("--product-", "--file-version", "--file-description", "--copyright", "--company-name")
        # Nuitka needs a version for any of them.
        if not numbers or max(four) > 65535 or any(argument.startswith(own) for argument in extra_args):
            return []
        version = ".".join(str(part) for part in four)
        return [
            f"--product-name={parts.name}",
            f"--file-description={parts.name}",
            f"--product-version={version}",
            f"--file-version={version}",
            *([f"--copyright={parts.copyright}"] if parts.copyright else []),
        ]
    if max(four) > 65535 or any(argument.startswith("--version-file") for argument in extra_args):
        return []
    texts = {
        "FileDescription": parts.name,
        "ProductName": parts.name,
        "OriginalFilename": file_name(parts.name) + ".exe",
        "FileVersion": parts.version,
        "ProductVersion": parts.version,
        "LegalCopyright": parts.copyright,
    }
    values = ", ".join(f"StringStruct({key!r}, {value!r})" for key, value in texts.items() if value)
    details = folder / "version_details.txt"
    details.write_text(
        f"VSVersionInfo(ffi=FixedFileInfo(filevers={tuple(four)}, prodvers={tuple(four)}), kids=["
        f"StringFileInfo([StringTable('040904B0', [{values}])]), "
        "VarFileInfo([VarStruct('Translation', [1033, 1200])])])\n",
        encoding="utf-8",
    )
    return [f"--version-file={details}"]


def _splash_options(parts: Parts, folder: Path, backend: str) -> List[str]:
    """Draw the splash screen of a normal start as a picture; [] when this PC cannot (e.g. without Tk)."""
    from pyapp.DONT_CHANGE.scripts.config import settings
    from pyapp.DONT_CHANGE.scripts.desktop.splash import picture_command

    picture = folder / "splash.png"
    # PyInstaller's window has no half-transparent pixels, so no glow around the card.
    command = picture_command(settings(), str(picture), flat=backend == "pyinstaller")
    # Fixed helper, separate literal arguments.
    drawn = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", check=False)  # noqa: S603
    if drawn.returncode or not picture.is_file():
        reason = ((drawn.stderr or "").strip().splitlines() or ["unknown error"])[-1]
        print_warn(f"The splash screen could not be drawn, so {parts.name} starts without one ({reason}).")
        return []
    options = [f"{SPLASH_OPTIONS[backend]}={picture}"]
    if backend == "pyinstaller":
        hooks = folder / "hooks"
        hooks.mkdir()
        (hooks / f"hook-{PACKAGE}.py").write_text(PYINSTALLER_HOOK.format(script=drawn.stdout), encoding="utf-8")
        options.append(f"--additional-hooks-dir={hooks}")
    return options


def _licenses(parts: Parts, folder: Path, python: str) -> str:
    """licenses.txt: the app and its license, PyApp-Template's (its code is in the build), Python and the packages."""
    # The file that people open from the taskbar menu also tells them what they have.
    title = f"{parts.name} {parts.version}".strip() + (f" ({parts.build})" if parts.build else "")
    sections = [f"{title}\n" + (f"{parts.github_page}\n" if parts.github_page else "")]
    for path in sorted(Path(paths.SHORTCUT_OUTPUT_DIR).glob("LICEN[CS]E*")):
        text = path.read_text(encoding="utf-8", errors="replace") if path.is_file() else ""
        if LICENSE_PLACEHOLDER in text:
            print_info(f"{path.name} still has the placeholder for your app's license, so the build contains none.")
        elif text.strip():
            sections.append(section(f"License of {parts.name}", text))
    notices = Path(paths.SHORTCUT_OUTPUT_DIR) / THIRD_PARTY_NOTICES
    if notices.is_file():
        # The comment is the template's instruction for the developer.
        text = re.sub(r"(?s)<!--.*?-->\s*", "", notices.read_text(encoding="utf-8", errors="replace"))
        sections.append(section(f"Third-party notices of {parts.name}", text))
    sections.append(INTRODUCTION)
    launcher = Path(paths.SCRIPTS_DIR).parent
    # Below the rule, the file describes the launcher's folder.
    mit = (launcher / "LICENSE.md").read_text(encoding="utf-8").replace("\r\n", "\n").split("\n---\n")[0]
    sections.append(section("PyApp-Template (starts this program)", mit.lstrip("# ")))
    if parts.browser:
        xterm = launcher / "browser_terminal" / "web" / "LICENSE-xterm.js.txt"
        sections.append(section("xterm.js", xterm.read_text(encoding="utf-8")))
    collected = folder / "package_licenses.txt"
    if _write_licenses(collected, python):
        sections.append(collected.read_text(encoding="utf-8")[len(INTRODUCTION) :].lstrip("\n"))
    return "\n".join(sections)


def _write_licenses(target: Path, python: str) -> bool:
    """Collect the license texts of Python and of every package in the app's environment."""
    worker = Path(__file__).with_name("license_texts.py")
    command = [python, "-X", "utf8", str(worker), str(target), str(Path(paths.DATA_DIR) / "licenses")]
    # The app's Python runs the launcher's own script.
    result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", check=False)  # noqa: S603
    if result.returncode:
        reason = ((result.stderr or "").strip().splitlines() or ["unknown error"])[-1]
        print_warn(f"The license texts of the packages could not be collected ({reason}).")
        return False
    print_info(result.stdout.strip())
    return True
