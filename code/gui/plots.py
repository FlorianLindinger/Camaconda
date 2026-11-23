"""Live plots with pyqtgraph (fast enough to redraw every frame).

Every plot can be zoomed with the mouse wheel (over an axis: only that axis), dragged, set to
exact limits via right click -> "Y axis", and reset with a double click or the small "A"
button in its corner.
"""

import numpy as np
import pyqtgraph as pg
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
        for kind, style in (
            ("max", Qt.PenStyle.DashLine),
            ("min", Qt.PenStyle.DotLine),
        ):
            line = pg.InfiniteLine(angle=0, pen=pg.mkPen(color, width=1.2, style=style))
            self._extremes[kind] = {"enabled": False, "value": None, "line": line}
        self._y = np.empty(0)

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


class MetricsTimePlots(QWidget):
    """Width and power of the ROI over time: four plots with a shared time axis."""

    def __init__(self):
        super().__init__()
        self.avg_plot = MetricTimePlot("Avg width [µm]", "#d627cf")
        self.max_plot = MetricTimePlot("Max power [%]", "#1f77b4")
        self.mean_plot = MetricTimePlot("Mean power [%]", "#ff7f0e")
        self.int_plot = MetricTimePlot("Sum power [%·px/1000]", "#2ca02c", True)
        for plot in self.plots[1:]:
            plot.setXLink(self.avg_plot)
        self.pin_button = _toggle("📌", "Pin the current values as reference lines")
        self.track_max_button = _toggle(
            "Max", "Show the highest value since switching on"
        )
        self.track_min_button = _toggle(
            "Min", "Show the lowest value since switching on"
        )
        self.pin_button.toggled.connect(self._on_pin_toggled)
        self.track_max_button.toggled.connect(lambda on: self._track("max", on))
        self.track_min_button.toggled.connect(lambda on: self._track("min", on))
        title = QLabel("Metrics vs Time")
        title.setStyleSheet("font-weight: 700;")
        header = QHBoxLayout()
        header.addWidget(title, 1)
        for button in (self.track_min_button, self.track_max_button, self.pin_button):
            header.addWidget(button)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(2, 2, 2, 2)
        layout.setSpacing(0)
        layout.addLayout(header)
        for plot in self.plots:
            layout.addWidget(plot, 1)

    @property
    def plots(self):
        return (self.avg_plot, self.max_plot, self.mean_plot, self.int_plot)

    def update_plot(self, series, seconds_back=None):
        """``series``: dict of arrays from ``acquisition.MetricsLoop`` (power in %)."""
        t = series["t"]
        if len(t) == 0:
            return
        t_past = t - t[-1]  # negative values in the past, 0 = now
        keep = np.ones(t.size, dtype=bool)
        xlim = None
        if seconds_back is not None:
            seconds_back = max(1.0, float(seconds_back))
            keep = t_past >= -seconds_back
            xlim = (-seconds_back, 0.0)
        integrated = series["mean"] * series["pixels"] / 1000.0
        values = (series["width_um"], series["max"], series["mean"], integrated)
        for plot, data in zip(self.plots, values):
            plot.update_plot(t_past[keep], data[keep], xlim=xlim)
        if self.pin_button.isChecked():
            for plot in self.plots:
                if not plot.has_pin():
                    plot.set_pin_value(plot.get_current_value())

    def reset_history(self):
        for plot in self.plots:
            plot.reset_history()

    def _track(self, kind, enabled):
        for plot in self.plots:
            plot.set_extreme_tracking_enabled(kind, enabled)

    def _on_pin_toggled(self, enabled):
        for plot in self.plots:
            if enabled:
                plot.set_pin_value(plot.get_current_value())
            else:
                plot.clear_pin()


class ProfilePlot(LivePlot):
    """Mean or max intensity along x and y (centered at 0), with optional fit profiles."""

    def __init__(self):
        super().__init__(x_label="relative pixel", y_label="power [%]")
        self.addLegend(offset=(5, 5))
        colors = ("#1f77b4", "#ff7f0e")
        dash, dot = Qt.PenStyle.DashLine, Qt.PenStyle.DotLine
        self.curves = [
            self.plot([], [], pen=pg.mkPen(c, width=1.5), name=n)
            for c, n in zip(colors, ("horizontal", "vertical"))
        ]
        self.fit_curves = [
            self.plot([], [], pen=pg.mkPen(c, style=dash)) for c in colors
        ]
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
        for curve in self.curves + self.fit_curves:
            curve.setData([], [])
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
