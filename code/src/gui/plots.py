"""Live plots with pyqtgraph (fast enough to redraw every frame).

Plots can be dragged, zoomed (mouse wheel, except in profiles and metrics), set to exact
limits via the plot menu, and reset with the small "A" button in their corner.
"""

from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from enum import IntEnum
from functools import partial
from itertools import combinations, pairwise

import numpy as np
import pyqtgraph as pg
from numpy.typing import ArrayLike
from pyqtgraph.GraphicsScene.mouseEvents import MouseClickEvent
from PySide6.QtCore import (
    QByteArray,
    QEvent,
    QObject,
    QRectF,
    QSignalBlocker,
    QSize,
    Qt,
    QTimer,
)
from PySide6.QtGui import (
    QAction,
    QColor,
    QPainter,
    QPaintEvent,
    QPalette,
    QPen,
    QShowEvent,
    QWheelEvent,
)
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QDialogButtonBox,
    QDockWidget,
    QLabel,
    QMenu,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)
from src import config
from src.analysis.second_moments import D80_TO_GAUSSIAN_DIAMETER
from src.gui.widgets.choices import Checkbox
from src.gui.widgets.item_order import complete_order
from src.gui.widgets.layouts import DockArea
from src.gui.widgets.live_label import LiveLabel
from src.gui.widgets.number_fields import FloatSelector
from src.gui.widgets.toolbar import ButtonsOrMenu, ScrollingRow

PLOT_HELP = (
    "Drag: move | right-click or double-click: plot menu with exact axis limits | "
    "the 'A' button: automatic limits"
)
SIZE_PLOT_LABELS = {
    "fit_d_short": "Fit minor diameter",
    "fit_d_long": "Fit major diameter",
    "d4s_minor": "D4σ minor width",
    "d4s_major": "D4σ major width",
    "d4s_average": "D4σ average width",
    "d80": "D80",
}
#: long axis angle [°], counter-clockwise from horizontal; hidden until chosen
ANGLE_PLOT_LABELS = {
    "fit_angle": "Fit angle",
    "d4s_angle": "D4σ angle",
}
FIT_ANGLE_DIMMED_PEN = "#808080"  # the angle of a symmetric fit isn't fitted
#: highest/lowest-value lines of the metric plots: (light theme, dark theme)
# vertical lines at changes of the exposure and of the ROI size (light and dark theme)
EXPOSURE_MARK_COLOR = "#d08a1e"
REGION_MARK_COLOR = "#8a8a8a"
EXTREME_LINE_COLORS = {"max": ("#d0021b", "#ff5c5c"), "min": ("#0a5ad6", "#5ca8ff")}
METRIC_LABELS = {
    "width": "Average fit width",
    "max": "Peak power",
    "mean": "Mean power",
    "sum": "ROI sum [k%]",
    "fit_x": "Fit center horizontal",
    "peak_x": "Peak pixel horizontal",
    "fit_y": "Fit center vertical",
    "peak_y": "Peak pixel vertical",
    "fit_error": "Gaussian fit error",
    **SIZE_PLOT_LABELS,
    **ANGLE_PLOT_LABELS,
}

DEFAULT_METRIC_COLUMNS = (("max", "mean", "sum"), ("width", "fit_x", "fit_y"))

#: related plots, placed next to each other by "Arrange"
METRIC_GROUPS = (
    ("max", "mean", "sum"),
    ("width", "fit_d_short", "fit_d_long"),
    ("d4s_minor", "d4s_major", "d4s_average", "d80"),
    ("fit_x", "fit_y"),
    ("peak_x", "peak_y"),
    ("fit_angle", "d4s_angle"),
    ("fit_error",),
)
#: hover text of the plot titles
METRIC_HELP = {
    "width": "Mean of the Gaussian fit's two 1/e² diameters.",
    "max": "Brightest pixel of the analyzed region.",
    "mean": "Mean of all pixels of the analyzed region.",
    "sum": config.ROI_SUM_UNIT_TOOLTIP,
    "fit_x": "Horizontal center of the Gaussian fit, from the left edge.",
    "fit_y": "Vertical center of the Gaussian fit, from the bottom edge.",
    "peak_x": "Horizontal position of the brightest pixel, from the left edge.",
    "peak_y": "Vertical position of the brightest pixel, from the bottom edge.",
    "fit_error": "Difference between the beam's shape and the Gaussian fit, relative to "
    "the beam: 0 % is a perfect Gaussian. Noise and background hardly count.",
    "fit_d_short": "Shorter 1/e² diameter of the Gaussian fit.",
    "fit_d_long": "Longer 1/e² diameter of the Gaussian fit.",
    "d4s_minor": "Shorter second-moment (ISO 11146) diameter.",
    "d4s_major": "Longer second-moment (ISO 11146) diameter.",
    "d4s_average": "Mean of the two second-moment (ISO 11146) diameters.",
    "d80": "Diameter of the circle around the centroid holding 80 % of the power.",
    "fit_angle": "Long axis of the Gaussian fit, counter-clockwise from horizontal.",
    "d4s_angle": "Long axis of the D4σ ellipse, counter-clockwise from horizontal.",
}

# Darker strokes on light plots, brighter strokes on dark plots.
METRIC_LINE_COLORS = {
    "width": ("#7139ad", "#bf91ff"),
    "max": ("#175ab3", "#62aaff"),
    "mean": ("#007b83", "#4ed9e3"),
    "sum": ("#2f753a", "#80d884"),
    "fit_x": ("#3443a8", "#8c9aff"),
    "fit_y": ("#a3266c", "#f083bb"),
    "peak_x": ("#af540e", "#ffa456"),
    "peak_y": ("#92700b", "#f4ce5e"),
    "fit_d_short": ("#794589", "#d693e9"),
    "fit_d_long": ("#9c3261", "#f47eac"),
    "d4s_minor": ("#147763", "#66d5b4"),
    "d4s_major": ("#4d751d", "#b0d975"),
    "d4s_average": ("#3c725d", "#83c9a8"),
    "d80": ("#ac4634", "#ff9a87"),
    "fit_angle": ("#5b4fa8", "#a89cff"),
    "d4s_angle": ("#2d6f7f", "#7fcadb"),
}

#: metric plots draw fewer samples from this many per pixel column on
_SAMPLES_PER_COLUMN = 4
_MIN_PIXEL_COLUMNS = 200  # a plot not laid out yet has no useful width
_HIDDEN_COLUMNS = 100  # on either side of the shown time range
_TIME_LIMIT_TOLERANCE = 0.005  # of the time axis: a pixel or two
_TIME_GAP = 0.03  # of the shown history: room between the newest value and the edge
_DETAIL_MARGIN = 0.1  # of the shown time range, drawn in full detail on either side
_POWER_KEYS = ("width", "max", "mean", "sum")
_POSITION_KEYS = ("fit_x", "fit_y", "peak_x", "peak_y")
_METRIC_KEYS = (
    *_POWER_KEYS,
    *_POSITION_KEYS,
    *SIZE_PLOT_LABELS,
    *ANGLE_PLOT_LABELS,
    "fit_error",
)

pg.setConfigOptions(antialias=False)


class MaxOnExposure(IntEnum):
    """What the max lines do when the camera exposure changes."""

    RESET = 0
    SCALE = 1  # with the exposure, for signal levels; the others start again
    KEEP = 2


class LivePlot(pg.PlotWidget):
    """PlotWidget with theme colors and a menu accessible across the plot."""

    def __init__(self, title: str = "", x_label: str = "", y_label: str = "") -> None:
        # set first: PlotWidget.__init__ already applies the theme
        self._curve_colors: str | tuple[str, str] | None = None
        self._metric_curve: pg.PlotDataItem | None = None
        super().__init__(viewBox=_ManualRangeViewBox())
        self._metrics_controls = False
        item = self.plot_item
        # Keep axis ranges and export, omit pyqtgraph's extra data transforms.
        item.setMenuEnabled(False, enableViewBoxMenu=True)
        item.showGrid(x=True, y=True, alpha=0.3)
        if title:
            item.setTitle(title, size="9pt")
        if x_label:
            item.setLabel("bottom", x_label)
        if y_label:
            item.setLabel("left", y_label)
        scene = self.scene()
        assert isinstance(scene, pg.GraphicsScene)  # PlotWidget always uses one
        scene.sigMouseClicked.connect(self._on_click)
        self.apply_theme()

    @property
    def plot_item(self) -> pg.PlotItem:
        """The plot item made in ``__init__`` (pyqtgraph declares it optional)."""
        item = self.plotItem
        assert item is not None
        return item

    def apply_theme(self) -> None:
        palette = QApplication.palette()
        text = palette.color(QPalette.ColorRole.WindowText)
        self.setBackground(palette.color(QPalette.ColorRole.Base))
        item = self.plot_item
        for name in ("left", "right", "bottom"):
            axis = item.getAxis(name)
            axis.setPen(pg.mkPen(text))
            axis.setTextPen(pg.mkPen(text))
        item.titleLabel.setAttr("color", text.name())
        if self._metric_curve is not None:
            self._metric_curve.setPen(self._metric_pen())

    def set_curve_colors(self, colors: str | tuple[str, str]) -> None:
        """Recolor the metric curve (one color, or light and dark theme colors)."""
        self._curve_colors = colors
        if self._metric_curve is not None:
            self._metric_curve.setPen(self._metric_pen())

    def _add_metric_curve(self, colors: str | tuple[str, str]) -> pg.PlotDataItem:
        self._curve_colors = colors
        self._metric_curve = self.plot([], [], pen=self._metric_pen())
        return self._metric_curve

    def _metric_pen(self) -> QPen:
        colors = self._curve_colors
        if colors is None or isinstance(colors, str):
            return pg.mkPen(colors, width=1.5)
        base = QApplication.palette().color(QPalette.ColorRole.Base)
        return pg.mkPen(colors[int(base.lightness() < 128)], width=2)

    def _on_click(self, event: MouseClickEvent) -> None:
        right_click = (
            event.button() == Qt.MouseButton.RightButton and not event.isAccepted()
        )
        double_click = event.button() == Qt.MouseButton.LeftButton and event.double()
        if right_click or double_click:
            event.accept()
            self.getViewBox().raiseContextMenu(event)

    def add_settings_menu(self, menu: QMenu) -> None:
        native_menu = self.getViewBox().getMenu(None)
        native_menu.insertMenu(native_menu.actions()[0], menu)

    def use_metrics_controls(self) -> None:
        self._metrics_controls = True
        view_box = self.getViewBox()
        if isinstance(view_box, _ManualRangeViewBox):
            view_box.steady_auto_y = True

    def set_signal_limits(
        self, x_bounds: tuple[float, float] | None, signals: Iterable[np.ndarray]
    ) -> None:
        limits: dict[str, float | None] = {}
        if x_bounds is not None:
            low, high = x_bounds
            if low == high:
                low, high = low - 0.5, high + 0.5
            limits.update(xMin=low, xMax=high, maxXRange=high - low)
        ranges = []
        for signal in signals:
            finite = signal[np.isfinite(signal)]
            if finite.size:
                ranges.append((float(finite.min()), float(finite.max())))
        if ranges:
            low = min(bounds[0] for bounds in ranges)
            high = max(bounds[1] for bounds in ranges)
            padding = max(0.05 * (high - low), 1e-6)
            if low == high:
                padding = max(padding, abs(low) * 0.05)
            low, high = low - padding, high + padding
            view_box = self.getViewBox()
            steady = getattr(view_box, "steady_auto_y", False)
            if view_box.autoRangeEnabled()[1]:
                view_box.typed_y_range = False
                if steady:  # room for the y range `_steady_range` keeps or picks
                    low, high = _steady_range(view_box.viewRange()[1], (low, high))
            elif not self._metrics_controls or getattr(
                view_box, "typed_y_range", False
            ):
                # a manual y range stays as set: the limits only grow to include it
                view_low, view_high = view_box.viewRange()[1]
                low, high = min(low, view_low), max(high, view_high)
            limits.update(yMin=low, yMax=high, maxYRange=high - low)
        elif self._metrics_controls:
            limits.update(yMin=None, yMax=None, maxYRange=None)
        self.setLimits(**limits)

    def show_values_right(self) -> None:
        """The y axis values on the right, beside the newest values of time plots."""
        item = self.plot_item
        item.showAxis("left", False)
        item.showAxis("right", True)
        item.getAxis("right").setStyle(showValues=True)

    def wheelEvent(self, ev: QWheelEvent) -> None:
        # no zoom: the wheel scrolls the page around the plot (touchpads look like
        # wheels on some laptops); the axis limits are in the plot menu
        ev.ignore()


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
        extreme.enabled = bool(enabled)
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


class LazyPlotPanel(QWidget):
    """Panel that makes its plots once they are needed, so the app starts faster.

    A plot takes about 10 ms to make. Subclasses make theirs in ``_make_plots``, with the
    settings chosen until then; anything that returns a plot calls ``build_plots`` first.
    """

    def __init__(self) -> None:
        super().__init__()
        self._plots_built = False
        #: called once the plots exist, e.g. to add entries to their menus
        self.on_plots_built: Callable[[], object] | None = None

    def build_plots(self) -> None:
        """Make the plots, unless they exist already."""
        if self._plots_built:
            return
        self._plots_built = True  # first: `_make_plots` uses what calls this method
        self._make_plots()
        if self.on_plots_built is not None:
            self.on_plots_built()

    def _make_plots(self) -> None:
        raise NotImplementedError


class MetricsTimePlots(LazyPlotPanel):
    """ROI signal, width, and positions over time with a shared time axis."""

    def __init__(
        self,
        history_control: QWidget | None = None,
        on_background_change: Callable[[bool], object] | None = None,
    ) -> None:
        super().__init__()
        self.setObjectName("metrics_plot_layout")
        self._resize_timer = QTimer(self, singleShot=True, interval=120)
        self._resize_timer.timeout.connect(self._on_resized)
        self._settle_timer = QTimer(self, singleShot=True, interval=1000)
        self._settle_timer.timeout.connect(self._forget_saved_layout)
        # both empty until the plots are made: loops over them then do nothing
        self._metric_plots: dict[str, MetricTimePlot] = {}
        self._plot_docks: dict[MetricTimePlot, QDockWidget] = {}
        self._average_window = config.METRICS_AVERAGE_LINE_S
        self._fit_error_thresholds: Sequence[float] = config.FIT_ERROR_THRESHOLDS
        self._lines_state: dict[str, object] | None = None  # restored before that
        self._fit_angle_dimmed = False
        self._size_plot_unit: str | None = None
        self._d80_normalized = False
        self._history_window: float | None = None
        self._custom_x_range: tuple[float, float] | None = None
        self._data_x_min: float | None = None
        self._time_leader: MetricTimePlot | None = None
        self._plot_order = list(_METRIC_KEYS)
        self._pinned: set[MetricTimePlot] = set()  # plots with a pin line
        self._arranged = False  # a new layout is arranged when it is first shown
        # restored layout, until the panel has been shown at its size: a tab in the
        # background is tiny, which would squeeze the plots to equal sizes
        self._saved_layout: QByteArray | None = None
        # restored lines, until the first values arrive: unit of the lengths and the
        # levels of each line by plot
        self._saved_unit: str | None = None
        self._saved_levels: dict[str, dict[str, float]] = {}
        self._titles: dict[MetricTimePlot, str] = {}  # without the notes
        self._title_notes = ""  # how the values are made, shown after the titles
        # per plot: history time [s] up to which its data was reset
        self._reset_after: dict[MetricTimePlot, float] = {}
        self._latest_t: float | None = None
        #: for the max lines; unless kept, those of `_region_dependent` also start again
        #: at a new ROI size
        self.max_on_exposure = MaxOnExposure.SCALE
        self._background_subtracted = False
        self._signal_plots: set[MetricTimePlot] = set()
        self._region_plots: set[MetricTimePlot] = set()
        # count of exposure changes and ROI pixels of the newest sample shown
        self._conditions: tuple[float, float] | None = None
        one_plot = " in every plot (right-click a plot for only that one)"
        self.pin_button = _toggle("📌", f"Pin the current value{one_plot}")
        self.track_max_button = _toggle(
            "Max", f"Track the highest value since switching on{one_plot}"
        )
        self.track_min_button = _toggle(
            "Min", f"Track the lowest value since switching on{one_plot}"
        )
        self._line_buttons = {
            "pin": self.pin_button,
            "max": self.track_max_button,
            "min": self.track_min_button,
        }
        for line, button in self._line_buttons.items():
            button.toggled.connect(partial(self._set_lines, line))
        self.fps_label = LiveLabel("— FPS")
        # room for three digits: the controls beside it stay in place
        self.fps_label.setMinimumWidth(
            self.fps_label.fontMetrics().horizontalAdvance("000 FPS")
        )
        self.fps_label.setObjectName("metrics_fps_label")
        self.fps_label.setToolTip(
            "How often the plots are redrawn. The limit is Metrics → Max redraw FPS "
            "in the sidebar; the history is sampled separately."
        )
        self.show_x_axis = Checkbox(self.set_x_axis_visible, "Show X axis")
        self.show_x_axis.setObjectName("metrics_show_x_axis")
        self.show_x_axis.setToolTip("Time values under every plot")
        self.background_history = Checkbox(
            on_background_change, "Record while not shown", start_value=False
        )
        self.background_history.setObjectName("metrics_background_history")
        self.background_history.setToolTip(
            "Keep collecting plot history while the Metrics tab is not shown or "
            "Camaconda is minimized."
        )
        # most used on the left: a narrow tab shows those and has the others in a menu
        header = ScrollingRow()
        header.addWidget(self.fps_label)
        for button in (self.pin_button, self.track_max_button, self.track_min_button):
            header.addWidget(button)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(2, 2, 2, 2)
        layout.setSpacing(0)
        # separate buttons when the header has room, else one "Axes & layout" menu
        tools = ButtonsOrMenu(
            "Axes & layout",
            (
                ("Auto Y", self.auto_y, "Fit each plot's y axis to its data"),
                (
                    "Fix Y",
                    self.fix_y,
                    "Fit each plot's y axis to its current data once and keep it",
                ),
                ("Auto X", self.auto_x, "Show the whole history again"),
                ("X range", self.edit_x_range, "Type the shown time span"),
                (
                    "Arrange",
                    self.arrange_plots,
                    "Arrange the shown plots with related ones together",
                ),
                ("Reset", self.reset_all, "Clear the data of every plot"),
            ),
        )
        header.addWidget(tools)
        if history_control is not None:
            header.addWidget(history_control, optional=True)
        header.addWidget(self.show_x_axis, optional=True)
        header.addWidget(self.background_history, optional=True)
        header.row.addStretch()
        layout.addWidget(header)
        # no tabs: a plot dropped onto another as a tab couldn't be dragged out again
        self.plot_area = DockArea(tabs=False)
        self._shown_keys = {key for column in DEFAULT_METRIC_COLUMNS for key in column}
        self._empty_label = QLabel("Choose metrics in the sidebar.")
        self._empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._empty_label.hide()
        self.plot_scroll = QScrollArea()
        self.plot_scroll.setWidgetResizable(True)
        self.plot_scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self.plot_scroll.setWidget(self.plot_area)
        layout.addWidget(self.plot_scroll, 1)
        layout.addWidget(self._empty_label, 1)
        self._axis_width_timer = QTimer(self, singleShot=True)
        self._axis_width_timer.timeout.connect(self._align_axes)

    def _make_plots(self) -> None:
        """Make the plots in their docks, with the settings and layout chosen so far."""
        for key in _METRIC_KEYS:
            self._metric_plots[key] = (
                FitErrorPlot()
                if key == "fit_error"
                else MetricTimePlot(
                    "", METRIC_LINE_COLORS[key], show_xlabel=True, preserve_gaps=True
                )
            )
        for plot in self._metric_plots.values():
            plot.use_metrics_controls()
            plot.average_window = self._average_window
        for plot in self.angle_plots.values():
            plot.average_period = 180.0
        self.fit_error_plot.set_thresholds(self._fit_error_thresholds)
        self._signal_plots = {self.max_plot, self.mean_plot, self.int_plot}
        self._region_plots = {self.mean_plot, self.int_plot}
        near_clipping = pg.LinearRegionItem(
            (config.HIGH_SIGNAL_PERCENT, 100.0),
            orientation="horizontal",
            brush=_NEAR_CLIPPING_BRUSH,
            pen=pg.mkPen(None),
            movable=False,
        )
        near_clipping.setZValue(-10)  # behind the samples
        # ignored by the automatic range: a weak signal still fills the plot
        self.max_plot.plot_item.addItem(near_clipping, ignoreBounds=True)
        for key, title, plot in (
            ("width", "Avg width [µm]", self.avg_plot),
            ("max", "Peak power [%]", self.max_plot),
            ("mean", "Mean power [%]", self.mean_plot),
            ("sum", METRIC_LABELS["sum"], self.int_plot),
            ("x", f"{METRIC_LABELS['fit_x']} [px]", self.position_plots["fit_x"]),
            ("y", f"{METRIC_LABELS['fit_y']} [px]", self.position_plots["fit_y"]),
            (
                "peak_x",
                f"{METRIC_LABELS['peak_x']} [px]",
                self.position_plots["peak_x"],
            ),
            (
                "peak_y",
                f"{METRIC_LABELS['peak_y']} [px]",
                self.position_plots["peak_y"],
            ),
            ("fit_error", "Gaussian fit error [%]", self.fit_error_plot),
            *(
                (key, label, self.size_plots[key])
                for key, label in SIZE_PLOT_LABELS.items()
            ),
            *(
                (key, f"{label} [°]", self.angle_plots[key])
                for key, label in ANGLE_PLOT_LABELS.items()
            ),
        ):
            area = (
                Qt.DockWidgetArea.RightDockWidgetArea
                if plot in self.position_plots.values()
                else Qt.DockWidgetArea.LeftDockWidgetArea
            )
            self._plot_docks[plot] = self.plot_area.add_panel(
                f"metric_{key}", title, plot, area
            )
            self._titles[plot] = title
            dock = self._plot_docks[plot]
            dock.setTitleBarWidget(_ClippedTitle(dock))
            self._add_line_actions(plot)
        shown = self._shown_plots
        for plot, dock in self._plot_docks.items():
            if plot not in shown:
                dock.hide()
        self._sync_visible_plots()
        for plot in self._metric_plots.values():
            left = plot.getAxis("left")
            plot.plot_item.layout.setAlignment(left, Qt.AlignmentFlag.AlignRight)
            left.geometryChanged.connect(self._axis_width_timer.start)
            right = plot.getAxis("right")
            plot.plot_item.layout.setAlignment(right, Qt.AlignmentFlag.AlignLeft)
            right.geometryChanged.connect(self._axis_width_timer.start)
            axis = plot.getAxis("bottom")
            axis.setStyle(tickTextOffset=1)
            axis.label.document().setDocumentMargin(0)
            plot.installEventFilter(self)
        self.set_x_axis_visible(self.show_x_axis.get())
        for plot in self._metric_plots.values():
            plot.show_values_right()
        self._axis_width_timer.start()
        self.set_processing(False, "")
        if self._d80_normalized:
            self._update_d80_title("px")
        if self._history_window is not None:
            for plot in self._metric_plots.values():
                plot.setLimits(**_time_limits(self._history_window))
        if self._history_window is not None or self._custom_x_range is not None:
            self._apply_x_range()
        if self._lines_state is not None:
            self.restore_lines_state(self._lines_state)
        if self._saved_layout is not None:
            self._restore_layout(self._saved_layout)
        self._resize_timer.start()  # lays out the plots

    def set_processing(
        self, background_subtracted: bool, notes: str, *, part_of_image: bool = False
    ) -> None:
        """Say in the plot titles and their hover text how the values are made.

        Parameters
        ----------
        background_subtracted
            Whether the values are measured after the background subtraction.
        notes
            Further lines about the processing, shown in the hover text.
        part_of_image
            Whether only the ROI or the visible part of the image is measured.
        """
        self.build_plots()
        self._background_subtracted = background_subtracted
        shown = (("ROI", part_of_image), ("sub BG", background_subtracted))
        title_notes = ", ".join(note for note, applies in shown if applies)
        if title_notes != self._title_notes:
            self._title_notes = title_notes
            for plot, title in self._titles.items():
                self._set_title(plot, title)
        background = (
            "Measured after background subtraction (sub BG)."
            if background_subtracted
            else "Measured without background subtraction."
        )
        for key, plot in self._metric_plots.items():
            tip = "\n".join(filter(None, (METRIC_HELP[key], background, notes)))
            # on the title only: over the plot it would cover the curve
            title_bar = self._plot_docks[plot].titleBarWidget()
            if title_bar.toolTip() != tip:
                title_bar.setToolTip(tip)

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        self._resize_timer.start()  # lays out the plots, once the panel has its size

    def _set_title(self, plot: MetricTimePlot, title: str) -> None:
        self._titles[plot] = title
        suffix = f" ({self._title_notes})" if self._title_notes else ""
        self._plot_docks[plot].setWindowTitle(title + suffix)

    def show_redraw_rate(self, fps: float | None) -> None:
        """Show the plots' redraw rate; None: not measured yet."""
        self.fps_label.setText("— FPS" if fps is None else f"{fps:.0f} FPS")

    def set_x_axis_visible(self, visible: bool) -> None:
        for plot in self._metric_plots.values():
            axis = plot.getAxis("bottom")
            axis.setStyle(showValues=visible)
            axis.showLabel(visible)
            axis.setHeight(None if visible else 4)
            plot.setMinimumHeight(85 if visible else 65)

    def eventFilter(self, plot: QObject, event: QEvent) -> bool:
        if (
            event.type() == QEvent.Type.Resize
            and isinstance(plot, QWidget)
            and plot.isVisible()
        ):
            if not self.is_resizing():
                # The docks can still lay out while their graphs wait for the last size.
                for metric in self._metric_plots.values():
                    metric.viewport().setUpdatesEnabled(False)
            self._resize_timer.start()
        return super().eventFilter(plot, event)

    def is_resizing(self) -> bool:
        return self._resize_timer.isActive()

    def _on_resized(self) -> None:
        for plot in self._metric_plots.values():
            plot.viewport().setUpdatesEnabled(True)
        if not self._plots_built or self.visibleRegion().isEmpty():
            return  # another tab is in front
        if not self._arranged:
            self.arrange_plots()
        elif self._saved_layout is not None:
            # The panel can still grow a little, e.g. when its title bar folds. Qt
            # would spread that evenly and flatten the tall plots with every start.
            self._restore_layout(self._saved_layout)
            if not self._settle_timer.isActive():
                self._settle_timer.start()

    def _forget_saved_layout(self) -> None:
        self._saved_layout = None

    def get_saved_state(self) -> dict[str, object]:
        return {
            "layout": self._saved_layout or self.plot_area.saveState(),
            "arranged": self._arranged,
            "order": self._plot_order,
            "x_range": self._custom_x_range,
            **self.get_lines_state(),
        }

    def get_lines_state(self) -> dict[str, object]:
        """Which plots have a max, min or pin line, and the levels of the lines."""
        if not self._plots_built and self._lines_state is not None:
            return dict(self._lines_state)
        unit, levels = self._saved_unit, self._saved_levels
        if not levels:  # else: no values arrived since they were restored
            unit = self._size_plot_unit
            levels = {
                line: {
                    key: level
                    for key, plot in self._metric_plots.items()
                    if (level := self._line_level(plot, line)) is not None
                }
                for line in _LINE_LEVEL_KEYS
            }
        state: dict[str, object] = {
            line: [
                key
                for key, plot in self._metric_plots.items()
                if self.has_line(plot, line)
            ]
            for line in _LINE_LEVEL_KEYS
        }
        state["pin_unit"] = unit
        for line, name in _LINE_LEVEL_KEYS.items():
            state[name] = levels.get(line, {})
        return state

    def restore_lines_state(self, state: dict[str, object]) -> None:
        """Set the lines from ``get_lines_state``; levels follow with the first values."""
        if not self._plots_built:
            names = {*_LINE_LEVEL_KEYS, *_LINE_LEVEL_KEYS.values(), "pin_unit"}
            self._lines_state = {k: v for k, v in state.items() if k in names}
            for line, button in self._line_buttons.items():
                with QSignalBlocker(button):
                    button.setChecked(bool(state.get(line)))
            return
        # states of older versions lack some entries
        for line in _LINE_LEVEL_KEYS:
            keys = state.get(line, ())
            for key, plot in self._metric_plots.items():
                # True: every plot
                self.set_line(
                    plot, line, keys is True or (isinstance(keys, list) and key in keys)
                )
        unit = state.get("pin_unit")
        self._saved_unit = unit if isinstance(unit, str) else None
        self._saved_levels = {
            line: dict(levels)
            for line, name in _LINE_LEVEL_KEYS.items()
            if isinstance(levels := state.get(name), dict) and levels
        }

    def restore_saved_state(self, state: object) -> None:
        if not isinstance(state, dict):
            raise TypeError("Expected Metrics layout settings.")
        self._plot_order = complete_order(state["order"], _METRIC_KEYS)
        if (limits := state["x_range"]) is not None:
            self.set_custom_x_range(*limits)
        self.restore_lines_state(state)
        self._arranged = bool(state.get("arranged", True))
        layout = state["layout"]
        if self._plots_built:  # else: once they are made
            self._restore_layout(layout)
        self._saved_layout = layout  # again once the panel has its size
        self._resize_timer.start()

    def _restore_layout(self, layout: QByteArray) -> None:
        self.plot_area.restoreState(layout)
        shown = self._shown_plots
        for plot, dock in self._plot_docks.items():
            if (
                self.plot_area.dockWidgetArea(dock)
                == Qt.DockWidgetArea.NoDockWidgetArea
            ):
                self.plot_area.addDockWidget(
                    Qt.DockWidgetArea.RightDockWidgetArea, dock
                )
            visible = plot in shown
            if visible == dock.isHidden():
                dock.setVisible(visible)
        self._sync_visible_plots()

    def set_metric_visible(self, key: str, visible: bool) -> None:
        if visible:
            self._shown_keys.add(key)
        else:
            self._shown_keys.discard(key)
        if self._plots_built:
            self._plot_docks[self._metric_plots[key]].setVisible(visible)
            self._sync_visible_plots()

    def _sync_visible_plots(self) -> None:
        visible = [
            self._metric_plots[key]
            for key in self._plot_order
            if key in self._shown_keys
        ]
        self._time_leader = next(iter(visible), None)
        for plot in self._plot_docks:
            plot.setXLink(self._time_leader if plot in visible[1:] else None)
        self._empty_label.setVisible(not visible)
        self.plot_scroll.setVisible(bool(visible))
        self._axis_width_timer.start()

    def _align_axes(self) -> None:
        """The same gutter for the y axis values of every plot, on each side."""
        # Keep each axis free to measure its labels, and reserve the same gutter.
        for name, column in (("left", 0), ("right", 2)):
            width = max(
                (
                    plot.getAxis(name).minimumWidth()
                    for plot in self._shown_plots
                    if plot.getAxis(name).isVisible()
                ),
                default=0,
            )
            for plot in self._metric_plots.values():
                layout = plot.plot_item.layout
                if layout.columnMinimumWidth(column) != width:
                    layout.setColumnMinimumWidth(column, width)

    @property
    def plots(self) -> tuple[MetricTimePlot, ...]:
        return tuple(self._plots_of(_POWER_KEYS).values())

    @property
    def avg_plot(self) -> MetricTimePlot:
        return self._plot("width")

    @property
    def max_plot(self) -> MetricTimePlot:
        return self._plot("max")

    @property
    def mean_plot(self) -> MetricTimePlot:
        return self._plot("mean")

    @property
    def int_plot(self) -> MetricTimePlot:
        return self._plot("sum")

    @property
    def fit_error_plot(self) -> FitErrorPlot:
        plot = self._plot("fit_error")
        assert isinstance(plot, FitErrorPlot)  # made by _make_plots
        return plot

    @property
    def position_plots(self) -> dict[str, MetricTimePlot]:
        return self._plots_of(_POSITION_KEYS)

    @property
    def size_plots(self) -> dict[str, MetricTimePlot]:
        return self._plots_of(SIZE_PLOT_LABELS)

    @property
    def angle_plots(self) -> dict[str, MetricTimePlot]:
        return self._plots_of(ANGLE_PLOT_LABELS)

    @property
    def plot_docks(self) -> dict[MetricTimePlot, QDockWidget]:
        self.build_plots()
        return self._plot_docks

    @property
    def tracked_plots(self) -> Iterable[MetricTimePlot]:
        self.build_plots()
        return self._metric_plots.values()

    @property
    def _shown_plots(self) -> set[MetricTimePlot]:
        return {
            plot for key, plot in self._metric_plots.items() if key in self._shown_keys
        }

    def _plot(self, key: str) -> MetricTimePlot:
        self.build_plots()
        return self._metric_plots[key]

    def _plots_of(self, keys: Iterable[str]) -> dict[str, MetricTimePlot]:
        self.build_plots()
        return {key: self._metric_plots[key] for key in keys}

    def set_history_window(self, seconds_back: float) -> None:
        seconds_back = max(1.0, float(seconds_back))
        if seconds_back == self._history_window:
            return
        self._history_window = seconds_back
        self._data_x_min = None
        for plot in self._metric_plots.values():
            plot.setLimits(**_time_limits(seconds_back))
        self._apply_x_range()

    def set_average_window(self, seconds: float) -> None:
        """Window of the average lines; 0 hides them."""
        self._average_window = seconds
        for plot in self._metric_plots.values():
            plot.set_average_window(seconds)

    def set_fit_error_thresholds(self, thresholds: Sequence[float]) -> None:
        """Fit errors [%] from which the points change their color."""
        self._fit_error_thresholds = thresholds
        if self._plots_built:
            self.fit_error_plot.set_thresholds(thresholds)

    def auto_y(self) -> None:
        for plot in self._metric_plots.values():
            plot.enableAutoRange(axis="y")

    def fix_y(self) -> None:
        for plot in self._metric_plots.values():
            plot.fix_y_to_data()

    def reset_plot(self, plot: MetricTimePlot) -> None:
        """Clear one plot; it shows only data that arrives from now on."""
        if self._latest_t is not None:
            self._reset_after[plot] = self._latest_t
        plot.reset_history()

    def reset_all(self) -> None:
        for plot in self._metric_plots.values():
            self.reset_plot(plot)

    def auto_x(self) -> None:
        self._custom_x_range = None
        self._apply_x_range()
        if self._time_leader is not None:
            self._time_leader.enableAutoRange(axis="x")

    def set_custom_x_range(self, minimum: float, maximum: float) -> bool:
        history = self._history_window or config.METRICS_MAX_HISTORY_S
        if not -history <= minimum < maximum <= 0:
            return False
        self._custom_x_range = (minimum, maximum)
        self._apply_x_range()
        return True

    def _apply_x_range(self) -> None:
        history = self._history_window or config.METRICS_MAX_HISTORY_S
        if self._data_x_min is not None:
            history = -self._data_x_min
        low, high = self._custom_x_range or (-history, _TIME_GAP * history)
        low = max(-history, low)
        if low >= high:
            low, high = -history, _TIME_GAP * history
        for plot in self._metric_plots.values():
            plot.getViewBox().setXRange(low, high, padding=0)

    def edit_x_range(self) -> None:
        dialog = QDialog(self)
        dialog.setWindowTitle("Metrics X range")
        layout = QVBoxLayout(dialog)
        history = self._history_window or config.METRICS_MAX_HISTORY_S
        low, high = (
            self._time_leader.viewRange()[0] if self._time_leader else (-history, 0)
        )
        fields = [
            FloatSelector(
                start_value=value, min_float=-history, max_float=0, label=label
            )
            for label, value in (("X min [s]", low), ("X max [s]", high))
        ]
        for field in fields:
            layout.addWidget(field)
        error = QLabel("X min must be less than X max.")
        error.hide()
        layout.addWidget(error)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.rejected.connect(dialog.reject)

        def apply_range() -> None:
            if self.set_custom_x_range(*(field.get() for field in fields)):
                dialog.accept()
            else:
                error.show()

        buttons.accepted.connect(apply_range)
        layout.addWidget(buttons)
        dialog.exec()

    def arrange_plots(self) -> None:
        """Tile the shown plots with related ones together.

        The result depends only on which plots are shown and the size of the panel.
        """
        self._arranged = True
        self._saved_layout = None
        self._plot_order = [key for group in METRIC_GROUPS for key in group]
        shown = [key for key in self._plot_order if key in self._shown_keys]
        if not shown:
            return
        self.build_plots()
        docks = [self._plot_docks[self._metric_plots[key]] for key in shown]
        default_plots = shown == [
            key for column in DEFAULT_METRIC_COLUMNS for key in column
        ]
        if default_plots:
            starts = (0, len(DEFAULT_METRIC_COLUMNS[0]), len(shown))
        else:
            # The plot area itself grows with the plots stacked in it.
            visible = self.plot_scroll.viewport()
            aspect = visible.width() / max(1, visible.height())
            columns = _plot_columns(len(docks), aspect)
            starts = (0, *_column_breaks(shown, columns), len(shown))
        groups = [docks[start:end] for start, end in pairwise(starts)]
        area = self.plot_area
        for dock in docks:
            area.removeDockWidget(dock)
        area.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, docks[0])
        for previous, current in pairwise(groups):
            area.splitDockWidget(previous[0], current[0], Qt.Orientation.Horizontal)
        for group in groups:
            for previous, current in pairwise(group):
                area.splitDockWidget(previous, current, Qt.Orientation.Vertical)
        for dock in docks:
            dock.show()
        self._sync_visible_plots()
        # sizes in pixels, once the new layout has its geometry
        QTimer.singleShot(
            0, area, lambda: self._size_arranged_plots(groups, default_plots)
        )

    def _size_arranged_plots(
        self, groups: list[list[QDockWidget]], default_plots: bool
    ) -> None:
        area = self.plot_area
        width, height = area.width(), area.height()
        tops = [group[0] for group in groups]
        if default_plots:
            left = round(0.61 * width)
            top = round(0.56 * height)
            rest = height - top
            area.resizeDocks(tops, [left, width - left], Qt.Orientation.Horizontal)
            for group in groups:
                area.resizeDocks(
                    group, [top, rest // 2, (rest + 1) // 2], Qt.Orientation.Vertical
                )
        else:
            area.resizeDocks(
                tops, [width // len(tops)] * len(tops), Qt.Orientation.Horizontal
            )
            for group in groups:
                area.resizeDocks(
                    group, [height // len(group)] * len(group), Qt.Orientation.Vertical
                )

    def set_fit_angle_dimmed(self, dimmed: bool) -> None:
        """Gray the fit angle plot: a symmetric fit keeps the angle at 0."""
        if dimmed == self._fit_angle_dimmed:
            return
        self._fit_angle_dimmed = dimmed
        plot = self.angle_plots["fit_angle"]
        plot.set_curve_colors(
            FIT_ANGLE_DIMMED_PEN if dimmed else METRIC_LINE_COLORS["fit_angle"]
        )
        title = f"{ANGLE_PLOT_LABELS['fit_angle']} [°]"
        self._set_title(
            plot, f"{title} (not fitted: symmetric fit)" if dimmed else title
        )

    def set_d80_normalized(self, enabled: bool) -> None:
        if enabled != self._d80_normalized:
            self._d80_normalized = enabled
            if not self._plots_built:
                return
            self.size_plots["d80"].reset_history()
            self._update_d80_title(self._size_plot_unit or "px")

    def _update_d80_title(self, unit: str) -> None:
        title = "D80 (Gaussian 1/e² equivalent)" if self._d80_normalized else "D80"
        self._set_title(self.size_plots["d80"], f"{title} [{unit}]")

    def update_plot(
        self,
        series: dict[str, np.ndarray],
        seconds_back: float | None = None,
        pixel_size_um: float | None = None,
    ) -> None:
        """``series``: dict of arrays from ``acquisition.MetricsLoop`` (signal in %)."""
        t = series["t"]
        if len(t) == 0:
            return
        self.build_plots()
        t_past = t - t[-1]  # negative values in the past, 0 = now
        keep = np.ones(t.size, dtype=bool)
        if seconds_back is not None:
            self.set_history_window(seconds_back)
        if self._history_window is not None:
            keep = t_past >= -self._history_window
        if self._reset_after and t[-1] < max(self._reset_after.values()):
            self._reset_after.clear()  # the history restarted (new connection)
        self._latest_t = float(t[-1])

        pixels = series["pixels"]
        exposures = series.get("exposure_changes", np.zeros(t.size))
        exposure_times = _change_times(t, exposures) - t[-1]
        region_times = _change_times(t, pixels) - t[-1]
        unknown = np.full(t.size, np.nan)
        sample_exposures = series.get("exposure_time", unknown)
        exposure_time = float(sample_exposures[-1])
        # a clipped value was higher in truth: no base for another exposure
        scalable = np.where(
            series.get("clipped", unknown) > 0, np.nan, sample_exposures
        )
        self._renew_max_lines(
            float(t[-1]), float(exposures[-1]), float(pixels[-1]), exposure_time
        )
        other_exposure = exposures != exposures[-1]
        other_region = other_exposure | (pixels != pixels[-1])
        new_exposure = np.diff(exposures, prepend=exposures[0]) != 0
        new_region = new_exposure | (np.diff(pixels, prepend=pixels[0]) != 0)
        if self.max_on_exposure == MaxOnExposure.KEEP:
            other_exposure = other_region = np.zeros(t.size, dtype=bool)
        region_dependent = self._region_dependent()

        def show(plot: MetricTimePlot, data: np.ndarray) -> None:
            shown = keep
            if (cutoff := self._reset_after.get(plot)) is not None:
                shown = keep & (t > cutoff)
            by_region = plot in self._region_plots
            older = np.flatnonzero(
                (other_region if plot in region_dependent else other_exposure)[shown]
            )
            plot.update_plot(
                t_past[shown],
                data[shown],
                max_from=int(older[-1]) + 1 if older.size else 0,
                breaks=np.flatnonzero(
                    (new_region if by_region else new_exposure)[shown]
                ),
                exposure=scalable[shown],
                time_origin=float(t[-1]),
            )
            start = t_past[shown][0] if shown.any() else 0.0
            plot.mark_changes(
                exposure_times[exposure_times > start],
                region_times[region_times > start] if by_region else np.empty(0),
            )

        roi_sum = series["mean"] * series["pixels"] / config.PERCENT_PER_KILOPERCENT
        # average fit diameter, in px while the pixel size is unset
        width = 0.5 * (series["fit_d_short_px"] + series["fit_d_long_px"])
        width = width * (pixel_size_um or 1.0)
        values = (width, series["max"], series["mean"], roi_sum)
        unit = "µm" if pixel_size_um is not None else "px"
        if unit != self._size_plot_unit:
            for key, plot in self.size_plots.items():
                self._set_title(plot, f"{SIZE_PLOT_LABELS[key]} [{unit}]")
                plot.reset_history()
            for key, plot in self.position_plots.items():
                self._set_title(plot, f"{METRIC_LABELS[key]} [{unit}]")
                plot.reset_history()
            self._set_title(self.avg_plot, f"Avg width [{unit}]")
            self.avg_plot.reset_history()
            self._size_plot_unit = unit
            self._update_d80_title(unit)
        times = t_past[keep]
        for plot, data in zip(self.plots, values):
            show(plot, data)
        for key, plot in self.position_plots.items():
            show(plot, series[f"{key}_px"] * (pixel_size_um or 1.0))
        for key, plot in self.size_plots.items():
            if key in self._shown_keys:
                scale = pixel_size_um or 1.0
                if key == "d80" and self._d80_normalized:
                    scale *= D80_TO_GAUSSIAN_DIAMETER
                show(plot, series[f"{key}_px"] * scale)
        for key, plot in self.angle_plots.items():
            if key in self._shown_keys and f"{key}_deg" in series:
                show(plot, series[f"{key}_deg"])
        if "fit_error" in self._shown_keys and "fit_error_percent" in series:
            show(self.fit_error_plot, series["fit_error_percent"])
        if times.size:
            self._limit_time_to_data(float(times[0]) if times.size > 1 else -1.0)
        if self._saved_levels:
            self._apply_saved_levels(unit)
        for plot in self._pinned:
            if not plot.has_pin():
                plot.set_pin_value(plot.get_current_value())

    def _renew_max_lines(
        self, now: float, exposure: float, pixels: float, exposure_time: float
    ) -> None:
        """Restart or scale the max lines whose values are no longer comparable.

        ``exposure`` is the count of exposure changes, ``exposure_time`` the new value.
        """
        before, self._conditions = self._conditions, (exposure, pixels)
        if (
            before is None
            or now < _CONDITIONS_SETTLE_S
            or self.max_on_exposure == MaxOnExposure.KEEP
        ):
            return
        scale = self.max_on_exposure == MaxOnExposure.SCALE
        region_dependent = self._region_dependent()
        for plot in self._metric_plots.values():
            new_region = before[1] != pixels and plot in region_dependent
            if before[0] == exposure and not new_region:
                continue
            scalable = scale and not new_region and plot in self._signal_plots
            if not (scalable and plot.scale_max(exposure_time)):
                plot.restart_max()

    def _region_dependent(self) -> set[MetricTimePlot]:
        """Plots whose values aren't comparable between ROI sizes."""
        if self._background_subtracted:
            # empty pixels add about nothing to the sum: it stays the beam's power
            return self._region_plots - {self.int_plot}
        return self._region_plots

    def _apply_saved_levels(self, unit: str) -> None:
        """Put the restored lines at their levels; lengths only in the same unit."""
        saved = self._saved_levels
        self._saved_levels = {}
        for key, plot in self._metric_plots.items():
            lengths = plot not in (
                *self.plots[1:],
                *self.angle_plots.values(),
                self.fit_error_plot,
            )
            if lengths and self._saved_unit != unit:
                continue
            for line, levels in saved.items():
                if key not in levels or not self.has_line(plot, line):
                    continue
                if line == "pin":
                    plot.set_pin_value(levels[key])
                else:
                    plot.include_in_extreme(line, levels[key])
                    plot._sync_marker_bounds()

    def _line_level(self, plot: MetricTimePlot, line: str) -> float | None:
        return plot.pin_value if line == "pin" else plot.extreme_value(line)

    def _limit_time_to_data(self, minimum: float) -> None:
        previous = self._data_x_min
        # the oldest sample's age changes a little with every sample: following it
        # exactly would lay out and paint every plot twice per update
        if minimum >= 0 or (
            previous is not None
            and abs(minimum - previous) <= _TIME_LIMIT_TOLERANCE * -previous
        ):
            return
        if previous is None:
            previous = -(self._history_window or config.METRICS_MAX_HISTORY_S)
        leader = self._time_leader
        follow_full = leader is not None and np.allclose(
            leader.viewRange()[0], (previous, -_TIME_GAP * previous)
        )
        auto = leader is not None and leader.getViewBox().autoRangeEnabled()[0]
        self._data_x_min = minimum
        for plot in self.tracked_plots:
            plot.setLimits(**_time_limits(-minimum))
        limited_custom = (
            self._custom_x_range is not None and previous > self._custom_x_range[0]
        )
        if not auto and (follow_full or limited_custom):
            self._apply_x_range()

    def reset_history(self) -> None:
        self._data_x_min = None
        self._reset_after.clear()
        self._conditions = None
        self._latest_t = None
        history = self._history_window or config.METRICS_MAX_HISTORY_S
        leader = self._time_leader
        auto = leader is not None and leader.getViewBox().autoRangeEnabled()[0]
        for plot in self._metric_plots.values():
            plot.reset_history()
            plot.setLimits(
                **_time_limits(history), yMin=None, yMax=None, maxYRange=None
            )
        self._apply_x_range()
        if leader is not None and auto:
            leader.enableAutoRange(axis="x")

    def has_line(self, plot: MetricTimePlot, line: str) -> bool:
        """Whether ``line`` ("max", "min" or "pin") is on in ``plot``."""
        return plot in self._pinned if line == "pin" else plot.tracks_extreme(line)

    def set_line(self, plot: MetricTimePlot, line: str, enabled: bool = True) -> None:
        """Switch one plot's line; switching on again restarts it at the newest value."""
        for key, other in self._metric_plots.items():
            if other is plot:  # a level not yet restored is outdated
                self._saved_levels.get(line, {}).pop(key, None)
        if line != "pin":
            plot.set_extreme_tracking_enabled(line, enabled)
        elif enabled:
            self._pinned.add(plot)
            plot.set_pin_value(plot.get_current_value())
        else:
            self._pinned.discard(plot)
            plot.clear_pin()
        # the button for every plot is on, so it switches off, while any plot has one
        button = self._line_buttons[line]
        with QSignalBlocker(button):
            button.setChecked(any(self.has_line(p, line) for p in self.tracked_plots))

    def _set_lines(self, line: str, enabled: bool) -> None:
        """The button above the plots: ``line`` in every plot."""
        for plot in self.tracked_plots:
            self.set_line(plot, line, enabled)

    def _add_line_actions(self, plot: MetricTimePlot) -> None:
        """Right-click menu entries for the lines and data of only this plot."""
        menu = plot.getViewBox().getMenu(None)
        before = next(iter(menu.actions()), None)
        toggles: list[tuple[str, QAction, QAction]] = []
        for line, name, reset_text in (
            ("pin", "Pin line", "Pin to current value"),
            ("max", "Max line", "Reset max"),
            ("min", "Min line", "Reset min"),
        ):
            toggle = QAction(name, menu)
            toggle.setCheckable(True)
            toggle.triggered.connect(partial(self.set_line, plot, line))
            reset = QAction(reset_text, menu)
            reset.triggered.connect(partial(self._restart_line, plot, line))
            toggles.append((line, toggle, reset))
            menu.insertActions(before, [toggle, reset])
        reset_data = QAction("Reset this plot's data", menu)
        reset_data.triggered.connect(lambda: self.reset_plot(plot))
        menu.insertAction(before, reset_data)
        menu.insertSeparator(before)

        def sync() -> None:
            for line, toggle, reset in toggles:
                toggle.setChecked(self.has_line(plot, line))
                reset.setEnabled(toggle.isChecked())

        menu.aboutToShow.connect(sync)

    def _restart_line(
        self, plot: MetricTimePlot, line: str, _checked: bool = False
    ) -> None:
        self.set_line(plot, line, True)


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
        self._pin_enabled = bool(enabled)
        self._remove(self._pins)

    def set_max_tracking_enabled(self, enabled: bool) -> None:
        self._max_enabled = bool(enabled)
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


#: lines of the metrics plots and the names of their levels in the saved state
_LINE_LEVEL_KEYS = {"max": "max_levels", "min": "min_levels", "pin": "pins"}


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


class _ManualRangeViewBox(pg.ViewBox):
    """ViewBox that keeps a y range typed into its menu (*Y axis → Manual*).

    The signal-based zoom limits would otherwise squeeze it to the data range.
    """

    def __init__(self) -> None:
        super().__init__()
        self.typed_y_range = False  # until y auto range is switched on again
        #: automatic y range changes only when the data needs it (see `_steady_range`)
        self.steady_auto_y = False
        menu = self.menu
        assert menu is not None  # made in __init__ (enableMenu is on by default)
        for field in (menu.ctrl[1].minText, menu.ctrl[1].maxText):
            field.editingFinished.disconnect(menu.yRangeTextChanged)
            field.editingFinished.connect(self._set_typed_y_range)

    def setRange(
        self,
        rect: QRectF | None = None,
        xRange: Sequence[float] | None = None,
        yRange: Sequence[float] | None = None,
        padding: float | None = None,
        update: bool = True,
        disableAutoRange: bool = True,
    ) -> None:
        # pyqtgraph's auto range calls with disableAutoRange=False
        if self.steady_auto_y and not disableAutoRange and yRange is not None:
            yRange = _steady_range(self.viewRange()[1], yRange)
        super().setRange(rect, xRange, yRange, padding, update, disableAutoRange)

    def _set_typed_y_range(self) -> None:
        self.typed_y_range = True
        self.setLimits(yMin=None, yMax=None, maxYRange=None)
        if self.menu is not None:
            self.menu.yRangeTextChanged()


def _plot_columns(count: int, aspect: float) -> int:
    """Columns for ``count`` plots in an area ``aspect`` (width / height) wide.

    Wide time traces get more room than tall plots. Columns of equal length win
    (three plots: one column of three, not two plus one tall plot) unless that is
    more than twice off the ideal number.
    """
    ideal = max(1.0, (count * aspect / 2.2) ** 0.5)
    even = [n for n in range(1, count + 1) if count % n == 0]
    best = min(even, key=lambda n: (abs(np.log(n / ideal)), n))
    if max(best / ideal, ideal / best) <= 2:
        return best
    return min(count, max(1, round(ideal)))


def _column_breaks(keys: Sequence[str], columns: int) -> tuple[int, ...]:
    """Where to start the 2nd, 3rd, ... column: equal lengths, few groups torn apart."""
    group_of = {key: group for group in METRIC_GROUPS for key in group}

    def cost(breaks: tuple[int, ...]) -> tuple[int, int]:
        lengths = [b - a for a, b in pairwise((0, *breaks, len(keys)))]
        torn = sum(group_of[keys[i - 1]] == group_of[keys[i]] for i in breaks)
        return max(lengths) - min(lengths), torn

    return min(combinations(range(1, len(keys)), columns - 1), key=cost)


# a new camera's remembered ROI and exposure are set in this time: no change by the user
_CONDITIONS_SETTLE_S = 1.0
_NEAR_CLIPPING_BRUSH = (255, 59, 48, 50)  # red, as the MAX mark of the power bar
# changes that follow each other faster, as while dragging, count as one
_CHANGE_BURST_S = 0.5


def _change_times(t: np.ndarray, values: np.ndarray) -> np.ndarray:
    """Times between the samples where ``values`` changes; a burst counts once."""
    known = np.isfinite(values)  # gaps have no value
    t, values = t[known], values[known]
    new = np.flatnonzero(np.diff(values)) + 1
    new = new[t[new] >= _CONDITIONS_SETTLE_S]
    if new.size:  # the last change of each burst
        new = new[np.append(np.diff(t[new]) > _CHANGE_BURST_S, True)]
    return (t[new - 1] + t[new]) / 2


def _time_limits(history: float) -> dict[str, float]:
    """Axis limits for ``history`` seconds and the room right of the newest value."""
    gap = _TIME_GAP * history
    return {"xMin": -history, "xMax": gap, "maxXRange": history + gap}


def _line_label(slot: int, color: str | None = None) -> dict[str, object]:
    """Label options of a horizontal line: at the left edge, side by side per slot."""
    options: dict[str, object] = {
        "position": 0.01 + 0.09 * slot,
        "anchors": [(0, 0), (0, 1)],  # the text starts there, below or above the line
    }
    if color is not None:
        options["color"] = color
    return options


def _steady_range(
    current: Sequence[float], wanted: Sequence[float]
) -> tuple[float, float]:
    """A y range that does not follow every small change of ``wanted``.

    Redrawing the axis ticks and grid lines on each small change makes them flicker:
    keep ``current`` while it holds ``wanted`` and is at most twice as tall, else
    take ``wanted`` with a 10 % margin on both sides.
    """
    low, high = float(wanted[0]), float(wanted[1])
    span = high - low
    if not span > 0:
        return low, high
    old_low, old_high = float(current[0]), float(current[1])
    if old_low <= low and high <= old_high and old_high - old_low <= 2 * span:
        return old_low, old_high
    return low - 0.1 * span, high + 0.1 * span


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


class _ClippedTitle(QWidget):
    """Title bar that cuts a long title off at the right instead of shortening it.

    Its size hint doesn't depend on the title: a new title never moves the plots.
    """

    def __init__(self, dock: QDockWidget) -> None:
        super().__init__(dock)
        self._dock = dock
        dock.windowTitleChanged.connect(self.update)

    def sizeHint(self) -> QSize:
        return QSize(0, self.fontMetrics().height() + 4)

    def minimumSizeHint(self) -> QSize:
        return self.sizeHint()

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        painter.setPen(self.palette().color(QPalette.ColorRole.WindowText))
        painter.drawText(
            self.rect().adjusted(4, 0, 0, 0),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            self._dock.windowTitle(),
        )


def _toggle(text: str, tooltip: str) -> QPushButton:
    button = QPushButton(text)
    button.setCheckable(True)
    button.setToolTip(tooltip)
    button.setFixedWidth(44)
    return button
