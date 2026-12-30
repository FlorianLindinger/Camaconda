"""Launcher appearance, error printing and log paths."""

from __future__ import annotations

import contextlib
import os
import sys
from pathlib import Path
from typing import Callable, List, Optional, Tuple

from pyapp.DONT_CHANGE.pyapp_settings import (
    DEV_SETTINGS_DIR,
    ICON_PATH,
    PROCESS_REGISTRY_DIR,
    RUNS_DIR,
)
from pyapp.DONT_CHANGE.scripts.console_tools import (
    ANSI_DIM,
    enable_ansi,
    print_error,
    set_terminal_app_id,
    set_terminal_icon,
    set_terminal_title,
    styled,
)
from pyapp.DONT_CHANGE.scripts.console_tools import (
    set_terminal_colors as _set_terminal_colors,
)
from pyapp.DONT_CHANGE.scripts.diagnostics import note_ignored
from pyapp.DONT_CHANGE.scripts.settings.config import settings, terminal_color_code
from pyapp.DONT_CHANGE.scripts.standalone.file_tools import (
    remove_tree_inside,
)

_TERMINAL_APPEARANCE_WAS_SET = False
# Raw-output companion of a log file (log_path + this suffix): output that bypasses Python's
# streams, kept as evidence after a failure; while the app runs it is written to the run folder
# (pyapp_settings.RAW_OUTPUT_FILE_NAME) by the app process itself (script_wrapper.NativeOutput).
OUTPUT_LOG_SUFFIX = ".output.log"
# A run that is starting or has just ended is not registered as running but still uses its folder.
RUN_FOLDER_IN_USE_SECONDS = 300


def print_traceback(message: str = "") -> None:
    """Print the current exception (standard library formatting) framed by a message."""
    import traceback

    enable_ansi()
    print()
    if message:
        print_error(message)
    if sys.exc_info()[0] is not None:
        print(styled(traceback.format_exc().rstrip(), ANSI_DIM))


def set_terminal_appearance_once(app_id: str) -> None:
    """Apply terminal title, AppID, and icon once per process."""
    global _TERMINAL_APPEARANCE_WAS_SET
    if not _TERMINAL_APPEARANCE_WAS_SET:
        set_terminal_title(settings().terminal_title)
        set_terminal_icon(ICON_PATH)
        if app_id:
            set_terminal_app_id(app_id)
        _TERMINAL_APPEARANCE_WAS_SET = True


def set_settings_colors() -> None:
    """Apply terminal_bg_color + terminal_text_color from developer_settings.py (both empty: unchanged)."""
    s = settings()
    _set_terminal_colors(terminal_color_code(s.terminal_bg_color, s.terminal_text_color))


def get_log_path(
    log_path: Optional[str], is_relative_to_start_folder_if_relative: bool, *, folder: Optional[Path] = None
) -> str:
    """Resolve a configured log path ("" when disabled).

    Date placeholders are filled in the configured text only, so a "%" in the
    project folder's own path is never interpreted.
    """
    if not log_path:
        return ""
    from datetime import datetime

    configured = datetime.now().astimezone().strftime(log_path) if "%" in log_path else log_path
    if folder is not None:
        return str(folder / Path(configured).name)
    # Keep os.path.isabs: rooted Windows paths have different pathlib semantics on Python 3.8-3.12.
    if os.path.isabs(configured):  # noqa: PTH117
        return os.path.normpath(configured)
    base = (
        os.environ.get("PYAPP_START_DIR", str(Path.cwd()))
        if is_relative_to_start_folder_if_relative
        else DEV_SETTINGS_DIR
    )
    return os.path.normpath(str(Path(base) / configured))


def get_log_folder_path(
    log_path: Optional[str], is_relative_to_start_folder_if_relative: bool, *, folder: Optional[Path] = None
) -> Optional[str]:
    """Folder of the resolved log path, or None when logging is disabled."""
    resolved = get_log_path(log_path, is_relative_to_start_folder_if_relative, folder=folder)
    return str(Path(resolved).parent) if resolved else None


def stop_running_instances(
    timeout: float = 0.0, report: Optional[Callable[[str], object]] = None
) -> Tuple[int, int, List[str]]:
    """Stop verified application instances (graceful first, see ProcessRegistry.stop)."""
    from pyapp.DONT_CHANGE.scripts.runtime_state import ProcessRegistry

    return ProcessRegistry(PROCESS_REGISTRY_DIR).stop(timeout, report)


def delete_finished_run_folders() -> None:
    """Delete the run folders when no instance is running; housekeeping that never stops a launch."""
    import time

    from pyapp.DONT_CHANGE.scripts.runtime_state import ProcessRegistry

    try:
        if not Path(RUNS_DIR).is_dir() or ProcessRegistry(PROCESS_REGISTRY_DIR).records()[0]:
            return
        newest_allowed = time.time() - RUN_FOLDER_IN_USE_SECONDS
        with os.scandir(RUNS_DIR) as entries:
            folders = [
                e.path for e in entries if e.is_dir(follow_symlinks=False) and e.stat().st_mtime < newest_allowed
            ]
        for folder in folders:
            # e.g. a file is open in an editor: tried again next time
            with contextlib.suppress(OSError):
                remove_tree_inside(folder, RUNS_DIR)
    except Exception:
        note_ignored("delete_finished_run_folders")
