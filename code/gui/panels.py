"""Side panel tabs: stability measurement and M² measurement."""

import time
from datetime import datetime

import numpy as np
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg as FigureCanvas
from matplotlib.figure import Figure
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QGridLayout,
    QLabel,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

import config
from analysis import stability
from analysis.m2 import fit_caustic, iso_check
from analysis.processing import FitSummary
from gui.plots import MetricTimePlot
from gui.qt_helpers import (
    Button,
    Dropdown,
    FloatSelector,
    IntSelector,
    apply_matplotlib_palette_theme,
)
from stages import stage_types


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


class M2Panel(QWidget):
    """M² measurement: steps a stage along the beam, records diameters, fits the caustic."""

    def __init__(self, shared, settings, enable_fit):
        super().__init__()
        self.shared = shared
        self.settings = settings
        self.enable_fit = enable_fit
        self.stage = None
        self.points = []  # (z_mm, d_short_um, d_long_um)
        self._plan = []
        self._state = "idle"
        self._state_time = 0.0
        self._collected = []
        self._last_fit_time = float("-inf")
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)

        self.stage_dropdown = Dropdown(
            [cls.name for cls in stage_types()], lambda _v: None
        )
        self.stage_dropdown.setObjectName("m2_stage")
        self.stage_dropdown.setToolTip("Stage that moves the camera along the beam")
        self.wavelength = FloatSelector(None, 1064.0, 100.0, 20000.0, 1, 1, "λ [nm]")
        self.wavelength.setObjectName("m2_wavelength_nm")
        self.start_mm = FloatSelector(None, -150.0, -1e4, 1e4, 1, 2, "From [mm]")
        self.start_mm.setObjectName("m2_from_mm")
        self.stop_mm = FloatSelector(None, 190.0, -1e4, 1e4, 1, 2, "To [mm]")
        self.stop_mm.setObjectName("m2_to_mm")
        self.steps = IntSelector(None, 15, 3, 500, label="Points")
        self.steps.setObjectName("m2_points")
        self.settle = FloatSelector(None, 0.5, 0.0, 60.0, 0.1, 1, "Settle [s]")
        self.settle.setObjectName("m2_settle_s")
        self.fits_per_point = IntSelector(None, 5, 1, 100, label="Fits/point")
        self.fits_per_point.setObjectName("m2_fits_per_point")
        self.position = FloatSelector(None, 0.0, -1e4, 1e4, 1, 2, "Now at [mm]")
        self.position.setToolTip(
            "Manual stage: type where the stage is, then 'Add Point'"
        )
        self.start_button = Button(self._on_start_stop, "Start Scan")
        self.start_button.setToolTip(
            "Moves through the positions, waits 'Settle', averages 'Fits/point' fits "
            "(Fit Gaussian is switched on) and fits the caustic (ISO 11146)"
        )
        self.add_button = Button(self._on_add_point, "Add Point")
        self.add_button.setToolTip(
            "Record the beam diameters at 'Now at' (manual stage)"
        )
        self.clear_button = Button(self._on_clear, "Clear")
        self.result_label = QLabel("No points yet.")
        self.result_label.setWordWrap(True)
        self.result_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        self.figure = Figure(figsize=(5, 3), dpi=100)
        self.axes = self.figure.add_subplot(111)
        self.canvas = FigureCanvas(self.figure)
        self.canvas.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        self.canvas.fig = self.figure  # for the theme helper
        self._draw_plot()

        grid = QGridLayout()
        for i, widget in enumerate(
            (self.wavelength, self.start_mm, self.stop_mm, self.steps, self.settle,
             self.fits_per_point)
        ):  # fmt: skip
            grid.addWidget(widget, i // 2, i % 2)
        for i, widget in enumerate(
            (self.start_button, self.clear_button, self.position, self.add_button)
        ):
            grid.addWidget(widget, 3 + i // 2, i % 2)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.addWidget(self.stage_dropdown)
        layout.addLayout(grid)
        layout.addWidget(self.result_label)
        layout.addWidget(self.canvas, 1)

    # --- actions ---

    def _on_start_stop(self):
        if self._state != "idle":
            self._stop("Scan stopped")
            return
        stage_cls = next(
            c for c in stage_types() if c.name == self.stage_dropdown.get()
        )
        if not stage_cls.motorized:
            print(
                "[Problem] The manual stage can't scan: use 'Add Point' at each position"
            )
            return
        try:
            self.stage = stage_cls()
            self.stage.connect()
        except Exception as e:  # noqa: BLE001
            print(f"[Problem] Can't connect to the stage: {e}")
            return
        self.enable_fit()
        self.points = []
        self._plan = list(
            np.linspace(self.start_mm.get(), self.stop_mm.get(), self.steps.get())
        )
        self.start_button.widget.setText("Stop Scan")
        self._next_position()
        self._timer.start(50)

    def _on_add_point(self):
        if self._state != "idle":
            return
        self.enable_fit()
        self._plan = []
        self._begin_collecting()
        self._timer.start(50)

    def _on_clear(self):
        self.points = []
        self._draw_plot()
        self.result_label.setText("No points yet.")

    # --- state machine (runs in the GUI thread, never blocks) ---

    def _next_position(self):
        if not self._plan:
            self._stop("Scan finished")
            return
        target = self._plan.pop(0)
        self.stage.move_to(target)
        self._set_state("moving")

    def _set_state(self, state):
        self._state = state
        self._state_time = time.perf_counter()

    def _begin_collecting(self):
        self._collected = []
        self._last_fit_time = self.shared.fit_result_time.get()
        self._set_state("collecting")

    def _tick(self):
        if self._state == "moving" and not self.stage.is_moving():
            self._set_state("settling")
        elif self._state == "settling" and (
            time.perf_counter() - self._state_time >= self.settle.get()
        ):
            self._begin_collecting()
        elif self._state == "collecting":
            fit_time = self.shared.fit_result_time.get()
            fit = self.shared.fit_result.get()
            if fit is not None and fit_time > self._last_fit_time:
                self._last_fit_time = fit_time
                summary = FitSummary.from_fit(fit, self.settings.pixel_size_um)
                self._collected.append((summary.d_short_um, summary.d_long_um))
            if len(self._collected) >= self.fits_per_point.get():
                z = (
                    self.stage.position_mm()
                    if self.stage is not None
                    else self.position.get()
                )
                d_short, d_long = np.mean(self._collected, axis=0)
                self.points.append((float(z), float(d_short), float(d_long)))
                self._update_result()
                if self.stage is not None and self.stage.motorized:
                    self._next_position()
                else:
                    self._state = "idle"
                    self._timer.stop()

    def _stop(self, message):
        self._timer.stop()
        self._state = "idle"
        self._plan = []
        if self.stage is not None:
            self.stage.close()
        self.stage = None
        self.start_button.widget.setText("Start Scan")
        self._update_result()
        print(message)

    # --- results ---

    def _update_result(self):
        if not self.points:
            return
        z, d_short, d_long = (np.asarray(v) for v in zip(*self.points))
        lines = [f"{len(z)} points"]
        fits = {}
        for label, d in (("short axis", d_short), ("long axis", d_long)):
            fit = fit_caustic(z, d, self.wavelength.get())
            fits[label] = fit
            if fit is None:
                lines.append(f"{label}: no focus in the data yet")
                continue
            hint = iso_check(z, fit)
            lines.append(
                f"{label}: M² = {fit.m2:.2f}, waist {fit.waist_diameter_um:.0f} µm at "
                f"{fit.waist_position_mm:.1f} mm, zR = {fit.rayleigh_length_mm:.1f} mm, "
                f"Θ = {fit.divergence_mrad:.2f} mrad" + (f"  ({hint})" if hint else "")
            )
        self.result_label.setText("\n".join(lines))
        self._draw_plot(z, d_short, d_long, fits)

    def _draw_plot(self, z=None, d_short=None, d_long=None, fits=None):
        ax = self.axes
        ax.clear()
        ax.set_xlabel("Position [mm]")
        ax.set_ylabel("1/e² diameter [µm]")
        if z is not None:
            ax.plot(z, d_short, "o", color="#1f77b4", label="short axis")
            ax.plot(z, d_long, "s", color="#ff7f0e", label="long axis")
            zz = np.linspace(z.min(), z.max(), 200)
            for (label, fit), color in zip(
                (fits or {}).items(), ("#1f77b4", "#ff7f0e")
            ):
                if fit is not None:
                    ax.plot(zz, fit.diameter_um(zz), "-", color=color, alpha=0.7)
            ax.legend(loc="best")
        self.figure.tight_layout()
        apply_matplotlib_palette_theme(self.canvas, axes_list=(ax,))
        self.canvas.draw_idle()
