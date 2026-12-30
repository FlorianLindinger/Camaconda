"""Background work in its own thread."""

from __future__ import annotations

import gc
import logging
import threading
import time
from collections.abc import Callable
from functools import partial
from typing import TypeVar

from PySide6.QtCore import QCoreApplication, QObject, QThread, QTimer, Signal, Slot
from shiboken6 import isValid

log = logging.getLogger(__name__)

T = TypeVar("T")


class LoopThread:
    """Calls ``step`` over and over in its own QThread until ``quit``.

    Parameters
    ----------
    step
        Called in the thread; a result other than None goes to ``on_output``.
    on_output
        Receives the results in the thread that made the loop, usually the GUI thread.
    start_running
        False: paused until ``start``.
    """

    def __init__(
        self,
        step: Callable[[], T | None],
        on_output: Callable[[T], object] | None = None,
        start_running: bool = True,
    ) -> None:
        collect_garbage_in_gui_thread()
        self._thread = QThread()
        self._worker = _LoopWorker(step)
        self._worker.moveToThread(self._thread)
        # made here, so its slot runs in this thread; connected directly, a function that is
        # not a method of a QObject would run in the worker's thread and could crash Qt
        self._receiver = _OutputReceiver(on_output)
        self._worker.data_out_signal.connect(self._receiver.receive)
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


def run_once(
    owner: QObject,
    task: Callable[[], T],
    on_result: Callable[[T], object] | None = None,
    on_error: Callable[[Exception], object] | None = None,
    on_end: Callable[[], object] | None = None,
) -> None:
    """Run a slow task in the background, so that the window keeps responding.

    Call it from the GUI thread. The ``on_...`` functions run there too, so they may use
    widgets; ``task`` must not.

    Parameters
    ----------
    owner
        Usually the window. If it is deleted meanwhile, nothing more is called.
    task
        Called once in its own thread.
    on_result
        Gets what ``task`` returned, also None.
    on_error
        Gets the exception if ``task`` failed. None: it is logged.
    on_end
        Called last in both cases, e.g. to enable a button again.

    Notes
    -----
    A task that still runs when the app ends is cut off.
    """
    collect_garbage_in_gui_thread()
    call = _QueuedCall(owner)

    def finish(callback: Callable[[], object] | None) -> None:
        # runs in the thread; the callback in the GUI thread
        try:
            if isValid(call):
                call.requested.emit(callback, on_end)
        except RuntimeError:
            pass  # the owner was deleted at this moment

    def run() -> None:
        try:
            result = task()
        except Exception as error:
            if on_error is None:
                log.exception(f"Error in {getattr(task, '__name__', 'task')}")
                finish(None)
            else:
                finish(partial(on_error, error))
        else:
            finish(None if on_result is None else partial(on_result, result))

    threading.Thread(target=run, daemon=True).start()


def collect_garbage_in_gui_thread() -> None:
    """Let Python free unused objects only in the GUI thread, so that the app can't freeze.

    `LoopThread` and `run_once` call it. Call it in the GUI thread before you start threads
    in another way.

    Notes
    -----
    Python's garbage collector runs in whichever thread is active. If a worker thread frees a
    Qt object with connections, it holds a lock of Qt while it waits for Python. The GUI
    thread can wait the other way round, and then both wait forever.

    This turns the automatic collection off and does the same from a timer. It changes
    nothing if the app has turned it off itself.
    """
    app = QCoreApplication.instance()
    if app is None or not gc.isenabled() or QThread.currentThread() is not app.thread():
        return
    gc.disable()
    timer = QTimer(app)
    timer.timeout.connect(_collect_garbage)
    timer.start(500)


# --- Private helpers ---


def _collect_garbage() -> None:
    """Collect like Python would; the oldest generation that is due includes the others."""
    due = [count > limit for count, limit in zip(gc.get_count(), gc.get_threshold())]
    for generation in (2, 1, 0):
        if due[generation]:
            gc.collect(generation)
            return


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
                # An uncaught exception would end this thread for good (e.g. no more
                # readings until restart), so report it and keep looping.
                try:
                    output = self.step()
                except Exception:
                    log.exception(f"Error in {getattr(self.step, '__name__', 'loop')}")
                    time.sleep(0.5)
                    continue
                if output is not None:
                    self.data_out_signal.emit(output)


class _OutputReceiver(QObject):
    """Passes the results of a `LoopThread` on in the thread that it was made in."""

    def __init__(self, on_output: Callable[..., object] | None) -> None:
        super().__init__()
        self._on_output = on_output

    @Slot(object)
    def receive(self, output: object) -> None:
        if self._on_output is None:
            return
        owner = getattr(self._on_output, "__self__", None)
        if isinstance(owner, QObject) and not isValid(owner):
            return  # its widget was deleted meanwhile
        self._on_output(output)


class _QueuedCall(QObject):
    """Makes the calls of `run_once` in the thread of its owner, then removes itself."""

    requested = Signal(object, object)

    def __init__(self, owner: QObject) -> None:
        super().__init__(owner)
        self.requested.connect(self._make_calls)

    @Slot(object, object)
    def _make_calls(self, *callbacks: Callable[[], object] | None) -> None:
        self.deleteLater()
        first, last = callbacks
        try:
            if first is not None:
                first()
        finally:
            if last is not None:
                last()
