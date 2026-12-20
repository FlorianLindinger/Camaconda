"""The launcher's side of the startup splash: when to show it, with which icon and message.

The window itself is scripts/standalone/splash.py, run as its own isolated process. The launcher's
stdin pipe owns its lifetime: EOF also closes it after a parent crash. Missing Tk never prevents
app startup.
"""

from __future__ import annotations

import contextlib
import os
import subprocess
import sys
import threading
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Generator, List, Union

from pyapp.DONT_CHANGE.scripts.standalone.splash import (
    MESSAGE_FONT,
    MESSAGE_LINES,
    MESSAGE_ROOM,
    MESSAGE_SIZE,
    wrap_message,
)

SPLASH_SCRIPT = Path(__file__).resolve().parents[1] / "standalone" / "splash.py"


def warn_about_long_messages(settings: Union[ModuleType, SimpleNamespace]) -> List[str]:
    """Warn about splash_screen_messages that need more than MESSAGE_LINES lines; returns them."""
    from pyapp.DONT_CHANGE.scripts.console_tools import print_warn

    if not getattr(settings, "show_splash_screen_for_no_terminal_start", False):
        return []
    too_long = [message for message in settings.splash_screen_messages if not _message_fits(message)]
    for message in too_long:
        print_warn(
            f"A line of splash_screen_messages needs more than {MESSAGE_LINES} lines on the splash screen, "
            f'so its end is cut off. Shorten it in developer_settings.py: "{message}"'
        )
    return too_long


def _message_for_this_start(settings: Union[ModuleType, SimpleNamespace], advance: bool) -> str:
    """The next line of splash_screen_messages; each start shows the next one (per PC, kept in
    generated/). The preview shows the one the next start will show, without moving on."""
    messages = [m for m in getattr(settings, "splash_screen_messages", ()) if isinstance(m, str) and m.strip()]
    if not messages:
        return ""
    from pyapp.DONT_CHANGE.pyapp_settings import SPLASH_MESSAGE_INDEX_PATH

    state = Path(SPLASH_MESSAGE_INDEX_PATH)
    try:
        index = int(state.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        index = 0
    if advance:
        with contextlib.suppress(OSError):
            state.write_text(str((index + 1) % len(messages)), encoding="utf-8")
    return messages[index % len(messages)]


def _message_fits(message: str) -> bool:
    """Whether the splash can show the whole message; measured with GDI, as Tk takes longer to load."""
    if os.name != "nt":
        return True
    import ctypes
    from ctypes import wintypes

    gdi = ctypes.WinDLL("gdi32", use_last_error=True)
    gdi.CreateCompatibleDC.argtypes = [wintypes.HDC]
    gdi.CreateCompatibleDC.restype = wintypes.HDC
    gdi.CreateFontW.argtypes = [*[ctypes.c_int] * 5, *[wintypes.DWORD] * 8, wintypes.LPCWSTR]
    gdi.CreateFontW.restype = wintypes.HFONT
    gdi.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
    gdi.SelectObject.restype = wintypes.HGDIOBJ
    gdi.GetTextExtentPoint32W.argtypes = [wintypes.HDC, wintypes.LPCWSTR, ctypes.c_int, ctypes.POINTER(wintypes.SIZE)]
    gdi.DeleteObject.argtypes = [wintypes.HGDIOBJ]
    gdi.DeleteDC.argtypes = [wintypes.HDC]
    dc = gdi.CreateCompatibleDC(None)
    font = gdi.CreateFontW(-MESSAGE_SIZE, 0, 0, 0, 400, 0, 0, 0, 1, 0, 0, 0, 0, MESSAGE_FONT)  # DEFAULT_CHARSET
    previous = gdi.SelectObject(dc, font)

    def measure(text: str) -> int:
        size = wintypes.SIZE()
        gdi.GetTextExtentPoint32W(dc, text, len(text.encode("utf-16-le")) // 2, ctypes.byref(size))
        return size.cx

    try:
        return wrap_message(message, measure, MESSAGE_ROOM)[1]
    finally:
        gdi.SelectObject(dc, previous)
        gdi.DeleteObject(font)
        gdi.DeleteDC(dc)


def _icon_path() -> str:
    """The app icon for the splash, decided in about a millisecond: icon.png, unless its bytes are
    the shipped placeholder's, then the bundled default icon. (Notifications compare decoded
    pixels instead, which needs WPF and takes ~0.7 s; a re-saved placeholder is the only case
    where the two can differ.)"""
    import hashlib

    from pyapp.DONT_CHANGE.pyapp_settings import DEFAULT_ICON_DIR, ICON_PLACEHOLDER_HASHES, ICON_PNG_PATH

    default = str(Path(DEFAULT_ICON_DIR) / "default_icon.png")
    try:
        data = Path(ICON_PNG_PATH).read_bytes()
    except OSError:
        return default
    return default if hashlib.sha256(data).hexdigest() in ICON_PLACEHOLDER_HASHES else ICON_PNG_PATH


def helper_command(
    settings: Union[ModuleType, SimpleNamespace], minimum_seconds: float = 0.5, preview: bool = False
) -> List[str]:
    """The splash process's command line; app starts and the preview tool share it, so the preview
    shows exactly what a start shows (name, icon, message, version, look)."""
    version = getattr(settings, "app_version", None)  # None: no version shown
    command = [
        sys.executable,
        "-I",
        "-S",
        str(SPLASH_SCRIPT),
        settings.program_name,
        _icon_path(),
        _message_for_this_start(settings, advance=not preview),
        str(minimum_seconds),
        version.strip() if isinstance(version, str) else "",
    ]
    return [*command, "preview"] if preview else command


def picture_command(settings: Union[ModuleType, SimpleNamespace], path: str, flat: bool) -> List[str]:
    """The command that saves the splash as a PNG for a compiled app, with the first message."""
    messages = [m for m in getattr(settings, "splash_screen_messages", ()) if isinstance(m, str) and m.strip()]
    command = helper_command(settings, preview=True)
    command[6] = messages[0] if messages else ""
    command[-1:] = ["flat-picture" if flat else "picture", path]
    return command


@contextlib.contextmanager
def startup_splash(settings: Union[ModuleType, SimpleNamespace], mode: str = "") -> Generator[bool, None, None]:
    """Show during startup; no-terminal minimum visibility runs independently of handoff.

    Yields whether a splash shows, so the start can keep it until the app's first window.
    """
    child = None
    if (
        mode == "no_terminal"
        and getattr(settings, "show_splash_screen_for_no_terminal_start", False)
        and (not settings.start_minimized or settings.start_maximized)
    ):
        from pyapp.DONT_CHANGE.scripts.diagnostics import note_ignored

        try:
            child = subprocess.Popen(  # noqa: S603 - fixed helper, separate literal arguments
                helper_command(settings),
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
        except Exception:
            note_ignored("start splash screen")
    from pyapp.DONT_CHANGE.scripts.console_tools import BEFORE_SHOW_CONSOLE

    def close_now() -> None:
        # The console comes up for progress, a question or an error: no splash in front of it,
        # and no minimum time.
        if child is not None and child.poll() is None:
            child.kill()

    if child is not None:
        BEFORE_SHOW_CONSOLE.append(close_now)
    try:
        yield child is not None
    finally:
        if close_now in BEFORE_SHOW_CONSOLE:
            BEFORE_SHOW_CONSOLE.remove(close_now)
        if child is not None:
            if child.stdin is not None:
                child.stdin.close()

            def reap() -> None:
                try:
                    child.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait()

            threading.Thread(target=reap, daemon=True).start()
