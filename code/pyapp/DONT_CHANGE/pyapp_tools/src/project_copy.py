"""Keep data/project_files, the copy of the template's files outside DONT_CHANGE, up to date.

    update_project_files.bat           update the copy (adds, replaces and removes files)
    update_project_files.bat --check   only report differences; exit code 1 when there are any

"Create missing project files.cmd" creates a project from that copy when someone has only the
DONT_CHANGE folder. The copy holds every file Git tracks outside DONT_CHANGE, except the .ico
files (the tool builds them from icon.png). Git checks both out with the same .gitattributes
rules, so the copy's files match the originals in the repository download too.
Also keeps code/pyapp/DEVELOPER_SETTINGS_EXPLANATION.md, the table of all settings, up to date
(settings_table.py).
Only in the template itself: an app's own files differ from the template's on purpose.
"""

from __future__ import annotations

import argparse
import re
import shutil
from pathlib import Path
from typing import Dict, List, NamedTuple, Optional

import _git
import _ui
import settings_table
from _paths import DONT_CHANGE_DIR, PROJECT_ROOT

COPY_DIR = DONT_CHANGE_DIR / "data" / "project_files"
LAUNCHER_FOLDER = "code/pyapp/DONT_CHANGE/"


class Differences(NamedTuple):
    missing: List[str]  # tracked outside DONT_CHANGE, not in the copy
    changed: List[str]  # in both, with other content
    extra: List[str]  # only in the copy


def is_template(root: Path = PROJECT_ROOT) -> bool:
    """Whether this is the template (or a fork), not an app made from it."""
    try:
        settings = (root / "code" / "pyapp" / "developer_settings.py").read_text(encoding="utf-8")
    except OSError:
        return False
    return re.search(r'(?m)^program_name = "PyApp-Template"', settings) is not None


def wanted_files(root: Path = PROJECT_ROOT) -> List[str]:
    """The files the copy holds: tracked outside DONT_CHANGE and present, without the .ico files."""
    names = _git.output(root, "ls-files", "-z").decode("utf-8").split("\0")
    return [
        name
        for name in names
        if name and not name.startswith(LAUNCHER_FOLDER) and not _left_out(name) and (root / name).is_file()
    ]


def differences(root: Path = PROJECT_ROOT, copy: Path = COPY_DIR) -> Differences:
    """How the copy differs from the files it copies."""
    wanted = wanted_files(root)
    present = _copied_files(copy)
    missing = [name for name in wanted if name not in present]
    changed = [name for name in wanted if name in present and present[name].read_bytes() != (root / name).read_bytes()]
    extra = sorted(name for name in present if name not in set(wanted))
    return Differences(missing, changed, extra)


def update(root: Path = PROJECT_ROOT, copy: Path = COPY_DIR) -> Differences:
    """Make the copy match; returns what was different before."""
    found = differences(root, copy)
    for name in found.missing + found.changed:
        target = copy / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(root / name, target)
    for name in found.extra:
        (copy / name).unlink()
    for folder in sorted((path for path in copy.rglob("*") if path.is_dir()), reverse=True):
        if not any(folder.iterdir()):
            folder.rmdir()  # a folder left empty by a removed file
    return found


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--check", action="store_true", help="only report differences")
    arguments = parser.parse_args(argv)
    if not is_template():
        _ui.info("Not the template itself: an app's files differ from the copy on purpose, so nothing to do.")
        return 0
    # The table first: it is one of the files to copy.
    table_changed = not settings_table.current() if arguments.check else settings_table.update()
    found = differences() if arguments.check else update()
    rows = [("Missing", found.missing), ("Changed", found.changed), ("Not tracked", found.extra)]
    for label, names in rows:
        for name in names:
            _ui.info(f"{label + ':':12} data/project_files/{name}")
    if table_changed:
        _ui.info(f"Changed:     code/pyapp/{settings_table.TABLE.name}")
    if not table_changed and not any(names for _label, names in rows):
        _ui.success(f"data/project_files and {settings_table.TABLE.name} are up to date.")
        return 0
    if arguments.check:
        _ui.error(
            f"data/project_files or {settings_table.TABLE.name} is out of date. "
            "Run pyapp_tools/maintain/update_project_files.bat."
        )
        return 1
    _ui.success("Updated. Commit it together with the files it is made from.")
    return 0


# --- Private helpers ---


def _left_out(name: str) -> bool:
    """The .ico files: nine tenths of the size, and built from icon.png by create_project_files.py."""
    return name.startswith("code/pyapp/icons/") and name.endswith(".ico")


def _copied_files(copy: Path) -> Dict[str, Path]:
    """{name relative to the copy, with "/": path} of the files in the copy (no caches)."""
    if not copy.is_dir():
        return {}
    return {
        path.relative_to(copy).as_posix(): path
        for path in copy.rglob("*")
        if path.is_file() and "__pycache__" not in path.parts
    }


if __name__ == "__main__":
    raise SystemExit(_ui.run(main))
