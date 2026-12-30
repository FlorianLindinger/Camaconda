"""Open the log, crash-log or app folder: open_folder.py logs|crash_logs|folder.

Run by B\\L.bat, B\\C.bat and B\\F.bat (the Logs, Crash-Logs and open_folder shortcuts) on every
click, so the shortcuts always follow log_path, crash_log_path and open_folder_path.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from pyapp.DONT_CHANGE.pyapp_settings import DEV_SETTINGS_PATH
from pyapp.DONT_CHANGE.scripts.app_api.app_data import installed_data
from pyapp.DONT_CHANGE.scripts.errors import SettingsError
from pyapp.DONT_CHANGE.scripts.launcher_ui import get_log_folder_path
from pyapp.DONT_CHANGE.scripts.settings.config import settings
from pyapp.DONT_CHANGE.scripts.standalone.app_logs import documents_folder
from pyapp.DONT_CHANGE.scripts.standalone.file_tools import make_abs_path_relative_to_file
from pyapp.DONT_CHANGE.scripts.standalone.user_state import UserStateCancelled

fail_message = "Failed to open the folder: {e}"

# kind: (path setting, description)
FOLDERS = {
    "logs": ("log_path", "log folder"),
    "crash_logs": ("crash_log_path", "crash log folder"),
}


def open_folder(configured: str) -> str:
    """The full path of open_folder_path, whose first part may be {documents}."""
    parts = Path(configured).parts
    if parts[:1] == ("{documents}",):
        return str(documents_folder().joinpath(*parts[1:]))
    return make_abs_path_relative_to_file(configured, DEV_SETTINGS_PATH)


def main() -> None:
    """Resolve the configured folder, create it if needed and open it in Explorer."""
    kind = sys.argv[1] if len(sys.argv) > 1 else "logs"
    s = settings()
    if kind == "folder":
        if not s.open_folder_path:
            raise SettingsError(f'There is no folder to open: open_folder_path is "" in "{DEV_SETTINGS_PATH}".')
        folder = open_folder(s.open_folder_path)
    else:
        setting, description = FOLDERS[kind]
        try:
            installed = installed_data(s, interactive=bool(getattr(s, setting)))
        except UserStateCancelled:
            return
        subfolder = "logs" if kind == "logs" else "crash logs"
        folder = get_log_folder_path(
            getattr(s, setting),
            getattr(s, setting + "_is_relative_to_start_folder_if_relative"),
            folder=installed / subfolder if installed is not None else None,
        )
        if folder is None:
            raise SettingsError(f'There is no {description}: {setting} is None in "{DEV_SETTINGS_PATH}".')
    Path(folder).mkdir(parents=True, exist_ok=True)
    # Open the configured local folder in Explorer, without composing a shell command.
    os.startfile(folder)  # noqa: S606
