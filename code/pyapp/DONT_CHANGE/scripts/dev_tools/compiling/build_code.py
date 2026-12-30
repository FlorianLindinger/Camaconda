"""The code that build_parts.py adds to a compiled app: the package started before the main script, and hooks.

Texts with {name} fields are filled in with str.format, so their own braces are doubled.
"""

from __future__ import annotations

PACKAGE = "pyapp_build"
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
        _window.prepare(remembered_on_top(FOLDER / "always_on_top.json", options["terminal_always_on_top"]))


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
        from pyapp.DONT_CHANGE.scripts.app_api.app_api_support import record_printed_output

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
