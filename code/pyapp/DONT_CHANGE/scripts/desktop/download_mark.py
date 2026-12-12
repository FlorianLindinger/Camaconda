"""Remove Windows' download mark ("Mark of the Web") from the project's own script files.

A browser marks downloaded files, and Explorer copies the mark to every file it extracts from a
marked zip. Double-clicking a marked .cmd then shows a SmartScreen or "Open File - Security
Warning" dialog. By running Setup, the user has decided to trust this folder, so Setup removes
the mark from the scripts and programs inside it: the developer tools menu, icon regeneration
and the fallback start then open without a warning.

The mark is a hidden NTFS stream named Zone.Identifier on each file; deleting it is what
PowerShell's Unblock-File does. Only files inside the project folder are touched, and only types
that Windows checks before running them. Clones from Git never have the mark.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Iterable

# File types Windows warns about when they carry the mark.
EXTENSIONS = (".cmd", ".bat", ".ps1", ".vbs", ".py", ".pyw", ".exe", ".dll", ".pyd")
# Folders without downloaded files (made on this PC) or not worth the time.
SKIPPED_FOLDERS = frozenset({".git", "generated", "compiled", "__pycache__", "node_modules"})
STREAM = ":Zone.Identifier"


def marked_candidates(root: Path) -> Iterable[str]:
    """Paths of the files below ``root`` whose type Windows checks, skipping SKIPPED_FOLDERS."""
    build_output = root / "code" / "pyapp" / "compilation" / "output"
    for folder, folders, files in os.walk(root):
        folders[:] = [name for name in folders if name not in SKIPPED_FOLDERS and Path(folder, name) != build_output]
        for name in files:
            if name.lower().endswith(EXTENSIONS):
                yield str(Path(folder, name))


def remove_download_marks(root: Path) -> int:
    """Delete the download mark from the project's script files; returns how many had one."""
    if os.name != "nt":
        return 0
    removed = 0
    for path in marked_candidates(root):
        try:
            Path(path + STREAM).unlink()
            removed += 1
        except FileNotFoundError:
            pass  # not marked: the usual case
        except OSError:
            from pyapp.DONT_CHANGE.scripts.diagnostics import note_ignored

            note_ignored("remove the download mark of a project file")  # e.g. read-only; Windows only warns
    return removed
