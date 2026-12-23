"""PointGrey / FLIR machine vision cameras through Spinnaker (PySpin) or FlyCapture2.

Setup: the Spinnaker SDK plus its PySpin wheel, or the older FlyCapture2 SDK; see the README.
``BACKEND`` in settings.py picks one, see backends.py.
"""

import re

import numpy as np

from cameras.base import Camera, Source, register_camera, try_call
from cameras.discovery import list_video_devices, windows_usb_drivers
from cameras.flir_pointgrey import settings
from cameras.flir_pointgrey.backends import SpinnakerBackend, backend_class

POINTGREY_PREFIX = "pointgrey:"


@register_camera
class PointGreyCamera(Camera):
    """PointGrey / FLIR machine vision camera through Spinnaker (PySpin) or FlyCapture2.

    Covers Blackfly, Grasshopper, Chameleon, Flea etc.

    ``device_idx`` picks the camera from PySpin's/FlyCapture2's camera list. Auto exposure and auto gain
    are switched off by default so the measured intensities stay comparable; pass
    ``exposure_us`` / ``gain_db`` to set them.
    """

    type_name = "FLIR / Point Grey"
    usb_vendor_ids = (0x1E10,)
    setup_url = "https://www.teledynevisionsolutions.com/products/spinnaker-sdk/"
    # PySpin's wheel is only in the Spinnaker download (PyPI's is for Python 3.8)
    not_synced_wheels = (("PySpin", "spinnaker_python-*.whl"),)
    install_hint = "the Spinnaker SDK (PySpin needs it)"
    setup_steps = (
        "Newer cameras: install the Spinnaker SDK. From the same download page get the "
        "Python package for your Python version (spinnaker_python-...-cp3XX-....zip), "
        "unzip it and put the .whl file into the not_synced_sdk folder (Open SDK "
        "Folder). The camera dropdown then offers to install it.\n"
        "Older cameras (Blackfly, Flea3, Grasshopper3, Chameleon3) and the single .exe: "
        "install the FlyCapture2 SDK (2.x, 64-bit) with its driver instead and restart "
        "Camaconda: https://www.teledynevisionsolutions.com/products/flycapture-sdk/ "
        "(needs a free account)\n"
        "For FlyCapture2 USB, choose the PGRUSBCam camera driver. Leave the USB "
        "controller driver unchanged on shared ports. Test streaming in FlyCap2, "
        "then close it. Check Advanced → Debug → Camera diagnostics for driver details.\n"
        "Without a Teledyne account: Camaconda's built-in Aravis support works with the "
        "WinUSB driver of Windows instead. If the camera has no driver, the camera "
        "dropdown offers 'Install USB driver'. See 'Aravis' in the README.\n"
        "The README section 'Vendor SDKs and drivers' has the details."
    )
    max_power_allowed_percent = settings.MAX_POWER_ALLOWED_PERCENT
    power_warning_enabled = settings.POWER_WARNING_ENABLED
    power_messages_enabled = settings.POWER_MESSAGES_ENABLED
    exposure_unit = "µs"
    gain_unit = "dB"
    prefer_device_path = True
    # waiting, in transfer and being exposed: these still have the old exposure
    control_settling_frames = 3
    device_name_hints = settings.DEVICE_NAME_HINTS
    pixel_size_um = settings.PIXEL_SIZE_UM

    def __init__(
        self,
        device_idx: int = 0,
        exposure_us: float | None = None,
        gain_db: float | None = settings.DEFAULT_GAIN_DB,
        disable_auto: bool = settings.SWITCH_OFF_AUTOMATICS,
        timeout_ms: int = settings.FRAME_TIMEOUT_MS,
    ) -> None:
        self.expected_serial = ""
        self.device_idx = device_idx
        self.exposure_us = exposure_us
        self.gain_db = gain_db
        self.disable_auto = disable_auto
        self.timeout_ms = timeout_ms
        self._backend: SpinnakerBackend | None = None

    @classmethod
    def list_sources(cls) -> list[Source]:
        names = _connected_names()
        return [
            Source(
                f"{POINTGREY_PREFIX}sn:{serial}"
                if serial
                else f"{POINTGREY_PREFIX}{i}",
                f"{name} ({cls.type_name})",
            )
            for i, name in enumerate(names)
            for serial in [name.rpartition(" SN ")[2]]
        ]

    @classmethod
    def missing_software(cls) -> str | None:
        try:
            backend_class()
        except (ImportError, ValueError):
            return "Spinnaker + PySpin or FlyCapture2"
        return None

    @classmethod
    def has_camera(cls) -> bool:
        if cls.missing_software() is not None:
            return True  # nothing to ask: the entry says what to install
        return try_call(lambda: bool(backend_class().camera_names()), True)

    @classmethod
    def from_key(cls, key: str) -> Camera | None:
        if key.startswith("pointgrey:sn:"):
            camera = cls()
            camera.expected_serial = key.removeprefix("pointgrey:sn:")
            return camera
        if key.startswith(POINTGREY_PREFIX):
            index = int(key[len(POINTGREY_PREFIX) :])
            names = list_spinnaker_cameras()
            if len(names) > 1:
                raise ConnectionError(
                    "Select a PointGrey SDK entry with a unique serial number."
                )
            camera = cls(device_idx=index)
            if names and index == 0:
                camera.expected_serial = names[0].rpartition(" SN ")[2]
            return camera
        return None

    @classmethod
    def from_video_device(cls, index: int, name: str) -> Camera | None:
        if not any(hint in name.casefold() for hint in cls.device_name_hints):
            return None
        videos = [
            n
            for n in list_video_devices()
            if any(h in n.casefold() for h in cls.device_name_hints)
        ]
        cameras = list_spinnaker_cameras()
        if len(videos) > 1 or len(cameras) > 1:
            raise ConnectionError(
                "Multiple PointGrey devices. Select the SDK entry by serial number."
            )
        camera = cls()
        if cameras:
            camera.expected_serial = cameras[0].rpartition(" SN ")[2]
        return camera

    def open(self) -> None:
        backend = backend_class()()
        if self.expected_serial:
            matches = [
                i
                for i, name in enumerate(backend.camera_names())
                if name.rpartition(" SN ")[2] == self.expected_serial
            ]
            if len(matches) != 1:
                raise ConnectionError(
                    f"Cannot uniquely locate PointGrey SN {self.expected_serial}"
                )
            self.device_idx = matches[0]
        backend.expected_serial = self.expected_serial
        self._backend = backend
        backend.open(self.device_idx, self.disable_auto, self.requested_bit_depth >= 16)
        if self.expected_serial and str(backend.serial_number) != self.expected_serial:
            self.close()
            raise ConnectionError(
                "PointGrey serial changed while opening. Refresh the camera list."
            )
        self.full_scale = backend.full_scale
        self.bit_depths = backend.bit_depths
        self.raw_calibration_suffix = "mono8" if backend.full_scale == 255 else ""
        self.serial_number = backend.serial_number
        if settings.PIXEL_SIZE_UM is None:
            # the SDKs don't report the pitch; a size remembered in the GUI still wins
            self.pixel_size_um = known_pixel_size_um(backend.model)
        if self.exposure_us is not None:
            try_call(lambda: backend.set_exposure_us(float(self.exposure_us)))
        if self.gain_db is not None:
            try_call(lambda: backend.set_gain_db(float(self.gain_db)))

    def set_exposure(self, value: float) -> None:
        if self._backend is not None:
            self._backend.set_exposure_us(value)

    def actual_exposure(self) -> float | None:
        return self._backend.exposure_us() if self._backend is not None else None

    def actual_gain(self) -> float | None:
        return self._backend.gain_db() if self._backend is not None else None

    def exposure_limits(self) -> tuple[float, float] | None:
        return self._backend.exposure_limits_us if self._backend is not None else None

    def gain_limits(self) -> tuple[float, float] | None:
        return self._backend.gain_limits_db if self._backend is not None else None

    def set_gain(self, value: float) -> None:
        if self._backend is not None:
            self._backend.set_gain_db(value)

    def read(self) -> np.ndarray | None:
        if self._backend is None:
            return None
        frame = self._backend.read(self.timeout_ms)
        expected = np.uint8 if self._backend.full_scale == 255 else np.uint16
        if frame is not None and (frame.ndim != 2 or frame.dtype != expected):
            raise ValueError(
                f"Point Grey expected monochrome {np.dtype(expected)}, "
                f"received {frame.shape} {frame.dtype}"
            )
        return frame

    def is_connected(self) -> bool:
        return self._backend is not None and self._backend.is_connected()

    def close(self) -> None:
        if self._backend is not None:
            self._backend.close()
        self._backend = None

    @property
    def description(self) -> str:
        backend = self._backend
        if backend is None:
            return f"{self.type_name} camera (index {self.device_idx})"
        model = f" {backend.model}" if backend.model else ""
        return (
            f"{self.type_name} camera{model} (index {self.device_idx}, {backend.name})"
        )


def list_spinnaker_cameras() -> list[str]:
    """Model names of the connected cameras; empty without PySpin/FlyCapture2."""
    return try_call(_connected_names, [])


def flycapture_diagnostics() -> str:
    """Report Windows USB bindings and FlyCapture2 visibility without opening cameras."""
    from cameras.flir_pointgrey.flycapture import diagnostic_summary

    lines = ["Point Grey USB / FlyCapture2 (Windows)"]
    try:
        devices = windows_usb_drivers(PointGreyCamera.usb_vendor_ids)
    except OSError as error:
        lines.append(f"USB check failed. {error}")
    else:
        if not devices:
            lines.append(
                "No Point Grey USB device listed by Windows. Check power, cable "
                "and port. A dedicated PGRxHCI controller can hide USB entries."
            )
        for device in devices:
            lines.append(f"USB present: {device.instance}")
            lines.append(f"Driver service: {device.service or 'not reported'}")
            if device.problem == 28:
                lines.append("Code 28: driver missing. Install the camera driver.")
            elif device.problem:
                lines.append(f"Device Manager problem code {device.problem}.")
            elif device.problem is None:
                lines.append("Device Manager status unavailable.")
            elif (device.service or "").lower() != "pgrusbcam":
                lines.append(
                    "For standard FlyCapture2 USB, check PGRUSBCam in DriverControlGUI. "
                    "Other backends can require a different driver."
                )
    lines.append(f"FlyCapture2: {diagnostic_summary()}")
    return "\n".join(lines)


def known_pixel_size_um(model: str) -> float | None:
    """Pitch from settings.KNOWN_PIXEL_SIZES_UM for the sensor code in ``model``."""
    # whole code only: "123S6" must not match "23S6"
    match = re.search(r"-(\d+[A-Z]\d+)[A-Z]*\b", model)
    return settings.KNOWN_PIXEL_SIZES_UM.get(match.group(1)) if match else None


# --- Private helpers ---


def _connected_names() -> list[str]:
    """Like ``list_spinnaker_cameras``, but SDK errors are raised."""
    try:
        cls = backend_class()
    except (ImportError, ValueError):
        return []
    return cls.camera_names()
