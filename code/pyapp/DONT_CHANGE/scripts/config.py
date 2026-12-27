"""Load and validate developer_settings.py with messages that point at the setting to fix."""

from __future__ import annotations

import ast
import importlib
import math
import os
import re
from pathlib import Path, PurePosixPath
from types import ModuleType, SimpleNamespace
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Union

from pyapp.DONT_CHANGE.pyapp_settings import (
    BACKEND_DIR,
    DEFAULT_SETTINGS_PATH,
    DEV_SETTINGS_PATH,
    PYTHON_SCRIPTS_DIR,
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
    "windows_startup_launch_mode": ("no_terminal", "terminal", "browser"),
    "confirm_on_close": ("prompt", "block", "close", "hide"),
    "traceback_link_editor": ("vscode", "cursor", "pycharm", ""),
    "python_source": ("local", "uv_user", "system"),
    "uv_prefer": ("global", "local"),
    "uv_install_if_missing": ("global", "local", "never"),
    "uv_cache": ("global", "local"),
    "instance_policy": ("allow", "focus", "prevent", "replace", "ask"),
    "app_window_title_bar": ("dark", "light", "windows", ""),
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
    "start_with_windows",
    "wrap_terminal_output",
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
    "crash_report_copy_button",
    "check_for_launcher_updates",
    "check_for_app_updates",
    "problem_reports",
    "feature_requests",
    "play_sound_after_success",
    "play_sound_after_failure",
    "log_path_is_relative_to_start_folder_if_relative",
    "crash_log_path_is_relative_to_start_folder_if_relative",
)


# Older settings that the settings file no longer lists, with their values. An app made with an older launcher can
# still set them, e.g. to keep its own log folder in portable mode.
OLDER_SETTINGS: Dict[str, object] = {
    "log_path": "..\\..\\logs\\log_%Y-%m-%d_%H-%M-%S.txt",
    "crash_log_path": "..\\..\\crash logs\\crash_log_%Y-%m-%d_%H-%M-%S.txt",
    "log_path_is_relative_to_start_folder_if_relative": False,
    "crash_log_path_is_relative_to_start_folder_if_relative": False,
}
# The file name in the default of an older path comes from the setting that replaced it.
LOG_FILE_NAMES = {"log_path": "log_file_name", "crash_log_path": "crash_log_file_name"}
OUTCOMES = ("success", "failure", "keyboard_interrupt")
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


def _number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _valid_file_name(value: object) -> bool:
    """Whether a file name, with its date placeholders filled in, is one Windows accepts."""
    if not isinstance(value, str):
        return False
    if "%" in value:
        if _strftime_problem(value):
            return True  # reported with its own message
        from datetime import datetime

        value = datetime.now().astimezone().strftime(value)
    return bool(value.strip(" .")) and not re.search(r'[<>:"/\\|?*\x00-\x1f]', value)


def _strftime_problem(value: str) -> Optional[str]:
    """Explain a date format Windows' strftime rejects (e.g. "%Q" or a trailing "%")."""
    from datetime import datetime

    try:
        datetime.now().astimezone().strftime(value)
    except ValueError as error:
        return f"invalid date format ({error}); see the strftime codes, e.g. %Y-%m-%d %H:%M:%S"
    return None


# A requirement starts with a distribution name (PEP 508); uv checks the rest (versions, extras, markers).
REQUIREMENT_START = re.compile(r"\s*[A-Za-z0-9][A-Za-z0-9._-]*\s*($|[\[(<>=!~;@ ])")


def main_script_path(s: Optional[Union[ModuleType, SimpleNamespace]] = None) -> str:
    """Absolute path of the file the launcher runs (main_script_path in developer_settings.py)."""
    return _resolve_main_script((s or settings()).main_script_path)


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


def _resolve_main_script(value: str) -> str:
    # Keep os.path.isabs: rooted Windows paths have different pathlib semantics on Python 3.8-3.12.
    return value if os.path.isabs(value) else os.path.normpath(str(Path(BACKEND_DIR) / value))  # noqa: PTH117


def _main_script_problem(value: str) -> Optional[str]:
    """Tracebacks, the import finder and the launcher's own folders all assume this location."""
    path = _resolve_main_script(value)
    if not Path(path).is_file():
        return (
            f'main_script_path: "{path}" does not exist or is not a file.\n'
            "    Change main_script_path in developer_settings.py, or make sure the Python file exists at this path."
        )
    root = os.path.normcase(os.path.normpath(str(Path(PYTHON_SCRIPTS_DIR).absolute()))) + os.sep
    full = os.path.normcase(os.path.normpath(str(Path(path).absolute())))
    if not full.startswith(root) or full[len(root) :].split(os.sep, 1)[0] == "pyapp":
        return f'main_script_path: "{path}" must be inside the code folder and not in code\\pyapp.'
    return None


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
    _fill_older_settings(module)
    _apply_event_actions(module, filled)
    _add_newer_menu_entries(module)
    vars(module)["MISSING_SETTINGS_FILLED_IN"] = filled
    return filled


def _fill_older_settings(module: Union[ModuleType, SimpleNamespace]) -> None:
    """Give the settings that are no longer listed their default, unless the project's file sets them."""
    for name, default in OLDER_SETTINGS.items():
        if hasattr(module, name):
            continue
        value = default
        file_name = getattr(module, LOG_FILE_NAMES.get(name, ""), None)
        if isinstance(value, str) and isinstance(file_name, str):
            value = value.rpartition("\\")[0] + "\\" + file_name
        setattr(module, name, value)


def _apply_event_actions(module: Union[ModuleType, SimpleNamespace], filled: List[str]) -> None:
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


def _bootstrap_literal_problems() -> List[str]:
    """The batch bootstrap reads some settings with a line-based parser; keep them simple and unique.

    It reads only unindented lines and takes the last definition, like Python; a setting that is
    defined twice, indented (e.g. inside an "if") or not a one-line literal could differ between the two.
    """
    problems = []
    with Path(DEV_SETTINGS_PATH).open(encoding="utf-8-sig") as stream:
        tree = ast.parse(stream.read(), DEV_SETTINGS_PATH)
    top_level = {id(node) for node in tree.body}
    definitions: Dict[str, List[Union[ast.Assign, ast.AnnAssign]]] = {}
    for node in ast.walk(tree):
        for name in assigned_names(node):
            if name in BOOTSTRAP_SETTINGS and isinstance(node, (ast.Assign, ast.AnnAssign)):
                definitions.setdefault(name, []).append(node)
    for name in BOOTSTRAP_SETTINGS:
        nodes = sorted(definitions.get(name, []), key=lambda n: n.lineno)
        if len(nodes) > 1:
            lines = ", ".join(str(n.lineno) for n in nodes)
            problems.append(
                f"{name} is set {len(nodes)} times (lines {lines}); keep only one, because the Windows bootstrap reads it."
            )
        for node in nodes:
            value = node.value
            plain = isinstance(value, ast.Constant) and (value.value is None or isinstance(value.value, (str, bool)))
            if id(node) not in top_level or node.col_offset != 0:
                problems.append(
                    f"{name} (line {node.lineno}) must be set unindented at the top of the file because the Windows bootstrap reads it."
                )
            elif not plain or node.lineno != getattr(node, "end_lineno", node.lineno):
                problems.append(
                    f'{name} must be a plain one-line value ("text", True, False or None) because the Windows bootstrap reads it.'
                )
    return problems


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


_noted_defaults = set()


def _note_defaults_once(module: Union[ModuleType, SimpleNamespace]) -> None:
    """Tell once per process which settings were missing and use their defaults."""
    names = [n for n in getattr(module, "MISSING_SETTINGS_FILLED_IN", []) if n not in _noted_defaults]
    if not names:
        return
    _noted_defaults.update(names)
    from pyapp.DONT_CHANGE.scripts.console_tools import print_info

    values = ", ".join(f"{name} = {getattr(module, name)!r}" for name in names)
    print_info(
        f"Not in developer_settings.py, using the defaults: {values}. To change them, copy the lines"
        " from code/pyapp/DONT_CHANGE/data/developer_settings_default.py."
    )


# Must match the clause pattern of version_satisfies() in scripts/bootstrap/resolve_runtime.py, which runs
# before this validation and cannot import the launcher.
UV_VERSION_CLAUSE = r"\s*(>=|<=|==|!=|~=|>|<)?\s*[0-9]+(\.[0-9]+)*\s*"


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


def validate(module: Optional[Union[ModuleType, SimpleNamespace]] = None) -> None:
    """Raise SettingsError listing every unusable setting."""
    s = module or settings()
    _fill_older_settings(s)
    if "EVENT_SETTINGS_TWICE" not in vars(s):
        _apply_event_actions(s, [])
    problems = list(_bootstrap_literal_problems())
    _note_defaults_once(s)

    def get(name: str, default: object = None) -> Any:
        return getattr(s, name, default)

    def need(name: str, ok: Callable[[Any], object], message: str) -> None:
        if not hasattr(s, name):
            problems.append(f"{name} is missing. Add it again (see the template's developer_settings.py).")
        elif not ok(getattr(s, name)):
            problems.append(f"{name} = {getattr(s, name)!r}: {message}")

    for name, choices in CHOICES.items():
        need(name, lambda v, c=choices: v in c, "use one of " + ", ".join(repr(c) for c in choices))
    for name in BOOLEANS:
        need(name, lambda v: isinstance(v, bool), "use True or False")
    need(
        "terminal_opacity",
        lambda v: v is None or (_number(v) and math.isfinite(v) and 0 < v <= 1),
        "use None for the host default or a finite number greater than 0 and at most 1 (opaque)",
    )
    need(
        "icon_symbol_size",
        lambda v: _number(v) and math.isfinite(v) and 0 < v <= 1,
        "use the share of the icon's width the symbol takes, greater than 0 and at most 1, e.g. 0.6",
    )
    need(
        "icon_symbol_tile_fill",
        lambda v: _number(v) and math.isfinite(v) and 0 < v <= 1,
        "use the share of the tile's width or height the symbol fills, greater than 0 and at most 1, e.g. 0.9",
    )
    need("program_name", lambda v: isinstance(v, str) and v.strip(), "use a non-empty text")
    need(
        "terminal_title",
        lambda v: isinstance(v, str) and v.strip(),
        "use a non-empty text; evaluate program_name with an f-string in developer_settings.py",
    )
    need("python_version", lambda v: isinstance(v, str), 'use text such as "3.14" or "" for the newest')
    python_version = get("python_version")
    version_problem = python_version_problem(python_version if isinstance(python_version, str) else "")
    if version_problem:
        problems.append(version_problem)
    need(
        "uv_version",
        lambda v: (
            isinstance(v, str)
            # Each clause as scripts/bootstrap/resolve_runtime.py version_satisfies() reads it (empty clauses are skipped there).
            and all(re.fullmatch(UV_VERSION_CLAUSE, clause) for clause in v.split(",") if clause.strip())
        ),
        'use "" or a version like "0.11.32" or ">=0.9,<1"',
    )
    need(
        "desktop_shortcuts",
        lambda v: isinstance(v, (list, tuple)) and all(k in SHORTCUT_KINDS for k in v),
        "use a list of " + ", ".join(repr(k) for k in SHORTCUT_KINDS),
    )
    need(
        "hide_root_items",
        lambda v: (
            isinstance(v, dict)
            and all(
                isinstance(name, str)
                and name == name.rstrip(" .")
                and re.fullmatch(r'[^<>:"/\\|?*\x00-\x1f]+', name)
                and isinstance(hidden, bool)
                for name, hidden in v.items()
            )
        ),
        'use root file and folder names with True or False, e.g. {".github": True, "AGENTS.md": False}',
    )
    jump_list_entries = (*SHORTCUT_KINDS, *JUMP_LIST_EXTRAS)
    need(
        "taskbar_jump_list",
        lambda v: (
            isinstance(v, dict)
            and all(
                isinstance(k, str)
                and (k in jump_list_entries or is_jump_list_separator(k))
                and (mode in ("on", "off") or (mode == "auto" and k not in JUMP_LIST_EXTRAS))
                for k, mode in v.items()
            )
        ),
        'use "on" or "off" for menu entries; "auto" is also available for shortcut entries and separators',
    )
    need(
        "jump_list_labels",
        lambda v: (
            isinstance(v, dict)
            and all(k in jump_list_entries and isinstance(t, str) and (t == "" or t.strip()) for k, t in v.items())
        ),
        'use {entry: "title"} with entries such as "terminal", "settings" or "restart"; "" uses the default',
    )
    need(
        "github_actions",
        lambda v: isinstance(v, (list, tuple)) and all(name in APP_WORKFLOWS for name in v),
        "use a list of " + ", ".join(repr(name) for name in APP_WORKFLOWS),
    )
    need(
        "github_compilation_preset",
        lambda v: (
            isinstance(v, list)
            and all(isinstance(name, str) and name and name == name.strip() for name in v)
            and len(v) == len(set(v))
        ),
        "use a list of distinct preset names or [] to skip GitHub compilation",
    )
    workflows = get("github_actions")
    if (
        isinstance(workflows, (list, tuple))
        and all(name in APP_WORKFLOWS for name in workflows)
        and len(set(workflows)) != len({name.partition("-")[0] for name in workflows})
    ):
        problems.append("github_actions: choose one variant per workflow (leaks, checks, compile).")
    need(
        "git_hooks",
        lambda v: isinstance(v, (list, tuple)) and all(name in GIT_HOOKS for name in v),
        "use a list of " + ", ".join(repr(name) for name in GIT_HOOKS),
    )
    need(
        "test_runs",
        valid_test_runs,
        f"use a dictionary with keys {', '.join(TEST_EVENTS)} and values {', '.join(AUTO_SUITES)} or None",
    )
    need(
        "app_test_workers",
        lambda v: isinstance(v, int) and not isinstance(v, bool) and v >= 1,
        "use a whole number from 1 (one test after another), such as 4",
    )
    need(
        "package_indexes",
        lambda v: isinstance(v, (list, tuple)) and all(package_index_problem(i) is None for i in v),
        _first_index_problem(getattr(s, "package_indexes", None)),
    )
    need(
        "keep_on_update",
        lambda v: (
            isinstance(v, (list, tuple))
            and all(isinstance(p, str) and p.strip("/\\ ") and ":" not in p and ".." not in p for p in v)
        ),
        'use a list of paths relative to the project folder, such as ["code/presets", "code/calibration*.json"]',
    )
    need("app_check_exclude_folders", lambda v: app_check_excludes(v) is not None, APP_CHECK_EXCLUDES_HELP)
    need(
        "splash_screen_messages",
        lambda v: isinstance(v, (list, tuple)) and all(isinstance(m, str) for m in v),
        'use a list of strings, such as ["Warming up ...", "Almost there ..."], or [] for none',
    )
    need(
        "main_args",
        lambda v: isinstance(v, (list, tuple)) and all(isinstance(a, str) for a in v),
        "use a list of strings",
    )
    need(
        "main_script_path",
        lambda v: isinstance(v, str) and v.lower().endswith((".py", ".pyw")),
        'use the path of a Python file, relative to developer_settings.py, such as "..\\\\main.py"',
    )
    main_script = get("main_script_path")
    if isinstance(main_script, str) and main_script.lower().endswith((".py", ".pyw")):
        problem = _main_script_problem(main_script)
        if problem:
            problems.append(problem)
    need(
        "main_environment",
        lambda v: isinstance(v, dict) and all(isinstance(k, str) and k and isinstance(x, str) for k, x in v.items()),
        'use a dict of text values such as {"MY_SETTING": "1"}',
    )
    from pyapp.DONT_CHANGE.scripts.standalone.user_state import STATE_MODES, valid_id

    need("user_state_id", valid_id, "use a stable text ID such as org.my-app, or an empty string")
    need("user_state_mode", lambda value: value in STATE_MODES, "use " + ", ".join(STATE_MODES))
    need("user_data_folder", lambda v: isinstance(v, str), 'use a path such as "{documents}/{program_name}"')
    packages = get("packages")
    entries = parse_requirements(packages) if isinstance(packages, str) else []
    if isinstance(packages, str):
        problems.extend(
            f'packages: {entry!r} is not a package requirement such as "numpy>=2" (options such as -r or -e are not supported).'
            for entry in entries
            if not REQUIREMENT_START.match(entry)
        )
    else:
        need("packages", lambda _v: False, 'use a requirements string, one package per line; use "" for no packages')
    problems.extend(_requirements_file_problems(s, entries))
    for name in (
        "log_path",
        "crash_log_path",
        "user_settings_path",
        "working_directory",
        "after_interpreter_crash_script",
        "open_folder_path",
        "help_url_or_path",
    ):
        need(name, lambda v: isinstance(v, str), 'use a path text or "" to disable')
    for name in LOG_FILE_NAMES.values():
        need(
            name,
            _valid_file_name,
            'use a file name such as "log_%Y-%m-%d.txt", without a folder and the characters < > : " / \\ | ? *',
        )
    for name in ("terminal_bg_color", "terminal_text_color"):
        need(
            name,
            lambda v: isinstance(v, str) and (v == "" or re.fullmatch(r"[0-9A-Fa-f]", v)),
            'use one hex digit 0-9/A-F or "" for the default',
        )
    colors = terminal_color_code(get("terminal_bg_color"), get("terminal_text_color"))
    if len(colors) == 2 and colors[0].lower() == colors[1].lower():
        # `color` refuses equal colors and leaves the window as it is.
        problems.append(
            f"terminal_bg_color and terminal_text_color: {colors[0]!r} for both would make the text invisible; "
            'use two different colors ("" means black background or white text).'
        )
    from pyapp.DONT_CHANGE.scripts.browser_links import address_problem

    address = get("browser_terminal_address")
    need("browser_terminal_address", lambda v: address_problem(v) is None, address_problem(address) or "")
    need(
        "windows_terminal_tab_color",
        lambda v: isinstance(v, str) and (v == "" or re.fullmatch(r"#[0-9A-Fa-f]{6}", v)),
        'use a color like "#3B78FF" or "" for the default',
    )
    need(
        "stop_timeout_seconds",
        lambda v: _number(v) and math.isfinite(v) and v >= 0,
        "use 0 (stop immediately) or a finite number of seconds",
    )
    need(
        "execution_timeout_seconds",
        lambda v: v is None or (_number(v) and math.isfinite(v) and v > 0),
        "use None (no limit) or a number of seconds greater than 0",
    )
    need(
        "restart_after_crash",
        lambda v: isinstance(v, int) and not isinstance(v, bool) and v >= 0,
        "use 0 (never) or how many restarts in a row, e.g. 2",
    )

    for event, actions in EVENT_ACTIONS.items():
        need(
            event,
            lambda v, known=actions: isinstance(v, (list, tuple)) and all(isinstance(a, str) and a in known for a in v),
            "use a list of " + ", ".join(f'"{action}"' for action in actions) + ", or [] for none",
        )
        single = get("EVENT_SETTINGS_TWICE", {}).get(event)
        if single:
            problems.append(f"{event} replaces {', '.join(single)}: delete these lines, or delete {event}.")
    for name in SHORTCUT_NAME_SETTINGS:
        need(name, lambda v: isinstance(v, str) and (v == "" or v.strip()), 'use a name or "" to disable')
    for outcome in OUTCOMES:
        for prefix in ("close_after_", "open_log_file_after_"):
            need(prefix + outcome, lambda v: isinstance(v, bool), "use True or False")
        title = "title_after_" + outcome
        need(
            title,
            lambda v: isinstance(v, str),
            "use text; evaluate program_name with an f-string in developer_settings.py",
        )
        if outcome != "keyboard_interrupt":  # Ctrl+C happens in front of the window: no notification
            notification = "windows_notification_message_on_" + outcome
            need(notification, lambda v: isinstance(v, str), "use text with optional runtime notification fields")
    need(
        "github_repository",
        lambda v: (
            isinstance(v, str)
            and (v == "" or v.startswith("https://") or re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", v) is not None)
        ),
        'use "" (the git remote), a GitHub repository like "you/your-app", or an https:// issue form',
    )
    need(
        "app_version",
        lambda v: v is None or (isinstance(v, str) and (v == "" or re.match(r"^v?\d+(\.\d+)*", v.strip()) is not None)),
        'use None (no version) or a version number like "1.2.0"',
    )
    need(
        "issue_log_lines",
        lambda v: isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= 100_000,
        "use 0 (none) or a number of lines up to 100000",
    )
    need(
        "windows_notification_title",
        lambda v: isinstance(v, str),
        "use text; evaluate program_name with an f-string in developer_settings.py",
    )
    for name in ("sound_after_success", "sound_after_failure"):
        need(name, lambda v: isinstance(v, str), 'use a .wav path or "" for no sound')
    for outcome in ("success", "failure"):
        need("bring_to_front_after_" + outcome, lambda v: isinstance(v, bool), "use True or False")
    for name in (
        "print_prefix",
        "input_prefix",
        "log_print_prefix",
        "log_input_prefix",
        *PRINT_POSTFIX_SETTINGS,
        *LOG_FILE_NAMES,
        *LOG_FILE_NAMES.values(),
    ):
        value = get(name)
        if isinstance(value, str) and "%" in value:
            problem = _strftime_problem(value)
            if problem:
                problems.append(f"{name} = {value!r}: {problem}")
    for name in ("print_prefix", "input_prefix", "log_print_prefix", "log_input_prefix", *PRINT_POSTFIX_SETTINGS):
        need(name, lambda v: isinstance(v, str), 'use a text such as "%H:%M:%S | " or "" to disable')

    if problems:
        raise SettingsError(
            "Please check these settings and any referenced files:\n  "
            + "\n  ".join(problems)
            + f'\n  Settings file: "{DEV_SETTINGS_PATH}"'
        )


def _requirements_file_problems(module: Union[ModuleType, SimpleNamespace], packages: Iterable[object]) -> List[str]:
    value = getattr(module, "requirements_path", "")
    groups = getattr(module, "dependency_groups", [])
    if not isinstance(groups, list) or not all(isinstance(g, str) and g.strip() for g in groups):
        return ["dependency_groups: use a list of non-empty group names."]
    if groups and not project_source(module):
        return ["dependency_groups requires requirements_path to point to a pyproject.toml."]
    if project_source(module) and packages:
        return ["Leave packages empty when requirements_path selects pyproject.toml."]
    if value == "":
        return []
    if not isinstance(value, str) or not value.strip():
        return [
            'requirements_path: use the path of a requirements file, such as "..\\\\requirements.txt", or "" to disable'
        ]
    try:
        entries = requirements_file_entries(module)
    except SettingsError as error:
        return [str(error)]
    problems = [
        f'requirements_path: {entry!r} is not a package requirement such as "numpy>=2" '
        "(options such as -r or -e are not supported)."
        for entry in entries
        if not REQUIREMENT_START.match(entry)
    ]
    in_packages = {requirement_key(p) for p in packages if isinstance(p, str)}
    problems.extend(
        f'requirements_path: "{requirement_key(entry)}" is also in "packages"; keep it in one place.'
        for entry in entries
        if requirement_key(entry) in in_packages
    )
    return problems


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


def _first_index_problem(value: object) -> str:
    entries = value if isinstance(value, (list, tuple)) else []
    problems = [package_index_problem(entry) for entry in entries]
    return next((p for p in problems if p), 'use a list such as ["mycorp=https://pkgs.example.com/simple"]')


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
