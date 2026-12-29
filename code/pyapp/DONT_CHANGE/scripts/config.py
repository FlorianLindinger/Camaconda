"""Load developer_settings.py, fill in defaults and read its values (settings_validation.py checks them)."""

from __future__ import annotations

import ast
import importlib
import os
import re
from pathlib import Path, PurePosixPath
from types import ModuleType, SimpleNamespace
from typing import Any, Dict, List, Mapping, Optional, Union

from pyapp.DONT_CHANGE.pyapp_settings import (
    BACKEND_DIR,
    DEFAULT_SETTINGS_PATH,
    DEV_SETTINGS_PATH,
)
from pyapp.DONT_CHANGE.scripts.errors import SettingsError
from pyapp.DONT_CHANGE.scripts.standalone.python_request import range_ends

# Read by scripts/bootstrap/resolve_runtime.py before Python exists; must stay one-line literals.
BOOTSTRAP_SETTINGS = (
    "python_version",
    "python_source",
    "uv_prefer",
    "uv_install_if_missing",
    "uv_version",
    "register_python_globally",
    "uv_cache",
    "use_system_certificates",
)

CHOICES = {
    "keyboard_interrupt_action": ("interrupt", "ignore", "confirm"),
    "start_with_windows": ("", "no_terminal", "terminal", "browser"),
    "windows_startup_launch_mode": ("no_terminal", "terminal", "browser"),
    "confirm_on_close": ("prompt", "block", "close", "hide"),
    "traceback_link_editor": ("vscode", "cursor", "pycharm", ""),
    "python_source": ("local", "uv_user", "system"),
    "uv_prefer": ("global", "local"),
    "uv_install_if_missing": ("global", "local", "never"),
    "uv_cache": ("global", "local"),
    "instance_policy": ("allow", "focus", "prevent", "replace", "ask"),
    "app_window_title_bar": ("dark", "light", "windows", ""),
    "start_window": ("normal", "minimized", "maximized"),
}
SHORTCUT_KINDS = (
    "terminal",
    "no_terminal",
    "browser_terminal",
    "stop",
    "settings",
    "logs",
    "crash_logs",
    "open_code",
    "folder",
    "help",
)
JUMP_LIST_EXTRAS = (
    "project_folder",
    "minimize_to_tray",
    "report_problem",
    "request_feature",
    "check_for_updates",
    "change_version",
    "restart",
    "always_on_top",
)
# GitHub Actions an app can choose in github_actions; each kind has one workflow template.
APP_WORKFLOWS = (
    "leaks-main",
    "leaks-all",
    "checks-main",
    "checks-all",
    "compile-main",
    "compile-all",
    "updates-monthly",
    "leaks",
    "checks",
    "compile",
)
# Checks an app can choose in git_hooks (scripts/github/app_hooks.py).
GIT_HOOKS = ("leaks", "ruff", "pyrefly", "tests")
TEST_EVENTS = ("commit", "commit_main", "push", "push_main", "github_actions", "scheduled")
AUTO_SUITES = ("smoke", "standard", "slow", "all")
APP_CHECK_EXCLUDES_HELP = "use a list of repository-relative folder paths without wildcards, commas or '..'"
BOOLEANS = (
    "show_splash_screen_for_no_terminal_start",
    "show_program_name_banner",
    "set_app_window_icon",
    "set_app_window_title",
    "app_window_always_on_top",
    "remember_app_window_placement",
    "close_app_window_to_tray",
    "notify_when_hidden_in_tray",
    "start_maximized",
    "prevent_sleep",
    "keep_display_awake",
    "icon_symbol_tile",
    "generate_batch_shortcuts_for_args_launch",
    "terminal_always_on_top",
    "terminal_allow_minimize",
    "terminal_allow_maximize",
    "allow_minimize",
    "allow_maximize",
    "highlight_on_success",
    "highlight_on_failure",
    "taskbar_flash_on_success",
    "taskbar_flash_on_failure",
    "have_running_animation_in_taskbar",
    "windows_notification_on_success",
    "windows_notification_on_failure",
    "hide_minimize_button",
    "hide_maximize_button",
    "always_on_top",
    "register_python_globally",
    "use_system_certificates",
    "start_menu_shortcuts",
    "use_shortcut_start_folder",
    "start_minimized",
    "bring_to_front_on_first_print",
    "use_classic_terminal",
    "enable_log_for_terminal_start",
    "keep_log_without_prints",
    "enable_log_for_no_terminal_start",
    "enable_crash_log",
    "open_crash_log_after_failure",
    "check_for_launcher_updates",
    "check_for_app_updates",
    "problem_reports",
    "feature_requests",
    "play_sound_after_success",
    "play_sound_after_failure",
    "log_path_is_relative_to_start_folder_if_relative",
    "crash_log_path_is_relative_to_start_folder_if_relative",
)


OUTCOMES = ("success", "failure", "keyboard_interrupt")
# Older settings that the settings file no longer lists, with their values. An app made with an older launcher can
# still set them, e.g. to keep its own log folder in portable mode.
OLDER_SETTINGS: Dict[str, object] = {
    "log_path": "..\\..\\logs\\log_%Y-%m-%d_%H-%M-%S.txt",
    "crash_log_path": "..\\..\\crash logs\\crash_log_%Y-%m-%d_%H-%M-%S.txt",
    "log_path_is_relative_to_start_folder_if_relative": False,
    "crash_log_path_is_relative_to_start_folder_if_relative": False,
    # Replaced by start_window, working_directory, RENAMED_SWITCHES and start_with_windows
    # (apply_merged_settings).
    "start_minimized": False,
    "start_maximized": False,
    "use_shortcut_start_folder": False,
    "hide_minimize_button": False,
    "hide_maximize_button": False,
    "allow_minimize": True,
    "allow_maximize": True,
    "always_on_top": False,
    "windows_startup_launch_mode": "terminal",
    # No effect: the crash window always offers to copy the report, and terminals always wrap long lines.
    "crash_report_copy_button": True,
    "wrap_terminal_output": True,
}
# {older switch: (its value that was not the default, the setting that replaced it, its value then)}
RENAMED_SWITCHES = {
    "hide_minimize_button": (True, "terminal_allow_minimize", False),
    "hide_maximize_button": (True, "terminal_allow_maximize", False),
    "allow_minimize": (False, "terminal_allow_minimize", False),
    "allow_maximize": (False, "terminal_allow_maximize", False),
    "always_on_top": (True, "terminal_always_on_top", True),
}
# {older name: the setting that replaced it with the same values}
RENAMED_SETTINGS = {f"title_after_{outcome}": f"terminal_title_after_{outcome}" for outcome in OUTCOMES}
# working_directory: the folder Windows starts the shortcut in. Windows forbids < and > in folder names.
SHORTCUT_START_FOLDER = "<shortcut>"
# The file name in the default of an older path comes from the setting that replaced it.
LOG_FILE_NAMES = {"log_path": "log_file_name", "crash_log_path": "crash_log_file_name"}
# What can happen when the app ends: {list setting: {action in it: the setting name the launcher reads}}. An app made
# with an older launcher can still set those names directly, instead of the list.
EVENT_ACTIONS: Dict[str, Dict[str, str]] = {
    "on_success": {
        "close": "close_after_success",
        "sound": "play_sound_after_success",
        "notify": "windows_notification_on_success",
        "flash": "taskbar_flash_on_success",
        "highlight": "highlight_on_success",
        "to_front": "bring_to_front_after_success",
        "open_log": "open_log_file_after_success",
    },
    "on_failure": {
        "close": "close_after_failure",
        "sound": "play_sound_after_failure",
        "notify": "windows_notification_on_failure",
        "flash": "taskbar_flash_on_failure",
        "highlight": "highlight_on_failure",
        "to_front": "bring_to_front_after_failure",
        "open_log": "open_log_file_after_failure",
        "open_crash_log": "open_crash_log_after_failure",
    },
    "on_ctrl_c": {
        "close": "close_after_keyboard_interrupt",
        "open_log": "open_log_file_after_keyboard_interrupt",
    },
}
PRINT_POSTFIX_SETTINGS = ("print_postfix", "input_postfix", "log_print_postfix", "log_input_postfix")
SHORTCUT_NAME_SETTINGS = (
    "terminal_shortcut_name",
    "no_terminal_shortcut_name",
    "browser_terminal_shortcut_name",
    "open_settings_shortcut_name",
    "stop_shortcut_name",
    "open_log_folder_shortcut_name",
    "open_crash_log_folder_shortcut_name",
    "open_code_shortcut_name",
    "open_folder_shortcut_name",
    "open_help_shortcut_name",
)


# A requirement starts with a distribution name (PEP 508); uv checks the rest (versions, extras, markers).
REQUIREMENT_START = re.compile(r"\s*[A-Za-z0-9][A-Za-z0-9._-]*\s*($|[\[(<>=!~;@ ])")


def main_script_path(s: Optional[Union[ModuleType, SimpleNamespace]] = None) -> str:
    """Absolute path of the file the launcher runs (main_script_path in developer_settings.py)."""
    return resolve_main_script((s or settings()).main_script_path)


def help_target(s: Union[ModuleType, SimpleNamespace]) -> str:
    """What the Help shortcut and the jump list's help entry open: help_url_or_path as given for a web address, else its file's path.

    Returns "" without help_url_or_path or when its file does not exist. Relative paths start at developer_settings.py.
    """
    value = getattr(s, "help_url_or_path", "")
    if not isinstance(value, str) or not value.strip():
        return ""
    if re.match(r"[A-Za-z][A-Za-z0-9+.-]+:", value):  # a scheme such as https: (a drive letter has one letter)
        return value
    # Keep os.path.isabs: rooted Windows paths have different pathlib semantics on Python 3.8-3.12.
    path = value if os.path.isabs(value) else os.path.normpath(str(Path(DEV_SETTINGS_PATH).parent / value))  # noqa: PTH117
    return path if Path(path).is_file() else ""


def resolve_main_script(value: str) -> str:
    """Absolute path for a main_script_path; a relative one starts at developer_settings.py."""
    # Keep os.path.isabs: rooted Windows paths have different pathlib semantics on Python 3.8-3.12.
    return value if os.path.isabs(value) else os.path.normpath(str(Path(BACKEND_DIR) / value))  # noqa: PTH117


def parse_requirements(text: str) -> List[str]:
    """The packages of a pasted requirements.txt: one per line, without comments and --hash options."""
    entries = []
    pending = ""
    # The extra "" ends a continuation on the last line.
    for raw in [*text.splitlines(), ""]:
        # Like pip, join a line ending in a backslash with the next one first, so the --hash
        # options that tools like pip-compile put on their own lines are removed with them.
        if raw.rstrip().endswith("\\"):
            pending += raw.rstrip()[:-1] + " "
            continue
        line, pending = pending + raw, ""
        line = re.sub(r"(^|\s)#.*$", "", line)  # pip's rule: "#" starts a comment only after whitespace
        line = re.sub(r"(^|\s)--hash=\S+", "", line).strip()
        if line:
            entries.append(line)
    return entries


def requirements_file_path(s: Union[ModuleType, SimpleNamespace]) -> Optional[str]:
    """Absolute path of requirements_path (relative to developer_settings.py), or None."""
    value = getattr(s, "requirements_path", "")
    if not isinstance(value, str) or not value:
        return None  # validate() reports a value that is not a path
    # Keep os.path.isabs: rooted Windows paths have different pathlib semantics on Python 3.8-3.12.
    return value if os.path.isabs(value) else os.path.normpath(str(Path(DEV_SETTINGS_PATH).parent / value))  # noqa: PTH117


def project_source(s: Union[ModuleType, SimpleNamespace]) -> Optional[Path]:
    """The read-only external pyproject.toml, when selected through requirements_path."""
    path = requirements_file_path(s)
    return Path(path) if path and Path(path).name.lower() == "pyproject.toml" else None


def require_editable_packages(s: Union[ModuleType, SimpleNamespace]) -> None:
    """Reject project package edits before uv can change the environment or lock."""
    source = project_source(s)
    if source:
        from pyapp.DONT_CHANGE.scripts.errors import SetupError

        raise SetupError(f"Read-only package source: edit {source} directly, then run the sync dev tool.")


def requirements_file_entries(s: Union[ModuleType, SimpleNamespace]) -> List[str]:
    """The packages of requirements_path ([] without one)."""
    path = requirements_file_path(s)
    if path is None:
        return []
    try:
        text = Path(path).read_text(encoding="utf-8-sig")
    except UnicodeError as error:
        raise SettingsError(f"requirements_path: {path} must be UTF-8 ({error}).") from None
    except OSError as error:
        raise SettingsError(
            f'requirements_path: "{path}" cannot be read ({error.strerror or error}).\n'
            "    Change requirements_path in developer_settings.py, or make sure the file exists and is readable "
            'at this path. Set requirements_path = "" if no requirements file is needed.'
        ) from None
    if project_source(s):
        from pyapp.DONT_CHANGE.pyapp_settings import PYPROJECT_PATH
        from pyapp.DONT_CHANGE.scripts.env.project_dependencies import dependencies

        if Path(path).resolve() == Path(PYPROJECT_PATH).resolve():
            raise SettingsError("requirements_path cannot point at the launcher's generated pyproject.toml.")
        try:
            return dependencies(text, getattr(s, "dependency_groups", []))
        except (ValueError, TypeError) as error:
            raise SettingsError(f"requirements_path: {path}: {error}") from None
    return parse_requirements(text)


def package_entries(s: Union[ModuleType, SimpleNamespace]) -> List[str]:
    """Parse the packages setting without changing its string value in the settings module."""
    value = getattr(s, "packages", None)
    if not isinstance(value, str):
        raise SettingsError('packages: use a requirements string, one package per line; use "" for no packages.')
    return parse_requirements(value)


def all_packages(s: Union[ModuleType, SimpleNamespace]) -> List[str]:
    """What the environment gets: "packages", then the packages of requirements_path."""
    entries = package_entries(s)
    if entries and project_source(s):
        raise SettingsError("Leave packages empty when requirements_path selects pyproject.toml.")
    return entries + requirements_file_entries(s)


def requirement_key(requirement: str) -> str:
    """The normalized project name of a requirement, e.g. "Pillow_SIMD>=9" -> "pillow-simd"."""
    match = re.match(r"\s*([A-Za-z0-9][A-Za-z0-9._-]*)", requirement)
    return re.sub(r"[-_.]+", "-", match.group(1) if match else requirement).lower()


def app_check_excludes(value: object) -> Optional[List[str]]:
    """Normalize app checker paths, or return None for an invalid setting."""
    if not isinstance(value, (list, tuple)):
        return None
    folders: List[str] = []
    for item in value:
        if not isinstance(item, str) or re.search(r'[\x00-\x1f*?\[\]{},<>:"|!]', item):
            return None
        folder = PurePosixPath(item.replace("\\", "/"))
        if not folder.parts or folder.is_absolute() or ".." in folder.parts:
            return None
        folders.append(folder.as_posix())
    return folders


def settings() -> ModuleType:
    """Import developer_settings, turning any error in the file into a short actionable message."""
    from pyapp.DONT_CHANGE.scripts.entrypoint import settings_file_problem

    try:
        module = importlib.import_module("pyapp.developer_settings")
    except Exception as error:
        problem = settings_file_problem(error)
        if problem is None:
            raise
        raise SettingsError(problem) from None
    fill_missing_settings(module)
    if getattr(module, "user_state_mode", "") == "prompt":
        vars(module)["user_state_mode"] = "prompt_installed"  # Keep older projects working.
    vars(module)["open_folder_path"] = with_program_name(
        getattr(module, "open_folder_path", ""), getattr(module, "program_name", "")
    )
    for name in SHORTCUT_NAME_SETTINGS:
        value = getattr(module, name, "")
        if isinstance(value, str) and FOLDER_PLACEHOLDER in value:
            setattr(module, name, with_folder_name(value, getattr(module, "open_folder_path", "")))
    return module


# In a shortcut name: the last folder of open_folder_path. Windows forbids < and > in file names,
# so the token never clashes with a real name.
FOLDER_PLACEHOLDER = "<folder>"


def with_program_name(folder: Any, program_name: object) -> Any:
    """open_folder_path with {program_name} replaced, as in user_data_folder."""
    if not isinstance(folder, str) or "{program_name}" not in folder:
        return folder
    from pyapp.DONT_CHANGE.scripts.standalone.file_tools import sanitize_filename

    return folder.replace("{program_name}", sanitize_filename(str(program_name), max_length=100))


def with_folder_name(name: str, open_folder_path: object) -> str:
    """name with FOLDER_PLACEHOLDER replaced by the capitalized last folder of open_folder_path ("Folder" if none)."""
    from pathlib import PureWindowsPath

    folder = PureWindowsPath(open_folder_path).name.strip("{}") if isinstance(open_folder_path, str) else ""
    return name.replace(FOLDER_PLACEHOLDER, folder[:1].upper() + folder[1:] if folder else "Folder")


def default_setting_expressions(path: Optional[str] = None) -> Dict[str, ast.expr]:
    """{name: expression node} of every top-level setting in the defaults file (last one wins)."""
    path = path or DEFAULT_SETTINGS_PATH
    with Path(path).open(encoding="utf-8") as stream:
        tree = ast.parse(stream.read(), path)
    expressions = {}
    for node in tree.body:
        if isinstance(node, (ast.Assign, ast.AnnAssign)) and node.value is not None:
            for name in assigned_names(node):
                expressions[name] = node.value
    return expressions


def fill_missing_settings(module: Union[ModuleType, SimpleNamespace]) -> List[str]:
    """Give settings that the project's file lacks their default value; return their names.

    Defaults may refer to other settings (f"{program_name}"), which then use the project's values.
    """
    if hasattr(module, "MISSING_SETTINGS_FILLED_IN"):
        return module.MISSING_SETTINGS_FILLED_IN
    filled = []
    try:
        expressions = default_setting_expressions()
    except OSError:
        expressions: Dict[str, ast.expr] = {}
    for name, expression in expressions.items():
        if hasattr(module, name):
            continue
        try:
            # Evaluate expressions only from the bundled defaults, including references and f-strings.
            value = eval(compile(ast.Expression(expression), DEFAULT_SETTINGS_PATH, "eval"), vars(module))  # noqa: S307
        except Exception:
            from pyapp.DONT_CHANGE.scripts.diagnostics import note_ignored

            note_ignored(f"default of {name}")  # validate() then reports the setting as missing
            continue
        setattr(module, name, value)
        filled.append(name)
    for path, name in LOG_FILE_NAMES.items():
        if hasattr(module, path) and name in filled:
            filled.remove(name)  # the project sets the whole path: no note about the name
    apply_merged_settings(module, filled)
    fill_older_settings(module)
    apply_event_actions(module, filled)
    _add_newer_menu_entries(module)
    vars(module)["MISSING_SETTINGS_FILLED_IN"] = filled
    return filled


def fill_older_settings(module: Union[ModuleType, SimpleNamespace]) -> None:
    """Give the settings that are no longer listed their default, unless the project's file sets them."""
    for name, default in OLDER_SETTINGS.items():
        if hasattr(module, name):
            continue
        value = default
        file_name = getattr(module, LOG_FILE_NAMES.get(name, ""), None)
        if isinstance(value, str) and isinstance(file_name, str):
            value = value.rpartition("\\")[0] + "\\" + file_name
        setattr(module, name, value)


def apply_merged_settings(module: Union[ModuleType, SimpleNamespace], filled: List[str]) -> None:
    """Let the older settings that others replaced still work, and set start_minimized / start_maximized.

    Values of a wrong type stay as they are, so validate() reports them.
    """
    states = ("minimized", "maximized")  # maximized wins, so it is last
    own = [state for state in states if hasattr(module, "start_" + state)]
    vars(module)["START_WINDOW_TWICE"] = ["start_" + state for state in own if "start_window" not in filled]
    if own and "start_window" in filled:
        filled.remove("start_window")  # the project uses the older settings: no note about the new one
        for state in own:
            if getattr(module, "start_" + state) is True:
                vars(module)["start_window"] = state
    for state in states:
        if state not in own:
            setattr(module, "start_" + state, getattr(module, "start_window", "") == state)
    if getattr(module, "use_shortcut_start_folder", False) is True and not getattr(module, "working_directory", ""):
        vars(module)["working_directory"] = SHORTCUT_START_FOLDER
    for older, (changed, name, value) in RENAMED_SWITCHES.items():
        if hasattr(module, older) and name in filled:
            filled.remove(name)  # no note about the new name either
        if getattr(module, older, None) is changed:
            setattr(module, name, value)
    for older, name in RENAMED_SETTINGS.items():
        if hasattr(module, older) and (name in filled or not hasattr(module, name)):
            setattr(module, name, getattr(module, older))
            if name in filled:
                filled.remove(name)
    # start_with_windows was True or False, and windows_startup_launch_mode said how.
    at_sign_in = getattr(module, "start_with_windows", None)
    if isinstance(at_sign_in, bool):
        mode = getattr(module, "windows_startup_launch_mode", "terminal")
        if mode not in CHOICES["windows_startup_launch_mode"]:
            mode = "terminal"  # validate() reports the unknown mode
        vars(module)["start_with_windows"] = mode if at_sign_in else ""


def apply_event_actions(module: Union[ModuleType, SimpleNamespace], filled: List[str]) -> None:
    """Set the single settings of EVENT_ACTIONS from the lists, except those the project's file sets itself."""
    both = {}
    for event, actions in EVENT_ACTIONS.items():
        own = [name for name in actions.values() if hasattr(module, name)]
        if own and event in filled:
            filled.remove(event)  # the project uses the single settings: no note about the list
        elif own and hasattr(module, event):
            both[event] = own
        chosen = getattr(module, event, None)
        for action, name in actions.items():
            if name not in own:
                setattr(module, name, isinstance(chosen, (list, tuple)) and action in chosen)
        if own and event not in both:
            # The list then says what really happens, e.g. for settings-diff.
            setattr(module, event, [action for action, name in actions.items() if getattr(module, name) is True])
    vars(module)["EVENT_SETTINGS_TWICE"] = both


def _add_newer_menu_entries(module: Union[ModuleType, SimpleNamespace]) -> None:
    """Show change_version also in apps whose taskbar_jump_list was written before the entry existed.

    "off" in the app's list hides it. Without check_for_updates the app chose not to offer updates.
    """
    menu = getattr(module, "taskbar_jump_list", None)
    if not isinstance(menu, dict) or "change_version" in menu or menu.get("check_for_updates", "off") == "off":
        return
    entries: Dict[object, object] = {}
    for name, mode in menu.items():
        entries[name] = mode
        if name == "check_for_updates":
            entries["change_version"] = "on"
    vars(module)["taskbar_jump_list"] = entries


def assigned_names(node: ast.AST) -> List[str]:
    """Names a plain `name = ...` or `name: type = ...` statement assigns."""
    if isinstance(node, ast.Assign):
        return [t.id for t in node.targets if isinstance(t, ast.Name)]
    if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.value is not None:
        return [node.target.id]
    return []


def python_version_problem(value: str) -> Optional[str]:
    """Explain an obviously unsupported python_version; uv validates exotic request strings itself."""
    if not value:
        return None
    ends = range_ends(value)
    if ends:
        # A range "3.12-3.14": uv chooses the newest Python inside it, so only its upper end must be usable.
        low, high = ends
        if low[0] != 3 or high[0] != 3:
            return f'python_version "{value}" is not supported: only Python 3 versions exist on uv (3.8.2 and newer on Windows x64).'
        if len(high) > 1 and high[1] < 8:
            return f'python_version "{value}" is not supported: the launcher needs Python 3.8 or newer (uv offers 3.8.2 and newer on Windows x64).'
        return None
    match = re.fullmatch(r"(\d+)(?:\.(\d+))?(?:\.(\d+))?(t)?", value)
    if not match:
        return None  # e.g. "pypy@3.11" or ">=3.11" is passed to uv unchanged
    major = int(match.group(1))
    minor = None if match.group(2) is None else int(match.group(2))
    if major != 3:
        return f'python_version "{value}" is not supported: only Python 3 versions exist on uv (3.8.2 and newer on Windows x64).'
    if minor is not None and minor < 8:
        return f'python_version "{value}" is not supported: the launcher needs Python 3.8 or newer (uv offers 3.8.2 and newer on Windows x64).'
    return None


def terminal_color_code(bg: object, text: object) -> str:
    """The argument for Windows' `color` command from the two color settings ("" when both are unset).

    `color` reads a single digit as the *text* color, so a missing half is filled with the console's
    default (0 = black background, 7 = white text) instead of being left out.
    """
    if not bg and not text:
        return ""
    return (bg if isinstance(bg, str) and bg else "0") + (text if isinstance(text, str) and text else "7")


def is_jump_list_separator(entry: str) -> bool:
    """Recognize separator keys: SEPARATOR_1, SEPARATOR_2, ..."""
    return re.fullmatch(r"SEPARATOR_[1-9][0-9]*", entry) is not None


def event_suite(runs: Mapping[str, Optional[str]], event: str) -> Optional[str]:
    """Resolve main-branch overrides and the default GitHub checks suite."""
    if event in ("commit_main", "push_main"):
        return runs.get(event, runs.get(event.partition("_")[0]))
    if event == "github_actions" and event not in runs:
        return "all" if runs else "discovery"
    return runs.get(event)


def valid_test_runs(value: object) -> bool:
    """Only non-manual suites can run automatically."""
    return isinstance(value, dict) and all(
        key in TEST_EVENTS and (suite is None or suite in AUTO_SUITES) for key, suite in value.items()
    )


def package_index_problem(value: object) -> Optional[str]:
    """Why a package_indexes entry is not "name=url" or a url (None when it is fine)."""
    if not isinstance(value, str):
        return 'use texts such as "mycorp=https://pkgs.example.com/simple"'
    name, _, url = value.partition("=") if re.match(r"^[A-Za-z0-9][A-Za-z0-9_-]*=", value) else ("", "", value)
    if not re.match(r"^(https?|file)://\S+$", url):
        return f'{value!r}: use a url starting with https://, http:// or file://, optionally after "name="'
    if re.match(r"^https?://[^/@]*:[^/@]*@", url):
        return (
            f"{name or 'the index'}: a password or token in the url would be shared with this file; set "
            f"UV_INDEX_{(name or 'NAME').upper().replace('-', '_')}_PASSWORD in your user environment instead"
        )
    return None


def app_version_text(s: Union[ModuleType, SimpleNamespace]) -> str:
    """app_version for display, e.g. "1.2.0" ("" when it is None or empty)."""
    value = getattr(s, "app_version", None)
    return value.strip() if isinstance(value, str) else ""


def title_with_version(title: str, s: Union[ModuleType, SimpleNamespace]) -> str:
    """The title followed by the app's version, e.g. "Change version (v1.2.0)"; just the title without app_version."""
    version = app_version_text(s).lstrip("v")
    return f"{title} (v{version})" if version else title


def describe_python_request(value: str) -> str:
    """Human-readable form of the python_version setting."""
    return f'"{value}"' if value else '"" (newest stable, chosen once)'


def display_path(path: str) -> str:
    """Shorten a path below the repository root for messages."""
    from pyapp.DONT_CHANGE.pyapp_settings import SHORTCUT_OUTPUT_DIR

    try:
        relative = os.path.relpath(path, SHORTCUT_OUTPUT_DIR)
    except ValueError:
        return path
    return path if relative.startswith("..") else relative
