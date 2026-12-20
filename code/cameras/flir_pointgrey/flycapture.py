"""PointGrey cameras through FLIR's older FlyCapture2 SDK (its C library, via ctypes).

For computers that have FlyCapture2 (2.x) and its driver installed instead of Spinnaker.
Nothing to pip install: the library ``FlyCapture2_C_v100.dll`` is found through the FlyCapture
install folder in the registry or the PATH. Structures and calls follow FlyCapture2's C
headers (``include/C/FlyCapture2Defs_C.h``, ``FlyCapture2_C.h``).
"""

import ctypes
import os
import sys
from pathlib import Path
from threading import Lock

import numpy as np

from cameras.base import try_call
from cameras.flir_pointgrey.backends import SpinnakerBackend

DLL_NAME = "FlyCapture2_C_v100.dll"
_dll_directory_lock = Lock()
_registered_dll_directories: set[Path] = set()

# fc2Error
OK = 0
ERROR_TIMEOUT = 18
ERROR_IMAGE_CONSISTENCY = 41

# fc2PropertyType
BRIGHTNESS, AUTO_EXPOSURE, GAMMA, SHUTTER, GAIN = 0, 1, 6, 12, 13

# fc2PixelFormat, fc2GrabMode
PIXEL_FORMAT_MONO8 = 0x80000000
PIXEL_FORMAT_MONO16 = 0x04000000
DROP_FRAMES = 0


class FlyCaptureError(RuntimeError):
    pass


class FlyCaptureBackend(SpinnakerBackend):
    """Same interface as the PySpin backend; exposure in µs (FlyCapture itself uses ms)."""

    name = "flycapture"

    def __init__(self):
        super().__init__()
        self._lib: ctypes.CDLL | None = None
        self._context = ctypes.c_void_p()
        self._image: Image | None = None
        self._capturing = False

    @classmethod
    def available(cls) -> bool:
        return find_library() is not None

    @classmethod
    def camera_names(cls) -> list[str]:
        lib = load_library()
        context = ctypes.c_void_p()
        _check(lib, lib.fc2CreateContext(ctypes.byref(context)))
        try:
            names = []
            present: set[bytes] = set()
            for index in range(_camera_count(lib, context)):
                guid = Guid()
                _check(
                    lib, lib.fc2GetCameraFromIndex(context, index, ctypes.byref(guid))
                )
                # Model probing connects briefly. Reuse it only for the same GUID.
                key = bytes(guid)
                present.add(key)
                if key not in _model_cache:
                    model = _camera_model(lib, guid)
                    if model:
                        _model_cache[key] = model
                names.append(_model_cache.get(key, f"camera {index}"))
            for stale in _model_cache.keys() - present:
                _model_cache.pop(stale, None)
            return names
        finally:
            lib.fc2DestroyContext(context)

    def open(self, index: int, disable_auto: bool, prefer_16_bit: bool) -> None:
        lib = load_library()
        self._lib = lib
        _check(lib, lib.fc2CreateContext(ctypes.byref(self._context)))
        count = _camera_count(lib, self._context)
        if index >= count:
            raise ConnectionError(
                f"FlyCapture found {count} camera(s), no camera with index {index}"
            )
        guid = Guid()
        _check(lib, lib.fc2GetCameraFromIndex(self._context, index, ctypes.byref(guid)))
        try:
            _check(lib, lib.fc2Connect(self._context, ctypes.byref(guid)))
            self.model, self.serial_number = _connected_camera_info(lib, self._context)
            self.verify_serial()
        except Exception:
            _model_cache.pop(bytes(guid), None)
            raise
        self._set_newest_frame_mode(timeout_ms=1000)
        self._set_pixel_format(prefer_16_bit)
        if disable_auto:
            for prop in (AUTO_EXPOSURE, GAMMA):  # linear, fixed response
                try_call(lambda p=prop: self._switch(p, on=False))
            for prop in (SHUTTER, GAIN):
                try_call(lambda p=prop: self._set_manual(p, None))
            brightness = try_call(lambda: self._property_info(BRIGHTNESS))
            if brightness is not None and brightness.absValSupported:
                try_call(lambda: self._set_manual(BRIGHTNESS, 0.0))
        shutter = try_call(lambda: self._property_info(SHUTTER))
        if shutter is not None and shutter.absValSupported:  # ms -> µs
            self.exposure_limits_us = (shutter.absMin * 1000.0, shutter.absMax * 1000.0)
        gain = try_call(lambda: self._property_info(GAIN))
        if gain is not None and gain.absValSupported:
            self.gain_limits_db = (float(gain.absMin), float(gain.absMax))
        self._image = Image()
        _check(lib, lib.fc2CreateImage(ctypes.byref(self._image)))
        _check(lib, lib.fc2StartCapture(self._context))
        self._capturing = True

    def read(self, timeout_ms: int) -> np.ndarray | None:
        lib, image = self._lib, self._image
        if lib is None or image is None or not self._capturing:
            return None
        error = lib.fc2RetrieveBuffer(self._context, ctypes.byref(image))
        if error in (ERROR_TIMEOUT, ERROR_IMAGE_CONSISTENCY):
            return None  # no complete frame yet
        _check(lib, error)
        return image_to_array(image)

    def set_exposure_us(self, value: float) -> None:
        self._set_manual(SHUTTER, float(value) / 1000.0)

    def set_gain_db(self, value: float) -> None:
        self._set_manual(GAIN, float(value))

    def exposure_us(self) -> float | None:
        shutter = self._get(SHUTTER)
        return shutter.absValue * 1000.0 if shutter.absControl else None

    def gain_db(self) -> float | None:
        gain = self._get(GAIN)
        return float(gain.absValue) if gain.absControl else None

    def is_connected(self):
        lib = self._lib
        return (
            lib is not None
            and self._capturing
            and bool(lib.fc2IsConnected(self._context))
        )

    def close(self):
        lib = self._lib
        if lib is None:
            return
        if self._capturing:
            try_call(lambda: lib.fc2StopCapture(self._context))
        self._capturing = False
        if self._image is not None:
            try_call(lambda: lib.fc2DestroyImage(ctypes.byref(self._image)))
        self._image = None
        if self._context:
            try_call(lambda: lib.fc2Disconnect(self._context))
            try_call(lambda: lib.fc2DestroyContext(self._context))
        self._context = ctypes.c_void_p()
        self._lib = None

    # --- camera settings ---

    def _set_newest_frame_mode(self, timeout_ms: int) -> None:
        lib = self._require_lib()
        config = Config()
        _check(lib, lib.fc2GetConfiguration(self._context, ctypes.byref(config)))
        config.grabMode = DROP_FRAMES  # always the newest frame (low latency)
        config.grabTimeout = timeout_ms
        _check(lib, lib.fc2SetConfiguration(self._context, ctypes.byref(config)))

    def _set_pixel_format(self, prefer_16_bit: bool) -> None:
        """Mono16 if wanted and offered, else Mono8 (Format7 mode 0, full sensor)."""
        lib = self._require_lib()
        info = Format7Info()
        supported = ctypes.c_int()
        _check(
            lib,
            lib.fc2GetFormat7Info(
                self._context, ctypes.byref(info), ctypes.byref(supported)
            ),
        )
        if not supported.value:
            return  # keep the camera's current video mode
        self.bit_depths = tuple(
            bits
            for bits, offered in ((8, PIXEL_FORMAT_MONO8), (16, PIXEL_FORMAT_MONO16))
            if info.pixelFormatBitField & offered
        )
        formats = (PIXEL_FORMAT_MONO16, PIXEL_FORMAT_MONO8) if prefer_16_bit else ()
        for pixel_format in (*formats, PIXEL_FORMAT_MONO8):
            if not info.pixelFormatBitField & pixel_format:
                continue
            settings = Format7ImageSettings(
                mode=0,
                width=info.maxWidth,
                height=info.maxHeight,
                pixelFormat=pixel_format,
            )
            valid = ctypes.c_int()
            packet = Format7PacketInfo()
            error = lib.fc2ValidateFormat7Settings(
                self._context,
                ctypes.byref(settings),
                ctypes.byref(valid),
                ctypes.byref(packet),
            )
            if error != OK or not valid.value:
                continue
            _check(
                lib,
                lib.fc2SetFormat7ConfigurationPacket(
                    self._context,
                    ctypes.byref(settings),
                    packet.recommendedBytesPerPacket,
                ),
            )
            self.full_scale = 65535.0 if pixel_format == PIXEL_FORMAT_MONO16 else 255.0
            return

    def _property_info(self, prop_type: int) -> "PropertyInfo":
        lib = self._require_lib()
        info = PropertyInfo(type=prop_type)
        _check(lib, lib.fc2GetPropertyInfo(self._context, ctypes.byref(info)))
        return info

    def _get(self, prop_type: int) -> "Property":
        lib = self._require_lib()
        prop = Property(type=prop_type)
        _check(lib, lib.fc2GetProperty(self._context, ctypes.byref(prop)))
        return prop

    def _switch(self, prop_type: int, on: bool) -> None:
        prop = self._get(prop_type)
        prop.onOff = int(on)
        prop.autoManualMode = 0
        self._put(prop)

    def _set_manual(self, prop_type: int, abs_value: float | None) -> None:
        """Manual mode; with a value in the camera's absolute unit (ms, dB)."""
        prop = self._get(prop_type)
        prop.onOff = 1
        prop.autoManualMode = 0
        if abs_value is not None:
            prop.absControl = 1
            prop.absValue = abs_value
        self._put(prop)

    def _put(self, prop: "Property") -> None:
        lib = self._require_lib()
        _check(lib, lib.fc2SetProperty(self._context, ctypes.byref(prop)))

    def _require_lib(self) -> ctypes.CDLL:
        if self._lib is None:
            raise FlyCaptureError("not connected")
        return self._lib


def find_library() -> Path | None:
    """FlyCapture2's C library: install folder from the registry, else the PATH."""
    folders = []
    install_dir = _registry_install_dir()
    if install_dir is not None:
        folders.append(install_dir / "bin64")
    folders += [Path(p) for p in os.environ.get("PATH", "").split(os.pathsep) if p]
    for folder in folders:
        path = folder / DLL_NAME
        if path.is_file():
            return path
    return None


def load_library() -> ctypes.CDLL:
    path = find_library()
    if path is None:
        raise ImportError(
            f"FlyCapture2 is not installed ({DLL_NAME} not found). Install FlyCapture2 or "
            "use Spinnaker + PySpin."
        )
    _register_dll_directory(path.parent)
    lib = ctypes.CDLL(str(path))
    _declare(lib)
    return lib


def diagnostic_summary() -> str:
    """Check the FlyCapture2 runtime and enumerate without connecting or rescanning."""
    path = find_library()
    if path is None:
        if _registry_install_dir() is not None:
            return f"SDK registered but {DLL_NAME} missing. Repair FlyCapture2 x64."
        return f"SDK not found ({DLL_NAME}). Install FlyCapture2 x64 if needed."
    try:
        lib = load_library()
    except (OSError, ImportError, AttributeError) as error:
        return (
            f"SDK found but cannot load {DLL_NAME}. Check the Visual C++ 2010 "
            f"x64 runtime and SDK dependencies. {error}"
        )
    context = ctypes.c_void_p()
    try:
        _check(lib, lib.fc2CreateContext(ctypes.byref(context)))
        try:
            count = ctypes.c_uint()
            _check(lib, lib.fc2GetNumOfCameras(context, ctypes.byref(count)))
            if not count.value:
                return "SDK loaded. No cameras detected. Check the driver and FlyCap2."
            if not hasattr(lib, "fc2GetCameraSerialNumberFromIndex"):
                return f"SDK loaded. Detected {count.value} camera(s) across all interfaces."
            serials = []
            for index in range(count.value):
                serial = ctypes.c_uint()
                result = lib.fc2GetCameraSerialNumberFromIndex(
                    context, index, ctypes.byref(serial)
                )
                serials.append(str(serial.value) if result == OK else "unknown")
            return (
                f"SDK loaded. Detected {count.value} camera(s) across all interfaces. "
                f"Serials: {', '.join(serials)}. Detection alone does not confirm access."
            )
        finally:
            lib.fc2DestroyContext(context)
    except (FlyCaptureError, OSError, AttributeError) as error:
        return f"SDK loaded but enumeration failed. {error}"


def image_to_array(image: "Image") -> np.ndarray:
    """Copy of an fc2Image (Mono8 or Mono16) as a 2-D array."""
    rows, cols, stride = image.rows, image.cols, image.stride
    if image.format not in (PIXEL_FORMAT_MONO8, PIXEL_FORMAT_MONO16):
        raise FlyCaptureError(f"unsupported pixel format 0x{image.format:08x}")
    dtype = np.dtype(np.uint16 if image.format == PIXEL_FORMAT_MONO16 else np.uint8)
    row_bytes = cols * dtype.itemsize
    if not image.pData or rows == 0 or cols == 0 or stride < row_bytes:
        raise FlyCaptureError("empty or unsupported image")
    # Row padding is needed between rows, but may be absent after the last row.
    required = (rows - 1) * stride + row_bytes
    if image.dataSize < required:
        raise FlyCaptureError(
            f"image buffer has {image.dataSize} bytes; need {required}"
        )
    raw = np.ctypeslib.as_array(image.pData, shape=(required,))
    # Mono16 arrives in the PC's byte order (checked with a Blackfly BFLY-U3-23S6M:
    # 12-bit values, left-aligned in 16 bit).
    return np.ndarray(
        (rows, cols), dtype=dtype, buffer=raw, strides=(stride, dtype.itemsize)
    ).copy()


# --- C structures (FlyCapture2Defs_C.h) ---

MAX_STRING_LENGTH = 512


class Guid(ctypes.Structure):
    _fields_ = (("value", ctypes.c_uint * 4),)


class Image(ctypes.Structure):
    _fields_ = (
        ("rows", ctypes.c_uint),
        ("cols", ctypes.c_uint),
        ("stride", ctypes.c_uint),
        ("pData", ctypes.POINTER(ctypes.c_ubyte)),
        ("dataSize", ctypes.c_uint),
        ("receivedDataSize", ctypes.c_uint),
        ("format", ctypes.c_uint),
        ("bayerFormat", ctypes.c_uint),
        ("imageImpl", ctypes.c_void_p),
    )


class Property(ctypes.Structure):
    _fields_ = (
        ("type", ctypes.c_int),
        ("present", ctypes.c_int),
        ("absControl", ctypes.c_int),
        ("onePush", ctypes.c_int),
        ("onOff", ctypes.c_int),
        ("autoManualMode", ctypes.c_int),
        ("valueA", ctypes.c_uint),
        ("valueB", ctypes.c_uint),
        ("absValue", ctypes.c_float),
        ("reserved", ctypes.c_uint * 8),
    )


class PropertyInfo(ctypes.Structure):
    _fields_ = (
        ("type", ctypes.c_int),
        ("present", ctypes.c_int),
        ("autoSupported", ctypes.c_int),
        ("manualSupported", ctypes.c_int),
        ("onOffSupported", ctypes.c_int),
        ("onePushSupported", ctypes.c_int),
        ("absValSupported", ctypes.c_int),
        ("readOutSupported", ctypes.c_int),
        ("min", ctypes.c_uint),
        ("max", ctypes.c_uint),
        ("absMin", ctypes.c_float),
        ("absMax", ctypes.c_float),
        ("pUnits", ctypes.c_char * MAX_STRING_LENGTH),
        ("pUnitAbbr", ctypes.c_char * MAX_STRING_LENGTH),
        ("reserved", ctypes.c_uint * 8),
    )


class Config(ctypes.Structure):
    _fields_ = (
        ("numBuffers", ctypes.c_uint),
        ("numImageNotifications", ctypes.c_uint),
        ("minNumImageNotifications", ctypes.c_uint),
        ("grabTimeout", ctypes.c_int),
        ("grabMode", ctypes.c_int),
        ("highPerformanceRetrieveBuffer", ctypes.c_int),
        ("isochBusSpeed", ctypes.c_int),
        ("asyncBusSpeed", ctypes.c_int),
        ("bandwidthAllocation", ctypes.c_int),
        ("registerTimeoutRetries", ctypes.c_uint),
        ("registerTimeout", ctypes.c_uint),
        ("reserved", ctypes.c_uint * 16),
    )


class Format7ImageSettings(ctypes.Structure):
    _fields_ = (
        ("mode", ctypes.c_int),
        ("offsetX", ctypes.c_uint),
        ("offsetY", ctypes.c_uint),
        ("width", ctypes.c_uint),
        ("height", ctypes.c_uint),
        ("pixelFormat", ctypes.c_uint),
        ("reserved", ctypes.c_uint * 8),
    )


class Format7Info(ctypes.Structure):
    _fields_ = (
        ("mode", ctypes.c_int),
        ("maxWidth", ctypes.c_uint),
        ("maxHeight", ctypes.c_uint),
        ("offsetHStepSize", ctypes.c_uint),
        ("offsetVStepSize", ctypes.c_uint),
        ("imageHStepSize", ctypes.c_uint),
        ("imageVStepSize", ctypes.c_uint),
        ("pixelFormatBitField", ctypes.c_uint),
        ("vendorPixelFormatBitField", ctypes.c_uint),
        ("packetSize", ctypes.c_uint),
        ("minPacketSize", ctypes.c_uint),
        ("maxPacketSize", ctypes.c_uint),
        ("percentage", ctypes.c_float),
        ("reserved", ctypes.c_uint * 16),
    )


class Format7PacketInfo(ctypes.Structure):
    _fields_ = (
        ("recommendedBytesPerPacket", ctypes.c_uint),
        ("maxBytesPerPacket", ctypes.c_uint),
        ("unitBytesPerPacket", ctypes.c_uint),
        ("reserved", ctypes.c_uint * 8),
    )


# --- Private helpers ---

# fc2CameraInfo is large; only its first fields are read (serial, 3 ints, model name)
_CAMERA_INFO_BYTES = 64 * 1024
_MODEL_NAME_OFFSET = 16
_model_cache: dict[bytes, str] = {}


def _declare(lib: ctypes.CDLL) -> None:
    lib.fc2ErrorToDescription.restype = ctypes.c_char_p
    lib.fc2ErrorToDescription.argtypes = (ctypes.c_int,)
    lib.fc2IsConnected.restype = ctypes.c_int
    lib.fc2IsConnected.argtypes = (ctypes.c_void_p,)
    pointer_calls = (
        "fc2GetNumOfCameras",
        "fc2Connect",
        "fc2GetCameraInfo",
        "fc2RetrieveBuffer",
        "fc2GetProperty",
        "fc2SetProperty",
        "fc2GetPropertyInfo",
        "fc2GetConfiguration",
        "fc2SetConfiguration",
    )
    for name in pointer_calls:
        getattr(lib, name).argtypes = (ctypes.c_void_p, ctypes.c_void_p)
    for name in ("fc2StartCapture", "fc2StopCapture", "fc2Disconnect"):
        getattr(lib, name).argtypes = (ctypes.c_void_p,)
    lib.fc2DestroyContext.argtypes = (ctypes.c_void_p,)
    if hasattr(lib, "fc2RescanBus"):  # missing in very old FlyCapture2 versions
        lib.fc2RescanBus.argtypes = (ctypes.c_void_p,)
    lib.fc2CreateContext.argtypes = (ctypes.c_void_p,)
    lib.fc2CreateImage.argtypes = (ctypes.c_void_p,)
    lib.fc2DestroyImage.argtypes = (ctypes.c_void_p,)
    if hasattr(lib, "fc2GetCameraSerialNumberFromIndex"):
        lib.fc2GetCameraSerialNumberFromIndex.argtypes = (
            ctypes.c_void_p,
            ctypes.c_uint,
            ctypes.c_void_p,
        )
    lib.fc2GetCameraFromIndex.argtypes = (
        ctypes.c_void_p,
        ctypes.c_uint,
        ctypes.c_void_p,
    )
    lib.fc2GetFormat7Info.argtypes = (ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)
    lib.fc2ValidateFormat7Settings.argtypes = (ctypes.c_void_p,) * 4
    lib.fc2SetFormat7ConfigurationPacket.argtypes = (
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_uint,
    )


def _check(lib: ctypes.CDLL, error: int) -> None:
    if error != OK:
        text = lib.fc2ErrorToDescription(error)
        raise FlyCaptureError(
            text.decode(errors="replace") if text else f"error {error}"
        )


def _camera_count(lib: ctypes.CDLL, context: ctypes.c_void_p) -> int:
    count = ctypes.c_uint()
    _check(lib, lib.fc2GetNumOfCameras(context, ctypes.byref(count)))
    # After a USB bus reset ("Invalid generation") a camera can stay unlisted until
    # the bus is scanned again, so automatic reconnects kept finding 0 cameras.
    if (
        count.value == 0
        and hasattr(lib, "fc2RescanBus")
        and lib.fc2RescanBus(context) == OK
    ):
        _check(lib, lib.fc2GetNumOfCameras(context, ctypes.byref(count)))
    return count.value


def _connected_camera_info(
    lib: ctypes.CDLL, context: ctypes.c_void_p
) -> tuple[str, int | None]:
    info = ctypes.create_string_buffer(_CAMERA_INFO_BYTES)
    if lib.fc2GetCameraInfo(context, info) != OK:
        return "", None
    name = info.raw[_MODEL_NAME_OFFSET : _MODEL_NAME_OFFSET + MAX_STRING_LENGTH]
    serial = int.from_bytes(info.raw[:4], "little")
    model = name.split(b"\0", 1)[0].decode(errors="replace").strip()
    return f"{model or 'Camera'} SN {serial}", serial


def _camera_model(lib: ctypes.CDLL, guid: Guid) -> str:
    """Model of camera ``guid`` (connects to it briefly)."""
    probe = ctypes.c_void_p()
    if lib.fc2CreateContext(ctypes.byref(probe)) != OK:
        return ""
    try:
        if lib.fc2Connect(probe, ctypes.byref(guid)) != OK:
            return ""
        model, _serial = _connected_camera_info(lib, probe)
        lib.fc2Disconnect(probe)
        return model
    finally:
        lib.fc2DestroyContext(probe)


# --- Private helpers ---


def _register_dll_directory(folder: Path) -> None:
    if sys.platform != "win32":
        return
    with _dll_directory_lock:
        if folder not in _registered_dll_directories:
            # Keep the SDK dependencies discoverable without growing the search list on retries.
            os.add_dll_directory(str(folder))
            _registered_dll_directories.add(folder)


def _registry_install_dir() -> Path | None:
    try:
        import winreg
    except ImportError:
        return None
    try:
        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Point Grey Research, Inc.\FlyCapture2"
        ) as key:
            return Path(winreg.QueryValueEx(key, "InstallDir")[0])
    except OSError:
        return None
