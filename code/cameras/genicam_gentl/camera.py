"""Any GenICam camera through harvesters and an installed GenTL producer. Untested.

A camera that its vendor's own type (Basler, IDS peak, ...) lists too is left out here.
"""

import os
from pathlib import Path
from typing import Any

import numpy as np

from cameras.base import register_camera, try_call
from cameras.genicam_gentl import settings
from cameras.sdk_camera import SdkCamera, mono_full_scale

GENICAM_PREFIX = "genicam:"


@register_camera
class GenICamCamera(SdkCamera):
    """GenICam camera (USB3 Vision, GigE Vision, ...) through a GenTL producer."""

    type_name = "GenICam"
    sdk_module = "harvesters"
    pip_requirements = (("harvesters", "harvesters==1.4.3"),)
    install_hint = "pip install harvesters + a GenTL producer (.cti)"
    setup_steps = (
        "Install the software of the camera's manufacturer: it brings the driver and a "
        "GenTL producer (a .cti file), e.g. Basler pylon, IDS peak or Vimba X. If the "
        "camera still isn't found, add the .cti file to CTI_FILES in this camera's "
        "settings.py."
    )
    key_prefix = GENICAM_PREFIX
    finds_other_types = True
    pixel_size_um = settings.PIXEL_SIZE_UM
    max_power_allowed_percent = settings.MAX_POWER_ALLOWED_PERCENT
    power_warning_enabled = settings.POWER_WARNING_ENABLED
    power_messages_enabled = settings.POWER_MESSAGES_ENABLED

    def __init__(self, serial: str = ""):
        super().__init__(serial)
        self._harvester: Any = None  # SDK object: the SDK has no type information
        self._acquirer: Any = None

    @classmethod
    def missing_software(cls) -> str | None:
        if not cls.sdk_installed():
            return cls.install_hint
        return None if producer_files() else "a GenTL producer (.cti)"

    @classmethod
    def _find_cameras(cls):
        harvester = _harvester()
        try:
            return [
                (str(info.serial_number), f"{info.vendor} {info.model}".strip())
                for info in harvester.device_info_list
            ]
        finally:
            harvester.reset()

    def open(self) -> None:
        self._require_sdk()
        if not producer_files():
            raise ConnectionError(
                "no GenTL producer (.cti) found: install a camera SDK or set CTI_FILES"
            )
        harvester = _harvester()
        self._harvester = harvester
        acquirer = harvester.create({"serial_number": self.serial})
        self._acquirer = acquirer
        nodes = acquirer.remote_device.node_map
        self.model = str(try_call(lambda: nodes.DeviceModelName.value, ""))
        formats = try_call(lambda: nodes.PixelFormat.symbolics) or ()
        if not self._set_mono_format(
            formats, lambda name: setattr(nodes.PixelFormat, "value", name)
        ):
            self.full_scale = mono_full_scale(
                str(try_call(lambda: nodes.PixelFormat.value, ""))
            )
        if settings.SWITCH_OFF_AUTOMATICS:
            try_call(lambda: setattr(nodes.ExposureAuto, "value", "Off"))
            try_call(lambda: setattr(nodes.GainAuto, "value", "Off"))
        self._exposure_limits = try_call(
            lambda: (float(nodes.ExposureTime.min), float(nodes.ExposureTime.max))
        )
        self._gain_limits = try_call(
            lambda: (float(nodes.Gain.min), float(nodes.Gain.max))
        )
        self._read_pixel_size(lambda name: getattr(nodes, name).value)
        acquirer.start()

    def read(self) -> np.ndarray | None:
        acquirer = self._acquirer
        if acquirer is None:
            return None
        try:
            with acquirer.fetch(timeout=settings.FRAME_TIMEOUT_S) as buffer:
                component = buffer.payload.components[0]
                data = component.data.reshape(component.height, component.width)
                return np.array(data, copy=True)
        except Exception:  # noqa: BLE001 - harvesters raises a timeout without a frame
            return None

    def set_exposure(self, value: float) -> None:
        if self._acquirer is not None:
            self._acquirer.remote_device.node_map.ExposureTime.value = float(value)

    def set_gain(self, value: float) -> None:
        if self._acquirer is not None:
            self._acquirer.remote_device.node_map.Gain.value = float(value)

    def close(self) -> None:
        acquirer, self._acquirer = self._acquirer, None
        harvester, self._harvester = self._harvester, None
        if acquirer is not None:
            try_call(acquirer.stop)
            try_call(acquirer.destroy)
        if harvester is not None:
            try_call(harvester.reset)


def producer_files() -> list[Path]:
    """GenTL producers from settings.CTI_FILES and GENICAM_GENTL64_PATH."""
    files = [Path(path) for path in settings.CTI_FILES]
    for folder in os.environ.get("GENICAM_GENTL64_PATH", "").split(os.pathsep):
        if folder.strip():
            files += sorted(Path(folder.strip()).glob("*.cti"))
    return [path for path in dict.fromkeys(files) if path.is_file()]


# --- Private helpers ---


def _harvester():
    from harvesters.core import Harvester

    harvester = Harvester()
    for path in producer_files():
        harvester.add_file(str(path))
    harvester.update()
    return harvester
