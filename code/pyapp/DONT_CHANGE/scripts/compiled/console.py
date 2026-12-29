"""The console window of a compiled app: its look, the print prefixes and what it shows at the end.

The launcher prepares the terminal of folder starts (scripts/runtime/bg_watchdog.py, process_exit.py). A
compiled app does that itself, but only for a window that opened for it: a program that a person or a
script starts in an existing terminal must not recolor that window or keep it waiting.
"""

from __future__ import annotations

import contextlib
import os
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable, Mapping, Optional, Sequence

OUTCOME_ICON_PREFIX = "outcome-"  # icon files in the build's package
_FAILURE_COLORS = "0F"  # as in process_exit.py: the red traceback stays readable
_PREFIXES = ("print_prefix", "input_prefix", "print_postfix", "input_postfix")


def has_own_window(program: Path) -> bool:
    """Whether this console opened for the program: a double-click or shortcut, or the browser terminal."""
    if not all(stream is not None and stream.isatty() for stream in (sys.stdin, sys.stdout)):
        return False
    from ..console_tools import in_browser_terminal

    if in_browser_terminal():
        return True
    from ..standalone.app_uninstall import _path_of

    # The bootloader's and the supervising process belong to the program, too. Nuitka runs the inner
    # program from a temporary folder, so the folders can differ.
    own = {program.name.lower(), Path(_path_of(os.getpid())).name.lower()}
    return all(Path(_path_of(process)).name.lower() in own for process in _console_processes())


class ConsoleWindow:
    """The program's own console window."""

    def __init__(self, options: Mapping[str, Any], package: Path) -> None:
        """``options`` are the "console" options of the build; ``package`` has the icons of the outcomes."""
        from ..console_tools import in_browser_terminal

        self.settings = SimpleNamespace(**options)
        self.package = package
        self.browser = in_browser_terminal()

    def prepare(self, on_top: bool) -> None:
        """Title, colors, window options and banner. ``on_top`` replaces terminal_always_on_top."""
        from .. import console_tools
        from ..banner import print_rows
        from ..desktop import taskbar_status

        s = self.settings
        steps: Sequence[Callable[[], object]] = (
            lambda: self._window_options(on_top),
            lambda: console_tools.set_terminal_colors(s.colors),
            lambda: console_tools.set_terminal_title(s.terminal_title),
            lambda: print_rows(s.banner, s.program_name, s.below_banner) if s.banner else None,
            lambda: None if self.browser else taskbar_status.start(s),
        )
        for step in steps:
            with contextlib.suppress(Exception):  # looks only; each on its own
                step()

    def show_end(
        self,
        outcome: str,
        message: str,
        stays_open: bool,
        attention: Sequence[str],
        exit_code: Optional[int] = None,
        log_path: str = "",
    ) -> None:
        """Title, icon and message of the outcome, as process_exit.complete does for folder starts."""
        from .. import console_tools
        from ..desktop.win_notifications import render_title

        # What follows is not the app's output: no prefixes.
        sys.stdout, sys.stderr = sys.__stdout__, sys.__stderr__
        if stays_open or self.browser:
            title = getattr(self.settings, "terminal_title_after_" + outcome)
            if title is not None:
                console_tools.set_terminal_title(render_title(title, outcome, message, exit_code, log_path))
            # Setting the colors repaints what is printed already, so only when they change.
            if stays_open and outcome != "success" and self.settings.colors.upper() not in ("", _FAILURE_COLORS):
                console_tools.set_terminal_colors(_FAILURE_COLORS)
            icon = self.package / f"{OUTCOME_ICON_PREFIX}{'success' if outcome == 'success' else 'failure'}.ico"
            if icon.is_file():
                console_tools.set_terminal_icon(str(icon))
        if self.browser:
            console_tools.browser_terminal_ui(notify=message, failed=outcome != "success", status=outcome)
        if stays_open:
            print()
            show = {"success": console_tools.print_success, "keyboard_interrupt": console_tools.print_warn}
            show.get(outcome, console_tools.print_error)(message)
        if stays_open and "to_front" in attention:
            if self.browser:
                console_tools.browser_terminal_ui(foreground=True)
            else:
                console_tools.unminimize_terminal()
                console_tools.foreground_terminal()
        if not self.browser:
            from ..desktop import taskbar_status

            wanted = {
                "have_running_animation_in_taskbar": self.settings.have_running_animation_in_taskbar,
                f"highlight_on_{outcome}": "highlight" in attention,
                f"taskbar_flash_on_{outcome}": "flash" in attention,
            }
            taskbar_status.finish(SimpleNamespace(**wanted), outcome, stays_open)

    def wait(self) -> None:
        """Keep the window open until Enter."""
        from ..console_tools import ANSI_DIM, styled
        from ..desktop.taskbar_status import terminal_window
        from ..desktop.terminal_window import enable_close

        with contextlib.suppress(Exception):
            window = 0 if self.browser else terminal_window()
            if window and self.settings.confirm_on_close == "block":
                enable_close(window)  # the program is done, so its X may close the window
        # Not input(): that one has the app's input prefix.
        with contextlib.suppress(EOFError, KeyboardInterrupt, OSError, ValueError):
            print(styled("Press Enter to close this window.", ANSI_DIM), flush=True)
            sys.stdin.readline()

    # --- Private helpers ---

    def _window_options(self, on_top: bool) -> None:
        from ..desktop.taskbar_status import terminal_window
        from ..desktop.terminal_window import apply_window_settings

        window = 0 if self.browser else terminal_window()  # 0 also in Windows Terminal, which shares its window
        if not window:
            return
        apply_window_settings(window, self.settings, classic=True, on_top=on_top)
        if self.settings.start_maximized:
            import ctypes

            maximize = 3
            ctypes.WinDLL("user32").ShowWindow(ctypes.c_void_p(window), maximize)


def prefix_output(options: Mapping[str, Any], log_file: str, console: bool, own_window: bool) -> None:
    """Apply the print, input and log prefixes to what the app prints.

    Parameters
    ----------
    options
        The "output" options of the build: the prefix settings and bring_to_front_on_first_print.
    log_file
        The log that sys.stdout and sys.stderr write to; "" without one.
    console
        Whether the build has a console.
    own_window
        Whether the console opened for the program. Its errors are then red, like in folder starts.
    """
    from ..runtime._pyapp_output import PipeSplitter, first_output_callback, install_input_prefix

    texts = {name: options[name] for name in _PREFIXES}
    if not console:
        prefix, postfix = options["log_print_prefix"], options["log_print_postfix"]
        for name in ("stdout", "stderr"):
            stream = getattr(sys, name)
            if (prefix or postfix) and log_file and getattr(stream, "name", None) == log_file:
                setattr(sys, name, PipeSplitter(None, stream, log_timestamp_format=prefix, log_print_postfix=postfix))
        return
    to_front = own_window and options["bring_to_front_on_first_print"]
    if not (any(texts.values()) or own_window):
        return
    on_output: Optional[Callable[[], None]] = first_output_callback(_browser_channel()) if to_front else None
    for name in ("stdout", "stderr"):
        stream = getattr(sys, name)
        if stream is None:
            continue
        splitter = PipeSplitter(
            stream,
            print_timestamp_format=texts["print_prefix"],
            print_postfix=texts["print_postfix"],
            input_timestamp_format=texts["input_prefix"],
            input_postfix=texts["input_postfix"],
            print_red=name == "stderr" and own_window,
        )
        splitter.on_output = on_output
        setattr(sys, name, splitter)
    install_input_prefix(texts["input_prefix"], _browser_channel(), texts["input_postfix"])


# --- Private helpers ---


def _console_processes() -> Sequence[int]:
    """The processes that use this console."""
    import ctypes
    from ctypes import wintypes

    processes = (wintypes.DWORD * 256)()
    count = ctypes.WinDLL("kernel32").GetConsoleProcessList(processes, len(processes))
    return processes[: min(count, len(processes))]


def _browser_channel() -> str:
    from ..console_tools import in_browser_terminal

    if not in_browser_terminal():
        return ""
    from ...pyapp_settings import BROWSER_UI_ENV_VAR

    return os.environ.get(BROWSER_UI_ENV_VAR, "")
