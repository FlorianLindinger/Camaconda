"""Basler cameras through pypylon. Untested on hardware: written from Basler's docs."""

from typing import Any

import numpy as np

from cameras.base import register_camera, try_call
from cameras.basler import settings
from cameras.sdk_camera import SdkCamera, mono_full_scale

BASLER_PREFIX = "basler:"


@register_camera
class BaslerCamera(SdkCamera):
    """Basler USB3 / GigE camera. Newest frame only; auto exposure and gain off."""

    type_name = "Basler"
    sdk_module = "pypylon"
    pip_requirements = (("pypylon", "pypylon==26.11"),)
    install_hint = "pip install pypylon"
    usb_vendor_ids = (0x2676,)
    setup_url = "https://www.baslerweb.com/en/software/pylon/"
    setup_steps = (
        "USB cameras: install the pylon Software Suite with USB support (it brings the "
        "camera driver)."
    )
    key_prefix = BASLER_PREFIX
    pixel_size_um = settings.PIXEL_SIZE_UM
    max_power_allowed_percent = settings.MAX_POWER_ALLOWED_PERCENT
    power_warning_enabled = settings.POWER_WARNING_ENABLED
    power_messages_enabled = settings.POWER_MESSAGES_ENABLED

    def __init__(self, serial: str = ""):
        super().__init__(serial)
        self._camera: Any = None  # SDK object: the SDK has no type information

    @classmethod
    def _find_cameras(cls):
        from pypylon import pylon

        devices = pylon.TlFactory.GetInstance().EnumerateDevices()
        return [(d.GetSerialNumber(), d.GetModelName()) for d in devices]

    def open(self) -> None:
        self._require_sdk()
        from pypylon import pylon

        factory = pylon.TlFactory.GetInstance()
        devices = [
            d for d in factory.EnumerateDevices() if d.GetSerialNumber() == self.serial
        ]
        if not devices:
            raise ConnectionError(f"no Basler camera with serial {self.serial} found")
        camera = pylon.InstantCamera(factory.CreateDevice(devices[0]))
        self._camera = camera
        camera.Open()
        self.model = str(try_call(lambda: camera.DeviceModelName.Value, ""))
        formats = try_call(lambda: camera.PixelFormat.Symbolics) or ()
        if not self._set_mono_format(
            formats, lambda name: setattr(camera.PixelFormat, "Value", name)
        ):
            self.full_scale = mono_full_scale(str(camera.PixelFormat.Value))
        if settings.SWITCH_OFF_AUTOMATICS:
            try_call(lambda: setattr(camera.ExposureAuto, "Value", "Off"))
            try_call(lambda: setattr(camera.GainAuto, "Value", "Off"))
        exposure = self._exposure_node()
        if exposure is not None:
            self._exposure_limits = (float(exposure.Min), float(exposure.Max))
        gain = try_call(lambda: camera.Gain)
        if gain is not None:
            self._gain_limits = try_call(lambda: (float(gain.Min), float(gain.Max)))
        self._read_pixel_size(lambda name: getattr(camera, name).Value)
        camera.StartGrabbing(pylon.GrabStrategy_LatestImageOnly)

    def read(self) -> np.ndarray | None:
        camera = self._camera
        if camera is None or not camera.IsGrabbing():
            return None
        from pypylon import pylon

        result = camera.RetrieveResult(
            settings.FRAME_TIMEOUT_MS, pylon.TimeoutHandling_Return
        )
        if result is None:
            return None
        try:
            if not result.GrabSucceeded():
                return None
            return np.array(result.Array, copy=True)
        finally:
            result.Release()

    def set_exposure(self, value: float) -> None:
        node = self._exposure_node()
        if node is not None:
            node.Value = float(value)

    def set_gain(self, value: float) -> None:
        if self._camera is not None:
            self._camera.Gain.Value = float(value)

    def is_connected(self) -> bool:
        camera = self._camera
        return camera is not None and not try_call(camera.IsCameraDeviceRemoved, True)

    def close(self) -> None:
        camera, self._camera = self._camera, None
        if camera is not None:
            try_call(camera.StopGrabbing)
            try_call(camera.Close)

    def _exposure_node(self):
        """ExposureTime [µs]; older GigE models call it ExposureTimeAbs."""
        camera = self._camera
        if camera is None:
            return None
        for name in ("ExposureTime", "ExposureTimeAbs"):
            node = try_call(lambda name=name: getattr(camera, name))
            if node is not None and try_call(lambda node=node: node.Max) is not None:
                return node
        return None
