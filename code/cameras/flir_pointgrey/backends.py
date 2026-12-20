"""Two ways to reach a PointGrey camera: Spinnaker (PySpin) or the older FlyCapture2.

* PySpin: FLIR's binding for the Spinnaker SDK, a wheel from the Spinnaker download that
  must match the installed Spinnaker version and the Python version.
* FlyCapture2: FLIR's older SDK (still the one for many PointGrey cameras), used through its
  C library with ctypes (flycapture.py), so it works with any Python version.

Spinnaker and FlyCapture2 each bring their own driver; the camera works with the one whose
driver it currently uses. Both backends offer the same small ``SpinnakerBackend`` interface.
"""

from functools import partial
from typing import Any

import numpy as np

from cameras.base import try_call
from cameras.flir_pointgrey import settings


class SpinnakerBackend:
    """One opened camera. ``open`` raises ``ConnectionError`` if there is none."""

    name = ""
    expected_serial = ""

    def verify_serial(self) -> None:
        """Check the selected unit before changing any acquisition settings."""
        if self.expected_serial and str(self.serial_number) != self.expected_serial:
            raise ConnectionError(
                "PointGrey serial changed while opening. Refresh the camera list."
            )

    def __init__(self):
        self.model = ""
        self.serial_number: str | int | None = None
        self.full_scale = 255.0
        self.bit_depths: tuple[int, ...] = ()  # the camera offers, known after open
        self.exposure_limits_us: tuple[float, float] | None = None
        self.gain_limits_db: tuple[float, float] | None = None

    @classmethod
    def available(cls) -> bool:
        raise NotImplementedError

    @classmethod
    def camera_names(cls) -> list[str]:
        """Model names of the connected cameras (index = position in the list)."""
        raise NotImplementedError

    def open(self, index: int, disable_auto: bool, prefer_16_bit: bool) -> None:
        raise NotImplementedError

    def read(self, timeout_ms: int) -> np.ndarray | None:
        raise NotImplementedError

    def set_exposure_us(self, value: float) -> None:
        raise NotImplementedError

    def set_gain_db(self, value: float) -> None:
        raise NotImplementedError

    def exposure_us(self) -> float | None:
        """The exposure in use: the camera rounds to its own steps."""
        raise NotImplementedError

    def gain_db(self) -> float | None:
        raise NotImplementedError

    def is_connected(self) -> bool:
        raise NotImplementedError

    def close(self) -> None:
        raise NotImplementedError


class PySpinBackend(SpinnakerBackend):
    name = "pyspin"

    def __init__(self):
        super().__init__()
        # PySpin objects: the SDK has no type information
        self._pyspin: Any = None
        self._system: Any = None
        self._cam_list: Any = None
        self._cam: Any = None

    @classmethod
    def available(cls) -> bool:
        return _importable("PySpin")

    @classmethod
    def camera_names(cls) -> list[str]:
        import PySpin

        system = PySpin.System.GetInstance()
        cam_list = system.GetCameras()
        try:
            names = []
            for i in range(cam_list.GetSize()):
                nodemap = cam_list.GetByIndex(i).GetTLDeviceNodeMap()
                node = PySpin.CStringPtr(nodemap.GetNode("DeviceModelName"))
                model = node.GetValue() if PySpin.IsReadable(node) else f"camera {i}"
                serial_node = try_call(
                    lambda nodes=nodemap: PySpin.CStringPtr(
                        nodes.GetNode("DeviceSerialNumber")
                    )
                )
                serial = (
                    serial_node.GetValue()
                    if serial_node is not None and PySpin.IsReadable(serial_node)
                    else ""
                )
                names.append(f"{model} SN {serial}" if serial else model)
            return names
        finally:
            cam_list.Clear()
            system.ReleaseInstance()

    def open(self, index: int, disable_auto: bool, prefer_16_bit: bool) -> None:
        import PySpin

        self._pyspin = PySpin
        self._system = PySpin.System.GetInstance()
        self._cam_list = self._system.GetCameras()
        count = self._cam_list.GetSize()
        if index >= count:
            raise ConnectionError(_no_camera_text(count, index))
        cam = self._cam_list.GetByIndex(index)
        self._cam = cam
        cam.Init()
        self.model = str(try_call(lambda: cam.DeviceModelName.GetValue(), ""))
        self.serial_number = try_call(lambda: cam.DeviceSerialNumber.GetValue()) or None
        self.verify_serial()
        try_call(
            lambda: cam.AcquisitionMode.SetValue(PySpin.AcquisitionMode_Continuous)
        )
        # Keep latency low: always hand out the newest frame.
        handling = PySpin.CEnumerationPtr(
            cam.GetTLStreamNodeMap().GetNode("StreamBufferHandlingMode")
        )
        if PySpin.IsAvailable(handling) and PySpin.IsWritable(handling):
            handling.SetIntValue(handling.GetEntryByName("NewestOnly").GetValue())
        offered = [
            bits
            for bits in (16, 8)
            if try_call(partial(self._set_mono, cam, PySpin, bits), False)
        ]
        self.bit_depths = tuple(sorted(offered))
        if offered:
            bits = max(offered) if prefer_16_bit else min(offered)
            self._set_mono(cam, PySpin, bits)
            self.configured_format = f"Mono{bits}"
            self.full_scale = float(2**bits - 1)
        if disable_auto:
            try_call(lambda: cam.ExposureAuto.SetValue(PySpin.ExposureAuto_Off))
            try_call(lambda: cam.GainAuto.SetValue(PySpin.GainAuto_Off))
            try_call(lambda: cam.GammaEnable.SetValue(False))  # linear response
            try_call(lambda: cam.BlackLevel.SetValue(0.0))
        self.exposure_limits_us = try_call(
            lambda: (float(cam.ExposureTime.GetMin()), float(cam.ExposureTime.GetMax()))
        )
        self.gain_limits_db = try_call(
            lambda: (float(cam.Gain.GetMin()), float(cam.Gain.GetMax()))
        )
        cam.BeginAcquisition()

    def _set_mono(self, cam: Any, pyspin: Any, bits: int) -> bool:
        cam.PixelFormat.SetValue(getattr(pyspin, f"PixelFormat_Mono{bits}"))
        return True

    def read(self, timeout_ms: int) -> np.ndarray | None:
        if self._cam is None:
            return None
        image = self._cam.GetNextImage(timeout_ms)
        try:
            if image.IsIncomplete():
                return None
            return np.array(image.GetNDArray(), copy=True)
        finally:
            image.Release()

    def set_exposure_us(self, value: float) -> None:
        cam, pyspin = self._cam, self._pyspin
        if cam is not None and pyspin is not None:
            try_call(lambda: cam.ExposureAuto.SetValue(pyspin.ExposureAuto_Off))
            cam.ExposureTime.SetValue(float(value))

    def set_gain_db(self, value: float) -> None:
        cam, pyspin = self._cam, self._pyspin
        if cam is not None and pyspin is not None:
            try_call(lambda: cam.GainAuto.SetValue(pyspin.GainAuto_Off))
            cam.Gain.SetValue(float(value))

    def exposure_us(self) -> float | None:
        cam = self._cam
        return float(cam.ExposureTime.GetValue()) if cam is not None else None

    def gain_db(self) -> float | None:
        cam = self._cam
        return float(cam.Gain.GetValue()) if cam is not None else None

    def is_connected(self):
        cam = self._cam
        return cam is not None and bool(
            try_call(lambda: cam.IsValid() and cam.IsStreaming(), False)
        )

    def close(self):
        cam = self._cam
        if cam is not None:
            try_call(cam.EndAcquisition)
            try_call(cam.DeInit)
        # Spinnaker needs every camera reference gone before ReleaseInstance:
        self._cam = None
        cam = None
        if self._cam_list is not None:
            try_call(self._cam_list.Clear)
        self._cam_list = None
        if self._system is not None:
            try_call(self._system.ReleaseInstance)
        self._system = None


def backend_class() -> type[SpinnakerBackend]:
    """The backend chosen by ``BACKEND`` in settings.py ("auto": PySpin, else FlyCapture2)."""
    from cameras.flir_pointgrey.flycapture import FlyCaptureBackend

    choice = settings.BACKEND
    classes = (PySpinBackend, FlyCaptureBackend)
    if choice not in ("auto", *(cls.name for cls in classes)):
        raise ValueError(
            f'BACKEND must be "auto", "pyspin" or "flycapture", not "{choice}" '
            "(cameras/flir_pointgrey/settings.py)"
        )
    for cls in classes:
        if choice in ("auto", cls.name) and cls.available():
            return cls
    if choice != "auto":
        raise ImportError(
            f'BACKEND = "{choice}" (cameras/flir_pointgrey/settings.py), but it is not installed.'
        )
    raise ImportError(
        "Neither PySpin nor FlyCapture2 is installed. Install FLIR's Spinnaker SDK and its "
        "PySpin wheel (newer cameras), or FlyCapture2 (older SDK, many PointGrey cameras); "
        "see the README, 'Vendor SDKs and drivers'."
    )


# --- Private helpers ---


def _importable(module: str) -> bool:
    import importlib.util

    return importlib.util.find_spec(module) is not None


def _no_camera_text(count: int, index: int) -> str:
    return f"Spinnaker found {count} camera(s), no camera with index {index}"
