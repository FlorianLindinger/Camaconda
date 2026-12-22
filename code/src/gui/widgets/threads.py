"""Background work in its own thread."""

import logging
import time
from collections.abc import Callable

from PySide6.QtCore import QObject, QThread, Signal

log = logging.getLogger(__name__)


class LoopThread:
    """Calls ``step`` over and over in its own QThread until ``quit``.

    Parameters
    ----------
    step
        Called in the thread; a result other than None goes to ``on_output``.
    on_output
        Receives the results in the GUI thread (queued signal).
    start_running
        False: paused until ``start``.
    """

    def __init__(
        self,
        step: Callable[[], object],
        on_output: Callable[[object], object] | None = None,
        start_running: bool = True,
    ) -> None:
        self._thread = QThread()
        self._worker = _LoopWorker(step)
        self._worker.moveToThread(self._thread)
        if on_output is not None:
            self._worker.data_out_signal.connect(on_output)
        self._thread.started.connect(self._worker.run)
        self._worker.paused = not start_running
        self._thread.start()

    def start(self) -> None:
        self._worker.paused = False

    def pause(self) -> None:
        self._worker.paused = True

    def quit(self) -> None:
        self._worker.exit_signal = True
        self._thread.quit()
        self._thread.wait()


# --- Private helpers ---


class _LoopWorker(QObject):
    """Runs ``step`` in a loop (see `LoopThread`); results other than None are sent."""

    data_out_signal = Signal(object)

    def __init__(self, step: Callable[[], object]) -> None:
        super().__init__()
        self.step = step
        self.exit_signal = False
        self.paused = False

    def run(self) -> None:
        while True:
            if self.exit_signal:
                return
            if self.paused:
                time.sleep(0.1)
            else:
                # An uncaught exception would end this thread for good (e.g. no more camera
                # frames until restart), so report it and keep looping.
                try:
                    output = self.step()
                except Exception:
                    log.exception(f"Error in {getattr(self.step, '__name__', 'loop')}")
                    time.sleep(0.5)
                    continue
                if output is not None:
                    self.data_out_signal.emit(output)
