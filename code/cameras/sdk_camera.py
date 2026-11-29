"""Shared base for cameras reached through a vendor SDK (one dropdown entry per camera).

A subclass names its SDK (``sdk_module``, ``install_hint``), lists the connected cameras
(``_find_cameras``) and implements ``open``/``read``/``close``. Source keys are
``<key_prefix><serial number>``, so a camera keeps its entry when the USB order changes.
"""

from collections.abc import Iterable
from typing import ClassVar

from cameras.base import Camera, Source, module_available, try_call

#: Mono pixel formats from the deepest to the shallowest (GenICam names).
MONO_FORMATS = ("Mono16", "Mono14", "Mono12", "Mono10", "Mono8")


class SdkCamera(Camera):
    """A camera found through a vendor SDK. Not registered itself."""

    tested_on_hardware = False
    exposure_unit = "µs"
    gain_unit = "dB"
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
        cameras = try_call(cls._find_cameras) or []
        return [
            Source(f"{cls.key_prefix}{serial}", f"{model} {serial} ({cls.type_name})")
            for serial, model in cameras
        ]

    @classmethod
    def from_key(cls, key: str) -> "Camera | None":
        if cls.key_prefix and key.startswith(cls.key_prefix):
            return cls(key[len(cls.key_prefix) :])
        return None

    @classmethod
    def _find_cameras(cls) -> list[tuple[str, str]]:
        """(serial number, model) of every connected camera."""
        raise NotImplementedError

    def exposure_limits(self) -> tuple[float, float] | None:
        return self._exposure_limits

    def gain_limits(self) -> tuple[float, float] | None:
        return self._gain_limits

    def _require_sdk(self):
        """Import the SDK module or explain what to install."""
        if not self.sdk_installed():
            raise ConnectionError(f"{self.type_name} needs {self.install_hint}")

    @property
    def description(self) -> str:
        model = f" {self.model}" if self.model else ""
        return f"{self.type_name}{model} (serial {self.serial or '?'})"


def mono_full_scale(pixel_format: str) -> float:
    """Raw value of a saturated pixel for a GenICam mono format, e.g. 4095 for Mono12."""
    digits = "".join(ch for ch in pixel_format if ch.isdigit())
    bits = int(digits) if digits else 8
    return float(2**bits - 1)


def float_pair(values: Iterable[float], scale: float = 1.0) -> tuple[float, float]:
    """(low, high) from an SDK's range object or sequence, times ``scale``."""
    low, high = values
    return float(low) * scale, float(high) * scale


def best_mono_format(available: Iterable[str]) -> str | None:
    """The deepest mono format among ``available`` (names), None if there is none."""
    names = set(available)
    return next((name for name in MONO_FORMATS if name in names), None)
