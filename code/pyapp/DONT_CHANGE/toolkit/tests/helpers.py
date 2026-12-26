"""Small helpers shared by the toolkit's tests."""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import TypeVar

from PySide6.QtCore import QEventLoop, QTimer

T = TypeVar("T")


def present(value: T | None) -> T:
    """``value``, failing the test if it is None (narrows optional results)."""
    assert value is not None
    return value


def returns(value: T) -> Callable[..., T]:
    """A stand-in function that ignores its arguments and returns ``value``."""

    def fake(*_args: object, **_kwargs: object) -> T:
        return value

    return fake


def run_events_for(seconds: float) -> None:
    """Let Qt handle its events, timers and signals for this long."""
    loop = QEventLoop()
    QTimer.singleShot(int(seconds * 1000), loop.quit)
    loop.exec()


def run_events_until(condition: Callable[[], bool], seconds: float = 10) -> None:
    """Let Qt handle its events until ``condition`` holds; fails after ``seconds``."""
    deadline = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < deadline, "still waiting"
        run_events_for(0.01)
