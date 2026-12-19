"""Minimal Windows COM helpers (ctypes, no pywin32): GUIDs, HRESULTs and the AppUserModelID.

Shared by scripts/desktop/shortcuts.py (the ID stored in a .lnk), console_tools.py (the ID of
the console window) and app_window_settings.py (the ID and relaunch command of the app's own
windows), so pinned shortcuts and their windows group together in the taskbar.

Standalone: copy this file anywhere. Standard library only (ctypes); Windows only.
"""

from __future__ import annotations

import ctypes
import uuid
from ctypes import wintypes
from typing import Dict, Mapping, Protocol, Tuple, Union

HRESULT = ctypes.c_long
# COM method pointer type (stdcall); CFUNCTYPE only so the module imports on non-Windows tools.
METHOD = getattr(ctypes, "WINFUNCTYPE", ctypes.CFUNCTYPE)
UNUSED_METHOD = ctypes.c_void_p  # vtable slot that is never called
VT_BOOL, VT_LPWSTR = 11, 31
RPC_E_CHANGED_MODE = 0x80010106


class GUID(ctypes.Structure):
    _fields_ = (
        ("Data1", wintypes.DWORD),
        ("Data2", wintypes.WORD),
        ("Data3", wintypes.WORD),
        ("Data4", ctypes.c_ubyte * 8),
    )


def guid(text: str) -> GUID:
    """GUID structure from its text form, e.g. "886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99"."""
    parsed = uuid.UUID(text)
    return GUID(parsed.time_low, parsed.time_mid, parsed.time_hi_version, (ctypes.c_ubyte * 8)(*parsed.bytes[8:]))


class PROPERTYKEY(ctypes.Structure):
    _fields_ = (("fmtid", GUID), ("pid", wintypes.DWORD))


class PROPVARIANT(ctypes.Structure):
    """PROPVARIANT declared for a string (VT_LPWSTR); set_properties writes a bool into the same place."""

    _fields_ = (
        ("vt", ctypes.c_ushort),
        ("reserved1", ctypes.c_ushort),
        ("reserved2", ctypes.c_ushort),
        ("reserved3", ctypes.c_ushort),
        ("string_value", ctypes.c_wchar_p),
        # The union in the Windows structure is two pointers wide (24 bytes on x64, 16 on x86);
        # without this, SetValue may read past the end of a shorter buffer.
        ("padding", ctypes.c_void_p),
    )


class IPropertyStore(ctypes.Structure):
    pass


PropertyStorePointer = ctypes.POINTER(IPropertyStore)


class PropertyStoreReference(Protocol):
    """Public structural type for a pointer exposing an IPropertyStore."""

    @property
    def contents(self) -> IPropertyStore: ...


class _IPropertyStoreVTable(ctypes.Structure):
    _fields_ = (
        ("QueryInterface", UNUSED_METHOD),
        ("AddRef", UNUSED_METHOD),
        ("Release", METHOD(ctypes.c_ulong, PropertyStorePointer)),
        ("GetCount", UNUSED_METHOD),
        ("GetAt", UNUSED_METHOD),
        ("GetValue", UNUSED_METHOD),
        ("SetValue", METHOD(HRESULT, PropertyStorePointer, ctypes.POINTER(PROPERTYKEY), ctypes.POINTER(PROPVARIANT))),
        ("Commit", METHOD(HRESULT, PropertyStorePointer)),
    )


IPropertyStore._fields_ = [("vtable", ctypes.POINTER(_IPropertyStoreVTable))]

IID_PROPERTY_STORE = guid("886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99")
_APP_USER_MODEL = "9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3"
PKEY_APP_USER_MODEL_ID = PROPERTYKEY(guid(_APP_USER_MODEL), 5)
# What pinning a window to the taskbar stores when no shortcut with the window's ID exists.
PKEY_RELAUNCH_COMMAND = PROPERTYKEY(guid(_APP_USER_MODEL), 2)
PKEY_RELAUNCH_ICON = PROPERTYKEY(guid(_APP_USER_MODEL), 3)
PKEY_RELAUNCH_DISPLAY_NAME = PROPERTYKEY(guid(_APP_USER_MODEL), 4)
# True: the Start menu does not promote the shortcut as newly added.
PKEY_EXCLUDE_FROM_SHOW_IN_NEW_INSTALL = PROPERTYKEY(guid(_APP_USER_MODEL), 8)


def check_hresult(result: int, action: str) -> None:
    """Raise OSError naming the failed COM call and the Windows error message."""
    if result >= 0:
        return
    code = result & 0xFFFFFFFF
    try:
        message = ctypes.FormatError(code).strip()
    except Exception:
        message = "unknown error"
    raise OSError(f"{action} failed with HRESULT 0x{code:08X}: {message}")


def co_initialize() -> bool:
    """CoInitialize this thread; returns whether co_uninitialize() must be called afterwards."""
    ole32 = ctypes.WinDLL("ole32", use_last_error=True)
    ole32.CoInitialize.argtypes = [ctypes.c_void_p]
    ole32.CoInitialize.restype = HRESULT
    result = ole32.CoInitialize(None)
    if result < 0 and (result & 0xFFFFFFFF) != RPC_E_CHANGED_MODE:
        check_hresult(result, "CoInitialize")
    return result in (0, 1)  # S_OK, S_FALSE


def co_uninitialize(needed: bool) -> None:
    if needed:
        ctypes.WinDLL("ole32", use_last_error=True).CoUninitialize()


def set_properties(store: PropertyStoreReference, values: Mapping[str, Tuple[PROPERTYKEY, Union[str, bool]]]) -> None:
    """Write properties ({name for errors: (key, value)}), commit them and release the store."""
    try:
        for name, (key, content) in values.items():
            value = PROPVARIANT()
            if isinstance(content, bool):
                value.vt = VT_BOOL
                # VARIANT_BOOL: 16 bits, -1 for true, where the string pointer would be.
                ctypes.c_short.from_buffer(value, PROPVARIANT.string_value.offset).value = -1 if content else 0
            else:
                value.vt = VT_LPWSTR
                value.string_value = content
            check_hresult(
                store.contents.vtable.contents.SetValue(store, ctypes.byref(key), ctypes.byref(value)),
                f"SetValue({name})",
            )
        check_hresult(store.contents.vtable.contents.Commit(store), "Commit(IPropertyStore)")
    finally:
        store.contents.vtable.contents.Release(store)


def set_window_strings(hwnd: int, values: Dict[str, Tuple[PROPERTYKEY, str]]) -> None:
    """Set string properties of any top-level window (also another process's), e.g. its AppUserModel.ID.

    The window's frame is redrawn afterwards, so the taskbar picks up a new identity at once.
    """
    shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    shell32.SHGetPropertyStoreForWindow.argtypes = [
        wintypes.HWND,
        ctypes.POINTER(GUID),
        ctypes.POINTER(PropertyStorePointer),
    ]
    shell32.SHGetPropertyStoreForWindow.restype = HRESULT
    should_uninitialize = co_initialize()
    try:
        store = PropertyStorePointer()
        check_hresult(
            shell32.SHGetPropertyStoreForWindow(
                wintypes.HWND(hwnd), ctypes.byref(IID_PROPERTY_STORE), ctypes.byref(store)
            ),
            f"SHGetPropertyStoreForWindow for hwnd 0x{hwnd:016X}",
        )
        set_properties(store, values)
    finally:
        co_uninitialize(should_uninitialize)
    # SWP_NOSIZE | SWP_NOMOVE | SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED
    ctypes.WinDLL("user32", use_last_error=True).SetWindowPos(hwnd, None, 0, 0, 0, 0, 0x1 | 0x2 | 0x4 | 0x10 | 0x20)
