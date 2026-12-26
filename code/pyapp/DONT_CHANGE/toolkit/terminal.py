"""A text field that shows printed and logged messages."""

from __future__ import annotations

import builtins
import logging
import os
import re
import sys
from collections.abc import Callable
from datetime import datetime
from html import escape
from typing import Any

from PySide6.QtCore import QEvent, Qt, QUrl, Signal
from PySide6.QtGui import (
    QCloseEvent,
    QDesktopServices,
    QTextCursor,
    QTextDocumentFragment,
)
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QTextBrowser,
    QTextEdit,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from .base import place_label
from .log import PROBLEM, message_text
from .utils import disguise_as_print, print_is_suppressed


def message_color(line: str) -> str | None:
    """Errors red, warnings and problems orange, None: the normal text color."""
    lowered = line.strip().lower()
    if re.match(r"(\[error\]|error\b|traceback|\w+(error|exception)\b:)", lowered):
        return _ERROR_COLOR
    if re.match(r"(\[warning\]|\[problem\]|warning\b)", lowered):
        return _WARNING_COLOR
    return None


class OutputTerminal(QWidget):
    """Shows `logging` messages from INFO on and printed text, errors in red.

    Parameters
    ----------
    label
        Text next to it.
    label_pos
        "left", "right", "top" or "bottom" of the control.
    copy_prints_to_log
        Also show what ``print`` writes. It still goes to the console too.
    max_history
        Lines to keep.
    min_lines
        Height that it does not go below.
    """

    # signal for thread safety for external log call
    _append_log_signal = Signal(str, bool)
    message_changed = Signal(str)

    def __init__(
        self,
        label: str = "",
        label_pos: str = "left",
        copy_prints_to_log: bool = True,
        max_history: int = 10_000,
        min_lines: int = 8,
    ) -> None:
        super().__init__()

        self.enable_logging = True
        self.min_lines = min_lines

        self.widget = QTextBrowser()
        self.widget.setReadOnly(True)
        self._follow_messages = True
        scrollbar = self.widget.verticalScrollBar()
        scrollbar.valueChanged.connect(self._on_message_scroll)
        scrollbar.rangeChanged.connect(self._on_message_range_changed)
        self._update_minimum_height()
        self.widget.setOpenExternalLinks(False)
        self.widget.setOpenLinks(False)
        self.widget.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
            | Qt.TextInteractionFlag.TextSelectableByKeyboard
            | Qt.TextInteractionFlag.LinksAccessibleByMouse
        )
        self.widget.anchorClicked.connect(self._on_anchor_clicked)

        self.max_history = max_history  # number of lines to keep
        self._in_error_block = False

        self.clear_button = QToolButton()
        self.clear_button.setText("Clear")
        self.clear_button.setToolTip("Clear the messages")
        self.clear_button.setAutoRaise(True)
        self.clear_button.clicked.connect(self.clear)
        self.wrap_button = QToolButton()
        self.wrap_button.setText("Wrap")
        self.wrap_button.setToolTip(
            "Wrap long messages onto the next line (off: scroll sideways)"
        )
        self.wrap_button.setAutoRaise(True)
        self.wrap_button.setCheckable(True)
        self.wrap_button.toggled.connect(self.set_line_wrap)
        self.set_line_wrap(False)

        self.label = place_label(self, self.widget, label, label_pos)
        layout = self.layout()
        assert isinstance(layout, QVBoxLayout)  # made by place_label
        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        header.addWidget(QLabel("Messages"))
        header.addStretch(1)
        header.addWidget(self.wrap_button)
        header.addWidget(self.clear_button)
        layout.insertLayout(0, header)

        # signal for thread safety for external log call
        self._append_log_signal.connect(
            self._append_log, type=Qt.ConnectionType.QueuedConnection
        )

        self._print_hook: Callable[..., None] | None = None
        self.builtins_original_print = builtins.print
        if copy_prints_to_log:

            def _print_and_log(
                *args: object, **kwargs: Any
            ) -> None:  # print's keywords
                if print_is_suppressed():
                    return
                sep = kwargs.pop("sep", " ")
                end = kwargs.pop("end", "\n")
                file = kwargs.pop("file", None)
                fl = kwargs.pop("flush", False)
                self.log(
                    *args,
                    sep=" " if sep is None else sep,
                    end="\n" if end is None else end,
                    stream=sys.stdout if file is None else file,
                )
                self.builtins_original_print(
                    *args, sep=sep, end=end, file=file, flush=fl
                )

            disguise_as_print(_print_and_log)
            self._print_hook = _print_and_log
            builtins.print = self._print_hook
        # the app's messages (logging); print() above still catches other output
        self._log_handler = _TerminalLogHandler(self)
        root = logging.getLogger()
        root.addHandler(self._log_handler)
        if root.getEffectiveLevel() > logging.INFO:
            root.setLevel(logging.INFO)

    def changeEvent(self, event: QEvent) -> None:
        super().changeEvent(event)
        if event.type() in (QEvent.Type.FontChange, QEvent.Type.StyleChange):
            self._update_minimum_height()

    def set_line_wrap(self, wrap: bool) -> None:
        """Wrap long lines at the widget's width, or keep them on one line."""
        self.widget.setLineWrapMode(
            QTextEdit.LineWrapMode.WidgetWidth
            if wrap
            else QTextEdit.LineWrapMode.NoWrap
        )
        if self.wrap_button.isChecked() != wrap:
            self.wrap_button.setChecked(wrap)

    def height_for_lines(self, lines: int) -> int:
        """Height of the whole terminal (title row included) showing ``lines`` lines."""
        header = self.clear_button.sizeHint().height()
        layout = self.layout()
        spacing = max(0, layout.spacing()) if layout is not None else 0
        return header + spacing + self._text_height(lines)

    def _update_minimum_height(self) -> None:
        """Reserve full text lines even when the horizontal scrollbar appears."""
        self.widget.setMinimumHeight(self._text_height(self.min_lines))

    def _text_height(self, lines: int) -> int:
        line = self.widget.fontMetrics().lineSpacing()
        frame = 2 * self.widget.frameWidth() + 2 * int(
            self.widget.document().documentMargin()
        )
        scrollbar = self.widget.horizontalScrollBar().sizeHint().height()
        return line * lines + frame + scrollbar

    def _on_message_scroll(self, value: int) -> None:
        self._follow_messages = value == self.widget.verticalScrollBar().maximum()

    def _on_message_range_changed(self, low: int, high: int) -> None:
        if low == high:
            self._follow_messages = True
        if self._follow_messages:
            self.widget.verticalScrollBar().setValue(high)

    def _append_log(self, html: str, show_in_status: bool) -> None:
        # runs on GUI thread
        self.widget.append(html)
        if show_in_status:
            message = QTextDocumentFragment.fromHtml(html).toPlainText().strip()
            if message:
                self.message_changed.emit(message)
        document = self.widget.document()
        if self.max_history and document.blockCount() > self.max_history:
            # Removing lines at the top lays out the whole text again (slow), so a tenth
            # goes at once instead of one line per new one.
            extra = document.blockCount() - self.max_history + self.max_history // 10
            cursor = QTextCursor(document)
            cursor.movePosition(
                QTextCursor.MoveOperation.NextBlock,
                QTextCursor.MoveMode.KeepAnchor,
                extra,
            )
            cursor.removeSelectedText()

    def _on_anchor_clicked(self, url: QUrl) -> None:
        try:
            # Open local files directly on Windows; otherwise let Qt handle the link.
            local_path = url.toLocalFile()
            if local_path and sys.platform == "win32":
                os.startfile(local_path)
                return
            QDesktopServices.openUrl(url)
        except OSError:
            return  # keep the GUI stable if the file can't be opened

    def log(
        self,
        *parts: object,
        sep: str = " ",
        end: str = "\n",
        color: str | None = None,
        bold: bool = False,
        bg: str | None = None,
        warn: bool = False,
        stream: object = None,
    ) -> None:
        if not self.enable_logging:
            return

        text = sep.join([str(part) for part in parts]) + end

        if warn:
            if color is None:
                color = "white"
            if bg is None:
                bg = "red"

        prefix, postfix = _print_affixes(stream)
        lines = text.split("\n")
        show_in_status = True
        for i, line in enumerate(lines):
            if i == len(lines) - 1 and line == "":
                break
            style = ""
            line_color = color or self._auto_color(line)
            if line_color:
                style += f"color: {line_color};"
            if bg:
                style += f"background-color: {bg};"
            line_end = postfix if i < len(lines) - 1 else ""
            html = f"<span style='{style}'>{prefix}{line}{line_end}</span>"
            if bold:
                html = f"<b>{html}</b>"

            if i == len(lines) - 1:
                html += "<br>"
            has_text = bool(line.strip())
            self._append_log_signal.emit(html, show_in_status and has_text)
            if has_text:
                show_in_status = False

    def clear(self) -> None:
        self.widget.clear()
        self.message_changed.emit("")

    def _auto_color(self, line: str) -> str | None:
        """The color of `message_color`; a traceback block stays red."""
        color = message_color(line)
        if color == _ERROR_COLOR:
            self._in_error_block = True
        elif self._in_error_block and (line.startswith((" ", "=")) or not line.strip()):
            color = _ERROR_COLOR
        else:
            self._in_error_block = False
        return color

    def closeEvent(self, event: QCloseEvent) -> None:
        logging.getLogger().removeHandler(self._log_handler)
        if builtins.print is self._print_hook:
            builtins.print = self.builtins_original_print
        super().closeEvent(event)


# --- Private helpers ---


def _print_affixes(stream: object) -> tuple[str, str]:
    """Read PyApp's console print formats from the stream when it supplies them."""
    prefix = getattr(stream, "print_timestamp_format", "") or ""
    postfix = getattr(stream, "print_postfix", "") or ""
    if not (prefix or postfix):
        return "", ""
    now = datetime.now().astimezone()
    return escape(now.strftime(prefix)), escape(now.strftime(postfix))


class _TerminalLogHandler(logging.Handler):
    """Shows log messages in an `OutputTerminal`, colored by level (any thread)."""

    def __init__(self, terminal: OutputTerminal) -> None:
        super().__init__()
        self._terminal = terminal

    def emit(self, record: logging.LogRecord) -> None:
        if print_is_suppressed():
            return
        if record.levelno >= logging.ERROR:
            color = _ERROR_COLOR
        elif record.levelno >= PROBLEM:
            color = _WARNING_COLOR
        else:
            color = None
        self._terminal.log(message_text(record), color=color, stream=sys.stdout)


_ERROR_COLOR = "#e5484d"


_WARNING_COLOR = "#f5a524"
