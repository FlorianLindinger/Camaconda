"""FLIR Boson thermal camera: 16-bit video over USB (UVC) + serial commands (control.py)."""

import logging
import re

import cv2
import numpy as np
import serial
from src.core.utils import suppress_print

from cameras.base import Camera, Source, register_camera, try_call
from cameras.discovery import (
    delivers_16_bit_video,
    list_com_ports,
    list_video_devices,
)
from cameras.flir_boson import settings
from cameras.flir_boson.control import BosonControl, BosonError

log = logging.getLogger(__name__)

MAX_ALLOWED_RAW = (settings.MAX_ALLOWED_TEMP_C + 273) * 100
ZERO_LEVEL = MAX_ALLOWED_RAW * settings.ZERO_FRACTION
FULL_SCALE = MAX_ALLOWED_RAW * settings.FULL_FRACTION


@register_camera
class BosonCamera(Camera):
    """FLIR Boson: video from USB video device ``device_idx``, commands (e.g. the FFC
    background self-correction) over serial port ``com_port``.

    Either can be ``None`` and is then found automatically: the video device by its name (or by
    probing for 16-bit video), the COM port by FLIR's USB vendor id. Without a COM port the
    image works, only the camera commands don't.
    """

    type_name = "FLIR Boson"
    max_power_allowed_percent = settings.MAX_POWER_ALLOWED_PERCENT
    power_warning_enabled = settings.POWER_WARNING_ENABLED
    run_self_correction_every_s = settings.RUN_SELF_CORRECTION_EVERY_S
    pixel_size_um = settings.PIXEL_SIZE_UM
    device_name_hints = settings.DEVICE_NAME_HINTS
    zero_level = ZERO_LEVEL
    full_scale = FULL_SCALE

    def __init__(self, com_port: str | None = None, device_idx: int | None = None):
        self.com_port = com_port
        self.device_idx = device_idx
        self.width = settings.WIDTH
        self.height = settings.HEIGHT
        self.serial_number = None
        self._control: BosonControl | None = None
        self._capture: cv2.VideoCapture | None = None

    @classmethod
    def list_sources(cls) -> list[Source]:
        return [
            Source(port, f"{port}: {description} (FLIR Boson)")
            for port, description, is_flir in list_com_ports()
            if is_flir
        ]

    @classmethod
    def from_key(cls, key: str) -> Camera | None:
        if re.fullmatch(r"COM\d+|/dev/tty\w+", key):
            return cls(com_port=key)
        return None

    @classmethod
    def from_video_device(cls, index: int, name: str) -> Camera | None:
        if any(hint in name.casefold() for hint in cls.device_name_hints):
            return cls(device_idx=index)
        return None

    @property
    def supports_self_correction(self) -> bool:
        return self._control is not None

    def open(self) -> None:
        if self.com_port is None:
            flir_ports = [port for port, _, is_flir in list_com_ports() if is_flir]
            self.com_port = flir_ports[0] if flir_ports else None
        if self.device_idx is None:
            self.device_idx = find_video_index(self.com_port)
            if self.device_idx is None:
                raise ConnectionError(
                    "no Boson video device found (is the USB cable in?)"
                )
        with suppress_print():
            capture = cv2.VideoCapture(int(self.device_idx) + cv2.CAP_DSHOW)
            self._capture = capture
            capture.set(cv2.CAP_PROP_FRAME_HEIGHT, self.height)
            capture.set(cv2.CAP_PROP_FRAME_WIDTH, self.width)
            # 'Y16 ' = pre-AGC 16-bit video
            capture.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter.fourcc("Y", "1", "6", " "))
            capture.set(cv2.CAP_PROP_CONVERT_RGB, 0)
        if not self._capture.isOpened():
            raise ConnectionError(f"can't open video device {self.device_idx}")
        self._open_control()

    def read(self) -> np.ndarray | None:
        if self._capture is None:
            return None
        success, image = self._capture.read()
        return image if success else None

    def is_connected(self) -> bool:
        return self._capture is not None and bool(self._capture.isOpened())

    def run_self_correction(self) -> None:
        if self._control is not None:
            self._control.run_ffc()

    def close(self) -> None:
        with suppress_print():
            if self._capture is not None:
                try_call(self._capture.release)
        control = self._control
        if control is not None:
            if settings.MANUAL_FFC:  # leave the camera as it was before
                try_call(lambda: control.set_ffc_auto(True))
            control.close()
        self._capture = None
        self._control = None

    @property
    def description(self) -> str:
        serial = f" SN {self.serial_number}" if self.serial_number is not None else ""
        port = f" on {self.com_port}" if self._control is not None else " (no COM port)"
        return f"FLIR Boson{serial}{port}, video device {self.device_idx}"

    def _open_control(self) -> None:
        if self.com_port is None:
            return
        control = BosonControl(self.com_port)
        try:
            control.open()
            self.serial_number = control.camera_serial()
            if settings.MANUAL_FFC:
                control.set_ffc_auto(False)
        except (serial.SerialException, BosonError) as e:
            control.close()
            # The picture comes from the USB video device, not from the COM port, so it works
            # with any COM port. Only the serial commands (e.g. FFC) need the right one.
            log.warning(
                f"No Boson answered on {self.com_port} ({e}). The image works, "
                "but camera commands like the background self-correction (FFC) won't."
            )
            return
        self._control = control


def find_video_index(com_port: str | None = None) -> int | None:
    """Device index of a Boson's video stream.

    Looks for Boson-like device names first. With several Bosons, the n-th FLIR COM port is
    paired with the n-th Boson video device. If no name matches, the devices are probed for
    the Boson's 16-bit ("Y16") video. The result is cached per COM port.
    """
    if com_port in _video_index_cache:
        return _video_index_cache[com_port]
    names = list_video_devices()
    hints = BosonCamera.device_name_hints
    candidates = [
        i for i, n in enumerate(names) if any(h in n.casefold() for h in hints)
    ]
    index = None
    if candidates:
        flir_ports = [port for port, _, is_flir in list_com_ports() if is_flir]
        position = flir_ports.index(com_port) if com_port in flir_ports else 0
        index = candidates[min(position, len(candidates) - 1)]
    else:
        for i in range(len(names) if names else settings.MAX_PROBED_DEVICES):
            if delivers_16_bit_video(i):
                index = i
                break
    if index is not None:
        _video_index_cache[com_port] = index
    return index


# --- Private helpers ---

_video_index_cache: dict[str | None, int] = {}
