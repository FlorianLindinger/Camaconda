"""Where the GUI state and camera calibrations are saved: PyApp's profile and data folder.

The profile is ``gui-state.json``; the calibrations are in ``cameras`` beside it.
"""

import logging

import pyapp_api
from pyapp.DONT_CHANGE.toolkit.saved_profile import SavedProfile
from pyapp.DONT_CHANGE.toolkit.state_store import GuiStateStore
from src import config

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
    """Choose the data folder. Call before the first window.

    Returns
    -------
    At the first start, where Camaconda saves its data, to tell the user. Else empty.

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
    profile = open_saved_profile()
    if profile is None or profile.path.exists():
        return ""
    return (
        "Camaconda saves settings, camera calibrations, captures and logs in\n"
        f"{config.DATA_DIR}"
    )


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
