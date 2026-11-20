"""PointGrey / FLIR machine vision cameras through FLIR's Spinnaker SDK (PySpin).

Setup: install the Spinnaker SDK from flir.com, then the PySpin wheel from the same download
that matches your Python version (``pip install spinnaker_python-...whl``). Without PySpin
the camera can still work as a generic OpenCV camera via its DirectShow driver (8 bit, no
exposure control).
"""

import numpy as np

from cameras.base import Camera, Source, register_camera, try_call
from cameras.discovery import list_video_devices
from cameras.pointgrey import settings

SPINNAKER_PREFIX = "spinnaker:"


@register_camera
class PointGreyCamera(Camera):
    """PointGrey / FLIR machine vision camera through the Spinnaker SDK (``PySpin``).

    Covers Blackfly, Grasshopper, Chameleon, Flea etc. that Spinnaker supports. Install the
    Spinnaker SDK from FLIR and the PySpin wheel that matches your Python version.

    ``device_idx`` picks the camera from Spinnaker's camera list. Auto exposure and auto gain
    are switched off by default so the measured intensities stay comparable; pass
    ``exposure_us`` / ``gain_db`` to set them.
    """

    type_name = "PointGrey"
    exposure_unit = "µs"
    gain_unit = "dB"
    device_name_hints = settings.DEVICE_NAME_HINTS
    pixel_size_um = settings.PIXEL_SIZE_UM

    def __init__(
        self,
        device_idx: int = 0,
        exposure_us: float | None = None,
        gain_db: float | None = settings.DEFAULT_GAIN_DB,
        disable_auto=settings.SWITCH_OFF_AUTOMATICS,
        prefer_16_bit=settings.PREFER_16_BIT,
        timeout_ms=settings.FRAME_TIMEOUT_MS,
    ):
        self.device_idx = int(device_idx)
        self.exposure_us = exposure_us
        self.gain_db = gain_db
        self.disable_auto = disable_auto
        self.prefer_16_bit = prefer_16_bit
        self.timeout_ms = int(timeout_ms)
        self._pyspin = None
        self._system = None
        self._cam_list = None
        self._cam = None
        self._model = ""

    @classmethod
    def list_sources(cls) -> list[Source]:
        return [
            Source(f"{SPINNAKER_PREFIX}{i}", f"{name} (PointGrey, Spinnaker)")
            for i, name in enumerate(list_spinnaker_cameras())
        ]

    @classmethod
    def from_key(cls, key):
        if key.startswith(SPINNAKER_PREFIX):
            return cls(device_idx=int(key[len(SPINNAKER_PREFIX) :]))
        return None

    @classmethod
    def from_video_device(cls, index, name):
        # The PointGrey DirectShow driver also offers the camera as a video device. Use
        # Spinnaker if it is installed (16 bit, exposure control), else pass so the
        # generic OpenCV back end takes it.
        if not any(hint in name.casefold() for hint in cls.device_name_hints):
            return None
        if not list_spinnaker_cameras():
            return None
        names = list_video_devices()
        spinnaker_idx = sum(
            any(hint in n.casefold() for hint in cls.device_name_hints)
            for n in names[:index]
        )
        return cls(device_idx=spinnaker_idx)

    def open(self) -> None:
        try:
            import PySpin
        except ImportError as e:
            raise ImportError(
                "PySpin is missing. Install FLIR's Spinnaker SDK and its PySpin wheel."
            ) from e
        self._pyspin = PySpin
        self._system = PySpin.System.GetInstance()
        self._cam_list = self._system.GetCameras()
        num_cams = self._cam_list.GetSize()
        if self.device_idx >= num_cams:
            raise ConnectionError(
                f"Spinnaker found {num_cams} camera(s), no camera with index {self.device_idx}"
            )
        self._cam = self._cam_list.GetByIndex(self.device_idx)
        self._cam.Init()
        self._configure(PySpin, self._cam)
        self._cam.BeginAcquisition()

    def _configure(self, PySpin, cam) -> None:
        self._model = try_call(lambda: cam.DeviceModelName.GetValue(), "")
        try_call(
            lambda: cam.AcquisitionMode.SetValue(PySpin.AcquisitionMode_Continuous)
        )
        # Keep latency low: always hand out the newest frame.
        stream_nodemap = cam.GetTLStreamNodeMap()
        handling = PySpin.CEnumerationPtr(
            stream_nodemap.GetNode("StreamBufferHandlingMode")
        )
        if PySpin.IsAvailable(handling) and PySpin.IsWritable(handling):
            newest = handling.GetEntryByName("NewestOnly")
            handling.SetIntValue(newest.GetValue())

        formats = ["Mono16", "Mono8"] if self.prefer_16_bit else ["Mono8"]
        for name in formats:
            value = getattr(PySpin, f"PixelFormat_{name}")
            if try_call(
                lambda value=value: cam.PixelFormat.SetValue(value) or True, False
            ):
                self.full_scale = 65535.0 if name == "Mono16" else 255.0
                break

        if self.disable_auto:
            try_call(lambda: cam.ExposureAuto.SetValue(PySpin.ExposureAuto_Off))
            try_call(lambda: cam.GainAuto.SetValue(PySpin.GainAuto_Off))
            try_call(
                lambda: cam.GammaEnable.SetValue(False)
            )  # keep the response linear
        if self.exposure_us is not None:
            try_call(lambda: cam.ExposureTime.SetValue(float(self.exposure_us)))
        if self.gain_db is not None:
            try_call(lambda: cam.Gain.SetValue(float(self.gain_db)))

    def set_exposure(self, value: float) -> None:
        if self._cam is not None and self._pyspin is not None:
            try_call(
                lambda: self._cam.ExposureAuto.SetValue(self._pyspin.ExposureAuto_Off)
            )
            self._cam.ExposureTime.SetValue(float(value))

    def set_gain(self, value: float) -> None:
        if self._cam is not None and self._pyspin is not None:
            try_call(lambda: self._cam.GainAuto.SetValue(self._pyspin.GainAuto_Off))
            self._cam.Gain.SetValue(float(value))

    def read(self) -> np.ndarray | None:
        if self._cam is None:
            return None
        image = self._cam.GetNextImage(self.timeout_ms)
        try:
            if image.IsIncomplete():
                return None
            return np.array(image.GetNDArray(), copy=True)
        finally:
            image.Release()

    def is_connected(self) -> bool:
        cam = self._cam
        return cam is not None and bool(
            try_call(lambda: cam.IsValid() and cam.IsStreaming(), False)
        )

    def close(self) -> None:
        cam = self._cam
        if cam is not None:
            try_call(lambda: cam.EndAcquisition())
            try_call(lambda: cam.DeInit())
        # Spinnaker needs every camera reference gone before ReleaseInstance:
        self._cam = None
        cam = None
        if self._cam_list is not None:
            try_call(self._cam_list.Clear)
        self._cam_list = None
        if self._system is not None:
            try_call(self._system.ReleaseInstance)
        self._system = None

    @property
    def description(self) -> str:
        model = f" {self._model}" if self._model else ""
        return f"PointGrey/Spinnaker camera{model} (index {self.device_idx})"


def list_spinnaker_cameras() -> list[str]:
    """Model names of the cameras Spinnaker sees; empty if PySpin is missing."""
    try:
        import PySpin
    except ImportError:
        return []

    def read_names():
        system = PySpin.System.GetInstance()
        cam_list = system.GetCameras()
        try:
            names = []
            for i in range(cam_list.GetSize()):
                nodemap = cam_list.GetByIndex(i).GetTLDeviceNodeMap()
                node = PySpin.CStringPtr(nodemap.GetNode("DeviceModelName"))
                names.append(
                    node.GetValue() if PySpin.IsReadable(node) else f"camera {i}"
                )
            return names
        finally:
            cam_list.Clear()
            system.ReleaseInstance()

    return try_call(read_names, [])
