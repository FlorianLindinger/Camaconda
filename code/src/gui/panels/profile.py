"""A profile tab: the horizontal and vertical profile plot with its controls."""

from collections.abc import Callable

import numpy as np
from numpy.typing import ArrayLike
from pyapp.DONT_CHANGE.toolkit.choices import Checkbox
from pyapp.DONT_CHANGE.toolkit.number_fields import FloatSelector, IntSelector
from pyapp.DONT_CHANGE.toolkit.toolbar import ButtonsOrMenu, ScrollingRow
from PySide6.QtWidgets import QPushButton, QVBoxLayout
from src import config
from src.gui.icons import draw_pin, set_symbol
from src.gui.panels.live_plot import LazyPlotPanel
from src.gui.panels.profile_plot import ProfilePlot


class ProfilePanel(LazyPlotPanel):
    """Profile plot with frame averaging, fit, max tracking, pin and a reference.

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
        self._plot: ProfilePlot | None = None  # made when it is needed
        layout = self._layout = QVBoxLayout(self)
        layout.setContentsMargins(2, 2, 2, 2)
        header = ScrollingRow()
        self.show_fit = Checkbox(on_fit_toggled, label="Show Fit", start_value=True)
        name = "profile_show_fit" if key == "profile" else "profile_max_show_fit"
        self.show_fit.setObjectName(name)
        self.show_fit.setToolTip("Dashed profiles of the Gaussian fit (runs the fit)")
        pin = _toggle_button("", "Pin the current profile peaks")
        pin.setAccessibleName("Pin")
        set_symbol(pin, draw_pin)
        pin.toggled.connect(self._show_pins)
        track = _toggle_button(
            "Max", "Show the highest profile peaks since switching on"
        )
        track.toggled.connect(self._track_max)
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
        # set in the plot menu only: hidden, but kept for it and the saved settings
        self.redraw_rate.setParent(self)
        self.redraw_rate.hide()
        self._shown: tuple[np.ndarray, np.ndarray] | None = None  # [%], last drawn
        self._reference: tuple[np.ndarray, np.ndarray] | None = None
        self.reference_button = QPushButton("Keep as Reference")
        self.reference_button.setToolTip(
            "Remember the current profiles and draw them dash-dotted to compare; "
            "click again to replace them"
        )
        self.reference_button.clicked.connect(self.keep_reference)
        self.show_reference = Checkbox(
            lambda _shown: self._draw_reference(), label="Show Reference"
        )
        self.show_reference.setObjectName(f"{key}_show_reference")
        self.show_reference.setToolTip("Show or hide the remembered profiles")
        self.show_reference.setEnabled(False)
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
                (
                    "Auto Y",
                    lambda: self.plot.auto_y(),
                    "Fit the y axis to the profiles",
                ),
                (
                    "Fix Y",
                    lambda: self.plot.fix_y(),
                    "Fit the y axis to the current profiles once and keep it",
                ),
            ),
        )
        # most used on the left: a narrow tab shows those and has the others in a menu
        controls = (
            pin,
            track,
            self.show_fit,
            self.reference_button,
            self.show_reference,
            self.axis_buttons,
            self.average_frames,
        )
        for control in controls:
            needed = control in (pin, track, self.axis_buttons)
            header.addWidget(control, optional=not needed)
        header.row.addStretch()
        layout.addWidget(header)
        layout.addStretch(1)  # the plot's place

    @property
    def plot(self) -> ProfilePlot:
        self.build_plots()
        assert self._plot is not None  # made by _make_plots
        return self._plot

    def _make_plots(self) -> None:
        self._plot = ProfilePlot()
        self._layout.takeAt(self._layout.count() - 1)  # the stretch
        self._layout.addWidget(self._plot, 1)

    def reset_history(self) -> None:
        """Clear the plot, e.g. for another camera."""
        if self._plot is not None:
            self._plot.reset_history()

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
        self._shown = (
            np.asarray(to_percent(horizontal), dtype=np.float64),
            np.asarray(to_percent(vertical), dtype=np.float64),
        )
        self.plot.update_plot(*self._shown)

    def keep_reference(self) -> None:
        """Remember the drawn profiles as the reference and show it."""
        if self._shown is None:
            return
        self._reference = self._shown
        self.show_reference.setEnabled(True)
        if self.show_reference.get():
            self._draw_reference()
        else:
            self.show_reference.set_and_trigger(True)

    def _show_pins(self, shown: bool) -> None:
        self.plot.set_pin_lines_enabled(shown)

    def _track_max(self, enabled: bool) -> None:
        self.plot.set_max_tracking_enabled(enabled)

    def _draw_reference(self) -> None:
        if self._plot is None:
            return  # nothing was drawn yet, so there is no reference either
        reference = self._reference if self.show_reference.get() else None
        if reference is None:
            self.plot.set_reference()
        else:
            self.plot.set_reference(*reference)


# --- Private helpers ---


def _toggle_button(text: str, tooltip: str) -> QPushButton:
    button = QPushButton(text)
    button.setCheckable(True)
    button.setToolTip(tooltip)
    button.setFixedWidth(44)
    return button
