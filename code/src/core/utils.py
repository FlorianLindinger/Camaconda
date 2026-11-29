"""Small helpers shared by the whole app."""

import builtins
import threading
import traceback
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


def error_print(
    message: str, wrapper_symbol: str = "=", max_wrapper_len: int = 20
) -> None:
    """Print ``message`` and the current exception's traceback between separator lines."""
    line = wrapper_symbol * min(len(message), max_wrapper_len)
    print(f"[Error] {message}")
    print(line)
    print(traceback.format_exc(), end="")
    print(line)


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


def clean_sys_path() -> None:
    """Process-pool initializer: some environments leak ``None`` into ``sys.path``, which
    breaks Numba's entry-point discovery in spawned worker processes on Windows."""
    import sys

    sys.path[:] = [entry for entry in sys.path if entry is not None]


# --- Private helpers ---

_thread_state = threading.local()


def _install_print_filter() -> None:
    original_print = builtins.print

    def filtered_print(*args: object, **kwargs: Any) -> None:  # print's keywords
        if not print_is_suppressed():
            original_print(*args, **kwargs)

    # Look like the builtin: libraries such as Numba look ``print`` up by name/module.
    filtered_print.__name__ = filtered_print.__qualname__ = "print"
    filtered_print.__module__ = "builtins"
    builtins.print = filtered_print


_install_print_filter()
