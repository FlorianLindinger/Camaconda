"""Plots of one quantity over time, with their max, min, pin and average lines."""

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
import pyqtgraph as pg
from numpy.typing import ArrayLike
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QPalette, QPen
from PySide6.QtWidgets import QApplication
from src import config
from src.gui.panels.live_plot import LivePlot

#: highest/lowest-value lines of the metric plots: (light theme, dark theme)
# vertical lines at changes of the exposure and of the ROI size (light and dark theme)
EXPOSURE_MARK_COLOR = "#d08a1e"

REGION_MARK_COLOR = "#8a8a8a"

EXTREME_LINE_COLORS = {"max": ("#d0021b", "#ff5c5c"), "min": ("#0a5ad6", "#5ca8ff")}

#: metric plots draw fewer samples from this many per pixel column on
_SAMPLES_PER_COLUMN = 4

_MIN_PIXEL_COLUMNS = 200  # a plot not laid out yet has no useful width

_HIDDEN_COLUMNS = 100  # on either side of the shown time range

_DETAIL_MARGIN = 0.1  # of the shown time range, drawn in full detail on either side


class MetricTimePlot(LivePlot):
    """One quantity over time with optional pin line and highest/lowest-value lines."""

    def __init__(
        self,
        title: str,
        color: str | tuple[str, str],
        show_xlabel: bool = False,
        *,
        preserve_gaps: bool = False,
    ) -> None:
        self._dense_samples = False
        self._extremes: dict[str, _Extreme] = {}  # first: the base applies the theme
        super().__init__(title, x_label="Time [s]" if show_xlabel else "")
        self._preserve_gaps = preserve_gaps
        if not show_xlabel:
            self.plot_item.getAxis("bottom").setStyle(showValues=False)
        self.setMinimumHeight(90 if show_xlabel else 70)
        self.curve = self._add_metric_curve(color)
        #: window of the average line [s]; 0: no line
        self.average_window = 0.0
        #: values repeat after this much, e.g. 180 for the angle of an axis; 0: never
        self.average_period = 0.0
        self._average_breaks = np.empty(0, dtype=np.intp)
        self.average_curve = self.plot([], [], connect="finite")
        self.average_curve.setZValue(5)  # over the samples, below the max/min lines
        # invisible points at the pin/max/min values: the y range always shows them
        self._marker_bounds = self.plot([], [], pen=pg.mkPen(0, 0, 0, 0))
        self._pin_value: float | None = None  # while the pin line is shown
        self._pin = pg.InfiniteLine(
            angle=0,
            pen=pg.mkPen("#808080", width=1.5, style=Qt.PenStyle.DashLine),
            label="PIN",
            labelOpts=_line_label(2, color="#808080"),
        )
        for slot, kind in enumerate(("max", "min")):
            line = pg.InfiniteLine(
                angle=0, label=kind.upper(), labelOpts=_line_label(slot)
            )
            line.setZValue(10)
            self._extremes[kind] = _Extreme(line)
        # over the full height, without any effect on the axis ranges
        self.exposure_marks, self.region_marks = (
            pg.VTickGroup(pen=pg.mkPen(color, width=1, style=Qt.PenStyle.DashLine))
            for color in (EXPOSURE_MARK_COLOR, REGION_MARK_COLOR)
        )
        for marks in (self.exposure_marks, self.region_marks):
            self.plot_item.addItem(marks, ignoreBounds=True)
        self.apply_theme()
        self._t = np.empty(0)
        self._y = np.empty(0)
        self._max_from = 0  # index of the first sample the max line may take
        self._exposure: np.ndarray | None = None  # of each sample
        self._seen_until: float | None = None  # the max/min lines know samples up to it
        self._drawn_view: tuple[float, float, int] | None = None  # None: every sample
        # a later event: pyqtgraph changes the range while it paints
        self._detail_timer = QTimer(self, singleShot=True, interval=0)
        self._detail_timer.timeout.connect(self._refresh_detail)
        self.getViewBox().sigXRangeChanged.connect(self._schedule_detail)
        self.getViewBox().sigResized.connect(self._schedule_detail)

    def apply_theme(self) -> None:
        super().apply_theme()
        dark = QApplication.palette().color(QPalette.ColorRole.Base).lightness() < 128
        for kind, extreme in self._extremes.items():
            color = QColor(EXTREME_LINE_COLORS[kind][int(dark)])
            line = extreme.line
            style = Qt.PenStyle.DashLine if kind == "max" else Qt.PenStyle.DotLine
            line.setPen(pg.mkPen(color, width=2, style=style))
            line.label.setColor(color)
        if self._extremes:  # not while the base class is set up
            text = QApplication.palette().color(QPalette.ColorRole.WindowText)
            self.average_curve.setPen(pg.mkPen(text, width=1.5))

    def update_plot(
        self,
        t: ArrayLike,
        y: ArrayLike,
        xlim: tuple[float, float] | None = None,
        *,
        max_from: int = 0,
        breaks: np.ndarray | None = None,
        exposure: np.ndarray | None = None,
        time_origin: float | None = None,
    ) -> None:
        """Show ``y``.

        Parameters
        ----------
        t
            Times in increasing order [s].
        y
            Values; NaN where one is missing.
        xlim
            Shown time range; None keeps it.
        max_from
            The max line takes no samples before this index.
        breaks
            Indices of samples that start new conditions: the average line does not mix
            the values before and after. None: no breaks.
        exposure
            Exposure time of each sample, for `scale_max`; NaN or None: not to be scaled.
        time_origin
            Time of ``t = 0`` on a clock that keeps running: the max and min lines then
            take every sample since the last call. None: only the newest one.
        """
        self._exposure = exposure
        self._max_from = max_from
        self._average_breaks = np.empty(0, dtype=np.intp) if breaks is None else breaks
        t = np.asarray(t, dtype=np.float64)
        y = np.asarray(y, dtype=np.float64)
        self._t, self._y = t, y
        first_new = None
        if time_origin is not None and t.size:
            if self._seen_until is not None:
                seen = self._seen_until - time_origin
                # a clock that went back belongs to a new history: all of it is new
                first_new = (
                    int(np.searchsorted(t, seen, side="right")) if seen <= t[-1] else 0
                )
            self._seen_until = time_origin + float(t[-1])
        self._update_extremes(first_new)
        markers = self._marker_values()
        if self._metrics_controls:
            self.set_signal_limits(None, (y, markers))
        self._draw_samples()
        if xlim is not None:
            self.getViewBox().setXRange(*xlim, padding=0)
        self._sync_marker_bounds(t, markers)

    def mark_changes(self, exposure: np.ndarray, region: np.ndarray) -> None:
        """Vertical lines where the exposure and the ROI size changed (time axis)."""
        for marks, times in (
            (self.exposure_marks, exposure),
            (self.region_marks, region),
        ):
            if not np.array_equal(times, marks.xvals):
                marks.setXVals(times)
                marks.update()

    def get_current_value(self) -> float | None:
        finite = self._y[np.isfinite(self._y)]
        return float(finite[-1]) if finite.size else None

    @property
    def pin_value(self) -> float | None:
        """Level of the pin line, None while it is not shown."""
        return self._pin_value

    def has_pin(self) -> bool:
        return self._pin.scene() is not None

    def set_pin_value(self, value: float | None) -> None:
        if value is None or not np.isfinite(value):
            return
        self._pin.setValue(value)
        self._pin_value = float(value)
        if not self.has_pin():
            self.addItem(self._pin)
        self._sync_marker_bounds()

    def clear_pin(self) -> None:
        if self.has_pin():
            self.removeItem(self._pin)
        self._pin_value = None
        self._sync_marker_bounds()

    def fix_y_to_data(self) -> None:
        """Fit the y axis to the data and the pin/max/min lines once, then keep it."""
        values = np.concatenate((self._y, self._marker_values()))
        finite = values[np.isfinite(values)]
        view_box = self.getViewBox()
        view_box.disableAutoRange(axis=pg.ViewBox.YAxis)
        if finite.size:
            low, high = float(finite.min()), float(finite.max())
            padding = max(0.05 * (high - low), abs(high) * 0.05 if low == high else 0)
            view_box.setYRange(low - padding, high + padding, padding=0)

    def tracks_extreme(self, kind: str) -> bool:
        return self._extremes[kind].enabled

    def extreme_value(self, kind: str) -> float | None:
        """Level of the "max" or "min" line, None while it has none."""
        return self._extremes[kind].value

    def include_in_extreme(
        self, kind: str, value: float, exposure: float = np.nan
    ) -> None:
        """Move the tracked line to ``value`` if that is higher ("max") or lower.

        ``exposure``: the exposure time it was measured with, for `scale_max`.
        """
        extreme = self._extremes[kind]
        old = extreme.value
        if not extreme.enabled or not (
            old is None or (value > old if kind == "max" else value < old)
        ):
            return
        extreme.value = value
        extreme.exposure = exposure
        extreme.set_estimated(False)
        extreme.line.setValue(value)
        if extreme.line.scene() is None:
            self.addItem(extreme.line)

    def set_extreme_tracking_enabled(self, kind: str, enabled: bool) -> None:
        """kind: "max" or "min" (highest / lowest value since enabling)."""
        extreme = self._extremes[kind]
        extreme.enabled = enabled
        extreme.value = None
        extreme.set_estimated(False)
        if extreme.line.scene() is not None:
            self.removeItem(extreme.line)
        self._update_extremes()

    def set_average_window(self, seconds: float) -> None:
        """Average line over ``seconds`` around each time; 0 hides it."""
        self.average_window = seconds
        self._draw_samples()

    def reset_history(self):
        self.curve.setData([], [])
        self.average_curve.setData([], [])
        self._t = self._y = np.empty(0)
        self._seen_until = None
        self._drawn_view = None
        self.clear_pin()
        self.mark_changes(np.empty(0), np.empty(0))
        for kind, extreme in self._extremes.items():
            self.set_extreme_tracking_enabled(kind, extreme.enabled)
        self._sync_marker_bounds()

    def _metric_pen(self) -> QPen:
        pen = super()._metric_pen()
        if self._dense_samples:
            # Qt has a fast one-pixel path for overlapping min/max strokes.
            pen.setWidth(1)
        return pen

    def _draw_samples(self) -> None:
        """Draw the samples; of long histories only what the screen can show."""
        t, y = self._t, self._y
        if not self._preserve_gaps:
            finite = np.isfinite(y)
            t, y = t[finite], y[finite]
        low, high = self.getViewBox().viewRange()[0]
        columns = self._pixel_columns()
        self._drawn_view = None
        dense = False
        if t.size > _SAMPLES_PER_COLUMN * columns:
            left, right = np.searchsorted(t, (low, high))
            dense = right - left > _SAMPLES_PER_COLUMN * columns
            self._drawn_view = (low, high, columns)
            # a margin, as `_refresh_detail` lets the view move a little
            margin = _DETAIL_MARGIN * (high - low)
            shown = _screen_samples(
                t,
                y,
                (low - margin, high + margin),
                round((1 + 2 * _DETAIL_MARGIN) * columns),
            )
            t, y = t[shown], y[shown]
        if dense != self._dense_samples:
            self._dense_samples = dense
            self.curve.setPen(self._metric_pen())
        self.curve.setData(t, y, connect="finite" if self._preserve_gaps else "auto")
        self._draw_average()

    def _draw_average(self) -> None:
        """Draw the average line, for long histories one point per pixel column."""
        if not self.average_window or not self._t.size:
            self.average_curve.setData([], [])
            return
        at = np.arange(self._t.size)
        if self._drawn_view is not None:
            low, high, columns = self._drawn_view
            margin = _DETAIL_MARGIN * (high - low)
            columns = round((1 + 2 * _DETAIL_MARGIN) * columns)
            times = np.linspace(low - margin, high + margin, columns)
            at = np.unique(np.searchsorted(self._t, times).clip(0, at[-1]))
        self.average_curve.setData(
            self._t[at],
            _moving_average(
                self._t,
                self._y,
                at,
                self.average_window,
                self._average_breaks,
                self.average_period,
            ),
        )

    def _schedule_detail(self, *_: object) -> None:
        if self._drawn_view is not None:
            self._detail_timer.start()

    def _refresh_detail(self) -> None:
        """Draw again after zooming, moving or resizing beyond the drawn detail."""
        if self._drawn_view is None:
            return
        low, high, columns = self._drawn_view
        view_low, view_high = self.getViewBox().viewRange()[0]
        # live plots shift a little with every sample: their next update is enough
        tolerance = _DETAIL_MARGIN * (high - low)
        if (
            abs(view_low - low) > tolerance
            or abs(view_high - high) > tolerance
            or self._pixel_columns() > 1.1 * columns
        ):
            self._draw_samples()

    def _pixel_columns(self) -> int:
        width = self.getViewBox().width() * self.devicePixelRatioF()
        return max(_MIN_PIXEL_COLUMNS, round(width))

    def _marker_values(self) -> np.ndarray:
        values = [e.value for e in self._extremes.values() if e.value is not None]
        if self._pin_value is not None:
            values.append(self._pin_value)
        return np.asarray(values, dtype=np.float64)

    def _sync_marker_bounds(
        self, t: np.ndarray | None = None, markers: np.ndarray | None = None
    ) -> None:
        if t is None:
            x, _y = self.curve.getData()
            t = np.empty(0) if x is None else np.asarray(x, dtype=np.float64)
        if markers is None:
            markers = self._marker_values()
        if not t.size or not markers.size:
            self._marker_bounds.setData([], [])
            return
        # at both ends of the data, so they count for any shown part of the time axis
        ends = np.array([np.nanmin(t), np.nanmax(t)])
        self._marker_bounds.setData(np.tile(ends, markers.size), np.repeat(markers, 2))

    def _update_extremes(self, first_new: int | None = None) -> None:
        """Move the lines to the samples from ``first_new`` on; None: the newest."""
        finite = np.flatnonzero(np.isfinite(self._y))
        if not finite.size:
            return
        newest = int(finite[-1])
        new = finite[
            finite >= (newest if first_new is None else min(first_new, newest))
        ]
        self.include_in_extreme("min", float(self._y[new].min()))
        new = new[new >= self._max_from]
        if new.size:
            highest = new[np.argmax(self._y[new])]
            exposure = np.nan if self._exposure is None else self._exposure[highest]
            self.include_in_extreme("max", float(self._y[highest]), float(exposure))

    def restart_max(self) -> None:
        """Let the max line start again with the next samples."""
        self._max_from = self._y.size
        self.set_extreme_tracking_enabled("max", self.tracks_extreme("max"))

    def scale_max(self, exposure: float) -> bool:
        """Move the max line to where its value would be with this exposure time.

        Returns False, with no effect, if the exposure time of its value is unknown.
        """
        extreme = self._extremes["max"]
        factor = exposure / extreme.exposure if extreme.exposure else np.nan
        if extreme.value is None or not (np.isfinite(factor) and factor > 0):
            return False
        self._max_from = self._y.size
        extreme.value *= factor
        extreme.exposure = exposure
        extreme.set_estimated(True)
        extreme.line.setValue(extreme.value)
        return True


class FitErrorPlot(MetricTimePlot):
    def __init__(self) -> None:
        super().__init__("", "#808080", show_xlabel=True, preserve_gaps=True)
        self.thresholds: Sequence[float] = config.FIT_ERROR_THRESHOLDS
        self.samples = self.plot(
            [],
            [],
            pen=None,
            symbol="o",
            symbolSize=6,
            symbolPen=pg.mkPen("#282828", width=1),
        )
        self._brushes = [pg.mkBrush(color) for color in config.FIT_ERROR_COLORS]

    def set_thresholds(self, thresholds: Sequence[float]) -> None:
        self.thresholds = thresholds
        x, y = self.curve.getData()
        if x is not None and y is not None:
            self._color_samples(x, y)

    def _draw_samples(self) -> None:
        super()._draw_samples()
        x, values = self.curve.getData()
        self._color_samples(x, values)

    def reset_history(self) -> None:
        super().reset_history()
        self.samples.setData([], [])

    def _color_samples(self, x: np.ndarray | None, y: np.ndarray | None) -> None:
        if x is None or y is None or not len(y):
            self.samples.setData([], [])
            return
        finite = np.isfinite(y)
        x, y = x[finite], y[finite]
        bands = np.searchsorted(self.thresholds, y, side="right")
        self.samples.setData(x, y, symbolBrush=[self._brushes[band] for band in bands])


# --- Private helpers ---


@dataclass
class _Extreme:
    """A highest- or lowest-value line of a `MetricTimePlot`."""

    line: pg.InfiniteLine
    enabled: bool = False
    value: float | None = None
    exposure: float = np.nan  # exposure time of the value; NaN: not to be scaled
    _estimated: bool = False

    def set_estimated(self, estimated: bool) -> None:
        """Mark a value that was scaled to another exposure instead of measured."""
        if estimated != self._estimated:
            self._estimated = estimated
            name = self.line.label.format.removeprefix("≈ ")
            self.line.label.setFormat(f"≈ {name}" if estimated else name)


def _line_label(slot: int, color: str | None = None) -> dict[str, object]:
    """Label options of a horizontal line: at the left edge, side by side per slot."""
    options: dict[str, object] = {
        "position": 0.01 + 0.09 * slot,
        "anchors": [(0, 0), (0, 1)],  # the text starts there, below or above the line
    }
    if color is not None:
        options["color"] = color
    return options


def _moving_average(
    t: np.ndarray,
    y: np.ndarray,
    at: np.ndarray,
    window: float,
    breaks: np.ndarray,
    period: float = 0.0,
) -> np.ndarray:
    """Mean of ``y`` within half a ``window`` before and after the samples ``at``.

    Near the ends and next to a break there are fewer values on one side; the mean of
    the newest sample only has earlier ones.

    Parameters
    ----------
    t
        Times in increasing order.
    y
        Values; NaN where one is missing. A window of only NaN gives NaN.
    at
        Indices of the samples to average around.
    window
        Full length of the window, in the unit of ``t``.
    breaks
        Increasing indices of samples that start a new part, averaged on its own.
    period
        Values this far apart are the same (angles); 0: no such period.
    """
    edges = np.concatenate(([0], breaks, [t.size]))
    part = np.searchsorted(breaks, at, side="right")
    start = np.searchsorted(t, t[at] - window / 2, side="left")
    stop = np.searchsorted(t, t[at] + window / 2, side="right")
    start, stop = np.maximum(start, edges[part]), np.minimum(stop, edges[part + 1])

    valid = np.isfinite(y)
    count = np.concatenate(([0], np.cumsum(valid)))
    count = count[stop] - count[start]

    def mean(values: np.ndarray) -> np.ndarray:
        # sums of small differences: no rounding errors from a large common offset
        offset = values[valid].mean() if valid.any() else 0.0
        total = np.concatenate(([0.0], np.cumsum(np.where(valid, values - offset, 0))))
        result = np.full(at.size, np.nan)
        np.divide(total[stop] - total[start], count, out=result, where=count > 0)
        return result + offset

    if not period:
        return mean(y)
    turn = 2 * np.pi / period
    return np.arctan2(mean(np.sin(turn * y)), mean(np.cos(turn * y))) / turn


def _screen_samples(
    t: np.ndarray, y: np.ndarray, view: tuple[float, float], columns: int
) -> np.ndarray:
    """Indices of the samples that draw the same line as all of them on screen.

    Per pixel column of ``view`` the lowest and highest sample, plus one NaN for a
    column of only NaN (a gap) and the first and last sample. Outside the view the
    columns are wider, so the automatic ranges still see every extreme value.

    Parameters
    ----------
    t
        Times in increasing order.
    y
        Values; NaN where one is missing.
    view
        Shown time range.
    columns
        Width of the view in pixels.
    """
    low, high = np.clip(view, t[0], t[-1])
    edges = np.concatenate(
        (
            np.linspace(t[0], low, _HIDDEN_COLUMNS, endpoint=False),
            np.linspace(low, high, columns, endpoint=False),
            np.linspace(high, t[-1], _HIDDEN_COLUMNS, endpoint=False),
        )
    )
    starts = np.unique(np.searchsorted(t, edges))
    starts = starts[starts < t.size]
    missing = np.isnan(y)
    lowest = np.minimum.reduceat(np.where(missing, np.inf, y), starts)
    highest = np.maximum.reduceat(np.where(missing, -np.inf, y), starts)
    column = np.repeat(np.arange(starts.size), np.diff(starts, append=t.size))
    picked = [np.array([0, t.size - 1]), starts[lowest > highest]]
    for extreme in (lowest, highest):
        matches = np.flatnonzero(y == extreme[column])
        picked.append(matches[np.unique(column[matches], return_index=True)[1]])
    return np.unique(np.concatenate(picked))
