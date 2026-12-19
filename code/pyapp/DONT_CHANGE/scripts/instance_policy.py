"""instance_policy: what happens when the app is started while it is already running."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from typing import Any, Dict, List, NamedTuple

from pyapp.DONT_CHANGE.scripts.diagnostics import note_ignored

MB_OK = 0x00
MB_YESNO = 0x04
MB_ICONINFORMATION = 0x40
MB_ICONQUESTION = 0x20
MB_SETFOREGROUND = 0x10000
MB_TOPMOST = 0x40000
IDYES = 6


class Choice(NamedTuple):
    """One button of the dialog: what it returns, its text and the small explanation below it."""

    result: str  # "show", "start" or "replace"
    label: str
    note: str


def message_box(text: str, title: str, flags: int) -> int:
    """Windows dialog; works for launches with and without a terminal."""
    return ctypes.windll.user32.MessageBoxW(None, text, title, flags | MB_SETFOREGROUND | MB_TOPMOST)


def choose(heading: str, details: str, choices: List[Choice], title: str) -> str:
    """Ask with one labeled button per choice, plus Cancel; returns the result or "cancel"."""
    try:
        return _task_dialog(heading, details, choices, title)
    except (AttributeError, OSError):  # an interpreter without the themed Windows controls
        note_ignored("instance dialog with labeled buttons")
    text = "\n".join(part for part in (heading, details) if part)
    for choice in choices:
        question = f"{text}\n\n{choice.label}?\n{choice.note}"
        if message_box(question, title, MB_YESNO | MB_ICONQUESTION) == IDYES:
            return choice.result
    if not choices:
        message_box(text, title, MB_OK | MB_ICONINFORMATION)
    return "cancel"


def decide(policy: str, records: List[Dict[str, Any]], program_name: str) -> str:
    """Return "start", "cancel" or "replace" for the given running instances (may show a dialog).

    The dialog offers only what the policy allows. "cancel" also covers showing the running app.
    Never called while holding the process-registry lock, so other launchers are not blocked
    while a dialog is open.
    """
    if not records or policy == "allow":
        return "start"
    if policy == "replace":
        return "replace"
    if policy not in ("prevent", "focus", "ask"):
        raise ValueError(f"Unknown instance_policy: {policy!r}")
    if policy == "focus" and _show_running(records):
        return "cancel"
    count = len(records)
    heading = f"{program_name} is already running"
    details = [f"{count} copies are open."] if count > 1 else []
    show = policy != "focus" and _has_window(records)
    if not show:
        details.append("It has no window to show.")
    closes = f"Closes all {count} running copies, then starts once." if count > 1 else "Closes it, then starts again."
    available = [
        (show, Choice("show", "Show the running app", "Also brings it back from the system tray.")),
        (policy == "ask", Choice("start", "Open another one", "The running app stays open.")),
        (policy != "prevent", Choice("replace", "Restart", closes)),
    ]
    result = choose(heading, " ".join(details), [choice for offered, choice in available if offered], program_name)
    if result == "show":
        _show_running(records)
        return "cancel"
    return result


# --- Private helpers ---

_HRESULT = ctypes.c_long
_FIRST_BUTTON = 100  # above the IDs of the standard buttons (IDCANCEL is 2)
_TDCBF_CANCEL, _TDCBF_CLOSE = 0x08, 0x20
_TDF_USE_HICON_MAIN, _TDF_ALLOW_CANCEL, _TDF_COMMAND_LINKS, _TDF_SIZE_TO_CONTENT = 0x02, 0x08, 0x10, 0x01000000
_TDN_CREATED = 0


class _DialogButton(ctypes.Structure):
    _layout_ = "ms"  # commctrl.h packs both structures; Python 3.14 wants the layout named with _pack_
    _pack_ = 1
    _fields_ = (("id", ctypes.c_int), ("text", wintypes.LPCWSTR))


class _DialogConfig(ctypes.Structure):
    _layout_ = "ms"
    _pack_ = 1
    _fields_ = (
        ("size", wintypes.UINT),
        ("parent", wintypes.HWND),
        ("instance", wintypes.HINSTANCE),
        ("flags", ctypes.c_int),
        ("common_buttons", ctypes.c_int),
        ("title", wintypes.LPCWSTR),
        ("main_icon", wintypes.HICON),
        ("main_instruction", wintypes.LPCWSTR),
        ("content", wintypes.LPCWSTR),
        ("button_count", wintypes.UINT),
        ("buttons", ctypes.POINTER(_DialogButton)),
        ("default_button", ctypes.c_int),
        ("radio_button_count", wintypes.UINT),
        ("radio_buttons", ctypes.c_void_p),
        ("default_radio_button", ctypes.c_int),
        ("verification_text", wintypes.LPCWSTR),
        ("expanded_information", wintypes.LPCWSTR),
        ("expanded_control_text", wintypes.LPCWSTR),
        ("collapsed_control_text", wintypes.LPCWSTR),
        ("footer_icon", wintypes.HICON),
        ("footer", wintypes.LPCWSTR),
        ("callback", ctypes.c_void_p),
        ("callback_data", ctypes.c_void_p),
        ("width", wintypes.UINT),
    )


def _task_dialog(heading: str, details: str, choices: List[Choice], title: str) -> str:
    """Windows' own dialog with large labeled buttons and the app's icon (TaskDialogIndirect)."""
    from pyapp.DONT_CHANGE.pyapp_settings import ICON_PATH

    show = ctypes.WinDLL("comctl32").TaskDialogIndirect
    show.argtypes = [ctypes.POINTER(_DialogConfig), ctypes.POINTER(ctypes.c_int), ctypes.c_void_p, ctypes.c_void_p]
    show.restype = _HRESULT
    user = ctypes.WinDLL("user32", use_last_error=True)
    user.LoadImageW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT, *[ctypes.c_int] * 2, wintypes.UINT]
    user.LoadImageW.restype = wintypes.HANDLE
    user.DestroyIcon.argtypes = [wintypes.HICON]
    user.SetForegroundWindow.argtypes = [wintypes.HWND]
    user.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, *[ctypes.c_int] * 4, wintypes.UINT]

    def on_event(hwnd: int, event: int, _wparam: int, _lparam: int, _data: int) -> int:
        if event == _TDN_CREATED:  # in front of other windows, as MB_SETFOREGROUND | MB_TOPMOST
            user.SetWindowPos(hwnd, wintypes.HWND(-1), 0, 0, 0, 0, 0x0001 | 0x0002)  # NOSIZE, NOMOVE
            user.SetForegroundWindow(hwnd)
        return 0

    callback_type = ctypes.WINFUNCTYPE(
        _HRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM, ctypes.c_ssize_t
    )
    callback = callback_type(on_event)  # referenced until the dialog has closed
    buttons = (_DialogButton * len(choices))(
        *((_FIRST_BUTTON + i, f"{choice.label}\n{choice.note}") for i, choice in enumerate(choices))
    )
    icon = user.LoadImageW(None, ICON_PATH, 1, 0, 0, 0x10 | 0x40)  # IMAGE_ICON, LR_LOADFROMFILE | LR_DEFAULTSIZE
    config = _DialogConfig()
    config.size = ctypes.sizeof(config)
    config.flags = _TDF_ALLOW_CANCEL | _TDF_SIZE_TO_CONTENT
    config.common_buttons = _TDCBF_CANCEL if len(choices) > 1 else _TDCBF_CLOSE
    config.title = title
    config.main_instruction = heading
    config.content = details or None
    if icon:
        config.flags |= _TDF_USE_HICON_MAIN
        config.main_icon = icon
    if choices:
        config.flags |= _TDF_COMMAND_LINKS
        config.button_count = len(choices)
        config.buttons = buttons
        config.default_button = _FIRST_BUTTON
    config.callback = ctypes.cast(callback, ctypes.c_void_p)
    pressed = ctypes.c_int()
    try:
        result = show(ctypes.byref(config), ctypes.byref(pressed), None, None)
    finally:
        if icon:
            user.DestroyIcon(icon)
    if result < 0:
        raise OSError(f"TaskDialogIndirect failed: 0x{result & 0xFFFFFFFF:08X}")
    index = pressed.value - _FIRST_BUTTON
    return choices[index].result if 0 <= index < len(choices) else "cancel"


def _has_window(records: List[Dict[str, Any]]) -> bool:
    from pyapp.DONT_CHANGE.scripts.desktop.windows_focus import instance_window

    for record in records:
        try:
            if instance_window(record):
                return True
        except Exception:
            note_ignored("look for the running app's window")
    return False


def _show_running(records: List[Dict[str, Any]]) -> bool:
    """Bring the first running instance that has a window to the front."""
    from pyapp.DONT_CHANGE.scripts.desktop.windows_focus import focus_instance

    for record in records:
        try:
            if focus_instance(record) == "focused":
                return True
        except Exception:
            note_ignored("focus_instance")
    return False
