"""Collect Python's cyclic garbage only in the GUI thread."""

import gc

from PySide6.QtCore import QCoreApplication, QObject, QTimer


def collect_garbage_in_gui_thread() -> None:
    """Take over Python's automatic garbage collection; call it in the GUI thread.

    Python collects in whichever thread happens to run. If that is a worker thread and
    the garbage has Qt connections, the worker holds a lock of Qt while it waits for
    Python, and the GUI thread the other way round: the app freezes.
    """
    app = QCoreApplication.instance()
    if app is not None and app.findChild(_Collector) is None:
        _Collector(app)


# --- Private helpers ---

_PERIOD_MS = 500


class _Collector(QObject):
    """Does what Python would do by itself, from a timer. Lives as long as the app."""

    def __init__(self, app: QCoreApplication) -> None:
        super().__init__(app)
        gc.disable()
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._collect)
        self._timer.start(_PERIOD_MS)

    def _collect(self) -> None:
        # the oldest generation that is due includes the younger ones
        due = [n > limit for n, limit in zip(gc.get_count(), gc.get_threshold())]
        for generation in (2, 1, 0):
            if due[generation]:
                gc.collect(generation)
                return
