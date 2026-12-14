"""A profile tab: the horizontal and vertical profile plot with its controls."""

from collections.abc import Callable

import numpy as np
from numpy.typing import ArrayLike
from PySide6.QtWidgets import QPushButton, QVBoxLayout, QWidget
from src import config
from src.gui.plots import ProfilePlot
from src.gui.qt_helpers import (
    ButtonsOrMenu,
    Checkbox,
    FloatSelector,
    IntSelector,
    ScrollingRow,
)


class ProfilePanel(QWidget):
    """Profile plot with redraw rate, frame averaging, fit, max tracking and pin.

    Parameters
    ----------
    key
        "profile" (mean over the region) or "profile_max" (maximum).
    on_fit_toggled
        Called when "Show Fit" changes.
    on_average_changed
        Called when "Average frames" changes.
    """

    def __init__(
        self,
        key: str,
        on_fit_toggled: Callable[[bool], object],
        on_average_changed: Callable[[int], object],
    ) -> None:
        super().__init__()
        self._reduce = np.max if key == "profile_max" else np.mean
        self.plot = ProfilePlot()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(2, 2, 2, 2)
        header = ScrollingRow()  # scrolls: the tab can get narrow
        self.show_fit = Checkbox(on_fit_toggled, label="Show Fit", start_value=True)
        name = "profile_show_fit" if key == "profile" else "profile_max_show_fit"
        self.show_fit.setObjectName(name)
        self.show_fit.setToolTip("Dashed profiles of the Gaussian fit (runs the fit)")
        pin = _toggle_button("📌", "Pin the current profile peaks")
        pin.toggled.connect(self.plot.set_pin_lines_enabled)
        track = _toggle_button(
            "Max", "Show the highest profile peaks since switching on"
        )
        track.toggled.connect(self.plot.set_max_tracking_enabled)
        self.redraw_rate = FloatSelector(
            start_value=1 / config.PROFILE_PLOT_REFRESH_S,
            min_float=0,
            max_float=240,
            decimals=1,
            label="Max FPS",
        )
        self.redraw_rate.widget.setSpecialValueText("Unlimited")
        self.redraw_rate.setObjectName(f"{key}_redraw_fps")
        self.redraw_rate.setToolTip("Limit how often the profiles are redrawn")
        self.average_frames = IntSelector(
            on_average_changed,
            start_value=1,
            min_int=1,
            max_int=1000,
            label="Average frames",
        )
        self.average_frames.setObjectName(f"{key}_average_frames")
        self.average_frames.setToolTip(
            "Average the horizontal and vertical profiles over acquired frames."
        )
        # the same buttons as in Metrics; separate while the row has room
        self.axis_buttons = ButtonsOrMenu(
            "Axes",
            (
                ("Auto Y", self.plot.auto_y, "Fit the y axis to the profiles"),
                (
                    "Fix Y",
                    self.plot.fix_y,
                    "Fit the y axis to the current profiles once and keep it",
                ),
                (
                    "Reset",
                    self.plot.reset_history,
                    "Clear the profiles and the pin and max lines",
                ),
            ),
        )
        # most used on the left: a narrow tab scrolls and shows those first
        controls = (
            pin,
            track,
            self.show_fit,
            self.axis_buttons,
            self.average_frames,
            self.redraw_rate,
        )
        for control in controls:
            header.addWidget(control)
        header.row.addStretch()
        layout.addWidget(header)
        layout.addWidget(self.plot, 1)

    def show_profiles(
        self,
        horizontal: ArrayLike,
        vertical: ArrayLike,
        model: np.ndarray | None,
        to_percent: Callable[[ArrayLike], np.ndarray],
        fit_offset: float | None = None,
    ) -> None:
        """Draw the profiles and, from ``model``, the fit curves.

        Parameters
        ----------
        horizontal, vertical
            Profiles in camera units.
        model
            Fitted Gaussian over the profile region; None hides the fit curves.
        to_percent
            Converts camera units to the plotted percent of full scale.
        fit_offset
            The fit's offset in camera units, the base of the 1/e² points;
            None: the lowest point of each fit curve.
        """
        if model is None:
            self.plot.set_fit_curves()
        else:
            baseline = (
                None
                if fit_offset is None
                else float(np.asarray(to_percent(fit_offset)))
            )
            self.plot.set_fit_curves(
                to_percent(self._reduce(model, axis=0)),
                to_percent(self._reduce(model, axis=1)),
                baseline,
            )
        self.plot.update_plot(to_percent(horizontal), to_percent(vertical))


# --- Private helpers ---


def _toggle_button(text: str, tooltip: str) -> QPushButton:
    button = QPushButton(text)
    button.setCheckable(True)
    button.setToolTip(tooltip)
    button.setFixedWidth(44)
    return button
