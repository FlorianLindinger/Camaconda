"""Live plots with pyqtgraph (fast enough to redraw every frame).

Every plot can be zoomed with the mouse wheel (over an axis: only that axis), dragged, set to
exact limits via right click -> "Y axis", and reset with a double click or the small "A"
button in its corner.
"""

import numpy as np
import pyqtgraph as pg
from analysis.second_moments import D80_TO_GAUSSIAN_DIAMETER
from gui.qt_helpers import DockArea
from PySide6.QtCore import Qt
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
    "Mouse wheel: zoom (over an axis: only that axis) | drag: move | right click: menu "
    "with exact axis limits | double click or the 'A' button: automatic limits"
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

pg.setConfigOptions(antialias=False)


class LivePlot(pg.PlotWidget):
    """PlotWidget with theme colors, a help tooltip and double click = automatic limits."""

    def __init__(self, title="", x_label="", y_label=""):
        super().__init__()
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

    def _on_click(self, event):
        if event.double():
            self.plotItem.enableAutoRange()


class MetricTimePlot(LivePlot):
    """One quantity over time with optional pin line and highest/lowest-value lines."""

    def __init__(self, title, color, show_xlabel=False):
        super().__init__(title, x_label="time [s]" if show_xlabel else "")
        if not show_xlabel:
            self.plotItem.getAxis("bottom").setStyle(showValues=False)
        self.setMinimumHeight(90 if show_xlabel else 70)
        self.curve = self.plot([], [], pen=pg.mkPen(color, width=1.5))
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


class PositionTimePlot(LivePlot):
    """One position coordinate over time, with gaps for missing samples."""

    def __init__(self, color):
        super().__init__(x_label="time [s]")
        self.curve = self.plot([], [], pen=pg.mkPen(color, width=1.5))

    def update_plot(self, t, values):
        self.curve.setData(t, values, connect="finite")

    def reset_history(self):
        self.update_plot([], [])


class MetricsTimePlots(QWidget):
    """ROI power, width, and positions over time with a shared time axis."""

    def __init__(self, history_control=None):
        super().__init__()
        self.setObjectName("metrics_plot_layout")
        self.avg_plot = MetricTimePlot("", "#d627cf", show_xlabel=True)
        self.max_plot = MetricTimePlot("", "#1f77b4", show_xlabel=True)
        self.mean_plot = MetricTimePlot("", "#ff7f0e", show_xlabel=True)
        self.int_plot = MetricTimePlot("", "#2ca02c", show_xlabel=True)
        self.position_plots = {
            "fit_x": PositionTimePlot("#1f77b4"),
            "fit_y": PositionTimePlot("#1f77b4"),
            "peak_x": PositionTimePlot("#ff7f0e"),
            "peak_y": PositionTimePlot("#ff7f0e"),
        }
        self._metric_plots = dict(zip(("width", "max", "mean", "sum"), self.plots))
        self._metric_plots.update(self.position_plots)
        self.size_plots = {
            key: MetricTimePlot("", "#d627cf", show_xlabel=True)
            for key in SIZE_PLOT_LABELS
        }
        self._metric_plots.update(self.size_plots)
        self.fit_error_plot = MetricTimePlot("", "#9467bd", show_xlabel=True)
        self._metric_plots["fit_error"] = self.fit_error_plot
        self._size_plot_unit = None
        self._d80_normalized = False
        self._history_window = None
        self.pin_button = _toggle("📌", "Pin the current width and power values")
        self.track_max_button = _toggle(
            "Max", "Track the highest width and power values since switching on"
        )
        self.track_min_button = _toggle(
            "Min", "Track the lowest width and power values since switching on"
        )
        self.pin_button.toggled.connect(self._on_pin_toggled)
        self.track_max_button.toggled.connect(lambda on: self._track("max", on))
        self.track_min_button.toggled.connect(lambda on: self._track("min", on))
        title = QLabel("Metrics vs Time")
        title.setStyleSheet("font-weight: 700;")
        header = QHBoxLayout()
        header.addWidget(title, 1)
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
        return (*self.plots, *self.size_plots.values(), self.fit_error_plot)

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
        if self.fit_error_plot in self._shown_plots:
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

    def __init__(self):
        super().__init__(x_label="relative pixel", y_label="power [%]")
        self.legend = self.addLegend(offset=(5, 5))
        colors = ("#1f77b4", "#ff7f0e")
        dash, dot = Qt.PenStyle.DashLine, Qt.PenStyle.DotLine
        self.curves = [
            self.plot([], [], pen=pg.mkPen(c, width=1.5), name=n)
            for c, n in zip(colors, ("horizontal", "vertical"))
        ]
        self.fit_curves = [
            self.plot([], [], pen=pg.mkPen(c, style=dash)) for c in colors
        ]
        self._fit_legend_visible = False
        self._pins = [
            pg.InfiniteLine(angle=0, pen=pg.mkPen(c, style=dash)) for c in colors
        ]
        self._max_lines = [
            pg.InfiniteLine(angle=0, pen=pg.mkPen(c, style=dot)) for c in colors
        ]
        self._pin_enabled = False
        self._max_enabled = False
        self._max_values: list[float | None] = [None, None]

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
