"""Windows shortcuts: create .lnk files, their targets and taskbar identity, and remove stale ones.

Used by scripts/actions/setup.py (Setup), start_program.py (outdated-target hint) and the dev tools.
"""

from __future__ import annotations

import ctypes
import hashlib
import json
import os
import re
import unicodedata
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any, Container, Dict, Iterable, List, Mapping, Optional, Protocol, Set, Tuple, Union

from pyapp.DONT_CHANGE.pyapp_settings import (
    BROWSER_APP_ID_SUFFIX,
    CONHOST_EXE,
    CRASH_LOG_ICON_PATH,
    CREATED_SHORTCUTS_LIST_PATH,
    DEFAULT_ICON_DIR,
    DEV_SETTINGS_PATH,
    ENTRY_BATCHES_DIR,
    FOLDER_ICON_PATH,
    GENERATED_DIR,
    HELP_ICON_PATH,
    ICON_DIR,
    ICON_PATH,
    LAUNCHER_BROWSER_TERMINAL,
    LAUNCHER_NO_TERMINAL,
    LAUNCHER_OPEN_CODE,
    LAUNCHER_OPEN_CRASH_LOG_DIR,
    LAUNCHER_OPEN_FOLDER,
    LAUNCHER_OPEN_HELP,
    LAUNCHER_OPEN_LOG_DIR,
    LAUNCHER_OPEN_SETTINGS,
    LAUNCHER_STOP,
    LAUNCHER_TERMINAL,
    LOG_ICON_PATH,
    NO_TERMINAL_APP_ID_SUFFIX,
    OPEN_CODE_ICON_PATH,
    SETTINGS_ICON_PATH,
    SHORTCUT_OUTPUT_DIR,
    SHORTCUT_SIGNATURE,
    STOP_ICON_PATH,
    WINDOWS_DIR,
)
from pyapp.DONT_CHANGE.scripts.console_tools import print_warn
from pyapp.DONT_CHANGE.scripts.standalone.file_tools import (
    sanitize_filename,
)
from pyapp.DONT_CHANGE.scripts.standalone.shortcut_files import create_shortcut


class TextPathLike(Protocol):
    """A filesystem path returning text, including os.PathLike implementations on 3.8."""

    def __fspath__(self) -> str: ...


def generate_shortcut(
    shortcut_name: str,
    icon_path: Optional[Union[str, TextPathLike]],
    launcher_path: Union[str, TextPathLike],
    args: Optional[Union[str, TextPathLike]] = "",
    app_id: Optional[str] = None,
    description: Optional[Union[str, TextPathLike]] = "",
    start_minimized: bool = False,
    wdir: Union[str, TextPathLike] = "",
    output_dir: str = SHORTCUT_OUTPUT_DIR,
    headless: bool = False,
    promote: bool = True,
) -> str:
    """Create one of the launcher's shortcuts: conhost.exe runs ``launcher_path`` (a batch file).

    conhost opens the classic console for the batch file, which can then start minimized;
    with ``headless`` it opens no window at all (CONHOST_HEADLESS). ``promote=False`` keeps the
    Start menu from showing the shortcut as newly added.
    Without an explicit wdir, "Start in" is empty and Windows chooses the starting folder.
    The .lnk itself is written by standalone/shortcut_files.py.
    """

    def _quote(value: Union[str, TextPathLike]) -> str:
        """Quote one filesystem argument for the command string stored in a shortcut."""
        return '"' + os.fspath(value).replace('"', '""') + '"'

    output_path = str(Path(output_dir) / shortcut_filename(os.fspath(shortcut_name)))
    launcher_args = [CONHOST_HEADLESS] if headless else []
    launcher_args.append(_quote(launcher_path))
    if args not in ("", None):
        launcher_args.append(_quote(args))
    icon = os.path.normpath(str(Path(os.fspath(icon_path)).absolute())) if icon_path else None
    if icon and not Path(icon).exists():
        if not _missing_icons:  # usually all are missing, and Setup makes many shortcuts
            print_warn(f'Icon not found at "{icon}". Run "regenerate icons.cmd" in that folder, then Setup again.')
        _missing_icons.add(icon)
        icon = None
    return create_shortcut(
        output_path,
        "conhost.exe",
        " ".join(launcher_args),
        icon_path=icon,
        working_dir=os.fspath(wdir) if wdir else "",
        description="" if description is None else os.fspath(description),
        show_minimized=start_minimized,
        app_id=app_id,
        promote=promote,
    )


_missing_icons: Set[str] = set()  # only the first one is reported
# The shortcut kinds that start the app; each has its own taskbar identity.
START_KINDS = ("terminal", "no_terminal", "browser_terminal")
# The order of the shortcuts in the Start Menu folder (start_menu_name).
START_MENU_ORDER = (*START_KINDS, "settings", "stop", "help", "logs", "crash_logs", "open_code", "folder")
ZERO_WIDTH_SPACE = "\u200b"
# conhost.exe's option for a console without any window, for the no-terminal start and the openers
# (their B\*.bat set PYAPP_MAY_START_HIDDEN=1). Microsoft does not document it (pseudoconsoles run
# on it). scripts\bootstrap\run.bat starts again in a visible window when such a start needs one
# (first start, changed packages, any failure). Stop stays visible: it shows a countdown.
CONHOST_HEADLESS = "--headless"
HEADLESS_KINDS = ("no_terminal", "settings", "logs", "crash_logs", "open_code", "folder", "help")
# In taskbar_jump_list besides shortcut kinds and numbered separators: the project folder in Explorer.
JUMP_LIST_PROJECT_FOLDER = "project_folder"
# Hides the running app's window into the system tray (B\minimize_to_tray.bat; a notification when nothing runs).
JUMP_LIST_TRAY = "minimize_to_tray"
# The issue forms of github_repository in the browser, through B\report.bat (left out when off or no repository is found).
JUMP_LIST_ISSUES = {"report_problem": ("Report a problem", "bug"), "request_feature": ("Request a feature", "feature")}
# Stops the app and starts the clicked button's shortcut target again (B\restart.bat).
JUMP_LIST_RESTART = "restart"
# Keeps the running app's windows above other windows, or ends that (B\always_on_top.bat).
JUMP_LIST_ON_TOP = "always_on_top"
# help_url_or_path (a web address or a file) through Explorer, which opens it with the user's browser or program.
JUMP_LIST_HELP = "help"
# Asks GitHub now for a newer release of the app, through B\check_for_updates.bat (left out when check_for_app_updates is off).
# The second one lists all releases there, newer and older ones.
JUMP_LIST_UPDATES = {
    "check_for_updates": ("Check for updates", ""),
    "change_version": ("Change version", " choose"),
}


def project_app_id(program_name: str, project_dir: str = SHORTCUT_OUTPUT_DIR) -> str:
    """Taskbar identity (AppUserModelID) of this copy of the project.

    The readable program name plus a hash of name and project folder: copies of the project in
    other folders, and other apps that kept the template's name, get their own taskbar group
    and pinned shortcut. After moving the folder, Setup creates shortcuts with the new identity
    (shortcuts pinned to the taskbar before must be pinned again; their old path is gone anyway).
    """
    name = unicodedata.normalize("NFKD", program_name).encode("ascii", "ignore").decode("ascii").lower()
    name = re.sub("[\\s_.]+", "-", name)
    name = re.sub("[^a-z0-9-]", "", name)
    name = re.sub("-+", "-", name).strip("-")[:40] or "pyapp"
    key = program_name + "|" + os.path.normcase(os.path.normpath(str(Path(project_dir).absolute())))
    return name + "." + hashlib.sha256(key.encode("utf-8")).hexdigest()[:10]


def main_start_kind(names_by_kind: Mapping[str, str], program_name: str) -> str:
    """Kind of the app's main start shortcut, or "" without one: the one named like the app, else the first."""
    starts = [kind for kind in START_KINDS if names_by_kind.get(kind)]
    return next((kind for kind in starts if names_by_kind[kind] == program_name), starts[0] if starts else "")


def start_menu_name(kind: str, name: str, program_name: str) -> str:
    """name for the Start Menu folder, which Windows sorts by name: in START_MENU_ORDER, looking the same.

    Zero-width spaces before "(" are invisible, and Windows sorts names with more of them first. Names
    without the "App (...)" pattern, e.g. the app's own, stay as they are.
    """
    prefix = program_name + " "
    if not name.startswith(prefix + "("):
        return name
    return prefix + ZERO_WIDTH_SPACE * (len(START_MENU_ORDER) - START_MENU_ORDER.index(kind)) + name[len(prefix) :]


def shortcut_filename(name: str) -> str:
    """Reserve the .lnk suffix and keep truncated names distinct with a stable digest."""
    safe = sanitize_filename(name)
    if len(safe.encode("utf-16-le")) // 2 > 251:
        digest = hashlib.sha256(name.encode("utf-8")).hexdigest()[:8]
        safe = sanitize_filename(name, max_length=242) + "-" + digest
    return safe + ".lnk"


def special_folder(csidl: int) -> str:
    """Return a Windows shell folder (handles OneDrive-redirected Desktops)."""
    buffer = ctypes.create_unicode_buffer(32768)
    result = ctypes.windll.shell32.SHGetFolderPathW(None, csidl, None, 0, buffer)
    if result != 0 or not buffer.value:
        raise OSError(f"Could not locate the Windows shell folder {csidl:#x} (HRESULT {result & 0xFFFFFFFF:#010x}).")
    return buffer.value


CSIDL_PROGRAMS = 0x02  # Start Menu\Programs of the current user
CSIDL_STARTUP = 0x07  # This user's Startup folder, not the machine-wide Startup folder.
CSIDL_DESKTOPDIRECTORY = 0x10


def is_generated_shortcut(path: str) -> bool:
    """True for .lnk files created by Setup of THIS project, or of a project folder that no longer exists.

    Shortcuts of another existing copy of the template (e.g. a copied project with the same
    shortcut list) are never deleted.
    """
    if not path.lower().endswith(".lnk") or not Path(path).is_file():
        return False
    try:
        with Path(path).open("rb") as stream:
            data = stream.read(65536)
    except OSError:
        return False
    text = data.decode("utf-16-le", errors="ignore") + data[1:].decode("utf-16-le", errors="ignore")
    targets = re.findall(r'"([^"]*' + re.escape(SHORTCUT_SIGNATURE) + r'[A-Za-z]\.bat)"', text, flags=re.IGNORECASE)
    for target in targets:
        if (
            os.path.normcase(str(Path(target).parent)) == os.path.normcase(ENTRY_BATCHES_DIR)
            or not Path(target).exists()
        ):
            return True
    return False


def _read_created_shortcuts_file() -> Dict[str, Any]:
    try:
        with Path(CREATED_SHORTCUTS_LIST_PATH).open(encoding="utf-8") as stream:
            data = json.load(stream)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def read_created_shortcuts() -> List[str]:
    return list(_read_created_shortcuts_file().get("shortcuts", []))


def sync_jump_lists(s: Union[ModuleType, SimpleNamespace], app_id: str) -> List[str]:
    """Write taskbar_jump_list into the right-click menu of every start shortcut's taskbar button.

    Each launch mode gets its own list in settings order. Windows shows the button's own way
    to start separately. Return the titles written for the first non-empty menu.
    """
    from pyapp.DONT_CHANGE.scripts.settings.config import is_jump_list_separator
    from pyapp.DONT_CHANGE.scripts.standalone.jump_list import SEPARATOR, Task, set_tasks

    labels: Dict[str, str] = getattr(s, "jump_list_labels", None) or {}

    def label(entry: str, default: str) -> str:
        from pyapp.DONT_CHANGE.scripts.settings.config import with_folder_name

        return with_folder_name(labels[entry], getattr(s, "open_folder_path", "")) if labels.get(entry) else default

    entries = list(s.taskbar_jump_list.items())
    forced = {entry for entry, mode in entries if mode == "on"}
    definitions = shortcut_definitions(s, app_id, include_unnamed=forced)
    rows = {row[0]: row for row in definitions if row[1] or row[0] in forced}
    starts = [row for row in definitions if row[0] in START_KINDS and row[1] and row[5]]
    shown: List[str] = []
    for own_kind, _name, _icon, own_launcher, own_args, own_app_id, _description in starts:
        tasks: List[Task] = []
        for entry, mode in entries:
            if mode == "off":
                continue
            if is_jump_list_separator(entry):
                if tasks and tasks[-1] != SEPARATOR:  # never first or twice in a row
                    tasks.append(SEPARATOR)
                continue
            if entry == JUMP_LIST_PROJECT_FOLDER:
                explorer = WINDOWS_DIR + "\\explorer.exe"
                title, picture = label(entry, "Open app folder"), jump_list_icon(entry, explorer)
                tasks.append(Task(title, explorer, f'"{SHORTCUT_OUTPUT_DIR}"', picture))
                continue
            if entry == JUMP_LIST_HELP:
                from pyapp.DONT_CHANGE.scripts.settings.config import help_target

                target = help_target(s)
                if target and entry in rows:  # "auto" follows the Help shortcut
                    explorer = WINDOWS_DIR + "\\explorer.exe"
                    tasks.append(Task(label(entry, "Help"), explorer, f'"{target}"', jump_list_icon(entry)))
                continue
            if entry == JUMP_LIST_TRAY:
                if own_kind != "browser_terminal":  # hiding the browser would hide every tab
                    # Hide the helper's own console and report through a notification.
                    tasks.append(
                        Task(
                            label(entry, "Minimize to tray"),
                            CONHOST_EXE,
                            f'"{Path(ENTRY_BATCHES_DIR) / "minimize_to_tray.bat"}"',
                            jump_list_icon(entry),
                            minimized=True,
                        )
                    )
                continue
            if entry == JUMP_LIST_ON_TOP:
                if own_kind != "browser_terminal":  # a browser tab cannot stay on top by itself
                    # Started minimized and hidden like the tray task; the windows show the result.
                    tasks.append(
                        Task(
                            label(entry, "Always on top (on/off)"),
                            CONHOST_EXE,
                            f'"{Path(ENTRY_BATCHES_DIR) / "always_on_top.bat"}"',
                            jump_list_icon(entry),
                            minimized=True,
                        )
                    )
                continue
            if entry == JUMP_LIST_RESTART:
                # Started minimized and hidden like the tray task; it starts this button's way again.
                restart = " ".join(
                    f'"{part}"' for part in (Path(ENTRY_BATCHES_DIR) / "restart.bat", own_launcher, own_args) if part
                )
                tasks.append(Task(label(entry, "Restart"), CONHOST_EXE, restart, jump_list_icon(entry), minimized=True))
                continue
            if entry in JUMP_LIST_UPDATES:
                from pyapp.DONT_CHANGE.scripts.github.issues import update_repository
                from pyapp.DONT_CHANGE.scripts.settings.config import title_with_version

                if update_repository(s):
                    title, argument = JUMP_LIST_UPDATES[entry]
                    # A visible window: it shows the answer, or why GitHub could not be asked.
                    tasks.append(
                        Task(
                            title_with_version(label(entry, title), s),
                            CONHOST_EXE,
                            f'"{Path(ENTRY_BATCHES_DIR) / "check_for_updates.bat"}"{argument}',
                            jump_list_icon(entry),
                        )
                    )
                continue
            if entry in JUMP_LIST_ISSUES:
                from pyapp.DONT_CHANGE.scripts.github.issues import new_issue_url

                title, kind = JUMP_LIST_ISSUES[entry]
                if new_issue_url(s, kind):  # left out when switched off or there is nowhere to report
                    # report.bat builds the address on every click, so the bug form gets the current versions.
                    report = f'"{Path(ENTRY_BATCHES_DIR) / "report.bat"}" app {kind}'
                    tasks.append(Task(label(entry, title), CONHOST_EXE, report, jump_list_icon(entry), minimized=True))
                continue
            row = rows.get(entry)
            # Windows always lists the button's own way to start below the tasks.
            if row is None or entry == own_kind:
                continue
            default_title = _short_name(row[1], s.program_name) or entry.replace("_", " ").capitalize()
            title = label(entry, default_title)
            if all(task.title != title for task in tasks):
                _kind, _name, icon, launcher, args, _app_id, _ = row
                arguments = " ".join(f'"{part}"' for part in (launcher, args) if part)
                if entry in HEADLESS_KINDS:
                    arguments = f"{CONHOST_HEADLESS} {arguments}"
                tasks.append(Task(title, CONHOST_EXE, arguments, jump_list_icon(entry, icon)))
        while tasks and tasks[-1] == SEPARATOR:  # never last
            tasks.pop()
        set_tasks(own_app_id or "", tasks)
        shown = shown or [task.title or "---" for task in tasks]
    return shown


def jump_list_icon(entry: str, fallback: str = ICON_PATH) -> str:
    """Return the ICO of a jump list entry: the app's own, else the bundled one, else ``fallback``.

    Parameters
    ----------
    entry
        Name in taskbar_jump_list. The app's own picture is icons\\<entry>_symbol.png.
    fallback
        Icon without either of them. For a shortcut's own ICO (folder.ico) the app's picture is the
        one its overlay uses (folder_symbol.png).
    """
    from pyapp.DONT_CHANGE.scripts.actions.gen_icons import own_symbol

    bundled = Path(DEFAULT_ICON_DIR) / f"{entry}.ico"
    default = str(bundled) if bundled.is_file() else fallback
    has_shortcut_icon = fallback.lower().endswith(".ico") and fallback != ICON_PATH
    symbol = own_symbol(fallback if has_shortcut_icon else str(Path(ICON_DIR) / f"{entry}.ico"))
    return _symbol_icon(symbol, default) if symbol is not None else default


def create_windows_startup_shortcut(s: Union[ModuleType, SimpleNamespace], app_id: str) -> Optional[str]:
    """Create the opt-in sign-in shortcut; Setup records it with its other owned shortcuts.

    A project-specific suffix keeps copies with the same display name from overwriting each
    other. The existing shortcut record removes stale names/locations or a disabled entry.
    """
    mode = getattr(s, "start_with_windows", "")
    if not mode:
        return None
    launchers = {
        "terminal": (LAUNCHER_TERMINAL, app_id),
        "no_terminal": (LAUNCHER_NO_TERMINAL, app_id + NO_TERMINAL_APP_ID_SUFFIX),
        "browser": (LAUNCHER_BROWSER_TERMINAL, app_id + BROWSER_APP_ID_SUFFIX),
    }
    launcher, identity = launchers[mode]
    name = f"{s.program_name} ({app_id.rsplit('.', 1)[-1]})"
    folder = special_folder(CSIDL_STARTUP)
    destination = Path(folder) / shortcut_filename(name)
    if destination.exists() and not is_generated_shortcut(str(destination)):
        raise FileExistsError(f'Windows Startup shortcut would replace an unrelated file: "{destination}"')
    return generate_shortcut(
        name,
        ICON_PATH,
        launcher,
        args=app_id,
        app_id=identity,
        output_dir=folder,
        description=f"Start {s.program_name} when signing in to Windows",
        start_minimized=True,
        headless=mode in HEADLESS_KINDS,
    )


def read_start_link() -> str:
    """The URL scheme of the browser terminal's start link that Setup registered ("" for none)."""
    link = _read_created_shortcuts_file().get("start_link", "")
    return link if isinstance(link, str) else ""


def write_created_shortcuts(paths: List[str], start_link: str = "") -> None:
    """Record the created .lnk files (to remove stale ones later) and the browser terminal's start link."""
    record = {"version": 2, "shortcuts": sorted(set(paths)), "start_link": start_link}
    with Path(CREATED_SHORTCUTS_LIST_PATH).open("w", encoding="utf-8") as stream:
        json.dump(record, stream, indent=2)


def leftover_shortcuts(paths: Iterable[str], removed: Iterable[str]) -> List[str]:
    """The recorded shortcuts that remove_shortcuts could not delete and that are still Setup's own."""
    gone = set(removed)
    return [path for path in paths if path not in gone and is_generated_shortcut(path)]


def remove_shortcuts(paths: Iterable[str], keep: Iterable[str] = ()) -> List[str]:
    """Delete generated shortcuts that are no longer wanted; returns the removed paths."""
    keep_keys = {os.path.normcase(os.path.normpath(str(Path(p).absolute()))) for p in keep}
    removed = []
    for path in paths:
        if os.path.normcase(os.path.normpath(str(Path(path).absolute()))) in keep_keys:
            continue
        if is_generated_shortcut(path):
            try:
                Path(path).unlink()
                removed.append(path)
            except OSError as error:
                print_warn(f'Could not remove the old shortcut "{path}": {error}')
        folder = str(Path(path).parent)
        try:
            # Remove our now-empty Start Menu folder (never the Start Menu or Desktop itself).
            if (
                folder
                not in (special_folder(CSIDL_PROGRAMS), special_folder(CSIDL_DESKTOPDIRECTORY), SHORTCUT_OUTPUT_DIR)
                and Path(folder).is_dir()
                and not [entry.name for entry in Path(folder).iterdir()]
            ):
                Path(folder).rmdir()
        except OSError:
            pass
    return removed


def shortcut_targets(s: Union[ModuleType, SimpleNamespace], *, installed: Optional[Path] = None) -> Dict[str, str]:
    """The file or folder each "open" shortcut opens with the current settings (for Setup and the browser page).

    The shortcuts themselves carry no path: their B\\*.bat resolves it from the settings on every
    click. "" means the folder can only be resolved at click time (a path relative to the start
    folder, or with date codes in its folder part) or there is no settings file.
    """
    from pyapp.DONT_CHANGE.scripts.app_api.app_data import settings_file
    from pyapp.DONT_CHANGE.scripts.launcher_ui import get_log_folder_path
    from pyapp.DONT_CHANGE.scripts.settings.config import main_script_path

    targets = {"open_code": main_script_path(s), "settings": ""}
    for kind, path, relative in (
        ("logs", s.log_path, s.log_path_is_relative_to_start_folder_if_relative),
        ("crash_logs", s.crash_log_path, s.crash_log_path_is_relative_to_start_folder_if_relative),
    ):
        fixed_folder = path and not relative and "%" not in str(Path(path).parent)
        if installed is not None:
            subfolder = "logs" if kind == "logs" else "crash logs"
            targets[kind] = get_log_folder_path(path, False, folder=installed / subfolder) or ""
        else:
            targets[kind] = (get_log_folder_path(path, False) or "") if fixed_folder else ""
    targets["settings"] = settings_file(s.user_settings_path, installed, developer_file=DEV_SETTINGS_PATH)
    return targets


def shortcut_definitions(
    s: Union[ModuleType, SimpleNamespace], app_id: str, *, include_unnamed: Container[str] = ()
) -> List[Tuple[str, str, str, str, str, Optional[str], str]]:
    """Return shortcut definitions in Setup order.

    Include the requested unnamed shortcuts for jump-list use when their targets are configured.
    """
    from pyapp.DONT_CHANGE.scripts.settings.config import help_target

    name = s.program_name
    # Without a settings file (user_settings_path empty) there is no settings shortcut.
    settings_name = s.open_settings_shortcut_name if s.user_settings_path else ""
    # Likewise without open_folder_path, which is off by default.
    folder_name = s.open_folder_shortcut_name if s.open_folder_path else ""
    # A missing help file leaves the shortcut out too.
    help_name = s.open_help_shortcut_name if help_target(s) else ""
    definitions = [
        ("terminal", s.terminal_shortcut_name, ICON_PATH, LAUNCHER_TERMINAL, app_id, app_id, f"Start {name}"),
        (
            "no_terminal",
            s.no_terminal_shortcut_name,
            ICON_PATH,
            LAUNCHER_NO_TERMINAL,
            app_id,
            app_id + NO_TERMINAL_APP_ID_SUFFIX,
            f"Start {name} without opening a terminal window",
        ),
        (
            "browser_terminal",
            s.browser_terminal_shortcut_name,
            ICON_PATH,  # the same app, so the same icon as the terminal shortcut
            LAUNCHER_BROWSER_TERMINAL,
            app_id,
            app_id + BROWSER_APP_ID_SUFFIX,
            f"Start {name} in a terminal in the browser",
        ),
        (
            "settings",
            settings_name,
            SETTINGS_ICON_PATH,
            LAUNCHER_OPEN_SETTINGS,
            "",
            None,
            f"Open the {name} settings file",
        ),
        (
            "stop",
            s.stop_shortcut_name,
            STOP_ICON_PATH,
            LAUNCHER_STOP,
            "",
            None,
            f"Stop running {name} processes",
        ),
        (
            "logs",
            s.open_log_folder_shortcut_name,
            LOG_ICON_PATH,
            LAUNCHER_OPEN_LOG_DIR,
            "",
            None,
            f"Open the {name} log folder",
        ),
        (
            "crash_logs",
            s.open_crash_log_folder_shortcut_name,
            CRASH_LOG_ICON_PATH,
            LAUNCHER_OPEN_CRASH_LOG_DIR,
            "",
            None,
            f"Open the {name} crash log folder",
        ),
        (
            "open_code",
            s.open_code_shortcut_name,
            OPEN_CODE_ICON_PATH,
            LAUNCHER_OPEN_CODE,
            "",
            None,
            f"Open the {name} main script",
        ),
        (
            "folder",
            folder_name,
            FOLDER_ICON_PATH,
            LAUNCHER_OPEN_FOLDER,
            "",
            None,
            f"Open the {name} folder",
        ),
        (
            "help",
            help_name,
            HELP_ICON_PATH,
            LAUNCHER_OPEN_HELP,
            "",
            None,
            f"Open the {name} help",
        ),
    ]
    available = {
        "settings": bool(s.user_settings_path),
        "folder": bool(s.open_folder_path),
        "help": bool(help_target(s)),
        "logs": bool(getattr(s, "log_path", "")),
        "crash_logs": bool(getattr(s, "crash_log_path", "")),
    }
    return [row for row in definitions if row[1] or (row[0] in include_unnamed and available.get(row[0], True))]


# --- Private helpers ---


def _short_name(name: str, program_name: str) -> str:
    """A shortcut's name without the program name around it: "App (Crash-Logs)" -> "Crash-Logs"."""
    prefix = program_name + " ("
    if name.startswith(prefix) and name.endswith(")") and len(name) > len(prefix) + 1:
        return name[len(prefix) : -1]
    return name


def _symbol_icon(symbol: Path, fallback: str) -> str:
    """symbol as an ICO in generated\\jump_list_icons, built once per picture; fallback if that fails.

    The name holds the picture's hash: Windows caches jump list icons by path.
    """
    from pyapp.DONT_CHANGE.scripts.standalone.image_tools import generate_ico_from_png

    digest = hashlib.sha256(symbol.read_bytes()).hexdigest()[:12]
    folder = Path(GENERATED_DIR) / "jump_list_icons"
    path = folder / f"{symbol.stem}_{digest}.ico"
    if not path.is_file():
        try:
            folder.mkdir(parents=True, exist_ok=True)
            for old in folder.glob(f"{symbol.stem}_*.ico"):
                old.unlink()
            generate_ico_from_png(str(path), str(symbol))
        except Exception as error:  # a missing jump list picture must not stop Setup
            print_warn(f'Could not make a jump list icon from "{symbol}": {error}')
            return fallback
    return str(path)
