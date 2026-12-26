"""Small helpers shared by the tests."""

from collections.abc import Callable, Mapping
from pathlib import Path
from typing import TYPE_CHECKING, TypeVar

from pyapp.DONT_CHANGE.scripts.standalone.user_state import (
    StatePaths,
    UserState,
    open_state,
)
from pyapp.DONT_CHANGE.toolkit.saved_profile import encode_value
from PySide6.QtCore import QEventLoop, QTimer
from src.gui.bottom_bar import BarPlacement

if TYPE_CHECKING:
    from src.gui.main_window import MainWindow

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


def records(calls: list[tuple[object, ...]]) -> Callable[..., None]:
    """A stand-in function that appends its positional arguments to ``calls``."""

    def fake(*args: object, **_kwargs: object) -> None:
        calls.append(args)

    return fake


def saved_in(folder: Path) -> Callable[[], UserState]:
    """Opens the real profile in ``folder`` instead of the user's, for ``MainWindow``."""

    def open_profile() -> UserState:
        paths = StatePaths(folder / "portable", folder, "installed")
        return open_state(paths, 1, "", None, None, None)

    return open_profile


def save_values(folder: Path, values: Mapping[str, object]) -> None:
    """Save these GUI values for the next ``saved_in(folder)``."""
    profile = saved_in(folder)()
    profile.values.update({key: encode_value(value) for key, value in values.items()})
    profile.save()


def run_events_for(seconds: float) -> None:
    """Let Qt handle its events, timers and signals for this long."""
    loop = QEventLoop()
    QTimer.singleShot(int(seconds * 1000), loop.quit)
    loop.exec()


def without_fit_consumers(window: "MainWindow") -> None:
    """Hide the fit overlay and the fit readouts placed in the bars by default."""
    window.fit_controls.show_fit_checkbox.set_and_trigger(False)
    for key in ("fit_x", "fit_y", "fit_average"):
        window.bar_controls.readout_places[key].set_and_trigger(BarPlacement.OFF)
