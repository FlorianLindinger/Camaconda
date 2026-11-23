"""Live plots with pyqtgraph (fast enough to redraw every frame).

Every plot can be zoomed with the mouse wheel (over an axis: only that axis), dragged, set to
exact limits via the plot menu, and reset with the small "A" button in its corner.
"""

import config
import numpy as np
import pyqtgraph as pg
from analysis.second_moments import D80_TO_GAUSSIAN_DIAMETER
from gui.qt_helpers import Checkbox, DockArea
from PySide6.QtCore import QEvent, Qt, QTimer
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

PLOT_HELP = (
    "Mouse wheel: zoom (over an axis: only that axis) | drag: move | "
    "right-click or double-click: plot menu | the 'A' button: automatic limits"
)
METRIC_PLOT_HELP = (
    "Drag: move | "
    "double-click or right-click: plot menu with exact axis limits | "
    "the 'A' button: automatic limits"
)

SIZE_PLOT_LABELS = {
    "fit_d_short": "Fit minor diameter",
    "fit_d_long": "Fit major diameter",
    "d4s_minor": "D4σ minor width",
    "d4s_major": "D4σ major width",
    "d80": "D80",
}
METRIC_LABELS = {
    "width": "Average fit width",
    "max": "Max power",
    "mean": "Mean power",
    "sum": "Sum power",
    "fit_x": "Fit center X",
    "peak_x": "Peak pixel X",
    "fit_y": "Fit center Y",
    "peak_y": "Peak pixel Y",
    "fit_error": "Gaussian fit error",
    **SIZE_PLOT_LABELS,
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
    "d80": ("#ac4634", "#ff9a87"),
}

pg.setConfigOptions(antialias=False)


class LivePlot(pg.PlotWidget):
    """PlotWidget with theme colors and a menu accessible across the plot."""

    def __init__(self, title="", x_label="", y_label=""):
        super().__init__()
        self._metrics_controls = False
        self.setToolTip(PLOT_HELP)
        item = self.plotItem
        item.showGrid(x=True, y=True, alpha=0.3)
        if title:
            item.setTitle(title, size="9pt")
        if x_label:
            item.setLabel("bottom", x_label)
        if y_label:
            item.setLabel("left", y_label)
        self.scene().sigMouseClicked.connect(self._on_click)
        self.apply_theme()

    def apply_theme(self):
        palette = QApplication.palette()
        text = palette.color(QPalette.ColorRole.WindowText)
        self.setBackground(palette.color(QPalette.ColorRole.Base))
        item = self.plotItem
        for name in ("left", "bottom"):
            axis = item.getAxis(name)
            axis.setPen(pg.mkPen(text))
            axis.setTextPen(pg.mkPen(text))
        item.titleLabel.setAttr("color", text.name())
        if hasattr(self, "_curve_colors"):
            self.curve.setPen(self._metric_pen())

    def _add_metric_curve(self, colors):
        self._curve_colors = colors
        return self.plot([], [], pen=self._metric_pen())

    def _metric_pen(self):
        colors = self._curve_colors
        if isinstance(colors, str):
            return pg.mkPen(colors, width=1.5)
        base = QApplication.palette().color(QPalette.ColorRole.Base)
        return pg.mkPen(colors[int(base.lightness() < 128)], width=2)

    def _on_click(self, event):
        right_click = (
            event.button() == Qt.MouseButton.RightButton and not event.isAccepted()
        )
        double_click = event.button() == Qt.MouseButton.LeftButton and event.double()
        if right_click or double_click:
            event.accept()
            self.getViewBox().raiseContextMenu(event)

    def add_settings_menu(self, menu):
        native_menu = self.getViewBox().getMenu(None)
        native_menu.insertMenu(native_menu.actions()[0], menu)

    def use_metrics_controls(self):
        self._metrics_controls = True
        self.setToolTip(METRIC_PLOT_HELP)

    def wheelEvent(self, event):
        if self._metrics_controls:
            event.accept()
        else:
            super().wheelEvent(event)


class MetricTimePlot(LivePlot):
    """One quantity over time with optional pin line and highest/lowest-value lines."""

    def __init__(self, title, color, show_xlabel=False, *, preserve_gaps=False):
        super().__init__(title, x_label="Time [s]" if show_xlabel else "")
        self._preserve_gaps = preserve_gaps
        if not show_xlabel:
            self.plotItem.getAxis("bottom").setStyle(showValues=False)
        self.setMinimumHeight(90 if show_xlabel else 70)
        self.curve = self._add_metric_curve(color)
        self._pin = pg.InfiniteLine(
            angle=0, pen=pg.mkPen("#808080", width=1.5, style=Qt.PenStyle.DashLine)
        )
        self._extremes = {}
        for kind, position in (("max", 0.9), ("min", 0.1)):
            line = pg.InfiniteLine(
                angle=0,
                label=kind.upper(),
                labelOpts={"position": position},
            )
            line.setZValue(10)
            self._extremes[kind] = {"enabled": False, "value": None, "line": line}
        self.apply_theme()
        self._y = np.empty(0)

    def apply_theme(self):
        super().apply_theme()
        text = QApplication.palette().color(QPalette.ColorRole.WindowText)
        for kind, extreme in getattr(self, "_extremes", {}).items():
            style = Qt.PenStyle.DashLine if kind == "max" else Qt.PenStyle.DotLine
            line = extreme["line"]
            line.setPen(pg.mkPen(text, width=3, style=style))
            line.label.setColor(text)

    def update_plot(self, t, y, xlim=None):
        t = np.asarray(t, dtype=np.float64)
        y = np.asarray(y, dtype=np.float64)
        self._y = y
        if self._preserve_gaps:
            self.curve.setData(t, y, connect="finite")
        else:
            finite = np.isfinite(y)
            self.curve.setData(t[finite], y[finite])
        if xlim is not None:
            self.setXRange(*xlim, padding=0)
        self._update_extremes()

    def get_current_value(self):
        finite = self._y[np.isfinite(self._y)]
        return float(finite[-1]) if finite.size else None

    def has_pin(self):
        return self._pin.scene() is not None

    def set_pin_value(self, value):
        if value is None or not np.isfinite(value):
            return
        self._pin.setValue(value)
        if not self.has_pin():
            self.addItem(self._pin)

    def clear_pin(self):
        if self.has_pin():
            self.removeItem(self._pin)

    def set_extreme_tracking_enabled(self, kind, enabled):
        """kind: "max" or "min" (highest / lowest value since enabling)."""
        extreme = self._extremes[kind]
        extreme["enabled"] = bool(enabled)
        extreme["value"] = None
        if extreme["line"].scene() is not None:
            self.removeItem(extreme["line"])
        self._update_extremes()

    def reset_history(self):
        self.curve.setData([], [])
        self._y = np.empty(0)
        self.clear_pin()
        for kind, extreme in self._extremes.items():
            self.set_extreme_tracking_enabled(kind, extreme["enabled"])

    def _update_extremes(self):
        value = self.get_current_value()
        for kind, extreme in self._extremes.items():
            if not extreme["enabled"] or value is None:
                continue
            old = extreme["value"]
            if old is None or (value > old if kind == "max" else value < old):
                extreme["value"] = value
                extreme["line"].setValue(value)
                if extreme["line"].scene() is None:
                    self.addItem(extreme["line"])


class FitErrorPlot(MetricTimePlot):
    def __init__(self):
        super().__init__("", "#808080", show_xlabel=True)
        self.thresholds = config.FIT_ERROR_THRESHOLDS
        self.samples = self.plot(
            [],
            [],
            pen=None,
            symbol="o",
            symbolSize=6,
            symbolPen=pg.mkPen("#282828", width=1),
        )
        self._brushes = [pg.mkBrush(color) for color in config.FIT_ERROR_COLORS]

    def set_thresholds(self, thresholds):
        self.thresholds = thresholds
        x, y = self.curve.getData()
        if x is not None and y is not None:
            self._color_samples(x, y)

    def update_plot(self, t, y, xlim=None):
        super().update_plot(t, y, xlim)
        x, values = self.curve.getData()
        self._color_samples(x, values)

    def reset_history(self):
        super().reset_history()
        self.samples.setData([], [])

    def _color_samples(self, x, y):
        if x is None or y is None or not len(y):
            self.samples.setData([], [])
            return
        bands = np.searchsorted(self.thresholds, y, side="right")
        self.samples.setData(x, y, symbolBrush=[self._brushes[band] for band in bands])


class MetricsTimePlots(QWidget):
    """ROI power, width, and positions over time with a shared time axis."""

    def __init__(self, history_control=None, on_background_change=None):
        super().__init__()
        self.setObjectName("metrics_plot_layout")
        self._resize_timer = QTimer(self, singleShot=True, interval=120)
        self._resize_timer.timeout.connect(self._resume_plot_painting)
        colors = METRIC_LINE_COLORS
        self.avg_plot = MetricTimePlot("", colors["width"], show_xlabel=True)
        self.max_plot = MetricTimePlot("", colors["max"], show_xlabel=True)
        self.mean_plot = MetricTimePlot("", colors["mean"], show_xlabel=True)
        self.int_plot = MetricTimePlot("", colors["sum"], show_xlabel=True)
        self.position_plots = {
            key: MetricTimePlot("", colors[key], show_xlabel=True, preserve_gaps=True)
            for key in ("fit_x", "fit_y", "peak_x", "peak_y")
        }
        self._metric_plots = dict(zip(("width", "max", "mean", "sum"), self.plots))
        self._metric_plots.update(self.position_plots)
        self.size_plots = {
            key: MetricTimePlot("", colors[key], show_xlabel=True)
            for key in SIZE_PLOT_LABELS
        }
        self._metric_plots.update(self.size_plots)
        self.fit_error_plot = FitErrorPlot()
        self._metric_plots["fit_error"] = self.fit_error_plot
        for plot in self._metric_plots.values():
            plot.use_metrics_controls()
        self._size_plot_unit = None
        self._d80_normalized = False
        self._history_window = None
        self.pin_button = _toggle("📌", "Pin the current metric values")
        self.track_max_button = _toggle(
            "Max", "Track the highest metric values since switching on"
        )
        self.track_min_button = _toggle(
            "Min", "Track the lowest metric values since switching on"
        )
        self.pin_button.toggled.connect(self._on_pin_toggled)
        self.track_max_button.toggled.connect(lambda on: self._track("max", on))
        self.track_min_button.toggled.connect(lambda on: self._track("min", on))
        title = QLabel("Metrics vs Time")
        title.setStyleSheet("font-weight: 700;")
        self.show_x_axis = Checkbox(self.set_x_axis_visible, "Show X axis")
        self.show_x_axis.setObjectName("metrics_show_x_axis")
        self.background_history = Checkbox(on_background_change, "Background history")
        self.background_history.setObjectName("metrics_background_history")
        self.background_history.setToolTip(
            "Keep collecting plot history when Metrics is hidden or Camaconda is minimized."
        )
        header = QHBoxLayout()
        header.addWidget(title, 1)
        header.addWidget(self.show_x_axis)
        header.addWidget(self.background_history)
        if history_control is not None:
            header.addWidget(history_control)
        for button in (self.track_min_button, self.track_max_button, self.pin_button):
            header.addWidget(button)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(2, 2, 2, 2)
        layout.setSpacing(0)
        layout.addLayout(header)
        self.plot_area = DockArea()
        self.plot_docks = {}
        for key, title, plot in (
            ("width", "Avg width [µm]", self.avg_plot),
            ("max", "Max power [%]", self.max_plot),
            ("mean", "Mean power [%]", self.mean_plot),
            ("sum", "Sum power [%·px/1000]", self.int_plot),
            ("x", "Fit center X [px]", self.position_plots["fit_x"]),
            ("y", "Fit center Y [px]", self.position_plots["fit_y"]),
            ("peak_x", "Peak pixel X [px]", self.position_plots["peak_x"]),
            ("peak_y", "Peak pixel Y [px]", self.position_plots["peak_y"]),
            ("fit_error", "Gaussian fit error [%]", self.fit_error_plot),
            *(
                (key, label, self.size_plots[key])
                for key, label in SIZE_PLOT_LABELS.items()
            ),
        ):
            area = (
                Qt.DockWidgetArea.RightDockWidgetArea
                if plot in self.position_plots.values()
                else Qt.DockWidgetArea.LeftDockWidgetArea
            )
            self.plot_docks[plot] = self.plot_area.add_panel(
                f"metric_{key}", title, plot, area
            )
        self._shown_plots = set(self.plot_docks)
        for plot in (*self.size_plots.values(), self.fit_error_plot):
            self.plot_docks[plot].hide()
            self._shown_plots.discard(plot)
        self._empty_label = QLabel("Choose metrics in the sidebar.")
        self._empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.plot_area, 1)
        layout.addWidget(self._empty_label, 1)
        self._sync_visible_plots()
        for plot in self._metric_plots.values():
            axis = plot.getAxis("bottom")
            axis.setStyle(tickTextOffset=1)
            axis.label.document().setDocumentMargin(0)
            plot.installEventFilter(self)
        self.set_x_axis_visible(False)

    def set_x_axis_visible(self, visible):
        for plot in self._metric_plots.values():
            axis = plot.getAxis("bottom")
            axis.setStyle(showValues=visible)
            axis.showLabel(visible)
            axis.setHeight(None if visible else 4)
            plot.setMinimumHeight(85 if visible else 65)

    def eventFilter(self, plot, event):
        if event.type() == QEvent.Type.Resize and plot.isVisible():
            if not self.is_resizing():
                # The docks can still lay out while their graphs wait for the last size.
                for metric in self._metric_plots.values():
                    metric.viewport().setUpdatesEnabled(False)
            self._resize_timer.start()
        return super().eventFilter(plot, event)

    def is_resizing(self):
        return self._resize_timer.isActive()

    def _resume_plot_painting(self):
        for plot in self._metric_plots.values():
            plot.viewport().setUpdatesEnabled(True)

    def get_saved_state(self):
        return self.plot_area.saveState()

    def restore_saved_state(self, state):
        self.plot_area.restoreState(state)
        for plot, dock in self.plot_docks.items():
            if (
                self.plot_area.dockWidgetArea(dock)
                == Qt.DockWidgetArea.NoDockWidgetArea
            ):
                self.plot_area.addDockWidget(
                    Qt.DockWidgetArea.RightDockWidgetArea, dock
                )
            visible = plot in self._shown_plots
            if visible == dock.isHidden():
                dock.setVisible(visible)

    def set_metric_visible(self, key, visible):
        plot = self._metric_plots[key]
        self.plot_docks[plot].setVisible(visible)
        if visible:
            self._shown_plots.add(plot)
        else:
            self._shown_plots.discard(plot)
        self._sync_visible_plots()

    def _sync_visible_plots(self):
        visible = [plot for plot in self.plot_docks if plot in self._shown_plots]
        self._time_leader = next(iter(visible), None)
        for plot in self.plot_docks:
            plot.setXLink(self._time_leader if plot in visible[1:] else None)
        self.plot_area.setVisible(bool(visible))
        self._empty_label.setVisible(not visible)

    @property
    def plots(self):
        return (self.avg_plot, self.max_plot, self.mean_plot, self.int_plot)

    @property
    def tracked_plots(self):
        return self._metric_plots.values()

    def set_history_window(self, seconds_back):
        seconds_back = max(1.0, float(seconds_back))
        if seconds_back == self._history_window:
            return
        self._history_window = seconds_back
        for plot in self._metric_plots.values():
            plot.setLimits(xMin=-seconds_back, xMax=0, maxXRange=seconds_back)
            plot.setXRange(-seconds_back, 0, padding=0)

    def set_d80_normalized(self, enabled):
        if enabled != self._d80_normalized:
            self._d80_normalized = enabled
            plot = self.size_plots["d80"]
            plot.reset_history()
            self._update_d80_title(self._size_plot_unit or "px")

    def _update_d80_title(self, unit):
        title = "D80 (Gaussian 1/e² equivalent)" if self._d80_normalized else "D80"
        self.plot_docks[self.size_plots["d80"]].setWindowTitle(f"{title} [{unit}]")

    def update_plot(self, series, seconds_back=None, pixel_size_um=None):
        """``series``: dict of arrays from ``acquisition.MetricsLoop`` (power in %)."""
        t = series["t"]
        if len(t) == 0:
            return
        t_past = t - t[-1]  # negative values in the past, 0 = now
        keep = np.ones(t.size, dtype=bool)
        if seconds_back is not None:
            self.set_history_window(seconds_back)
        if self._history_window is not None:
            keep = t_past >= -self._history_window
        integrated = series["mean"] * series["pixels"] / 1000.0
        values = (series["width_um"], series["max"], series["mean"], integrated)
        times = t_past[keep]
        for plot, data in zip(self.plots, values):
            plot.update_plot(times, data[keep])
        for key, plot in self.position_plots.items():
            plot.update_plot(times, series[f"{key}_px"][keep])
        unit = "µm" if pixel_size_um is not None else "px"
        if unit != self._size_plot_unit:
            for key, plot in self.size_plots.items():
                self.plot_docks[plot].setWindowTitle(
                    f"{SIZE_PLOT_LABELS[key]} [{unit}]"
                )
                plot.reset_history()
            self._size_plot_unit = unit
            self._update_d80_title(unit)
        for key, plot in self.size_plots.items():
            if plot in self._shown_plots:
                scale = pixel_size_um or 1.0
                if key == "d80" and self._d80_normalized:
                    scale *= D80_TO_GAUSSIAN_DIAMETER
                plot.update_plot(times, series[f"{key}_px"][keep] * scale)
        if self.fit_error_plot in self._shown_plots and "fit_error_percent" in series:
            self.fit_error_plot.update_plot(times, series["fit_error_percent"][keep])
        if self.pin_button.isChecked():
            for plot in self.tracked_plots:
                if not plot.has_pin():
                    plot.set_pin_value(plot.get_current_value())

    def reset_history(self):
        for plot in self._metric_plots.values():
            plot.reset_history()

    def _track(self, kind, enabled):
        for plot in self.tracked_plots:
            plot.set_extreme_tracking_enabled(kind, enabled)

    def _on_pin_toggled(self, enabled):
        for plot in self.tracked_plots:
            if enabled:
                plot.set_pin_value(plot.get_current_value())
            else:
                plot.clear_pin()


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

    def __init__(self):
        super().__init__(x_label="Relative pixel", y_label="Power [%]")
        self.legend = self.addLegend(offset=(5, 5))
        self.curves = [
            self.plot([], [], name=name) for name in ("horizontal", "vertical")
        ]
        self.fit_curves = [self.plot([], []) for _ in range(2)]
        self._fit_legend_visible = False
        self._pins = [pg.InfiniteLine(angle=0) for _ in range(2)]
        self._max_lines = [pg.InfiniteLine(angle=0) for _ in range(2)]
        self._pin_enabled = False
        self._max_enabled = False
        self._max_values: list[float | None] = [None, None]
        self.apply_theme()

    def apply_theme(self):
        super().apply_theme()
        if not hasattr(self, "_max_lines"):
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
        self.legend.update()

    def update_plot(self, x_values, y_values):
        for i, values in enumerate((x_values, y_values)):
            values = np.asarray(values, dtype=np.float64)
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

    def set_fit_curves(self, x_values=None, y_values=None):
        """Dashed profiles of the fitted Gaussian (None hides them)."""
        fit_visible = x_values is not None or y_values is not None
        if fit_visible != self._fit_legend_visible:
            for curve, name in zip(self.fit_curves, ("horizontal fit", "vertical fit")):
                if fit_visible:
                    self.legend.addItem(curve, name)
                else:
                    self.legend.removeItem(curve)
            self._fit_legend_visible = fit_visible
        for curve, values in zip(self.fit_curves, (x_values, y_values)):
            if values is None:
                curve.setData([], [])
            else:
                values = np.asarray(values, dtype=np.float64)
                curve.setData(_centered(values), values)

    def set_pin_lines_enabled(self, enabled):
        self._pin_enabled = bool(enabled)
        self._remove(self._pins)

    def set_max_tracking_enabled(self, enabled):
        self._max_enabled = bool(enabled)
        self._max_values: list[float | None] = [None, None]
        self._remove(self._max_lines)

    def reset_history(self):
        for curve in self.curves:
            curve.setData([], [])
        self.set_fit_curves()
        self.set_pin_lines_enabled(self._pin_enabled)
        self.set_max_tracking_enabled(self._max_enabled)

    def _remove(self, lines):
        for line in lines:
            if line.scene() is not None:
                self.removeItem(line)


# --- Private helpers ---


def _centered(values):
    return np.arange(values.size) - values.size // 2


def _toggle(text, tooltip):
    button = QPushButton(text)
    button.setCheckable(True)
    button.setToolTip(tooltip)
    button.setFixedWidth(44)
    return button
