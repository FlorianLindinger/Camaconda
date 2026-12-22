"""Windows console appearance and interactive messages."""

from __future__ import annotations

import contextlib
import os
import sys
import time
from pathlib import Path
from typing import Any, Callable, Generator, Iterable, List, Optional, TextIO, Tuple, Union

from pyapp.DONT_CHANGE.scripts.diagnostics import note_ignored
from pyapp.DONT_CHANGE.scripts.errors import LaunchCancelled

# Message styles. Every launcher window uses the same few, so they look alike:
#   print_heading   "── Title ────"              sections
#   print_step      "» Installing packages ..."  something that may take a while
#   print_info      grey text                    notes and details
#   print_success   " OK " badge + text          a finished task
#   print_warn      " ! " badge + text           something to look at; the task goes on
#   print_error     " ERROR " badge + text       the task failed
#   ask / wait_for_enter / print_choices         questions and menus
ANSI_ERROR = "\x1b[1;37;41m"  # white on red
ANSI_SUCCESS = "\x1b[1;37;42m"  # white on green
ANSI_WARNING = "\x1b[1;30;43m"  # black on yellow
ANSI_HEADING = "\x1b[1;36m"  # bold cyan
ANSI_CAUTION = "\x1b[1;38;2;255;165;0m"  # bold orange
ANSI_GOOD = "\x1b[32m"  # green
ANSI_DIM = "\x1b[90m"  # grey
ANSI_BOLD = "\x1b[1m"
ANSI_RESET = "\033[0m"
# Called by show_console() before the console comes up (scripts/desktop/splash.py closes its window).
BEFORE_SHOW_CONSOLE: List[Callable[[], None]] = []


def enable_ansi() -> None:
    """Turn on ANSI color processing for this console (classic conhost needs it explicitly)."""
    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32
        for handle_id in (-11, -12):  # stdout, stderr
            handle = kernel32.GetStdHandle(handle_id)
            mode = ctypes.c_uint32()
            if kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
                kernel32.SetConsoleMode(handle, mode.value | 0x0004)  # ENABLE_VIRTUAL_TERMINAL_PROCESSING
    except Exception:
        note_ignored("enable_ansi")


def set_terminal_wrap(enabled: bool) -> None:
    """Set native conhost/ConPTY autowrap; no-wrap overwrites the rightmost cell, not a scroll buffer.

    The watchdog calls this before starting the app. Pipes/files have no console mode and are
    deliberately skipped, so logging and redirected output are never truncated or reformatted.
    """
    try:
        import ctypes
        from ctypes import wintypes

        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.GetStdHandle.argtypes = [wintypes.DWORD]
        kernel.GetStdHandle.restype = wintypes.HANDLE
        kernel.GetConsoleMode.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
        kernel.SetConsoleMode.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        for handle_id in (-11, -12):
            handle = kernel.GetStdHandle(handle_id)
            mode = wintypes.DWORD()
            if kernel.GetConsoleMode(handle, ctypes.byref(mode)):
                desired = mode.value | 2 if enabled else mode.value & ~2  # ENABLE_WRAP_AT_EOL_OUTPUT
                if not kernel.SetConsoleMode(handle, desired):
                    raise ctypes.WinError(ctypes.get_last_error())
    except Exception:
        note_ignored("set terminal output wrapping")


def show_console() -> None:
    """Restore and focus this process's console window (shortcuts start it minimized).

    First runs the callbacks in BEFORE_SHOW_CONSOLE, e.g. closing the splash screen.
    """
    for callback in BEFORE_SHOW_CONSOLE:
        try:
            callback()
        except Exception:
            note_ignored("before show_console")
    unminimize_terminal()
    foreground_terminal()


def use_color() -> bool:
    """Whether to color the output: terminals and CI logs; explicit color opt-in and opt-out win."""
    try:
        interactive = sys.stdout is not None and sys.stdout.isatty()
    except Exception:
        interactive = False
    forced = os.environ.get("FORCE_COLOR", "")
    color = interactive or forced not in ("", "0") or os.environ.get("GITHUB_ACTIONS") == "true"
    return color and "NO_COLOR" not in os.environ and forced != "0"


def styled(msg: Any, style: str) -> str:
    """msg in this style, or unchanged where use_color() says no."""
    if not use_color():
        return str(msg)
    enable_ansi()
    return f"{style}{msg}{ANSI_RESET}"


def print_heading(title: str, width: int = 72, *, style: str = ANSI_HEADING, suffix: str = "") -> None:
    """Print a section heading: a blank line, then "── title ───..."."""
    print()
    line = "─" * max(3, width - len(title) - len(suffix) - 4)
    if suffix:
        print(styled(f"── {title}", style) + styled(suffix, ANSI_GOOD + ANSI_BOLD) + styled(f" {line}", style))
    else:
        print(styled(f"── {title} {line}", style))


def _badge_lines(label: str, style: str, msg: Any) -> str:
    """A colored label before the first line; further lines are indented to match."""
    lines = str(msg).split("\n")
    indent = " " * (len(label) + 3)
    return "\n".join([styled(f" {label} ", style) + " " + lines[0]] + [indent + line for line in lines[1:]])


def print_step(msg: Any) -> None:
    """A step that may take a while (installing, downloading, building)."""
    print(styled("»", ANSI_HEADING) + " " + str(msg), flush=True)


def print_info(msg: Any) -> None:
    """A note or detail."""
    print(styled(msg, ANSI_DIM), flush=True)


def print_success(msg: Any) -> None:
    """A finished task."""
    print(_badge_lines("OK", ANSI_SUCCESS, msg), flush=True)


def print_warn(msg: Any) -> None:
    """Something to look at; the task goes on."""
    print(_badge_lines("!", ANSI_WARNING, msg), flush=True)


def print_error(msg: Any, file: Optional[TextIO] = None) -> None:
    """The task failed."""
    print(_badge_lines("ERROR", ANSI_ERROR, msg), file=file or sys.stdout, flush=True)


_active_tool = ""
_result_visible = False
_tool_outcome = ""
_result_folder: Optional[Path] = None
_in_menu = False
_last_outcome = ""
_step: Optional[Tuple[int, int]] = None  # of the running tool: done, total
_busy_since = 0.0  # when the running tool last started or got an answer
NOTIFY_AFTER_SECONDS = 30
SUMMARY_AFTER_SECONDS = 5


@contextlib.contextmanager
def menu_operation() -> Generator[None, None, None]:
    """Keep feedback for an interactive menu even when the outer batch pause is disabled."""
    global _in_menu
    before = _in_menu
    _in_menu = True
    try:
        yield
    finally:
        _in_menu = before


@contextlib.contextmanager
def tool_progress(label: str) -> Generator[None, None, None]:
    """Report one interactive operation, keeping its result through the closing prompt."""
    global _active_tool, _result_visible, _step
    if not label or not _interactive_terminal():
        yield
        return
    _active_tool = label
    _result_visible = False
    _step = None
    started = time.monotonic()
    enable_ansi()
    _display_tool(label, "RUNNING")
    try:
        yield
    except (KeyboardInterrupt, EOFError, LaunchCancelled):
        show_tool_result(label, "CANCELLED")
        raise
    except SystemExit as error:
        show_tool_result(label, "FAILED" if error.code else "CANCELLED")
        raise
    except Exception:
        show_tool_result(label, "FAILED")
        raise
    else:
        if not _result_visible:
            finish_tool("DONE")
        _print_summary(label, time.monotonic() - started)
    finally:
        _active_tool = ""


def tool_step(done: int, total: int) -> None:
    """Show how far the running tool is, on the taskbar and in the title; nothing without a running tool."""
    global _step
    if _active_tool and not _result_visible and 0 <= done <= total and total > 0:
        _step = (done, total)
        _display_tool(_active_tool, "RUNNING")


def progress_visible() -> bool:
    """Whether tool_step shows anything now."""
    return bool(_active_tool)


def finish_tool(outcome: str, *, folder: Optional[Path] = None) -> None:
    """Override the default success; offer to open ``folder``, or to show it in Explorer if it is a file."""
    global _tool_outcome, _result_folder
    _tool_outcome, _result_folder = outcome, folder
    if _active_tool:
        show_tool_result(_active_tool, outcome)


def tool_cancelled() -> bool:
    return _tool_outcome == "CANCELLED"


def result_folder() -> Optional[Path]:
    return _result_folder


def show_tool_result(label: str, outcome: str, *, fallback: bool = False) -> None:
    """Keep the result visible through the tool's existing prompt without stealing focus."""
    global _result_visible
    if (fallback and _result_visible) or not _interactive_terminal():
        return
    _result_visible = True
    _display_tool(label, outcome)
    if label == _active_tool and outcome != "INPUT REQUIRED":
        _notify_in_background(label, outcome)


def clear_tool_result() -> None:
    """Restore the menu when the user has acknowledged a result."""
    global _result_visible, _tool_outcome, _result_folder
    _tool_outcome, _result_folder = "", None
    if _result_visible:
        _result_visible = False
        set_terminal_title(os.environ.get("PYAPP_TERMINAL_TITLE", "Developer Tools"))
        _highlight("")


def ask(question: str) -> str:
    """Ask for an answer on the same line, after the question in bold."""
    prompt = styled(question.rstrip(), ANSI_BOLD) + " "
    if not _active_tool or _result_visible:
        return input(prompt)
    _display_tool(_active_tool, "INPUT REQUIRED")
    try:
        return input(prompt)
    finally:
        _display_tool(_active_tool, "RUNNING")


def wait_for_enter(message: str = "Press Enter to close this window.") -> None:
    """Keep the window open until Enter (no-op without an interactive console)."""
    with contextlib.suppress(EOFError, KeyboardInterrupt):
        input(styled(message, ANSI_DIM))


def print_fields(rows: Iterable[Union[Tuple[str, object], Tuple[str, object, bool]]], indent: int = 2) -> None:
    """Aligned "label   value" rows; a value whose third item is False is highlighted as a problem."""
    normalized_rows: List[Tuple[str, object, bool]] = []
    for row in rows:
        if len(row) == 3:
            label, value, ok = row
        else:
            label, value = row
            ok = True
        normalized_rows.append((label, value, ok))
    rows = normalized_rows
    width = max((len(label) for label, _, _ in rows), default=0)
    for label, value, ok in rows:
        print(
            " " * indent
            + styled(label.ljust(width), ANSI_DIM)
            + "  "
            + (str(value) if ok else styled(value, ANSI_BOLD + "\x1b[33m"))
        )


def print_choices(options: Iterable[object], start: int = 1, *, style: str = ANSI_HEADING) -> None:
    """A numbered list: "  1  first option"."""
    for index, option in enumerate(options, start):
        print(f"  {styled(str(index).rjust(2), style)}  {option}")


def print_settings_diff(lines: Iterable[str]) -> None:
    """The changes edit_settings made: removed lines in red, added lines in green."""
    for line in lines:
        print("  " + styled(line, "\x1b[31m" if line.startswith("-") else ANSI_GOOD))


def set_terminal_title(title: Optional[str]) -> None:
    """Set the Windows console title when supplied, ignoring unavailable console APIs."""
    if title is None:
        return

    try:
        import ctypes

        clean_name = title.replace("\r", "").replace("\n", "")
        if in_browser_terminal():
            browser_terminal_ui(title=clean_name)
        ctypes.windll.kernel32.SetConsoleTitleW(clean_name)
    except Exception:
        note_ignored("set_terminal_title")


def set_terminal_icon(icon_path: Optional[str]) -> None:
    """Best-effort icon update of the current Windows terminal icon"""
    if icon_path in ("", None):
        return
    icon_path = os.path.normpath(icon_path)
    if in_browser_terminal():
        browser_terminal_ui(icon=icon_path)  # the page's favicon
        return

    import ctypes
    from ctypes import wintypes

    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        hwnd = int(kernel32.GetConsoleWindow() or 0)
        if not hwnd:
            return

        user32 = ctypes.WinDLL("user32", use_last_error=True)

        user32.GetSystemMetrics.argtypes = [ctypes.c_int]
        user32.GetSystemMetrics.restype = ctypes.c_int
        user32.LoadImageW.argtypes = [
            wintypes.HINSTANCE,
            wintypes.LPCWSTR,
            ctypes.c_uint,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_uint,
        ]
        user32.LoadImageW.restype = wintypes.HANDLE
        user32.SendMessageW.argtypes = [
            wintypes.HWND,
            ctypes.c_uint,
            ctypes.c_size_t,
            ctypes.c_size_t,
        ]
        user32.SendMessageW.restype = ctypes.c_size_t
        user32.SetWindowPos.argtypes = [
            wintypes.HWND,
            wintypes.HWND,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_uint,
        ]
        user32.SetWindowPos.restype = wintypes.BOOL

        WM_SETICON = 0x0080
        ICON_SMALL = 0
        ICON_BIG = 1
        IMAGE_ICON = 1
        LR_LOADFROMFILE = 0x0010
        LR_DEFAULTSIZE = 0x0040
        SM_CXSMICON = 49
        SM_CYSMICON = 50
        SM_CXICON = 11
        SM_CYICON = 12
        SWP_NOMOVE = 0x0002
        SWP_NOSIZE = 0x0001
        SWP_NOZORDER = 0x0004
        SWP_NOACTIVATE = 0x0010
        SWP_FRAMECHANGED = 0x0020

        def _load_icon(width: int, height: int) -> int:
            """Load the requested ICO size, falling back to the image's default size."""
            icon = user32.LoadImageW(None, icon_path, IMAGE_ICON, width, height, LR_LOADFROMFILE)
            if not icon:
                icon = user32.LoadImageW(None, icon_path, IMAGE_ICON, 0, 0, LR_LOADFROMFILE | LR_DEFAULTSIZE)
            return int(icon or 0)

        small_icon = _load_icon(
            user32.GetSystemMetrics(SM_CXSMICON),
            user32.GetSystemMetrics(SM_CYSMICON),
        )
        large_icon = _load_icon(
            user32.GetSystemMetrics(SM_CXICON),
            user32.GetSystemMetrics(SM_CYICON),
        )
        if small_icon == 0 and large_icon == 0:
            return

        if small_icon:
            user32.SendMessageW(hwnd, WM_SETICON, ICON_SMALL, small_icon)
        if large_icon:
            user32.SendMessageW(hwnd, WM_SETICON, ICON_BIG, large_icon)
        user32.SetWindowPos(
            hwnd,
            None,
            0,
            0,
            0,
            0,
            SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED,
        )

    except Exception:
        note_ignored("set_terminal_icon")


def set_terminal_app_id(app_id: str) -> None:
    """Try to set System.AppUserModel.ID on the terminal window itself."""

    if not app_id:
        return
    try:
        import ctypes

        from pyapp.DONT_CHANGE.scripts.standalone import com_tools as com

        hwnd = int(ctypes.windll.kernel32.GetConsoleWindow() or 0)
        if not hwnd:
            return
        com.set_window_strings(hwnd, {"System.AppUserModel.ID": (com.PKEY_APP_USER_MODEL_ID, app_id)})
    except Exception:
        note_ignored("set_terminal_app_id")


def unminimize_terminal() -> None:
    """Restore the owned terminal, including a hidden dedicated WT window, without shrinking it."""
    try:
        import ctypes

        if "PYAPP_TERMINAL_WINDOW" in os.environ:
            from pyapp.DONT_CHANGE.scripts.desktop.taskbar_status import terminal_window

            hwnd = terminal_window(include_hidden=True)
        else:
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            hwnd = int(kernel32.GetConsoleWindow() or 0)
        # Only a minimized window: SW_RESTORE would also shrink a window the user maximized.
        if not hwnd or not ctypes.windll.user32.IsIconic(hwnd):
            return
        ctypes.windll.user32.ShowWindow(hwnd, 9)  # 9 means unminimized
    except Exception:
        note_ignored("unminimize_terminal")


def foreground_terminal() -> None:
    """Ask Windows to bring the current console window to the foreground."""
    try:
        import ctypes

        if "PYAPP_TERMINAL_WINDOW" in os.environ:
            from pyapp.DONT_CHANGE.scripts.desktop.taskbar_status import terminal_window

            hwnd = terminal_window(include_hidden=True)
        else:
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            hwnd = int(kernel32.GetConsoleWindow() or 0)
        if not hwnd:
            return
        # A foreground request must also recover a tray-hidden or minimized window.
        # Avoid SW_RESTORE for an already visible window so maximization is preserved.
        user = ctypes.WinDLL("user32", use_last_error=True)
        from ctypes import wintypes

        user.IsWindowVisible.argtypes = [wintypes.HWND]
        user.IsIconic.argtypes = [wintypes.HWND]
        user.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
        user.SetForegroundWindow.argtypes = [wintypes.HWND]
        if not user.IsWindowVisible(hwnd) or user.IsIconic(hwnd):
            user.ShowWindow(hwnd, 9)
        user.SetForegroundWindow(hwnd)
    except Exception:
        note_ignored("foreground_terminal")


def enable_unminimize_and_foreground_terminal_on_first_print() -> None:
    """Wrap stdout and stderr so their first nonempty output restores the console."""

    class unminimize_plus_foreground_terminal_on_first_output:
        """Unminimize a minimized terminal and set to foreground when output is written for the first time."""

        def __init__(self, stream: TextIO) -> None:
            """Store the wrapped output stream and track whether the console has been restored."""
            self.stream = stream
            self._restored = False

        def _restore_if_needed(self, data: object) -> None:
            """Restore and foreground the console once, on the first nonempty write."""
            if self._restored or data in ("", b""):
                return
            self._restored = True
            unminimize_terminal()
            foreground_terminal()

        def write(self, data: str) -> int:
            """Write text to the wrapped stream or terminal target."""
            self._restore_if_needed(data)
            return self.stream.write(data)

        def flush(self) -> None:
            """Flush the wrapped stream when supported."""
            if hasattr(self.stream, "flush"):
                self.stream.flush()

        def isatty(self) -> bool:
            """Return whether the wrapped stream behaves like a terminal."""
            # A replacement stdout or stderr may return a truthy value instead of a bool.
            result: object = getattr(self.stream, "isatty", lambda: False)()
            return bool(result)

        def writable(self) -> bool:
            """Return whether the wrapped stream accepts writes."""
            return True

        def fileno(self) -> int:
            """Return the wrapped stream file descriptor."""
            if hasattr(self.stream, "fileno"):
                return self.stream.fileno()
            raise OSError("Underlying stream does not support fileno()")

        def __getattr__(self, name: str) -> Any:
            """Forward unknown attribute lookups to the wrapped stream."""
            return getattr(self.stream, name)

    # this will unminimize and foreground on first print/error
    sys.stdout = unminimize_plus_foreground_terminal_on_first_output(sys.stdout)
    sys.stderr = unminimize_plus_foreground_terminal_on_first_output(sys.stderr)


def set_terminal_colors(colors: Optional[str]) -> None:
    """colors is in format of windows terminal colors"""
    if colors:
        import re

        if not isinstance(colors, str) or not re.fullmatch(r"[0-9A-Fa-f]{1,2}", colors):
            raise ValueError("Terminal colors must contain one or two hexadecimal digits.")
        if in_browser_terminal():
            # Like `color`, this recolors everything with the default colors, including what was printed.
            browser_terminal_ui(colors=colors)
            return
        try:
            import subprocess

            # The color argument is restricted to hex digits before reaching cmd.exe.
            from pyapp.DONT_CHANGE.pyapp_settings import CMD_EXE

            subprocess.run([CMD_EXE, "/c", "color", colors], check=False)  # noqa: S603
        except Exception:
            note_ignored("set_terminal_colors")


# ---------------------------------------------------------------- browser terminal
#
# The browser terminal shortcut shows the console as a pseudoconsole in the browser (the
# browser_terminal package). Titles and text reach the page through it, but the window icon and
# the `color` command do not: those requests go through the package's ui module instead.


def in_browser_terminal() -> bool:
    """True in a console shown by the browser terminal."""
    try:
        from pyapp.DONT_CHANGE.browser_terminal import ui
        from pyapp.DONT_CHANGE.pyapp_settings import BROWSER_UI_ENV_VAR

        return ui.inside(BROWSER_UI_ENV_VAR)
    except Exception:
        note_ignored("in_browser_terminal")
        return False


def browser_terminal_ui(
    icon: Optional[str] = None,
    colors: Optional[str] = None,
    notify: Optional[str] = None,
    failed: bool = False,
    foreground: bool = False,
    title: Optional[str] = None,
    status: Optional[str] = None,
) -> None:
    """Request browser-terminal appearance, a notification, or explicit foreground attention."""
    try:
        from pyapp.DONT_CHANGE.browser_terminal import ui
        from pyapp.DONT_CHANGE.pyapp_settings import BROWSER_UI_ENV_VAR

        ui.request(
            BROWSER_UI_ENV_VAR,
            icon=icon,
            colors=ui.colors_from_code(colors) if colors else None,
            notify=notify,
            failed=failed,
            foreground=foreground,
            title=title,
            status=status,
        )
    except Exception:
        note_ignored("browser_terminal_ui")


# ---------------------------------------------------------------- editor

# Editors whose "code" command on PATH is a batch file next to the real executable.
_VSCODE_EXECUTABLES = ("Code.exe", "Code - Insiders.exe", "VSCodium.exe", "Cursor.exe")


def _editor_executable() -> Optional[str]:
    """VS Code (or a fork) found via the "code" command, preferring the .exe over bin\\code.cmd."""
    import shutil

    found = shutil.which("code")
    if not found:
        return None
    if found.lower().endswith((".cmd", ".bat")):
        # bin\code.cmd sits one folder below Code.exe. Starting the .exe directly avoids
        # cmd.exe parsing the file path (a folder like "R&D" would otherwise break it).
        install_dir = str(Path(os.path.normpath(str(Path(found).absolute()))).parent.parent)
        for name in _VSCODE_EXECUTABLES:
            candidate = str(Path(install_dir) / name)
            if Path(candidate).is_file():
                return candidate
    return found


def open_in_editor(path: str) -> None:
    """Open a file preferably in VS Code with fallback in Windows notepad. Lazily imports subprocess."""
    import subprocess

    if not Path(path).exists():
        raise FileNotFoundError(path)
    # The editor keeps running after the launcher; do not hand it the launcher's variables
    # (they would leak into its integrated terminals), or one that makes Code.exe act as Node.
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.upper().startswith("PYAPP_") and key.upper() != "ELECTRON_RUN_AS_NODE"
    }
    editor = _editor_executable()
    if editor is None:
        # Launching the local editor or Windows color command is intentional.
        from pyapp.DONT_CHANGE.pyapp_settings import NOTEPAD_EXE

        subprocess.Popen([NOTEPAD_EXE, path], env=env)  # noqa: S603
    elif editor.lower().endswith((".cmd", ".bat")):
        # Batch files run through cmd.exe: always quote, so & ( ) ^ in the path stay literal.
        # Launching the local editor or Windows color command is intentional.
        subprocess.Popen(f'"{editor}" "{path}"', env=env)  # noqa: S603
    else:
        # Launching the local editor or Windows color command is intentional.
        subprocess.Popen([editor, path], env=env)  # noqa: S603


# --- Private helpers ---


def _interactive_terminal() -> bool:
    # These two double-click wrappers own the final pause, unlike hooks and unattended callers.
    title = os.environ.get("PYAPP_TERMINAL_TITLE", "").lower()
    return (
        os.name == "nt"
        and sys.stdout is not None
        and sys.stdout.isatty()
        and not os.environ.get("CI")
        and (
            os.environ.get("PYAPP_ENTRYPOINT_NO_PAUSE") != "1"
            or (_in_menu and sys.stdin is not None and sys.stdin.isatty())
            or title in ("run_all_tests.cmd", "setup - run first and after folder move.cmd")
        )
    )


def _display_tool(label: str, outcome: str) -> None:
    global _busy_since, _last_outcome
    if outcome == "RUNNING" and _last_outcome != "RUNNING":
        _busy_since = time.monotonic()
    _last_outcome = outcome
    step = f" {_step[0]}/{_step[1]}" if outcome == "RUNNING" and _step else ""
    set_terminal_title(f"{outcome}{step} - {label}")
    _highlight(outcome)


def _highlight(outcome: str) -> None:
    """Use the current Windows Terminal tab, or the classic console's taskbar button."""
    try:
        from pyapp.DONT_CHANGE.scripts.desktop import taskbar_status

        # Explorer can hand a double-clicked .cmd to Windows Terminal without setting WT_SESSION.
        hwnd = 0 if os.environ.get("WT_SESSION") else taskbar_status.terminal_window()
        finished = outcome in ("DONE", "FAILED")
        attention = outcome in ("INPUT REQUIRED", "CHECK OUTPUT", "NO TESTS", "NO AFFECTED TESTS")
        if hwnd:
            from pyapp.DONT_CHANGE.scripts.standalone import taskbar

            state = {
                "RUNNING": taskbar.TBPF_INDETERMINATE,
                "PASSED": taskbar.TBPF_NORMAL,
                "DONE": taskbar.TBPF_NORMAL,
                "FAILED": taskbar.TBPF_ERROR,
            }.get(outcome, taskbar.TBPF_PAUSED if attention else taskbar.TBPF_NOPROGRESS)
            if outcome == "RUNNING" and _step:
                taskbar.set_progress(hwnd, taskbar.TBPF_NORMAL, *_step)
            else:
                taskbar.set_progress(hwnd, state)
            if finished:
                taskbar.flash(hwnd)
        else:
            # OSC 9;4 sets progress on the current terminal tab.
            progress = {"RUNNING": "3;0", "PASSED": "1;100", "DONE": "1;100", "FAILED": "2;100"}.get(
                outcome, "4;100" if attention else "0;0"
            )
            if outcome == "RUNNING" and _step:
                progress = f"1;{100 * _step[0] // _step[1]}"
            print(f"\033]9;4;{progress}\a", end="", flush=True)
            if finished:
                print("\a", end="", flush=True)
    except Exception:
        note_ignored("developer tool taskbar result")


def _print_summary(label: str, seconds: float) -> None:
    """The last line of a tool that took a while or made something: result, duration and where it is."""
    if _last_outcome not in ("DONE", "PASSED") or (seconds < SUMMARY_AFTER_SECONDS and _result_folder is None):
        return
    minutes, rest = divmod(round(seconds), 60)
    parts = [label, f"{minutes} min {rest} s" if minutes else f"{rest} s"]
    if _result_folder is not None:
        parts.append(str(_result_folder))
    print()
    print(styled(f"{_last_outcome}  ", ANSI_GOOD + ANSI_BOLD) + " · ".join(parts))


def _notify_in_background(label: str, outcome: str) -> None:
    """Tell about a long operation that ended while another window was in front."""
    if outcome == "CANCELLED" or time.monotonic() - _busy_since < NOTIFY_AFTER_SECONDS:
        return
    try:
        if not _terminal_in_background():
            return
        from pyapp.DONT_CHANGE.scripts.config import settings
        from pyapp.DONT_CHANGE.scripts.desktop import win_notifications
        from pyapp.DONT_CHANGE.scripts.desktop.shortcuts import project_app_id

        name = settings().program_name
        win_notifications.show(
            f"{label}: {outcome.lower()}",
            name,
            project_app_id(name),
            display_name=name,
            open_path=str(_result_folder) if _result_folder else None,
        )
    except Exception:
        note_ignored("developer tool notification")


def _terminal_in_background() -> bool:
    """True if this console's window is known and another one is in front."""
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32")
    user32 = ctypes.WinDLL("user32")
    kernel32.GetConsoleWindow.restype = wintypes.HWND
    user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
    user32.GetAncestor.restype = wintypes.HWND
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    # In Windows Terminal the console window is a hidden one that the visible window owns.
    window = user32.GetAncestor(kernel32.GetConsoleWindow(), 3)  # GA_ROOTOWNER
    return bool(window and user32.IsWindowVisible(window) and user32.GetForegroundWindow() != window)
