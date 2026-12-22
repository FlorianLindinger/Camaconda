"""Where the GUI state and camera calibrations are saved: PyApp's profile and data folder.

The profile is ``gui-state.json``; the calibrations are in ``cameras`` beside it. Data that
Camaconda 1.1.1 and older kept in ``config.OLD_DATA_DIR`` is copied there once. The user can
import that of a copy in another folder with ``import_old_version``.
"""

import json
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


def prepare_saved_data() -> str:
    """Choose the data folder and copy older data into it. Call before the first window.

    Returns
    -------
    What to tell the user: at the first start where the data folder is, and what was
    copied. Empty if there is nothing new.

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
    cameras = config.CAMERA_DATA_DIR
    present = set(cameras.glob("*/*"))
    import_camera_data(config.OLD_DATA_DIR / "cameras", cameras)
    copied = len(set(cameras.glob("*/*")) - present)
    profile = open_saved_profile()
    first_start = profile is not None and not profile.path.exists()
    imported = []
    if profile is not None and import_gui_state(
        config.OLD_DATA_DIR / "gui_state.ini", profile
    ):
        imported.append("settings and window layout")
    if copied:
        imported.append(f"calibration of {copied} camera{'s' if copied > 1 else ''}")
    if not (first_start or imported):
        return ""
    message = (
        "Camaconda saves settings, camera calibrations, captures and logs in\n"
        f"{config.DATA_DIR}"
    )
    if imported:
        imported_text = f"Imported from the earlier version: {', '.join(imported)}."
        log.info(imported_text)
        message += f"\n\n{imported_text}\nThe originals stay in\n{config.OLD_DATA_DIR}"
    return message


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


def import_old_version(folder: Path, store: GuiStateStore) -> list[Path]:
    """Import what version 1.1.1 or older saved in its own folder.

    Parameters
    ----------
    folder
        The old Camaconda folder, or the ``local_data`` folder in it.
    store
        Gets the GUI settings, which replace the present ones at the next start.

    Returns
    -------
    The calibration folders that were not copied, because the camera already has one here.

    Raises
    ------
    FileNotFoundError
        ``folder`` holds no such data.
    OSError, TypeError, ValueError
        The settings are invalid or cannot be saved.
    """
    for data in (folder / "code/src/local_data", folder / "local_data", folder):
        ini, cameras = data / "gui_state.ini", data / "cameras"
        # code/cameras holds the camera programs, not calibrations
        if ini.is_file() or (data.name == "local_data" and cameras.is_dir()):
            break
    else:
        raise FileNotFoundError(
            f"{folder} has no settings of Camaconda 1.1.1 or older. Choose the folder "
            "that contains its Setup file."
        )
    if ini.is_file():
        document = {
            "format": store.PROFILE_FORMAT,
            "version": 1,
            "settings": _ini_values(ini),
        }
        store.queue_profile(json.dumps(document))
        if store.path is not None:
            _import_diff_reference(ini, store.path)
    return import_camera_data(cameras, config.CAMERA_DATA_DIR)


def import_camera_data(source: Path, target: Path) -> list[Path]:
    """Copy the folder of each camera that ``target`` does not have yet; return the others."""
    skipped = []
    for old in sorted(source.glob("*/*")):
        new = target / old.relative_to(source)
        if not old.is_dir():
            continue
        if new.exists():
            skipped.append(old)
            continue
        draft = new.with_name(new.name + ".tmp")  # an interrupted copy is repeated
        try:
            shutil.copytree(old, draft, dirs_exist_ok=True)
            draft.rename(new)
        except OSError as error:
            log.warning(f"Could not copy the calibration in {old}: {error}")
            skipped.append(old)
    return skipped


def import_gui_state(ini: Path, profile: SavedProfile) -> bool:
    """Fill a profile that was never saved with the values of an older INI file.

    Returns whether that was done.
    """
    if profile.path.exists() or not ini.is_file():
        return False
    profile.values.update(_ini_values(ini))
    try:
        _import_diff_reference(ini, profile.path)
        profile.save()  # last: repeated at the next start if anything failed
    except (OSError, RuntimeError) as error:
        log.warning(f"Could not import the settings from {ini}: {error}")
        return False
    return True


# --- Private helpers ---


def _ini_values(ini: Path) -> dict[str, object]:
    old = QSettings(str(ini), QSettings.Format.IniFormat)
    values = {}
    for key in old.allKeys():
        try:
            value = old.value(key)
            if value is not None:
                values[key] = encode_value(value)
        except (TypeError, ValueError, RuntimeError) as error:
            log.warning(f"Skipped the setting {key} in {ini}: {error}")
    return values


def _import_diff_reference(ini: Path, profile: Path) -> None:
    """Copy the reference image of the difference view unless there is one already."""
    reference, target = (path.with_suffix(".diff.tiff") for path in (ini, profile))
    if reference.is_file() and not target.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(reference, target)
