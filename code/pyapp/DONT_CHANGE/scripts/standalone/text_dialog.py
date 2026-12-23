"""A question or message whose text can be selected and copied, unlike in a Windows message box.

show(title, text, buttons) waits for the answer. It is one of Windows' plain dialogs, so it needs no
GUI toolkit; long texts scroll.

Standalone: copy this file anywhere. Standard library only (ctypes); Windows only.
"""

from __future__ import annotations

import struct
from typing import List, Sequence

_WIDTH, _MARGIN, _BUTTON_HEIGHT, _LINE = 340, 7, 14, 8  # Windows' dialog units
_TEXT, _FIRST_BUTTON = 100, 1000  # control numbers


def show(title: str, text: str, buttons: Sequence[str], default: int = 0) -> int:
    """Show the dialog and wait; returns the number of the chosen button, -1 when it was closed.

    Parameters
    ----------
    title
        The window's title.
    text
        Any length; line breaks as "\\n".
    buttons
        Labels from left to right; "&" before a letter makes it the key.
    default
        Number of the button that Enter presses.
    """
    import ctypes
    from ctypes import wintypes

    # A program with the manifest for Windows' newer controls has no text box before this.
    ctypes.WinDLL("comctl32").InitCommonControls()
    user = ctypes.WinDLL("user32")
    procedure_type = ctypes.WINFUNCTYPE(
        ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM
    )
    user.DialogBoxIndirectParamW.argtypes = [
        wintypes.HINSTANCE,
        ctypes.c_void_p,
        wintypes.HWND,
        procedure_type,
        wintypes.LPARAM,
    ]
    user.DialogBoxIndirectParamW.restype = ctypes.c_ssize_t
    user.SetDlgItemTextW.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.LPCWSTR]
    user.GetDlgItem.argtypes = [wintypes.HWND, ctypes.c_int]
    user.GetDlgItem.restype = wintypes.HWND
    for name in ("SetFocus", "SetForegroundWindow"):
        getattr(user, name).argtypes = [wintypes.HWND]
    user.EndDialog.argtypes = [wintypes.HWND, ctypes.c_ssize_t]
    user.GetActiveWindow.restype = wintypes.HWND

    def handle(window: int, message: int, value: int, _extra: int) -> int:
        opened, command, cancel = 0x110, 0x111, 2
        if message == opened:
            user.SetDlgItemTextW(window, _TEXT, text.replace("\n", "\r\n"))
            user.SetFocus(user.GetDlgItem(window, _FIRST_BUTTON + default))  # not the text: it would be selected
            user.SetForegroundWindow(window)
            return 0
        number = value & 0xFFFF
        if message == command and (number == cancel or number >= _FIRST_BUTTON):  # cancel: Escape or the X
            user.EndDialog(window, 1 if number == cancel else number)  # 0 and -1 mean an error
            return 1
        return 0

    procedure = procedure_type(handle)
    template = ctypes.create_string_buffer(_template(title, text, buttons, default))
    answer = user.DialogBoxIndirectParamW(None, template, user.GetActiveWindow(), procedure, 0)
    return answer - _FIRST_BUTTON if answer >= _FIRST_BUTTON else -1


# --- Private helpers ---


def _template(title: str, text: str, buttons: Sequence[str], default: int) -> bytes:
    """The dialog in the layout Windows reads (DLGTEMPLATE)."""
    child, tab_stop, group, border, scroll = 0x50000000, 0x10000, 0x20000, 0x800000, 0x200000
    multiline, scrolls, read_only, default_button = 0x4, 0x40, 0x800, 0x1
    popup, caption, system_menu, modal_frame, centered, font = 0x80000000, 0xC00000, 0x80000, 0x80, 0x800, 0x40
    in_front = 0x200
    wrapped = sum(1 + len(line) // 85 for line in text.split("\n"))
    text_height = min(max(wrapped, 3), 30) * _LINE + 8
    height = text_height + _BUTTON_HEIGHT + 3 * _MARGIN
    style = popup | caption | system_menu | modal_frame | centered | font | in_front
    header = struct.pack("<LLHhhhhHH", style, 0, 1 + len(buttons), 0, 0, _WIDTH, height, 0, 0)
    parts: List[bytes] = [header + _string(title) + struct.pack("<H", 9) + _string("Segoe UI")]
    edit, button = 0x81, 0x80
    area = (_MARGIN, _MARGIN, _WIDTH - 2 * _MARGIN, text_height)
    box = child | tab_stop | border | scroll | multiline | scrolls | read_only
    parts.append(_control(box, area, _TEXT, edit, ""))
    widths = [max(60, 8 + 4 * len(label)) for label in buttons]
    left = _WIDTH - _MARGIN - sum(widths) - _MARGIN * (len(buttons) - 1)
    for number, (label, width) in enumerate(zip(buttons, widths)):
        place = (left, height - _BUTTON_HEIGHT - _MARGIN, width, _BUTTON_HEIGHT)
        kind = child | tab_stop | (group if number == 0 else 0) | (default_button if number == default else 0)
        parts.append(_control(kind, place, _FIRST_BUTTON + number, button, label))
        left += width + _MARGIN
    result = b""
    for part in parts:
        result += b"\0" * (-len(result) % 4) + part  # each control starts at a multiple of 4 bytes
    return result


def _control(style: int, area: Sequence[int], number: int, kind: int, label: str) -> bytes:
    return struct.pack("<LLhhhhHHH", style, 0, *area, number, 0xFFFF, kind) + _string(label) + struct.pack("<H", 0)


def _string(text: str) -> bytes:
    return (text + "\0").encode("utf-16-le")
