"""Check that the project's paths fit Windows' path limit, also the ones that appear only later.

    check_path_lengths.bat                  fails when the project folder could grow by fewer than 40 characters
    check_path_lengths.bat --headroom 0     fails only for paths that are too long already
    check_path_lengths.bat --report         only lists the longest paths (inspect/get_longest_paths.bat)
    check_path_lengths.bat 50 D:\\other     the 50 longest paths of another folder (nothing predicted there)

Counted for the project: every file and folder that exists (also ignored ones such as .venv;
links are listed but not followed, .git is skipped), and the files that appear later:
__pycache__ files of every module, this PC's log and crash log, the files of a run folder,
update-launcher's download and backup of DONT_CHANGE, and every compilation preset's build
(installed packages' data files in the Nuitka and PyInstaller layouts, an estimate).
Limits: files 259 characters, folders 247 (MAX_PATH, with room for an 8.3 file name).
Local release archives are checked against the limit, but do not set the headroom for the shipped launcher.
"""

from __future__ import annotations

import argparse
import os
import stat
import subprocess
import sys
from pathlib import Path
from typing import Iterator, List, NamedTuple, Optional, Set, Tuple

import _ui
from _paths import CODE_DIR, DONT_CHANGE_DIR, PROJECT_ROOT, RELEASES_FOLDER, VENV_PYTHON

sys.path.insert(0, str(CODE_DIR))
from pyapp.DONT_CHANGE import pyapp_settings as paths

FILE_LIMIT = 259
FOLDER_LIMIT = 247
DEFAULT_HEADROOM = 40
# Folders that hold local caches, never copied by an update or a build.
NOT_RELEASED = {"tmp", "__pycache__", ".ruff_cache", ".pytest_cache"}
# Python files that are only run as scripts, so Python never writes their bytecode.
NEVER_COMPILED = {"start_without_launcher.py"}


class Entry(NamedTuple):
    path: str
    is_dir: bool
    source: str  # "" for an existing path, else what creates it later

    @property
    def limit(self) -> int:
        return FOLDER_LIMIT if self.is_dir else FILE_LIMIT

    @property
    def room(self) -> int:
        return self.limit - len(self.path)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("count", nargs="?", type=int, default=30, help="how many of the longest paths to show")
    parser.add_argument("folder", nargs="?", help="another folder to scan (default: this project)")
    parser.add_argument(
        "--headroom", type=int, default=DEFAULT_HEADROOM, help="characters the path must be able to grow"
    )
    parser.add_argument("--report", action="store_true", help="only list the paths, never fail")
    arguments = parser.parse_args(argv)
    root = Path(arguments.folder).resolve() if arguments.folder else PROJECT_ROOT
    _ui.heading("Path lengths")
    if not root.is_dir():
        _ui.error(f"Folder not found: {root}")
        return 2
    existing, unreadable = scan(root)
    entries = list(existing)
    if root == PROJECT_ROOT:
        known = {entry.path.lower() for entry in entries}
        entries += [entry for entry in later_paths(existing) if entry.path.lower() not in known]
    _ui.fields(
        [
            ("Folder", root),
            ("Counted", f"{len(existing)} existing, {len(entries) - len(existing)} that appear later"),
            ("Limit", f"files {FILE_LIMIT} characters, folders {FOLDER_LIMIT}"),
        ]
    )
    _ui.blank_line()
    longest = sorted(entries, key=lambda entry: entry.room)[: arguments.count]
    _ui.table(
        ("room", "type", "path below the folder"),
        [(entry.room, "folder" if entry.is_dir else "file", _shown(entry, root)) for entry in longest],
    )
    for folder in unreadable[:3]:
        _ui.warn(f"Could not read {folder}; it was skipped.")
    _ui.blank_line()
    if not entries:
        return 0
    required = entries
    if root == PROJECT_ROOT:
        archive = Path(RELEASES_FOLDER).parts
        required = [entry for entry in entries if not _release_archive(entry, archive)] or entries
    tightest = min(required, key=lambda entry: entry.room)
    over = [entry for entry in entries if entry.room < 0]
    if over:
        _ui.error(f"{len(over)} path(s) exceed the Windows path limit, e.g. {_shown(over[0], root)}")
    elif arguments.report or tightest.room >= arguments.headroom:
        actual_room = min(entry.room for entry in entries)
        if actual_room < tightest.room:
            _ui.success(f"Paths outside local release archives have {tightest.room} characters of headroom.")
            _ui.info(f"The tightest local release archive path has {actual_room} characters left.")
        else:
            _ui.success(f"No path is too long. The project folder path can grow by {tightest.room} more characters.")
        return 0
    else:
        _ui.error(
            f"The project folder path can grow by only {tightest.room} more characters (at least "
            f"{arguments.headroom} are needed), limited by {_shown(tightest, root)}"
        )
    return 0 if arguments.report else 1


def scan(root: Path) -> Tuple[List[Entry], List[str]]:
    """Every file and folder below ``root`` (links listed, not followed; .git skipped), and unreadable folders."""
    entries: List[Entry] = []
    unreadable: List[str] = []
    pending = [str(root)]
    while pending:
        folder = pending.pop()
        try:
            # The \\?\ prefix reads paths beyond MAX_PATH even where long paths are disabled.
            items = list(os.scandir("\\\\?\\" + folder if os.name == "nt" else folder))
        except OSError:
            unreadable.append(folder)
            continue
        for item in items:
            path = folder + os.sep + item.name  # strings: millions of entries, no Path objects
            try:
                details = item.stat(follow_symlinks=False)
            except OSError:
                continue
            is_link = item.is_symlink() or bool(getattr(details, "st_file_attributes", 0) & 0x400)
            is_dir = stat.S_ISDIR(details.st_mode) or (is_link and item.is_dir())
            entries.append(Entry(path, is_dir, ""))
            if is_dir and not is_link and item.name != ".git":
                pending.append(path)
    return entries, unreadable


def later_paths(existing: List[Entry]) -> List[Entry]:
    """The project's paths that appear later (see the module docstring)."""
    found: List[Entry] = []
    found += _bytecode(existing)
    found += _logs()
    found += _run_folder()
    found += _launcher_update(existing)
    found += _builds(existing)
    return found


# --- Private helpers ---


def _shown(entry: Entry, root: Path) -> str:
    relative = os.path.relpath(entry.path, root) if entry.path.lower().startswith(str(root).lower()) else entry.path
    return relative + (f"  (later: {entry.source})" if entry.source else "")


def _release_archive(entry: Entry, archive: Tuple[str, ...]) -> bool:
    parts = Path(entry.path).parts
    size = len(archive)
    return any(parts[index : index + size] == archive for index in range(len(parts) - size + 1))


def _cache_tags() -> Set[str]:
    """The bytecode file tags of this Python and of the app's (e.g. cpython-314)."""
    tags = {sys.implementation.cache_tag or ""}
    if VENV_PYTHON.is_file():
        # The app's own interpreter, asked for one fixed value.
        result = subprocess.run(  # noqa: S603
            [str(VENV_PYTHON), "-I", "-S", "-c", "import sys; print(sys.implementation.cache_tag)"],
            capture_output=True,
            text=True,
            check=False,
        )
        tags.add(result.stdout.strip())
    return {tag for tag in tags if tag}


def _bytecode(existing: List[Entry]) -> Iterator[Entry]:
    tags = _cache_tags()
    for entry in existing:
        folder, _, name = entry.path.rpartition(os.sep)
        if entry.is_dir or not name.endswith(".py") or name in NEVER_COMPILED:
            continue
        cache = folder + os.sep + "__pycache__"
        yield Entry(cache, True, "bytecode")
        for tag in tags:
            yield Entry(f"{cache}{os.sep}{name[:-3]}.{tag}.pyc", False, "bytecode")


def _logs() -> Iterator[Entry]:
    try:
        from pyapp.DONT_CHANGE.scripts.launcher_ui import get_log_path
        from pyapp.DONT_CHANGE.scripts.settings.config import settings

        s = settings()
    except Exception:  # a broken settings file is reported by the launcher itself
        return
    logs_on = s.enable_log_for_terminal_start or s.enable_log_for_no_terminal_start
    for enabled, setting, relative_to_start in (
        (logs_on, s.log_path, s.log_path_is_relative_to_start_folder_if_relative),
        (s.enable_crash_log, s.crash_log_path, s.crash_log_path_is_relative_to_start_folder_if_relative),
    ):
        # Relative to the start folder: it depends on where the shortcut is started from.
        if enabled and setting and not relative_to_start:
            yield Entry(get_log_path(setting, False), False, "log")


def _run_folder() -> Iterator[Entry]:
    run = Path(paths.RUNS_DIR) / ("0" * 12)  # a run folder's name: 12 hex digits
    yield Entry(str(run), True, "run folder")
    yield Entry(str(run / "traceback.json.background"), False, "run folder")


def _launcher_update(existing: List[Entry]) -> Iterator[Entry]:
    from pyapp.DONT_CHANGE.scripts.dev_tools.update_launcher import UPDATE_DIR, backup_folder

    copies = ((UPDATE_DIR / "12345678" / "new", "update"), (backup_folder(), "update backup"))
    archive = Path(RELEASES_FOLDER).parts
    for relative in _below(existing, DONT_CHANGE_DIR):
        for target, source in copies:
            if source == "update" and Path(relative).parts[: len(archive)] == archive:
                continue  # Local release archives can be moved into a backup, but are never downloaded.
            yield Entry(str(target / relative), False, source)


def _builds(existing: List[Entry]) -> Iterator[Entry]:
    try:
        from pyapp.DONT_CHANGE.scripts.dev_tools.compiling import build_output, compile_presets
        from pyapp.DONT_CHANGE.scripts.settings.config import main_script_path

        stem = Path(main_script_path()).stem
        presets = compile_presets.all_presets()
    except Exception:
        return
    packages = VENV_PYTHON.parent.parent / "Lib" / "site-packages"
    # Packages' data files and native modules keep their place inside a build; their .py files do not.
    data = [
        relative
        for relative in _below(existing, packages)
        if not relative.endswith((".py", ".pyc"))
        and not any(part.endswith(".dist-info") for part in Path(relative).parts)
    ]
    for name, preset in presets.items():
        folder = build_output.OUTPUT / name
        inside = folder / stem / "_internal" if preset.get("backend") == "pyinstaller" else folder / f"{stem}.dist"
        for relative in data:
            yield Entry(str(inside / relative), False, f"build {name}")


def _below(existing: List[Entry], folder: Path) -> Iterator[str]:
    """Relative paths of the existing files below ``folder``, without local caches."""
    prefix = str(folder).rstrip("\\/") + os.sep
    for entry in existing:
        if not entry.is_dir and entry.path.lower().startswith(prefix.lower()):
            relative = entry.path[len(prefix) :]
            if not NOT_RELEASED.intersection(Path(relative).parts):
                yield relative


if __name__ == "__main__":
    raise SystemExit(_ui.run(main))
