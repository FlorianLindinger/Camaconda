"""Settings remembered per camera unit: acquisition, calibration and view."""

import logging
from math import isfinite

from cameras import Camera
from pyapp.DONT_CHANGE.toolkit.state_store import GuiStateStore


class CameraPreferences:
    """Unit preferences take priority over hardware and legacy type defaults."""

    def __init__(self, gui_state: GuiStateStore) -> None:
        self._gui_state = gui_state

    def get(
        self, camera: Camera, name: str, default: float | None = None
    ) -> float | None:
        """The saved number, ``default`` if there is none or it is unreadable."""
        value = self._gui_state.value(_key(camera, name))
        inherited = value is None
        if inherited:
            if default is not None:
                return default
            value = self._gui_state.value(f"camera/{camera.type_name}/{name}")
            if value is None:
                return default
        try:
            number = float(str(value))
        except ValueError:
            return default
        if not isfinite(number):
            return default
        if inherited:
            logging.getLogger(__name__).warning(
                "Inherited %s=%g from the %s type defaults. Verify for this camera.",
                name,
                number,
                camera.type_name,
            )
        return number

    def set(self, camera: Camera, name: str, value: float) -> None:
        self._gui_state.setValue(_key(camera, name), float(value))

    def get_state(self, camera: Camera, name: str) -> dict[str, object]:
        """The saved state of some widget; empty if there is none."""
        value = self._gui_state.value(_key(camera, name))
        return dict(value) if isinstance(value, dict) else {}

    def set_state(self, camera: Camera, name: str, state: dict[str, object]) -> None:
        if not self._gui_state.do_not_save_on_next_close:
            self._gui_state.setValue(_key(camera, name), state)


# --- Private helpers ---


def _key(camera: Camera, name: str) -> str:
    return f"camera/{camera.type_name}/units/{camera.calibration_key}/{name}"
