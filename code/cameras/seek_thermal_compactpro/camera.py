"""Seek Thermal CompactPRO over USB (pyusb), ported from libseek-thermal (MIT)."""

import struct
from typing import Any

import numpy as np

from cameras.base import Camera, Source, register_camera, try_call
from cameras.seek_thermal_compactpro import settings

SEEK_KEY = "seek"

_RAW_WIDTH, _RAW_HEIGHT = 342, 260
_RAW_WORDS = _RAW_WIDTH * _RAW_HEIGHT
_CHUNK_BYTES = 13680
_ROI = (slice(4, 244), slice(1, 321))  # rows, columns of the 320 x 240 image

# vendor request codes
_TARGET_PLATFORM = 84
_SET_OPERATION_MODE = 60
_GET_FIRMWARE_INFO = 78
_READ_CHIP_ID = 54
_SET_FACTORY_SETTINGS_FEATURES = 86
_GET_FACTORY_SETTINGS = 88
_SET_FIRMWARE_INFO_FEATURES = 85
_SET_IMAGE_PROCESSING_MODE = 62
_START_GET_IMAGE_TRANSFER = 83
_OUT, _IN = 0x41, 0xC1  # vendor request to/from interface 0

# frame ids in word 2 of each frame
_FRAME_IMAGE = 3
_FRAME_SHUTTER = 1  # flat field reference (shutter closed)
_FRAME_FIRST = 4  # first frame after start: shows the dead pixels


@register_camera
class SeekCamera(Camera):
    type_name = "Seek Thermal CompactPRO"
    tested_on_hardware = False
    pip_requirements = (
        ("usb", "pyusb==1.3.1"),
        ("libusb", "libusb==1.0.29.post7"),  # newer ones need Python 3.11
    )
    usb_vendor_ids = (0x289D,)
    setup_url = "https://zadig.akeo.ie/"
    setup_steps = (
        "Plug in the camera and choose 'Install USB driver' in the camera dropdown. If it "
        "is not listed, use Zadig: turn on Options > List "
        "All Devices, pick the device with USB ID 289D:0011, choose WinUSB and click "
        "Replace Driver (or Install Driver)."
    )
    max_power_allowed_percent = settings.MAX_POWER_ALLOWED_PERCENT
    power_warning_enabled = settings.POWER_WARNING_ENABLED
    power_messages_enabled = settings.POWER_MESSAGES_ENABLED
    pixel_size_um = settings.PIXEL_SIZE_UM
    zero_level = settings.ZERO_LEVEL
    full_scale = settings.FULL_SCALE

    def __init__(self):
        self._device: Any = None  # pyusb device: pyusb has no type information
        self._flat_field: np.ndarray | None = None
        self._dead: np.ndarray | None = None

    @classmethod
    def list_sources(cls) -> list[Source]:
        if cls.missing_packages() or _find_device() is None:
            return []
        return [Source(SEEK_KEY, "Seek Thermal CompactPRO (USB, needs pyusb + WinUSB)")]

    @classmethod
    def from_key(cls, key: str) -> Camera | None:
        return cls() if key == SEEK_KEY else None

    def open(self) -> None:
        device = _find_device()
        if device is None:
            raise ConnectionError(
                "no Seek CompactPRO found (plugged in? WinUSB driver installed?)"
            )
        self._device = device
        try_call(device.set_configuration)
        self._initialize()
        frame = self._read_frame()
        if frame is None or _frame_id(frame) != _FRAME_FIRST:
            self._initialize()  # the first frame sometimes comes incomplete
            frame = self._read_frame()
        if frame is None:
            raise ConnectionError("the Seek camera sends no frames")
        if settings.FIX_DEAD_PIXELS:
            self._dead = _dead_pixel_mask(frame[_ROI].astype(np.float32))

    def read(self) -> np.ndarray | None:
        for _ in range(40):  # skip shutter and status frames
            frame = self._read_frame()
            if frame is None:
                return None
            frame_id = _frame_id(frame)
            if frame_id == _FRAME_SHUTTER:
                self._flat_field = frame[_ROI].astype(np.int32)
            elif frame_id == _FRAME_IMAGE:
                image = frame[_ROI].astype(np.int32)
                if self._flat_field is not None:
                    image = image + settings.ZERO_LEVEL - self._flat_field
                image = np.clip(image, 0, 65535).astype(np.uint16)
                return (
                    _fix_pixels(image, self._dead) if self._dead is not None else image
                )
        return None

    def is_connected(self) -> bool:
        return self._device is not None

    def close(self) -> None:
        if self._device is not None:
            for _ in range(3):
                try_call(lambda: self._set(_SET_OPERATION_MODE, b"\x00\x00"))
            import usb.util

            try_call(lambda: usb.util.dispose_resources(self._device))
        self._device = None

    def _set(self, request: int, data: bytes) -> None:
        self._device.ctrl_transfer(_OUT, request, 0, 0, data, settings.USB_TIMEOUT_MS)

    def _get(self, request: int, length: int) -> bytes:
        return self._device.ctrl_transfer(
            _IN, request, 0, 0, length, settings.USB_TIMEOUT_MS
        )

    def _initialize(self):
        try:
            self._set(_TARGET_PLATFORM, b"\x01")
        except Exception:  # noqa: BLE001  # not closed properly last time: reset and retry
            for _ in range(3):
                try_call(lambda: self._set(_SET_OPERATION_MODE, b"\x00\x00"))
            self._set(_TARGET_PLATFORM, b"\x01")
        self._set(_SET_OPERATION_MODE, b"\x00\x00")
        self._get(_GET_FIRMWARE_INFO, 4)
        self._get(_READ_CHIP_ID, 12)
        self._set(_SET_FACTORY_SETTINGS_FEATURES, bytes([0x06, 0, 0x08, 0, 0, 0]))
        self._get(_GET_FACTORY_SETTINGS, 12)
        self._set(_SET_FIRMWARE_INFO_FEATURES, bytes([0x17, 0]))
        self._get(_GET_FIRMWARE_INFO, 64)
        self._set(_SET_FACTORY_SETTINGS_FEATURES, bytes([0x01, 0, 0, 0x06, 0, 0]))
        self._get(_GET_FACTORY_SETTINGS, 2)
        self._set(_SET_FACTORY_SETTINGS_FEATURES, bytes([0x01, 0, 0x01, 0x06, 0, 0]))
        self._get(_GET_FACTORY_SETTINGS, 2)
        for address in range(0, 2560, 32):
            low, high = struct.pack("<H", address)
            self._set(_SET_FACTORY_SETTINGS_FEATURES, bytes([0x20, 0, low, high, 0, 0]))
            self._get(_GET_FACTORY_SETTINGS, 64)
        self._set(_SET_FIRMWARE_INFO_FEATURES, bytes([0x15, 0]))
        self._get(_GET_FIRMWARE_INFO, 64)
        self._set(_SET_IMAGE_PROCESSING_MODE, b"\x08\x00")
        self._set(_SET_OPERATION_MODE, b"\x01\x00")

    def _read_frame(self):
        """One raw 342 x 260 frame (uint16) or None."""
        try:
            self._set(_START_GET_IMAGE_TRANSFER, struct.pack("<I", _RAW_WORDS))
            data = bytearray()
            while len(data) < _RAW_WORDS * 2:
                data += self._device.read(0x81, _CHUNK_BYTES, settings.USB_TIMEOUT_MS)
        except Exception:  # noqa: BLE001  # USB error/timeout: no frame this time
            return None
        words = np.frombuffer(bytes(data[: _RAW_WORDS * 2]), dtype="<u2")
        return words.reshape(_RAW_HEIGHT, _RAW_WIDTH)


# --- Private helpers ---


def _frame_id(frame: np.ndarray) -> int:
    return int(frame.flat[2])


def _dead_pixel_mask(first_frame: np.ndarray) -> np.ndarray | None:
    """libseek's rule: pixels far below the histogram peak of the first frame are dead."""
    values = first_frame[first_frame > 0]
    if values.size == 0:
        return None
    histogram, edges = np.histogram(values, bins=0x4000, range=(0, 0x4000))
    peak = edges[int(np.argmax(histogram))]
    threshold = peak - (first_frame.max() - peak)
    mask = first_frame < threshold
    return mask if mask.any() else None


def _fix_pixels(image: np.ndarray, mask: np.ndarray) -> np.ndarray:
    """Replace masked pixels by the mean of their unmasked 4-neighbors."""
    fixed = image.astype(np.float32)
    fixed[mask] = np.nan
    padded = np.pad(fixed, 1, constant_values=np.nan)
    neighbors = np.stack(
        [padded[:-2, 1:-1], padded[2:, 1:-1], padded[1:-1, :-2], padded[1:-1, 2:]]
    )
    with np.errstate(all="ignore"):
        means = np.nanmean(neighbors, axis=0)
    fixed[mask] = means[mask]
    return np.nan_to_num(fixed, nan=float(np.nanmedian(fixed))).astype(np.uint16)


def _find_device():
    try:
        import usb.core  # pip install pyusb libusb
    except ImportError as e:
        raise ImportError("pyusb is missing: pip install pyusb libusb") from e
    backend = _libusb_backend()
    return usb.core.find(
        idVendor=settings.USB_VENDOR_ID,
        idProduct=settings.USB_PRODUCT_ID,
        backend=backend,
    )


def _libusb_backend():
    """pyusb backend using the libusb DLL from the ``libusb`` pip package if available."""
    try:
        import libusb
        import usb.backend.libusb1

        def dll_path(_name: str) -> str:
            return libusb.dll._name

        return usb.backend.libusb1.get_backend(find_library=dll_path)
    except Exception:  # noqa: BLE001
        return None  # pyusb searches the system
