"""DataRay WinCam beam profiler via the DATARAYOCX ActiveX control (comtypes)."""

import sys
import time
from typing import Any

import numpy as np

from cameras.base import Camera, Source, register_camera, try_call
from cameras.dataray_wincam import settings
from cameras.discovery import has_present_usb_device

DATARAY_KEY = "dataray"


@register_camera
class DataRayCamera(Camera):
    type_name = "DataRay WinCam"
    tested_on_hardware = False
    setup_url = "https://dataray.com/"
    setup_steps = (
        "1. Install DataRay's software as administrator, before plugging in the camera. It "
        "brings the driver and the ActiveX control.\n"
        "2. Camaconda needs the 64-bit control. If only the 32-bit one is installed, ask "
        "DataRay support for the 64-bit OCX.\n"
        "3. Close DataRay's software before connecting: only one program can use the "
        "control."
    )
    read_ahead = False  # ActiveX control: only its own thread may call it
    max_power_allowed_percent = settings.MAX_POWER_ALLOWED_PERCENT
    power_warning_enabled = settings.POWER_WARNING_ENABLED
    power_messages_enabled = settings.POWER_MESSAGES_ENABLED
    pixel_size_um = settings.PIXEL_SIZE_UM
    zero_level = 0.0
    full_scale = settings.FULL_SCALE

    def __init__(self):
        self._control: Any = None  # the DataRay ActiveX control (COM, untyped)
        self._last_frame: np.ndarray | None = None
        self._events = _FrameEvents()
        self._events_read = 0  # count at the last frame
        self._event_connection: object = None  # disconnects once it is dropped

    @classmethod
    def missing_software(cls) -> str | None:
        if sys.platform != "win32" or _PYTHON_BITS in control_bitness():
            return None
        return f"DataRay's software with its {_PYTHON_BITS}-bit ActiveX control"

    @classmethod
    def list_sources(cls) -> list[Source]:
        bits = control_bitness()
        if not bits or not has_present_usb_device("dataray", "wincam"):
            return []
        note = "experimental" if _PYTHON_BITS in bits else f"{min(bits)}-bit control!"
        return [Source(DATARAY_KEY, f"DataRay WinCam (ActiveX, {note})")]

    @classmethod
    def from_key(cls, key: str) -> Camera | None:
        return cls() if key == DATARAY_KEY else None

    def open(self) -> None:
        bits = control_bitness()
        if bits and _PYTHON_BITS not in bits:
            raise ConnectionError(
                f"only the {min(bits)}-bit DataRay control is installed, this Python is "
                f"{_PYTHON_BITS}-bit. Ask DataRay for the {_PYTHON_BITS}-bit OCX (see the "
                "README, 'Vendor SDKs and drivers')."
            )
        import comtypes
        import comtypes.client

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
        self._events = _FrameEvents()
        self._events_read = 0
        self._event_connection = try_call(
            lambda: comtypes.client.GetEvents(control, self._events)
        )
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
            count = self._events.count
            # without events, only a frame that differs from the last one is surely new
            waiting = count > 0 and count == self._events_read
            data = None if waiting else try_call(control.GetWinCamDataAsVariant)
            if data:
                height, width = (
                    control.GetVerticalPixels(),
                    control.GetHorizontalPixels(),
                )
                if not try_call(control.CaptureIsFullResolution, True):
                    height, width = height // 2, width // 2
                frame = np.asarray(data, dtype=np.float64)[: height * width]
                frame = frame.reshape(height, width).astype(np.uint16)
                if (
                    count > 0
                    or self._last_frame is None
                    or not np.array_equal(frame, self._last_frame)
                ):
                    self._last_frame = frame
                    self._events_read = count
                    return frame
            _wait_for_events(0.01)  # no new frame yet
        return None

    def close(self) -> None:
        if self._control is not None:
            try_call(self._control.StopDevice)
        self._event_connection = None
        self._control = None

    @property
    def description(self) -> str:
        return f"DataRay WinCam (camera {settings.CAMERA_INDEX})"


def control_bitness() -> set[int]:
    """Which DataRay controls are registered: {32}, {64}, {32, 64} or empty."""
    try:
        import winreg
    except ImportError:  # not Windows
        return set()
    found = set()
    for bits, view in ((32, winreg.KEY_WOW64_32KEY), (64, winreg.KEY_WOW64_64KEY)):
        try:
            access = winreg.KEY_READ | view
            with winreg.OpenKey(
                winreg.HKEY_CLASSES_ROOT, settings.PROG_ID + r"\CLSID", 0, access
            ) as key:
                clsid = winreg.QueryValue(key, None)
            with winreg.OpenKey(
                winreg.HKEY_CLASSES_ROOT, rf"CLSID\{clsid}\InprocServer32", 0, access
            ):
                found.add(bits)
        except OSError:
            continue
    return found


# --- Private helpers ---

_PYTHON_BITS = 64 if sys.maxsize > 2**32 else 32


class _FrameEvents:
    """Receives the control's events; ``count`` is the number of frames so far."""

    def __init__(self) -> None:
        self.count = 0

    def DataReady(self, *_args: object) -> None:
        self.count += 1


def _wait_for_events(seconds: float) -> None:
    """Let the control deliver its events to this thread for ``seconds``."""
    try:
        from comtypes.client import PumpEvents

        PumpEvents(seconds)
    except (ImportError, OSError):  # no COM here
        time.sleep(seconds)
