"""Where the GUI state and camera calibrations are saved: PyApp's profile and data folder.

The profile is ``gui-state.json``; the calibrations are in ``cameras`` beside it. Data that
Camaconda 1.1.1 and older kept in ``config.OLD_DATA_DIR`` is copied there once.
"""

import base64
import json
import logging
import math
import shutil
from pathlib import Path
from typing import Protocol

import pyapp_api
from PySide6.QtCore import QByteArray, QSettings
from src import config

log = logging.getLogger(__name__)

SCHEMA_VERSION = 1


class SavedProfile(Protocol):
    """The part of ``pyapp_api.open_user_state()`` that the GUI uses."""

    path: Path
    values: dict[str, object]

    def save(self) -> None: ...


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


def encode_value(value: object) -> object:
    """A copy of ``value`` made of JSON types.

    Raises
    ------
    TypeError
        ``value`` holds something that JSON and Qt layouts do not cover.
    """
    if isinstance(value, QByteArray):
        return {"$qt_bytes": base64.b64encode(value.data()).decode("ascii")}
    if isinstance(value, float) and not math.isfinite(value):
        return {"$float": str(float(value))}  # not in JSON, refused by the profile
    if isinstance(value, dict):
        return {str(key): encode_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [encode_value(item) for item in value]
    return json.loads(json.dumps(value))


def decode_value(value: object) -> object:
    """The original of an ``encode_value`` result, as a new object."""
    if isinstance(value, dict):
        return decode_object({key: decode_value(item) for key, item in value.items()})
    if isinstance(value, list):
        return [decode_value(item) for item in value]
    return value


def decode_object(value: dict[str, object]) -> object:
    """Restore one JSON object whose items are decoded already.

    Raises
    ------
    ValueError
        It is marked as Qt data or a number but holds something else.
    """
    if value.keys() == {"$qt_bytes"}:
        payload = value["$qt_bytes"]
        if not isinstance(payload, str):
            raise ValueError("Invalid Qt layout data.")
        return QByteArray(base64.b64decode(payload, validate=True))
    if value.keys() == {"$float"}:
        return float(str(value["$float"]))
    return value
