"""Dock panels: stability measurement and 3-D height map."""

from datetime import datetime

import numpy as np
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg as FigureCanvas
from matplotlib.colors import ListedColormap
from matplotlib.figure import Figure
from PySide6.QtCore import Qt
from PySide6.QtGui import QFont, QPalette
from PySide6.QtWidgets import (
    QApplication,
    QGridLayout,
    QLabel,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

import config
from analysis import stability
from analysis.processing import colormap_lut
from gui.plots import MetricTimePlot
from gui.qt_helpers import Button, FloatSelector


class StabilityPanel(QWidget):
    """Records pointing, power and width for a set time and shows statistics."""

    def __init__(self, metrics_loop, settings):
        super().__init__()
        self.run = metrics_loop.stability
        self.settings = settings
        self._was_running = False
        self.duration_selector = FloatSelector(
            None, start_value=5.0, min_float=0.05, max_float=24 * 60, step=1, decimals=2,
            label="Duration [min]",
        )  # fmt: skip
        self.duration_selector.setObjectName("stability_duration_min")
        self.duration_selector.setToolTip(
            "How long to record (fractions of a minute work too)"
        )
        self.start_button = Button(self._on_start_stop, "Start Stability Run")
        self.start_button.setToolTip(
            "Records max/mean power, fit diameter, fit center and centroid every "
            f"{config.METRICS_COLLECT_PERIOD_S:g} s. At the end the samples and statistics "
            "are saved as CSV in the captures folder."
        )
        self.progress_label = QLabel("")
        self.stats_label = QLabel("Start a run to see statistics.")
        self.stats_label.setFont(QFont("Consolas", 8))
        self.stats_label.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred
        )
        self.stats_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        self.stats_label.setToolTip(
            "std% = standard deviation relative to the mean; p-p = peak to peak; "
            "drift = slope of a straight line fit. Pointing = RMS distance of the fit "
            "center from its mean."
        )
        self.plots = {
            "fit_x_um": MetricTimePlot("Fit center x - mean [µm]", color="#d627cf"),
            "fit_y_um": MetricTimePlot("Fit center y - mean [µm]", color="#17becf"),
            "max": MetricTimePlot("Max power [%]", color="#1f77b4", show_xlabel=True),
        }
        controls = QGridLayout()
        controls.addWidget(self.duration_selector, 0, 0)
        controls.addWidget(self.start_button, 0, 1)
        controls.addWidget(self.progress_label, 1, 0, 1, 2)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.addLayout(controls)
        layout.addWidget(self.stats_label)
        for plot in self.plots.values():
            layout.addWidget(plot, 1)

    def refresh(self) -> None:
        """Called about once a second while the tab is visible."""
        running = self.run.running
        if running:
            remaining = (1 - self.run.progress) * self.run.duration_s
            self.progress_label.setText(
                f"{self.run.progress * 100:.0f} %, {remaining:.0f} s left"
            )
        series = self.run.series()
        if len(series["t"]):
            for key, plot in self.plots.items():
                values = series[key]
                if key != "max" and np.isfinite(values).any():
                    values = values - np.nanmean(values)
                plot.update_plot(series["t"], values)
            self.stats_label.setText(
                stability.statistics_text(stability.statistics(series))
            )
        if self._was_running and not running:
            self._finish(series)
        self._was_running = running

    def _on_start_stop(self):
        if self.run.running:
            self.run.stop()
            return
        if not self.settings.fit_enabled:
            print(
                "[Warning] Fit Gaussian is off: no width and fit center in the stability run"
            )
        self.run.start(self.duration_selector.get() * 60)
        self._was_running = True
        self.start_button.widget.setText("Stop Stability Run")
        for plot in self.plots.values():
            plot.reset_history()

    def _finish(self, series):
        self.start_button.widget.setText("Start Stability Run")
        self.progress_label.setText("finished")
        if not len(series["t"]):
            return
        name = f"stability_{datetime.now():%Y-%m-%d_%H-%M-%S}.csv"
        path = stability.save_csv(
            config.CAPTURES_DIR / name, series, stability.statistics(series)
        )
        print(f"Saved stability data {path} (+ _stats.csv)")


class HeightMapPanel(QWidget):
    """Rotatable 3-D height map of the ROI in the same colors as the image.

    Drag with the left mouse button to rotate, with the right one to zoom. Updates pause
    while you drag. Matplotlib draws it (slower than the 2-D plots), so it refreshes about
    twice a second and uses at most ``MAX_GRID`` x ``MAX_GRID`` points.
    """

    MAX_GRID = 70

    def __init__(self):
        super().__init__()
        self.figure = Figure(figsize=(5, 4), dpi=100)
        self.axes = self.figure.add_subplot(111, projection="3d")
        self.canvas = FigureCanvas(self.figure)
        self.canvas.setToolTip(
            "Left drag: rotate | right drag: zoom | the colors follow the image's color map"
        )
        self.canvas.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        self._dragging = False
        self.canvas.mpl_connect(
            "button_press_event", lambda _e: self._set_dragging(True)
        )
        self.canvas.mpl_connect(
            "button_release_event", lambda _e: self._set_dragging(False)
        )
        self._view = (35, -60)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.canvas)
        self._apply_theme()

    def update_map(self, frame, limits, colormap, to_percent) -> None:
        """``frame``: the ROI (raw values); ``limits``: the image's color map limits."""
        if self._dragging or frame is None or frame.size == 0:
            return
        step = max(1, int(np.ceil(max(frame.shape) / self.MAX_GRID)))
        z = np.asarray(frame[::step, ::step], dtype=np.float64)
        low, high = limits
        colors = ListedColormap(colormap_lut(colormap)[:, 0, :] / 255.0)
        normalized = np.clip((z - low) / max(high - low, 1e-12), 0, 1)
        y, x = np.mgrid[0 : z.shape[0], 0 : z.shape[1]] * step
        ax = self.axes
        self._view = (ax.elev, ax.azim)
        ax.clear()
        ax.plot_surface(
            x, y, to_percent(z), facecolors=colors(normalized), linewidth=0, antialiased=False,
            rstride=1, cstride=1, shade=False,
        )  # fmt: skip
        ax.set_xlabel("x [px]")
        ax.set_ylabel("y [px]")
        ax.set_zlabel("power [%]")
        ax.invert_yaxis()  # image rows go down
        ax.view_init(*self._view)
        self._apply_theme()
        self.canvas.draw_idle()

    def _set_dragging(self, dragging):
        self._dragging = dragging

    def _apply_theme(self):
        palette = QApplication.palette()
        background = palette.color(QPalette.ColorRole.Base).name()
        text = palette.color(QPalette.ColorRole.WindowText).name()
        self.figure.patch.set_facecolor(background)
        ax = self.axes
        ax.set_facecolor(background)
        for axis in (ax.xaxis, ax.yaxis, ax.zaxis):
            axis.label.set_color(text)
            axis.set_tick_params(colors=text)
