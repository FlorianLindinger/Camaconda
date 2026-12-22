"""Print and log prefixes, for folder launches (script_wrapper.py) and compiled apps (compiled/console.py).

Imported inside the app's interpreter, so: standard library only, Python 3.8 compatible, and a name
that cannot collide with the app's modules.
"""

from __future__ import annotations

import codecs
import contextlib
import json
import re
import sys
import threading
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Optional, TextIO, Union

# app_api_support.record_output once issue_log_lines records output.
record_output: Optional[Callable[[str], None]] = None
# Passes on output that was written below Python, so that the log keeps the order (NativeOutput.take).
take_native_output: Optional[Callable[[], None]] = None
_ANSI_ESCAPE = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07]*(?:\x07|\x1b\\)|[@-Z\\-_])")


def format_prefix(fmt: Optional[str]) -> str:
    """Current local time in the configured prefix format, or ""."""
    return datetime.now().astimezone().strftime(fmt) if fmt else ""


class _BinarySplitter:
    """Mirror binary writes to the original stream and an incrementally decoded text log."""

    def __init__(self, owner: PipeSplitter) -> None:
        self.owner = owner
        self.decoder = codecs.getincrementaldecoder(owner.encoding or "utf-8")("replace")

    def write(self, data: Union[bytes, bytearray]) -> int:
        if data and self.owner.on_output is not None:
            self.owner.on_output()
        if take_native_output is not None:
            take_native_output()
        with self.owner._lock:
            target = getattr(self.owner.print_stream, "buffer", None)
            if target is not None:
                target.write(data)
            else:
                self.owner._write_console(data.decode(self.owner.encoding or "utf-8", "replace"))
            if self.owner.log_stream is not None:
                self.owner.log_stream.write(self.decoder.decode(data))
            self.owner.flush()
        return len(data)

    def flush(self) -> None:
        self.owner.flush()

    def __getattr__(self, name: str) -> Any:
        stream = self.owner.print_stream
        if stream is None:
            raise AttributeError(name)
        return getattr(stream.buffer, name)


class PipeSplitter:
    """Mirror text to the console stream and an optional log, with per-line prefixes and postfixes.

    The *_postfix texts go at the end of each line (before its line break) and after input prompts;
    like the prefixes, they accept strftime codes.
    """

    def __init__(
        self,
        print_stream: Optional[TextIO],
        log_stream: Optional[TextIO] = None,
        print_timestamp_format: Optional[str] = "",
        log_timestamp_format: Optional[str] = "",
        input_timestamp_format: Optional[str] = "",
        log_input_timestamp_format: Optional[str] = "",
        print_red: bool = False,
        print_postfix: Optional[str] = "",
        log_print_postfix: Optional[str] = "",
        input_postfix: Optional[str] = "",
        log_input_postfix: Optional[str] = "",
    ) -> None:
        self.print_stream = print_stream
        self.log_stream = log_stream
        self.print_timestamp_format = print_timestamp_format
        self.log_timestamp_format = log_timestamp_format
        self.input_timestamp_format = input_timestamp_format
        self.log_input_timestamp_format = log_input_timestamp_format
        self.print_red = print_red
        self.print_postfix = print_postfix
        self.log_print_postfix = log_print_postfix
        self.input_postfix = input_postfix
        self.log_input_postfix = log_input_postfix
        self.buffer = _BinarySplitter(self)
        self._at_line_start = True
        # The console can be mid-line when the log is not: native output reaches it before its line ends.
        self._console_at_line_start = True
        self._lock = threading.RLock()
        self.on_output: Optional[Callable[[], None]] = None
        self.browser_preferences: Optional[Path] = None
        self._preference_stamp = -1
        self._print_prefix = True
        self._input_prefix = True

    def _console_prepend(self, fmt: Optional[str], *, for_input: bool = False) -> str:
        """Console prefix/postfix text for fmt, unless the browser terminal switched it off.

        Browser preferences are reread only when changed; the log keeps its configured texts.
        """
        if self.browser_preferences is not None:
            try:
                stamp = self.browser_preferences.stat().st_mtime_ns
                if stamp != self._preference_stamp:
                    values = json.loads(self.browser_preferences.read_text(encoding="utf-8"))
                    if isinstance(values, dict):
                        if isinstance(values.get("printPrefix"), bool):
                            self._print_prefix = values["printPrefix"]
                        if isinstance(values.get("inputPrefix"), bool):
                            self._input_prefix = values["inputPrefix"]
                    self._preference_stamp = stamp
            except (OSError, ValueError):
                pass  # A preference never interrupts application output.
        enabled = self._input_prefix if for_input else self._print_prefix
        return format_prefix(fmt) if enabled else ""

    def _write_console(self, text: str) -> None:
        """A hidden/pythonw launch can have no original console stream."""
        if self.print_stream is not None:
            self.print_stream.write(text)

    def _supports_color(self) -> bool:
        return bool(getattr(self.print_stream, "isatty", lambda: False)())

    def write(self, data: object) -> int:
        if data is None:
            data = ""
        if not isinstance(data, str):
            data = str(data)
        if data == "":
            return 0
        if record_output is not None:
            record_output(data)
        if self.on_output is not None:
            self.on_output()
        if take_native_output is not None:
            take_native_output()
        with self._lock:
            for part in data.splitlines(True) or [data]:
                if self._console_at_line_start:
                    prefix = self._console_prepend(self.print_timestamp_format)
                    if prefix:
                        self._write_console(prefix)
                    if self.print_red and self._supports_color():
                        self._write_console("\x1b[31m")
                if self._at_line_start:
                    log_prefix = format_prefix(self.log_timestamp_format)
                    if self.log_stream is not None and log_prefix:
                        self.log_stream.write(log_prefix)
                ended = part.endswith("\n")
                text = part[:-1] if ended else part
                self._write_console(text)
                if self.log_stream is not None:
                    self.log_stream.write(_ANSI_ESCAPE.sub("", text))
                if ended:
                    self._write_console(self._console_prepend(self.print_postfix))
                    if self.print_red and self._supports_color():
                        self._write_console("\x1b[0m")
                    self._write_console("\n")
                    if self.log_stream is not None:
                        self.log_stream.write(format_prefix(self.log_print_postfix) + "\n")
                self._at_line_start = self._console_at_line_start = ended
            self.flush()
        return len(data)

    def write_input_prompt(self, prompt: object) -> None:
        prompt = "" if prompt is None else str(prompt)
        if prompt and self.on_output is not None:
            self.on_output()
        if take_native_output is not None:
            take_native_output()
        with self._lock:
            self._write_console(
                self._console_prepend(self.input_timestamp_format, for_input=True)
                + prompt
                + self._console_prepend(self.input_postfix, for_input=True)
            )
            if self.log_stream is not None:
                self.log_stream.write(
                    format_prefix(self.log_input_timestamp_format)
                    + _ANSI_ESCAPE.sub("", prompt)
                    + format_prefix(self.log_input_postfix)
                )
            self._at_line_start = self._console_at_line_start = prompt.endswith("\n")
            self.flush()

    def write_native(self, data: bytes, log_text: str) -> None:
        """Output written below Python (see NativeOutput): as bytes to the console, as text to the log.

        Both get the line prefixes and postfixes. The console gets data as it comes, the log only
        complete lines (log_text).
        """
        if data and self.on_output is not None:
            self.on_output()
        with self._lock:
            data = self._decorate_native(data)
            target = getattr(self.print_stream, "buffer", None)
            if target is not None:
                target.write(data)
            elif data:
                self._write_console(data.decode(self.encoding or "utf-8", "replace"))
            if self.log_stream is not None:
                for part in log_text.splitlines(True):
                    log_prefix = format_prefix(self.log_timestamp_format) if self._at_line_start else ""
                    ended = part.endswith("\n")
                    text = _ANSI_ESCAPE.sub("", part[:-1] if ended else part)
                    line_end = format_prefix(self.log_print_postfix) + "\n" if ended else ""
                    self.log_stream.write(log_prefix + text + line_end)
                    self._at_line_start = ended
            self.flush()

    def _decorate_native(self, data: bytes) -> bytes:
        """data with the console prefix at each line start and the postfix before each line end.

        Splitting the bytes at b"\n" is safe in UTF-8 and the Windows code pages, where that byte
        is never part of another character.
        """
        prefix = self._console_prepend(self.print_timestamp_format)
        postfix = self._console_prepend(self.print_postfix)
        if not (prefix or postfix) or not data:
            return data
        encoding = self.encoding or "utf-8"
        prefix_bytes, postfix_bytes = prefix.encode(encoding, "replace"), postfix.encode(encoding, "replace")
        lines = data.split(b"\n")
        out = b""
        for index, line in enumerate(lines):
            ended = index < len(lines) - 1
            if not ended and not line:  # data ended with a line break
                break
            if self._console_at_line_start:
                out += prefix_bytes
            if ended:
                body = line[:-1] if line.endswith(b"\r") else line
                out += body + postfix_bytes + line[len(body) :] + b"\n"
            else:
                out += line
            self._console_at_line_start = ended
        return out

    def complete_input_line(self, text: str) -> None:
        with self._lock:
            if self.log_stream is not None:
                self.log_stream.write(text + "\n")
            self._at_line_start = self._console_at_line_start = True
            self.flush()

    def flush(self) -> None:
        with self._lock:
            if hasattr(self.print_stream, "flush"):
                self.print_stream.flush()
            if self.log_stream is not None:
                self.log_stream.flush()

    def isatty(self) -> bool:
        return self._supports_color()

    def writable(self) -> bool:
        return True

    def fileno(self) -> int:
        if hasattr(self.print_stream, "fileno"):
            return self.print_stream.fileno()
        raise OSError("The underlying stream has no file descriptor")

    @property
    def encoding(self) -> Optional[str]:
        return getattr(self.print_stream, "encoding", None)

    def __getattr__(self, name: str) -> Any:
        return getattr(self.print_stream, name)


def install_input_prefix(input_prefix: Optional[str], browser_ui: str = "", input_postfix: str = "") -> None:
    """input() bypasses sys.stdout's prefixing, so wrap it.

    browser_ui: in the browser terminal, the file of its UI requests: each input() announces
    that the program waits for input there (the page can then come to the front).
    """
    import builtins

    original_input = builtins.input

    def input_with_prepend(prompt: object = "") -> str:
        if browser_ui:
            try:
                with Path(browser_ui).open("a", encoding="utf-8") as stream:
                    stream.write('{"input": true}\n')
            except OSError:
                pass  # cosmetic: the input itself must work
        if hasattr(sys.stdout, "write_input_prompt"):
            sys.stdout.write_input_prompt(prompt)
            text = original_input("")
        else:
            text = original_input(format_prefix(input_prefix) + str(prompt) + format_prefix(input_postfix))
        if hasattr(sys.stdout, "complete_input_line"):
            sys.stdout.complete_input_line(text)
        return text

    builtins.input = input_with_prepend


def request_foreground(browser_ui: str) -> None:
    """Best-effort terminal attention, without importing the launcher into the app interpreter."""
    if browser_ui:
        with Path(browser_ui).open("a", encoding="utf-8") as stream:
            stream.write('{"foreground": true}\n')
        return
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    user = ctypes.WinDLL("user32", use_last_error=True)
    kernel.GetConsoleWindow.restype = wintypes.HWND
    user.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user.SetForegroundWindow.argtypes = [wintypes.HWND]
    user.IsWindowVisible.argtypes = [wintypes.HWND]
    hwnd = kernel.GetConsoleWindow()
    # A pseudoconsole's hidden message window is not the Windows Terminal window: never show it.
    if hwnd and user.IsWindowVisible(hwnd):
        user.ShowWindow(hwnd, 9)  # SW_RESTORE also restores a minimized console.
        user.SetForegroundWindow(hwnd)


def first_output_callback(browser_ui: str) -> Callable[[], None]:
    """One shared attempt for stdout/stderr, even when different threads write concurrently."""
    lock = threading.Lock()
    done = False

    def foreground_once() -> None:
        nonlocal done
        with lock:
            if done:
                return
            done = True
        # Attention is cosmetic: it must never prevent printing or recursively print an error.
        with contextlib.suppress(Exception):
            request_foreground(browser_ui)

    return foreground_once
