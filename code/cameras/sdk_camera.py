"""Shared base for cameras reached through a vendor SDK (one dropdown entry per camera).

A subclass names its SDK (``sdk_module``, ``install_hint``), lists the connected cameras
(``_find_cameras``) and implements ``open``/``read``/``close``. Source keys are
``<key_prefix><serial number>``, so a camera keeps its entry when the USB order changes.
"""

import math
from collections.abc import Callable, Iterable
from typing import ClassVar, SupportsFloat

from cameras.base import Camera, Source, module_available, try_call

#: Unpacked mono pixel formats (GenICam names) and their bits per pixel.
MONO_FORMATS = {"Mono8": 8, "Mono10": 10, "Mono12": 12, "Mono14": 14, "Mono16": 16}


class SdkCamera(Camera):
    """A camera found through a vendor SDK. Not registered itself."""

    tested_on_hardware = False
    exposure_unit = "µs"
    gain_unit = "dB"
    control_settling_frames = 3
    #: Python module that must be importable, e.g. "pypylon".
    sdk_module: ClassVar[str] = ""
    #: What to install, shown in the dropdown and the error message.
    install_hint: ClassVar[str] = ""
    #: Start of this type's source keys, e.g. "basler:".
    key_prefix: ClassVar[str] = ""

    def __init__(self, serial: str = ""):
        self.serial = serial
        self.serial_number = self.serial or None
        self.model = ""
        self._exposure_limits: tuple[float, float] | None = None
        self._gain_limits: tuple[float, float] | None = None
        self._ask_pixel_size = self.pixel_size_um is None  # not set in settings.py

    @classmethod
    def sdk_installed(cls) -> bool:
        return module_available(cls.sdk_module)

    @classmethod
    def missing_software(cls) -> str | None:
        return None if cls.sdk_installed() else cls.install_hint

    @classmethod
    def list_sources(cls) -> list[Source]:
        if not cls.sdk_installed():
            return []
        return [
            Source(f"{cls.key_prefix}{serial}", f"{model} {serial} ({cls.type_name})")
            for serial, model in cls._find_cameras()
        ]

    @classmethod
    def from_key(cls, key: str) -> "Camera | None":
        if cls.key_prefix and key.startswith(cls.key_prefix):
            return cls(key[len(cls.key_prefix) :])
        return None

    @classmethod
    def _find_cameras(cls) -> list[tuple[str, str]]:
        """(serial number, model) of every connected camera.

        An error is logged and shown in the camera diagnostics.
        """
        raise NotImplementedError

    def exposure_limits(self) -> tuple[float, float] | None:
        return self._exposure_limits

    def gain_limits(self) -> tuple[float, float] | None:
        return self._gain_limits

    def _set_mono_format(
        self, available: Iterable[str], apply: Callable[[str], object]
    ) -> bool:
        """Switch to the mono format for ``requested_bit_depth``; True if it worked.

        Parameters
        ----------
        available
            Names of the pixel formats the camera offers.
        apply
            Sends a format name to the camera; raises if that fails.
        """
        names = {MONO_FORMATS[name]: name for name in available if name in MONO_FORMATS}
        bits = self.choose_bit_depth(names)
        self.raw_calibration_suffix = ""
        if bits is None or not try_call(lambda: apply(names[bits]) or True, False):
            return False
        self.configured_format = names[bits]
        self.full_scale = mono_full_scale(names[bits])
        # backgrounds and limits are in camera counts: separate ones for each depth
        # (the deepest keeps the folder without a suffix)
        if bits != self.bit_depths[-1]:
            self.raw_calibration_suffix = f"mono{bits}"
        return True

    def _read_pixel_size(self, read: Callable[[str], SupportsFloat]) -> None:
        """Take the pixel size from the camera unless its settings.py sets one.

        Parameters
        ----------
        read
            Returns the value of a GenICam feature by name; raises if it is missing.
        """
        if not self._ask_pixel_size:
            return
        # the sensor's own pixels [µm]: binned or skipped ones are larger in the image
        size = try_call(lambda: float(read("SensorPixelWidth")), 0.0)
        for name in ("BinningHorizontal", "DecimationHorizontal"):
            size *= max(try_call(lambda name=name: float(read(name)), 1.0), 1.0)
        self._set_pixel_size(size)

    def _set_pixel_size(self, size_um: float) -> None:
        """Use a size the camera reported; cameras without a value may report 0."""
        valid = math.isfinite(size_um) and size_um > 0
        self.pixel_size_um = size_um if valid else None

    def _require_sdk(self):
        """Import the SDK module or explain what to install."""
        if not self.sdk_installed():
            raise ConnectionError(f"{self.type_name} needs {self.install_hint}")

    @property
    def description(self) -> str:
        model = f" {self.model}" if self.model else ""
        return f"{self.type_name}{model} (serial {self.serial_number or '?'})"


def mono_full_scale(pixel_format: str) -> float:
    """Raw value of a saturated pixel for a GenICam mono format, e.g. 4095 for Mono12."""
    digits = "".join(ch for ch in pixel_format if ch.isdigit())
    bits = int(digits) if digits else 8
    return float(2**bits - 1)


def float_pair(values: Iterable[float], scale: float = 1.0) -> tuple[float, float]:
    """(low, high) from an SDK's range object or sequence, times ``scale``."""
    low, high = values
    return float(low) * scale, float(high) * scale
