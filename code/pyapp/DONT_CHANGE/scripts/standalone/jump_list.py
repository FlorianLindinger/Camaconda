"""The tasks in a taskbar button's right-click menu (its jump list), for one AppUserModelID.

set_tasks(app_id, tasks) replaces the "Tasks" section that Windows shows for every taskbar
button and pinned shortcut with that ID; an empty list removes it. Explorer keeps the list, so
it is written once (by Setup), not on every start.

Standalone: copy this file anywhere, together with com_tools.py (needs com_tools.py next to it,
in one package folder). Standard library only (ctypes); Windows only.
"""

from __future__ import annotations

import ctypes
from typing import Any, Callable, List, NamedTuple

from . import com_tools as com

CLSCTX_INPROC_SERVER = 1
CLSID_DESTINATION_LIST = com.guid("77F10CF0-3DB5-4966-B520-B7C54FD35ED6")
IID_CUSTOM_DESTINATION_LIST = com.guid("6332DEBF-87B5-4670-90C0-5E57B408A49E")
CLSID_ENUMERABLE_OBJECT_COLLECTION = com.guid("2D3468C1-36A7-43B6-AC24-D3F02FD9607A")
IID_OBJECT_COLLECTION = com.guid("5632B1A4-E38A-400A-928A-D4CD63230295")
IID_OBJECT_ARRAY = com.guid("92CA9DCD-5622-4BBA-A805-5E9F541BD8C9")
CLSID_SHELL_LINK = com.guid("00021401-0000-0000-C000-000000000046")
IID_SHELL_LINK = com.guid("000214F9-0000-0000-C000-000000000046")
PKEY_TITLE = com.PROPERTYKEY(com.guid("F29F85E0-4FF9-1068-AB91-08002B27B3D9"), 2)
PKEY_IS_SEPARATOR = com.PROPERTYKEY(com.guid("9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3"), 6)
VT_BOOL = 11
SW_SHOWMINNOACTIVE = 7


class Task(NamedTuple):
    """One entry: shown as ``title``, runs ``program`` with ``arguments``, with icon number ``icon_index`` of ``icon``."""

    title: str
    program: str
    arguments: str
    icon: str
    icon_index: int = 0
    minimized: bool = False  # start the program's window minimized, without activating it


# A line between groups of tasks.
SEPARATOR = Task("", "", "", "")


def set_tasks(app_id: str, tasks: List[Task]) -> None:
    """Replace the jump list tasks of ``app_id``; ``[]`` removes them. Raises OSError on failure.

    "" means the calling program itself: its .exe file, or the AppUserModelID it set.
    """
    should_uninitialize = com.co_initialize()
    try:
        destinations = _create(CLSID_DESTINATION_LIST, IID_CUSTOM_DESTINATION_LIST)
        try:
            if app_id:
                com.check_hresult(_call(destinations, 3, ctypes.c_wchar_p)(destinations, app_id), "SetAppID")
            if not tasks:
                # DeleteList: nothing to show; a list never written is no error.
                _call(destinations, 10, ctypes.c_wchar_p)(destinations, app_id or None)
                return
            slots = ctypes.c_uint()
            removed = ctypes.c_void_p()
            com.check_hresult(
                _call(destinations, 4, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)(
                    destinations, ctypes.byref(slots), ctypes.byref(IID_OBJECT_ARRAY), ctypes.byref(removed)
                ),
                "BeginList",
            )
            _release(removed)
            collection = _create(CLSID_ENUMERABLE_OBJECT_COLLECTION, IID_OBJECT_COLLECTION)
            try:
                for task in tasks:
                    link = _shell_link(task)
                    try:
                        com.check_hresult(_call(collection, 5, ctypes.c_void_p)(collection, link), "AddObject")
                    finally:
                        _release(link)
                array = ctypes.c_void_p()
                com.check_hresult(
                    _call(collection, 0, ctypes.c_void_p, ctypes.c_void_p)(
                        collection, ctypes.byref(IID_OBJECT_ARRAY), ctypes.byref(array)
                    ),
                    "QueryInterface(IObjectArray)",
                )
                try:
                    com.check_hresult(_call(destinations, 7, ctypes.c_void_p)(destinations, array), "AddUserTasks")
                finally:
                    _release(array)
            finally:
                _release(collection)
            com.check_hresult(_call(destinations, 8)(destinations), "CommitList")
        finally:
            _release(destinations)
    finally:
        com.co_uninitialize(should_uninitialize)


# --- Private helpers ---


def _call(interface: ctypes.c_void_p, index: int, *argtypes: Any) -> Callable[..., int]:
    """Method ``index`` of a COM interface's method table, to call with the interface first."""
    table = ctypes.cast(interface, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    return com.METHOD(com.HRESULT, ctypes.c_void_p, *argtypes)(table[index])


def _release(interface: ctypes.c_void_p) -> None:
    if interface:
        table = ctypes.cast(interface, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        com.METHOD(ctypes.c_ulong, ctypes.c_void_p)(table[2])(interface)


def _create(clsid: com.GUID, iid: com.GUID) -> ctypes.c_void_p:
    ole32 = ctypes.WinDLL("ole32", use_last_error=True)
    ole32.CoCreateInstance.argtypes = [
        ctypes.POINTER(com.GUID),
        ctypes.c_void_p,
        ctypes.c_uint,
        ctypes.POINTER(com.GUID),
        ctypes.POINTER(ctypes.c_void_p),
    ]
    ole32.CoCreateInstance.restype = com.HRESULT
    instance = ctypes.c_void_p()
    com.check_hresult(
        ole32.CoCreateInstance(
            ctypes.byref(clsid), None, CLSCTX_INPROC_SERVER, ctypes.byref(iid), ctypes.byref(instance)
        ),
        "CoCreateInstance",
    )
    return instance


def _shell_link(task: Task) -> ctypes.c_void_p:
    """An in-memory shell link for the task, titled (or marked as a separator) through its property store."""
    link = _create(CLSID_SHELL_LINK, IID_SHELL_LINK)
    try:
        store = ctypes.c_void_p()
        if task != SEPARATOR:
            com.check_hresult(_call(link, 20, ctypes.c_wchar_p)(link, task.program), "SetPath")
            com.check_hresult(_call(link, 11, ctypes.c_wchar_p)(link, task.arguments), "SetArguments")
            com.check_hresult(
                _call(link, 17, ctypes.c_wchar_p, ctypes.c_int)(link, task.icon, task.icon_index), "SetIconLocation"
            )
            com.check_hresult(_call(link, 7, ctypes.c_wchar_p)(link, task.title), "SetDescription")
            if task.minimized:
                com.check_hresult(_call(link, 15, ctypes.c_int)(link, SW_SHOWMINNOACTIVE), "SetShowCmd")
        com.check_hresult(
            _call(link, 0, ctypes.c_void_p, ctypes.c_void_p)(
                link, ctypes.byref(com.IID_PROPERTY_STORE), ctypes.byref(store)
            ),
            "QueryInterface(IPropertyStore)",
        )
        if task == SEPARATOR:
            _mark_separator(store)
        else:
            com.set_properties(ctypes.cast(store, com.PropertyStorePointer), {"System.Title": (PKEY_TITLE, task.title)})
    except BaseException:
        _release(link)
        raise
    return link


def _mark_separator(store: ctypes.c_void_p) -> None:
    """Set System.AppUserModel.IsDestListSeparator = True on a link's property store, then release it."""
    try:
        value = com.PROPVARIANT()
        value.vt = VT_BOOL
        # The union starts after the 8-byte header: VARIANT_TRUE (-1) as a 16-bit value.
        ctypes.memmove(ctypes.addressof(value) + 8, ctypes.byref(ctypes.c_short(-1)), 2)
        com.check_hresult(
            _call(store, 6, ctypes.c_void_p, ctypes.c_void_p)(
                store, ctypes.byref(PKEY_IS_SEPARATOR), ctypes.byref(value)
            ),
            "SetValue(System.AppUserModel.IsDestListSeparator)",
        )
        com.check_hresult(_call(store, 7)(store), "Commit(IPropertyStore)")
    finally:
        _release(store)
