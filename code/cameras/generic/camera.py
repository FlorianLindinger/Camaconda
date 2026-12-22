"""Any camera OpenCV can open: webcams, UVC/USB cameras, capture cards."""

import math
import sys

import cv2
import numpy as np

from cameras.base import Camera, register_camera, to_grayscale
from cameras.generic import settings


@register_camera
class GenericCamera(Camera):
    """Any camera OpenCV can open (webcams, UVC cameras, capture cards).

    Color frames are converted to grayscale. ``bit_depth`` sets what 100 % means; by default it
    follows the frame's data type (255 for 8-bit, 65535 for 16-bit frames).
    """

    type_name = "generic camera"
    max_power_allowed_percent = settings.MAX_POWER_ALLOWED_PERCENT
    power_warning_enabled = settings.POWER_WARNING_ENABLED
    power_messages_enabled = settings.POWER_MESSAGES_ENABLED
    # OpenCV's own units; DirectShow's exposure (log2 of seconds) is converted to ms
    exposure_unit = "OpenCV units"
    gain_unit = "OpenCV units"
    is_fallback = True
    control_settling_frames = 3

    def __init__(
        self,
        device_idx: int = 0,
        bit_depth: int | None = settings.BIT_DEPTH,
        backend: int | None = settings.BACKEND,
    ) -> None:
        self.device_idx = device_idx
        self.bit_depth = bit_depth
        if backend is None:
            backend = cv2.CAP_DSHOW if sys.platform == "win32" else cv2.CAP_ANY
        self.backend = backend
        if backend == cv2.CAP_DSHOW:
            self.exposure_unit = "ms"
            self.exposure_steps = -settings.DIRECTSHOW_MIN_EXPOSURE
        self._capture: cv2.VideoCapture | None = None

    @classmethod
    def from_video_device(cls, index: int, name: str) -> Camera | None:
        return cls(device_idx=index)  # takes every video device no other type claimed

    def open(self) -> None:
        capture = cv2.VideoCapture(self.device_idx, self.backend)
        self._capture = capture
        if not capture.isOpened():
            raise ConnectionError(
                f"OpenCV can't open camera {self.device_idx}: it may be in use by another "
                "program, blocked under Windows Settings > Privacy > Camera, or unplugged"
            )
        frame = self.read()
        if frame is None:
            raise ConnectionError(f"Camera {self.device_idx} opened but sent no frame")
        self._set_scale(frame.dtype)

    def _set_scale(self, dtype: np.dtype) -> None:
        if self.bit_depth is not None:
            self.full_scale = float(2**self.bit_depth - 1)
        elif np.issubdtype(dtype, np.integer):
            self.full_scale = float(np.iinfo(dtype).max)
        else:
            self.full_scale = 1.0

    def read(self) -> np.ndarray | None:
        if self._capture is None:
            return None
        success, frame = self._capture.read()
        if not success or frame is None:
            return None
        return to_grayscale(frame)

    def set_exposure(self, value: float) -> None:
        self._write(cv2.CAP_PROP_AUTO_EXPOSURE, 0.25, "manual exposure")
        if self.backend == cv2.CAP_DSHOW:
            value = _directshow_exposure(value)
        self._write(cv2.CAP_PROP_EXPOSURE, float(value), "exposure")

    def actual_exposure(self) -> float | None:
        value = self._read_control(cv2.CAP_PROP_EXPOSURE)
        if value is not None and self.backend == cv2.CAP_DSHOW:
            return 1000 * 2.0**value
        return value

    def exposure_limits(self) -> tuple[float, float] | None:
        if self.backend == cv2.CAP_DSHOW:
            return 1000 * 2.0**settings.DIRECTSHOW_MIN_EXPOSURE, 1000.0
        return None  # other backends use other units

    def nearest_exposure(self, value: float) -> float:
        if self.backend != cv2.CAP_DSHOW:
            return value
        return 1000 * 2.0 ** _directshow_exposure(value)

    def set_gain(self, value: float) -> None:
        self._write(cv2.CAP_PROP_GAIN, float(value), "gain")

    def actual_gain(self) -> float | None:
        return self._read_control(cv2.CAP_PROP_GAIN)

    def _write(self, prop: int, value: float, name: str) -> None:
        if self._capture is None or not self._capture.set(prop, value):
            raise OSError(f"OpenCV rejected {name}")

    def _read_control(self, prop: int) -> float | None:
        if self._capture is None:
            return None
        value = self._capture.get(prop)
        # OpenCV also returns zero for unsupported properties.
        return value if value and math.isfinite(value) else None

    def gain_limits(self) -> tuple[float, float] | None:
        return settings.GAIN_LIMITS

    def is_connected(self) -> bool:
        return self._capture is not None and self._capture.isOpened()

    def close(self) -> None:
        if self._capture is not None:
            try:
                self._capture.release()
            except Exception:  # noqa: BLE001, S110
                pass
        self._capture = None

    @property
    def description(self) -> str:
        return f"OpenCV camera {self.device_idx}"


# --- Private helpers ---


def _directshow_exposure(milliseconds: float) -> int:
    """DirectShow's whole log2 of seconds nearest to an exposure time."""
    if milliseconds <= 0:  # settings saved as DirectShow's value itself, e.g. -6
        return round(milliseconds)
    return round(math.log2(milliseconds / 1000))
