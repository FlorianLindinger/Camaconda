"""Records what the program is doing while its window does not respond."""

from __future__ import annotations

import faulthandler
import logging
import re
import tempfile
import threading
import time

from PySide6.QtCore import QObject, Qt, Signal, Slot

log = logging.getLogger(__name__)


class FreezeRecorder(QObject):
    """Logs what every thread is doing if the GUI thread stops handling its events.

    Create it in the GUI thread, call ``start`` before ``app.exec()`` and ``stop`` after it. A
    background thread asks the event loop for an answer twice per second.

    Parameters
    ----------
    limit_s
        Seconds without an answer that count as a freeze.
    start_limit_s
        The same until the first answer: building the window takes longer.

    Notes
    -----
    One record per freeze, then one message when the window responds again. A call that
    keeps Python's global lock stops this thread too, so it is only recorded afterwards.
    """

    _asked = Signal()

    def __init__(
        self,
        limit_s: float = 2.0,
        start_limit_s: float = 10.0,
    ) -> None:
        super().__init__()
        self._limit_s = limit_s
        self._start_limit_s = start_limit_s
        self._answered = threading.Event()
        self._stopped = threading.Event()
        # queued: answered by the event loop, so a timer's delays don't count
        self._asked.connect(self._answer, Qt.ConnectionType.QueuedConnection)
        self._thread = threading.Thread(
            target=self._watch, name="freeze-recorder", daemon=True
        )

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        """End the recording, e.g. when the event loop has ended."""
        self._stopped.set()
        self._answered.set()  # wakes the thread
        if self._thread.is_alive():
            self._thread.join(timeout=1)

    @Slot()
    def _answer(self) -> None:
        self._answered.set()

    def _watch(self) -> None:
        limit = self._start_limit_s
        while not self._stopped.wait(_ASK_EVERY_S):
            self._answered.clear()
            if self._stopped.is_set():
                return
            asked = time.monotonic()
            self._asked.emit()
            while not self._answered.wait(limit):
                if time.monotonic() - asked < limit + _SLEEP_MARGIN_S:
                    self._record_freeze(limit)
                    self._answered.wait()
                    if not self._stopped.is_set():
                        seconds = time.monotonic() - asked
                        log.warning(f"The window responds again after {seconds:.1f} s.")
                    break
                asked = time.monotonic()  # the computer was asleep: wait again
            limit = self._limit_s

    def _record_freeze(self, seconds: float) -> None:
        stacks = _thread_stacks()
        # not through logging: it would fill the messages in the window
        try:
            print(f"What each thread was doing:\n{stacks}", flush=True)
        except (OSError, ValueError):  # no console
            pass
        log.warning(
            f"The window has not responded for {seconds:g} s. The log lists what "
            "each thread was doing."
        )


# --- Private helpers ---

_ASK_EVERY_S = 0.5
# a wait this much longer than asked: the computer was asleep
_SLEEP_MARGIN_S = 3.0


def _thread_stacks() -> str:
    """The running functions of all other threads, most recent call first."""
    names = {
        thread.ident: thread.name
        for thread in threading.enumerate()
        if not thread.name.startswith("Dummy")  # Qt's threads have no name in Python
    }

    def with_name(match: re.Match[str]) -> str:
        name = names.get(int(match[1], 16))
        return f"{match[0]} {name}" if name else match[0]

    # reads other threads safely: they can't run meanwhile, and it needs no memory
    with tempfile.TemporaryFile("w+", encoding="utf-8", errors="replace") as file:
        faulthandler.dump_traceback(file=file, all_threads=True)
        file.seek(0)
        blocks = file.read().split("\n\n")
    others = [block for block in blocks if not block.startswith("Current thread")]
    return re.sub(r"Thread 0x([0-9a-f]+)", with_name, "\n\n".join(others)).strip()
