"""Finding cameras: video device names (Windows DirectShow) and FLIR COM ports."""

import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Protocol, TypeVar

import cv2
import numpy as np
from pyapp.DONT_CHANGE.toolkit.utils import suppress_print
from src.core.utils import com_port_sort_key

FLIR_USB_VENDOR_ID = 0x09CB
_T = TypeVar("_T")
_D = TypeVar("_D")


def list_video_devices() -> list[str]:
    """Names of the video devices in OpenCV's DirectShow order (index = device index).

    Windows only; returns an empty list elsewhere or if the names can't be read.
    """
    return [name for name, _ in list_video_device_paths()]


def list_video_device_paths() -> list[tuple[str, str]]:
    """DirectShow names and device paths in capture-index order."""
    if sys.platform != "win32":
        return []
    try:
        return _directshow_video_devices()
    except Exception:  # noqa: BLE001
        return []


def usb_arrival_order(paths: list[str]) -> dict[str, int]:
    """Windows USB device arrival timestamps for the supplied DirectShow paths."""
    if sys.platform != "win32":
        return {}

    from ctypes import Structure, WinDLL, byref, c_ubyte, c_uint32, c_uint64, c_wchar_p
    from uuid import UUID

    class DevPropKey(Structure):
        _fields_ = [("fmtid", c_ubyte * 16), ("pid", c_uint32)]

    cfg = WinDLL("cfgmgr32")
    # DEVPKEY_Device_LastArrivalDate, stored as a Windows FILETIME.
    key = DevPropKey(
        (c_ubyte * 16).from_buffer_copy(
            UUID("83da6326-97a6-4088-9453-a1923f573b29").bytes_le
        ),
        102,
    )
    arrivals = {}
    for path in paths:
        parts = path.casefold().partition("usb#")[2].split("#")
        if len(parts) < 3 or not parts[0].startswith("vid_"):
            continue
        instance = "\\".join(("USB", *parts[:2]))
        node = c_uint32()
        if cfg.CM_Locate_DevNodeW(byref(node), c_wchar_p(instance), 0) != 0:
            continue
        stamp = c_uint64()
        size = c_uint32(8)
        prop_type = c_uint32()
        result = cfg.CM_Get_DevNode_PropertyW(
            node, byref(key), byref(prop_type), byref(stamp), byref(size), 0
        )
        if result == 0 and size.value == 8 and prop_type.value == 0x10:
            arrivals[path] = stamp.value
    return arrivals


def list_com_ports() -> list[tuple[str, str, bool]]:
    """(port, description, is_flir_device) of all serial ports, sorted."""
    import serial.tools.list_ports  # install as pyserial

    ports = [
        (
            port.device,
            port.description,
            port.vid == FLIR_USB_VENDOR_ID or "boson" in port.description.casefold(),
        )
        for port in serial.tools.list_ports.comports()
    ]
    return sorted(ports, key=lambda port: com_port_sort_key(port[0]))


def has_present_usb_device(*name_parts: str) -> bool:
    """Look up a connected USB device by its Windows display or manufacturer name."""
    if sys.platform != "win32":
        return False
    from ctypes import WinDLL, byref, c_ulong, create_unicode_buffer

    cfg = WinDLL("cfgmgr32")
    present = 0x100  # CM_GETIDLIST_FILTER_PRESENT
    size = c_ulong()
    if cfg.CM_Get_Device_ID_List_SizeW(byref(size), None, present) != 0:
        return False
    ids = create_unicode_buffer(size.value)
    if cfg.CM_Get_Device_ID_ListW(None, ids, size, present) != 0:
        return False
    for instance in "".join(ids).split("\0"):
        if not instance.upper().startswith("USB\\"):
            continue
        device = c_ulong()
        if cfg.CM_Locate_DevNodeW(byref(device), instance, 0) != 0:
            continue
        for key in (1, 12, 13):  # device description, manufacturer, friendly name
            value = create_unicode_buffer(512)
            length = c_ulong(1024)
            if cfg.CM_Get_DevNode_Registry_PropertyW(
                device, key, None, value, byref(length), 0
            ) == 0 and any(part in value.value.casefold() for part in name_parts):
                return True
    return False


@dataclass(frozen=True)
class UsbDriver:
    """Present Windows device, driver service and Device Manager problem code."""

    instance: str
    service: str | None
    problem: int | None
    vendor_id: int = 0
    compatible_ids: tuple[str, ...] = ()


def windows_usb_drivers(vendor_ids: tuple[int, ...] | None = None) -> list[UsbDriver]:
    """Read present USB devices, only of these vendors if given, without opening them."""
    from ctypes import WinDLL, byref, c_ulong, create_unicode_buffer, sizeof

    cfg = WinDLL("cfgmgr32")
    drivers = []
    for instance, vendor in _windows_usb_instances():
        if vendor_ids is not None and vendor not in vendor_ids:
            continue
        node = c_ulong()
        if cfg.CM_Locate_DevNodeW(byref(node), instance, 0) != 0:
            continue  # unplugged since enumeration
        name = create_unicode_buffer(512)
        length = c_ulong(sizeof(name))
        # CM_DRP_SERVICE identifies the driver even on localized Windows.
        result = cfg.CM_Get_DevNode_Registry_PropertyW(
            node, 5, None, name, byref(length), 0
        )
        service = name.value if result == 0 else None
        status, code = c_ulong(), c_ulong()
        problem = None
        if cfg.CM_Get_DevNode_Status(byref(status), byref(code), node, 0) == 0:
            problem = code.value if status.value & 0x400 else 0  # DN_HAS_PROBLEM
        ids = create_unicode_buffer(4096)
        length = c_ulong(sizeof(ids))
        # CM_DRP_COMPATIBLEIDS: names separated by zeros
        result = cfg.CM_Get_DevNode_Registry_PropertyW(
            node, 3, None, ids, byref(length), 0
        )
        compatible = (
            tuple(filter(None, "".join(ids).split("\0"))) if result == 0 else ()
        )
        drivers.append(UsbDriver(instance, service, problem, vendor, compatible))
    return drivers


def connected_usb_vendor_ids() -> set[int]:
    """USB vendor IDs of the connected devices (Windows and Linux; else empty)."""
    if sys.platform == "win32":
        return _try(_windows_usb_vendor_ids, set()) or set()
    ids = set()
    for path in Path("/sys/bus/usb/devices").glob("*/idVendor"):
        vendor = _try(lambda path=path: int(path.read_text().strip(), 16))
        if vendor is not None:
            ids.add(vendor)
    return ids


def delivers_16_bit_video(device_idx: int) -> bool:
    """True if the device sends 16-bit frames when asked for Y16 (what a Boson does)."""
    with suppress_print():
        capture = cv2.VideoCapture(device_idx + cv2.CAP_DSHOW)
        try:
            if not capture.isOpened():
                return False
            capture.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter.fourcc("Y", "1", "6", " "))
            capture.set(cv2.CAP_PROP_CONVERT_RGB, 0)
            success, frame = capture.read()
            return success and frame is not None and frame.dtype == np.uint16
        finally:
            capture.release()


# --- Private helpers ---


def _windows_usb_vendor_ids() -> set[int]:
    return {vendor for _, vendor in _windows_usb_instances()}


def _windows_usb_instances() -> list[tuple[str, int]]:
    from ctypes import WinDLL, byref, c_ulong, create_unicode_buffer

    cfg = WinDLL("cfgmgr32")
    flags = 0x1 | 0x100  # CM_GETIDLIST_FILTER_ENUMERATOR | CM_GETIDLIST_FILTER_PRESENT
    size = c_ulong()
    if cfg.CM_Get_Device_ID_List_SizeW(byref(size), "USB", flags) != 0:
        raise OSError("Windows could not count the USB devices.")
    ids = create_unicode_buffer(size.value)
    if cfg.CM_Get_Device_ID_ListW("USB", ids, size, flags) != 0:
        raise OSError("Windows could not list the USB devices. Refresh to retry.")
    devices: list[tuple[str, int]] = []
    for instance in "".join(ids).split("\0"):  # e.g. USB\VID_2676&PID_BA02\40012345
        hardware = instance.upper().split("\\")
        if len(hardware) > 1 and hardware[1].startswith("VID_"):
            vendor = _try(lambda text=hardware[1][4:8]: int(text, 16))
            if vendor is not None:
                devices.append((instance, vendor))
    return devices


def _directshow_video_devices() -> list[tuple[str, str]]:
    """Read DirectShow video device names and paths through COM."""
    import warnings
    from ctypes import POINTER, c_int, c_ulong, c_void_p

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # comtypes warns about new Python versions
        import comtypes
        from comtypes import COMMETHOD, GUID, HRESULT, IUnknown
        from comtypes.persist import IPropertyBag

    if TYPE_CHECKING:

        class _VideoPropertyBag(Protocol):
            # The comtypes wrapper supplies an omitted in/out VARIANT.
            def Read(self, pszPropName: str, *, pErrorLog: None) -> object: ...

    class IMoniker(IUnknown):
        _iid_ = GUID("{0000000F-0000-0000-C000-000000000046}")

        if TYPE_CHECKING:

            def BindToStorage(
                self, pbc: c_void_p | None, pmkToLeft: c_void_p | None, riid: GUID
            ) -> _VideoPropertyBag: ...

    class IEnumMoniker(IUnknown):
        _iid_ = GUID("{00000102-0000-0000-C000-000000000046}")

        if TYPE_CHECKING:

            def Next(self, celt: int) -> tuple[IMoniker, int]: ...

    # Only BindToStorage is called; the methods before it keep the vtable order right.
    IMoniker._methods_ = [
        COMMETHOD([], HRESULT, "GetClassID", (["in"], c_void_p, "p")),
        COMMETHOD([], HRESULT, "IsDirty"),
        COMMETHOD([], HRESULT, "Load", (["in"], c_void_p, "p")),
        COMMETHOD([], HRESULT, "Save", (["in"], c_void_p, "p"), (["in"], c_int, "f")),
        COMMETHOD([], HRESULT, "GetSizeMax", (["in"], c_void_p, "p")),
        COMMETHOD(
            [],
            HRESULT,
            "BindToObject",
            (["in"], c_void_p, "a"),
            (["in"], c_void_p, "b"),
            (["in"], c_void_p, "c"),
            (["in"], c_void_p, "d"),
        ),
        COMMETHOD(
            [],
            HRESULT,
            "BindToStorage",
            (["in"], c_void_p, "pbc"),
            (["in"], c_void_p, "pmkToLeft"),
            (["in"], POINTER(GUID), "riid"),
            (["out"], POINTER(POINTER(IPropertyBag)), "ppvObj"),
        ),
    ]
    IEnumMoniker._methods_ = [
        COMMETHOD(
            [],
            HRESULT,
            "Next",
            (["in"], c_ulong, "celt"),
            (["out"], POINTER(POINTER(IMoniker)), "rgelt"),
            (["out"], POINTER(c_ulong), "pceltFetched"),
        ),
    ]

    class ICreateDevEnum(IUnknown):
        _iid_ = GUID("{29840822-5B84-11D0-BD3B-00A0C911CE86}")

        if TYPE_CHECKING:

            def CreateClassEnumerator(
                self, clsid: GUID, flags: int
            ) -> IEnumMoniker | None: ...

    ICreateDevEnum._methods_ = [
        COMMETHOD(
            [],
            HRESULT,
            "CreateClassEnumerator",
            (["in"], POINTER(GUID), "clsid"),
            (["out"], POINTER(POINTER(IEnumMoniker)), "ppEnum"),
            (["in"], c_ulong, "flags"),
        ),
    ]

    try:
        comtypes.CoInitialize()
    except OSError:
        pass  # this thread already set up COM differently, which is fine here  # fails harmlessly if the thread already has COM set up
    device_enum = comtypes.CoCreateInstance(
        GUID("{62BE5D10-60EB-11d0-BD3B-00A0C911CE86}"), ICreateDevEnum
    )
    monikers = device_enum.CreateClassEnumerator(
        GUID("{860BB310-5D01-11d0-BD3B-00A0C911CE86}"),
        0,  # video input devices
    )
    devices = []
    if not monikers:  # no video device at all
        return devices
    while True:
        moniker, fetched = monikers.Next(1)
        if not fetched:
            return devices
        properties = moniker.BindToStorage(None, None, IPropertyBag._iid_)
        name = str(properties.Read("FriendlyName", pErrorLog=None))
        path = _try(
            lambda properties=properties: properties.Read("DevicePath", pErrorLog=None)
        )
        devices.append((name, str(path or "")))


def _try(function: Callable[[], _T], default: _D | None = None) -> _T | _D | None:
    """Call ``function`` and return ``default`` if it raises (for optional camera features)."""
    try:
        return function()
    except Exception:  # noqa: BLE001
        return default


def _first_not_none(*values: _T | None) -> _T | None:
    for value in values:
        if value is not None:
            return value
    return None
