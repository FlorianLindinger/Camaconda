"""Open the main script, the user settings file or the help: open_file.py open_code|settings|help.

Run by B\\M.bat, B\\S.bat and B\\H.bat (the Edit-Code, Settings and Help shortcuts) on every click, so
the shortcuts always follow main_script_path, user_settings_path and help_url_or_path; a missing file is reported.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from pyapp.DONT_CHANGE.pyapp_settings import DEV_SETTINGS_PATH
from pyapp.DONT_CHANGE.scripts.app_api.app_data import installed_data, prepare_settings
from pyapp.DONT_CHANGE.scripts.console_tools import open_in_editor
from pyapp.DONT_CHANGE.scripts.errors import SettingsError
from pyapp.DONT_CHANGE.scripts.settings.config import help_target, main_script_path, settings
from pyapp.DONT_CHANGE.scripts.standalone.user_state import UserStateCancelled

fail_message = "Failed to open the file: {e}"


def main() -> None:
    """Resolve the file, check that it exists and open it: help in its usual program, the others in the editor."""
    kind = sys.argv[1] if len(sys.argv) > 1 else "open_code"
    if kind == "help":
        target = help_target(settings())
        if not target:
            raise SettingsError(
                f'There is no help to open: help_url_or_path in "{DEV_SETTINGS_PATH}" is "" or a missing file.'
            )
        # The app's own configured address or file, opened without composing a shell command.
        os.startfile(target)  # noqa: S606
        return
    if kind == "settings":
        s = settings()
        user_settings_path = s.user_settings_path
        if not user_settings_path:
            raise SettingsError(f'There is no settings file: user_settings_path is "" in "{DEV_SETTINGS_PATH}".')
        try:
            installed = installed_data(s, interactive=True, developer_file=DEV_SETTINGS_PATH)
        except UserStateCancelled:
            return
        path = prepare_settings(s, installed, developer_file=DEV_SETTINGS_PATH)
    else:
        path = main_script_path()
    if not Path(path).is_file():
        setting_name = "user_settings_path" if kind == "settings" else "main_script_path"
        raise SettingsError(
            f'The file does not exist or is not a file: "{path}".\n'
            f'Change {setting_name} in "{DEV_SETTINGS_PATH}", or make sure the file exists at this path.'
        )
    open_in_editor(path)
