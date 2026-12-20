"""Setup: prepare uv, Python and the packages, then create the shortcuts and remove stale ones.

Run by "Setup - run first and after folder move.cmd".
"""

from __future__ import annotations

import os
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Dict, List, Tuple, Union

from pyapp.DONT_CHANGE.pyapp_settings import (
    DEV_SETTINGS_PATH,
    ICON_PATH,
    INSTALL_ENVIRONMENT_WHEN_GENERATING_SHORTCUTS,
    LAUNCHER_VERSION,
    SHORTCUT_OUTPUT_DIR,
)
from pyapp.DONT_CHANGE.scripts.banner import print_banner, version_label
from pyapp.DONT_CHANGE.scripts.config import app_version_text, settings, validate
from pyapp.DONT_CHANGE.scripts.console_tools import (
    ANSI_DIM,
    ANSI_GOOD,
    print_heading,
    print_info,
    print_success,
    print_warn,
    set_terminal_icon,
    set_terminal_title,
    styled,
)
from pyapp.DONT_CHANGE.scripts.desktop.download_mark import remove_download_marks
from pyapp.DONT_CHANGE.scripts.desktop.shortcuts import (
    CSIDL_DESKTOPDIRECTORY,
    CSIDL_PROGRAMS,
    HEADLESS_KINDS,
    ZERO_WIDTH_SPACE,
    create_windows_startup_shortcut,
    generate_shortcut,
    leftover_shortcuts,
    main_start_kind,
    project_app_id,
    read_created_shortcuts,
    read_start_link,
    remove_shortcuts,
    shortcut_definitions,
    shortcut_filename,
    shortcut_targets,
    special_folder,
    start_menu_name,
    sync_jump_lists,
    write_created_shortcuts,
)
from pyapp.DONT_CHANGE.scripts.diagnostics import note_ignored
from pyapp.DONT_CHANGE.scripts.errors import git_missing
from pyapp.DONT_CHANGE.scripts.github.app_hooks import HOOKS_PATH, sync_git_hooks
from pyapp.DONT_CHANGE.scripts.github.app_workflows import sync_app_workflows, wanted_workflows
from pyapp.DONT_CHANGE.scripts.github.template_workflows import remove_template_contributing, remove_template_workflows
from pyapp.DONT_CHANGE.scripts.launcher_ui import delete_finished_run_folders
from pyapp.DONT_CHANGE.scripts.standalone.file_tools import make_abs_path_relative_to_file, sanitize_filename

pause_on_success = True


def _short(path: str) -> str:
    """A path for display, with the user profile folder as %USERPROFILE%."""
    home = str(Path("~").expanduser())
    if os.path.normcase(path).startswith(os.path.normcase(home) + os.sep):
        return "%USERPROFILE%" + path[len(home) :]
    return path


def _short_name(name: str, program_name: str) -> str:
    """ "App (Logs)" as "Logs" for the compact list; other names unchanged."""
    rest = name[len(program_name) :].strip() if name.startswith(program_name) else ""
    if rest.startswith("(") and rest.endswith(")"):
        return rest[1:-1].strip() or name
    return name


def sync_workflows(s: Union[ModuleType, SimpleNamespace]) -> Tuple[List[str], List[str]]:
    """The app's GitHub workflows as the settings say: (added or updated, removed)."""
    try:
        return sync_app_workflows(wanted_workflows(s))
    except OSError as error:  # e.g. a read-only file; the app and its shortcuts work without them
        print_warn(f"Could not update the GitHub workflows: {error}")
        return [], []


def sync_start_link(s: object, app_id: str) -> str:
    """Register the browser terminal's start link (with its shortcut), remove an outdated one; returns its scheme."""
    from pyapp.DONT_CHANGE.scripts import browser_links

    previous = read_start_link()
    current = ""
    try:
        if getattr(s, "browser_terminal_shortcut_name", ""):
            name = browser_links.scheme(app_id)
            if browser_links.register_start_link(name, app_id, ICON_PATH):
                current = name
            else:
                print_warn(
                    f'"{name}://" belongs to another program, so there is no start link for the browser terminal.'
                )
        # E.g. after renaming the program or disabling the browser terminal shortcut.
        if previous and previous != current:
            browser_links.unregister_start_link(previous)
    except OSError:
        note_ignored("browser terminal start link")
    return current


def start_hint(name: str, in_start_menu: bool) -> str:
    """How to start the app after Setup, or "" without a shortcut (its name) that starts it."""
    if not name:
        return ""
    places = "the Start Menu or the project folder" if in_start_menu else "the project folder"
    return f'Start your app: open "{name}" in {places}.'


def main() -> None:
    """Optionally prepare the environment, then create the enabled shortcuts and remove stale ones."""
    s = settings()
    validate(s)
    set_terminal_title(f"Setup - {s.program_name}")  # Windows Terminal's narrow tabs cut off the end
    set_terminal_icon(ICON_PATH)
    print_banner(show_version=False, animate=True)
    app_version = app_version_text(s)
    if app_version:
        print(f"App {version_label(app_version)}")
    print(f"Launcher {version_label(LAUNCHER_VERSION)}")
    app_id = project_app_id(s.program_name)
    targets_by_kind = shortcut_targets(s)
    definitions = shortcut_definitions(s, app_id)
    filenames = [shortcut_filename(d[1]).casefold() for d in definitions]
    if len(filenames) != len(set(filenames)):
        raise ValueError("Shortcut names collide after Windows filename sanitization; choose distinct names.")
    if INSTALL_ENVIRONMENT_WHEN_GENERATING_SHORTCUTS:
        from pyapp.DONT_CHANGE.scripts.env.pythons import interpreter_version, version_text
        from pyapp.DONT_CHANGE.scripts.env.venv import ensure_environment

        print_heading("Environment")
        app = ensure_environment(interactive=True)
        where = "code\\pyapp\\generated\\.venv"
        print(
            f"  {styled('ready', ANSI_GOOD)}  Python {version_text(interpreter_version(app.exe))}  {styled(where, ANSI_DIM)}"
        )
    if s.user_settings_path:
        settings_file = make_abs_path_relative_to_file(s.user_settings_path, DEV_SETTINGS_PATH)
        if not Path(settings_file).exists():
            print()
            print_warn(
                f'The user settings file does not exist: "{settings_file}". '
                "Change user_settings_path in developer_settings.py, or make sure the file exists at this path. "
                'Set user_settings_path = "" to disable the Settings shortcut.'
            )
    from pyapp.DONT_CHANGE.scripts.desktop.splash import warn_about_long_messages

    warn_about_long_messages(s)
    # Unzipped from a browser download: Windows would warn before every script of the folder.
    unblocked = remove_download_marks(Path(SHORTCUT_OUTPUT_DIR))
    if unblocked:
        print_info(f"Removed the download mark from {unblocked} script files, so Windows no longer warns before them.")
    for kind in ("logs", "crash_logs"):
        if targets_by_kind[kind]:
            Path(targets_by_kind[kind]).mkdir(parents=True, exist_ok=True)  # so the shortcut can open it right away

    template_files_removed = 0
    try:
        # Before the app's own workflows are added, which would count as "something else".
        template_files_removed = len(remove_template_workflows())
        template_files_removed += remove_template_contributing()
    except Exception:
        note_ignored("remove_template_workflows")  # tidying only; the files do nothing in an app
    if template_files_removed:
        files = "1 file" if template_files_removed == 1 else f"{template_files_removed} files"
        print_info(f"Removed {files} from .github that only PyApp-Template itself needs.")
    added, removed_workflows = sync_workflows(s)
    if added or removed_workflows:
        print_heading("GitHub Actions")
        for name in added:
            print(f"  {styled('+', ANSI_GOOD)} {name}")
        for name in removed_workflows:
            print(f"  {styled('-', ANSI_DIM)} {styled('removed ' + name, ANSI_DIM)}")

    hook_checks = list(s.git_hooks)
    try:
        if any(getattr(s, "test_runs", {}).get(key) for key in ("commit", "commit_main", "push", "push_main")):
            hook_checks.append("test_runs")
        hooks = sync_git_hooks(hook_checks)
    except Exception:
        hooks = ""
        note_ignored("sync_git_hooks")  # the app runs without its Git hooks
    if hooks == "on":
        print_info(f"Git hooks on ({', '.join(hook_checks) or 'code/git_hooks'}): core.hooksPath = {HOOKS_PATH}")
    elif hooks == "off":
        print_info("Git hooks off: removed core.hooksPath, as git_hooks is empty.")
    elif hooks == "no git":
        print_warn(
            git_missing(
                "git_hooks: without it, the checks before commits do not run",
                "Then run Setup again. The Git inside GitHub Desktop is not found by other programs.",
            )
        )
    elif hooks.startswith("other:"):
        print_info(
            f"git_hooks is not active: this repository's core.hooksPath is {hooks[6:]!r}, set by something else."
        )

    folders_by_label = [("project folder", SHORTCUT_OUTPUT_DIR)]
    if s.start_menu_shortcuts:
        start_menu = str(Path(special_folder(CSIDL_PROGRAMS)) / sanitize_filename(s.program_name))
        folders_by_label.append(("Start Menu", start_menu))
    desktop = special_folder(CSIDL_DESKTOPDIRECTORY) if s.desktop_shortcuts else None
    print_heading("Shortcuts")
    created: List[str] = []
    previous = read_created_shortcuts()
    names_by_kind = {d[0]: d[1] for d in definitions}
    main_kind = main_start_kind(names_by_kind, s.program_name)
    names_by_places: Dict[str, List[str]] = {}  # one line per set of places, not per shortcut
    try:
        for kind, name, icon, launcher, args, shortcut_app_id, description in definitions:
            places = list(folders_by_label)
            if desktop and kind in s.desktop_shortcuts:
                places.append(("Desktop", desktop))
            for label, folder in places:
                created.append(
                    generate_shortcut(
                        start_menu_name(kind, name, s.program_name) if label == "Start Menu" else name,
                        icon,
                        launcher,
                        args=args,
                        app_id=shortcut_app_id,
                        description=description,
                        start_minimized=kind != "stop",  # Stop shows a short countdown
                        output_dir=folder,
                        headless=kind in HEADLESS_KINDS,
                        # The Start menu recommends one new shortcut; not e.g. STOP.
                        promote=kind == main_kind,
                    )
                )
            names_by_places.setdefault(", ".join(label for label, _ in places), []).append(
                _short_name(name, s.program_name)
            )
        for where, names in names_by_places.items():
            print(f"  {styled('+', ANSI_GOOD)} {len(names)} in {where}  {styled(', '.join(names), ANSI_DIM)}")
        try:
            from pyapp.DONT_CHANGE.pyapp_settings import BROWSER_APP_ID_SUFFIX, NO_TERMINAL_APP_ID_SUFFIX
            from pyapp.DONT_CHANGE.scripts.desktop.win_notifications import sync_app_ids

            # Every way to start has its own identity; notifications use the one of the running start.
            sync_app_ids([app_id, app_id + NO_TERMINAL_APP_ID_SUFFIX, app_id + BROWSER_APP_ID_SUFFIX], s.program_name)
        except OSError as error:
            print_warn(f"Could not register the app for Windows notifications: {error}")
        try:
            sync_jump_lists(s, app_id)
        except OSError as error:
            print_warn(f"Could not write the taskbar jump list: {error}")
        startup_shortcut = create_windows_startup_shortcut(s, app_id)
        if startup_shortcut:
            created.append(startup_shortcut)
            print(f"  {styled('+', ANSI_GOOD)} Windows sign-in  {styled(_short(startup_shortcut), ANSI_DIM)}")
    except BaseException:
        # Stopped halfway (e.g. a Desktop write blocked by Controlled Folder Access): record every
        # shortcut that exists now, so the next Setup or remove_shortcuts still knows about it.
        write_created_shortcuts(previous + created, read_start_link())
        raise
    removed = remove_shortcuts(previous, keep=created)
    start_link = sync_start_link(s, app_id)
    write_created_shortcuts(created + leftover_shortcuts(previous, removed + created), start_link)
    from pyapp.DONT_CHANGE.scripts.desktop.batch_shortcuts import sync

    batches = sync(s, app_id, Path(SHORTCUT_OUTPUT_DIR))
    if batches:
        print_success(f"Created {len(batches)} batch entry points in batch_shortcuts.")
    if removed:
        stems = [Path(path).stem.replace(ZERO_WIDTH_SPACE, "") for path in removed]
        names = list(dict.fromkeys(_short_name(stem, s.program_name) for stem in stems))
        print(f"  {styled(f'- {len(removed)} old removed  ' + ', '.join(names), ANSI_DIM)}")
    if s.browser_terminal_shortcut_name:
        from pyapp.DONT_CHANGE.scripts.browser_links import page_url

        print_heading("Browser terminal")
        print(f"  bookmark    {page_url(s, app_id)}  {styled('(while running)', ANSI_DIM)}")
        if start_link:
            print(f"  start link  {start_link}://start")
    delete_finished_run_folders()
    from pyapp.DONT_CHANGE.scripts.github.update_check import tell_about_update

    tell_about_update(s.check_for_launcher_updates)
    from pyapp.DONT_CHANGE.scripts.hidden_caches import apply_root_visibility, hide_cache_folders

    hide_cache_folders()
    apply_root_visibility(s.hide_root_items)
    if INSTALL_ENVIRONMENT_WHEN_GENERATING_SHORTCUTS:
        # Last, so the shortcuts exist whatever is chosen: a requirements.txt or pyproject.toml
        # that came with the app's code, with packages "packages" lacks.
        from pyapp.DONT_CHANGE.scripts.dev_tools.package_files import check_package_files

        check_package_files()
    try:
        from pyapp.DONT_CHANGE.scripts.dev_tools.migration import run_first_migration_check

        run_first_migration_check()  # an existing app moved onto the launcher: what may still need changing
    except Exception:
        note_ignored("run_first_migration_check")
    print()
    set_terminal_title(f"Setup completed - {s.program_name}")
    print_success(" Setup completed. ")
    hint = start_hint(names_by_kind.get(main_kind, ""), s.start_menu_shortcuts)
    if hint:
        print_info(hint)
