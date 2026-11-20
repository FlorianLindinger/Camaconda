"""DataRay WinCam beam profiler via the DATARAYOCX ActiveX control (comtypes)."""

import time

import numpy as np

from cameras.base import Camera, Source, register_camera, try_call
from cameras.dataray import settings

DATARAY_KEY = "dataray"


@register_camera
class DataRayCamera(Camera):
    type_name = "DataRay WinCam"
    pixel_size_um = settings.PIXEL_SIZE_UM
    zero_level = 0.0
    full_scale = settings.FULL_SCALE

    def __init__(self):
        self._control = None
        self._last_frame = None

    @classmethod
    def list_sources(cls) -> list[Source]:
        if not _control_installed():
            return []
        return [Source(DATARAY_KEY, "DataRay WinCam (ActiveX, experimental)")]

    @classmethod
    def from_key(cls, key):
        return cls() if key == DATARAY_KEY else None

    def open(self) -> None:
        import comtypes  # noqa: PLC0415
        import comtypes.client  # noqa: PLC0415

        try_call(comtypes.CoInitialize)
        try:
            control = comtypes.client.CreateObject(settings.PROG_ID)
        except OSError as e:
            raise ConnectionError(
                f"can't create {settings.PROG_ID} ({e}). Is the DataRay software installed, "
                "and is its OCX 64-bit like this Python?"
            ) from e
        self._control = control
        try_call(lambda: setattr(control, "CameraSelect", settings.CAMERA_INDEX))
        try_call(control.StopDevice)
        if not control.StartDriver():
            raise ConnectionError("the DataRay driver did not start")
        control.StartDevice()
        size = try_call(lambda: control.GetWinCamDPixelSize(0))
        if size:
            self.pixel_size_um = float(size)

    def read(self) -> np.ndarray | None:
        control = self._control
        if control is None:
            return None
        deadline = time.monotonic() + settings.FRAME_TIMEOUT_S
        while time.monotonic() < deadline:
            data = try_call(control.GetWinCamDataAsVariant)
            if data:
                height, width = (
                    control.GetVerticalPixels(),
                    control.GetHorizontalPixels(),
                )
                if not try_call(control.CaptureIsFullResolution, True):
                    height, width = height // 2, width // 2
                frame = np.asarray(data, dtype=np.float64)[: height * width]
                frame = frame.reshape(height, width).astype(np.uint16)
                if self._last_frame is None or not np.array_equal(
                    frame, self._last_frame
                ):
                    self._last_frame = frame
                    return frame
            time.sleep(0.01)  # no new frame yet
        return None

    def close(self) -> None:
        if self._control is not None:
            try_call(self._control.StopDevice)
        self._control = None

    @property
    def description(self) -> str:
        return f"DataRay WinCam (camera {settings.CAMERA_INDEX})"


# --- Private helpers ---


def _control_installed() -> bool:
    try:
        import winreg  # noqa: PLC0415

        winreg.CloseKey(winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, settings.PROG_ID))
        return True
    except OSError:
        return False
