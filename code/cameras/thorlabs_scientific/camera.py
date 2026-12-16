"""Thorlabs scientific cameras through thorlabs_tsi_sdk. Untested on hardware.

The camera reports its bit depth and pixel size, so the % scale and the ruler are set
automatically.
"""

import os
import threading
from typing import Any

import numpy as np

from cameras.base import register_camera, try_call
from cameras.sdk_camera import SdkCamera, float_pair
from cameras.thorlabs_scientific import settings

THORLABS_PREFIX = "thorlabs:"


@register_camera
class ThorlabsScientificCamera(SdkCamera):
    """Thorlabs Zelux / Kiralux / Quantalux camera, free-running (software trigger)."""

    type_name = "Thorlabs scientific"
    sdk_module = "thorlabs_tsi_sdk"
    install_hint = "ThorCam + thorlabs_tsi_sdk"
    usb_vendor_ids = (0x1313,)  # also Thorlabs power meters etc.
    setup_url = (
        "https://www.thorlabs.com/software_pages/ViewSoftwarePage.cfm?Code=ThorCam"
    )
    setup_steps = (
        "1. Install ThorCam (it brings the driver and the SDK).\n"
        "2. In ThorCam's install folder, unzip 'Scientific Camera Interfaces' and install "
        "the Python package from 'SDK/Python Toolkit' into Camaconda's Python:\n"
        "   python -m pip install <path to thorlabs_tsi_camera_python_sdk_package.zip>\n"
        "3. If the camera still isn't found, set DLL_DIR in this camera's settings.py "
        "to the SDK folder 'SDK/Native Toolkit/dlls/Native_64_lib'."
    )
    key_prefix = THORLABS_PREFIX
    max_power_allowed_percent = settings.MAX_POWER_ALLOWED_PERCENT
    power_warning_enabled = settings.POWER_WARNING_ENABLED
    power_messages_enabled = settings.POWER_MESSAGES_ENABLED

    def __init__(self, serial: str = ""):
        super().__init__(serial)
        self._camera: Any = None  # SDK object: the SDK has no type information

    @classmethod
    def _find_cameras(cls):
        with _SDK_LOCK:
            sdk = _sdk()
            return [(serial, "camera") for serial in sdk.discover_available_cameras()]

    def open(self) -> None:
        self._require_sdk()
        with _SDK_LOCK:
            camera = _sdk().open_camera(self.serial)
        self._camera = camera
        self.model = str(try_call(lambda: camera.model, ""))
        self.full_scale = float(2 ** int(camera.bit_depth) - 1)
        self.pixel_size_um = try_call(lambda: float(camera.sensor_pixel_width_um))
        self._exposure_limits = try_call(
            lambda: float_pair(camera.exposure_time_range_us)
        )
        gain_range = try_call(lambda: camera.gain_range)
        if gain_range is not None and gain_range[1] > gain_range[0]:
            self._gain_limits = try_call(
                lambda: float_pair(map(camera.convert_gain_to_decibels, gain_range))
            )
        camera.frames_per_trigger_zero_for_unlimited = 0
        camera.image_poll_timeout_ms = settings.FRAME_TIMEOUT_MS
        camera.arm(2)
        camera.issue_software_trigger()

    def read(self) -> np.ndarray | None:
        camera = self._camera
        if camera is None:
            return None
        frame = camera.get_pending_frame_or_null()
        if frame is None:
            return None
        height = camera.image_height_pixels
        width = camera.image_width_pixels
        return np.array(frame.image_buffer, copy=True).reshape(height, width)

    def set_exposure(self, value: float) -> None:
        if self._camera is not None:
            self._camera.exposure_time_us = round(value)

    def set_gain(self, value: float) -> None:
        if self._camera is not None and self._gain_limits is not None:
            self._camera.gain = self._camera.convert_decibels_to_gain(float(value))

    def close(self) -> None:
        camera, self._camera = self._camera, None
        if camera is not None:
            try_call(camera.disarm)
            try_call(camera.dispose)


# --- Private helpers ---

# The TSI SDK may only be opened once per process: share it between list and cameras.
_SDK_LOCK = threading.Lock()
_SDK_INSTANCE: list[Any] = []  # the one TLCameraSDK, once opened


def _sdk():
    if not _SDK_INSTANCE:
        if settings.DLL_DIR and hasattr(os, "add_dll_directory"):
            os.add_dll_directory(settings.DLL_DIR)
            os.environ["PATH"] = settings.DLL_DIR + os.pathsep + os.environ["PATH"]
        from thorlabs_tsi_sdk.tl_camera import TLCameraSDK

        _SDK_INSTANCE.append(TLCameraSDK())
    return _SDK_INSTANCE[0]
