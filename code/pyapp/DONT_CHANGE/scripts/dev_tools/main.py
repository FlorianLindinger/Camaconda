"""Dispatch developer commands and present the interactive menus.

The Windows developer tools launcher routes through B/run.bat and entrypoint.py.
Command handlers live alongside this module.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import List, NamedTuple, Optional, Sequence, Tuple

from pyapp.DONT_CHANGE.scripts.banner import print_banner
from pyapp.DONT_CHANGE.scripts.console_tools import (
    ANSI_DIM,
    ANSI_HEADING,
    ask,
    enable_ansi,
    print_choices,
    print_error,
    print_heading,
    print_info,
    styled,
    wait_for_enter,
)
from pyapp.DONT_CHANGE.scripts.dev_tools.app_checks import cmd_check_pyrefly, cmd_check_ruff, cmd_check_ruff_pyrefly
from pyapp.DONT_CHANGE.scripts.dev_tools.app_tests import cmd_run_tests, cmd_test_preview
from pyapp.DONT_CHANGE.scripts.dev_tools.compilation import (
    cmd_clean_compilation,
    cmd_compilation_presets,
    cmd_compile_app,
    cmd_validate_syntax,
)
from pyapp.DONT_CHANGE.scripts.dev_tools.housekeeping import (
    cmd_clean,
    cmd_remove_shortcuts,
    cmd_settings_diff,
    cmd_status,
    cmd_test,
)
from pyapp.DONT_CHANGE.scripts.dev_tools.linux_build import (
    cmd_compile_linux,
    cmd_setup_linux,
    cmd_test_linux,
)
from pyapp.DONT_CHANGE.scripts.dev_tools.migration import cmd_check_migration
from pyapp.DONT_CHANGE.scripts.dev_tools.package_files import cmd_package_files
from pyapp.DONT_CHANGE.scripts.dev_tools.package_list import cmd_list_packages
from pyapp.DONT_CHANGE.scripts.dev_tools.packages import (
    cmd_add,
    cmd_clear_packages,
    cmd_export,
    cmd_find_imports,
    cmd_install_requirements,
    cmd_remove,
    cmd_reset_imports,
    cmd_sync,
    cmd_terminal,
    cmd_upgrade,
)
from pyapp.DONT_CHANGE.scripts.dev_tools.python_versions import cmd_change_python, cmd_update_python
from pyapp.DONT_CHANGE.scripts.dev_tools.release_app import cmd_release_app
from pyapp.DONT_CHANGE.scripts.dev_tools.self_contained import cmd_make_self_contained
from pyapp.DONT_CHANGE.scripts.dev_tools.update_launcher import cmd_update_launcher
from pyapp.DONT_CHANGE.scripts.entrypoint import expected_problem

# The shared entrypoint reads these from the executed module.
fail_message = "Dev tool failed: {e}"
pause_on_success = True

# Menus and terminals handle their own interaction before returning.
NO_PAUSE = {"menu", "terminal", "compilation"}


class _SettingsMenuEntry(NamedTuple):
    """A file or folder opened by choosing 0 in a menu."""

    label: str
    description: str
    path: Path


def cmd_startup_profile(arguments: List[str]) -> None:
    """Launch the app once in terminal mode and measure startup."""
    from pyapp.DONT_CHANGE.scripts.startup_profile import cmd_startup_profile as profile

    profile(arguments)


def cmd_compilation_menu(_arguments: List[str]) -> None:
    """Build a standalone .exe (or a Linux version) of the app: presets, build, clean up."""
    from pyapp.DONT_CHANGE.scripts.dev_tools.compilation import FOLDER

    _command_menu(
        SUBMENU_GROUPS["compilation"],
        settings_entry=_SettingsMenuEntry(
            "compilation/", "Open the folder with the build settings (settings.json, presets.json)", FOLDER
        ),
    )


def cmd_report_problem(_arguments: List[str]) -> None:
    """Open the app's problem report form."""
    from pyapp.DONT_CHANGE.scripts.actions.report_issue import open_report

    open_report("app", "bug")


def cmd_request_feature(_arguments: List[str]) -> None:
    """Open the app's feature request form."""
    from pyapp.DONT_CHANGE.scripts.actions.report_issue import open_report

    open_report("app", "feature")


def cmd_check_for_updates(_arguments: List[str]) -> None:
    """Check GitHub for a newer release of the app."""
    from pyapp.DONT_CHANGE.scripts.actions.check_for_updates import update_message
    from pyapp.DONT_CHANGE.scripts.config import settings

    title, message, url = update_message(settings())
    print_heading(title)
    print_info(message)
    if url:
        print_info(url)


COMMANDS = {
    "compilation": cmd_compilation_menu,
    "compilation-presets": cmd_compilation_presets,
    "compile-app": cmd_compile_app,
    "compile-linux": cmd_compile_linux,
    "setup-linux": cmd_setup_linux,
    "test-linux": cmd_test_linux,
    "validate-syntax": cmd_validate_syntax,
    "clean-compilation": cmd_clean_compilation,
    "list-packages": cmd_list_packages,
    "add": cmd_add,
    "remove": cmd_remove,
    "clear-packages": cmd_clear_packages,
    "upgrade": cmd_upgrade,
    "sync": cmd_sync,
    "find-imports": cmd_find_imports,
    "reset-imports": cmd_reset_imports,
    "install-requirements": cmd_install_requirements,
    "package-files": cmd_package_files,
    "terminal": cmd_terminal,
    "change-python": cmd_change_python,
    "update-python": cmd_update_python,
    "make-self-contained": cmd_make_self_contained,
    "export": cmd_export,
    "clean": cmd_clean,
    "remove-shortcuts": cmd_remove_shortcuts,
    "status": cmd_status,
    "startup-profile": cmd_startup_profile,
    "settings-diff": cmd_settings_diff,
    "check-ruff": cmd_check_ruff,
    "check-pyrefly": cmd_check_pyrefly,
    "check-ruff-pyrefly": cmd_check_ruff_pyrefly,
    "run-tests": cmd_run_tests,
    "test-preview": cmd_test_preview,
    "check-migration": cmd_check_migration,
    "test": cmd_test,
    "update-launcher": cmd_update_launcher,
    "report-problem": cmd_report_problem,
    "request-feature": cmd_request_feature,
    "check-for-updates": cmd_check_for_updates,
    "release-app": cmd_release_app,
}


# Every command except COMMAND_LINE_ONLY, in the order and groups of the menu.
MENU_GROUPS = (
    (
        "Packages",
        (
            "list-packages",
            "add",
            "remove",
            "clear-packages",
            "upgrade",
            "sync",
            "find-imports",
            "reset-imports",
            "install-requirements",
            "package-files",
            "terminal",
            "export",
        ),
    ),
    ("Python", ("change-python", "update-python")),
    ("Compilation", ("compilation",)),
    ("App checks", ("check-ruff", "check-pyrefly", "check-ruff-pyrefly")),
    (
        "Project",
        (
            "run-tests",
            "test-preview",
            "check-migration",
            "status",
            "startup-profile",
            "settings-diff",
            "clean",
            "remove-shortcuts",
            "make-self-contained",
            "update-launcher",
        ),
    ),
    ("GitHub", ("report-problem", "request-feature", "check-for-updates", "release-app")),
)
# Template development, not the app's: run by DONT_CHANGE/pyapp_tools/tests/run_all.bat.
COMMAND_LINE_ONLY = ("test",)
SUBMENU_GROUPS = {
    "compilation": (
        (
            "Windows build (Nuitka, PyInstaller)",
            ("compilation-presets", "validate-syntax", "compile-app", "clean-compilation"),
        ),
        ("Linux (in WSL)", ("test-linux", "setup-linux", "compile-linux")),
    ),
}
# Arguments a command gets when it is chosen in the menu (on the command line it gets none).
MENU_ARGUMENTS = {
    "run-tests": ["--choose"],
    "compile-app": ["--choose"],
    "check-ruff": ["--choose"],
    "check-pyrefly": ["--choose"],
    "check-ruff-pyrefly": ["--choose"],
}
# For the commands that do not start with a heading of their own.
HEADINGS = {
    "add": "Add packages",
    "remove": "Remove packages",
    "upgrade": "Upgrade packages",
    "sync": "Sync packages",
    "export": "Export requirements",
    "update-python": "Update Python",
    "remove-shortcuts": "Remove shortcuts",
}


def run_command(name: str, arguments: List[str]) -> None:
    if name in HEADINGS:
        print_heading(HEADINGS[name])
    return COMMANDS[name](arguments)


def cmd_menu(_arguments: List[str]) -> None:
    """Interactive menu of all commands."""
    from pyapp.DONT_CHANGE import pyapp_settings as paths

    _command_menu(
        MENU_GROUPS,
        settings_entry=_SettingsMenuEntry(
            "developer_settings.py",
            "Open the app's settings: name, Python, packages, logs, windows, shortcuts",
            Path(paths.DEV_SETTINGS_PATH),
        ),
    )


def main() -> None:
    """Run the requested developer command or show the main menu."""
    global pause_on_success
    enable_ansi()
    print_banner()
    if sys.argv[1:2] == ["dev"]:  # DONT_CHANGE\\B\\run.bat passes its own first word on
        del sys.argv[1]
    command = sys.argv[1] if len(sys.argv) > 1 else "menu"
    if command == "menu" and len(sys.argv) > 2:
        # "Open Developer Tools Menu.cmd add requests": run that command instead of showing the menu.
        del sys.argv[1]
        command = sys.argv[1]
    _set_window_title_and_icon(command)
    if command in NO_PAUSE:
        pause_on_success = False
    if command == "menu":
        _tell_about_launcher_update()
        return cmd_menu(sys.argv[2:])
    if command not in COMMANDS:
        raise SystemExit("Unknown command. Use one of: menu, " + ", ".join(COMMANDS))
    return run_command(command, sys.argv[2:])


# --- Private helpers ---


def _command_menu(
    definitions: Sequence[Tuple[str, Sequence[str]]], settings_entry: Optional[_SettingsMenuEntry] = None
) -> None:
    """Use the same presentation for the main developer menu and its subgroups."""
    groups = [
        (
            title,
            [
                (name, name.ljust(22) + styled((COMMANDS[name].__doc__ or "").strip().splitlines()[0], ANSI_DIM))
                for name in group
            ],
        )
        for title, group in definitions
    ]
    _run_menu(groups, settings_entry)


def _open_settings_entry(entry: _SettingsMenuEntry) -> None:
    """Open entry 0: a file in VS Code (else Notepad), a folder in Explorer."""
    import os

    from pyapp.DONT_CHANGE.scripts.console_tools import open_in_editor, print_info

    path = entry.path
    if path.is_dir():
        os.startfile(str(path))  # noqa: S606 - a folder of this project, opened in Explorer
    else:
        open_in_editor(str(path))
    print_info(f"Opened {path}")


def _run_menu(
    groups: List[Tuple[str, List[Tuple[str, str]]]], settings_entry: Optional[_SettingsMenuEntry] = None
) -> None:
    """Numbered menu of (title, [(command, line)]) groups; runs the chosen command until Enter.

    The optional settings entry opens its file or folder when the user chooses 0.
    """
    names = [name for _, group in groups for name, _ in group]
    while True:
        if settings_entry is not None:
            print_heading("Settings")
            label = settings_entry.label.ljust(22)
            description = styled(settings_entry.description, ANSI_DIM)
            print(f"  {styled(' 0', ANSI_HEADING)}  {label}{description}")
        number = 1
        for title, group in groups:
            print_heading(title)
            print_choices((line for _, line in group), start=number)
            number += len(group)
        print()
        try:
            answer = ask("Choose a number (Enter = quit):").strip()
        except EOFError:  # no more input: the same as pressing Enter
            return
        if not answer:
            return
        if settings_entry is not None and answer == "0":
            try:
                _open_settings_entry(settings_entry)
            except OSError as error:
                print_error(f"Could not open {settings_entry.path}: {error}")
            continue
        lowest = 0 if settings_entry is not None else 1
        if not (answer.isdecimal() and 1 <= int(answer) <= len(names)):
            print_error(f"Please enter a number from {lowest} to {len(names)}.")
            continue
        try:
            selected = names[int(answer) - 1]
            run_command(selected, list(MENU_ARGUMENTS.get(selected, [])))
            if selected in SUBMENU_GROUPS:
                continue
        except Exception as error:
            problem = expected_problem(error)
            if problem is None:
                raise
            print_error(problem)
        # The menu would otherwise push the result out of sight.
        print()
        wait_for_enter("Press Enter to return to the menu.")


def _set_window_title_and_icon(command: str) -> None:
    """Give the window the app's icon and its launching filename as the title when available."""
    import os

    from pyapp.DONT_CHANGE import pyapp_settings as paths
    from pyapp.DONT_CHANGE.scripts.console_tools import set_terminal_icon, set_terminal_title

    title = os.environ.get("PYAPP_TERMINAL_TITLE")
    if not title:
        try:
            from pyapp.DONT_CHANGE.scripts.config import settings

            name = settings().program_name
        except Exception:
            name = "PyApp"  # a broken settings file is reported by the tool itself, right after this
        purpose = {"menu": "Developer Tools", "compilation": "Compilation Tools"}.get(command, command)
        title = f"{name} - {purpose}"
    set_terminal_title(title)
    set_terminal_icon(paths.ICON_PATH)


def _tell_about_launcher_update() -> None:
    """check_for_launcher_updates: mention a newer launcher release when the menu opens (once a day online)."""
    try:
        from pyapp.DONT_CHANGE.scripts.config import settings
        from pyapp.DONT_CHANGE.scripts.github.update_check import tell_about_update

        tell_about_update(settings().check_for_launcher_updates)
    except Exception:
        # A broken settings file is reported by the menu's own tools right after this.
        from pyapp.DONT_CHANGE.scripts.diagnostics import note_ignored

        note_ignored("launcher update check before the menu")
