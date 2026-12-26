"""The camera background: loading, checking, collecting and saving it."""

import logging
import math
import time
from collections.abc import Mapping
from concurrent.futures import Executor

import numpy as np
from cameras import Camera
from cameras.file_source import FileCamera
from pyapp.DONT_CHANGE.toolkit.log import PROBLEM
from src.core.camera_handler import CameraHandler
from src.core.capture_requests import BackgroundRequest, FrameConditions
from src.core.saving import read_background, save_background_image
from src.core.state import AppSignals, Settings

log = logging.getLogger(__name__)


class Background:
    """The background image of the connected camera."""

    def __init__(
        self,
        settings: Settings,
        signals: AppSignals,
        handler: CameraHandler,
        save_executor: Executor,
    ) -> None:
        self._settings = settings
        self._signals = signals
        self._handler = handler
        self._save_executor = save_executor
        self.image: np.ndarray | None = None
        self.conditions: dict[str, float | str] = {}  # it was taken under
        self.rejected = False
        self.rejections = 0  # counted, so even events between saved samples survive
        self.problem = ""
        self.request: BackgroundRequest | None = None

    def reset(self) -> None:
        """Forget the image, not a running request (see `cancel_request`)."""
        self.image = None
        self.conditions = {}
        self.rejected = False
        self.problem = ""

    def cancel_request(self) -> bool:
        """Whether there was one to cancel."""
        request, self.request = self.request, None
        if request is None:
            return False
        request.cancel()
        self._signals.background_finished.emit(request, False)
        return True

    def status(
        self, camera: Camera | None, current: FrameConditions | None, subtracted: bool
    ) -> tuple[str, tuple[str, ...]]:
        """Return the correction summary and warnings for unchecked controls."""
        if camera is None or current is None or not subtracted:
            return "Background subtraction off", ()
        if isinstance(camera, FileCamera):
            return "Recorded background correction in use", ()
        details = []
        unchecked = []
        stored = self.conditions
        values = current.stored()
        for key, unit in (
            ("exposure", camera.exposure_unit),
            ("gain", camera.gain_unit),
        ):
            if unit is None:
                continue
            value = values.get(key)
            if (
                not isinstance(stored.get(key), (int, float))
                or not isinstance(value, (int, float))
                or stored.get(f"{key}_unit") is None
            ):
                unchecked.append(key)
            else:
                details.append(f"{key} {value:g} {unit}")
        title = "Background subtracted" + (
            " — " + ", ".join(details) if details else ""
        )
        if unchecked:
            controls = " and ".join(unchecked)
            return title, (
                f"Set {controls} and retake the background to verify the match",
            )
        return title, ()

    def valid_for(
        self,
        raw: np.ndarray,
        conditions: FrameConditions,
        requested: Mapping[str, float],
    ) -> np.ndarray | None:
        """The background to subtract from ``raw``, or None.

        One that doesn't fit switches the subtraction off. ``requested``: the control
        values asked for, which older backgrounds may have stored.
        """
        if not self._settings.subtract_background:
            self.rejected = False
            return None
        if self.rejected or conditions.failed:
            return None
        camera = self._handler.camera
        if camera is None:
            return None
        problem = self._load(camera) if self.image is None else None
        background = self.image
        if problem is None and background is not None:
            if background.shape != raw.shape:
                problem = (
                    "The background has a different size than the image. Retake it"
                )
                self.image = None
            else:
                current = conditions.stored()
                problem = _conditions_mismatch(self.conditions, current)
                # Legacy backgrounds may store requested values. Units still apply.
                if problem and not _conditions_mismatch(
                    self.conditions, {**current, **requested}
                ):
                    problem = None
        if problem:
            log.log(PROBLEM, f"{problem}")
            self.problem = problem
            self.rejections += 1
            self.rejected = True
            self._signals.background_switched_off.emit()
            return None
        self.problem = ""
        return self.image

    def collect(
        self,
        raw: np.ndarray,
        camera_average_frames: int,
        frame_conditions: FrameConditions,
        measurement_state: int,
    ) -> None:
        """Add a frame to the requested background; the last one saves it."""
        request = self.request
        if request is None:
            return
        # Keep a separate rolling window so pre-request light cannot enter the background.
        frame = request.rolling.add(raw, camera_average_frames, fractional=True)
        average = request.average
        scope = (measurement_state, raw.dtype, camera_average_frames)
        if not average.add(frame, scope, last=time.perf_counter() >= request.until):
            self.request = None
            request.rolling.reset()
            log.log(
                PROBLEM, "Background cancelled: frame format or camera settings changed"
            )
            self._signals.background_finished.emit(request, False)
            return
        if not average.complete:
            return
        self.request = None
        request.rolling.reset()
        camera = request.camera
        conditions = request.conditions
        changed = _conditions_mismatch(conditions, frame_conditions.stored())
        if changed is not None:
            request.cancel()
            log.log(
                PROBLEM,
                "Background not saved: the camera settings changed "
                "during the capture. Take it again",
            )
            self._signals.background_finished.emit(request, False)
            return

        def job():
            saved = False
            try:
                mean, _ = average.finish()
                background = save_background_image(mean, camera, conditions)
                if self._handler.camera is camera:
                    self.image = background
                    self.conditions = dict(conditions)
                    self.rejected = False
                    self.problem = ""
                saved = True
                log.info("Saved background")
            except Exception:
                log.exception("Error saving the background")
            finally:
                self._signals.background_finished.emit(request, saved)

        self._save_executor.submit(job)

    def _load(self, camera: Camera) -> str | None:
        """Load this camera's saved background; the problem if there is none."""
        try:
            loaded = read_background(camera)
        except (OSError, ValueError) as error:
            return f"Could not read the background ({error}). Retake it"
        if loaded is None:
            return "Take a background first"
        self.image, self.conditions = loaded
        return None


# --- Private helpers ---


def _conditions_mismatch(
    stored: dict[str, float | str], current: dict[str, float | str]
) -> str | None:
    """Why a background taken under ``stored`` doesn't fit ``current``, or None.

    Settings missing on either side (old backgrounds, cameras without the control)
    are not compared.
    """
    for name in ("exposure", "gain"):
        then, now = stored.get(name), current.get(name)
        if not isinstance(then, (int, float)) or not isinstance(now, (int, float)):
            continue
        unit = current.get(f"{name}_unit", "")
        old_unit = stored.get(f"{name}_unit")
        microseconds = ("µs", "μs", "us")
        equivalent = (
            name == "exposure" and old_unit in microseconds and unit in microseconds
        )
        if old_unit and unit and old_unit != unit and not equivalent:
            return (
                f"Background {name} unit changed from {old_unit} to {unit}. Retake it"
            )
        if not math.isclose(float(then), float(now), rel_tol=1e-6, abs_tol=1e-12):
            return (
                f"The background was taken at {name} {then:g} {unit}, now it is "
                f"{now:g} {unit}. Retake it"
            ).replace("  ", " ")
    return None
