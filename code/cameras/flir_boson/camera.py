"""FLIR Boson thermal camera: 16-bit video over USB (UVC) + serial commands (control.py)."""

import json
import logging
import re
from hashlib import sha256
from pathlib import Path

import cv2
import numpy as np
import serial
from pyapp.DONT_CHANGE.toolkit.utils import suppress_print
from src import config

from cameras.base import Camera, Source, register_camera, try_call
from cameras.discovery import (
    delivers_16_bit_video,
    list_com_ports,
    list_video_device_paths,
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
    power_messages_enabled = settings.POWER_MESSAGES_ENABLED
    run_self_correction_every_s = settings.RUN_SELF_CORRECTION_EVERY_S
    pixel_size_um = settings.PIXEL_SIZE_UM
    prefer_device_path = True
    device_name_hints = settings.DEVICE_NAME_HINTS
    zero_level = ZERO_LEVEL
    full_scale = FULL_SCALE

    def __init__(self, com_port: str | None = None, device_idx: int | None = None):
        self.com_port = com_port
        self._video_id = ""
        self._port_id = ""
        self.device_idx = device_idx
        self.width = settings.WIDTH
        self.height = settings.HEIGHT
        self.serial_number = None
        self._control: BosonControl | None = None
        self._capture: cv2.VideoCapture | None = None

    @classmethod
    def list_sources(cls) -> list[Source]:
        ports = [(port, desc) for port, desc, flir in list_com_ports() if flir]
        videos = _video_paths()
        if len(videos) == 1 and len(ports) <= 1:
            return []  # the video device's entry opens the port as well
        if not videos:
            return [
                Source(port, f"{port}: {desc} (FLIR Boson)") for port, desc in ports
            ]
        ids = _port_ids()
        return [
            Source(
                f"boson:{port}:{ids.get(port, '')}:{_video_id(path)}",
                f"Pair Boson {port} with video {index} ({path})",
                path,
                confirm_pairing=True,
            )
            for port, _ in ports
            for index, path in videos
            if path
        ]

    @classmethod
    def from_key(cls, key: str) -> Camera | None:
        if key.startswith("boson:"):
            _, port, port_id, video_id = key.split(":", 3)
            camera = cls(com_port=port)
            camera._video_id = video_id
            camera._port_id = port_id
            return camera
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
        if self._video_id:
            matches = [
                (i, path)
                for i, path in _video_paths()
                if path and _video_id(path) == self._video_id
            ]
            if (
                len(matches) != 1
                or not self.com_port
                or self.com_port not in _ports()
                or _port_ids().get(self.com_port, "") != self._port_id
            ):
                raise ConnectionError(
                    "Boson pairing unavailable. Refresh the camera list."
                )
            self.device_idx, self.source_identity = matches[0]
        elif self.device_idx is None:
            self.device_idx = find_video_index(self.com_port)
            if self.device_idx is None:
                raise ConnectionError(
                    "No unique Boson video device. Select a pairing in Camera."
                )
        elif self.com_port is None:
            ports = _ports()
            videos = _video_paths()
            if len(ports) == 1 and len(videos) == 1 and videos[0][0] == self.device_idx:
                self.com_port = ports[0]
            elif ports:
                log.warning(
                    "Boson video only. Select an explicit COM/video pairing to enable commands."
                )
        path = dict(_video_paths()).get(self.device_idx, "")
        if (
            self.source_identity
            and not self.source_identity.startswith(("COM", "video:", "/dev/"))
            and self.source_identity.casefold() != path.casefold()
        ):
            raise ConnectionError("Boson video path changed. Refresh the camera list.")
        if path:
            self.source_identity = path.casefold()
        with suppress_print():
            capture = cv2.VideoCapture(self.device_idx + cv2.CAP_DSHOW)
            self._capture = capture
            capture.set(cv2.CAP_PROP_FRAME_HEIGHT, self.height)
            capture.set(cv2.CAP_PROP_FRAME_WIDTH, self.width)
            # 'Y16 ' = pre-AGC 16-bit video
            capture.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter.fourcc("Y", "1", "6", " "))
            capture.set(cv2.CAP_PROP_CONVERT_RGB, 0)
        if not self._capture.isOpened():
            raise ConnectionError(f"can't open video device {self.device_idx}")
        if path and dict(_video_paths()).get(self.device_idx) != path:
            raise ConnectionError("Boson video device changed while opening")
        self._open_control()

    def read(self) -> np.ndarray | None:
        if self._capture is None:
            return None
        success, image = self._capture.read()
        if not success or image is None:
            return None
        if image.shape != (self.height, self.width) or image.dtype != np.uint16:
            raise ValueError(
                f"Boson expected {self.width} × {self.height} Y16, "
                f"received {image.shape} {image.dtype}. Check the video format and resolution."
            )
        return image

    def is_connected(self) -> bool:
        return self._capture is not None and self._capture.isOpened()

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
            _remember_serial(self.com_port, self.serial_number)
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
            # else its calibrations would be missing and a reconnect refused
            self.serial_number = _remembered_serial(self.com_port)
            return
        self._control = control


def find_video_index(com_port: str | None = None) -> int | None:
    """Resolve a single video stream without assuming USB enumeration order."""
    names = list_video_devices()
    candidates = [i for i, name in enumerate(names) if _is_boson(name)]
    if not candidates:
        candidates = [
            i
            for i in range(len(names) if names else settings.MAX_PROBED_DEVICES)
            if delivers_16_bit_video(i)
        ]
    ports = _ports()
    if com_port and (len(ports) > 1 or (ports and com_port not in ports)):
        return None
    return candidates[0] if len(candidates) == 1 else None


# --- Private helpers ---


def _serials_file() -> Path:
    return config.CAMERA_DATA_DIR / "flir_boson" / "serial_numbers.json"


def _known_serials() -> dict[str, int]:
    """Camera serial numbers by the ID of the USB device (see ``_port_ids``)."""
    try:
        known = json.loads(_serials_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(known, dict):
        return {}
    return {key: value for key, value in known.items() if type(value) is int}


def _remembered_serial(port: str) -> int | None:
    # only by the serial number of the USB device itself: another camera at the same
    # port must not get these calibrations
    return _known_serials().get(_port_ids().get(port, ""))


def _remember_serial(port: str, number: int) -> None:
    device = _port_ids().get(port)
    known = _known_serials()
    if device is None or known.get(device) == number:
        return
    path = _serials_file()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        draft = path.with_name(path.name + ".tmp")  # a crash never leaves half a file
        draft.write_text(json.dumps({**known, device: number}), encoding="utf-8")
        draft.replace(path)
    except OSError as error:
        log.warning(f"Could not save the serial number of the Boson: {error}")


def _port_ids() -> dict[str, str]:
    from serial.tools.list_ports import comports

    return {
        port.device: sha256(port.serial_number.encode()).hexdigest()[:20]
        for port in comports()
        if port.serial_number
    }


def _ports() -> list[str]:
    return [port for port, _, flir in list_com_ports() if flir]


def _is_boson(name: str) -> bool:
    return any(hint in name.casefold() for hint in BosonCamera.device_name_hints)


def _video_paths() -> list[tuple[int, str]]:
    return [
        (i, path)
        for i, (name, path) in enumerate(list_video_device_paths())
        if _is_boson(name)
    ]


def _video_id(path: str) -> str:
    return sha256(path.casefold().encode()).hexdigest()[:20]
