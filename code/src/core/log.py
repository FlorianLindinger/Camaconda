"""Messages for the user, through Python's ``logging``.

Modules log with ``logging.getLogger(__name__)``. Besides the standard levels there is
``PROBLEM``: something the user should fix (a missing background, a camera that can't
connect), shown with a "[Problem]" prefix like the "[Warning]" and "[Error]" ones.
"""

import logging
import sys

from src.core.utils import print_is_suppressed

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


# --- Private helpers ---

_PREFIXES = {
    logging.ERROR: "[Error] ",
    logging.CRITICAL: "[Error] ",
    logging.WARNING: "[Warning] ",
    PROBLEM: "[Problem] ",
}
