"""Small helpers shared by the whole app."""

import builtins
import multiprocessing
import os
import threading
from collections.abc import Callable
from contextlib import contextmanager
from typing import Any, Generic, TypeVar

T = TypeVar("T")


class LockedValue(Generic[T]):
    """Thread-safe box for one value: ``get()`` / ``set(value)``.

    Used as a "mailbox" between threads: the producer replaces the value, the consumer reads
    the latest one.
    """

    def __init__(self, value: T):
        self._lock = threading.Lock()
        self._value = value

    def get(self) -> T:
        with self._lock:
            return self._value

    def set(self, value: T) -> None:
        with self._lock:
            self._value = value

    def swap(self, value: T) -> T:
        """Set ``value`` and return the previous one (e.g. take a job out of the box)."""
        with self._lock:
            previous, self._value = self._value, value
            return previous


class WatchedValue(LockedValue[T]):
    """``LockedValue`` that also tells the producer whether its value was read."""

    def __init__(self, value: T):
        super().__init__(value)
        self._unread = False

    def get(self) -> T:
        with self._lock:
            self._unread = False
            return self._value

    def set(self, value: T) -> None:
        with self._lock:
            self._value = value
            self._unread = True

    def unread(self, value: object) -> bool:
        """True while ``value`` is still in the box and nobody has read it."""
        with self._lock:
            return self._unread and self._value is value


@contextmanager
def suppress_print():
    """Silence ``print()`` calls made by the current thread (e.g. chatty camera SDKs).

    Only this thread is affected: swapping ``builtins.print`` instead would also hide
    (or, with two threads, permanently break) the prints of all other threads.
    """
    previous = getattr(_thread_state, "suppressed", False)
    _thread_state.suppressed = True
    try:
        yield
    finally:
        _thread_state.suppressed = previous


def print_is_suppressed() -> bool:
    return getattr(_thread_state, "suppressed", False)


def disguise_as_print(function: Callable[..., None]) -> None:
    """Make a ``builtins.print`` replacement look like the builtin.

    Numba registers ``print`` on import by looking ``builtins.print`` up through its
    ``__module__`` and ``__name__``; a replacement without these breaks ``import numba``.
    """
    function.__name__ = function.__qualname__ = "print"
    function.__module__ = "builtins"


def flip_y(y: float | None, height: float | None) -> float | None:
    """Pixel row ``y`` (0 at the top) as a height above the bottom row (0 at the bottom).

    Shown positions count upward from the image's bottom-left corner; arrays and
    overlays keep rows from the top. None passes through; ``height`` None keeps ``y``.
    """
    if y is None or height is None:
        return y
    return height - 1 - y


def com_port_sort_key(device: str) -> tuple[str, int]:
    """Sort key for port names: "COM2" before "COM10", also works for "/dev/ttyUSB0"."""
    prefix = device.rstrip("0123456789")
    number = device[len(prefix) :]
    return (prefix, int(number) if number else -1)


def call_by_name(module_name: str, function_name: str, *args: object):
    """Import ``module_name`` and call its function. For worker processes: submitting
    this instead of the function itself keeps the heavy module out of the GUI process."""
    import importlib

    return getattr(importlib.import_module(module_name), function_name)(*args)


def prepare_worker_process() -> None:
    """Process-pool initializer: clean ``sys.path`` and end with the parent process."""
    clean_sys_path()
    # Pool workers wait for jobs forever when the GUI process is killed or crashes
    threading.Thread(
        target=_exit_with_parent, name="exit with app", daemon=True
    ).start()


def clean_sys_path() -> None:
    """Drop ``None`` entries: some environments leak them into ``sys.path``, which
    breaks Numba's entry-point discovery in spawned worker processes on Windows."""
    import sys

    sys.path[:] = [entry for entry in sys.path if entry is not None]


# --- Private helpers ---

_thread_state = threading.local()


def _exit_with_parent() -> None:
    parent = multiprocessing.parent_process()
    if parent is not None:
        parent.join()
        os._exit(1)  # sys.exit would only end this thread


def _install_print_filter() -> None:
    original_print = builtins.print

    def filtered_print(*args: object, **kwargs: Any) -> None:  # print's keywords
        if not print_is_suppressed():
            original_print(*args, **kwargs)

    disguise_as_print(filtered_print)
    builtins.print = filtered_print


_install_print_filter()
