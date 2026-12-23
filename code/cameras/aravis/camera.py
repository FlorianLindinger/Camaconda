"""Camaconda source for standard GigE Vision and USB3 Vision cameras."""

import ctypes as ct

import numpy as np

from cameras.aravis.native import (
    NETWORK_PROTOCOL,
    AravisError,
    Capture,
    Device,
    runtime,
)
from cameras.base import Source, register_camera, try_call
from cameras.flir_pointgrey.camera import known_pixel_size_um
from cameras.sdk_camera import SdkCamera


@register_camera
class AravisCamera(SdkCamera):
    type_name = "Aravis"
    key_prefix = "aravis:"
    tested_on_hardware = True
    # waiting, in transfer and being exposed: these still have the old exposure
    control_settling_frames = 3
    install_hint = "the bundled 64-bit Windows Aravis runtime"

    def __init__(self, device_id: str = "") -> None:
        super().__init__()
        self.device_id = device_id
        self._capture: Capture | None = None

    @classmethod
    def sdk_installed(cls) -> bool:
        return try_call(runtime) is not None

    @classmethod
    def list_sources(cls) -> list[Source]:
        return _sources(runtime().discover_unless_busy()) if cls.sdk_installed() else []

    @classmethod
    def list_network_sources(cls) -> list[Source]:
        if not cls.sdk_installed():
            return []
        found = runtime().discover(network=True)
        return _sources([d for d in found if d.protocol == NETWORK_PROTOCOL])

    def open(self) -> None:
        api = runtime()
        device = None
        for network in (False, True):  # the network search is slow
            found = api.discover(network=network)
            device = next((item for item in found if item.id == self.device_id), None)
            if device is not None:
                break
        if device is None:
            raise ConnectionError(
                "The selected Aravis camera is unavailable. Refresh the list."
            )
        self._open_device(device)

    def _open_device(self, device: Device) -> None:
        api = runtime()
        capture = Capture(api, device)
        self._capture = capture
        self.model = device.model
        self.pixel_size_um = known_pixel_size_um(device.model)
        self.serial_number = capture.serial or None
        lib, camera = api.lib, capture.camera
        try:
            formats = api.formats(camera)
            if not self._set_mono_format(
                formats,
                lambda name: api.checked(
                    lib.arv_camera_set_pixel_format_from_string, camera, name.encode()
                ),
            ):
                raise AravisError(
                    f"Aravis needs an unpacked monochrome format. Available: {', '.join(formats)}"
                )
            # Continuous acquisition with no external trigger, like the other live sources.
            api.checked(lib.arv_camera_set_acquisition_mode, camera, 0)
            try_call(lambda: api.checked(lib.arv_camera_clear_triggers, camera))
            try_call(
                lambda: api.checked(lib.arv_camera_set_exposure_time_auto, camera, 0)
            )
            try_call(lambda: api.checked(lib.arv_camera_set_gain_auto, camera, 0))
            for name in (b"GammaEnable", b"GammaEnabled"):  # linear response
                try_call(
                    lambda name=name: api.checked(
                        lib.arv_camera_set_boolean, camera, name, 0
                    )
                )
            self._exposure_limits = self._bounds(
                lib.arv_camera_get_exposure_time_bounds
            )
            self._gain_limits = self._bounds(lib.arv_camera_get_gain_bounds)
            capture.start()
        except AravisError:
            self.close()
            raise

    def read(self) -> np.ndarray | None:
        return self._capture.read() if self._capture is not None else None

    def actual_exposure(self) -> float | None:
        if self._capture is not None:
            api, camera = self._capture.api, self._capture.camera
            return try_call(
                lambda: api.checked(api.lib.arv_camera_get_exposure_time, camera)
            )
        return None

    def actual_gain(self) -> float | None:
        if self._capture is not None:
            api, camera = self._capture.api, self._capture.camera
            return try_call(lambda: api.checked(api.lib.arv_camera_get_gain, camera))
        return None

    def set_exposure(self, value: float) -> None:
        if self._capture is not None:
            api, camera = self._capture.api, self._capture.camera
            api.checked(api.lib.arv_camera_set_exposure_time, camera, value)

    def set_gain(self, value: float) -> None:
        if self._capture is not None:
            api, camera = self._capture.api, self._capture.camera
            api.checked(api.lib.arv_camera_set_gain, camera, value)

    def is_connected(self) -> bool:
        return self._capture is not None

    def close(self) -> None:
        capture, self._capture = self._capture, None
        if capture is not None:
            capture.close()

    def _bounds(self, function: ct._CFuncPtr) -> tuple[float, float] | None:
        capture = self._capture
        if capture is None:
            return None
        low, high = ct.c_double(), ct.c_double()
        try:
            capture.api.checked(function, capture.camera, ct.byref(low), ct.byref(high))
        except AravisError:
            return None
        return low.value, high.value


# --- Private helpers ---


def _sources(devices: list[Device]) -> list[Source]:
    return [
        Source(
            AravisCamera.key_prefix + device.id,
            f"{device.vendor} {device.model} {device.serial} (Aravis, {device.protocol})",
        )
        for device in devices
        if device.id
    ]
