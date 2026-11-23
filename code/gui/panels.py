"""Analysis panels: stability measurement and 3-D height map."""

from datetime import datetime

import numpy as np
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg as FigureCanvas
from matplotlib.colors import ListedColormap
from matplotlib.figure import Figure
from mpl_toolkits.mplot3d.art3d import Poly3DCollection
from PySide6.QtCore import QEvent, Qt, QTimer, Signal
from PySide6.QtGui import QFont, QPalette
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QToolButton,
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

    activity_changed = Signal(bool)

    def __init__(self, metrics_loop):
        super().__init__()
        self.run = metrics_loop.stability
        self._was_running = False
        self._refresh_timer = QTimer(self, interval=500)
        self._refresh_timer.timeout.connect(self.refresh)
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
            "are saved as CSV in captures/stability."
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
        """Refresh progress and finish the run even when no camera frames arrive."""
        if self.run.running and self.run.progress >= 1:
            self.run.stop()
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
            self._was_running = False
            self._refresh_timer.stop()
            try:
                self._finish(series)
            finally:
                self.activity_changed.emit(False)

    def stop(self):
        if self._was_running:
            self.run.stop()
            self.refresh()

    def _on_start_stop(self):
        if self._was_running:
            self.stop()
            return
        self.run.start(self.duration_selector.get() * 60)
        self._was_running = True
        self.activity_changed.emit(True)
        self._refresh_timer.start()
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
            config.CAPTURES_DIR / "stability" / name,
            series,
            stability.statistics(series),
        )
        print(f"Saved stability data {path} (+ _stats.csv)")


class HeightMapPanel(QWidget):
    """Rotatable 3-D height map of the ROI in the same colors as the image.

    Drag with the left mouse button to rotate, with the right one to zoom. Updates pause
    while you drag. The refresh interval is limited by ``config.HEIGHT_MAP_REFRESH_S``,
    and the surface uses at most ``MAX_GRID`` x ``MAX_GRID`` points.
    """

    MAX_GRID = 70

    def __init__(self):
        super().__init__()
        self.setObjectName("height_map_limits")
        self.figure = Figure(figsize=(5, 4), dpi=100)
        self.axes = self.figure.add_subplot(111, projection="3d")
        self.axes.set_xlabel("X [px]")
        self.axes.set_ylabel("Y [px]")
        self.axes.set_zlabel("Power [%]")
        self.axes.invert_yaxis()  # image rows go down
        self._surface = Poly3DCollection([], linewidths=0, antialiased=False)
        self.axes.add_collection(self._surface, autolim=False)
        self._mesh_key = None
        self._vertices = np.empty((0, 4, 3), dtype=np.float64)
        self._face_colors = None
        self._fixed_height_limits: list[float | None] = [None, None]
        self._auto_height_limits = self.axes.get_zlim()
        self._color_palette = config.DEFAULT_COLORMAP
        self._colors = ListedColormap(colormap_lut(self._color_palette)[:, 0] / 255.0)
        self.canvas = FigureCanvas(self.figure)
        self.canvas.setToolTip(
            "Left drag: rotate | right drag: zoom | right-click or double-click: plot settings"
        )
        self.canvas.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        self._dragging = False
        self._plot_popup = None
        self._right_click_origin = None
        self.canvas.installEventFilter(self)
        self.canvas.mpl_connect(
            "button_press_event", lambda _e: self._set_dragging(True)
        )
        self.canvas.mpl_connect(
            "button_release_event", lambda _e: self._set_dragging(False)
        )
        self.view_buttons = {}
        views = QHBoxLayout()
        for name, elev, azim, direction in (
            ("Front", 0, -90, "Look from negative y at the x–power plane"),
            ("Back", 0, 90, "Look from positive y at the x–power plane"),
            ("Left", 0, 180, "Look from negative x at the y–power plane"),
            ("Right", 0, 0, "Look from positive x at the y–power plane"),
            ("Top", 90, -90, "Look straight down at the x–y image plane"),
        ):
            button = QToolButton()
            button.setText(name)
            button.setToolTip(direction)
            button.clicked.connect(
                lambda _checked=False, elev=elev, azim=azim: self._set_view(elev, azim)
            )
            views.addWidget(button)
            self.view_buttons[name] = button
        views.addStretch()
        limits = QHBoxLayout()
        self.height_locks = []
        self.height_fields = []
        for index, name in enumerate(("min", "max")):
            lock = QCheckBox(f"Fix {name} [%]")
            lock.setToolTip(
                f"Keep the current height {name}; then edit its value if needed."
            )
            lock.toggled.connect(
                lambda fixed, index=index: self._toggle_height_limit(index, fixed)
            )
            field = FloatSelector(
                lambda value, index=index: self._edit_height_limit(index, value),
                start_value=self._auto_height_limits[index],
                min_float=-1e6,
                max_float=1e6,
            )
            field.widget.setAccessibleName(f"Height {name} [%]")
            field.setToolTip(
                "Enter a height in percent. The minimum must be below the maximum."
            )
            field.setEnabled(False)
            self.height_locks.append(lock)
            self.height_fields.append(field)
            limits.addWidget(lock)
            limits.addWidget(field)
        limits.addStretch()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(views)
        layout.addLayout(limits)
        layout.addWidget(self.canvas)
        self.apply_theme()

    def set_plot_popup(self, menu):
        self._plot_popup = menu

    def eventFilter(self, watched, event):
        if watched is self.canvas and self._plot_popup is not None:
            kind = event.type()
            if (
                kind == QEvent.Type.MouseButtonPress
                and event.button() == Qt.MouseButton.RightButton
            ):
                self._right_click_origin = event.position()
            elif kind == QEvent.Type.MouseMove and self._right_click_origin is not None:
                if (
                    event.position() - self._right_click_origin
                ).manhattanLength() >= QApplication.startDragDistance():
                    self._right_click_origin = None
            elif (
                kind == QEvent.Type.MouseButtonRelease
                and event.button() == Qt.MouseButton.RightButton
            ):
                origin, self._right_click_origin = self._right_click_origin, None
                if (
                    origin is not None
                    and (event.position() - origin).manhattanLength()
                    < QApplication.startDragDistance()
                ):
                    point = event.globalPosition().toPoint()
                    QTimer.singleShot(0, lambda: self._plot_popup.popup(point))
            elif (
                kind == QEvent.Type.MouseButtonDblClick
                and event.button() == Qt.MouseButton.LeftButton
            ):
                self._plot_popup.popup(event.globalPosition().toPoint())
                return True
        return super().eventFilter(watched, event)

    def update_map(self, frame, limits, colormap, to_percent) -> None:
        """``frame``: the ROI (raw values); ``limits``: the image's color map limits."""
        if self._dragging or frame is None or frame.size == 0:
            return
        step = max(1, int(np.ceil(max(frame.shape) / self.MAX_GRID)))
        z = np.asarray(frame[::step, ::step], dtype=np.float64)
        heights = to_percent(z)
        rows, columns = z.shape
        key = (rows, columns, step)
        if key != self._mesh_key:
            y, x = np.mgrid[: rows - 1, : columns - 1] * step
            self._vertices = np.empty((x.size, 4, 3), dtype=np.float64)
            self._vertices[:, :, 0] = x.reshape(-1, 1) + (0, step, step, 0)
            self._vertices[:, :, 1] = y.reshape(-1, 1) + (0, 0, step, step)
            self._mesh_key = key
            self.axes.set_autoscale_on(True)

        # Per face: upper-left, upper-right, lower-right, lower-left.
        self._vertices[:, :, 2] = np.stack(
            (heights[:-1, :-1], heights[:-1, 1:], heights[1:, 1:], heights[1:, :-1]),
            axis=-1,
        ).reshape(-1, 4)
        if colormap != self._color_palette:
            self._colors = ListedColormap(colormap_lut(colormap)[:, 0] / 255.0)
            self._color_palette = colormap
        low, high = limits
        face_values = z[:-1, :-1].ravel()
        normalized = np.clip((face_values - low) / max(high - low, 1e-12), 0, 1)
        self._face_colors = self._colors(normalized)

        finite = heights[np.isfinite(heights)]
        z_bounds = [finite.min(), finite.max()] if finite.size else [0.0, 0.0]
        self.axes.auto_scale_xyz(
            [0, (columns - 1) * step], [0, (rows - 1) * step], z_bounds
        )
        self._auto_height_limits = self.axes.get_zlim()
        self._apply_height_limits()

    def get_saved_state(self):
        return self._fixed_height_limits.copy()

    def restore_saved_state(self, limits):
        low, high = limits
        if low is not None and high is not None and low >= high:
            return
        self._fixed_height_limits[:] = (low, high)
        for index, lock in enumerate(self.height_locks):
            fixed = self._fixed_height_limits[index] is not None
            lock.blockSignals(True)
            lock.setChecked(fixed)
            lock.blockSignals(False)
            self.height_fields[index].setEnabled(fixed)
        self._apply_height_limits()

    def _toggle_height_limit(self, index, fixed):
        self._fixed_height_limits[index] = (
            self.axes.get_zlim()[index] if fixed else None
        )
        self.height_fields[index].setEnabled(fixed)
        self._apply_height_limits()

    def _edit_height_limit(self, index, value):
        other = self._fixed_height_limits[1 - index]
        if other is None or (value < other if index == 0 else value > other):
            self._fixed_height_limits[index] = value
        self._apply_height_limits()

    def _apply_height_limits(self):
        auto_low, auto_high = self._auto_height_limits
        fixed_low, fixed_high = self._fixed_height_limits
        low = auto_low if fixed_low is None else fixed_low
        high = auto_high if fixed_high is None else fixed_high
        if low >= high:
            span = auto_high - auto_low
            if fixed_low is None:
                low = high - span
            else:
                high = low + span
        if self.axes.get_zlim() != (low, high):
            self.axes.set_zlim(low, high, auto=True)
        for field, value in zip(self.height_fields, (low, high)):
            shown = round(value, 2)
            if field.get() != shown:
                field.set(shown)
        if self._face_colors is not None:
            heights = self._vertices[:, :, 2]
            valid = np.isfinite(heights).all(axis=1)
            if fixed_low is not None:
                valid &= (heights >= low).all(axis=1)
            if fixed_high is not None:
                valid &= (heights <= high).all(axis=1)
            self._surface.set_verts(
                self._vertices if valid.all() else self._vertices[valid]
            )
            self._surface.set_facecolor(
                self._face_colors if valid.all() else self._face_colors[valid]
            )
        self.canvas.draw_idle()

    def _set_view(self, elev, azim):
        self.axes.view_init(elev, azim)
        self._update_axis_visibility()
        self.canvas.draw_idle()

    def _update_axis_visibility(self):
        ax = self.axes
        elev, azim = np.deg2rad((ax.elev, ax.azim))
        level = np.isclose(np.sin(elev), 0)
        collapsed = (
            level and np.isclose(np.sin(azim), 0),
            level and np.isclose(np.cos(azim), 0),
            np.isclose(np.cos(elev), 0),
        )
        for axis, edge_on in zip((ax.xaxis, ax.yaxis, ax.zaxis), collapsed):
            visible = self._dragging or not edge_on
            axis.set_visible(visible)
            axis.label.set_visible(visible)
            axis.get_offset_text().set_visible(visible)
            axis.set_tick_params(which="both", bottom=visible, labelbottom=visible)

    def _set_dragging(self, dragging):
        self._dragging = dragging
        self._update_axis_visibility()
        self.canvas.draw_idle()

    def apply_theme(self):
        palette = QApplication.palette()
        background = palette.color(QPalette.ColorRole.Base).name()
        text = palette.color(QPalette.ColorRole.WindowText).name()
        self.figure.patch.set_facecolor(background)
        ax = self.axes
        ax.set_facecolor(background)
        for axis in (ax.xaxis, ax.yaxis, ax.zaxis):
            axis.label.set_color(text)
            axis.set_tick_params(colors=text)
        self.canvas.draw_idle()
