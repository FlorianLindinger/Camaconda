"""Native Aravis 0.8 runtime, with no Python bindings or vendor SDK required."""

import ctypes as ct
import os
import sys
import threading
from dataclasses import dataclass
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

import numpy as np

_LIBRARY = "libaravis-0.8-0.dll"
_ARCHIVE = Path(__file__).with_name("aravis-win64.zip")
_DISCOVERY_LOCK = threading.Lock()
NETWORK_PROTOCOL = "GigEVision"
_PIXEL_BITS = {
    0x01080001: 8,
    0x01100003: 10,
    0x01100005: 12,
    0x01100025: 14,
    0x01100007: 16,
}


@dataclass(frozen=True)
class Device:
    id: str
    vendor: str
    model: str
    serial: str
    protocol: str


class AravisError(RuntimeError):
    """The runtime, camera or one of its features could not be used."""


class Aravis:
    """Load typed C entry points from a single runtime directory."""

    def __init__(self, path: Path) -> None:
        self.path = path
        if not (path / _LIBRARY).is_file():
            raise AravisError(f"Aravis DLL not found in {path}")
        try:
            with os.add_dll_directory(str(path)):
                self.lib = ct.CDLL(str(path / _LIBRARY))
                self._glib = ct.CDLL(str(path / "libglib-2.0-0.dll"))
                self._gobject = ct.CDLL(str(path / "libgobject-2.0-0.dll"))
        except OSError as error:
            raise AravisError(f"Could not load Aravis from {path}: {error}") from error

        ptr, text, integer = ct.c_void_p, ct.c_char_p, ct.c_int
        uint, size, number = ct.c_uint, ct.c_size_t, ct.c_double
        error_ptr = ct.POINTER(ct.POINTER(_GError))
        int_out = ct.POINTER(integer)
        num_out = ct.POINTER(number)
        self._glib.g_error_free.argtypes = [ct.POINTER(_GError)]
        self._glib.g_error_free.restype = None
        self._glib.g_free.argtypes = [ptr]
        self._glib.g_free.restype = None
        self._last_devices: list[Device] = []  # USB cameras of the last search
        self.unref = self._gobject.g_object_unref
        self.unref.argtypes = [ptr]
        self.unref.restype = None

        for name, result, args in (
            ("update_device_list", None, ()),
            ("get_n_devices", uint, ()),
            ("get_device_id", text, (uint,)),
            ("get_device_vendor", text, (uint,)),
            ("get_device_model", text, (uint,)),
            ("get_device_serial_nbr", text, (uint,)),
            ("get_device_protocol", text, (uint,)),
            ("enable_interface", None, (text,)),
            ("disable_interface", None, (text,)),
            ("camera_get_boolean", integer, (ptr, text, error_ptr)),
            ("camera_set_boolean", None, (ptr, text, integer, error_ptr)),
            ("camera_is_feature_available", integer, (ptr, text, error_ptr)),
            ("camera_new", ptr, (text, error_ptr)),
            ("camera_get_device_serial_number", text, (ptr, error_ptr)),
            ("camera_get_pixel_format_as_string", text, (ptr, error_ptr)),
            (
                "camera_dup_available_pixel_formats_as_strings",
                ptr,
                (ptr, ct.POINTER(uint), error_ptr),
            ),
            ("camera_set_pixel_format_from_string", None, (ptr, text, error_ptr)),
            ("camera_set_acquisition_mode", None, (ptr, integer, error_ptr)),
            ("camera_clear_triggers", None, (ptr, error_ptr)),
            ("camera_get_payload", uint, (ptr, error_ptr)),
            ("camera_create_stream", ptr, (ptr, ptr, ptr, error_ptr)),
            ("camera_start_acquisition", None, (ptr, error_ptr)),
            ("camera_stop_acquisition", None, (ptr, error_ptr)),
            ("camera_get_exposure_time", number, (ptr, error_ptr)),
            (
                "camera_get_exposure_time_bounds",
                None,
                (ptr, num_out, num_out, error_ptr),
            ),
            ("camera_set_exposure_time", None, (ptr, number, error_ptr)),
            ("camera_set_exposure_time_auto", None, (ptr, integer, error_ptr)),
            ("camera_get_gain", number, (ptr, error_ptr)),
            ("camera_get_gain_bounds", None, (ptr, num_out, num_out, error_ptr)),
            ("camera_set_gain", None, (ptr, number, error_ptr)),
            ("camera_set_gain_auto", None, (ptr, integer, error_ptr)),
            ("buffer_new_allocate", ptr, (size,)),
            ("stream_push_buffer", None, (ptr, ptr)),
            ("stream_timeout_pop_buffer", ptr, (ptr, ct.c_uint64)),
            ("buffer_get_status", integer, (ptr,)),
            ("buffer_get_image_data", ptr, (ptr, ct.POINTER(size))),
            ("buffer_get_image_width", integer, (ptr,)),
            ("buffer_get_image_height", integer, (ptr,)),
            ("buffer_get_image_padding", None, (ptr, int_out, int_out)),
            ("buffer_get_image_pixel_format", uint, (ptr,)),
        ):
            function = getattr(self.lib, f"arv_{name}")
            function.restype = result
            function.argtypes = list(args)

    def discover(self, *, network: bool = False) -> list[Device]:
        """The connected cameras; ``network`` adds GigE ones, which takes a second."""
        with _DISCOVERY_LOCK:
            lib = self.lib
            self.enable_network(network)
            lib.arv_update_device_list()
            devices = [
                Device(
                    _text(lib.arv_get_device_id(index)),
                    _text(lib.arv_get_device_vendor(index)),
                    _text(lib.arv_get_device_model(index)),
                    _text(lib.arv_get_device_serial_nbr(index)),
                    _text(lib.arv_get_device_protocol(index)),
                )
                for index in range(lib.arv_get_n_devices())
            ]
        if not network:
            self._last_devices = devices
        return devices

    def discover_unless_busy(self) -> list[Device]:
        """Like ``discover()``, but the last result while another search is running."""
        if _DISCOVERY_LOCK.locked():
            return list(self._last_devices)
        return self.discover()

    def enable_network(self, enabled: bool) -> None:
        """Include GigE cameras in searches. Call with ``_DISCOVERY_LOCK`` held."""
        lib = self.lib
        switch = lib.arv_enable_interface if enabled else lib.arv_disable_interface
        switch(NETWORK_PROTOCOL.encode())

    def checked(self, function: ct._CFuncPtr, *args: object):
        error = ct.POINTER(_GError)()
        result = function(*args, ct.byref(error))
        if error:
            try:
                message = _text(error.contents.message)
            finally:
                self._glib.g_error_free(error)
            raise AravisError(f"{getattr(function, '__name__', 'Aravis')}: {message}")
        return result

    def formats(self, camera: int) -> tuple[str, ...]:
        count = ct.c_uint()
        pointer = self.checked(
            self.lib.arv_camera_dup_available_pixel_formats_as_strings,
            camera,
            ct.byref(count),
        )
        if not pointer:
            return ()
        try:
            strings = (ct.c_char_p * count.value).from_address(pointer)
            return tuple(_text(value) for value in strings)
        finally:
            # The string pointers belong to the camera. Only the array is owned here.
            self._glib.g_free(pointer)


class Capture:
    """Own a camera and stream. Stop acquisition before releasing either."""

    def __init__(self, api: Aravis, device: Device) -> None:
        self.api = api
        self.camera: int = 0
        self.stream: int = 0
        self.serial = ""  # as the camera itself reports it
        self.last_status: int | None = None
        self._pixel_byte_order = "<"
        with _DISCOVERY_LOCK:
            api.enable_network(device.protocol == NETWORK_PROTOCOL)
            self.camera = api.checked(api.lib.arv_camera_new, device.id.encode())
        if not self.camera:
            raise AravisError(f"Could not open {device.id}")
        try:
            self.serial = _text(
                api.checked(api.lib.arv_camera_get_device_serial_number, self.camera)
            )
            if device.serial and not _same_serial(device.serial, self.serial):
                raise AravisError(
                    "Camera serial changed during discovery. Refresh the list."
                )
        except AravisError:
            self.close()
            raise

    def start(self) -> None:
        api, camera = self.api, self.camera
        # Some Blackfly models expose this selector for Mono16.
        if api.checked(
            api.lib.arv_camera_is_feature_available, camera, b"PixelBigEndian"
        ) and api.checked(api.lib.arv_camera_get_boolean, camera, b"PixelBigEndian"):
            self._pixel_byte_order = ">"
        payload = api.checked(api.lib.arv_camera_get_payload, camera)
        if not payload:
            raise AravisError("Camera reported an empty image payload")
        self.stream = api.checked(api.lib.arv_camera_create_stream, camera, None, None)
        if not self.stream:
            raise AravisError("Camera could not create a stream")
        for _ in range(4):
            buffer = api.lib.arv_buffer_new_allocate(payload)
            if not buffer:
                raise AravisError("Could not allocate a frame buffer")
            api.lib.arv_stream_push_buffer(self.stream, buffer)
        api.checked(api.lib.arv_camera_start_acquisition, camera)

    def read(self, timeout_us: int = 500_000) -> np.ndarray | None:
        if not self.stream:
            return None
        lib = self.api.lib
        buffer = lib.arv_stream_timeout_pop_buffer(self.stream, timeout_us)
        self.last_status = lib.arv_buffer_get_status(buffer) if buffer else None
        if not buffer:
            return None
        try:
            if self.last_status != 0:
                return None
            return _mono_image(lib, buffer, self._pixel_byte_order)
        finally:
            lib.arv_stream_push_buffer(self.stream, buffer)

    def close(self) -> None:
        camera, self.camera = self.camera, 0
        stream, self.stream = self.stream, 0
        if stream:
            try:
                self.api.checked(self.api.lib.arv_camera_stop_acquisition, camera)
            except AravisError:
                # A disconnected camera cannot acknowledge the stop command.
                pass
            finally:
                self.api.unref(stream)
        if camera:
            self.api.unref(camera)


@lru_cache(maxsize=1)
def runtime() -> Aravis:
    """Load the selected runtime, unpacking the shipped archive once per user."""
    if sys.platform != "win32" or ct.sizeof(ct.c_void_p) != 8:
        raise AravisError("The bundled Aravis runtime requires 64-bit Windows")
    if folder := os.environ.get("CAMACONDA_ARAVIS_DIR"):
        return Aravis(Path(folder).resolve())
    try:
        version = sha256(_ARCHIVE.read_bytes()).hexdigest()[:16]
        root = (
            Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "Camaconda" / "aravis"
        )
        target = root / version
        with ZipFile(_ARCHIVE) as archive:
            _unpack(archive, target)
        return Aravis(target)
    except OSError as error:
        raise AravisError(
            f"Could not unpack the bundled Aravis runtime: {error}"
        ) from error


# --- Private helpers ---


def _unpack(archive: ZipFile, target: Path) -> None:
    """Fill ``target`` with the files of ``archive`` that are missing or differ."""
    if not _missing_or_changed(archive, target):
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=target.parent) as temporary:
        stage = Path(temporary) / "runtime"
        archive.extractall(stage)
        if not target.exists():
            try:
                stage.rename(target)
            except OSError:  # another Camaconda instance finished unpacking first
                if not target.is_dir():
                    raise
        for name in _missing_or_changed(archive, target):
            (stage / name).replace(target / name)


def _missing_or_changed(archive: ZipFile, target: Path) -> list[str]:
    """Files of ``archive`` whose content in ``target`` is not the same."""

    def same(name: str) -> bool:
        path = target / name
        return path.is_file() and path.read_bytes() == archive.read(name)

    return [name for name in archive.namelist() if not same(name)]


class _GError(ct.Structure):
    _fields_ = [("domain", ct.c_uint), ("code", ct.c_int), ("message", ct.c_char_p)]


def _same_serial(listed: str, reported: str) -> bool:
    """Whether both name one camera: Point Grey lists its USB serial number in hex."""
    if listed == reported:
        return True
    try:
        return int(listed, 16) == int(reported)
    except ValueError:
        return False


def _text(value: bytes | None) -> str:
    return value.decode("utf-8", errors="replace") if value else ""


def _mono_image(lib: ct.CDLL, buffer: int, byte_order: str) -> np.ndarray:
    pixel_format = lib.arv_buffer_get_image_pixel_format(buffer)
    bits = _PIXEL_BITS.get(pixel_format)
    if bits is None:
        raise AravisError(
            f"Unsupported image format 0x{pixel_format:08x}. Use unpacked Mono8 through Mono16."
        )
    width = lib.arv_buffer_get_image_width(buffer)
    height = lib.arv_buffer_get_image_height(buffer)
    pad_x, pad_y = ct.c_int(), ct.c_int()
    lib.arv_buffer_get_image_padding(buffer, ct.byref(pad_x), ct.byref(pad_y))
    dtype = np.dtype("u1" if bits == 8 else f"{byte_order}u2")
    row_bytes = width * dtype.itemsize
    stride = row_bytes + pad_x.value
    required = (height - 1) * stride + row_bytes
    size = ct.c_size_t()
    address = lib.arv_buffer_get_image_data(buffer, ct.byref(size))
    if (
        not address
        or width <= 0
        or height <= 0
        or stride < row_bytes
        or size.value < required
    ):
        raise AravisError("Camera delivered an incomplete monochrome image")
    view = (ct.c_ubyte * required).from_address(address)
    return np.ndarray(
        (height, width), dtype=dtype, buffer=view, strides=(stride, dtype.itemsize)
    ).astype(dtype.newbyteorder("="), copy=True)
