"""HIKMICRO pocket thermal camera: reads the raw 16-bit counts out of its UVC stream."""

import cv2
import numpy as np
from pyapp.DONT_CHANGE.toolkit.utils import suppress_print

from cameras.base import Camera, register_camera, try_call
from cameras.hikmicro_mini2 import settings


@register_camera
class HikmicroCamera(Camera):
    """Opens the camera's UVC stream unconverted (YUY2, 256 x 392) and returns the 16-bit
    sensor rows. Needs DirectShow; the Windows Media Foundation backend crashes on it."""

    type_name = "HIKMICRO Mini2"
    tested_on_hardware = False
    max_power_allowed_percent = settings.MAX_POWER_ALLOWED_PERCENT
    power_warning_enabled = settings.POWER_WARNING_ENABLED
    power_messages_enabled = settings.POWER_MESSAGES_ENABLED
    device_name_hints = settings.DEVICE_NAME_HINTS
    pixel_size_um = settings.PIXEL_SIZE_UM
    zero_level = settings.ZERO_LEVEL
    full_scale = settings.FULL_SCALE

    def __init__(self, device_idx: int = 0):
        self.device_idx = device_idx
        self._capture: cv2.VideoCapture | None = None
        self._frame_bytes = settings.SENSOR_WIDTH * settings.FRAME_HEIGHT * 2

    @classmethod
    def from_video_device(cls, index: int, name: str) -> Camera | None:
        if any(hint in name.casefold() for hint in cls.device_name_hints):
            return cls(index)
        return None

    def open(self) -> None:
        with suppress_print():
            capture = cv2.VideoCapture(self.device_idx, cv2.CAP_DSHOW)
        self._capture = capture
        if not capture.isOpened():
            raise ConnectionError(f"can't open video device {self.device_idx}")
        capture.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter.fourcc(*"YUY2"))
        capture.set(cv2.CAP_PROP_FRAME_WIDTH, settings.SENSOR_WIDTH)
        capture.set(cv2.CAP_PROP_FRAME_HEIGHT, settings.FRAME_HEIGHT)
        capture.set(cv2.CAP_PROP_FPS, settings.FPS)
        capture.set(cv2.CAP_PROP_CONVERT_RGB, 0)
        success, frame = capture.read()
        if (
            not success
            or frame is None
            or frame.nbytes != self._frame_bytes
            or frame.dtype not in (np.uint8, np.uint16)
        ):
            raise ConnectionError(
                "the camera doesn't send its raw 256 x 392 stream; use it as a generic "
                "camera instead (8 bit, no raw data)"
            )

    def read(self) -> np.ndarray | None:
        if self._capture is None:
            return None
        success, frame = self._capture.read()
        if (
            not success
            or frame is None
            or frame.nbytes != self._frame_bytes
            or frame.dtype not in (np.uint8, np.uint16)
        ):
            return None
        start = settings.RAW_FIRST_ROW * settings.SENSOR_WIDTH * 2
        size = settings.SENSOR_WIDTH * settings.SENSOR_HEIGHT * 2
        raw = np.frombuffer(frame.tobytes()[start : start + size], dtype="<u2")
        return raw.reshape(settings.SENSOR_HEIGHT, settings.SENSOR_WIDTH).copy()

    def is_connected(self) -> bool:
        return self._capture is not None and self._capture.isOpened()

    def close(self) -> None:
        if self._capture is not None:
            try_call(self._capture.release)
        self._capture = None

    @property
    def description(self) -> str:
        return f"{self.type_name} (video device {self.device_idx})"
