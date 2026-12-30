"""The program name in ASCII art at the top of windows that stay open for a while.

Shown by Setup, the dev tools, the first-time installation of Python or packages, and at the
start of an app with a terminal; never twice in the same window, and not at all in GitHub Actions
or when show_program_name_banner is False. The font is data/fonts/pyapp-grid.tlf.
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path
from typing import Dict, List, Optional, Sequence

from pyapp.DONT_CHANGE.pyapp_settings import BANNER_COLORS, BANNER_FONT_PATH
from pyapp.DONT_CHANGE.scripts.console_tools import ANSI_RESET, enable_ansi, use_color
from pyapp.DONT_CHANGE.scripts.settings.config import app_version_text, settings

_shown = False
# The console window that shows the banner already. Child processes inherit it: one in the same
# window does not print it again, one in a new window (the app's terminal) does.
SHOWN_IN_CONSOLE_ENV = "PYAPP_BANNER_CONSOLE"
REVEAL_SECONDS = 0.2
REVEAL_FRAMES = 12
HARD_BLANK = "\x7f"  # how the font marks a space that belongs to a character


def load_font() -> Dict[str, List[str]]:
    """Return {character: rows} of the banner font (a TOIlet file)."""
    with Path(BANNER_FONT_PATH).open(encoding="utf-8", errors="replace") as stream:
        lines = stream.read().splitlines()
    fields = lines[0][6:].split()
    height, comment_lines = int(fields[0]), int(fields[4])
    position = 1 + comment_lines
    glyphs = {}

    def read_glyph() -> Optional[List[str]]:
        nonlocal position
        rows = lines[position : position + height]
        if len(rows) < height:
            return None
        position += height
        end_mark = rows[-1][-1:] if rows[-1] else ""
        return [row.rstrip(end_mark) if end_mark else row for row in rows]

    # Required characters: ASCII 32..126, then the German characters FIGlet always defines.
    for code in [*range(32, 127), 196, 214, 220, 228, 246, 252, 223]:
        rows = read_glyph()
        if rows is None:
            break
        glyphs[chr(code)] = rows
    # Code-tagged characters: a line "code [comment]", then the rows.
    while position < len(lines):
        tag = lines[position].split(None, 1)
        position += 1
        if not tag:
            continue
        try:
            code = int(tag[0], 0)
        except ValueError:
            continue
        rows = read_glyph()
        if rows is None:
            break
        if code >= 0:
            glyphs[chr(code)] = rows
    return glyphs


def render(text: str) -> List[str]:
    """The rows of text in the banner font; characters the font lacks are left out."""
    glyphs = load_font()
    height = len(next(iter(glyphs.values())))
    result = [""] * height
    import unicodedata

    for character in unicodedata.normalize("NFC", text):
        rows = glyphs.get(character)
        if rows is None:
            continue
        width = max(len(row) for row in rows)
        result = [line + row.ljust(width) for line, row in zip(result, rows)]
    result = [line.replace(HARD_BLANK, " ") for line in result]
    while result and not result[-1].strip():
        result.pop()
    while result and not result[0].strip():
        result.pop(0)
    return [line.rstrip() for line in result]


# Fonts of the classic console that have every block character of the banner font; Windows 11
# ships them. Consolas, its default, lacks the quadrants (U+2596-U+259F).
BLOCK_FONTS = ("Cascadia Mono", "Cascadia Code")


def font_has_glyphs(face: str, text: str) -> bool:
    """True when the installed font `face` has a glyph for every character of text (GDI)."""
    import ctypes
    from ctypes import wintypes

    gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
    gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
    gdi32.CreateCompatibleDC.restype = wintypes.HDC
    gdi32.CreateFontW.argtypes = [ctypes.c_int] * 5 + [wintypes.DWORD] * 8 + [wintypes.LPCWSTR]
    gdi32.CreateFontW.restype = wintypes.HFONT
    gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
    gdi32.SelectObject.restype = wintypes.HGDIOBJ
    gdi32.GetTextFaceW.argtypes = [wintypes.HDC, ctypes.c_int, wintypes.LPWSTR]
    gdi32.GetGlyphIndicesW.argtypes = [wintypes.HDC, wintypes.LPCWSTR, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    gdi32.GetGlyphIndicesW.restype = wintypes.DWORD
    gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
    gdi32.DeleteDC.argtypes = [wintypes.HDC]
    dc = gdi32.CreateCompatibleDC(None)
    font = gdi32.CreateFontW(-16, 0, 0, 0, 400, 0, 0, 0, 1, 0, 0, 0, 0, face)  # 1: DEFAULT_CHARSET
    try:
        gdi32.SelectObject(dc, font)
        # GDI silently substitutes another font for one that is not installed.
        selected = ctypes.create_unicode_buffer(64)
        gdi32.GetTextFaceW(dc, 64, selected)
        if selected.value.lower() != face.lower():
            return False
        indices = (wintypes.WORD * len(text))()
        gdi32.GetGlyphIndicesW(dc, text, len(text), indices, 1)  # 1: GGI_MARK_NONEXISTING_GLYPHS
        return all(index != 0xFFFF for index in indices)
    finally:
        gdi32.DeleteObject(font)
        gdi32.DeleteDC(dc)


def console_can_show(text: str) -> bool:
    """Make sure this console can display text: in a classic console window whose font lacks
    glyphs, switch it to a font that has them. False when that is not possible.

    Windows Terminal, the browser terminal and redirected output fall back to other fonts for
    missing glyphs themselves, so only the classic console (conhost) is changed.
    """
    import ctypes
    from ctypes import wintypes

    class _ConsoleFont(ctypes.Structure):  # CONSOLE_FONT_INFOEX
        _fields_ = (
            ("cbSize", wintypes.ULONG),
            ("nFont", wintypes.DWORD),
            ("dwFontSize", wintypes._COORD),
            ("FontFamily", wintypes.UINT),
            ("FontWeight", wintypes.UINT),
            ("FaceName", wintypes.WCHAR * 32),
        )

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    hwnd = int(kernel32.GetConsoleWindow() or 0)
    name = ctypes.create_unicode_buffer(64)
    ctypes.windll.user32.GetClassNameW(hwnd, name, 64)
    if not hwnd or name.value != "ConsoleWindowClass":
        return True
    output = kernel32.GetStdHandle(-11)
    info = _ConsoleFont()
    info.cbSize = ctypes.sizeof(_ConsoleFont)
    if not kernel32.GetCurrentConsoleFontEx(output, False, ctypes.byref(info)):
        return True  # stdout is not this console (redirected)
    if font_has_glyphs(info.FaceName, text):
        return True
    for face in BLOCK_FONTS:
        if font_has_glyphs(face, text):
            info.FaceName = face
            info.nFont = 0
            return bool(kernel32.SetCurrentConsoleFontEx(output, False, ctypes.byref(info)))
    return False


def version_label(version: str) -> str:
    """ "v1.2.0" for "1.2.0"; a version with its own letters stays as it is."""
    return "v" + version if version[:1].isdigit() else version


def colored(row: str, colors: Sequence[str], width: int, start: int = 0) -> str:
    """row with a left-to-right gradient through colors ("#rrggbb") over width columns; row begins in column start."""
    stops = [tuple(int(color[i : i + 2], 16) for i in (1, 3, 5)) for color in colors]
    result = []
    for column, character in enumerate(row, start):
        if character != " ":
            position = column / max(width - 1, 1) * (len(stops) - 1)
            index = min(int(position), max(len(stops) - 2, 0))
            left, right = stops[index], stops[min(index + 1, len(stops) - 1)]
            rgb = (round(a + (b - a) * (position - index)) for a, b in zip(left, right))
            result.append("\x1b[38;2;" + ";".join(map(str, rgb)) + "m")
        result.append(character)
    return "".join(result) + ANSI_RESET


def reveal(rows: List[str], colors: Sequence[str]) -> None:
    """Draw the colored rows from left to right within REVEAL_SECONDS; the cursor ends below them."""
    width = max(len(row) for row in rows)
    up = f"\x1b[{len(rows)}A"
    edges = [round(width * frame / REVEAL_FRAMES) for frame in range(REVEAL_FRAMES + 1)]
    print("\x1b[?25l" + "\n" * len(rows), end="", flush=True)  # hidden cursor, and room for the rows
    try:
        for start, end in zip(edges, edges[1:]):
            lines = (f"\x1b[{start + 1}G{colored(row[start:end], colors, width, start)}\n" for row in rows)
            print(up + "".join(lines), end="", flush=True)
            time.sleep(REVEAL_SECONDS / REVEAL_FRAMES)
    finally:
        print("\x1b[?25h", end="", flush=True)


def print_banner(*, show_version: bool = True, animate: bool = False, blank_after: bool = True) -> None:
    """Print the program name and optionally its version once per process and window.

    Parameters
    ----------
    show_version
        Whether the app's version follows below the name.
    animate
        Whether the name appears from left to right; only in a terminal with color.
    blank_after
        Whether an empty line follows. False when a heading comes next, which starts with one.
    """
    global _shown
    if _shown:
        return
    _shown = True
    if os.environ.get("GITHUB_ACTIONS") == "true":
        return  # only noise in a workflow's log
    try:
        console = _console_window()
        if console and os.environ.get(SHOWN_IN_CONSOLE_ENV) == console:
            return
        s = settings()
        if not s.show_program_name_banner:
            return
        version = app_version_text(s) if show_version else ""
        below = (version_label(version) + "\n" if version else "") + ("\n" if blank_after else "")
        print_rows(render(s.program_name), s.program_name, below, animate=animate)
        if console:
            os.environ[SHOWN_IN_CONSOLE_ENV] = console
    except Exception:
        from pyapp.DONT_CHANGE.scripts.diagnostics import note_ignored

        note_ignored("print_banner")


def print_rows(rows: List[str], name: str, below: str, *, animate: bool = False) -> None:
    """Print the rows of render(), or the plain name where this window cannot show them, then ``below``."""
    import shutil

    columns, height = shutil.get_terminal_size((120, 30))
    plain = [name, "=" * len(name)]
    if not rows or max(len(row) for row in rows) >= columns:
        rows = plain  # too wide for the window
    elif not _can_show("".join({character for row in rows for character in row if ord(character) > 127})):
        rows = plain  # the window's font would show the block characters as boxes
    if use_color() and BANNER_COLORS:
        enable_ansi()
        if animate and sys.stdout.isatty() and len(rows) < height:
            reveal(rows, BANNER_COLORS)
        else:
            width = max(len(row) for row in rows)
            print("\n".join(colored(row, BANNER_COLORS, width) for row in rows), flush=True)
        print(below, end="", flush=True)
    else:
        print("\n".join(rows) + "\n" + below, end="", flush=True)


def _console_window() -> str:
    """This process's console window handle as text; "" without a console or outside Windows."""
    if os.name != "nt":
        return ""
    import ctypes

    return str(ctypes.windll.kernel32.GetConsoleWindow() or "")


def _can_show(text: str) -> bool:
    """console_can_show(text), but a failing check never costs the banner: then it is printed as before."""
    if not text:
        return True
    try:
        return console_can_show(text)
    except Exception:
        from pyapp.DONT_CHANGE.scripts.diagnostics import note_ignored

        note_ignored("banner: console font check")
        return True


def show_setup_window() -> None:
    """Show this console (shortcuts may start it minimized) with the banner on top."""
    from pyapp.DONT_CHANGE.scripts.console_tools import show_console

    show_console()
    print_banner(animate=True)
