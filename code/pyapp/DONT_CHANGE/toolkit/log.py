"""Messages for the user, through Python's ``logging``.

Modules log with ``logging.getLogger(__name__)``. Besides the standard levels there is
``PROBLEM``: something the user should fix (a missing file, a device that can't
connect), shown with a "[Problem]" prefix like the "[Warning]" and "[Error]" ones.
"""

from __future__ import annotations

import logging
import sys

from PySide6.QtCore import QMessageLogContext, QtMsgType, qInstallMessageHandler

from .utils import print_is_suppressed

PROBLEM = 25  # between INFO and WARNING
logging.addLevelName(PROBLEM, "PROBLEM")


def message_text(record: logging.LogRecord) -> str:
    """The message as shown to the user: level prefix, text and any traceback."""
    text = _PREFIXES.get(record.levelno, "") + record.getMessage()
    if record.exc_info:
        text += "\n" + logging.Formatter().formatException(record.exc_info)
    return text


class ConsoleHandler(logging.Handler):
    """Writes messages to the current ``sys.stdout`` (also when tests replace it).

    Messages from code inside ``suppress_print()`` are dropped, like its prints.
    """

    def emit(self, record: logging.LogRecord) -> None:
        if print_is_suppressed():
            return
        try:
            sys.stdout.write(message_text(record) + "\n")
            sys.stdout.flush()
        except (OSError, ValueError, AttributeError):  # no console (pythonw), closed
            pass


def setup_logging() -> None:
    """Send INFO and above to the console once (repeated calls change nothing)."""
    root = logging.getLogger()
    if not any(isinstance(handler, ConsoleHandler) for handler in root.handlers):
        root.addHandler(ConsoleHandler())
    root.setLevel(logging.INFO)


def hide_harmless_qt_messages() -> None:
    """Drop Qt messages that need no action; the others still go to stderr."""
    qInstallMessageHandler(_show_qt_message)


# --- Private helpers ---


def _show_qt_message(
    _kind: QtMsgType, _context: QMessageLogContext, message: str | None
) -> None:
    # Windows has 16 precise timers per process. Qt starts a short one for each new
    # drop-down list, more than that before the window opens; slightly later is fine.
    if message is None or "Failed to create a precise timer" in message:
        return
    try:
        sys.stderr.write(message + "\n")
        sys.stderr.flush()
    except (OSError, ValueError, AttributeError):  # no console (pythonw), closed
        pass


_PREFIXES = {
    logging.ERROR: "[Error] ",
    logging.CRITICAL: "[Error] ",
    logging.WARNING: "[Warning] ",
    PROBLEM: "[Problem] ",
}
