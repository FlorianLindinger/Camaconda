"""Plot of a horizontal and a vertical beam profile."""

from collections.abc import Iterable

import numpy as np
import pyqtgraph as pg
from numpy.typing import ArrayLike
from PySide6.QtCore import Qt
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import QApplication
from src.gui.panels.live_plot import LivePlot


class ProfilePlot(LivePlot):
    """Mean or max intensity along x and y (centered at 0), with optional fit profiles."""

    _LIGHT_COLORS = (
        "#165eb1",
        "#b44513",
        "#7237a9",
        "#087957",
        "#a22d72",
        "#007d8d",
        "#a52d36",
        "#806700",
    )
    _DARK_COLORS = (
        "#62adff",
        "#ff9d5e",
        "#c598ff",
        "#6ce49b",
        "#f782c4",
        "#43d7e5",
        "#ff727c",
        "#f3d357",
    )

    def __init__(self) -> None:
        self._max_lines: list[pg.InfiniteLine] = []  # first: the base applies the theme
        super().__init__(x_label="Relative pixel", y_label="Power [%]")
        view_box = self.getViewBox()
        view_box.setMouseEnabled(x=False, y=False)  # no mouse zoom or pan
        view_box.steady_auto_y = True
        self.legend = self.addLegend(offset=(5, 5))
        self.curves = [
            self.plot([], [], name=name) for name in ("horizontal", "vertical")
        ]
        self.fit_curves = [self.plot([], []) for _ in range(2)]
        # remembered profiles to compare with; named in the legend while shown
        self.reference_curves = [self.plot([], []) for _ in range(2)]
        self._reference_shown = False
        # 1/e² points of each fit curve; added without a name: not in the legend
        self.fit_e2_points = [pg.ScatterPlotItem(size=7) for _ in range(2)]
        for points in self.fit_e2_points:
            self.addItem(points)
        self._fit_legend_visible = False
        self._pins = [pg.InfiniteLine(angle=0) for _ in range(2)]
        self._max_lines = [pg.InfiniteLine(angle=0) for _ in range(2)]
        self._pin_enabled = False
        self._max_enabled = False
        self._max_values: list[float | None] = [None, None]
        self.apply_theme()

    def apply_theme(self) -> None:
        super().apply_theme()
        if not self._max_lines:  # still in LivePlot.__init__
            return
        base = QApplication.palette().color(QPalette.ColorRole.Base)
        colors = iter(
            self._DARK_COLORS if base.lightness() < 128 else self._LIGHT_COLORS
        )
        for lines, style in (
            (self.curves, Qt.PenStyle.SolidLine),
            (self.fit_curves, Qt.PenStyle.DashLine),
            (self._pins, Qt.PenStyle.DashLine),
            (self._max_lines, Qt.PenStyle.DotLine),
        ):
            for line in lines:
                line.setPen(pg.mkPen(next(colors), width=1.5, style=style))
        for points, curve in zip(self.fit_e2_points, self.fit_curves):
            color = curve.opts["pen"].color()
            points.setPen(pg.mkPen(color))
            points.setBrush(pg.mkBrush(color))
        for reference, curve in zip(self.reference_curves, self.curves):
            color = curve.opts["pen"].color()
            reference.setPen(
                pg.mkPen(color, width=1.5, style=Qt.PenStyle.DashDotDotLine)
            )
        self.legend.update()

    def update_plot(self, x_values: ArrayLike, y_values: ArrayLike) -> None:
        signals = tuple(
            np.asarray(values, dtype=np.float64) for values in (x_values, y_values)
        )
        length = max(signal.size for signal in signals)
        if length:
            fit_signals = tuple(
                values
                for curve in (*self.fit_curves, *self.reference_curves)
                if (values := curve.getData()[1]) is not None
            )
            self.set_signal_limits(
                (-(length // 2), length - 1 - length // 2),
                (*signals, *fit_signals),
            )
        for i, values in enumerate(signals):
            self.curves[i].setData(_centered(values), values)
            peak = float(np.nanmax(values)) if values.size else None
            if peak is None:
                continue
            if self._pin_enabled and self._pins[i].scene() is None:
                self._pins[i].setValue(peak)
                self.addItem(self._pins[i])
            old = self._max_values[i]
            if self._max_enabled and (old is None or peak > old):
                self._max_values[i] = peak
                self._max_lines[i].setValue(peak)
                if self._max_lines[i].scene() is None:
                    self.addItem(self._max_lines[i])

    def set_fit_curves(
        self,
        x_values: ArrayLike | None = None,
        y_values: ArrayLike | None = None,
        baseline: float | None = None,
    ) -> None:
        """Dashed profiles of the fitted Gaussian and their 1/e² points.

        Parameters
        ----------
        x_values, y_values
            Fit profiles along x and y; None hides that curve.
        baseline
            The fit's offset, the level 1/e² is measured from; None: each curve's minimum.
        """
        fit_visible = x_values is not None or y_values is not None
        if fit_visible != self._fit_legend_visible:
            for curve, name in zip(self.fit_curves, ("horizontal fit", "vertical fit")):
                if fit_visible:
                    self.legend.addItem(curve, name)
                else:
                    self.legend.removeItem(curve)
            self._fit_legend_visible = fit_visible
        for curve, points, values in zip(
            self.fit_curves, self.fit_e2_points, (x_values, y_values)
        ):
            if values is None:
                curve.setData([], [])
                points.setData([], [])
            else:
                values = np.asarray(values, dtype=np.float64)
                curve.setData(_centered(values), values)
                points.setData(*_e2_points(values, baseline))

    def set_reference(
        self, x_values: ArrayLike | None = None, y_values: ArrayLike | None = None
    ) -> None:
        """Show these profiles as reference curves; no values hide them."""
        shown = x_values is not None or y_values is not None
        if shown != self._reference_shown:
            names = ("horizontal reference", "vertical reference")
            for curve, name in zip(self.reference_curves, names):
                if shown:
                    self.legend.addItem(curve, name)
                else:
                    self.legend.removeItem(curve)
            self._reference_shown = shown
        for curve, values in zip(self.reference_curves, (x_values, y_values)):
            if values is None:
                curve.setData([], [])
            else:
                values = np.asarray(values, dtype=np.float64)
                curve.setData(_centered(values), values)

    def auto_y(self) -> None:
        self.enableAutoRange(axis="y")

    def fix_y(self) -> None:
        """Fit the y axis to the shown profiles and lines once, then keep it."""
        values = [
            np.asarray(data, dtype=np.float64)
            for curve in (*self.curves, *self.fit_curves, *self.reference_curves)
            if (data := curve.getData()[1]) is not None
        ]
        values.append(
            np.array(
                [
                    line.value()
                    for line in (*self._pins, *self._max_lines)
                    if line.scene()
                ],
                dtype=np.float64,
            )
        )
        finite = np.concatenate(values)
        finite = finite[np.isfinite(finite)]
        view_box = self.getViewBox()
        view_box.disableAutoRange(axis=pg.ViewBox.YAxis)
        if finite.size:
            low, high = float(finite.min()), float(finite.max())
            padding = max(0.05 * (high - low), abs(high) * 0.05 if low == high else 0)
            view_box.setYRange(low - padding, high + padding, padding=0)

    def set_pin_lines_enabled(self, enabled: bool) -> None:
        self._pin_enabled = enabled
        self._remove(self._pins)

    def set_max_tracking_enabled(self, enabled: bool) -> None:
        self._max_enabled = enabled
        self._max_values = [None, None]
        self._remove(self._max_lines)

    def reset_history(self) -> None:
        for curve in self.curves:
            curve.setData([], [])
        self.setLimits(
            xMin=None,
            xMax=None,
            maxXRange=None,
            yMin=None,
            yMax=None,
            maxYRange=None,
        )
        self.set_fit_curves()
        self.set_pin_lines_enabled(self._pin_enabled)
        self.set_max_tracking_enabled(self._max_enabled)

    def _remove(self, lines: Iterable[pg.InfiniteLine]) -> None:
        for line in lines:
            if line.scene() is not None:
                self.removeItem(line)


# --- Private helpers ---


def _centered(values: np.ndarray) -> np.ndarray:
    return np.arange(values.size) - values.size // 2


def _e2_points(
    values: np.ndarray, baseline: float | None
) -> tuple[list[float], list[float]]:
    """Where ``values`` falls to 1/e² of its peak above ``baseline``, on either side.

    Linear interpolation between samples; a side that stays above the level is left
    out (the curve is cut off by the profile region there).
    """
    finite = np.isfinite(values)
    if not finite.any():
        return [], []
    low = float(np.min(values[finite])) if baseline is None else float(baseline)
    peak_index = int(np.nanargmax(values))
    height = values[peak_index] - low
    if not height > 0:
        return [], []
    level = low + height * np.exp(-2.0)
    x = _centered(values)
    xs: list[float] = []
    for step in (-1, 1):
        i = peak_index
        while 0 <= i + step < values.size and values[i + step] > level:
            i += step
        j = i + step
        if not 0 <= j < values.size or not np.isfinite(values[j]):
            continue
        # values[i] > level >= values[j]
        t = (values[i] - level) / (values[i] - values[j])
        xs.append(float(x[i] + t * (x[j] - x[i])))
    return xs, [float(level)] * len(xs)
