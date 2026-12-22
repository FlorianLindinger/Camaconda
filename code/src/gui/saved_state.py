"""Where the GUI state and camera calibrations are saved: PyApp's profile and data folder.

The profile is ``gui-state.json``; the calibrations are in ``cameras`` beside it. Data that
Camaconda 1.1.1 and older kept in ``config.OLD_DATA_DIR`` is copied there once.
"""

import logging
import shutil
from pathlib import Path

import pyapp_api
from PySide6.QtCore import QSettings
from src import config
from src.gui.widgets.saved_profile import SavedProfile, encode_value
from src.gui.widgets.state_store import GuiStateStore

log = logging.getLogger(__name__)

SCHEMA_VERSION = 1


class CamacondaStateStore(GuiStateStore):
    """The GUI settings of Camaconda, which also hold the camera selection."""

    APP_NAME = "Camaconda"
    PROFILE_FORMAT = "camaconda-gui-settings"

    @classmethod
    def check_values(cls, values: dict[str, object]) -> None:
        selection = values.get("camera/source_selection")
        if selection is not None and (
            not isinstance(selection, dict)
            or not all(
                isinstance(selection.get(key), str) for key in ("active", "last_camera")
            )
        ):
            raise ValueError("Invalid saved camera selection.")


def prepare_saved_data() -> None:
    """Choose the data folder and copy older data into it. Call before the first window.

    Raises
    ------
    pyapp_api.UserStateCancelled
        The user closed the question which of two differing profiles to use.
    """
    try:
        config.DATA_DIR = pyapp_api.data_folder()
        config.CAMERA_DATA_DIR = config.DATA_DIR / "cameras"
    except OSError as error:
        log.error(f"Cannot use the data folder: {error}")
    import_camera_data(config.OLD_DATA_DIR / "cameras", config.CAMERA_DATA_DIR)
    profile = open_saved_profile()
    if profile is not None:
        import_gui_state(config.OLD_DATA_DIR / "gui_state.ini", profile)


def open_saved_profile() -> SavedProfile | None:
    """The saved GUI state; None if it is unreadable, which leaves its file unchanged."""
    try:
        return pyapp_api.open_user_state(SCHEMA_VERSION)
    except pyapp_api.UserStateCancelled:
        raise
    except (OSError, RuntimeError, ValueError) as error:
        log.error(
            "The saved settings cannot be read. This run uses the defaults and does not "
            f"save changes. Repair or delete the file. {error}"
        )
        return None


def import_camera_data(source: Path, target: Path) -> None:
    """Copy the folder of each camera that ``target`` does not have yet."""
    for old in sorted(source.glob("*/*")):
        new = target / old.relative_to(source)
        if new.exists() or not old.is_dir():
            continue
        draft = new.with_name(new.name + ".tmp")  # an interrupted copy is repeated
        try:
            shutil.copytree(old, draft, dirs_exist_ok=True)
            draft.rename(new)
        except OSError as error:
            log.warning(f"Could not copy the calibration in {old}: {error}")


def import_gui_state(ini: Path, profile: SavedProfile) -> None:
    """Fill a profile that was never saved with the values of an older INI file."""
    if profile.path.exists() or not ini.is_file():
        return
    old = QSettings(str(ini), QSettings.Format.IniFormat)
    for key in old.allKeys():
        value = old.value(key)
        if value is not None:
            profile.values[key] = encode_value(value)
    try:
        reference = ini.with_suffix(".diff.tiff")
        if reference.is_file():
            profile.path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(reference, profile.path.with_suffix(".diff.tiff"))
        profile.save()  # last: repeated at the next start if anything failed
    except (OSError, RuntimeError) as error:
        log.warning(f"Could not import the settings from {ini}: {error}")
    else:
        log.info(f"Imported the settings from {ini}")
