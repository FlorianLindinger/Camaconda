"""Analysis panels: stability measurement, M² caustic and 3-D height map (OpenGL)."""

import logging
import time
from collections.abc import Callable, Collection, Mapping, Sequence
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, replace
from datetime import datetime
from functools import partial
from pathlib import Path
from types import ModuleType
from typing import TYPE_CHECKING

import numpy as np
import pyqtgraph as pg
from numpy.typing import ArrayLike
from PySide6.QtCore import (
    QEvent,
    QObject,
    QPoint,
    QPointF,
    QRectF,
    QSizeF,
    Qt,
    QTimer,
    Signal,
    Slot,
)
from PySide6.QtGui import (
    QColor,
    QFont,
    QHideEvent,
    QImage,
    QMouseEvent,
    QOpenGLContext,
    QPainter,
    QPalette,
    QShowEvent,
    QWindow,
)
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QFileDialog,
    QFrame,
    QLabel,
    QMenu,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)
from src import config
from src.analysis import m2, stability
from src.analysis.processing import (
    colormap_indices,
    colormap_lut,
)
from src.analysis.second_moments import second_moment_widths
from src.core.acquisition import (
    AcquisitionLoop,
    FrameCapture,
    FrameCaptureResult,
    MetricsLoop,
)
from src.core.log import PROBLEM
from src.core.saving import notify_saved, unique_path
from src.core.session import captures_folder
from src.core.state import FitResult, Settings
from src.gui.plots import LazyPlotPanel, LivePlot, MetricTimePlot
from src.gui.widgets.buttons import Button
from src.gui.widgets.choices import Checkbox
from src.gui.widgets.live_label import LiveLabel
from src.gui.widgets.number_fields import FloatSelector, IntSelector
from src.gui.widgets.toolbar import ButtonsOrMenu, ScrollingRow
from src.outputs import Overwrite

if TYPE_CHECKING:
    from src.gui.height_map_gl import GLItems, HeightMapView

log = logging.getLogger(__name__)

#: a point of the 3D view (scene units) and an axis label at one
_Point3 = tuple[ArrayLike, ArrayLike, ArrayLike]
_Label = tuple[_Point3, str]
START_RUN_TEXT = "Start Long-term Run"
STOP_RUN_TEXT = "Stop Long-term Run"
LONG_TERM_FOLDER = "long-term"  # in the captures or session folder
BACKUP_PERIOD_S = 5.0  # a crash loses at most this much of a long-term run


class StabilityPanel(LazyPlotPanel):
    """Long-term run: records pointing, signal and width and shows statistics."""

    activity_changed = Signal(bool)
    files_finished = Signal()

    #: plot colors, one per quantity in stability.QUANTITIES order
    COLORS = (
        "#1f77b4", "#4c9be8", "#2ca02c", "#8c564b", "#d627cf", "#17becf", "#ff7f0e",
        "#bcbd22", "#7f7f7f", "#9467bd", "#c77f3a", "#d45087", "#e377c2", "#1a9e77",
        "#d62728", "#3b6fd6", "#a05195", "#7a8b2f", "#b5651d", "#665191", "#5f9ea0",
    )  # fmt: skip

    def __init__(self, metrics_loop: MetricsLoop) -> None:
        super().__init__()
        self.run = metrics_loop.stability
        self._settings = metrics_loop.settings
        self._pixel_size_um: float | None = None  # at the start of the run
        self.quantities: tuple[str, ...] = stability.DEFAULT_QUANTITIES  # recorded
        self._plotted: frozenset[str] = frozenset(stability.DEFAULT_QUANTITIES)
        self._statistics = stability.RunningStatistics()
        self._statistics_samples = 0  # of the run's samples, those included in it
        self._scaled: dict[str, np.ndarray] = {}
        self._statistics_run: float | None = None  # start time of that run
        self._was_running = False
        self._next_update = 0.0  # time.perf_counter() of the next plots and statistics
        #: seconds between kept samples (0: all); set by the main window
        self.sample_every: Callable[[], float] = lambda: 0.0
        #: (path without ending, overwrite) for a new run; None cancels the start
        self.output_target: Callable[[], tuple[Path, Overwrite] | None] = (
            _default_target
        )
        self._target: tuple[Path, Overwrite] | None = None
        # writing hours of samples takes seconds; one thread: runs never share a name
        self._save_executor = ThreadPoolExecutor(1, thread_name_prefix="save-run")
        self._save_job: Future[None] | None = None
        self._backup: _RunBackup | None = None
        self._backup_job: Future[None] | None = None
        self._next_backup = 0.0  # time.perf_counter()
        self._refresh_timer = QTimer(self, interval=500)
        self._refresh_timer.timeout.connect(self.refresh)
        self.duration_selector = FloatSelector(
            None, start_value=5.0, min_float=0.0, max_float=7 * 24 * 60, step=1,
            decimals=2, label="Duration [min]", empty_at_minimum=True,
        )  # fmt: skip
        self.duration_selector.setObjectName("stability_duration_min")
        self.duration_selector.setToolTip(
            "How long to record (fractions of a minute work too). Empty: until stopped."
        )
        self.start_button = Button(self.toggle, START_RUN_TEXT)
        self.start_button.setToolTip(
            "Save samples and statistics at the end. During the run an unfinished CSV is updated about every five seconds."
        )
        self.progress_label = LiveLabel()
        self.stats_label = LiveLabel("Start a run to see statistics.")
        self.stats_label.setFont(QFont("Consolas", 8))
        self.stats_label.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred
        )
        self.stats_label.setToolTip(
            "std% = standard deviation relative to the mean; p-p = peak to peak; "
            "drift = slope of a straight line fit. Pointing = RMS distance of the fit "
            "center from its mean."
        )
        # empty until the plots are made: loops over it then do nothing
        self._plots: dict[str, MetricTimePlot] = {}
        controls = ScrollingRow()
        controls.addWidget(self.duration_selector, optional=True)
        controls.addWidget(self.start_button)
        controls.addWidget(self.progress_label)
        # the plots scroll instead of setting a large minimum height for all tabs
        plot_area = QWidget()
        self._plot_layout = QVBoxLayout(plot_area)
        self._plot_layout.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(plot_area)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.addWidget(controls)
        layout.addWidget(self.stats_label)
        layout.addWidget(scroll, 1)
        self.set_quantities(self.quantities)

    @property
    def plots(self) -> dict[str, MetricTimePlot]:
        """The plot of each quantity in stability.QUANTITIES, also of hidden ones."""
        self.build_plots()
        return self._plots

    def _make_plots(self) -> None:
        for index, (key, label, _unit) in enumerate(stability.QUANTITIES):
            color = self.COLORS[index % len(self.COLORS)]
            plot = MetricTimePlot(
                label, color=color, show_xlabel=True, preserve_gaps=True
            )
            plot.show_values_right()
            self._plot_layout.addWidget(plot, 1)
            self._plots[key] = plot
        self._show_plots()
        # a run that was started or finished before the plots were needed
        samples = self.run.series(stability.sample_key(k) for k in self.quantities)
        if len(samples["t"]):
            self._show(samples)

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        if self._plots_built:
            self._next_update = 0
            samples = self.run.series(stability.sample_key(k) for k in self.quantities)
            if len(samples["t"]):
                self._show(samples)

    def set_quantities(self, keys: Collection[str]) -> None:
        """Record these quantities (keys of stability.QUANTITIES)."""
        self.quantities = tuple(key for key in stability.LABELS if key in keys)
        self._statistics_run = None
        self._show_plots()

    def set_plotted(self, keys: Collection[str]) -> None:
        """Show plots and statistics of these quantities, if they are recorded."""
        self._plotted = frozenset(keys)
        self._scaled.clear()
        self._show_plots()
        self._next_update = 0.0

    def refresh(self) -> None:
        """Refresh progress and finish the run even when no camera frames arrive."""
        if self.run.running and self.run.progress >= 1:
            self.run.stop(completed=True)
        running = self.run.running
        if running:
            elapsed = self.run.elapsed
            if self.run.duration_s > 0:
                remaining = (1 - self.run.progress) * self.run.duration_s
                text = f"{self.run.progress * 100:.0f} %, {remaining:.0f} s left"
            else:
                text = f"{elapsed:.0f} s, until stopped"
            self.progress_label.setText(text)
        started = time.perf_counter()
        if running and started >= self._next_backup:
            self._back_up()
        if running and started < self._next_update:
            return
        samples = self.run.series(stability.sample_key(k) for k in self.quantities)
        if len(samples["t"]):
            self._show(samples)
        # the plots use every sample: update less often once that takes long
        finished = time.perf_counter()
        self._next_update = finished + 10 * (finished - started)
        if self._was_running and not running:
            self._was_running = False
            self._refresh_timer.stop()
            try:
                self._finish(
                    *stability.convert(samples, self.quantities, self._pixel_size_um)
                )
            finally:
                self.activity_changed.emit(False)

    def stop(self):
        if self._was_running:
            self.run.stop()
            self.refresh()

    def wait_until_saved(self) -> None:
        """Return once the last run's files are written."""
        if self._save_job is not None:
            self._save_job.result()

    def toggle(self) -> None:
        """Start a run, or stop and save the running one."""
        if self._was_running:
            self.stop()
            return
        if not self.quantities:
            log.log(PROBLEM, "Tick at least one quantity under Long-term → Record")
            return
        self._target = self.output_target()
        if self._target is None:
            return
        self._pixel_size_um = self._settings.pixel_size_um
        self._update_titles()
        duration_s, every_s = self.duration_selector.get() * 60, self.sample_every()
        memory = stability.memory_text(
            len(self.quantities),
            duration_s,
            max(every_s, config.METRICS_COLLECT_PERIOD_S),
        )
        if memory:
            log.info(
                f"This long-term run can need up to {memory} of memory. Fewer quantities "
                "or a longer time between samples need less."
            )
        self.run.start(duration_s, every_s, self.quantities)
        self._backup = _RunBackup(
            self._target[0], self.quantities, self._pixel_size_um, self.run.start_time
        )
        self._backup_job = None
        self._next_backup = time.perf_counter() + BACKUP_PERIOD_S
        self._was_running = True
        self._next_update = 0.0
        self.activity_changed.emit(True)
        self._refresh_timer.start()
        self.start_button.widget.setText(STOP_RUN_TEXT)
        for plot in self._plots.values():
            plot.reset_history()

    def _show_plots(self) -> None:
        for key, plot in self._plots.items():
            plot.setVisible(key in self._plotted and key in self.quantities)
        self._update_titles()

    def _show(self, samples: Mapping[str, np.ndarray]) -> None:
        """Plots and statistics of all ``samples`` of the run so far."""
        count = len(samples["t"])
        if (
            self._statistics_run != self.run.start_time
            or count < self._statistics_samples
        ):
            self._statistics = stability.RunningStatistics()
            self._statistics_run = self.run.start_time
            self._statistics_samples = 0
            self._scaled.clear()
        start = self._statistics_samples
        new = {key: values[start:] for key, values in samples.items()}
        converted, units = stability.convert(new, self.quantities, self._pixel_size_um)
        self._statistics.add(converted)
        self._statistics_samples = count
        shown = [key for key in self.quantities if key in self._plotted]
        if self._plots_built and self.isVisible():
            for key in shown:
                values = samples[stability.sample_key(key)]
                if units[key] == "µm" and self._pixel_size_um is not None:
                    # Grow geometrically, as for the raw run history. The pitch
                    # stays fixed throughout the run.
                    buffer = self._scaled.get(key)
                    if buffer is None or buffer.size < count:
                        larger = np.empty(max(2048, 2 * count))
                        if buffer is not None:
                            larger[:start] = buffer[:start]
                        else:
                            larger[:start] = values[:start] * self._pixel_size_um
                        self._scaled[key] = buffer = larger
                    buffer[start:count] = converted[key]
                    values = buffer[:count]
                if key in stability.RELATIVE:
                    values = values - self._statistics.mean(key)
                self._plots[key].update_plot(samples["t"], values)
        else:
            self._scaled.clear()
        self.stats_label.setText(
            stability.statistics_text(self._statistics.rows(units, shown))
        )

    def _back_up(self) -> None:
        if self._backup is None or (
            self._backup_job is not None and not self._backup_job.done()
        ):
            return  # a slow disk: the next one writes all samples since the last
        self._next_backup = time.perf_counter() + BACKUP_PERIOD_S
        samples = self.run.series(stability.sample_key(k) for k in self.quantities)
        self._backup_job = self._save_executor.submit(self._backup.write, samples)

    def _finish(self, series: dict[str, np.ndarray], units: dict[str, str]) -> None:
        self.start_button.widget.setText(START_RUN_TEXT)
        self.progress_label.setText("finished" if self.run.completed else "stopped")
        if not len(series["t"]) or self._target is None:
            return
        self._save_job = self._save_executor.submit(
            _save_run,
            self._target,
            series,
            units,
            self.run.start_time,
            self._backup,
            notify=self.run.completed,  # stopped by hand: the user is there already
        )
        self._save_job.add_done_callback(lambda _: self.files_finished.emit())
        missing = [
            stability.LABELS[key]
            for key in self.quantities
            if not np.isfinite(series[key]).any()
        ]
        if missing:
            log.warning(
                f"No values for {', '.join(missing)} "
                "(fit quantities need the Gaussian fit to succeed)"
            )

    def _update_titles(self):
        if not self._plots_built:
            return
        pixel = self._settings.pixel_size_um
        if self._was_running:
            pixel = self._pixel_size_um  # the run keeps the size it started with
        for key, label, unit in stability.QUANTITIES:
            if unit == stability.LENGTH:
                unit = "µm" if pixel else "px"
            change = " − mean" if key in stability.RELATIVE else ""
            title = f"{label}{change}" + (f" [{unit}]" if unit else "")
            self._plots[key].plot_item.setTitle(title, size="9pt")


class HeightMapPanel(QWidget):
    """Rotatable 3-D height map of the ROI in the same colors as the image.

    Drawn on the graphics card with ``pyqtgraph.opengl`` (needs PyOpenGL; without it the
    panel says so). Left drag rotates, right drag or the wheel zooms, middle drag (or
    Ctrl+left drag) moves. Updates pause while you drag. ``rate_selector`` limits the
    redraw rate, and the surface uses at most ``detail_selector`` points per side.
    """

    install_requested = Signal()

    DEFAULT_GRID = 500  # points per side; about 30 ms of GUI time per redraw
    BOX_HEIGHT = 0.75  # z axis length relative to the longer image side
    DEFAULT_VIEW = (30.0, -60.0)  # elevation, azimuth [°]
    CANVAS_TIP = (
        "Left drag: rotate | right drag or wheel: zoom | middle or Ctrl+left drag: "
        "move | right-click or double-click: plot settings"
    )

    def __init__(self, on_fit_change: Callable[[bool], object] | None = None) -> None:
        super().__init__()
        self.setObjectName("height_map_limits")
        self._dragging = False
        self._plot_popup: QMenu | None = None
        self._right_click_origin: QPointF | None = None
        self._shape: tuple[int, int] | None = None
        self._columns = np.arange(2)
        self._rows = np.arange(2)
        self._heights: np.ndarray | None = None  # percent, rows x columns
        self._colors: np.ndarray | None = None  # RGBA per grid point
        self._fixed_height_limits: list[float | None] = [None, None]
        self._auto_height_limits = (0.0, 1.0)
        self.height_limits = (0.0, 1.0)
        self._palette_name = ""
        self._lut = np.zeros((256, 4), dtype=np.float32)  # RGBA
        self._fit_segments = np.empty((0, 2, 3))  # image pixels, percent
        self._fit_above = np.empty(0, dtype=bool)
        self._fit_central = np.empty(0, dtype=bool)  # segments through the fit center
        self._contour_segments = np.empty((0, 2, 3))  # image pixels, percent
        self._contour_colors = np.empty((0, 4))  # RGBA (0..1) per segment
        self._axes_key: tuple[int, int, float, float, str] | None = None
        self._text: QColor | None = None  # axis text color, from apply_theme
        self.view_angles = self.DEFAULT_VIEW
        self.axis_visible = {"x": True, "y": True, "z": True}

        # The 3D view itself is built when the panel is first shown (load_3d_view):
        # OpenGL costs start-up time and memory that most sessions never need.
        self._gl: ModuleType | None = None  # src.gui.height_map_gl, once loaded
        self._gl_view: HeightMapView | None = None
        self._items: GLItems | None = None
        self._3d_view_loaded = False
        self.canvas = QWidget()
        self._prepare_canvas(self.canvas)
        self._input: QWidget | QWindow = self.canvas
        self._input.installEventFilter(self)
        # Some drivers (e.g. laptops on battery) cap OpenGL at 30 FPS and block the GUI
        # while they wait: never queue a new surface before the last one is on screen.
        self._frame_pending_since: float | None = None
        self.rate_selector = FloatSelector(
            start_value=round(1 / config.HEIGHT_MAP_REFRESH_S, 1),
            min_float=0,
            max_float=240,
            decimals=1,
            label="Max FPS",
        )
        self.rate_selector.widget.setSpecialValueText("Unlimited")
        self.redraw_fps_label = LiveLabel("FPS: —")
        self.redraw_fps_label.setToolTip("New surfaces drawn per second")
        self._redraws = 0  # since the shown rate was measured
        self._redraws_since = time.monotonic()
        self._redraw_rate_timer = QTimer(self, interval=1000)
        self._redraw_rate_timer.timeout.connect(self._show_redraw_rate)
        self.rate_selector.setObjectName("height_map_redraw_fps")
        self.rate_selector.setToolTip(
            "Redraw limit for the live surface (0 = unlimited). Lower it if the window "
            "feels slow."
        )
        self.detail_selector = IntSelector(
            self._on_detail_change, self.DEFAULT_GRID, 30, 500, 10, "Detail"
        )
        self.detail_selector.setObjectName("height_map_detail")
        self.detail_selector.setToolTip(
            "Most surface points per side. A smaller region is drawn pixel by pixel."
        )

        # separate view buttons when the row has room, else one "View" menu
        view_selector = ButtonsOrMenu(
            "View",
            (
                (name, partial(self._set_view, elev, azim), direction)
                for name, elev, azim, direction in (
                    ("Front", 0, -90, "Look from negative y at the x–power plane"),
                    ("Back", 0, 90, "Look from positive y at the x–power plane"),
                    ("Left", 0, 180, "Look from negative x at the y–power plane"),
                    ("Right", 0, 0, "Look from positive x at the y–power plane"),
                    ("Top", 90, -90, "Look straight down at the x–y image plane"),
                )
            ),
        )
        self.view_buttons = view_selector.buttons
        views = ScrollingRow(more_menu=False)  # Options has the optional ones
        views.addWidget(view_selector)
        self.match_full_colors = Checkbox(
            label="Match Full Image colors", start_value=True
        )
        self.match_full_colors.setObjectName("height_map_match_full_colors")
        self.match_full_colors.setToolTip(
            "Use the full image color limits so the same signal has the same color in both views."
        )
        self.show_fit = Checkbox(on_fit_change, "Gaussian fit", start_value=True)
        self.show_fit.setObjectName("height_map_show_gaussian")
        self.show_fit.setToolTip(
            "Draw the fitted Gaussian over the measured surface to compare their shapes."
        )
        self.show_contours = Checkbox(
            lambda _value: self._draw_contours(), "Beam contours", start_value=True
        )
        self.show_contours.setObjectName("height_map_show_contours")
        self.show_contours.setToolTip(
            "Draw the measured beam contours that are on in the image on the surface, "
            "in the same colors."
        )
        self.depth_colors = Checkbox(
            lambda _value: self._draw_fit_wire(),
            label="Distinguish below surface",
            start_value=True,
        )
        self.depth_colors.setObjectName("height_map_depth_colors")
        self.depth_colors.setToolTip(
            "White above the measured surface. Black below it, drawn through the surface. "
            "The lines through the center are magenta, darker below."
        )
        self.shading = Checkbox(
            lambda _value: self._draw_surface(), label="Shading", start_value=True
        )
        self.shading.setObjectName("height_map_shading")
        self.shading.setToolTip(
            "Light the surface from the upper left so slopes and small bumps stand out."
        )
        for control in (
            self.match_full_colors, self.show_fit, self.show_contours,
            self.depth_colors, self.shading,
        ):  # fmt: skip
            control.setParent(self)
            control.hide()
        self.options_button = QPushButton("Options")
        self.options_button.setToolTip(
            "Colors, fit, shading, height limits, detail and redraw rate of the 3D view.\n"
            + self.CANVAS_TIP
        )
        views.addWidget(self.options_button)
        views.row.addStretch()  # a wider rate moves nothing else
        views.addWidget(self.redraw_fps_label)
        for selector in (self.rate_selector, self.detail_selector):
            selector.setSizePolicy(
                QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Preferred
            )
            views.addWidget(selector, optional=True)
        self.height_locks = []
        self.height_fields = []
        for index, name in enumerate(("min", "max")):
            lock = QCheckBox(f"Fix {name} [%]", self)
            lock.hide()
            lock.setToolTip(
                f"Keep the current height {name}; then edit its value if needed."
            )
            lock.toggled.connect(partial(self._toggle_height_limit, index))
            field = FloatSelector(
                partial(self._edit_height_limit, index),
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
        layout.addWidget(views)
        layout.addWidget(self.canvas, 1)
        self._set_view(*self.DEFAULT_VIEW)
        self.apply_theme()

    def load_3d_view(self) -> None:
        """Build the 3D view in place of the empty canvas; later calls do nothing.

        Imports OpenGL (about 0.6 s). Without PyOpenGL or a usable OpenGL display, the
        canvas explains that instead.
        """
        if self._3d_view_loaded:
            return
        self._3d_view_loaded = True
        module = _gl_module()
        if module is not None and _opengl_works():
            view = module.make_view(self.BOX_HEIGHT)
            canvas = QWidget.createWindowContainer(view, self)
        else:  # no driver: e.g. Remote Desktop without a graphics driver, offscreen
            view = None
            canvas = _missing_gl_widget(
                self.install_requested.emit if module is None else None
            )
        self._prepare_canvas(canvas)
        layout = self.layout()
        if layout is not None:
            layout.replaceWidget(self.canvas, canvas)
        self._input.removeEventFilter(self)
        self.canvas.deleteLater()
        self.canvas = canvas
        # mouse events go to the GL window itself, not to its container widget
        self._input = view if view is not None else canvas
        self._input.installEventFilter(self)
        if module is not None and view is not None:
            self._gl = module
            self._gl_view = view
            self._items = module.GLItems(view)
            view.frameSwapped.connect(self._on_frame_swapped)
        self._set_view(*self.view_angles)
        self.apply_theme()
        self._draw_surface()
        self._draw_contours()
        self._draw_fit_wire()

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        self._redraws, self._redraws_since = 0, time.monotonic()
        self._redraw_rate_timer.start()

    def hideEvent(self, event: QHideEvent) -> None:
        super().hideEvent(event)
        self._redraw_rate_timer.stop()
        self.redraw_fps_label.setText("FPS: —")

    def set_plot_popup(self, menu: QMenu) -> None:
        self._plot_popup = menu
        self.options_button.setMenu(menu)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if watched is self._input:
            kind = event.type()
            if kind == QEvent.Type.MouseButtonPress:
                self._set_dragging(True)
            elif kind == QEvent.Type.MouseButtonRelease:
                self._set_dragging(False)
        popup = self._plot_popup
        if (
            watched is self._input
            and popup is not None
            and isinstance(event, QMouseEvent)
        ):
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
                    QTimer.singleShot(0, lambda: popup.popup(point))
            elif (
                kind == QEvent.Type.MouseButtonDblClick
                and event.button() == Qt.MouseButton.LeftButton
            ):
                popup.popup(event.globalPosition().toPoint())
                return True
        return super().eventFilter(watched, event)

    def update_map(
        self,
        frame: np.ndarray | None,
        limits: tuple[float, float],
        colormap: str,
        to_percent: Callable[[np.ndarray], ArrayLike],
        *,
        fit: FitResult | None = None,
        origin: tuple[int, int] = (0, 0),
        contours: Sequence[tuple[tuple[int, int, int], np.ndarray]] = (),
    ) -> None:
        """Show a new surface; does nothing while the view is dragged.

        Parameters
        ----------
        frame
            The ROI (raw values).
        limits
            The image's color map limits.
        colormap
            Name of the color map.
        to_percent
            Converts raw values to signal [%].
        fit
            Gaussian fit in pixels of the whole image; None hides its lines.
        origin
            Column and row of the ROI in the whole image, for ``fit``.
        contours
            (RGB color, OpenCV contour in ROI pixels) of each beam contour.
        """
        if self._dragging or frame is None or min(np.shape(frame)[:2], default=0) < 2:
            return
        if frame.shape != self._shape:
            height, width = frame.shape
            self._columns = np.linspace(
                0, width - 1, min(width, self.detail_selector.get()), dtype=int
            )
            self._rows = np.linspace(
                0, height - 1, min(height, self.detail_selector.get()), dtype=int
            )
            self._shape = frame.shape
        z = np.asarray(frame[np.ix_(self._rows, self._columns)], dtype=np.float64)
        self._heights = np.asarray(to_percent(z), dtype=np.float64)
        if colormap != self._palette_name:
            self._lut = np.ones((256, 4), dtype=np.float32)
            self._lut[:, :3] = colormap_lut(colormap)[:, 0] / 255.0
            self._palette_name = colormap
        low, high = limits
        normalized = np.clip((z - low) / max(high - low, 1e-12), 0, 1)
        normalized = np.nan_to_num(normalized)
        levels = normalized * (len(self._lut) - 1)
        if colormap != "Default":
            levels = np.round(levels)
        self._colors = self._lut.take(colormap_indices(levels, colormap), axis=0)

        width, height = int(self._columns[-1]), int(self._rows[-1])
        self._fit_segments, self._fit_above, self._fit_central = _gaussian_fit_wire(
            fit, origin, z, self._columns, self._rows, to_percent,
            (0, width), (0, height),
        )  # fmt: skip
        self._contour_segments, self._contour_colors = _contours_on_surface(
            contours, self._heights, self._columns, self._rows
        )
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
        self._redraws += 1

    @property
    def dragging(self) -> bool:
        """A mouse button is held on the 3D view (rotating, zooming or moving)."""
        return self._dragging

    @property
    def ready_for_frame(self) -> bool:
        """False while the previous surface still waits to be shown (at most 1 s)."""
        since = self._frame_pending_since
        return (
            since is None
            or not self.canvas.isVisible()
            or time.monotonic() - since > 1.0  # no frame came: don't stall for good
        )

    def paint_3d_into(self, image: QImage, ancestor: QWidget) -> None:
        """Draw the 3D view into ``image``, a grab of ``ancestor``.

        Widget grabs leave the separate OpenGL window of the 3D view empty.
        """
        if (
            self._gl_view is None
            or not self.canvas.isVisible()
            or not ancestor.isAncestorOf(self.canvas)
        ):
            return
        target = QRectF(
            self.canvas.mapTo(ancestor, QPoint(0, 0)), QSizeF(self.canvas.size())
        )
        painter = QPainter(image)
        painter.drawImage(target, self._gl_view.grabFramebuffer())
        painter.end()

    def get_saved_state(self):
        return self._fixed_height_limits.copy()

    def restore_saved_state(self, limits: Sequence[float | None]) -> None:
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

    def _show_redraw_rate(self) -> None:
        now = time.monotonic()
        rate = self._redraws / max(now - self._redraws_since, 1e-3)
        self._redraws, self._redraws_since = 0, now
        self.redraw_fps_label.setText(f"FPS: {rate:.0f}")

    # --- height limits ---

    def _on_detail_change(self, _points: int) -> None:
        self._shape = None  # new grid with the next frame

    def _toggle_height_limit(self, index: int, fixed: bool) -> None:
        self._fixed_height_limits[index] = self.height_limits[index] if fixed else None
        self.height_fields[index].setEnabled(fixed)
        self._apply_height_limits()

    def _edit_height_limit(self, index: int, value: float) -> None:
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
        self._draw_contours()
        self._draw_fit_wire()
        self._draw_axes()

    # --- drawing ---

    def _to_world(
        self, x: ArrayLike, y: ArrayLike, height: ArrayLike
    ) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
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
        # single precision from here on, like the graphics card: half the time
        x, y, z = (
            values.astype(np.float32)
            for values in self._to_world(
                self._columns, self._rows, np.nan_to_num(self._heights)
            )
        )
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

    def _draw_contours(self) -> None:
        if self._items is None:
            return
        shown = self.show_contours.get() and len(self._contour_segments)
        self._items.contours.setVisible(bool(shown))
        if shown:
            points = np.column_stack(
                self._to_world(*self._contour_segments.reshape(-1, 3).T)
            )
            points[:, 2] += _CONTOUR_LIFT * self.BOX_HEIGHT  # clear of the surface
            self._items.contours.setData(
                pos=points, color=self._contour_colors.repeat(2, axis=0)
            )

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
        central = self._fit_central[visible]
        center_color = np.array((*config.FIT_CENTER_COLOR_3D, 255)) / 255
        for item, part, color, center in (
            (self._items.wire, above, (1, 1, 1, 1), center_color),
            (self._items.hidden_wire, ~above, (0, 0, 0, 1), center_color * _BELOW),
        ):
            points = segments[part].reshape(-1, 3)
            if not len(points):
                item.setData(pos=np.zeros((0, 3)))
                continue
            colors = np.where(central[part][:, None], center, color).repeat(2, axis=0)
            item.setData(pos=np.column_stack(self._to_world(*points.T)), color=colors)
        # without the distinction, every line stays visible through the surface
        self._items.wire.setGLOptions(
            "opaque"
            if self.depth_colors.get() or self._gl is None
            else self._gl.ALWAYS_ON_TOP
        )

    def _draw_axes(self):
        """Floor grid, axis lines, tick labels and titles (rebuilt only on changes)."""
        if self._items is None or self._text is None:  # no theme colors yet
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
        grid: list[tuple[_Point3, _Point3]] = []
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
        labels: dict[str, list[_Label]] = {
            "x": [],
            "y": [],
            "z": [],
        }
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

    def _set_view(self, elev: float, azim: float) -> None:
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
            axis: self._dragging or not edge_on for axis, edge_on in collapsed.items()
        }
        if self._items is not None:
            self._items.show_labels(self.axis_visible)

    def _on_frame_swapped(self):
        self._frame_pending_since = None

    def _prepare_canvas(self, canvas: QWidget) -> None:
        canvas.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        canvas.setMinimumSize(100, 100)

    def _set_dragging(self, dragging: bool) -> None:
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

    COLUMNS = ("Position [mm]", "D4σ 1", "D4σ 2", "Angle [°]", "Image", "Notes")
    NOTES_COLUMN = 5
    COLORS = ("#d627cf", "#17becf")
    #: the fitted curves continue this fraction of the measured range on both sides
    CURVE_MARGIN = 0.15
    #: a point whose raw peak inside the ROI reaches this is refused (clipped widths)
    SATURATION_PERCENT = 99.0
    CAPTURE_TIMEOUT_S = 10.0  # plus twice the expected averaging time

    def __init__(self, settings: Settings, acquisition: AcquisitionLoop) -> None:
        super().__init__()
        self._settings = settings
        self._acquisition = acquisition
        self.points: list[m2.M2Point] = []
        self.fits: dict[str, m2.CausticFit | None] = dict.fromkeys(m2.IMAGE_AXES)
        self.beam_angle_deg: float | None = None  # common axis angle in beam-axes mode
        self._session_dir: Path | None = None
        self._session_name = "m2.csv"
        self._imported = False
        self._pending: FrameCapture | None = None  # being collected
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
        self.beam_axes_checkbox = Checkbox(self._refit, "Beam axes", start_value=False)
        self.beam_axes_checkbox.setObjectName("m2_beam_axes")
        self.beam_axes_checkbox.setToolTip(
            "For tilted elliptical beams: measure along the beam's own principal axes "
            "(one common angle for all points) instead of horizontal/vertical"
        )
        self.capture_button = Button(self.capture, "Capture Point")
        self.capture_button.setToolTip(
            "Measure the D4σ diameters at the entered position (inside the ROI if used). "
            "Wait until the button is free again before moving the camera."
        )
        self.remove_button = Button(self.remove_selected, "Remove Selected")
        self.remove_button.setToolTip(
            "Delete the selected points from this measurement and recalculate the fit."
        )
        self.wavelength_selector.setToolTip(
            "Laser wavelength in vacuum, in nm. Changing it recalculates and saves M²."
        )
        self.save_as_button = Button(self.save_as, "Save As…")
        self.save_as_button.setToolTip(
            "Save the points, fit and plot as a new session and continue editing that copy."
        )
        self.calibrate_button = Button(self.apply_calibration, "Apply pixel size…")
        self.calibrate_button.setToolTip(
            "Apply the current pixel size only to points without a saved calibration."
        )
        self.clear_button = Button(self.clear, "New Measurement")
        self.clear_button.setToolTip("Forget all points and start a new session folder")
        self.open_button = Button(self.open_session, "Open…")
        self.open_button.setToolTip(
            "Continue a saved measurement. Edits update the selected CSV, fit and plot."
        )

        self.results_label = LiveLabel()
        self.results_label.setWordWrap(True)
        self.results_label.setFont(QFont("Consolas", 8))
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
        self._legend = self.plot.addLegend(offset=(5, 5))
        self.residual_plot = LivePlot(x_label="Position [mm]", y_label="Fit residual")
        self.residual_plot.setXLink(self.plot)
        for plot in (self.plot, self.residual_plot):  # same width: z axes line up
            plot.getAxis("left").setWidth(56)
        self.residual_plot.addLine(y=0, pen=pg.mkPen("#888888", width=1))
        self._markers: list[pg.PlotDataItem] = []
        self._residuals: list[pg.PlotDataItem] = []
        self._curves: list[pg.PlotDataItem] = []
        self._zr_regions: list[pg.LinearRegionItem] = []
        self._waists: list[pg.PlotDataItem] = []
        for symbol, color in zip(("o", "t"), self.COLORS, strict=True):
            style = {"pen": None, "symbol": symbol, "symbolSize": 8,
                     "symbolPen": None, "symbolBrush": color}  # fmt: skip
            self._markers.append(self.plot.plot([], [], **style))
            self._residuals.append(self.residual_plot.plot([], [], **style))
            self._curves.append(self.plot.plot([], [], pen=pg.mkPen(color, width=1.5)))
            region = pg.LinearRegionItem(
                movable=False, brush=pg.mkBrush(QColor(color).red(),
                QColor(color).green(), QColor(color).blue(), 28),
                pen=pg.mkPen(None),
            )  # fmt: skip
            region.setZValue(-10)
            region.setToolTip("Waist ± Rayleigh length of this axis")
            region.hide()
            self.plot.addItem(region)
            self._zr_regions.append(region)
            waist = self.plot.plot(
                [], [], pen=None, symbol="star", symbolSize=14,
                symbolPen=pg.mkPen("k", width=0.5), symbolBrush=color,
            )  # fmt: skip
            self._waists.append(waist)
        self.plots = QSplitter(Qt.Orientation.Vertical)
        self.plots.setObjectName("m2_plot_splitter")
        self.plots.setMinimumSize(120, 150)  # also the size of the saved m2_plot.png
        self.plots.addWidget(self.plot)
        self.plots.addWidget(self.residual_plot)
        self.plots.setStretchFactor(0, 3)
        self.plots.setStretchFactor(1, 1)

        controls = ScrollingRow()  # one row saves height
        for widget in (
            self.position_selector, self.step_selector, self.capture_button,
            self.wavelength_selector, self.frames_selector, self.save_image_checkbox,
            self.beam_axes_checkbox, self.remove_button, self.clear_button,
            self.open_button, self.save_as_button, self.calibrate_button,
        ):  # fmt: skip
            needed = widget in (self.position_selector, self.capture_button)
            controls.addWidget(widget, optional=not needed)
        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setObjectName("m2_splitter")
        splitter.addWidget(self.table)
        splitter.addWidget(self.plots)
        splitter.setStretchFactor(1, 2)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.addWidget(controls)
        layout.addWidget(self.results_label)
        layout.addWidget(splitter, 1)
        self._refresh()

    @property
    def capturing(self) -> bool:
        return self._pending is not None

    def capture(self) -> None:
        """Start averaging frames for a point at the entered position."""
        if self.capturing or not self.capture_button.isEnabled():
            return
        if not self._acquisition.camera.connected:
            log.log(PROBLEM, "Connect a camera first")
            return
        settings = self._settings
        orientation = (int(settings.rotation_deg) % 360, bool(settings.mirror))
        if self.points and any(
            (p.rotation_deg, p.mirror) != orientation for p in self.points
        ):
            log.log(
                PROBLEM,
                "M² point not taken: rotation/mirror changed since the first "
                "point (horizontal/vertical would swap). Change it back or start a new "
                "measurement.",
            )
            return
        z = self.position_selector.get()
        same = self._point_number_at(z)
        if same and not self._confirm(
            "Same position",
            f"Point {same} is already at {z:g} mm. Did you move the camera?\n\n"
            "Capture anyway (a repeated measurement)?",
        ):
            return
        if self._session_dir is None:
            try:
                self._session_dir = _new_m2_folder()
            except OSError as error:
                log.log(PROBLEM, f"Could not create the M² measurement folder: {error}")
                return
        path = (
            self._session_dir / f"z_{z:+.3f}mm"
            if self.save_image_checkbox.get()
            else None
        )
        frames = self.frames_selector.get()
        camera = self._acquisition.camera.camera
        self._pending_context = _CaptureContext(
            z,
            settings.roi_rect if settings.use_roi else None,
            settings.pixel_size_um,
            *orientation,
            exposure=settings.exposure,
            exposure_unit=getattr(camera, "exposure_unit", None) or "",
            gain=settings.gain,
            gain_unit=getattr(camera, "gain_unit", None) or "",
        )
        self._pending = self._acquisition.request_frame_capture(frames, path)
        fps = self._acquisition.fps or 1.0
        self._capture_deadline = (
            time.monotonic() + self.CAPTURE_TIMEOUT_S + 2 * frames / fps
        )
        self.capture_button.start_running_appearance("Capturing...")
        self._watchdog.start()

    def cancel_capture(self, reason: str = "") -> None:
        if self._pending is None:
            return
        self._acquisition.cancel_frame_capture()
        self._end_capture()
        if reason:
            log.log(PROBLEM, f"M² capture cancelled: {reason}")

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
        self._session_name = "m2.csv"
        self._imported = False
        self._refresh()

    def open_session(self, path: str | Path | None = None) -> None:
        """Load a saved ``m2.csv``; new points are added to that session."""
        if path is None:
            if self.points and not self._confirm(
                "Open M² measurement", "Replace the points shown?"
            ):
                return
            start = captures_folder() / "m2"
            path, _ = QFileDialog.getOpenFileName(
                self, "Open M² measurement", str(start), "M² points (*.csv)"
            )
            if not path:
                return
        path = Path(path)
        try:
            points, wavelength = m2.load_csv(path)
            beam_axes = m2.saved_beam_axes(path)
        except (OSError, ValueError, KeyError) as error:
            log.log(PROBLEM, f"Could not open {path}: {error}")
            return
        self.cancel_capture()
        self.points = sorted(points, key=lambda p: p.z_mm)
        self._session_dir = path.parent
        self._session_name = path.name
        self._imported = True
        if beam_axes is not None:
            self.beam_axes_checkbox.set(beam_axes)
        if wavelength is not None:
            self.wavelength_selector.set(wavelength)
        self._refresh()

    def save_as(self) -> None:
        """Continue editing a separate copy of the current measurement."""
        name, _ = QFileDialog.getSaveFileName(
            self,
            "Save M² measurement as",
            str((self._session_dir or captures_folder()) / "m2_copy.csv"),
            "M² points (*.csv)",
        )
        if not name:
            return
        path = Path(name)
        if path.suffix.lower() != ".csv":
            path = path.with_name(path.name + ".csv")
            if path.exists() and not self._confirm(
                "Replace measurement", f"Replace {path.name}?"
            ):
                return
        if any(
            path.with_name(path.stem + suffix).exists()
            for suffix in ("_fit.csv", "_plot.png")
        ) and not self._confirm(
            "Replace companion files",
            f"Replace the existing fit or plot for {path.name}?",
        ):
            return
        if self._save(path):
            self._session_dir = path.parent
            self._session_name = path.name

    def apply_calibration(self) -> None:
        """Fill only missing scales after confirming the proposed calibration."""
        pitch = self._settings.pixel_size_um
        if not pitch:
            log.log(PROBLEM, "Set a pixel size in the camera sidebar first.")
            return
        camera = self._acquisition.camera.camera
        source = camera.description if camera else "current camera settings"
        if self._confirm(
            "Apply pixel size",
            f"Use {pitch:g} µm/px from {source} for all uncalibrated points?",
        ):
            self.points = [
                p if p.pixel_size_um else replace(p, pixel_size_um=pitch)
                for p in self.points
            ]
            self._refresh(save=True)

    def refresh(self) -> None:
        """Redraw, e.g. after the pixel size changed."""
        self._refresh(save=bool(self.points) and not self._imported)

    @Slot(object)
    def on_capture_finished(self, result: FrameCaptureResult) -> None:
        if result.request is not self._pending:
            return  # cancelled or from an older capture
        context = self._pending_context
        self._end_capture()
        if context is None or result.frame is None or result.raw_peak is None:
            log.log(PROBLEM, f"M² point not taken: {result.error}")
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
            log.log(PROBLEM, "M² point not taken: no beam found in the ROI")
            return
        peak_percent = float(result.scale.to_percent(float(np.max(peak))))
        if peak_percent >= self.SATURATION_PERCENT:
            log.log(
                PROBLEM,
                f"M² point not taken: saturated ({peak_percent:.1f} % in the "
                "ROI). Reduce exposure or incident light.",
            )
            return
        z = context.z
        notes = m2.aperture_notes(moments, crop.shape)
        if not result.background_subtracted:
            notes.append("no background subtracted")
        same = self._point_number_at(z)
        if same:
            notes.append(f"same z as point {same}")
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
            d_major_px=moments.d_major,
            d_minor_px=moments.d_minor,
            angle_deg=float(np.rad2deg(moments.angle_rad)),
            exposure=context.exposure
            if result.controls is None
            else result.controls.get("exposure"),
            exposure_unit=context.exposure_unit,
            gain=context.gain
            if result.controls is None
            else result.controls.get("gain"),
            gain_unit=context.gain_unit,
            roi=" ".join(map(str, context.roi)) if context.roi else "",
            background_subtracted=bool(result.background_subtracted),
            raw_peak_percent=peak_percent,
        )
        if notes:
            log.warning(f"M² point at {z:g} mm: {point.notes}")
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

    def _point_number_at(self, z: float) -> int | None:
        """Table row number (from 1) of a point at ``z``, None if there is none."""
        return next(
            (row for row, p in enumerate(self.points, 1) if abs(p.z_mm - z) < 1e-9),
            None,
        )

    def _confirm(self, title: str, text: str) -> bool:
        answer = QMessageBox.question(self, title, text)
        return answer == QMessageBox.StandardButton.Yes

    # --- results ---

    def _refit(self, *_):
        self._refresh(save=bool(self.points))

    def _on_item_changed(self, item: QTableWidgetItem) -> None:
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

    def _refresh(self, save: bool = False) -> None:
        pixel_size = self._settings.pixel_size_um
        if pixel_size and not self._imported:  # points captured in this session
            self.points = [
                p if p.pixel_size_um else replace(p, pixel_size_um=pixel_size)
                for p in self.points
            ]
        points = self.points
        in_um = bool(points) and all(p.pixel_size_um for p in points)
        unit = "µm" if in_um else "px"
        z = np.array([p.z_mm for p in points], dtype=np.float64)
        axes, widths_px = self._axis_widths()
        scale = np.array(
            [p.pixel_size_um if in_um else 1.0 for p in points], dtype=np.float64
        )
        diameters = {axis: w * scale for axis, w in zip(axes, widths_px, strict=True)}
        wavelength = self.wavelength_selector.get()
        self.fits = {
            axis: m2.fit_caustic(z, d, wavelength) if in_um else None
            for axis, d in diameters.items()
        }
        self._fill_table(z, diameters, axes, unit)
        self._draw_plot(z, diameters, axes, unit)
        self.results_label.setText(self._results(z, diameters, in_um, wavelength))
        self.calibrate_button.setEnabled(any(not p.pixel_size_um for p in points))
        if save and self._session_dir is not None:
            self._save(self._session_dir / self._session_name)

    def _save(self, path: Path) -> bool:
        try:
            m2.save_csv(
                path,
                self.points,
                self.fits,
                self.wavelength_selector.get(),
                beam_axes=self.beam_axes_checkbox.get(),
            )
        except OSError as error:
            log.error(f"Could not save the M² data: {error}")
            return False
        plot = path.with_name(path.stem + "_plot.png")
        if not self.plots.grab().save(str(plot)):
            log.error(f"Saved {path.name} but could not save the plot to {plot}")
        return True

    def _axis_widths(self) -> tuple[tuple[str, str], list[np.ndarray]]:
        """Axis names and D4σ [px] per point along them (image or beam axes)."""
        points = self.points
        self.beam_angle_deg = (
            m2.beam_axis_angle(points) if self.beam_axes_checkbox.get() else None
        )
        angle = self.beam_angle_deg
        if angle is None:
            return m2.IMAGE_AXES, [
                np.array([p.d_x_px for p in points], dtype=np.float64),
                np.array([p.d_y_px for p in points], dtype=np.float64),
            ]
        pairs = np.array([m2.diameters_along(p, angle) for p in points]).reshape(-1, 2)
        names = (f"Axis {angle:.1f}°", f"Axis {(angle + 90 + 90) % 180 - 90:.1f}°")
        return names, [pairs[:, 0], pairs[:, 1]]

    def _fill_table(
        self,
        z: np.ndarray,
        diameters: dict[str, np.ndarray],
        axes: tuple[str, str],
        unit: str,
    ) -> None:
        self.table.blockSignals(True)
        self.table.setHorizontalHeaderLabels(
            ("Position [mm]", *(f"D4σ {name}" for name in axes), *self.COLUMNS[3:])
        )
        self.table.setRowCount(len(self.points))
        for row, p in enumerate(self.points):
            angle = "" if p.angle_deg is None else f"{p.angle_deg:.1f}"
            for column, text in enumerate(
                (
                    f"{z[row]:g}",
                    *(f"{diameters[axis][row]:.4g} {unit}" for axis in axes),
                    angle,
                    p.image,
                    p.notes,
                )
            ):
                item = QTableWidgetItem(text)
                if column:
                    item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                if column == self.NOTES_COLUMN:
                    item.setToolTip(text)
                self.table.setItem(row, column, item)
        self.table.resizeColumnsToContents()
        self.table.blockSignals(False)

    def _draw_plot(
        self,
        z: np.ndarray,
        diameters: dict[str, np.ndarray],
        axes: tuple[str, str],
        unit: str,
    ) -> None:
        self.plot.setLabel("left", f"D4σ diameter [{unit}]")
        self.residual_plot.setLabel("left", f"Residual [{unit}]")
        self._legend.clear()
        span = np.empty(0)
        if z.size:
            low, high = float(z.min()), float(z.max())
            margin = self.CURVE_MARGIN * max(high - low, 1e-3)
            span = np.linspace(low - margin, high + margin, 300)
        for index, axis in enumerate(axes):
            d, fit = diameters[axis], self.fits[axis]
            self._markers[index].setData(z, d)
            self._legend.addItem(self._markers[index], axis)
            region, waist = self._zr_regions[index], self._waists[index]
            if fit is None or not span.size:
                self._curves[index].setData([], [])
                self._residuals[index].setData([], [])
                waist.setData([], [])
                region.hide()
                continue
            self._curves[index].setData(span, fit.diameter_um(span))
            self._residuals[index].setData(z, d - fit.diameter_um(z))
            z0, z_r = fit.waist_position_mm, fit.rayleigh_length_mm
            waist.setData([z0], [fit.waist_diameter_um])
            waist.setToolTip(
                f"{axis} waist: d0 = {fit.waist_diameter_um:.4g} µm at z0 = {z0:.4g} mm"
            )
            region.setRegion((z0 - z_r, z0 + z_r))
            region.show()

    def _results(
        self,
        z: np.ndarray,
        diameters: dict[str, np.ndarray],
        in_um: bool,
        wavelength: float,
    ) -> str:
        points = self.points
        if not points:
            return "Enter the position, then capture a point."
        if not in_um:
            return "Set the camera pixel size, then choose Apply pixel size to calibrate missing points."
        if self.beam_axes_checkbox.get() and self.beam_angle_deg is None:
            if any(p.angle_deg is None for p in points):
                return (
                    "Beam axes need the principal axes of every point (points from "
                    "older files have none). Showing horizontal/vertical.\n"
                    + m2.results_text(self.fits, z, len(points), diameters)
                )
            prefix = "The beam is round: horizontal/vertical shown.\n"
        elif self.beam_angle_deg is not None:
            prefix = f"Beam axes at {self.beam_angle_deg:.1f}° (counter-clockwise).\n"
            twist = m2.axis_twist_deg(points, self.beam_angle_deg)
            if twist > m2.AXIS_TWIST_WARNING_DEG:
                prefix += (
                    f"The axes turn by up to {twist:.0f}° along z (general "
                    "astigmatism?): one common angle is only approximate.\n"
                )
        else:
            prefix = ""
        notes = m2.outlier_notes(self.fits, z, diameters, wavelength)
        return "\n".join(
            [prefix + m2.results_text(self.fits, z, len(points), diameters), *notes]
        )


# --- Private helpers ---


def _default_target() -> tuple[Path, Overwrite]:
    stamp = f"{datetime.now():%Y-%m-%d_%H-%M-%S}"
    return captures_folder() / LONG_TERM_FOLDER / f"long_term_{stamp}", False


class _RunBackup:
    """Samples of a running long-term run on disk, in case the app never finishes it.

    Used only from the thread that saves runs.
    """

    def __init__(
        self,
        base: Path,
        quantities: tuple[str, ...],
        pixel_size_um: float | None,
        start_time: float,
    ) -> None:
        self._base = base.with_name(base.name + "_unfinished")
        self._quantities = quantities
        self._pixel_size_um = pixel_size_um
        self._start_time = start_time
        self._path: Path | None = None
        self._written = 0  # samples
        self._warned = False

    def write(self, samples: Mapping[str, np.ndarray]) -> None:
        """Append those of all ``samples`` so far that are not in the file yet."""
        new = {key: values[self._written :] for key, values in samples.items()}
        self._append(*stability.convert(new, self._quantities, self._pixel_size_um))

    def write_converted(
        self, series: Mapping[str, np.ndarray], units: Mapping[str, str]
    ) -> None:
        """Like `write` with the results of ``stability.convert``."""
        self._append(
            {key: values[self._written :] for key, values in series.items()}, units
        )

    def _append(
        self, series: Mapping[str, np.ndarray], units: Mapping[str, str]
    ) -> None:
        if not len(series["t"]):
            return
        try:
            if self._path is None:  # never replaces the file of an earlier crash
                self._path = unique_path(self._base, ".csv", False, ())
            stability.append_csv(self._path, series, units, self._start_time)
        except OSError as error:  # tried again with the next samples
            if not self._warned:
                log.warning(f"Could not write the unfinished long-term run: {error}")
            self._warned = True
            return
        self._written += len(series["t"])

    def remove(self) -> None:
        """Delete the file, once the run is saved."""
        if self._path is None:
            return
        try:
            self._path.unlink(missing_ok=True)
        except OSError as error:
            log.warning(f"Could not delete {self._path}: {error}")


def _save_run(
    target: tuple[Path, Overwrite],
    series: dict[str, np.ndarray],
    units: dict[str, str],
    start_time: float,
    backup: _RunBackup | None,
    *,
    notify: bool,
) -> None:
    """Write a finished run to ``target`` (path without ending, overwrite).

    ``backup`` is deleted, or gets the remaining samples if writing fails.
    """
    base, overwrite = target
    try:
        path = stability.save_csv(
            unique_path(base, ".csv", overwrite, ("_stats.csv",)),
            series,
            units,
            stability.statistics(series, units),
            start_time,
            overwrite,
        )
    except OSError as error:
        log.error(f"Could not save the long-term run: {error}")
        if backup is not None:
            backup.write_converted(series, units)
        return
    except Exception:
        log.exception("Could not save the long-term run")
        return
    if backup is not None:
        backup.remove()
    log.info(f"Saved long-term run {path} (+ _stats.csv)")
    if notify:
        samples = len(series["t"])
        notify_saved(
            "Long-term run finished",
            "1 sample saved" if samples == 1 else f"{samples:,} samples saved",
            path,
        )


@dataclass(frozen=True)
class _CaptureContext:
    """Settings when an M² capture started (they may change while it runs)."""

    z: float
    roi: tuple[int, int, int, int] | None
    pixel_size_um: float | None
    rotation_deg: int
    mirror: bool
    exposure: float | None = None
    exposure_unit: str = ""
    gain: float | None = None
    gain_unit: str = ""


def _gaussian_fit_wire(
    fit: FitResult | None,
    origin: tuple[int, int],
    surface: np.ndarray,
    columns: np.ndarray,
    rows: np.ndarray,
    to_percent: Callable[[np.ndarray], ArrayLike],
    xlim: tuple[float, float],
    ylim: tuple[float, float],
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Line segments of the fit; which are above the surface, and which central."""
    from scipy.ndimage import map_coordinates  # slow to import: only when drawn

    if fit is None or not np.isfinite(fit[:7]).all() or min(fit[3:5]) <= 0:
        return np.empty((0, 2, 3)), np.empty(0, dtype=bool), np.empty(0, dtype=bool)
    amplitude, center_x, center_y, width_x, width_y, angle, offset = fit[:7]
    center_x -= origin[0]
    center_y -= origin[1]
    (x_low, x_high), (y_low, y_high) = xlim, ylim
    x = np.unique(np.append(np.linspace(x_low, x_high, 71), np.clip(center_x, *xlim)))
    y = np.unique(np.append(np.linspace(y_low, y_high, 71), np.clip(center_y, *ylim)))
    x_lines = np.unique(
        np.append(np.linspace(x_low, x_high, 13), np.clip(center_x, *xlim))
    )
    y_lines = np.unique(
        np.append(np.linspace(y_low, y_high, 13), np.clip(center_y, *ylim))
    )
    cos, sin = np.cos(angle), np.sin(angle)

    def grid_segments(horizontal: np.ndarray, vertical: np.ndarray) -> np.ndarray:
        dx, dy = horizontal - center_x, vertical - center_y
        u = (cos * dx + sin * dy) / (width_x / 2)
        v = (cos * dy - sin * dx) / (width_y / 2)
        height = amplitude * np.exp(-2 * (u**2 + v**2)) + offset
        points = np.stack((horizontal, vertical, height), axis=-1)
        return np.stack((points[:, :-1], points[:, 1:]), axis=-2).reshape(-1, 2, 3)

    segments = np.concatenate(
        (
            grid_segments(*np.meshgrid(x, y_lines)),
            grid_segments(*np.meshgrid(x_lines, y, indexing="ij")),
        )
    )
    central = (segments[:, :, 0] == center_x).all(axis=1) | (
        segments[:, :, 1] == center_y
    ).all(axis=1)
    x, y, height = segments.mean(axis=1).T
    within_surface = (
        (x >= columns[0]) & (x <= columns[-1]) & (y >= rows[0]) & (y <= rows[-1])
    )
    measured = map_coordinates(
        surface,
        (
            np.interp(y, rows, np.arange(len(rows))),
            np.interp(x, columns, np.arange(len(columns))),
        ),
        order=1,
    )
    segments[:, :, 2] = to_percent(segments[:, :, 2])
    return segments, ~within_surface | (height >= measured), central


def _contours_on_surface(
    contours: Sequence[tuple[tuple[int, int, int], np.ndarray]],
    heights: np.ndarray,
    columns: np.ndarray,
    rows: np.ndarray,
) -> tuple[np.ndarray, np.ndarray]:
    """Closed outlines as segments at the height of the surface, and their colors."""
    from scipy.ndimage import map_coordinates  # slow to import: only when drawn

    if not contours:
        return np.empty((0, 2, 3)), np.empty((0, 4))
    outlines = [outline.reshape(-1, 2) for _color, outline in contours]
    points = np.concatenate(outlines).astype(np.float64)
    height = map_coordinates(
        np.nan_to_num(heights),
        (
            np.interp(points[:, 1], rows, np.arange(len(rows))),
            np.interp(points[:, 0], columns, np.arange(len(columns))),
        ),
        order=1,
    )
    start = np.column_stack((points, height))
    lengths = [len(outline) for outline in outlines]
    end = np.concatenate(
        [np.roll(part, -1, axis=0) for part in np.split(start, np.cumsum(lengths)[:-1])]
    )
    colors = np.array([(*color, 255) for color, _outline in contours]) / 255
    return np.stack((start, end), axis=1), colors.repeat(lengths, axis=0)


def _clip_wire_heights(
    segments: np.ndarray, low: float, high: float
) -> tuple[np.ndarray, np.ndarray]:
    heights = segments[:, :, 2]
    start, end = heights.T
    visible = (np.maximum(start, end) >= low) & (np.minimum(start, end) <= high)
    clipped = segments[visible].copy()
    delta = clipped[:, 1] - clipped[:, 0]
    z = clipped[:, :, 2].copy()
    capped = np.clip(z, low, high)
    fraction = np.divide(
        capped - z,
        delta[:, 2, None],
        out=np.zeros_like(z),
        where=delta[:, 2, None] != 0,
    )
    clipped += fraction[:, :, None] * delta[:, None, :]
    clipped[:, :, 2] = capped
    return clipped, visible


_CONTOUR_LIFT = 0.015  # of the box height
_BELOW = np.array((0.5, 0.5, 0.5, 1))  # dims a color below the surface
_AMBIENT = 0.4  # brightness of surfaces facing away from the light


def _camera_light(elevation: float, azimuth: float) -> np.ndarray:
    """Unit vector towards a light above and left of the camera (degrees, as GL view)."""
    # azimuth - 90° points to the camera's left; the light sits 35° that way, 30° higher
    elev = np.deg2rad(min(elevation + 30.0, 85.0))
    azim = np.deg2rad(azimuth - 35.0)
    return np.array(
        [np.cos(elev) * np.cos(azim), np.cos(elev) * np.sin(azim), np.sin(elev)]
    )


def _hillshade(
    x: np.ndarray, y: np.ndarray, z: np.ndarray, light: np.ndarray
) -> np.ndarray:
    """Brightness factor (rows, columns): 1 facing ``light``, ``_AMBIENT`` facing away."""
    if len(x) < 2 or len(y) < 2:
        return np.ones_like(z)
    dz_dy, dz_dx = np.gradient(z, y, x)
    # the unit normal (-dz_dx, -dz_dy, 1) / length times the direction of the light
    light_x, light_y, light_z = map(float, light)
    length = np.sqrt(dz_dx * dz_dx + dz_dy * dz_dy + 1.0)
    diffuse = (light_z - light_x * dz_dx - light_y * dz_dy) / length
    return _AMBIENT + (1.0 - _AMBIENT) * np.clip(diffuse, 0.0, 1.0)


def _roi_crop(
    frame: np.ndarray, rect: tuple[int, int, int, int] | None
) -> np.ndarray | None:
    """``frame`` inside the ROI rectangle (x, y, w, h), all of it for ``None``."""
    if rect is None:
        return frame
    x, y, w, h = rect
    height, width = frame.shape[:2]
    x1, y1, x2, y2 = max(0, x), max(0, y), min(width, x + w), min(height, y + h)
    return frame[y1:y2, x1:x2] if x2 > x1 and y2 > y1 else None


def _ticks(low: float, high: float) -> list[float]:
    """About five round tick values within ``low``..``high``."""
    from matplotlib.ticker import MaxNLocator  # slow import: not while starting

    values = MaxNLocator(nbins=5).tick_values(low, high)
    span = max(high - low, 1e-12)
    return [v for v in values if low - 1e-9 * span <= v <= high + 1e-9 * span]


def _format_tick(value: float) -> str:
    # Python formatting: independent of the Qt locale (always a decimal point)
    return f"{value:.4g}"


def _missing_gl_widget(on_install: Callable[[], object] | None) -> QWidget:
    """Placeholder for the 3D view; ``on_install=None``: OpenGL itself is missing."""
    widget = QWidget()
    widget.setObjectName("missing_opengl")
    label = QLabel(
        "The 3D view needs PyOpenGL (pip install PyOpenGL)."
        if on_install is not None
        else "The 3D view needs OpenGL, which this display doesn't provide."
    )
    label.setAlignment(Qt.AlignmentFlag.AlignCenter)
    label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    layout = QVBoxLayout(widget)
    layout.addStretch()
    layout.addWidget(label)
    if on_install is not None:
        button = Button(on_install, "Install PyOpenGL")
        layout.addWidget(button, alignment=Qt.AlignmentFlag.AlignHCenter)
    layout.addStretch()
    return widget


def _gl_module() -> ModuleType | None:
    """src.gui.height_map_gl (the OpenGL part of the 3D view), or None without PyOpenGL."""
    try:
        from src.gui import height_map_gl
    except ImportError:
        return None
    return height_map_gl


def _opengl_works():
    """True if this display can create an OpenGL context."""
    return QOpenGLContext().create()


def _new_m2_folder() -> Path:
    root = captures_folder() / "m2"
    root.mkdir(parents=True, exist_ok=True)
    name = f"m2_{datetime.now():%Y-%m-%d_%H-%M-%S}"
    folder = root / name
    number = 2
    while True:
        try:
            folder.mkdir()
            return folder
        except FileExistsError:
            folder = root / f"{name}_{number}"
            number += 1
