"""Set the Windows hidden attribute for cache folders and configured project items.

Python creates __pycache__ beside an imported module, and ruff, pytest and mypy create their caches
in the folder they run from, at any time and again after a deletion. A new folder is visible, while
an existing hidden one stays hidden when its files change. So instead of recording that this ran
once, every start checks the few known places: one attribute read per existing folder, no walk.
"""

from __future__ import annotations

import ctypes
import os
from pathlib import Path
from typing import Iterable, Iterator, Mapping, Tuple

from pyapp.DONT_CHANGE import pyapp_settings as paths
from pyapp.DONT_CHANGE.scripts.diagnostics import note_ignored

CACHE_FOLDER_NAMES = ("__pycache__", ".ruff_cache", ".pytest_cache", ".mypy_cache")
FILE_ATTRIBUTE_HIDDEN = 0x2
FILE_ATTRIBUTE_NORMAL = 0x80
INVALID_FILE_ATTRIBUTES = 0xFFFFFFFF


def hide_cache_folders() -> None:
    """Hide the cache folders that exist in the known places; never raises."""
    _set_hidden_attributes(_cache_entries(), "hide cache folders")


def apply_root_visibility(entries: Mapping[str, bool]) -> None:
    """Set or clear the hidden attribute for named files and folders in the project root."""
    root = Path(paths.SHORTCUT_OUTPUT_DIR)
    _set_hidden_attributes(((root / name, hidden) for name, hidden in entries.items()), "set root item visibility")


# --- Private helpers ---


def _cache_entries() -> Iterator[Tuple[Path, bool]]:
    for parent in _parents():
        for name in CACHE_FOLDER_NAMES:
            yield Path(parent) / name, True


def _parents() -> Iterator[str]:
    """The folders a developer browses: project root, code, code/pyapp and the test folders."""
    yield paths.SHORTCUT_OUTPUT_DIR
    yield paths.PYTHON_SCRIPTS_DIR
    yield paths.PYTHON_SCRIPTS_DIR + "\\tests"
    yield paths.BACKEND_DIR
    yield paths.BACKEND_DIR + "\\tests"


def _set_hidden_attributes(entries: Iterable[Tuple[Path, bool]], diagnostic: str) -> None:
    if os.name != "nt":
        return
    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.GetFileAttributesW.restype = ctypes.c_uint32
        for path, hidden in entries:
            attributes = kernel32.GetFileAttributesW(str(path))
            if attributes == INVALID_FILE_ATTRIBUTES or bool(attributes & FILE_ATTRIBUTE_HIDDEN) == hidden:
                continue
            if hidden:
                # The normal attribute is valid only on its own.
                updated = (attributes & ~FILE_ATTRIBUTE_NORMAL) | FILE_ATTRIBUTE_HIDDEN
            else:
                updated = attributes & ~FILE_ATTRIBUTE_HIDDEN or FILE_ATTRIBUTE_NORMAL
            try:
                if not kernel32.SetFileAttributesW(str(path), updated):
                    raise ctypes.WinError(ctypes.get_last_error())
            except OSError:
                note_ignored(f"{diagnostic}: {path}")
    except Exception:
        note_ignored(diagnostic)  # cosmetic only; must never stop a launch
