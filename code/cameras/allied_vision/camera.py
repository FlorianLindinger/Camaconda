"""Allied Vision cameras through vmbpy (Vimba X). Untested on hardware."""

from typing import Any

import numpy as np

from cameras.allied_vision import settings
from cameras.base import register_camera, try_call
from cameras.sdk_camera import (
    SdkCamera,
    best_mono_format,
    float_pair,
    mono_full_scale,
)

ALLIED_PREFIX = "alliedvision:"


@register_camera
class AlliedVisionCamera(SdkCamera):
    """Allied Vision USB3 / GigE / CSI camera; one frame per ``read``."""

    type_name = "Allied Vision"
    sdk_module = "vmbpy"
    pip_requirements = (("vmbpy", "vmbpy"),)
    install_hint = "Vimba X + pip install vmbpy"
    usb_vendor_ids = (0x1AB2,)
    setup_url = "https://www.alliedvision.com/en/products/software/vimba-x-sdk/"
    setup_steps = "Install Vimba X (it brings the camera driver)."
    key_prefix = ALLIED_PREFIX
    pixel_size_um = settings.PIXEL_SIZE_UM
    max_power_allowed_percent = settings.MAX_POWER_ALLOWED_PERCENT
    power_warning_enabled = settings.POWER_WARNING_ENABLED
    power_messages_enabled = settings.POWER_MESSAGES_ENABLED

    def __init__(self, serial: str = ""):
        super().__init__(serial)
        self._system: Any = None  # SDK object: the SDK has no type information
        self._camera: Any = None

    @classmethod
    def _find_cameras(cls):
        from vmbpy import VmbSystem

        with VmbSystem.get_instance() as system:
            return [
                (cam.get_serial() or cam.get_id(), cam.get_model())
                for cam in system.get_all_cameras()
            ]

    def open(self) -> None:
        self._require_sdk()
        from vmbpy import VmbSystem

        # vmbpy works with context managers; enter them here and leave them in close()
        system = VmbSystem.get_instance()
        system.__enter__()
        self._system = system
        cameras = [
            cam
            for cam in system.get_all_cameras()
            if self.serial in (cam.get_serial(), cam.get_id())
        ]
        if not cameras:
            raise ConnectionError(
                f"no Allied Vision camera with serial {self.serial} found"
            )
        camera = cameras[0]
        camera.__enter__()
        self._camera = camera
        self.model = str(try_call(camera.get_model, ""))
        formats = {str(f).split(".")[-1]: f for f in camera.get_pixel_formats()}
        name = best_mono_format(formats) if settings.PREFER_DEEPEST_MONO else "Mono8"
        if name and try_call(
            lambda: camera.set_pixel_format(formats[name]) or True, False
        ):
            self.configured_format = name
            self.full_scale = mono_full_scale(name)
        if settings.SWITCH_OFF_AUTOMATICS:
            try_call(lambda: camera.ExposureAuto.set("Off"))
            try_call(lambda: camera.GainAuto.set("Off"))
        self._exposure_limits = try_call(
            lambda: float_pair(camera.ExposureTime.get_range())
        )
        self._gain_limits = try_call(lambda: float_pair(camera.Gain.get_range()))

    def read(self) -> np.ndarray | None:
        camera = self._camera
        if camera is None:
            return None
        frame = try_call(lambda: camera.get_frame(timeout_ms=settings.FRAME_TIMEOUT_MS))
        if frame is None:
            return None
        image = np.asarray(frame.as_numpy_ndarray())
        return np.array(image[:, :, 0] if image.ndim == 3 else image, copy=True)

    def set_exposure(self, value: float) -> None:
        if self._camera is not None:
            self._camera.ExposureTime.set(float(value))

    def set_gain(self, value: float) -> None:
        if self._camera is not None:
            self._camera.Gain.set(float(value))

    def close(self) -> None:
        camera, self._camera = self._camera, None
        system, self._system = self._system, None
        if camera is not None:
            try_call(lambda: camera.__exit__(None, None, None))
        if system is not None:
            try_call(lambda: system.__exit__(None, None, None))
