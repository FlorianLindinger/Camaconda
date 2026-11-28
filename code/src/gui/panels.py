"""Analysis panels: stability measurement, M² caustic and 3-D height map (OpenGL)."""

import time
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path

import config
import numpy as np
import pyqtgraph as pg
from matplotlib.ticker import MaxNLocator
from PySide6.QtCore import QEvent, QRectF, Qt, QTimer, Signal, Slot
from PySide6.QtGui import QColor, QFont, QMatrix4x4, QPainter, QPalette, QVector3D
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMenu,
    QMessageBox,
    QSizePolicy,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QToolButton,
    QVBoxLayout,
    QWidget,
)
from scipy.ndimage import map_coordinates
from src.analysis import m2, stability
from src.analysis.processing import colormap_lut
from src.analysis.second_moments import second_moment_widths
from src.gui.plots import LivePlot, MetricTimePlot
from src.gui.qt_helpers import Button, Checkbox, FloatSelector, IntSelector

try:  # the 3D height map draws with OpenGL; the rest works without it
    import OpenGL

    # PyOpenGL checks every GL call for errors by default, which costs about a third
    # of the frame time; pyqtgraph's calls are known-good.
    OpenGL.ERROR_CHECKING = False
    import pyqtgraph.opengl as gl
    from OpenGL import GL
    from pyqtgraph.opengl.GLGraphicsItem import GLOptions

    # translucent, but drawn over everything: lines below the surface stay visible
    _ALWAYS_ON_TOP = {**GLOptions["translucent"], GL.GL_DEPTH_TEST: False}
except ImportError:
    gl = None
    _ALWAYS_ON_TOP = {}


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
            "fit_x_um": MetricTimePlot(
                "Horizontal fit center − mean [µm]", color="#d627cf"
            ),
            "fit_y_um": MetricTimePlot(
                "Vertical fit center − mean [µm]", color="#17becf"
            ),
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

    Drawn on the graphics card with ``pyqtgraph.opengl`` (needs PyOpenGL; without it the
    panel says so). Left drag rotates, right drag or the wheel zooms, middle drag (or
    Ctrl+left drag) moves. Updates pause while you drag. ``rate_selector`` limits the
    redraw rate, and the surface uses at most ``MAX_GRID`` x ``MAX_GRID`` points.
    """

    install_requested = Signal()

    MAX_GRID = 70
    BOX_HEIGHT = 0.75  # z axis length relative to the longer image side
    DEFAULT_VIEW = (30.0, -60.0)  # elevation, azimuth [°]

    def __init__(self, on_fit_change=None):
        super().__init__()
        self.setObjectName("height_map_limits")
        self._dragging = False
        self._plot_popup = None
        self._right_click_origin = None
        self._shape: tuple[int, int] | None = None
        self._columns = np.arange(2)
        self._rows = np.arange(2)
        self._heights: np.ndarray | None = None  # percent, rows x columns
        self._colors: np.ndarray | None = None  # RGBA per grid point
        self._fixed_height_limits: list[float | None] = [None, None]
        self._auto_height_limits = (0.0, 1.0)
        self.height_limits = (0.0, 1.0)
        self._palette_name = ""
        self._lut = np.zeros((256, 3))
        self._fit_segments = np.empty((0, 2, 3))  # image pixels, percent
        self._fit_above = np.empty(0, dtype=bool)
        self._axes_key = None
        self.view_angles = self.DEFAULT_VIEW
        self.axis_visible = {"x": True, "y": True, "z": True}

        self._gl_view = _make_gl_view(self) if gl is not None else None
        self.canvas: QWidget = (
            self._gl_view
            if self._gl_view is not None
            else _missing_gl_widget(self.install_requested.emit)
        )
        self.canvas.setToolTip(
            "Left drag: rotate | right drag or wheel: zoom | middle or Ctrl+left drag: "
            "move | right-click or double-click: plot settings"
        )
        self.canvas.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        self.canvas.setMinimumSize(100, 100)
        self.canvas.installEventFilter(self)
        self._items = _GLItems(self._gl_view) if self._gl_view is not None else None
        # Some drivers (e.g. laptops on battery) cap OpenGL at 30 FPS and block the GUI
        # while they wait: never queue a new surface before the last one is on screen.
        self._frame_pending_since: float | None = None
        if self._gl_view is not None:
            self._gl_view.frameSwapped.connect(self._on_frame_swapped)
        self.rate_selector = FloatSelector(
            start_value=round(1 / config.HEIGHT_MAP_REFRESH_S, 1),
            min_float=0,
            max_float=240,
            decimals=1,
            label="Max FPS",
        )
        self.rate_selector.widget.setSpecialValueText("Unlimited")
        self.rate_selector.setObjectName("height_map_redraw_fps")
        self.rate_selector.setToolTip(
            "Redraw limit for the live surface. Lower it if the window feels slow."
        )
        self.rate_selector.setParent(self)
        self.rate_selector.hide()

        self.view_buttons = {}
        views = QHBoxLayout()
        view_menu = QMenu(self)
        view_selector = QToolButton()
        view_selector.setText("View")
        view_selector.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        view_selector.setMenu(view_menu)
        views.addWidget(view_selector)
        for name, elev, azim, direction in (
            ("Front", 0, -90, "Look from negative y at the x–power plane"),
            ("Back", 0, 90, "Look from positive y at the x–power plane"),
            ("Left", 0, 180, "Look from negative x at the y–power plane"),
            ("Right", 0, 0, "Look from positive x at the y–power plane"),
            ("Top", 90, -90, "Look straight down at the x–y image plane"),
        ):
            button = QToolButton(self)
            button.hide()
            button.setText(name)
            button.setToolTip(direction)
            button.clicked.connect(
                lambda _checked=False, elev=elev, azim=azim: self._set_view(elev, azim)
            )
            action = view_menu.addAction(name, button.click)
            action.setToolTip(direction)
            self.view_buttons[name] = button
        self.match_full_colors = Checkbox(
            label="Match Full Image colors", start_value=True
        )
        self.match_full_colors.setObjectName("height_map_match_full_colors")
        self.show_fit = Checkbox(on_fit_change, "Gaussian fit")
        self.show_fit.setObjectName("height_map_show_gaussian")
        self.depth_colors = Checkbox(
            lambda _value: self._draw_fit_wire(),
            label="Distinguish below surface",
            start_value=True,
        )
        self.depth_colors.setObjectName("height_map_depth_colors")
        self.depth_colors.setToolTip(
            "White above the measured surface. Black below it, drawn through the surface."
        )
        self.shading = Checkbox(
            lambda _value: self._draw_surface(), label="Shading", start_value=True
        )
        self.shading.setObjectName("height_map_shading")
        self.shading.setToolTip(
            "Light the surface from the upper left so slopes and small bumps stand out."
        )
        for control in (
            self.match_full_colors, self.show_fit, self.depth_colors, self.shading,
        ):  # fmt: skip
            control.setParent(self)
            control.hide()
        self.options_button = QToolButton()
        self.options_button.setText("Options")
        self.options_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        views.addWidget(self.options_button)
        views.addStretch()
        self.height_locks = []
        self.height_fields = []
        for index, name in enumerate(("min", "max")):
            lock = QCheckBox(f"Fix {name} [%]", self)
            lock.hide()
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
                "Enter a height in percent. The minimum must be below the maximum. "
                "Higher or lower parts of the surface are cut flat."
            )
            field.setEnabled(False)
            field.setParent(self)
            field.hide()
            self.height_locks.append(lock)
            self.height_fields.append(field)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(views)
        layout.addWidget(self.canvas, 1)
        self._set_view(*self.DEFAULT_VIEW)
        self.apply_theme()

    def set_plot_popup(self, menu):
        self._plot_popup = menu
        self.options_button.setMenu(menu)

    def eventFilter(self, watched, event):
        if watched is self.canvas:
            kind = event.type()
            if kind == QEvent.Type.MouseButtonPress:
                self._set_dragging(True)
            elif kind == QEvent.Type.MouseButtonRelease:
                self._set_dragging(False)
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

    def update_map(
        self, frame, limits, colormap, to_percent, *, fit=None, origin=(0, 0)
    ) -> None:
        """``frame``: the ROI (raw values); ``limits``: the image's color map limits."""
        if self._dragging or frame is None or min(np.shape(frame)[:2], default=0) < 2:
            return
        if frame.shape != self._shape:
            height, width = frame.shape
            self._columns = np.linspace(0, width - 1, min(width, self.MAX_GRID), dtype=int)
            self._rows = np.linspace(0, height - 1, min(height, self.MAX_GRID), dtype=int)
            self._shape = frame.shape
        z = np.asarray(frame[np.ix_(self._rows, self._columns)], dtype=np.float64)
        self._heights = np.asarray(to_percent(z), dtype=np.float64)
        if colormap != self._palette_name:
            self._lut = colormap_lut(colormap)[:, 0] / 255.0
            self._palette_name = colormap
        low, high = limits
        normalized = np.clip((z - low) / max(high - low, 1e-12), 0, 1)
        normalized = np.nan_to_num(normalized)
        rgb = self._lut[np.round(normalized * (len(self._lut) - 1)).astype(int)]
        self._colors = np.concatenate((rgb, np.ones((*rgb.shape[:2], 1))), axis=-1)

        width, height = int(self._columns[-1]), int(self._rows[-1])
        self._fit_segments, self._fit_above = _gaussian_fit_wire(
            fit, origin, z, self._columns, self._rows, to_percent,
            (0, width), (0, height),
        )  # fmt: skip
        finite = self._heights[np.isfinite(self._heights)]
        values = [finite] if finite.size else [np.zeros(1)]
        if self._fit_segments.size:
            values.append(self._fit_segments[:, :, 2].ravel())
        low_height = float(min(v.min() for v in values))
        high_height = float(max(v.max() for v in values))
        if high_height <= low_height:
            low_height, high_height = low_height - 1, high_height + 1
        self._auto_height_limits = (low_height, high_height)
        self._apply_height_limits()

    @property
    def ready_for_frame(self) -> bool:
        """False while the previous surface still waits to be shown (at most 1 s)."""
        since = self._frame_pending_since
        return (
            since is None
            or not self.canvas.isVisible()
            or time.monotonic() - since > 1.0  # no frame came: don't stall for good
        )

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

    def apply_theme(self):
        palette = QApplication.palette()
        self._background = palette.color(QPalette.ColorRole.Base)
        self._text = palette.color(QPalette.ColorRole.WindowText)
        if self._gl_view is not None:
            self._gl_view.setBackgroundColor(self._background)
        self._axes_key = None
        self._draw_axes()

    # --- height limits ---

    def _toggle_height_limit(self, index, fixed):
        self._fixed_height_limits[index] = self.height_limits[index] if fixed else None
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
        self.height_limits = (float(low), float(high))
        for field, value in zip(self.height_fields, (low, high)):
            shown = round(value, 2)
            if field.get() != shown:
                field.set(shown)
        self._draw_surface()
        self._draw_fit_wire()
        self._draw_axes()

    # --- drawing ---

    def _to_world(self, x, y, height):
        """Image pixels and percent -> scene units (longer side 1, image top at +y)."""
        width, rows = self._columns[-1], self._rows[-1]
        side = max(width, rows, 1)
        low, high = self.height_limits
        z = (np.clip(height, low, high) - low) / (high - low) * self.BOX_HEIGHT
        return (
            np.asarray(x, dtype=np.float64) / side - width / side / 2,
            rows / side / 2 - np.asarray(y, dtype=np.float64) / side,
            z,
        )

    def _draw_surface(self):
        if self._items is None or self._heights is None or self._colors is None:
            return
        x, y, z = self._to_world(self._columns, self._rows, np.nan_to_num(self._heights))
        colors = self._colors
        if self.shading.get():
            colors = colors.copy()
            light = _camera_light(*self.view_angles)
            colors[..., :3] *= _hillshade(x, y, z, light)[..., None]
        self._items.surface.setData(
            x=x, y=y, z=z.T, colors=colors.transpose(1, 0, 2).reshape(-1, 4)
        )
        self._items.surface.setVisible(True)
        self._frame_pending_since = time.monotonic()

    def _draw_fit_wire(self):
        if self._items is None:
            return
        low, high = self.height_limits
        segments, visible = _clip_wire_heights(self._fit_segments, low, high)
        above = (
            self._fit_above[visible]
            if self.depth_colors.get()
            else np.ones(len(segments), dtype=bool)
        )
        for item, part in ((self._items.wire, above), (self._items.hidden_wire, ~above)):
            points = segments[part].reshape(-1, 3)
            if not len(points):
                item.setData(pos=np.zeros((0, 3)))
                continue
            item.setData(pos=np.column_stack(self._to_world(*points.T)))
        # without the distinction, every line stays visible through the surface
        self._items.wire.setGLOptions(
            "opaque" if self.depth_colors.get() else _ALWAYS_ON_TOP
        )

    def _draw_axes(self):
        """Floor grid, axis lines, tick labels and titles (rebuilt only on changes)."""
        if self._items is None or not hasattr(self, "_text"):
            return
        width, height = int(self._columns[-1]), int(self._rows[-1])
        low, high = self.height_limits
        key = (width, height, round(low, 6), round(high, 6), self._text.name())
        if key == self._axes_key:
            self._update_axis_visibility()
            return
        self._axes_key = key
        x_ticks = _ticks(0, width)
        y_ticks = _ticks(0, height)
        z_ticks = _ticks(low, high)
        x0, y0, _ = self._to_world(0, height, low)  # front left floor corner
        x1, y1, _ = self._to_world(width, 0, low)  # back right
        _, _, z1 = self._to_world(0, 0, high)
        lines = [((x0, y0, 0), (x1, y0, 0)), ((x1, y0, 0), (x1, y1, 0)),
                 ((x0, y1, 0), (x0, y1, z1)), ((x0, y0, 0), (x0, y1, 0)),
                 ((x0, y1, 0), (x1, y1, 0))]  # fmt: skip
        grid = []
        for value in x_ticks:
            x, _, _ = self._to_world(value, 0, low)
            grid.append(((x, y0, 0), (x, y1, 0)))
        for value in y_ticks:
            _, y, _ = self._to_world(0, value, low)
            grid.append(((x0, y, 0), (x1, y, 0)))
        for value in z_ticks:
            _, _, z = self._to_world(0, 0, value)
            grid.append(((x0, y1, z), (x1, y1, z)))
        text = self._text
        items = self._items
        items.axis_lines.setData(
            pos=np.asarray(lines, dtype=np.float64).reshape(-1, 3),
            color=text.getRgbF(),
        )
        faint = QColor(text)
        faint.setAlphaF(0.2)
        items.grid_lines.setData(
            pos=np.asarray(grid, dtype=np.float64).reshape(-1, 3),
            color=faint.getRgbF(),
        )
        margin = 0.06
        labels = {"x": [], "y": [], "z": []}
        for value in x_ticks:
            x, _, _ = self._to_world(value, 0, low)
            labels["x"].append(((x, y0 - margin, 0), _format_tick(value)))
        for value in y_ticks:
            _, y, _ = self._to_world(0, value, low)
            labels["y"].append(((x1 + margin, y, 0), _format_tick(value)))
        for value in z_ticks:
            _, _, z = self._to_world(0, 0, value)
            labels["z"].append(((x0 - margin, y1, z), _format_tick(value)))
        labels["x"].append((((x0 + x1) / 2, y0 - 3 * margin, 0), "Horizontal [px]"))
        labels["y"].append(((x1 + 3 * margin, (y0 + y1) / 2, 0), "Vertical [px]"))
        labels["z"].append(((x0, y1, z1 + 2 * margin), "Power [%]"))
        items.set_labels(labels, text)
        self._update_axis_visibility()

    def _set_view(self, elev, azim):
        self.view_angles = (float(elev), float(azim))
        if self._gl_view is not None:
            self._gl_view.setCameraPosition(elevation=elev, azimuth=azim)
        self._update_axis_visibility()
        if self.shading.get():
            self._draw_surface()

    def _update_axis_visibility(self):
        """Hide the labels of an axis that points at the viewer (they would pile up)."""
        if self._gl_view is not None:
            opts = self._gl_view.opts
            self.view_angles = (float(opts["elevation"]), float(opts["azimuth"]))
        elev, azim = np.deg2rad(self.view_angles)
        level = np.isclose(np.sin(elev), 0)
        collapsed = {
            "x": level and np.isclose(np.sin(azim), 0),
            "y": level and np.isclose(np.cos(azim), 0),
            "z": np.isclose(np.cos(elev), 0),
        }
        self.axis_visible = {
            axis: self._dragging or not edge_on
            for axis, edge_on in collapsed.items()
        }
        if self._items is not None:
            self._items.show_labels(self.axis_visible)

    def _on_frame_swapped(self):
        self._frame_pending_since = None

    def _set_dragging(self, dragging):
        self._dragging = dragging
        self._update_axis_visibility()
        if not dragging and self.shading.get():
            self._draw_surface()  # the light follows the camera


class M2Panel(QWidget):
    """M² caustic measurement: enter the position, capture, repeat, read off M².

    Each capture averages ``Frames`` new frames (background-subtracted and oriented like
    the image) and takes the ISO 11146 D4σ diameters inside the ROI; the TIFF of a point
    holds exactly the averaged frames. Points and fit are saved after every change in
    ``captures/m2/<session>/``.
    """

    COLUMNS = ("Position [mm]", "D4σ horizontal", "D4σ vertical", "Image", "Notes")
    #: a point whose raw peak inside the ROI reaches this is refused (clipped widths)
    SATURATION_PERCENT = 99.0
    CAPTURE_TIMEOUT_S = 10.0  # plus twice the expected averaging time

    def __init__(self, settings, acquisition):
        super().__init__()
        self._settings = settings
        self._acquisition = acquisition
        self.points: list[m2.M2Point] = []
        self.fits: dict[str, m2.CausticFit | None] = {"Horizontal": None, "Vertical": None}
        self._session_dir: Path | None = None
        self._pending = None  # FrameCapture being collected
        self._pending_context: _CaptureContext | None = None
        self._capture_deadline = 0.0
        self._watchdog = QTimer(self, interval=100)
        self._watchdog.timeout.connect(self._check_capture)
        acquisition.signals.frame_capture_finished.connect(self.on_capture_finished)

        self.position_selector = FloatSelector(
            None, start_value=0.0, min_float=-1e5, max_float=1e5, step=0.1, decimals=3,
            label="Position [mm]",
        )  # fmt: skip
        self.position_selector.setObjectName("m2_position_mm")
        self.position_selector.setToolTip(
            "Position of the camera along the beam. Enter captures a point."
        )
        self.position_selector.widget.lineEdit().returnPressed.connect(self.capture)
        self.step_selector = FloatSelector(
            None, start_value=0.0, min_float=-1e4, max_float=1e4, step=0.1, decimals=3,
            label="Step [mm]",
        )  # fmt: skip
        self.step_selector.setObjectName("m2_step_mm")
        self.step_selector.setToolTip(
            "Added to the position after each capture (0 = keep the position)"
        )
        self.wavelength_selector = FloatSelector(
            None, start_value=1030.0, min_float=1.0, max_float=1e6, step=1,
            decimals=1, label="Wavelength [nm]",
        )  # fmt: skip
        self.wavelength_selector.setObjectName("m2_wavelength_nm")
        # set after construction: the start value would refit before the table exists
        self.wavelength_selector.trigger_function = self._refit
        self.frames_selector = IntSelector(
            start_value=10, min_int=1, max_int=1000, label="Frames"
        )
        self.frames_selector.setObjectName("m2_average_frames")
        self.frames_selector.setToolTip(
            "Frames averaged for each point (also what the saved image holds)"
        )
        self.save_image_checkbox = Checkbox(label="Save image", start_value=True)
        self.save_image_checkbox.setObjectName("m2_save_image")
        self.save_image_checkbox.setToolTip(
            "Save a TIFF (color, raw and raw minus background) of the averaged frames"
        )
        self.capture_button = Button(self.capture, "Capture Point")
        self.capture_button.setToolTip(
            "Measure the D4σ diameters at the entered position (inside the ROI if used). "
            "Wait until the button is free again before moving the camera."
        )
        self.remove_button = Button(self.remove_selected, "Remove Selected")
        self.clear_button = Button(self.clear, "New Measurement")
        self.clear_button.setToolTip("Forget all points and start a new session folder")
        self.open_button = Button(self.open_session, "Open…")
        self.open_button.setToolTip("Continue a saved measurement (its m2.csv)")

        self.results_label = QLabel()
        self.results_label.setFont(QFont("Consolas", 8))
        self.results_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        self.results_label.setToolTip(
            "ISO 11146 hyperbola fit of the D4σ diameters: d0 = waist diameter, "
            "z0 = waist position, zR = Rayleigh length, Θ = full divergence angle, "
            "≤zR/≥2zR = points near the waist / in the far field. "
            f"ISO asks for at least {m2.ISO_MIN_POINTS} points, about half within one "
            "zR of the waist and half beyond 2 zR."
        )
        self.table = QTableWidget(0, len(self.COLUMNS))
        self.table.setHorizontalHeaderLabels(self.COLUMNS)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.verticalHeader().hide()
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setToolTip("Double-click a position to correct it")
        self.table.itemChanged.connect(self._on_item_changed)
        self.plot = LivePlot(x_label="Position [mm]", y_label="D4σ diameter")
        self.plot.addLegend(offset=(5, 5))
        self._markers = {
            axis: self.plot.plot(
                [], [], pen=None, symbol=symbol, symbolSize=8, symbolPen=None,
                symbolBrush=color, name=axis,
            )
            for axis, symbol, color in (
                ("Horizontal", "o", "#d627cf"), ("Vertical", "t", "#17becf"),
            )
        }  # fmt: skip
        self._curves = {
            "Horizontal": self.plot.plot([], [], pen=pg.mkPen("#d627cf", width=1.5)),
            "Vertical": self.plot.plot([], [], pen=pg.mkPen("#17becf", width=1.5)),
        }

        controls = QGridLayout()
        for column, widget in enumerate(
            (self.position_selector, self.step_selector, self.capture_button)
        ):
            controls.addWidget(widget, 0, column)
        for column, widget in enumerate(
            (self.wavelength_selector, self.frames_selector, self.save_image_checkbox)
        ):
            controls.addWidget(widget, 1, column)
        buttons = QHBoxLayout()
        for button in (self.remove_button, self.clear_button, self.open_button):
            buttons.addWidget(button)
        buttons.addStretch()
        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setObjectName("m2_splitter")
        splitter.addWidget(self.table)
        splitter.addWidget(self.plot)
        splitter.setStretchFactor(1, 2)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.addLayout(controls)
        layout.addLayout(buttons)
        layout.addWidget(self.results_label)
        layout.addWidget(splitter, 1)
        self._refresh()

    @property
    def capturing(self) -> bool:
        return self._pending is not None

    def capture(self) -> None:
        """Start averaging frames for a point at the entered position."""
        if self.capturing:
            return
        if not self._acquisition.camera.connected:
            print("[Problem] Connect a camera first")
            return
        settings = self._settings
        orientation = (int(settings.rotation_deg) % 360, bool(settings.mirror))
        if self.points and any(
            (p.rotation_deg, p.mirror) != orientation for p in self.points
        ):
            print(
                "[Problem] M² point not taken: rotation/mirror changed since the first "
                "point (horizontal/vertical would swap). Change it back or start a new "
                "measurement."
            )
            return
        z = self.position_selector.get()
        if self._session_dir is None:
            name = f"m2_{datetime.now():%Y-%m-%d_%H-%M-%S}"
            self._session_dir = config.CAPTURES_DIR / "m2" / name
        path = (
            self._session_dir / f"z_{z:+.3f}mm"
            if self.save_image_checkbox.get()
            else None
        )
        frames = self.frames_selector.get()
        self._pending_context = _CaptureContext(
            z,
            settings.roi_rect if settings.use_roi else None,
            settings.pixel_size_um,
            *orientation,
        )
        self._pending = self._acquisition.request_frame_capture(frames, path)
        fps = self._acquisition.fps or 1.0
        self._capture_deadline = (
            time.monotonic() + self.CAPTURE_TIMEOUT_S + 2 * frames / fps
        )
        self.capture_button.start_running_appearance("Capturing...")
        self._watchdog.start()

    def cancel_capture(self, reason="") -> None:
        if self._pending is None:
            return
        self._acquisition.cancel_frame_capture()
        self._end_capture()
        if reason:
            print(f"[Problem] M² capture cancelled: {reason}")

    def remove_selected(self) -> None:
        rows = {index.row() for index in self.table.selectionModel().selectedRows()}
        if not rows:
            return
        self.points = [p for i, p in enumerate(self.points) if i not in rows]
        self._refresh(save=True)

    def clear(self) -> None:
        """Forget all points; the next capture starts a new session folder."""
        if self.points and not self._confirm(
            "New M² measurement",
            f"Forget the {len(self.points)} points shown? "
            "They stay saved in the session folder.",
        ):
            return
        self.cancel_capture()
        self.points = []
        self._session_dir = None
        self._refresh()

    def open_session(self, path=None) -> None:
        """Load a saved ``m2.csv``; new points are added to that session."""
        if path is None:
            if self.points and not self._confirm(
                "Open M² measurement", "Replace the points shown?"
            ):
                return
            start = config.CAPTURES_DIR / "m2"
            path, _ = QFileDialog.getOpenFileName(
                self, "Open M² measurement", str(start), "M² points (m2*.csv)"
            )
            if not path:
                return
        path = Path(path)
        try:
            points, wavelength = m2.load_csv(path)
        except (OSError, ValueError, KeyError) as error:
            print(f"[Problem] Could not open {path}: {error}")
            return
        self.cancel_capture()
        self.points = sorted(points, key=lambda p: p.z_mm)
        self._session_dir = path.parent
        if wavelength is not None:
            self.wavelength_selector.set(wavelength)
        self._refresh()

    def refresh(self) -> None:
        """Redraw, e.g. after the pixel size changed."""
        self._refresh(save=bool(self.points))

    @Slot(object)
    def on_capture_finished(self, result) -> None:
        if result.request is not self._pending:
            return  # cancelled or from an older capture
        context = self._pending_context
        self._end_capture()
        if context is None or result.frame is None or result.raw_peak is None:
            print(f"[Problem] M² point not taken: {result.error}")
            return
        crop = _roi_crop(result.frame, context.roi)
        peak = _roi_crop(result.raw_peak, context.roi)
        moments = (
            second_moment_widths(crop)
            if crop is not None and np.isfinite(crop).all()
            else None
        )
        if (
            crop is None
            or peak is None
            or moments is None
            or not (moments.d_x > 0 and moments.d_y > 0)
        ):
            print("[Problem] M² point not taken: no beam found in the ROI")
            return
        peak_percent = float(result.scale.to_percent(float(np.max(peak))))
        if peak_percent >= self.SATURATION_PERCENT:
            print(
                f"[Problem] M² point not taken: saturated ({peak_percent:.1f} % in the "
                "ROI). Lower the exposure or the power."
            )
            return
        z = context.z
        notes = m2.aperture_notes(moments, crop.shape)
        if not result.background_subtracted:
            notes.append("no background subtracted")
        if any(p.z_mm == z for p in self.points):
            notes.append("same position as another point")
        if result.error:
            notes.append(result.error)
        point = m2.M2Point(
            z,
            moments.d_x,
            moments.d_y,
            context.pixel_size_um or self._settings.pixel_size_um,
            result.path.name if result.path is not None else "",
            context.rotation_deg,
            context.mirror,
            "; ".join(notes),
        )
        if notes:
            print(f"[Warning] M² point at {z:g} mm: {point.notes}")
        self.points.append(point)
        self.points.sort(key=lambda p: p.z_mm)
        step = self.step_selector.get()
        if step and self.position_selector.get() == z:
            self.position_selector.set(z + step)
        self._refresh(save=True)

    # --- capturing ---

    def _check_capture(self) -> None:
        if not self._acquisition.camera.connected:
            self.cancel_capture("the camera disconnected")
        elif time.monotonic() > self._capture_deadline:
            self.cancel_capture("not enough camera frames")

    def _end_capture(self) -> None:
        self._pending = None
        self._pending_context = None
        self._watchdog.stop()
        self.capture_button.stop_running_appearance()

    def _confirm(self, title, text) -> bool:
        answer = QMessageBox.question(self, title, text)
        return answer == QMessageBox.StandardButton.Yes

    # --- results ---

    def _refit(self, *_):
        self._refresh(save=bool(self.points))

    def _on_item_changed(self, item):
        if item.column() != 0 or item.row() >= len(self.points):
            return
        try:
            z = float(item.text().replace(",", "."))
        except ValueError:
            z = None
        if z is None or not np.isfinite(z):
            self._refresh()
            return
        self.points[item.row()] = replace(self.points[item.row()], z_mm=z)
        self.points.sort(key=lambda p: p.z_mm)
        self._refresh(save=True)

    def _refresh(self, save=False):
        pixel_size = self._settings.pixel_size_um
        if pixel_size:  # points taken before the pixel size was set
            self.points = [
                p if p.pixel_size_um else replace(p, pixel_size_um=pixel_size)
                for p in self.points
            ]
        points = self.points
        in_um = bool(points) and all(p.pixel_size_um for p in points)
        unit = "µm" if in_um else "px"
        z = np.array([p.z_mm for p in points], dtype=np.float64)
        diameters = {
            "Horizontal": np.array(
                [p.d_x_um if in_um else p.d_x_px for p in points], dtype=np.float64
            ),
            "Vertical": np.array(
                [p.d_y_um if in_um else p.d_y_px for p in points], dtype=np.float64
            ),
        }
        wavelength = self.wavelength_selector.get()
        self.fits = {
            axis: m2.fit_caustic(z, d, wavelength) if in_um else None
            for axis, d in diameters.items()
        }
        self.table.blockSignals(True)
        self.table.setRowCount(len(points))
        for row, p in enumerate(points):
            for column, text in enumerate(
                (
                    f"{p.z_mm:g}",
                    f"{diameters['Horizontal'][row]:.4g} {unit}",
                    f"{diameters['Vertical'][row]:.4g} {unit}",
                    p.image,
                    p.notes,
                )
            ):
                item = QTableWidgetItem(text)
                if column:
                    item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                if column == 4:
                    item.setToolTip(text)
                self.table.setItem(row, column, item)
        self.table.resizeColumnsToContents()
        self.table.blockSignals(False)
        self.plot.setLabel("left", f"D4σ diameter [{unit}]")
        span = np.linspace(z.min(), z.max(), 200) if z.size else np.empty(0)
        for axis, d in diameters.items():
            self._markers[axis].setData(z, d)
            fit = self.fits[axis]
            if fit is None or not span.size:
                self._curves[axis].setData([], [])
            else:
                self._curves[axis].setData(span, fit.diameter_um(span))
        if not points:
            self.results_label.setText("Enter the position, then capture a point.")
        elif not in_um:
            self.results_label.setText("Set the camera pixel size (sidebar) to get M².")
        else:
            self.results_label.setText(m2.results_text(self.fits, z, len(points)))
        if save and self._session_dir is not None and points:
            try:
                m2.save_csv(self._session_dir / "m2.csv", points, self.fits, wavelength)
            except OSError as error:
                print(f"[Error] Could not save the M² data: {error}")


# --- Private helpers ---


@dataclass(frozen=True)
class _CaptureContext:
    """Settings when an M² capture started (they may change while it runs)."""

    z: float
    roi: tuple[int, int, int, int] | None
    pixel_size_um: float | None
    rotation_deg: int
    mirror: bool


def _gaussian_fit_wire(fit, origin, surface, columns, rows, to_percent, xlim, ylim):
    if fit is None or not np.isfinite(fit[:7]).all() or min(fit[3:5]) <= 0:
        return np.empty((0, 2, 3)), np.empty(0, dtype=bool)
    amplitude, center_x, center_y, width_x, width_y, angle, offset = fit[:7]
    center_x -= origin[0]
    center_y -= origin[1]
    x = np.unique(np.append(np.linspace(*xlim, 71), np.clip(center_x, *xlim)))
    y = np.unique(np.append(np.linspace(*ylim, 71), np.clip(center_y, *ylim)))
    x_lines = np.unique(np.append(np.linspace(*xlim, 13), np.clip(center_x, *xlim)))
    y_lines = np.unique(np.append(np.linspace(*ylim, 13), np.clip(center_y, *ylim)))
    cos, sin = np.cos(angle), np.sin(angle)

    def grid_segments(horizontal, vertical):
        dx, dy = horizontal - center_x, vertical - center_y
        u = (cos * dx + sin * dy) / (width_x / 2)
        v = (cos * dy - sin * dx) / (width_y / 2)
        height = amplitude * np.exp(-2 * (u**2 + v**2)) + offset
        points = np.stack((horizontal, vertical, height), axis=-1)
        return np.stack((points[:, :-1], points[:, 1:]), axis=-2).reshape(-1, 2, 3)

    segments = np.concatenate((
        grid_segments(*np.meshgrid(x, y_lines)),
        grid_segments(*np.meshgrid(x_lines, y, indexing="ij")),
    ))
    x, y, height = segments.mean(axis=1).T
    within_surface = (x >= columns[0]) & (x <= columns[-1]) & (y >= rows[0]) & (y <= rows[-1])
    measured = map_coordinates(surface, (
        np.interp(y, rows, np.arange(len(rows))),
        np.interp(x, columns, np.arange(len(columns))),
    ), order=1)
    segments[:, :, 2] = to_percent(segments[:, :, 2])
    return segments, ~within_surface | (height >= measured)


def _clip_wire_heights(segments, low, high):
    heights = segments[:, :, 2]
    start, end = heights.T
    visible = (np.maximum(start, end) >= low) & (np.minimum(start, end) <= high)
    clipped = segments[visible].copy()
    delta = clipped[:, 1] - clipped[:, 0]
    z = clipped[:, :, 2].copy()
    capped = np.clip(z, low, high)
    fraction = np.divide(capped - z, delta[:, 2, None], out=np.zeros_like(z),
                         where=delta[:, 2, None] != 0)
    clipped += fraction[:, :, None] * delta[:, None, :]
    clipped[:, :, 2] = capped
    return clipped, visible


_AMBIENT = 0.4  # brightness of surfaces facing away from the light


def _camera_light(elevation, azimuth):
    """Unit vector towards a light above and left of the camera (degrees, as GL view)."""
    # azimuth - 90° points to the camera's left; the light sits 35° that way, 30° higher
    elev = np.deg2rad(min(elevation + 30.0, 85.0))
    azim = np.deg2rad(azimuth - 35.0)
    return np.array(
        [np.cos(elev) * np.cos(azim), np.cos(elev) * np.sin(azim), np.sin(elev)]
    )


def _hillshade(x, y, z, light):
    """Brightness factor (rows, columns): 1 facing ``light``, ``_AMBIENT`` facing away."""
    if len(x) < 2 or len(y) < 2:
        return np.ones_like(z)
    dz_dy, dz_dx = np.gradient(z, y, x)
    normals = np.stack((-dz_dx, -dz_dy, np.ones_like(z)), axis=-1)
    normals /= np.linalg.norm(normals, axis=-1, keepdims=True)
    diffuse = np.clip(normals @ light, 0.0, 1.0)
    return _AMBIENT + (1.0 - _AMBIENT) * diffuse


def _roi_crop(frame, rect):
    """``frame`` inside the ROI rectangle (x, y, w, h), all of it for ``None``."""
    if rect is None:
        return frame
    x, y, w, h = rect
    height, width = frame.shape[:2]
    x1, y1, x2, y2 = max(0, x), max(0, y), min(width, x + w), min(height, y + h)
    return frame[y1:y2, x1:x2] if x2 > x1 and y2 > y1 else None


def _ticks(low, high):
    """About five round tick values within ``low``..``high``."""
    values = MaxNLocator(nbins=5).tick_values(low, high)
    span = max(high - low, 1e-12)
    return [v for v in values if low - 1e-9 * span <= v <= high + 1e-9 * span]


def _format_tick(value):
    # Python formatting: independent of the Qt locale (always a decimal point)
    return f"{value:.4g}"


def _missing_gl_widget(on_install):
    widget = QWidget()
    widget.setObjectName("missing_opengl")
    label = QLabel("The 3D view needs PyOpenGL (pip install PyOpenGL).")
    label.setAlignment(Qt.AlignmentFlag.AlignCenter)
    label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    button = Button(on_install, "Install PyOpenGL")
    layout = QVBoxLayout(widget)
    layout.addStretch()
    layout.addWidget(label)
    layout.addWidget(button, alignment=Qt.AlignmentFlag.AlignHCenter)
    layout.addStretch()
    return widget


def _make_gl_view(panel):
    view = _HeightMapView()
    view.setCameraPosition(
        pos=QVector3D(0, 0, panel.BOX_HEIGHT / 3), distance=2.6, elevation=30, azimuth=-60
    )
    view.setCameraParams(fov=40)
    return view


if gl is not None:

    class _HeightMapView(gl.GLViewWidget):
        """GLViewWidget where a right drag zooms, as in the other plots.

        Draws its axis labels itself with one QPainter per frame: a GLTextItem per
        label opens its own painter and cost more than the whole surface.
        """

        def __init__(self):
            super().__init__()
            self.labels: list[tuple[QVector3D, str]] = []
            self.label_color = QColor("white")
            self.label_font = QFont("Segoe UI", 8)

        def paintGL(self):
            super().paintGL()
            if not self.labels:
                return
            rect = QRectF(self.rect())
            to_widget = QMatrix4x4()
            to_widget.viewport(rect.left(), rect.bottom(), rect.width(), -rect.height())
            viewport = self.getViewport()
            project = (
                to_widget * self.projectionMatrix(viewport, viewport) * self.viewMatrix()
            )
            painter = QPainter(self)
            painter.setPen(self.label_color)
            painter.setFont(self.label_font)
            painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
            box = QRectF(0, 0, 200, 20)
            for position, text in self.labels:
                box.moveCenter(project.map(position).toPointF())
                painter.drawText(box, Qt.AlignmentFlag.AlignCenter, text)
            painter.end()

        def mousePressEvent(self, ev):
            self._zoom_origin = ev.position()
            super().mousePressEvent(ev)

        def mouseMoveEvent(self, ev):
            if ev.buttons() == Qt.MouseButton.RightButton:
                position = ev.position()
                dy = position.y() - self._zoom_origin.y()
                self._zoom_origin = position
                self.opts["distance"] *= 1.01**dy
                self.update()
                return
            super().mouseMoveEvent(ev)

    class _GLItems:
        """The OpenGL items of the height map."""

        def __init__(self, view):
            self.surface = gl.GLSurfacePlotItem(
                smooth=False, shader=None, glOptions="opaque"
            )
            self.surface.setVisible(False)  # an empty surface can't be drawn
            self.grid_lines = gl.GLLinePlotItem(mode="lines", glOptions="translucent")
            self.axis_lines = gl.GLLinePlotItem(
                mode="lines", width=1.5, antialias=True, glOptions="translucent"
            )
            self.wire = gl.GLLinePlotItem(
                mode="lines", color=(1, 1, 1, 1), width=1.5, antialias=True
            )
            self.hidden_wire = gl.GLLinePlotItem(
                mode="lines", color=(0, 0, 0, 1), width=1.5, antialias=True,
                glOptions=_ALWAYS_ON_TOP,
            )  # fmt: skip
            for depth, item in enumerate(
                (self.grid_lines, self.surface, self.axis_lines, self.wire, self.hidden_wire)
            ):
                item.setDepthValue(depth)  # drawn in this order
                view.addItem(item)
            self._view = view
            self._labels: dict[str, list[tuple[QVector3D, str]]] = {}
            self._visible = {"x": True, "y": True, "z": True}

        def set_labels(self, labels, color):
            self._labels = {
                axis: [(QVector3D(*map(float, pos)), text) for pos, text in entries]
                for axis, entries in labels.items()
            }
            self._view.label_color = QColor(color)
            self._push_labels()

        def show_labels(self, visible):
            if visible != self._visible:
                self._visible = dict(visible)
                self._push_labels()

        def _push_labels(self):
            self._view.labels = [
                label
                for axis, entries in self._labels.items()
                if self._visible.get(axis, True)
                for label in entries
            ]
            self._view.update()
