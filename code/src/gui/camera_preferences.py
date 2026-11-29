"""Settings remembered per camera type: pixel size, exposure and gain."""

from math import isfinite

from cameras import Camera
from src.gui.qt_helpers import GuiStateStore


class CameraPreferences:
    """Numbers saved in the GUI state under ``camera/<type name>/<name>``.

    Backgrounds, dead pixels and limits are saved per camera unit instead (see
    ``saving.camera_data_path``).
    """

    def __init__(self, gui_state: GuiStateStore) -> None:
        self._gui_state = gui_state

    def get(
        self, camera: Camera, name: str, default: float | None = None
    ) -> float | None:
        """The saved number, ``default`` if there is none or it is unreadable."""
        value = self._gui_state.value(_key(camera, name))
        if value is None:
            return default
        try:
            number = float(str(value))
        except ValueError:
            return default
        return number if isfinite(number) else default

    def set(self, camera: Camera, name: str, value: float) -> None:
        self._gui_state.setValue(_key(camera, name), float(value))


# --- Private helpers ---


def _key(camera: Camera, name: str) -> str:
    return f"camera/{camera.type_name}/{name}"
