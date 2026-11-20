"""Finding cameras: video device names (Windows DirectShow) and FLIR COM ports."""

import sys

import cv2
import numpy as np

from core.utils import com_port_sort_key, suppress_print

FLIR_USB_VENDOR_ID = 0x09CB


def list_video_devices() -> list[str]:
    """Names of the video devices in OpenCV's DirectShow order (index = device index).

    Windows only; returns an empty list elsewhere or if the names can't be read.
    """
    if sys.platform != "win32":
        return []
    try:
        return _directshow_video_device_names()
    except Exception:  # noqa: BLE001
        return []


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
            return bool(success) and frame is not None and frame.dtype == np.uint16
        finally:
            capture.release()


# --- Private helpers ---


def _directshow_video_device_names() -> list[str]:
    """Read the DirectShow video input device names through COM (needs ``comtypes``)."""
    import warnings
    from ctypes import POINTER, c_int, c_ulong, c_void_p

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # comtypes warns about new Python versions
        import comtypes
        from comtypes import COMMETHOD, GUID, HRESULT, IUnknown
        from comtypes.persist import IPropertyBag

    class IMoniker(IUnknown):
        _iid_ = GUID("{0000000F-0000-0000-C000-000000000046}")

    class IEnumMoniker(IUnknown):
        _iid_ = GUID("{00000102-0000-0000-C000-000000000046}")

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
        _methods_ = [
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
    names = []
    if not monikers:  # no video device at all
        return names
    while True:
        moniker, fetched = monikers.Next(1)
        if not fetched:
            return names
        properties = moniker.BindToStorage(None, None, IPropertyBag._iid_)
        names.append(str(properties.Read("FriendlyName", pErrorLog=None)))


def _try(function, default=None):
    """Call ``function`` and return ``default`` if it raises (for optional camera features)."""
    try:
        return function()
    except Exception:  # noqa: BLE001
        return default


def _first_not_none(*values):
    for value in values:
        if value is not None:
            return value
    return None
