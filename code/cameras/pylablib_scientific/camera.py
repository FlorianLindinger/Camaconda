"""Scientific cameras through pylablib's common camera interface. Untested on hardware.

All families share ``start_acquisition`` / ``read_newest_image`` / ``set_exposure`` (in
seconds); only finding and opening a camera differs.
"""

import sys
from typing import Any

import numpy as np

from cameras.base import register_camera, try_call
from cameras.pylablib_scientific import settings
from cameras.sdk_camera import SdkCamera, float_pair

# The single .exe can only install wheels. pylablib needs pyft232, which has none, so its
# installer would take pylablib 0.4.2 of 2020, which fails with today's NumPy. The
# lightweight package has the same cameras without that requirement.
_PACKAGE = (
    "pylablib-lightweight==1.4.3"
    if getattr(sys, "frozen", False)
    else "pylablib==1.4.5"
)


class PylablibCamera(SdkCamera):
    """One pylablib camera family; subclasses say how to list and open cameras."""

    sdk_module = "pylablib"
    pip_requirements = (("pylablib", _PACKAGE),)
    exposure_unit = "ms"
    gain_unit = None
    pixel_size_um = settings.PIXEL_SIZE_UM
    max_power_allowed_percent = settings.MAX_POWER_ALLOWED_PERCENT
    power_warning_enabled = settings.POWER_WARNING_ENABLED
    power_messages_enabled = settings.POWER_MESSAGES_ENABLED
    family = ""

    def __init__(self, serial: str = ""):
        super().__init__(serial)
        # the families share one calibration folder and number their cameras from 0
        self.serial_number = f"{self.family}:{self.serial}"
        self._camera: Any = None  # SDK object: the SDK has no type information
        self._first_frame: np.ndarray | None = None
        self._bits: int | None = None  # of the chosen color mode

    def open(self) -> None:
        self._require_sdk()
        camera = self._open_camera()
        self._camera = camera
        info = try_call(camera.get_device_info)
        self.model = str(getattr(info, "model", "") or "")
        serial = getattr(info, "serial_number", None)
        if serial:
            self.serial_number = f"{self.family}:{serial}"
        self._exposure_limits = try_call(
            lambda: float_pair(camera.get_exposure_range(), 1e3)  # s -> ms
        )
        if self._ask_pixel_size:
            self._set_pixel_size(try_call(self._reported_pixel_size_um, 0.0))
        camera.start_acquisition()
        camera.wait_for_frame(timeout=settings.FRAME_TIMEOUT_S * 5)
        frame = camera.read_newest_image()
        if frame is None:
            raise ConnectionError(f"{self.type_name} camera sent no frame")
        self._first_frame = np.asarray(frame)
        bits = self._bits or settings.BIT_DEPTH.get(self.family)
        if bits:
            self.full_scale = float(2**bits - 1)
        elif np.issubdtype(self._first_frame.dtype, np.integer):
            self.full_scale = float(np.iinfo(self._first_frame.dtype).max)

    def read(self) -> np.ndarray | None:
        if self._first_frame is not None:
            frame, self._first_frame = self._first_frame, None
            return frame
        camera = self._camera
        if camera is None:
            return None
        if not try_call(
            lambda: camera.wait_for_frame(timeout=settings.FRAME_TIMEOUT_S) or True,
            False,
        ):
            return None
        frame = camera.read_newest_image()
        return None if frame is None else np.array(frame, copy=True)

    def set_exposure(self, value: float) -> None:
        if self._camera is not None:
            self._camera.set_exposure(float(value) / 1e3)

    def close(self) -> None:
        camera, self._camera = self._camera, None
        self._first_frame = None
        if camera is not None:
            try_call(camera.stop_acquisition)
            try_call(camera.close)

    def _open_camera(self):
        raise NotImplementedError

    def _reported_pixel_size_um(self) -> float:
        """Pixel size from the opened camera [µm]; 0 if the family can't tell it."""
        return 0.0


@register_camera
class Uc480Camera(PylablibCamera):
    """Thorlabs DCx / IDS uEye camera (uc480 or ueye driver)."""

    type_name = "Thorlabs DCx / IDS uEye"
    install_hint = "pip install pylablib + ThorCam or the IDS uEye driver"
    usb_vendor_ids = (0x1409,)  # DCx cameras are IDS uEye inside
    setup_url = "https://www.thorlabs.com/software-pages/ThorCam"
    setup_steps = (
        "Thorlabs DCx (DCC1545M, DCC1645C, ...): install ThorCam, it brings the driver.\n"
        "IDS uEye: install IDS Software Suite (not IDS peak) from "
        'https://en.ids-imaging.com/download-ueye.html and set UC480_BACKEND = "ueye" in '
        "this camera's settings.py."
    )
    key_prefix = "uc480:"
    family = "uc480"

    @classmethod
    def _find_cameras(cls):
        from pylablib.devices import uc480

        return [
            (str(info.cam_id), f"{info.model} {info.serial_number}".strip())
            for info in uc480.list_cameras(backend=settings.UC480_BACKEND)
        ]

    def _open_camera(self):
        from pylablib.devices import uc480

        camera = uc480.UC480Camera(
            cam_id=int(self.serial), backend=settings.UC480_BACKEND
        )
        modes = {f"mono{bits}": bits for bits in (8, 10, 12, 16)}
        offered = {
            modes[name]: name
            for name in try_call(camera.get_all_color_modes, [])
            if name in modes
        }
        bits = self.choose_bit_depth(offered)
        self._bits, self.raw_calibration_suffix = None, ""
        if bits is not None and try_call(
            lambda: camera.set_color_mode(offered[bits]) or True, False
        ):
            self._bits = bits
            if bits != settings.BIT_DEPTH["uc480"]:
                self.raw_calibration_suffix = f"mono{bits}"
        return camera

    def _reported_pixel_size_um(self) -> float:
        camera = self._camera
        # the driver counts in 0.01 µm
        return camera.lib.is_GetSensorInfo(camera.hcam).wPixelSize / 100


@register_camera
class HamamatsuCamera(PylablibCamera):
    """Hamamatsu camera through DCAM-API."""

    type_name = "Hamamatsu (DCAM)"
    install_hint = "pip install pylablib + Hamamatsu DCAM-API"
    usb_vendor_ids = (0x0661,)
    setup_url = "https://dcam-api.com/"
    key_prefix = "dcam:"
    family = "dcam"

    @classmethod
    def _find_cameras(cls):
        from pylablib.devices import DCAM

        return [(str(i), "camera") for i in range(DCAM.get_cameras_number())]

    def _open_camera(self):
        from pylablib.devices import DCAM

        return DCAM.DCAMCamera(idx=int(self.serial))

    def _reported_pixel_size_um(self) -> float:
        return float(self._camera.get_attribute_value("IMAGE DETECTOR PIXEL WIDTH"))


@register_camera
class PcoCamera(PylablibCamera):
    """PCO camera through pco.sdk."""

    type_name = "PCO"
    install_hint = "pip install pylablib + pco.sdk"
    setup_url = "https://www.excelitas.com/product/pco-software-development-kits"
    setup_steps = (
        "Install pco.sdk and the driver for the camera's interface (USB, Camera Link, ...): "
        "https://www.excelitas.com/product/pco-interface-drivers"
    )
    key_prefix = "pco:"
    family = "pco"

    @classmethod
    def _find_cameras(cls):
        from pylablib.devices import PCO

        return [(str(i), "camera") for i in range(PCO.get_cameras_number())]

    def _open_camera(self):
        from pylablib.devices import PCO

        return PCO.PCOSC2Camera(idx=int(self.serial))


@register_camera
class AndorCamera(PylablibCamera):
    """Andor sCMOS camera (Zyla, Neo, ...) through Andor SDK3."""

    type_name = "Andor (SDK3)"
    install_hint = "pip install pylablib + Andor SDK3"
    setup_url = "https://andor.oxinst.com/downloads/"
    setup_steps = (
        "Install Andor SDK3 (for sCMOS cameras; SDK2 is for CCD and EMCCD) or Andor Solis "
        "for sCMOS. The downloads need a free account."
    )
    key_prefix = "andor3:"
    family = "andor3"

    @classmethod
    def _find_cameras(cls):
        from pylablib.devices import Andor

        return [(str(i), "camera") for i in range(Andor.get_cameras_number_SDK3())]

    def _open_camera(self):
        from pylablib.devices import Andor

        return Andor.AndorSDK3Camera(idx=int(self.serial))

    def _reported_pixel_size_um(self) -> float:
        return float(self._camera.get_attribute_value("PixelWidth"))
