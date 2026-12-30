"""Check every setting of developer_settings.py and report all problems at once, with the allowed values."""

from __future__ import annotations

import ast
import math
import os
import re
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any, Callable, Dict, Iterable, List, Optional, Union

from pyapp.DONT_CHANGE.pyapp_settings import DEV_SETTINGS_PATH, PYTHON_SCRIPTS_DIR
from pyapp.DONT_CHANGE.scripts.errors import SettingsError
from pyapp.DONT_CHANGE.scripts.settings.config import (
    APP_CHECK_EXCLUDES_HELP,
    APP_WORKFLOWS,
    AUTO_SUITES,
    BOOLEANS,
    BOOTSTRAP_SETTINGS,
    CHOICES,
    EVENT_ACTIONS,
    GIT_HOOKS,
    JUMP_LIST_EXTRAS,
    LOG_FILE_NAMES,
    OUTCOMES,
    PRINT_POSTFIX_SETTINGS,
    REQUIREMENT_START,
    SHORTCUT_KINDS,
    SHORTCUT_NAME_SETTINGS,
    TEST_EVENTS,
    app_check_excludes,
    apply_event_actions,
    apply_merged_settings,
    assigned_names,
    fill_older_settings,
    is_jump_list_separator,
    package_index_problem,
    parse_requirements,
    project_source,
    python_version_problem,
    requirement_key,
    requirements_file_entries,
    resolve_main_script,
    settings,
    terminal_color_code,
    valid_test_runs,
)

# Must match the clause pattern of version_satisfies() in scripts/bootstrap/runtime_base.py, which runs
# before this validation and cannot import the launcher.
UV_VERSION_CLAUSE = r"\s*(>=|<=|==|!=|~=|>|<)?\s*[0-9]+(\.[0-9]+)*\s*"


def validate(module: Optional[Union[ModuleType, SimpleNamespace]] = None) -> None:
    """Raise SettingsError listing every unusable setting."""
    s = module or settings()
    if "START_WINDOW_TWICE" not in vars(s):
        apply_merged_settings(s, [])
    fill_older_settings(s)
    if "EVENT_SETTINGS_TWICE" not in vars(s):
        apply_event_actions(s, [])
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
            # Each clause as scripts/bootstrap/runtime_base.py version_satisfies() reads it (empty clauses are skipped there).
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
        problems.append("github_actions: choose one variant per workflow (leaks, checks, compile, updates).")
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
        "test_python_versions",
        lambda v: (
            isinstance(v, (list, tuple))
            and all(isinstance(item, str) and re.fullmatch(r"3\.\d+(\.\d+)?t?", item) for item in v)
            and len(v) == len(set(v))
        ),
        'use a list of distinct Python versions, such as ["3.10"]',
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

    twice = get("START_WINDOW_TWICE", [])
    if twice:
        problems.append(f"start_window replaces {', '.join(twice)}: delete these lines, or delete start_window.")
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
        title = "terminal_title_after_" + outcome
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


# --- Private helpers ---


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


def _main_script_problem(value: str) -> Optional[str]:
    """Tracebacks, the import finder and the launcher's own folders all assume this location."""
    path = resolve_main_script(value)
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


def _first_index_problem(value: object) -> str:
    entries = value if isinstance(value, (list, tuple)) else []
    problems = [package_index_problem(entry) for entry in entries]
    return next((p for p in problems if p), 'use a list such as ["mycorp=https://pkgs.example.com/simple"]')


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
