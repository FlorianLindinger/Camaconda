"""FLIR Boson thermal camera: 16-bit video over USB (UVC) + serial control (FLIR SDK)."""

import re

import cv2
import numpy as np

from cameras.base import Camera, Source, register_camera, try_call
from cameras.boson import settings
from cameras.discovery import (
    delivers_16_bit_video,
    list_com_ports,
    list_video_devices,
)
from core.utils import suppress_print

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
    pixel_size_um = settings.PIXEL_SIZE_UM
    device_name_hints = settings.DEVICE_NAME_HINTS
    zero_level = ZERO_LEVEL
    full_scale = FULL_SCALE

    def __init__(self, com_port=None, device_idx=None):
        self.com_port = com_port
        self.device_idx = device_idx
        self.width = settings.WIDTH
        self.height = settings.HEIGHT
        self.serial_number = None
        self._control = None
        self._capture = None

    @classmethod
    def list_sources(cls) -> list[Source]:
        sources = []
        for port, description, is_flir in list_com_ports():
            note = "FLIR Boson" if is_flir else "FLIR Boson? not a FLIR device"
            sources.append(Source(port, f"{port}: {description} ({note})"))
        return sources

    @classmethod
    def from_key(cls, key):
        if re.fullmatch(r"COM\d+|/dev/tty\w+", key):
            return cls(com_port=key)
        return None

    @classmethod
    def from_video_device(cls, index, name):
        if any(hint in name.casefold() for hint in cls.device_name_hints):
            return cls(device_idx=index)
        return None

    @property
    def supports_self_correction(self) -> bool:  # type: ignore[override]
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
        if self.com_port is not None:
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
            with suppress_print():
                self._control.bosonRunFFC()

    def close(self) -> None:
        with suppress_print():
            if self._capture is not None:
                try_call(self._capture.release)
            if self._control is not None:
                try_call(self._control.Close)
        self._capture = None
        self._control = None

    @property
    def description(self) -> str:
        serial = f" SN {self.serial_number}" if self.serial_number is not None else ""
        port = f" on {self.com_port}" if self._control is not None else " (no COM port)"
        return f"FLIR Boson{serial}{port}, video device {self.device_idx}"

    def _open_control(self) -> None:
        # Imported here: loads a DLL, only needed for a Boson.
        from cameras.boson.flir_sdk.ClientFiles_Python import (
            Client_API,
        )

        with suppress_print():
            self._control = try_call(
                lambda: Client_API.pyClient(manualport=self.com_port)
            )
            self.serial_number = self._read_serial_number()
        if self.serial_number is None:
            # The picture comes from the USB video device, not from the COM port, so it works
            # with any COM port. Only the serial commands (e.g. FFC) need the right one.
            print(
                f"[Warning] No Boson answered on {self.com_port}. The image works, but "
                "camera commands like the background self-correction (FFC) won't."
            )
            if self._control is not None:
                try_call(self._control.Close)
            self._control = None

    def _read_serial_number(self):
        if self._control is None:
            return None
        result = try_call(self._control.bosonGetCameraSN)
        if not result:
            return None
        return_code, serial_number = result
        if getattr(return_code, "value", 1) != 0:
            return None
        return serial_number


def find_video_index(com_port=None):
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

_video_index_cache: dict = {}
