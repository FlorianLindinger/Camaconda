"""Small helpers shared by the whole app."""

import builtins
import threading
import traceback
from contextlib import contextmanager
from typing import Generic, TypeVar

import numpy as np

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


def error_print(message: str, wrapper_symbol="=", max_wrapper_len=20) -> None:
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


def round_significant(x, digits=4, return_string=False, fixed_length=False):
    """Round x to digits number of significant digits. Returns a int if
    rounded number is int to avoid 1000.0 instead of 1000 for 4 significant
    digits for example. Format needed to avoid float rounding errors which give
    for example 0001 or 9999 after the significant digits. in return_string==True: numbers >=10^8 it will convert just that number to a string in scientific notation."""

    if fixed_length:
        return_string = True

    if isinstance(x, str):
        try:
            x = float(x)
        except ValueError:
            return x

    # zero case
    if x == 0:
        if return_string:
            return "0"
        else:
            return 0

    # nonzero case
    round_number = digits - int(np.floor(np.log10(abs(np.float64(x))))) - 1
    x_round = float(round(x, round_number))

    if fixed_length:
        x_str = str(x_round)
        if len(x_str) > digits + 1 * ("." in x_str) + 1 * (
            x_str.replace("-", "")[0] == "0"
        ) + 1 * (x_str[0] == "-"):
            pass
        else:
            while True:
                if len(x_str) == digits + 1 * ("." in x_str) + 1 * (
                    x_str.replace("-", "")[0] == "0"
                ) + 1 * (x_str[0] == "-"):
                    return x_str
                else:
                    if "." in x_str:
                        x_str = x_str + "0"
                    else:
                        x_str = x_str + ".0"

    if return_string:
        x_int = int(x_round)
        if x_round == x_int and len(str(x_round)) > len(str(x_int)):
            return x_int
        else:
            return x_round
    else:  # return string case
        x_float = format(x_round, "." + str(max(round_number, 0)) + "f")
        while "." in x_float and x_float[-1] in ["0", "."]:
            x_float = x_float[:-1]
        x_e = format(x_round, "." + str(digits - 1) + "e")
        if x_e[-2] == "0" and x_e[-3] in ["+", "-"]:
            x_e = x_e[:-2] + x_e[-1]
        e_idx = x_e.find("e")
        while "." in x_e and x_e[e_idx - 1] in ["0", "."]:
            x_e = x_e[: e_idx - 1] + x_e[e_idx:]
            e_idx = e_idx - 1

        if len(x_e) < len(x_float):
            return x_e
        else:
            return x_float


def call_by_name(module_name: str, function_name: str, *args):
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

    def filtered_print(*args, **kwargs):
        if not print_is_suppressed():
            original_print(*args, **kwargs)

    # Look like the builtin: libraries such as Numba look ``print`` up by name/module.
    filtered_print.__name__ = filtered_print.__qualname__ = "print"
    filtered_print.__module__ = "builtins"
    builtins.print = filtered_print


_install_print_filter()
