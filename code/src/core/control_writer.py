"""Writes exposure and gain to the camera and knows which frames have them."""

import logging
import time
from collections.abc import Callable

from cameras import Camera
from cameras.base import try_call
from cameras.file_source import FileCamera
from pyapp.DONT_CHANGE.toolkit.log import PROBLEM
from src import config
from src.analysis.processing import PowerScale
from src.core.camera_handler import CameraHandler
from src.core.capture_requests import FrameConditions
from src.core.state import Settings

log = logging.getLogger(__name__)


class ControlWriter:
    """Exposure and gain of the connected camera (used by the camera thread only)."""

    def __init__(
        self,
        settings: Settings,
        handler: CameraHandler,
        *,
        on_change: Callable[[], None],
        on_exposure_change: Callable[[], None],
    ) -> None:
        """``on_change`` runs after each write, also a failed one;
        ``on_exposure_change`` before a new exposure, but not before the first one."""
        self._settings = settings
        self._handler = handler
        self._on_change = on_change
        self._on_exposure_change = on_exposure_change
        self.requested: dict[str, float] = {}  # accepted by the camera
        self.applied: dict[str, float] = {}
        self.verified: set[str] = set()
        # name -> (value, perf_counter time of the next try) after a failed write
        self.failed: dict[str, tuple[float, float]] = {}
        self.exposure_changes = 0  # counted, so Metrics knows which samples are newer
        self.settling = 0  # coming frames that may still have the old values
        self._hold_until = 0.0  # time.perf_counter()
        self._restored_camera: Camera | None = None  # see `restored`
        self._restore_deadline = 0.0  # time.monotonic()

    def restored(self, camera: Camera) -> None:
        """The settings hold the exposure and gain for ``camera`` (GUI thread)."""
        self._restored_camera = camera

    def connected(self) -> None:
        """A new connection, also an automatic one: the camera has its own values."""
        self.settling = 0
        self._hold_until = 0.0
        self._restore_deadline = time.monotonic() + config.CAMERA_RESTORE_TIMEOUT_S
        self.requested = {}
        self.applied = {}
        self.verified.clear()
        self.failed = {}

    def apply(self, camera: Camera, *, at_once: bool = False) -> None:
        """Send changed exposure/gain to the camera (always from this thread).

        Only successful writes count as applied; a failed one is retried every
        ``config.CAMERA_CONTROL_RETRY_S`` and reported once per value. ``at_once``:
        also while the last change still holds the next one back.
        """
        now = time.perf_counter()
        # Each change restarts the wait for valid frames: one per frame, from a dragged
        # slider, would hold back every frame. A capture needs the new value at once.
        if now < self._hold_until and not at_once:
            return
        for name, unit in (
            ("exposure", camera.exposure_unit),
            ("gain", camera.gain_unit),
        ):
            value = getattr(self._settings, name)
            if unit is None or value is None or self.requested.get(name) == value:
                continue
            failed = self.failed.get(name)
            if failed is not None and failed[0] == value and now < failed[1]:
                continue
            self._handler.stop_read_ahead()  # frames from before the write: dropped
            # not for the first value a newly connected camera gets
            if name == "exposure" and (name in self.requested or failed):
                self.exposure_changes += 1
                self._on_exposure_change()
            try:
                getattr(camera, f"set_{name}")(value)
            except Exception as e:  # noqa: BLE001
                self._changed(camera)
                # the camera's actual value is unknown now
                self.requested.pop(name, None)
                self.applied.pop(name, None)
                self.verified.discard(name)
                self.failed[name] = (
                    value,
                    now + config.CAMERA_CONTROL_RETRY_S,
                )
                if failed is None or failed[0] != value:
                    log.log(PROBLEM, f"Could not set the {name} to {value} {unit}: {e}")
                continue
            self._changed(camera)
            self.requested[name] = value
            actual = try_call(getattr(camera, f"actual_{name}"))
            if actual is None:
                self.verified.discard(name)
                actual = camera.nearest_exposure(value) if name == "exposure" else value
            else:
                self.verified.add(name)
            self.applied[name] = actual
            self.failed.pop(name, None)

    def restoring(self, camera: Camera | None) -> bool:
        """Whether frames may still have the camera's own exposure and gain."""
        return (
            self._settings.wait_for_controls
            and camera is not None
            and not isinstance(camera, FileCamera)
            and (camera.exposure_unit is not None or camera.gain_unit is not None)
            and self._restored_camera is not camera
            and time.monotonic() < self._restore_deadline
        )

    def skip_frame(self) -> bool:
        """Whether this frame may be from before the last change; counts it."""
        if self.settling:
            self.settling -= 1
            return True
        self._hold_until = 0.0
        return False

    def conditions(self, camera: Camera) -> FrameConditions:
        """What the next frame is taken with, using camera readback where available."""
        units = {"exposure": camera.exposure_unit, "gain": camera.gain_unit}
        return FrameConditions(
            PowerScale(camera.zero_level, camera.full_scale),
            self.applied.copy(),
            {name: unit for name, unit in units.items() if unit is not None},
            frozenset(self.verified),
            tuple(self.failed),
        )

    def _changed(self, camera: Camera) -> None:
        self.settling = max(0, camera.control_settling_frames)
        if self.settling:
            self._hold_until = time.perf_counter() + config.CAMERA_CONTROL_HOLD_S
        self._on_change()
