"""Small helpers shared by the tests."""

from collections.abc import Callable, Mapping
from pathlib import Path
from typing import TYPE_CHECKING, TypeVar

import numpy as np
import pyqtgraph as pg
from pyapp.DONT_CHANGE.scripts.standalone.user_state import (
    StatePaths,
    UserState,
    open_state,
)
from pyapp.DONT_CHANGE.toolkit import testing
from pyapp.DONT_CHANGE.toolkit.saved_profile import encode_value
from PySide6.QtWidgets import QWidget
from src.gui.bottom_bar import BarPlacement

if TYPE_CHECKING:
    from src.gui.main_window import MainWindow

T = TypeVar("T")

run_events_for = testing.run_events_for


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


def show_camera_image(
    window: "MainWindow", shape: tuple[int, int] = (512, 640)
) -> None:
    """Show a black image as if from a camera; without one, zooming is off."""
    window._camera_waits = False  # the end of the camera search would start the thread
    # no other frames or messages; only quit() waits for a connection attempt to end
    window.threads[0].quit()
    run_events_for(0.1)
    # shortly after a resize, images are skipped: a camera would send the next one
    window._layout_interaction_deadline = 0.0
    window.shared.display_frame.set(np.zeros(shape, np.float32))
    window.shared.display_rgb.set(np.zeros((*shape, 3), np.uint8))
    run_events_for(0.2)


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


def delete_plot_menus(window: QWidget) -> None:
    """Delete the menus that pyqtgraph keeps outside the window's widget tree."""
    for plot in window.findChildren(pg.PlotWidget):
        item = plot.getPlotItem()
        if item is None:
            continue
        for menu in (plot.getViewBox().menu, item.ctrlMenu):
            if menu is not None:
                menu.deleteLater()


def without_fit_consumers(window: "MainWindow") -> None:
    """Hide the fit overlay and the fit readouts placed in the bars by default."""
    window.fit_controls.show_fit_checkbox.set_and_trigger(False)
    for key in ("fit_x", "fit_y", "fit_average"):
        window.bar_controls.readout_places[key].set_and_trigger(BarPlacement.OFF)
