"""Dispatch developer commands and present the interactive menus.

The Windows developer tools launcher routes through B/run.bat and entrypoint.py.
Command handlers live alongside this module.
"""

from __future__ import annotations

import sys
from functools import partial
from pathlib import Path
from typing import Callable, List, NamedTuple, Optional, Sequence, Tuple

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
from pyapp.DONT_CHANGE.scripts.dev_tools.common import run_menu_action
from pyapp.DONT_CHANGE.scripts.dev_tools.compilation import (
    cmd_clean_compilation,
    cmd_compilation_edit,
    cmd_compilation_help,
    cmd_compilation_presets,
    cmd_compilation_rebuild,
    cmd_compile_app,
    cmd_validate_syntax,
    configured_preset,
    preset_menu_groups,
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
from pyapp.DONT_CHANGE.scripts.dev_tools.self_contained import cmd_make_self_contained, cmd_undo_self_contained
from pyapp.DONT_CHANGE.scripts.dev_tools.update_launcher import cmd_update_launcher

# The shared entrypoint reads these from the executed module.
fail_message = "Dev tool failed: {e}"
pause_on_success = True

# Menus and terminals handle their own interaction before returning.
NO_PAUSE = {"menu", "terminal", "compilation"}


class _SettingsMenuEntry(NamedTuple):
    """A file opened by choosing 0 in a menu."""

    label: str
    description: str
    path: Path


class _MenuEntry(NamedTuple):
    """One numbered line of a menu and the command it runs."""

    command: str
    line: str
    arguments: Sequence[str] = ()
    default_name: str = ""  # set for the entry that Enter runs: its name in the question


_MenuGroup = Tuple[str, List[_MenuEntry]]  # title, entries


def cmd_startup_profile(arguments: List[str]) -> None:
    """Launch the app once in terminal mode and measure startup."""
    from pyapp.DONT_CHANGE.scripts.startup_profile import cmd_startup_profile as profile

    profile(arguments)


def cmd_compilation_menu(_arguments: List[str]) -> None:
    """Build an .exe or a Linux version of the app, and change the build settings."""

    def groups() -> List[_MenuGroup]:
        options = ["--on-existing", "prompt", "--preset"]
        default = configured_preset()
        about = f"Build local preset {default} with release options (start_test, also_folder)."
        release = "release-build".ljust(22) + styled(about, ANSI_DIM)
        return [
            ("Local release build", [_MenuEntry("compile-app", release, ("--on-existing", "prompt", "--release"))]),
            *(
                (
                    title,
                    [
                        _MenuEntry("compile-app", line, [*options, preset], preset if preset == default else "")
                        for preset, line in presets
                    ],
                )
                for title, presets in preset_menu_groups()
            ),
            *_command_groups(COMPILATION_GROUPS),
        ]

    _run_menu(groups)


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
    "compilation-rebuild": cmd_compilation_rebuild,
    "compilation-edit": cmd_compilation_edit,
    "compilation-help": cmd_compilation_help,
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
    "undo-self-contained": cmd_undo_self_contained,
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


# The compilation menu, below the presets.
COMPILATION_GROUPS = (
    ("Build for Linux (in WSL)", ("setup-linux", "compile-linux", "test-linux")),
    ("Build settings and help", ("compilation-edit", "compilation-rebuild", "compilation-help", "clean-compilation")),
)
# Every command except COMMAND_LINE_ONLY and those of the compilation menu, in the order and groups of the menu.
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
            "undo-self-contained",
            "update-launcher",
        ),
    ),
    ("Build", ("compilation",)),
    ("GitHub", ("report-problem", "request-feature", "check-for-updates", "release-app")),
)
COMMAND_LINE_ONLY = (
    "test",  # template development: run by DONT_CHANGE/pyapp_tools/tests/run_all.bat
    "compile-app",  # the compilation menu has an entry for each preset instead
    "compilation-presets",  # the compilation menu lists them
    "validate-syntax",  # every build does it first
)
# Menus, and commands that wait for Enter themselves: no pause after them.
NO_RETURN_PAUSE = ("compilation", "compilation-edit", "compilation-rebuild")
# Arguments a command gets when it is chosen in the menu (on the command line it gets none).
MENU_ARGUMENTS = {
    "run-tests": ["--choose"],
    "compile-linux": ["--choose", "--on-existing", "prompt"],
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
    print_banner(animate=True, blank_after=False)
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
    """A menu of commands with their descriptions."""
    _run_menu(lambda: _command_groups(definitions), settings_entry)


def _command_groups(definitions: Sequence[Tuple[str, Sequence[str]]]) -> List[_MenuGroup]:
    return [
        (
            title,
            [
                _MenuEntry(
                    name,
                    name.ljust(22) + styled((COMMANDS[name].__doc__ or "").strip().splitlines()[0], ANSI_DIM),
                    MENU_ARGUMENTS.get(name, ()),
                )
                for name in group
            ],
        )
        for title, group in definitions
    ]


def _open_settings_entry(entry: _SettingsMenuEntry) -> None:
    """Open entry 0 in VS Code (else Notepad)."""
    from pyapp.DONT_CHANGE.scripts.console_tools import open_in_editor, print_info

    open_in_editor(str(entry.path))
    print_info(f"Opened {entry.path}")


def _run_menu(load_groups: Callable[[], List[_MenuGroup]], settings_entry: Optional[_SettingsMenuEntry] = None) -> None:
    """Numbered menu of the groups, loaded anew each time; runs the chosen command until Enter.

    With a default entry, Enter runs that one.
    The optional settings entry opens its file when the user chooses 0.
    """
    while True:
        groups = load_groups()
        entries = [entry for _, group in groups for entry in group]
        default = next((entry for entry in entries if entry.default_name), None)
        if settings_entry is not None:
            print_heading("Settings")
            label = settings_entry.label.ljust(22)
            description = styled(settings_entry.description, ANSI_DIM)
            print(f"  {styled(' 0', ANSI_HEADING)}  {label}{description}")
        number = 1
        for title, group in groups:
            print_heading(title)
            print_choices((entry.line for entry in group), start=number)
            number += len(group)
        print()
        try:
            enter = default.default_name if default else "quit"
            answer = ask(f"Choose a number (Enter = {enter}):").strip()
        except EOFError:  # no more input: quit
            return
        selected = None if answer else default
        if answer.lower() == "q" or not (answer or selected):
            return
        if settings_entry is not None and answer == "0":
            try:
                _open_settings_entry(settings_entry)
            except OSError as error:
                print_error(f"Could not open {settings_entry.path}: {error}")
            continue
        lowest = 0 if settings_entry is not None else 1
        if answer.isdecimal() and 1 <= int(answer) <= len(entries):
            selected = entries[int(answer) - 1]
        if selected is None:
            print_error(f"Please enter a number from {lowest} to {len(entries)}.")
            continue
        succeeded = run_menu_action(partial(run_command, selected.command, list(selected.arguments)))
        if not succeeded or selected.command in NO_RETURN_PAUSE:
            continue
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
