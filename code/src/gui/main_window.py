"""The main window: sidebar settings, live image, power bar, and analysis tabs."""

import logging
import sys
import time
from collections.abc import Callable, Collection, Iterable
from dataclasses import replace
from datetime import datetime
from enum import IntEnum
from functools import partial
from math import ceil, isfinite
from pathlib import Path
from typing import TypeVar

import numpy as np
from cameras import Camera, Source, camera_types, list_sources
from cameras.simulated import SIMULATED_KEY
from numpy.typing import ArrayLike
from PySide6.QtCore import (
    QEvent,
    QLocale,
    QObject,
    QPoint,
    QPointF,
    QRectF,
    Qt,
    QTimer,
    QUrl,
    Slot,
)
from PySide6.QtGui import (
    QAction,
    QCloseEvent,
    QColor,
    QContextMenuEvent,
    QDesktopServices,
    QFont,
    QFontMetrics,
    QIcon,
    QImage,
    QKeySequence,
    QMouseEvent,
    QMoveEvent,
    QPainter,
    QPalette,
    QPen,
    QPixmap,
    QResizeEvent,
    QStandardItemModel,
)
from PySide6.QtWidgets import (
    QApplication,
    QBoxLayout,
    QDockWidget,
    QFileDialog,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QSplitter,
    QStyle,
    QSystemTrayIcon,
    QToolButton,
    QVBoxLayout,
    QWidget,
)
from src import config
from src.analysis import stability
from src.analysis.dead_pixels import (
    displayed_to_raw_pixel,
    find_outlier_pixels,
    raw_to_displayed_pixels,
)
from src.analysis.processing import (
    COLORMAPS,
    ColormapMode,
    PowerScale,
    apply_colormap,
    blend_two_tone_fit_ellipse_inplace,
    colormap_limits,
    colormap_lut,
    draw_fit_guides,
    gaussian_image,
    invert_marker_inplace,
    linearize_two_photon,
    parse_color_to_rgb,
    strip_html,
)
from src.core.acquisition import (
    AcquisitionLoop,
    BackgroundRequest,
    FitLoop,
    MetricsLoop,
)
from src.core.data_log import LOG_METRICS, DataLogger
from src.core.log import PROBLEM
from src.core.packages import PackageInstaller, install_command
from src.core.power import set_windows_awake
from src.core.saving import (
    RecordingFormat,
    SnapshotFormat,
    camera_data_path,
    load_background,
    resolve_save_path,
    save_camera_limits,
    save_dead_pixels,
    saved_path_html,
    strip_ending,
    timestamp,
    unique_path,
)
from src.core.state import AppSignals, FitResult, Settings, SharedData, Status
from src.gui.bottom_bar import (
    BOTTOM_BUTTONS,
    BOTTOM_READOUTS,
    DEFAULT_BOTTOM_READOUTS,
    FIT_BOTTOM_VALUES,
    MODEL_FREE_SIZES,
    READOUT_SEPARATOR,
    BottomReadoutLabel,
    Readout,
    clipped_text,
    readout_segments,
    readout_values,
)
from src.gui.docks import DockWorkspace
from src.gui.image_view import (
    THEME_REFRESH_EVENT_TYPES,
    ImageView,
    XMarkerItem,
    distance_text,
    draw_edge_numbers,
    draw_image_grid,
    draw_image_ruler,
)
from src.gui.panels import HeightMapPanel, M2Panel, StabilityPanel
from src.gui.plots import (
    METRIC_LABELS,
    PLOT_HELP,
    SIZE_PLOT_LABELS,
    LivePlot,
    MetricsTimePlots,
    ProfilePlot,
)
from src.gui.qt_helpers import (
    Button,
    Checkbox,
    CollapsibleSection,
    ColoredProgressBar,
    Dropdown,
    FilePathSelector,
    FloatSelector,
    ImageWindow,
    IntSelector,
    LoopThread,
    RadioButtons,
    ScrollingRow,
    SourceDropdown,
    ValueWidget,
    complete_order,
    edit_item_order,
)

log = logging.getLogger(__name__)

SNAPSHOT_ENDINGS = (
    [fmt.ending for fmt in SnapshotFormat]
    + [fmt.ending for fmt in RecordingFormat]
    + [".csv"]
)
DEFAULT_LOG_METRICS = ("frame_max_percent", "max", "width_um", "fit_x_um", "fit_y_um")
#: how saved files are named when the name is taken (Snapshot section)
FILE_NAMING = {
    "number": "Add a number (_0, _1, …)",
    "time": "Add date and time",
    "replace": "Replace the file",
    "ask": "Ask for a name each time",
}
FIT_METRIC_PLOTS = {"width", "fit_x", "fit_y", "fit_d_short", "fit_d_long"}


class RoiMode(IntEnum):
    """Region the fit, profiles and measurements use (index in the radio buttons)."""

    ROI = 0
    FULL = 1
    ZOOMED = 2  # the visible part of the zoomable full image


MARKER_MODES = ("Manual", "Peak", "Unmovable")  # how the X and the circle move
ROI_MODE_LABELS = (
    (RoiMode.ROI, "ROI"),
    (RoiMode.FULL, "Full"),
    (RoiMode.ZOOMED, "Zoomed"),
)
SHORTCUT_HELP = (
    """<b>Keyboard</b><br>
Ctrl+S: save snapshot<br>
Ctrl+R: start/stop recording<br>
Ctrl+L: start/stop data log<br>
Ctrl+B: take background<br>
Ctrl+P: reset the power bar's peak line<br>
Ctrl+H: show/hide sidebar<br>
Arrow keys: move the selected ROI, X, or circle (Shift: faster)<br>
Shift+Arrow keys: move the focused slider 10 steps<br>
Ctrl+click on the image: mark/unmark a dead pixel<br><br>
<b>Plots</b><br>
"""
    + PLOT_HELP.replace(" | ", "<br>")
    + """<br><br>
Right-click or double-click a plot for its settings. Use A to reset the axes of 2D plots.<br><br>
<b>3D Height Map</b><br>
Left drag rotates, right drag zooms. Front, Back, Left, Right, and Top set the view.<br><br>
<b>Panels</b><br>
Drag a tab out of its strip or drag a panel by its title bar to rearrange the layout.
Drag along the strip to reorder tabs. The minus button on a split panel returns it to the tab strip.
In Metrics, drag plot title bars to rearrange plots and dividers to resize them."""
)


class PowerColumn(QWidget):
    """Power bar with its value. Double click or right click: reset the peak line."""

    def __init__(self, on_reset_peak: Callable[[], object]) -> None:
        super().__init__()
        self._on_reset_peak = on_reset_peak

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        self._on_reset_peak()
        event.accept()

    def contextMenuEvent(self, event: QContextMenuEvent) -> None:
        menu = QMenu(self)
        reset = menu.addAction("Reset peak line (Ctrl+P)")
        if menu.exec(event.globalPos()) is reset:
            self._on_reset_peak()


class MainWindow(ImageWindow):
    def __init__(self, state_file_path: str | Path = config.GUI_STATE_PATH) -> None:
        locale = QLocale.c()
        locale.setNumberOptions(
            QLocale.NumberOption.OmitGroupSeparator
            | QLocale.NumberOption.RejectGroupSeparator
        )
        QLocale.setDefault(locale)
        self.settings = Settings(colormap=config.DEFAULT_COLORMAP)
        self.shared = SharedData()
        self.signals = AppSignals()
        self.acquisition = AcquisitionLoop(self.settings, self.shared, self.signals)
        self.fit_loop = FitLoop(self.settings, self.shared)
        self.metrics_loop = MetricsLoop(self.settings, self.shared)
        self.data_log = DataLogger()
        self.package_installer = PackageInstaller()
        self.package_installer.finished.connect(self._on_packages_installed)
        self._active_operations: set[str] = set()
        self._log_needs_fit = False
        self._camera: Camera | None = None
        self._camera_sources: dict[str, Source] = {}
        self._disconnected_source: str | None = None
        self._last_status = Status()
        self._fit_error_thresholds = config.FIT_ERROR_THRESHOLDS
        self._last_bottom_update = float("-inf")
        self._last_range_update = float("-inf")
        self._grid_lines = 0
        self._background_request: BackgroundRequest | None = None
        self._enable_after_background = False
        # handlers that Qt or restored settings call while the window is being built
        # skip their widget updates until it is complete (see _finish_build)
        self._ui_built = False
        self.docks: dict[str, QDockWidget] = {}  # filled by _build_docks
        self._committed_colormap: str | None = None
        self._colormap_preview_changed = False
        self._layout_interaction_deadline = 0.0
        self._last_interaction_display_t = 0.0
        self._last_interaction_aux_t = 0.0

        image_view = ImageView(QPixmap(640, 512))
        image_view.setObjectName("main_image_view")
        self.power_column = self._build_power_column()
        super().__init__(
            title=config.APP_NAME,
            icon_path=str(config.ICON_PATH),
            default_width=1600,
            default_height=900,
            default_sidebar_width=260,
            sidebar_max_width=config.SIDEBAR_MAX_WIDTH_PX,
            state_file_path=state_file_path,
            add_output_terminal=True,
            image_widget=image_view,
            side_widget=self.power_column,
            side_widget_position="left",  # always next to the sidebar
        )
        self.setLocale(locale)
        self._bottom_order = complete_order(
            _str_list(self.gui_state.value("bottom_bar/readout_order", ["fit_error"])),
            BOTTOM_READOUTS,
        )
        self._recent_cameras = _str_list(
            self.gui_state.value("camera/recent_successes", [])
        )
        self._recent_colormaps = [
            name
            for name in _str_list(self.gui_state.value("display/recent_colormaps", []))
            if name in COLORMAPS
        ]
        self._colormap_history_timer = QTimer(self, singleShot=True)
        self._colormap_history_timer.setInterval(config.COLORMAP_HISTORY_DELAY_MS)
        self._colormap_history_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._colormap_history_timer.timeout.connect(self._commit_recent_colormap)
        self.image_view = image_view  # same widget as self.image, with its real type
        self.signals.status.connect(self._on_status)
        self.signals.camera_run_reminder.connect(self._notify_camera_run)
        self.signals.power_saturated.connect(self._notify_saturation)
        self.signals.source_changed.connect(self._on_source_changed)
        self.signals.connection_lost.connect(self._on_connection_lost)
        self.signals.action_finished.connect(self._on_action_finished)
        self.signals.background_finished.connect(self._on_background_finished)
        self.signals.background_switched_off.connect(
            lambda: self._set_background_subtraction(False)
        )
        self._restore_background_on_connect = str(
            self.gui_state.value("value/subtract_background", False)
        ).lower() in ("true", "1")
        self.signals.print_html.connect(self._print_html)

        self.title_widget.hide()
        column_layout = self.power_column.layout()
        assert isinstance(column_layout, QBoxLayout)  # made by _build_power_column
        column_layout.insertWidget(
            0, self.sidebar.toggle_button, alignment=Qt.AlignmentFlag.AlignLeft
        )
        self._last_metrics_plot_draw_t = 0.0
        self._metrics_fps: float | None = None
        self._tray_notification: QSystemTrayIcon | None = None
        self._saturation_tint = False
        self._banner_clear_since: float | None = None  # warning cause gone since
        self._banner_timer = QTimer(self, singleShot=True)
        self._banner_timer.timeout.connect(self._update_warning_banner)
        self._power_palette_key: tuple[object, ...] | None = None
        self.sidebar.toggle_button.setToolTip("Show or hide the sidebar")
        self._build_sidebar()
        self._build_docks()
        self._build_shortcuts()
        self._build_status_bar()
        self._finish_build()
        self._add_tooltips()
        self._update_connect_button()
        self._restore_camera_selection()

        self.threads = [
            LoopThread(self.acquisition.step),
            LoopThread(self.fit_loop.step),
            LoopThread(self.metrics_loop.step),
        ]
        self._log_timer = QTimer(self)
        self._log_timer.timeout.connect(self._log_tick)
        self._last_profile_plot_t = {}
        self._last_height_map_t = 0.0
        for splitter in self.findChildren(QSplitter):
            splitter.splitterMoved.connect(self._mark_layout_interaction)
        # dragging a dock separator resizes docks without a splitter signal
        for dock in self.docks.values():
            dock.installEventFilter(self)
        self.sidebar.column.installEventFilter(self)  # bottom bar message on/off
        self.image_view.pixel_ctrl_clicked.connect(self._toggle_dead_pixel)
        self.image_view.distance_measured.connect(self._on_distance_measured)
        self.image_view.measure_mode_changed.connect(self._on_measure_mode_changed)
        self.image_view.context_menu_requested.connect(self._show_image_menu)
        self.power_bar.progress.level_moved.connect(self._on_power_arrow_moved)
        self._sync_all()

    # --- Building ---

    def _build_power_column(self):
        self.power_bar = ColoredProgressBar(min_val=0.0, max_val=100.0, label=False)
        self.power_bar.progress.setOrientation(Qt.Orientation.Vertical)
        self.power_bar.progress.set_tick_overlay(True, tick_count=11)
        self.power_bar.progress.level_changed.connect(self._on_power_level_dragged)
        self.power_bar.setSizePolicy(
            QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Expanding
        )
        # the value shows the real number, also above 100 %; the bar stops at the top
        self.power_label = QLabel("--")
        font = QFont(self.power_label.font())
        font.setBold(True)
        font.setPointSize(15)
        self.power_label.setFont(font)
        self.power_label.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed
        )
        unit = QLabel("[%]")  # the number above has no unit: it stays large
        # left-aligned where the bar starts; the column is only as wide as it needs
        bar_margin = self.power_bar.contentsMargins().left()
        bar_layout = self.power_bar.layout()
        if bar_layout is not None:
            bar_margin += bar_layout.contentsMargins().left()
        for label in (self.power_label, unit):
            label.setAlignment(
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
            )
            label.setIndent(bar_margin)
        value_width = bar_margin + self.power_label.fontMetrics().horizontalAdvance(
            "100.0"
        )
        column = PowerColumn(self._reset_peak_hold)
        column.setFixedWidth(max(self.power_bar.sizeHint().width(), value_width + 2))
        layout = QVBoxLayout(column)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        layout.addWidget(self.power_label)
        layout.addWidget(unit)
        layout.addWidget(self.power_bar, 1)
        return column

    def _build_sidebar(self) -> None:
        """Make the sidebar controls, then its sections in the saved order."""
        self._build_camera_controls()
        self._build_background_controls()
        self._build_display_controls()
        self._build_analysis_controls()
        self._build_dead_pixel_controls()
        self._build_snapshot_controls()
        self._build_recording_controls()
        self._build_data_log_controls()
        self._build_advanced_controls()
        sections = [
            self._camera_section(),
            self._background_section(),
            self._colors_section(),
            self._display_section(),
            self._roi_section(),
            self._fit_section(),
            self._metrics_section(),
            self._stability_section(),
            self._bottom_bar_section(),
            self._snapshot_section(),
            self._recording_section(),
            self._data_log_section(),
            self._advanced_section(),
        ]
        self._sidebar_sections = {
            section.toggle.text(): section for section in sections
        }
        self._build_recent_section()
        self.sidebar.add(self._recent_section, *sections)
        self._apply_sidebar_order(
            _str_list(self.gui_state.value("sidebar/section_order", []))
        )

    def _build_camera_controls(self) -> None:
        s = self.settings
        self.source_dropdown = SourceDropdown(
            self._source_entries,
            on_change=self._on_source_selected,
            empty_text="No camera selected",
        )
        self.source_dropdown.restore_closed_state = False
        self.max_power_selector = FloatSelector(
            lambda value: self._set_camera_limit("max_power_allowed_percent", value),
            start_value=Camera.max_power_allowed_percent,
            min_float=0,
            max_float=1e6,
            decimals=2,
            label="Power warning [%]",
            restore_closed_state=False,
        )
        self.correction_interval_selector = FloatSelector(
            lambda value: self._set_camera_limit("run_self_correction_every_s", value),
            start_value=0,
            min_float=0,
            max_float=1e7,
            decimals=1,
            label="Self-correction [s]",
            restore_closed_state=False,
        )
        self.correction_interval_selector.setToolTip("0 disables scheduled correction.")
        self.max_power_selector.setToolTip(
            "Red banner above this peak power. Not remembered: every connection "
            "starts at the camera's own level (MAX_POWER_ALLOWED_PERCENT in its "
            "settings.py, normally 99 %)."
        )
        self.max_power_selector.setEnabled(False)
        self.max_power_note = QLabel("Not remembered: resets to the camera's level.")
        self.max_power_note.setWordWrap(True)
        self.max_power_note.setEnabled(False)  # grey: a note, not a control
        self.correction_interval_selector.hide()
        self.pixel_size_selector = FloatSelector(
            self._on_pixel_size_change, start_value=0.0, min_float=0.0,
            max_float=1000.0, step=0.1, decimals=2, label="Pixel size [µm]",
            select_all_on_focus=True,
        )  # fmt: skip
        self.pixel_size_selector.widget.setSpecialValueText("Unset")
        self.pixel_size_selector.setEnabled(False)
        self.pixel_size_selector.restore_closed_state = False  # remembered per camera
        self.exposure_selector = FloatSelector(
            lambda v: self._on_camera_control("exposure", v), start_value=0.0,
            min_float=-1e6, max_float=1e7, step=1, decimals=2, label="Camera exposure",
            label_pos="top",
        )  # fmt: skip
        self.exposure_selector.setEnabled(False)
        self.exposure_selector.restore_closed_state = False
        self.gain_selector = FloatSelector(
            lambda v: self._on_camera_control("gain", v), start_value=1.0,
            min_float=-100.0, max_float=1000.0, step=0.5, decimals=2, label="Camera gain",
            label_pos="top",
        )  # fmt: skip
        self.gain_selector.setEnabled(False)
        self.gain_selector.restore_closed_state = False
        # sliders over the camera's range (shown once a camera tells its limits)
        self.exposure_selector.add_slider()
        self.gain_selector.add_slider()
        self.digital_gain_selector = self._make_digital_gain_selector()
        self.digital_gain_selector.setObjectName("digital_gain")
        self.rotation_radio = RadioButtons(
            on_change=lambda v: setattr(s, "rotation_deg", 90 * int(v or 0)),
            button_labels=["0°", "90°", "180°", "270°"],
            columns=4,
            start_value=0,
            label="Rotate",
            label_pos="top",
        )
        self.rotation_radio.setObjectName("rotation")
        self.mirror_checkbox = Checkbox(
            lambda v: setattr(s, "mirror", bool(v)), "Mirror"
        )
        self.mirror_checkbox.setObjectName("mirror")
        self.camera_avg_selector = IntSelector(
            lambda v: setattr(s, "camera_average_frames", int(v)),
            label="Average frames", start_value=1, min_int=1, max_int=1000,
        )  # fmt: skip
        self.camera_avg_selector.setObjectName("camera_average_frames")
        self.connect_button = Button(self._toggle_connection, "Disconnect")
        self.connect_button.setToolTip(
            "Stop using the camera (it is released for other programs) or connect again"
        )
        self._paused_source = ""
        # gold power bar arrow: only a mark to remember a level, no effect
        self._reminder_level = _fraction_or_none(
            self.gui_state.value("power_bar/reminder_percent", 100.0)
        )
        self.auto_exposure_checkbox = Checkbox(
            lambda _v: self._sync_power_level(),
            "Auto-lower exposure when too bright",
            start_value=True,
        )
        self.auto_exposure_checkbox.setObjectName("auto_lower_exposure")
        self.auto_exposure_checkbox.setToolTip(
            "When the brightest pixel reaches the black arrow on the power bar, shorten "
            "the camera exposure so the peak drops to the target. A message says each "
            "time it happens. Only for cameras with an exposure control."
        )
        self.auto_exposure_level = FloatSelector(
            lambda _v: self._sync_power_level(), start_value=90.0, min_float=1.0,
            max_float=100.0, step=1, decimals=1, label="Lower above [%]",
        )  # fmt: skip
        self.auto_exposure_level.setObjectName("auto_lower_exposure_above")
        self.auto_exposure_level.setToolTip("Black arrow on the power bar (drag it)")
        self.auto_exposure_target = FloatSelector(
            None, start_value=70.0, min_float=1.0, max_float=99.0, step=1, decimals=1,
            label="Lower to [%]",
        )  # fmt: skip
        self.auto_exposure_target.setObjectName("auto_lower_exposure_to")
        self._auto_exposure_hold_until = 0.0
        self._warned_minimum_exposure = False

    def _build_background_controls(self) -> None:
        self.take_bg_button = Button(self._on_take_background_click, "Take Background")
        self.bg_seconds_selector = FloatSelector(
            None, start_value=2.0, min_float=0.0, max_float=600.0, step=0.5, decimals=1,
            label="Average over [s]",
        )  # fmt: skip
        self.bg_seconds_selector.setObjectName("background_seconds")
        self.bg_checkbox = Checkbox(
            self._on_subtract_background_change,
            "Subtract Background",
            restore_closed_state=False,
        )
        self.bg_checkbox.setObjectName("subtract_background")

    def _build_display_controls(self) -> None:
        s = self.settings
        self.colormap_dropdown = Dropdown(
            self._colormap_entries(),
            on_select_function=self._on_colormap_change,
            label="Colors",
        )
        combo = self.colormap_dropdown.widget
        combo.textActivated.connect(self._on_colormap_change)
        self.colormap_dropdown.preview_on_highlight(self._preview_colormap)
        self._colormap_popup_view = combo.view()
        self._colormap_popup_view.installEventFilter(self)
        self.colormap_dropdown.refresh_values_on_open(self._colormap_entries)
        self.colormap_dropdown.setObjectName("colormap")
        self.colormap_dropdown.set(config.DEFAULT_COLORMAP)
        self.cmap_radio = RadioButtons(
            on_change=self._on_colormap_mode_change,
            button_labels=["Image", "100%", "Custom"],
            columns=3,
            start_value=0,
            label="Color Range",
            label_pos="top",
        )
        self.cmap_radio.setObjectName("colormap_mode")
        self.cmap_min_selector = FloatSelector(
            lambda _v: self._on_custom_range_change(), start_value=0.0, min_float=-1e6,
            max_float=1e6, step=0.5, decimals=1, label="Min [%]",
            select_all_on_focus=True,
        )  # fmt: skip
        self.cmap_min_selector.setObjectName("colormap_min")
        self.cmap_max_selector = FloatSelector(
            lambda _v: self._on_custom_range_change(), start_value=100.0, min_float=-1e6,
            max_float=1e6, step=0.5, decimals=1, label="Max [%]",
            select_all_on_focus=True,
        )  # fmt: skip
        self.cmap_max_selector.setObjectName("colormap_max")
        self.power_bar_colormap = Checkbox(
            lambda _: self._update_power_palette(),
            "Match power bar to image colors",
            start_value=True,
        )
        self.power_bar_colormap.setObjectName("power_bar_image_colors")
        self.two_photon_checkbox = Checkbox(
            self._on_two_photon_change, "Two-photon correction (square root)"
        )
        self.two_photon_checkbox.setObjectName("two_photon_correction")
        self.two_photon_checkbox.setToolTip(
            "Use for an unsaturated camera signal proportional to excitation squared. "
            "The power bar and raw recordings still use camera data."
        )
        self.cmap_range_label = QLabel("Current full range: —")
        self.cmap_roi_range_label = QLabel("Current ROI range: —")
        self.cmap_use_current_button = Button(
            self._use_current_range, "Use current full range"
        )
        self.cmap_use_roi_range_button = Button(
            lambda: self._use_current_range(roi=True), "Use current ROI range"
        )
        self.grid_lines_selector = IntSelector(
            self._set_grid_lines,
            label="Grid Lines",
            start_value=10,
            min_int=0,
            max_int=200,
        )
        self.grid_lines_selector.setObjectName("grid_lines")
        self.show_x_checkbox = Checkbox(self._toggle_x_marker, "Show X")
        self.show_x_checkbox.setObjectName("show_x")
        self.show_circle_checkbox = Checkbox(
            self.image_view.set_circle_marker_visible, "Show Circle"
        )
        self.show_circle_checkbox.setObjectName("show_circle")
        self.marker_snap = {}
        for marker, label in (("x", "X position"), ("circle", "Circle position")):
            selector = Dropdown(
                MARKER_MODES,
                on_select_function=self._on_marker_snap_change,
                label=label,
            )
            selector.setToolTip(
                "Manual: drag it or move it with the arrow keys. Peak: follows the "
                "brightest pixel in the analyzed region (ROI, full or zoomed). "
                "Unmovable: stays where it is."
            )
            selector.setObjectName(f"{marker}_snap")
            self.marker_snap[marker] = selector
        self.ruler_checkbox = Checkbox(
            self._toggle_ruler, "Show Ruler", start_value=True
        )
        self.ruler_checkbox.setObjectName("show_ruler")
        self.edge_numbers_checkbox = Checkbox(
            self.image_view.set_edge_numbers, "Pixel numbers on edges"
        )
        self.edge_numbers_checkbox.setObjectName("show_edge_numbers")
        self.edge_numbers_checkbox.setToolTip(
            "Pixel coordinates along the top and left edges of the image"
        )
        self.peak_blur_selector = FloatSelector(
            lambda v: setattr(s, "peak_blur_px", float(v)), start_value=0.0,
            min_float=0.0, max_float=50.0, step=0.5, decimals=1, label="Peak blur [px]",
        )  # fmt: skip
        self.peak_blur_selector.setObjectName("peak_blur_px")
        self.peak_blur_selector.setToolTip(
            "Smooth the image (Gaussian σ in pixels) before looking for the brightest "
            "pixel: for the peak markers and the peak position and power metrics. "
            "0 = the brightest single pixel."
        )

    def _build_analysis_controls(self) -> None:
        s = self.settings
        self.roi_mode_radio = RadioButtons(
            self._set_roi_mode,
            button_labels=[label for _mode, label in ROI_MODE_LABELS],
            columns=len(ROI_MODE_LABELS),
            start_value=RoiMode.ROI,
            label="Analyzed region (for all)",
            label_pos="top",
        )
        self.roi_mode_radio.setObjectName("roi_mode")
        self.show_roi_checkbox = Checkbox(
            lambda _value: self._set_roi_mode(self.roi_mode_radio.get()),
            "Show ROI outline",
            start_value=True,
        )
        self.show_roi_checkbox.setObjectName("show_roi_outline")
        self.roi_same_cmap_checkbox = Checkbox()
        # short: it sits in the ROI View title bar (the tooltip says more)
        self.roi_same_cmap_checkbox.widget.setText("Full colors")
        self.roi_same_cmap_checkbox.setObjectName("roi_same_cmap")
        self.analysis_avg_selector = IntSelector(
            None, label="Fit average frames", start_value=2, min_int=1, max_int=1000,
        )  # fmt: skip
        # set after construction: setting its limits would report 1 frame first
        self.analysis_avg_selector.trigger_function = lambda v: (
            self._change_fit_constraint("analysis_average_frames", int(v))
        )
        self.analysis_avg_selector.setObjectName("fit_average_frames")
        self.symmetric_fit_checkbox = Checkbox(
            self._toggle_symmetric_fit, "Symmetric Gaussian"
        )
        self.symmetric_fit_checkbox.setObjectName("symmetric_gaussian")
        self.symmetric_fit_checkbox.setToolTip(
            "Fit a circular spot with one shared diameter and no rotation."
        )
        self.fit_center_outside_roi = Checkbox(
            lambda value: self._change_fit_constraint(
                "fit_center_outside_roi", bool(value)
            ),
            "Allow center outside ROI",
            start_value=True,
        )
        self.fit_center_outside_roi.setObjectName("fit_center_outside_roi")
        self.fit_center_outside_roi.setToolTip(
            "Allow the Gaussian center anywhere in the camera image while fitting around the ROI."
        )
        self.fit_width_larger_than_roi = Checkbox(
            lambda value: self._change_fit_constraint(
                "fit_width_larger_than_roi", bool(value)
            ),
            "Allow widths larger than ROI",
            start_value=True,
        )
        self.fit_width_larger_than_roi.setObjectName("fit_width_larger_than_roi")
        self.fit_width_larger_than_roi.setToolTip(
            "When off, cap the fit's horizontal and vertical diameters at the ROI width and height."
        )
        self.fit_width_unit = Dropdown(
            ("px", "µm"), self._on_fit_width_unit_change, "Width limit units"
        )
        self.fit_width_unit.setObjectName("fit_width_limit_unit")
        self.fit_width_unit.setToolTip(
            "Set Camera → Pixel size to enable micrometer limits."
        )
        self.fit_width_fields = self._make_fit_width_fields("px", "px")
        self.fit_width_um_fields = self._make_fit_width_fields("µm", "um")
        self.fit_width_message = QLabel("Min width is greater than max width.")
        self.fit_width_message.setWordWrap(True)
        self.fit_width_message.hide()
        self.fit_intensity_unit = Dropdown(
            ("counts", "%"), self._on_fit_intensity_unit_change, "Limit units"
        )
        self.fit_intensity_unit.setObjectName("fit_intensity_unit")
        self.fit_intensity_unit.setToolTip(
            "counts: raw camera values. %: the power scale of the bar (0 % at the "
            "camera's zero level, or at the background when it is subtracted)."
        )
        self.fit_rate_selector = FloatSelector(
            lambda v: setattr(s, "fit_rate_hz", float(v)),
            start_value=config.FIT_MAX_RATE_HZ, min_float=0, max_float=200, step=1,
            decimals=1, label="Max fit rate [Hz]",
        )  # fmt: skip
        self.fit_rate_selector.widget.setSpecialValueText("Unlimited")
        self.fit_rate_selector.setObjectName("fit_max_rate_hz")
        self.fit_rate_selector.setToolTip(
            "Fits started per second at most (0 = as fast as the computer can). "
            "Lower it to save CPU; Fit FPS in the bottom bar shows the actual rate."
        )
        self.fit_intensity_fields = {}
        for name in ("amplitude", "offset", "peak"):
            floor = -0.01 if name == "amplitude" else -1e12
            fields = []
            for edge in ("Min", "Max"):
                field = FloatSelector(
                    self._on_fit_intensity_change,
                    start_value=floor,
                    min_float=floor,
                    max_float=1e12,
                    step=1,
                    decimals=2,
                    label=f"{edge} {name} [counts]",
                    empty_at_minimum=True,
                )
                field.setObjectName(f"fit_{edge.lower()}_{name}")
                field.setToolTip(
                    "Blank leaves this endpoint open. Set equal endpoints to fix the value. "
                    "Offset is the Gaussian baseline. Peak is offset plus amplitude."
                )
                fields.append(field)
            self.fit_intensity_fields[name] = fields
        self.fit_intensity_message = QLabel()
        self.fit_intensity_message.setWordWrap(True)
        self.fit_intensity_message.hide()
        self.fit_error_fields = []
        for color, default in zip(
            ("Yellow", "Orange", "Red"), config.FIT_ERROR_THRESHOLDS
        ):
            field = FloatSelector(
                None, start_value=default, min_float=0, max_float=100,
                decimals=2, step=0.5, label=f"{color} at [%]",
            )  # fmt: skip
            field.setObjectName(f"fit_error_{color.lower()}_percent")
            field.trigger_function = self._on_fit_error_threshold_change
            field.setToolTip(
                "Fit error reaches this color at or above this relative RMS error."
            )
            self.fit_error_fields.append(field)
        self.fit_error_threshold_message = QLabel("Use ascending thresholds.")
        self.fit_error_threshold_message.hide()
        self.show_fit_checkbox = Checkbox(
            lambda v: self._set_fit_overlay("show_fit", v),
            "Show fit ellipse",
            start_value=True,
        )
        self.show_fit_checkbox.setObjectName("show_fit_ellipse")
        self.fit_guides = []
        for key, label in (
            ("show_fit_minor", "Show minor axis"),
            ("show_fit_major", "Show major axis"),
            ("show_fit_center", "Show fit center"),
        ):
            checkbox = Checkbox(
                lambda value, key=key: self._set_fit_overlay(key, value), label
            )
            checkbox.setObjectName(key)
            self.fit_guides.append(checkbox)
        self.normalize_d80 = Checkbox(self._on_normalize_d80, "D80 as 1/e² diameter")
        self.normalize_d80.setObjectName("normalize_d80")
        self.normalize_d80.setToolTip(
            "Multiply D80 by √(2 / ln 5). D4σ and fitted widths already use the Gaussian 1/e² convention."
        )
        self.metrics_seconds_selector = IntSelector(
            self._on_metrics_history_change, label="History [s]", start_value=30, min_int=1,
            max_int=config.METRICS_MAX_HISTORY_S,
        )  # fmt: skip
        self.metrics_seconds_selector.setObjectName("metrics_history_s")
        self.metrics_avg_selector = IntSelector(
            lambda v: setattr(s, "metrics_average_frames", int(v)),
            label="Metrics average frames",
            start_value=1,
            min_int=1,
            max_int=1000,
        )
        self.metrics_avg_selector.setObjectName("metrics_average_frames")
        self.metric_checkboxes = {}
        for key, label in METRIC_LABELS.items():
            checkbox = Checkbox(
                lambda visible, key=key: self._set_metric_visible(key, bool(visible)),
                label,
                start_value=key not in SIZE_PLOT_LABELS and key != "fit_error",
            )
            checkbox.setObjectName(f"metric_visible_{key}")
            self.metric_checkboxes[key] = checkbox
        self.stability_checkboxes = {}
        for key, label, _unit in stability.QUANTITIES:
            checkbox = Checkbox(
                lambda _v: self._on_stability_quantities(),
                label,
                start_value=key in stability.DEFAULT_QUANTITIES,
            )
            checkbox.setObjectName(f"stability_{key}")
            self.stability_checkboxes[key] = checkbox
        self.bottom_rate = FloatSelector(
            None, start_value=2.0, min_float=0.1,
            max_float=20.0, step=0.5, decimals=1, label="Max updates [Hz]",
        )  # fmt: skip
        self.bottom_rate.trigger_function = self._on_bottom_settings_change
        self.bottom_rate.setObjectName("bottom_bar_rate")
        self.bottom_messages = Checkbox(
            self._on_bottom_settings_change, "Messages", start_value=True
        )
        self.bottom_messages.setObjectName("bottom_bar_messages")
        self.bottom_messages.setToolTip(
            "Show the latest message in the bottom bar while the sidebar is closed."
        )
        self.bottom_font_size = IntSelector(
            self._on_bottom_settings_change,
            start_value=QApplication.font().pointSize(),
            min_int=7,
            max_int=24,
            label="Font size [pt]",
        )
        self.bottom_font_size.setObjectName("bottom_bar_font_size")
        self.bottom_button_options = {}
        for key, title in BOTTOM_BUTTONS.items():
            control = Checkbox(
                self._on_bottom_settings_change, title, start_value=key != "record"
            )
            control.setObjectName(f"bottom_button_{key}")
            self.bottom_button_options[key] = control
        self.bottom_readouts = {}
        for key, label in BOTTOM_READOUTS.items():
            checkbox = Checkbox(
                self._on_bottom_settings_change,
                label,
                start_value=key in DEFAULT_BOTTOM_READOUTS,
            )
            checkbox.setObjectName(f"bottom_bar_{key}")
            self.bottom_readouts[key] = checkbox

    def _build_dead_pixel_controls(self) -> None:
        s = self.settings
        self.dead_correct_checkbox = Checkbox(
            lambda v: setattr(s, "correct_dead_pixels", bool(v)),
            "Correct Dead Pixels",
            start_value=True,
        )
        self.dead_correct_checkbox.setObjectName("correct_dead_pixels")
        self.dead_sigma_selector = FloatSelector(
            None, start_value=8.0, min_float=2.0, max_float=100.0, step=1, decimals=1,
            label="Threshold [σ]",
        )  # fmt: skip
        self.dead_sigma_selector.setObjectName("dead_pixel_sigma")
        self.detect_dead_button = Button(
            self._detect_dead_pixels, "Detect in Background"
        )
        self.clear_dead_button = Button(self._clear_dead_pixels, "Clear Dead Pixels")
        self.undo_dead_button = Button(self._undo_dead_pixels, "Undo Last Change")
        self.undo_dead_button.setEnabled(False)
        # earlier dead pixel sets of the current camera, newest last
        self._dead_pixel_history: list[tuple[tuple[int, int], ...]] = []
        self.dead_count_label = QLabel("Ctrl+click the image to mark a pixel")
        self.dead_count_label.setWordWrap(True)

    def _build_snapshot_controls(self) -> None:
        self.snapshot_button = Button(self._on_snapshot_click, "Save Snapshot (Ctrl+S)")
        self.snapshot_avg_selector = IntSelector(
            None, label="Avgs. for Snapshot", start_value=1, min_int=1, max_int=999
        )
        self.snapshot_avg_selector.setObjectName("snapshot_average_frames")
        self.snapshot_format_dropdown = Dropdown(
            [fmt.label for fmt in SnapshotFormat], on_select_function=lambda _v: None
        )
        self.snapshot_format_dropdown.setObjectName("snapshot_format")
        self.snapshot_path_selector = FilePathSelector(
            start_value="snapshot",
            label="Select Path",
            placeholder_text="Snapshot path",
        )
        self.snapshot_path_selector.setObjectName("snapshot_path")
        self.file_naming_dropdown = Dropdown(
            tuple(FILE_NAMING.values()), lambda _v: None, "If the name is taken", "top"
        )
        self.file_naming_dropdown.setObjectName("file_naming")
        self.file_naming_dropdown.setToolTip(
            "Snapshots, screenshots, recordings and logs: add a number or the date and "
            "time to the name, replace the old file, or ask for a name each time"
        )
        self.screenshot_checkbox = Checkbox(label="Also Save Annotated Screenshot")
        self.screenshot_checkbox.setObjectName("save_screenshot")

    def _build_recording_controls(self) -> None:
        self.record_button = Button(self._on_record_click, "Start Recording (Ctrl+R)")
        self.record_format_dropdown = Dropdown(
            [fmt.label for fmt in RecordingFormat], on_select_function=lambda _v: None
        )
        self.record_format_dropdown.setObjectName("recording_format")
        self.record_seconds_selector = IntSelector(
            None, label="Max. length [s] (0 = no limit)", start_value=60, min_int=0,
            max_int=24 * 3600,
        )  # fmt: skip
        self.record_seconds_selector.setObjectName("recording_max_s")
        self.record_every_selector = IntSelector(
            None, label="Keep every n-th frame", start_value=1, min_int=1, max_int=10000
        )
        self.record_every_selector.setObjectName("recording_every_nth")
        self.record_path_selector = FilePathSelector(
            start_value="recording",
            label="Select Path",
            placeholder_text="Recording path",
        )
        self.record_path_selector.setObjectName("recording_path")

    def _build_data_log_controls(self) -> None:
        self.log_button = Button(self._on_log_click, "Start Data Log (Ctrl+L)")
        self.log_metrics_list = _LogMetricsList()
        self.log_metrics_list.setObjectName("log_metrics")
        for key, label in LOG_METRICS.items():
            item = QListWidgetItem(label)
            item.setData(Qt.ItemDataRole.UserRole, key)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            checked = key in DEFAULT_LOG_METRICS
            item.setCheckState(
                Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
            )
            self.log_metrics_list.addItem(item)
        self.log_metrics_list.setMinimumHeight(140)
        self.log_interval_selector = FloatSelector(
            None, start_value=1.0, min_float=0.1, max_float=3600.0, step=0.5, decimals=2,
            label="Every [s]",
        )  # fmt: skip
        self.log_interval_selector.setObjectName("log_interval_s")
        self.log_duration_selector = FloatSelector(
            None, start_value=0.0, min_float=0.0, max_float=7 * 24 * 60.0, step=1,
            decimals=2, label="For [min] (0 = until stopped)",
        )  # fmt: skip
        self.log_duration_selector.setObjectName("log_duration_min")
        self.log_path_selector = FilePathSelector(
            start_value="log", label="Select Path", placeholder_text="Log file (.csv)"
        )
        self.log_path_selector.setObjectName("log_path")

    def _build_advanced_controls(self) -> None:
        self.hide_integrated_camera = Checkbox(
            label="Hide integrated cameras", start_value=True
        )
        self.hide_integrated_camera.setObjectName("hide_integrated_camera")
        self.offer_package_installs = Checkbox(
            label="List installs for all camera types", start_value=False
        )
        self.offer_package_installs.setObjectName("offer_all_package_installs")
        self.offer_package_installs.setToolTip(
            "List 'Install support: ...' entries in the camera dropdown for every "
            "camera type whose Python package is missing. Off: only for cameras found "
            "on USB (network cameras need this on)."
        )
        self.simulate_warning_checkbox = Checkbox(
            lambda _v: self._update_warning_banner(), "Simulate Power Warning"
        )
        self.simulated_beam_checkbox = Checkbox(
            self._toggle_simulated_beam, "Debug: Simulated Beam Instead of Camera"
        )
        self.simulated_beam_checkbox.restore_closed_state = False
        self.reset_gui_button = Button(
            lambda: self.gui_state.reset(), "Reset GUI on Next Start"
        )
        self.zero_level_selector = FloatSelector(
            lambda v: self._set_power_scale(zero=v), start_value=0.0, min_float=-1e9,
            max_float=1e9, step=1, decimals=2, label="Raw value at 0 %",
            restore_closed_state=False,
        )  # fmt: skip
        self.full_scale_selector = FloatSelector(
            lambda v: self._set_power_scale(full=v), start_value=255.0, min_float=-1e9,
            max_float=1e9, step=1, decimals=2, label="Raw value at 100 %",
            restore_closed_state=False,
        )  # fmt: skip
        for selector in (self.zero_level_selector, self.full_scale_selector):
            selector.setEnabled(False)
            selector.setToolTip(
                "Camera value shown as 0 % / 100 % on the power bar and in all power "
                "readouts. Saved for this camera (limits.json in its folder)."
            )
        self.power_scale_default_button = Button(
            self._reset_power_scale, "Use Camera Default"
        )
        self.open_camera_folder_button = Button(
            self._open_camera_folder, "Open Camera Folder"
        )
        self.open_camera_folder_button.setToolTip(
            "This camera's background, dead pixels and limits files"
        )

    def _camera_section(self) -> CollapsibleSection:
        return CollapsibleSection(
            "Camera",
            self.source_dropdown,
            self.connect_button,
            self.pixel_size_selector,
            self.exposure_selector,
            self.gain_selector,
            self.correction_interval_selector,
            self.rotation_radio,
            self.mirror_checkbox,
            self.camera_avg_selector,
            CollapsibleSection(
                "Auto exposure",
                self.auto_exposure_checkbox,
                self.auto_exposure_level,
                self.auto_exposure_target,
                expanded=False,
            ),
        )

    def _background_section(self) -> CollapsibleSection:
        return CollapsibleSection(
            "Background",
            self.take_bg_button,
            self.bg_seconds_selector,
            self.bg_checkbox,
            self.two_photon_checkbox,
            expanded=False,
        )

    def _colors_section(self) -> CollapsibleSection:
        return CollapsibleSection(
            "Colors",
            self.digital_gain_selector,
            self.colormap_dropdown,
            self.cmap_radio,
            self.cmap_min_selector,
            self.cmap_max_selector,
            self.cmap_range_label,
            self.cmap_roi_range_label,
            self.cmap_use_current_button,
            self.cmap_use_roi_range_button,
            self.power_bar_colormap,
            expanded=False,
        )

    def _display_section(self) -> CollapsibleSection:
        return CollapsibleSection(
            "Display",
            self.grid_lines_selector,
            self.show_roi_checkbox,
            self.show_x_checkbox,
            self.marker_snap["x"],
            self.show_circle_checkbox,
            self.marker_snap["circle"],
            self.peak_blur_selector,
            self.ruler_checkbox,
            self.edge_numbers_checkbox,
            expanded=False,
        )

    def _roi_section(self) -> CollapsibleSection:
        return CollapsibleSection("ROI", self.roi_mode_radio)

    def _fit_section(self) -> CollapsibleSection:
        return CollapsibleSection(
            "Fit",
            self.analysis_avg_selector,
            self.fit_rate_selector,
            self.symmetric_fit_checkbox,
            self.fit_center_outside_roi,
            self.fit_width_larger_than_roi,
            self.fit_width_unit,
            *self.fit_width_fields,
            *self.fit_width_um_fields,
            self.fit_width_message,
            CollapsibleSection(
                "Gaussian intensity limits",
                self.fit_intensity_unit,
                *(
                    field
                    for fields in self.fit_intensity_fields.values()
                    for field in fields
                ),
                self.fit_intensity_message,
                expanded=False,
            ),
            CollapsibleSection(
                "Fit error colors",
                *self.fit_error_fields,
                self.fit_error_threshold_message,
                expanded=False,
            ),
            self.show_fit_checkbox,
            *self.fit_guides,
            expanded=False,
        )

    def _metrics_section(self) -> CollapsibleSection:
        return CollapsibleSection(
            "Metrics",
            self.metrics_avg_selector,
            *self.metric_checkboxes.values(),
            self.normalize_d80,
            expanded=False,
        )

    def _stability_section(self) -> CollapsibleSection:
        return CollapsibleSection(
            "Stability",
            *self.stability_checkboxes.values(),
            expanded=False,
            tooltip="What a stability run records, plots and summarizes",
        )

    def _bottom_bar_section(self) -> CollapsibleSection:
        return CollapsibleSection(
            "Bottom bar",
            self.bottom_rate,
            self.bottom_messages,
            self.bottom_font_size,
            CollapsibleSection(
                "Buttons", *self.bottom_button_options.values(), expanded=False
            ),
            Button(self._edit_bottom_order, "Readout order…"),
            *self.bottom_readouts.values(),
            expanded=False,
        )

    def _snapshot_section(self) -> CollapsibleSection:
        return CollapsibleSection(
            "Snapshot",
            self.snapshot_button,
            self.snapshot_avg_selector,
            self.snapshot_format_dropdown,
            self.snapshot_path_selector,
            self.file_naming_dropdown,
            self.screenshot_checkbox,
            expanded=False,
        )

    def _recording_section(self) -> CollapsibleSection:
        return CollapsibleSection(
            "Recording",
            self.record_button,
            self.record_format_dropdown,
            self.record_seconds_selector,
            self.record_every_selector,
            self.record_path_selector,
            expanded=False,
        )

    def _data_log_section(self) -> CollapsibleSection:
        return CollapsibleSection(
            "Data Log",
            self.log_button,
            self.log_metrics_list,
            self.log_interval_selector,
            self.log_duration_selector,
            self.log_path_selector,
            expanded=False,
        )

    def _advanced_section(self) -> CollapsibleSection:
        return CollapsibleSection(
            "Advanced",
            self.max_power_selector,
            self.max_power_note,
            self.hide_integrated_camera,
            self.offer_package_installs,
            self.simulated_beam_checkbox,
            self.simulate_warning_checkbox,
            Button(self._save_gui_profile, "Save GUI Settings…"),
            Button(self._load_gui_profile, "Load GUI Settings…"),
            self.reset_gui_button,
            Button(self._edit_sidebar_order, "Sidebar section order…"),
            CollapsibleSection(
                "Camera power scale",
                self.zero_level_selector,
                self.full_scale_selector,
                self.power_scale_default_button,
                self.open_camera_folder_button,
                expanded=False,
            ),
            CollapsibleSection(
                "Dead Pixels",
                self.dead_correct_checkbox,
                self.dead_sigma_selector,
                self.detect_dead_button,
                self.clear_dead_button,
                self.undo_dead_button,
                self.dead_count_label,
                expanded=False,
            ),
            expanded=False,
        )

    def _save_gui_profile(self):
        selected, _ = QFileDialog.getSaveFileName(
            self,
            "Save GUI Settings",
            "camaconda-settings.json",
            "Camaconda settings (*.json)",
        )
        if not selected:
            return
        path = Path(selected)
        if not path.suffix:
            path = path.with_suffix(".json")
        try:
            self.gui_state.export_profile(path)
        except (OSError, TypeError, ValueError) as error:
            QMessageBox.warning(self, "Save GUI Settings", str(error))
        else:
            log.info(f"Saved GUI settings to {path.name}")

    def _load_gui_profile(self):
        selected, _ = QFileDialog.getOpenFileName(
            self, "Load GUI Settings", "", "Camaconda settings (*.json)"
        )
        if not selected:
            return
        try:
            self.gui_state.load_profile(Path(selected))
        except (OSError, TypeError, ValueError) as error:
            QMessageBox.warning(self, "Load GUI Settings", str(error))
        else:
            message = "GUI settings will apply the next time Camaconda starts."
            log.info(message)
            QMessageBox.information(self, "Load GUI Settings", message)

    def _apply_sidebar_order(self, saved: Iterable[str]) -> None:
        self._sidebar_order = complete_order(saved, self._sidebar_sections)
        self.sidebar.set_section_order(
            [
                self._recent_section,  # always on top
                *(self._sidebar_sections[key] for key in self._sidebar_order),
            ]
        )

    # --- recently used settings ---

    def _build_recent_section(self) -> None:
        """Copies of the last settings changed in the sidebar, at its top."""
        self._recent_section = CollapsibleSection(
            "Recently used",
            tooltip=f"The last {config.RECENT_SETTINGS} settings you changed. Changing a "
            "copy here changes the setting itself.",
        )
        self._recent_empty = QLabel("Settings you change appear here.")
        self._recent_empty.setWordWrap(True)
        self._recent_section.add(self._recent_empty)
        self._recent_names = _str_list(
            self.gui_state.value("sidebar/recent_settings", [])
        )[: config.RECENT_SETTINGS]
        # (copy, function that brings it up to date with its original)
        self._recent_copies: list[tuple[QWidget, Callable[[], None]]] = []
        self._recent_sync_timer = QTimer(self)
        self._recent_sync_timer.setInterval(300)
        self._recent_sync_timer.timeout.connect(self._sync_recent_copies)
        self._recent_sync_timer.start()

    def _watch_sidebar_settings(self) -> None:
        """Notice which sidebar settings the user changes (clicks and keys)."""
        content = self.sidebar.widget()
        assert content is not None  # the sidebar's settings column
        self._sidebar_settings: dict[str, _Copyable] = {
            widget.objectName(): widget
            for widget in content.findChildren(QWidget)
            if isinstance(widget, _COPYABLE) and widget.objectName()
        }
        for widget in content.findChildren(QWidget):
            if not self._recent_section.isAncestorOf(widget):
                widget.installEventFilter(self)
        self._rebuild_recent_copies()

    def _note_used_setting(self, widget: QWidget) -> None:
        setting: QWidget | None = widget
        while setting is not None and not (
            isinstance(setting, _COPYABLE) and setting.objectName()
        ):
            setting = setting.parentWidget()
        if setting is None or self._recent_section.isAncestorOf(setting):
            return
        name = setting.objectName()
        if self._recent_names[:1] == [name]:
            return
        self._recent_names = [name, *(n for n in self._recent_names if n != name)]
        del self._recent_names[config.RECENT_SETTINGS :]
        if not self.gui_state.do_not_save_on_next_close:
            self.gui_state.setValue("sidebar/recent_settings", self._recent_names)
        QTimer.singleShot(0, self._rebuild_recent_copies)  # after the change itself

    def _rebuild_recent_copies(self) -> None:
        for copy, _sync in self._recent_copies:
            self._recent_section.content_layout.removeWidget(copy)
            copy.deleteLater()
        self._recent_copies = []
        for name in self._recent_names:
            original = self._sidebar_settings.get(name)
            if original is None:
                continue  # e.g. a setting of an older version
            copy, sync = _copy_setting(original)
            copy.setToolTip(original.toolTip())
            self._recent_section.add(copy)
            self._recent_copies.append((copy, sync))
        self._recent_empty.setVisible(not self._recent_copies)
        self._sync_recent_copies()

    def _sync_recent_copies(self) -> None:
        """Copies follow changes made elsewhere (other copies, menus, the camera)."""
        if not self._recent_section.isVisible():
            return
        for _copy, sync in self._recent_copies:
            sync()

    def _edit_sidebar_order(self):
        labels = {name: name for name in self._sidebar_sections}
        order = edit_item_order(
            self, "Sidebar section order", labels, self._sidebar_order
        )
        if order is not None:
            self._apply_sidebar_order(order)
            if not self.gui_state.do_not_save_on_next_close:
                self.gui_state.setValue("sidebar/section_order", self._sidebar_order)

    def _build_docks(self):
        self.roi_view_image = QLabel()
        self.roi_view_image.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.roi_view_image.setStyleSheet("border: 1px solid gray;")
        self.roi_view_image.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored
        )
        self.roi_view_image.setMinimumSize(100, 100)
        self.roi_view_image.setMouseTracking(True)  # cursor over a movable marker
        self.roi_view_image.installEventFilter(self)  # drag the X and circle there
        # (x, y, w, h) of the image shown in the ROI View
        self._roi_view_region: tuple[int, int, int, int] | None = None
        self._roi_drag_marker: XMarkerItem | None = None

        self._visible_docks = set()
        self.profile_plots = {}
        self.profile_fits = {}
        self.profile_panels = {}
        self.profile_average_fields = {}
        self.profile_rate_fields = {}
        for key in ("profile", "profile_max"):
            self._build_profile_panel(key)

        self.roi_metrics_plot_widget = MetricsTimePlots(
            self.metrics_seconds_selector, self._on_metrics_background_change
        )
        self.stability_panel = StabilityPanel(self.metrics_loop)
        self.stability_panel.activity_changed.connect(
            partial(self._set_operation_active, "stability")
        )
        # choices made during a run apply once it has finished
        self.stability_panel.activity_changed.connect(self._on_stability_activity)
        self.m2_panel = M2Panel(self.settings, self.acquisition)
        self.height_map_panel = HeightMapPanel(self._sync_fit_demand)
        self.height_map_panel.install_requested.connect(
            lambda: self._install_packages(
                ("PyOpenGL",), "the 3D Height Map. Restart Camaconda afterwards."
            )
        )
        self._install_plot_settings()

        self.workspace = DockWorkspace()
        self.workspace.setObjectName("dock_workspace")
        # the saved layout is restored after the ROI mode and may show the ROI View
        self.workspace.layout_restored.connect(
            lambda: self._set_roi_mode(self.roi_mode_radio.get())
        )
        image_parent = self.image_view.parentWidget()
        image_layout = image_parent.layout() if image_parent is not None else None
        assert image_layout is not None  # the image box made by ImageWindow
        image_layout.replaceWidget(self.image_view, self.workspace)
        image_layout.setContentsMargins(0, 0, 0, 0)
        for key, title, widget in (
            ("full", "Full Image", self.image_view),
            ("roi", "ROI View", self.roi_view_image),
            ("profile", "Profile Mean", self.profile_panels["profile"]),
            ("profile_max", "Profile Max", self.profile_panels["profile_max"]),
            ("metrics", "Metrics", self.roi_metrics_plot_widget),
            ("stability", "Stability", self.stability_panel),
            ("m2", "M²", self.m2_panel),
            ("height_map", "3D Height Map", self.height_map_panel),
        ):
            dock = self.workspace.add_panel(f"view_{key}", title, widget)
            dock.setTitleBarWidget(self._make_dock_title(dock))
            self.docks[key] = dock
            dock.visibilityChanged.connect(partial(self._on_dock_visibility, key))
            if key != "full":
                self.workspace.tabifyDockWidget(self.docks["full"], dock)
        self.docks["full"].raise_()

    def _install_plot_settings(self):
        groups = {
            "metrics": self.roi_metrics_plot_widget.tracked_plots,
            "stability": self.stability_panel.plots.values(),
            "m2": (self.m2_panel.plot,),
            **{key: (plot,) for key, plot in self.profile_plots.items()},
        }
        for panel, plots in groups.items():
            for plot in plots:
                menu = QMenu("Plot settings", plot)
                menu.aboutToShow.connect(
                    lambda menu=menu, panel=panel: self._populate_plot_settings(
                        menu, panel
                    )
                )
                plot.add_settings_menu(menu)
        menu = QMenu(self.height_map_panel.canvas)
        menu.aboutToShow.connect(
            lambda: self._populate_plot_settings(menu, "height_map")
        )
        self.height_map_panel.set_plot_popup(menu)

    def _show_image_menu(self, position: QPoint) -> None:
        """Right-click menu of the full image: display options and actions."""
        menu = QMenu(self.image_view)
        region = menu.addMenu("Analyzed region (for all)")
        for mode, label in ROI_MODE_LABELS:
            action = region.addAction(label)
            action.setCheckable(True)
            action.setChecked(self.roi_mode_radio.get() == mode)
            action.triggered.connect(
                partial(self._choose_option, self.roi_mode_radio, mode)
            )
        for text, control in (
            ("Show ROI outline", self.show_roi_checkbox),
            ("Show X", self.show_x_checkbox),
            ("Show Circle", self.show_circle_checkbox),
            ("Show Ruler", self.ruler_checkbox),
            ("Pixel numbers on edges", self.edge_numbers_checkbox),
            ("Subtract background", self.bg_checkbox),
        ):
            _add_plot_setting(menu, text, control)
        menu.addSeparator()
        menu.addAction("Measure distance (M)", self._toggle_measure)
        if self.image_view.zoom_enabled:
            menu.addAction("Show whole image", self.image_view.reset_zoom)
        menu.addAction("Save snapshot (Ctrl+S)", self._on_snapshot_click)
        menu.addAction("Save screenshot", self._on_screenshot_click)
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self._image_menu = menu  # kept alive while it is open
        menu.popup(position)

    def _populate_plot_settings(self, menu: QMenu, panel: str) -> None:
        menu.clear()
        region = menu.addMenu("Analyzed region (for all)")
        for mode, label in ROI_MODE_LABELS:
            action = region.addAction(label)
            action.setCheckable(True)
            action.setChecked(self.roi_mode_radio.get() == mode)
            action.triggered.connect(
                partial(self._choose_option, self.roi_mode_radio, mode)
            )
        _add_plot_setting(menu, "Show ROI outline", self.show_roi_checkbox)
        _add_plot_setting(menu, "Subtract background", self.bg_checkbox)
        if panel == "height_map":
            self._add_height_map_settings(menu)
            return
        if panel == "m2":
            m2_panel = self.m2_panel
            _add_plot_setting(menu, "Frames per point", m2_panel.frames_selector)
            _add_plot_setting(menu, "Wavelength [nm]", m2_panel.wavelength_selector)
            _add_plot_setting(
                menu, "Save image per point", m2_panel.save_image_checkbox
            )
            return
        _add_plot_setting(menu, "Fit average frames", self.analysis_avg_selector)
        fit = menu.addMenu("Fit")
        for text, control in (
            ("Symmetric Gaussian", self.symmetric_fit_checkbox),
            ("Allow center outside ROI", self.fit_center_outside_roi),
            ("Allow widths larger than ROI", self.fit_width_larger_than_roi),
        ):
            _add_plot_setting(fit, text, control)
        unit = self.fit_width_unit.get()
        widths = self.fit_width_um_fields if unit == "µm" else self.fit_width_fields
        for text, control in zip(("Min width", "Max width"), widths):
            _add_plot_setting(fit, f"{text} [{unit}] (0 = no limit)", control)
        if panel in self.profile_fits:
            _add_plot_setting(menu, "Show fit in profile", self.profile_fits[panel])
            _add_plot_setting(
                menu, "Average profile frames", self.profile_average_fields[panel]
            )
            _add_plot_setting(
                menu, "Max redraw FPS (0 = unlimited)", self.profile_rate_fields[panel]
            )
        elif panel == "stability":
            _add_plot_setting(
                menu, "Duration [min]", self.stability_panel.duration_selector
            )
            button = self.stability_panel.start_button.widget
            menu.addAction(button.text(), button.click)
        elif panel == "metrics":
            metrics = self.roi_metrics_plot_widget
            _add_plot_setting(menu, "History [s]", self.metrics_seconds_selector)
            _add_plot_setting(menu, "Metrics average frames", self.metrics_avg_selector)
            _add_plot_setting(
                menu, "Max redraw FPS (0 = unlimited)", metrics.redraw_rate
            )
            _add_plot_setting(menu, "Show X axis", metrics.show_x_axis)
            _add_plot_setting(
                menu, "Record while minimized", metrics.background_history
            )
            _add_plot_setting(menu, "D80 as 1/e² diameter", self.normalize_d80)
            plots = menu.addMenu("Show plots")
            for key, control in self.metric_checkboxes.items():
                if not control.isHidden():
                    _add_plot_setting(plots, METRIC_LABELS[key], control)
            thresholds = fit.addMenu("Fit error colors")
            for color, control in zip(
                ("Yellow", "Orange", "Red"), self.fit_error_fields
            ):
                _add_plot_setting(thresholds, f"{color} at [%]", control)

    def _add_height_map_settings(self, menu: QMenu) -> None:
        _add_plot_setting(menu, "Average frames", self.camera_avg_selector)
        _add_plot_setting(
            menu,
            "Max redraw FPS (0 = unlimited)",
            self.height_map_panel.rate_selector,
        )
        for control in (
            self.height_map_panel.match_full_colors,
            self.height_map_panel.show_fit,
            self.height_map_panel.depth_colors,
            self.height_map_panel.shading,
        ):
            label = control.label
            action = menu.addAction(label.text() if label else control.objectName())
            action.setCheckable(True)
            action.setChecked(control.get())
            action.triggered.connect(control.set_and_trigger)
        colors = menu.addMenu("Colors")
        for name in self._colormap_entries():
            action = colors.addAction(name)
            action.setCheckable(True)
            action.setChecked(name == self.colormap_dropdown.get())
            action.triggered.connect(partial(self._select_plot_colormap, name))
        color_range = menu.addMenu("Color range")
        for value, label in enumerate(("Image", "100%", "Custom")):
            action = color_range.addAction(label)
            action.setCheckable(True)
            action.setChecked(value == self.cmap_radio.get())
            action.triggered.connect(
                partial(self._choose_option, self.cmap_radio, value)
            )
        _add_plot_setting(color_range, "Min [%]", self.cmap_min_selector)
        _add_plot_setting(color_range, "Max [%]", self.cmap_max_selector)
        color_range.addAction(
            "Use current ROI range", lambda: self._use_current_range(roi=True)
        )
        views = menu.addMenu("View")
        for name, button in self.height_map_panel.view_buttons.items():
            views.addAction(name, button.click)
        heights = menu.addMenu("Height limits")
        for label, lock, field in zip(
            ("Min", "Max"),
            self.height_map_panel.height_locks,
            self.height_map_panel.height_fields,
        ):
            action = heights.addAction(lock.text())
            action.setCheckable(True)
            action.setChecked(lock.isChecked())
            action.triggered.connect(lock.setChecked)
            _add_plot_setting(heights, f"{label} height [%]", field)

    def _select_plot_colormap(self, name: str, _checked: bool = False) -> None:
        self.colormap_dropdown.set_and_trigger(name)

    def _build_profile_panel(self, key: str):
        plot = ProfilePlot()
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(2, 2, 2, 2)
        header = ScrollingRow(align_right=True)  # scrolls: the tab can get narrow
        show_fit = Checkbox(self._sync_fit_demand, label="Show Fit", start_value=True)
        name = "profile_show_fit" if key == "profile" else "profile_max_show_fit"
        show_fit.setObjectName(name)
        pin = _toggle_button("📌", "Pin the current profile peaks")
        pin.toggled.connect(plot.set_pin_lines_enabled)
        track = _toggle_button(
            "Max", "Show the highest profile peaks since switching on"
        )
        track.toggled.connect(plot.set_max_tracking_enabled)
        rate = FloatSelector(
            start_value=1 / config.PROFILE_PLOT_REFRESH_S,
            min_float=0,
            max_float=240,
            decimals=1,
            label="Max FPS",
        )
        rate.widget.setSpecialValueText("Unlimited")
        rate.setObjectName(f"{key}_redraw_fps")
        average = IntSelector(
            self._sync_profile_averages,
            start_value=1,
            min_int=1,
            max_int=1000,
            label="Average frames",
        )
        average.setObjectName(f"{key}_average_frames")
        average.setToolTip(
            "Average the horizontal and vertical profiles over acquired frames."
        )
        self.profile_rate_fields[key] = rate
        self.profile_average_fields[key] = average
        for control in (rate, average, show_fit, track, pin):
            header.addWidget(control)
        layout.addWidget(header)
        layout.addWidget(plot, 1)
        self.profile_plots[key] = plot
        self.profile_fits[key] = show_fit
        self.profile_panels[key] = panel

    def _choose_option(
        self, options: RadioButtons, index: int, _checked: bool = False
    ) -> None:
        """Select option ``index`` as if clicked (from a menu action)."""
        options.set_and_trigger(index)

    def _show_dock_title_menu(
        self, dock: QDockWidget, title_bar: QWidget, position: QPoint
    ) -> None:
        self.workspace.show_dock_menu(dock, title_bar.mapToGlobal(position))

    def _make_dock_title(self, dock: QDockWidget):
        title_bar = QWidget(dock)
        layout = QHBoxLayout(title_bar)
        layout.setContentsMargins(4, 0, 4, 0)
        title = QLabel(dock.windowTitle())
        title.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        title_bar.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        title_bar.customContextMenuRequested.connect(
            partial(self._show_dock_title_menu, dock, title_bar)
        )
        dock.windowTitleChanged.connect(title.setText)
        layout.addWidget(title, 1)
        if dock.objectName() == "view_roi":
            layout.addWidget(self.roi_same_cmap_checkbox)
        return_button = QToolButton(title_bar)
        return_button.setObjectName("return_to_tabs")
        return_button.setIcon(
            self.style().standardIcon(QStyle.StandardPixmap.SP_TitleBarMinButton)
        )
        return_button.setToolTip("Back to tabs")
        return_button.setAccessibleName("Back to tabs")
        return_button.setAutoRaise(True)
        return_button.clicked.connect(lambda: self.workspace.return_to_tabs(dock))
        return_button.hide()
        layout.addWidget(return_button)
        self.workspace.watch_dock(dock, return_button, title)
        return title_bar

    def _on_dock_visibility(self, key: str, visible: bool) -> None:
        if visible:
            self._visible_docks.add(key)
        else:
            self._visible_docks.discard(key)
        if key == "metrics":
            self._last_metrics_plot_draw_t = 0.0
            self._metrics_fps = None
            self._on_metrics_visibility()
        if key in self.profile_plots:
            self._sync_profile_averages()
        QTimer.singleShot(0, self._sync_fit_demand)

    def _sync_profile_averages(self, *_):
        self.settings.profile_averages = {
            key: field.get()
            for key, field in self.profile_average_fields.items()
            if key in self._visible_docks and not self.settings.window_minimized
        }

    def _build_shortcuts(self):
        for text, shortcut, slot in (
            ("Save Snapshot", "Ctrl+S", self._on_snapshot_click),
            ("Start/Stop Recording", "Ctrl+R", self._on_record_click),
            ("Start/Stop Data Log", "Ctrl+L", self._on_log_click),
            ("Take Background", "Ctrl+B", self._on_take_background_click),
            ("Reset Power Peak Line", "Ctrl+P", self._reset_peak_hold),
            ("Show/Hide Sidebar", "Ctrl+H", self.sidebar.toggle_expanded),
            ("Measure Distance", "M", self._toggle_measure),
        ):
            action = QAction(text, self)
            action.setShortcut(QKeySequence(shortcut))
            action.triggered.connect(slot)
            self.addAction(action)

    def _build_status_bar(self):
        status_bar = self.statusBar()
        status_bar.setStyleSheet("QStatusBar::item { border: none; }")
        self._bottom_timer = QTimer(self)
        self._bottom_timer.setSingleShot(True)
        self._bottom_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._bottom_timer.timeout.connect(self._refresh_bottom_bar)
        self.status_message = QLabel()
        self.status_message.setTextFormat(Qt.TextFormat.PlainText)
        self.status_message.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        self.status_message.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )
        self.status_readouts = BottomReadoutLabel()
        self.status_readouts.setTextFormat(Qt.TextFormat.PlainText)
        self.status_readouts.setMinimumWidth(1)
        self.status_readouts.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred
        )
        self.status_readouts.hide()
        self.status_activity = QLabel("")
        self.status_activity.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        self.status_activity.setStyleSheet("color: #e5484d; font-weight: 700;")
        self.status_bg_button = Button(
            self._on_take_background_click,
            "BG",
            tooltip="Take background (Ctrl+B)",
        )
        self.status_snapshot_button = Button(
            self._on_snapshot_click, "", tooltip="Save snapshot (Ctrl+S)"
        )
        self.status_screenshot_button = Button(
            self._on_screenshot_click, "Screen", tooltip="Save annotated screenshot"
        )
        self.status_screenshot_button.widget.setAccessibleName(
            "Save annotated screenshot"
        )
        self.status_bg_checkbox = Checkbox(
            self._on_subtract_background_change, restore_closed_state=False
        )
        self.status_snapshot_button.widget.setIcon(
            _snapshot_icon(self.palette().buttonText().color())
        )
        self.status_snapshot_button.widget.setAccessibleName("Snapshot")
        self.status_bg_checkbox.widget.setText("Sub. BG")
        self.status_bg_checkbox.setToolTip(
            "Subtract the saved background. Block the beam first if no background is saved."
        )
        self.status_help_button = Button(
            self._show_shortcuts, "?", tooltip="Keyboard shortcuts and mouse controls"
        )
        self.status_help_button.widget.setAccessibleName("Help")
        self.status_exposure_selector = FloatSelector(
            None, start_value=0.0, min_float=-1e6, max_float=1e7, step=1, decimals=2,
            label="Exp.", label_pos="left", restore_closed_state=False,
        )  # fmt: skip
        self.status_exposure_selector.add_slider(inline=True)
        self.status_exposure_selector.setFixedWidth(260)
        self.status_exposure_selector.trigger_function = (
            self.exposure_selector.set_and_trigger
        )
        self.status_measure_button = Button(
            self._toggle_measure, "Measure", tooltip="Measure a distance: click two "
            "points in the image (M). Esc or right click ends it."
        )  # fmt: skip
        self.status_record_button = Button(
            self._on_record_click, "Rec", tooltip="Start or stop recording (Ctrl+R)"
        )
        self.status_digital_gain_selector = self._make_digital_gain_selector(
            inline=True
        )
        self.status_digital_gain_selector.setFixedWidth(280)
        self.status_controls = {
            "help": self.status_help_button,
            "background": self.status_bg_button,
            "subtract": self.status_bg_checkbox,
            "snapshot": self.status_snapshot_button,
            "screenshot": self.status_screenshot_button,
            "exposure": self.status_exposure_selector,
            "visual_gain": self.status_digital_gain_selector,
            "record": self.status_record_button,
            "measure": self.status_measure_button,
        }
        for control in self.status_controls.values():
            status_bar.addWidget(control)
        status_bar.addWidget(self.status_readouts, 1)
        for label in (
            self.status_activity,
            self.status_message,
        ):
            status_bar.addPermanentWidget(label)
        if self.output_terminal is not None:
            self.output_terminal.message_changed.connect(self._on_message_changed)

    def _update_bottom_controls(self):
        self.status_record_button.widget.setText(
            "Stop" if self.acquisition.recorder.is_recording else "Rec"
        )
        selected = set()
        for key, control in self.status_controls.items():
            enabled = self.bottom_button_options[key].get()
            if key == "exposure":
                enabled = enabled and self.exposure_selector.isEnabled()
            if enabled:
                selected.add(key)
            if isinstance(control, Button):
                button = control.widget
                content = button.fontMetrics().horizontalAdvance(button.text())
                width = max(27, content + 14)
                if button.width() != width or button.minimumWidth() != width:
                    button.setFixedWidth(width)
        return selected

    def _on_message_changed(self, message: str) -> None:
        if message.startswith(("Connected to ", "Disconnected from ", "Traceback (")):
            return
        self.status_message.setText(
            message if len(message) <= 24 else message[:21] + "..."
        )
        self.status_message.setToolTip(message)
        self._refresh_bottom_bar()

    def _add_tooltips(self):
        tips = {
            self.source_dropdown: "Camera to use. The type is detected from the device; "
            "a COM port is a FLIR Boson's control port.",
            self.pixel_size_selector: "Pixel pitch of this camera. Enter 0 to unset it. Remembered per camera type.",
            self.exposure_selector: "The camera's real exposure time in its own unit (see "
            "the label); only for cameras that support it. Remembered per camera type. "
            "A typed value is applied with Enter or when leaving the field; the slider "
            "(logarithmic, over the camera's range), arrow keys and the mouse wheel over "
            "the field apply at once.",
            self.gain_selector: "The camera's real gain in its own unit; remembered per type",
            self.rotation_radio: "Rotate the image (counter-clockwise)",
            self.mirror_checkbox: "Mirror the image left-right",
            self.take_bg_button: "Block the beam! Averages the frames of 'Average over' "
            "and saves them as background (Ctrl+B)",
            self.bg_seconds_selector: "How long to average the background (min. one frame)",
            self.bg_checkbox: "Subtract the saved background. Block the beam first if "
            "no background is saved.",
            self.camera_avg_selector: "Moving average for the image, measurements and saves. "
            "The full-image power fill and warning use the current camera frame.",
            self.colormap_dropdown: "Colors of the image, the ROI view and the 3D map",
            self.cmap_radio: "Image maps colors to the current image minimum and maximum. "
            "100% maps to 0–100% power. Custom uses your limits.",
            self.cmap_use_current_button: "Copy the current image range and switch to Custom",
            self.cmap_use_roi_range_button: "Copy the active ROI's range and switch to Custom",
            self.grid_lines_selector: "Number of grid lines over the image (0 = off)",
            self.show_x_checkbox: "Drag the X or move it with the arrow keys",
            self.show_circle_checkbox: "Drag from inside the circle or move it with the arrow keys. The X takes priority where they overlap.",
            self.ruler_checkbox: "The scale bar measures between the centers of the end ticks, using Camera → Pixel size.",
            self.roi_mode_radio: "What the fit, profiles and measurements use. ROI: the red "
            "rectangle. Full: the whole image. Zoomed: the visible part of the full image "
            "(wheel or pinch: zoom, drag or two-finger scroll: move, double-click: whole "
            "image).",
            self.roi_same_cmap_checkbox: "Color the ROI view like the full image (else its "
            "own min..max)",
            self.analysis_avg_selector: "Additional frame averaging for Gaussian fitting",
            self.metrics_avg_selector: (
                "Additional frame averaging for ROI power, peak position, D4σ and D80"
            ),
            self.show_fit_checkbox: "Draw the fitted 1/e² ellipse",
            self.metrics_seconds_selector: "Time span of the Metrics panel",
            self.dead_correct_checkbox: "Replace marked pixels by their neighbors' median",
            self.dead_sigma_selector: "Detection: how far (in robust standard deviations) "
            "a background pixel may differ from its neighbors",
            self.detect_dead_button: "Find hot/dead pixels in the saved background",
            self.clear_dead_button: "Forget all marked pixels",
            self.undo_dead_button: "Restore the marked pixels before the last change "
            "(detection, clearing or Ctrl+click)",
            self.snapshot_button: "Save the averaged image in the chosen format (Ctrl+S)",
            self.snapshot_format_dropdown: "TIFF holds a color preview plus the raw data",
            self.snapshot_path_selector: "Relative paths are saved in captures/snapshots",
            self.screenshot_checkbox: "Also save a PNG of the visible main panel and power bar "
            "with measurement details below",
            self.record_button: "Record a video with the settings below (Ctrl+R)",
            self.record_format_dropdown: "Raw TIFF keeps all bits and can be played back "
            "with the 'Video file' camera source",
            self.record_path_selector: "Relative paths are saved in captures/recordings",
            self.log_button: "Write the ticked values to a CSV file every 'Every' seconds "
            "(Ctrl+L)",
            self.log_metrics_list: "Tick the values to log",
            self.log_path_selector: "Relative paths are saved in captures/logs",
            self.simulate_warning_checkbox: "Show the power warning banner for testing",
            self.simulated_beam_checkbox: "For trying things out without a camera: a "
            "synthetic beam (settings in cameras/simulated/settings.py) replaces the "
            "camera chosen above",
            self.reset_gui_button: "Start with default settings next time",
        }
        for widget, text in tips.items():
            widget.setToolTip(text)
        self.power_column.setToolTip(
            "Brightest pixel. Double click or right click: reset the red peak line"
        )

    def _sync_all(self):
        self._set_roi_mode(self.roi_mode_radio.get())
        self._on_stability_quantities()
        self._toggle_x_marker(self.show_x_checkbox.get())
        self._on_marker_snap_change(None)
        self._sync_fit_width_controls()
        self._on_metrics_history_change(self.metrics_seconds_selector.get())
        self._toggle_ruler(self.ruler_checkbox.get())
        self._set_grid_lines(self.grid_lines_selector.get())
        self._on_colormap_change(self.colormap_dropdown.get())
        self._on_colormap_mode_change(self.cmap_radio.get())
        self._on_metrics_visibility()
        self._update_dead_pixel_label()
        self._sync_required_fit_error_plot()
        self._on_bottom_settings_change()

    # --- Small handlers ---

    def _source_entries(self):
        sources = list_sources(all_installs=self.offer_package_installs.get())
        self._camera_sources = {source.key: source for source in sources}
        recency = {key: index for index, key in enumerate(self._recent_cameras)}
        sources.sort(
            key=lambda source: (
                bool(source.install_packages or source.setup_for),  # after real cameras
                source.integrated,
                -source.usb_arrival,
                recency.get(source.history_key, len(recency)),
            )
        )
        entries = [
            (source.key, source.description)
            for source in sources
            if not (self.hide_integrated_camera.get() and source.integrated)
        ]
        if self.simulated_beam_checkbox.get():
            entries.insert(0, (SIMULATED_KEY, "Debug: Simulated Beam"))
        return entries

    def _restore_camera_selection(self):
        selection = self.gui_state.value("camera/source_selection")
        saved: dict[object, object] = selection if isinstance(selection, dict) else {}
        self._last_camera_source = str(saved.get("last_camera", ""))
        self._apply_camera_selection(str(saved.get("active", "")))

    def _toggle_simulated_beam(self, state: bool) -> None:
        self._on_source_selected(SIMULATED_KEY if state else self._last_camera_source)

    def _apply_camera_selection(self, key: str) -> None:
        debug_enabled = key == SIMULATED_KEY
        debug_changed = self.simulated_beam_checkbox.get() != debug_enabled
        self.simulated_beam_checkbox.set(debug_enabled)
        if (
            self.source_dropdown.get() != key
            or debug_changed
            or self.settings.source != key
        ):
            self.source_dropdown.set(key)
            self.source_dropdown.forget_last_trigger()
        if self.settings.source != key:
            self.settings.source = key
            self._disconnected_source = None
            self._update_warning_banner(immediate=True)
            self.acquisition.request_reconnect()

    def _on_colormap_change(self, name: str) -> None:
        if name not in COLORMAPS:
            return
        self.settings.colormap = name
        if name != self._committed_colormap:
            self._committed_colormap = name
            self._colormap_history_timer.start()

    def _preview_colormap(self, name: str) -> None:
        if (
            self.colormap_dropdown.widget.view().isVisible()
            and name in COLORMAPS
            and name != self.settings.colormap
        ):
            self.settings.colormap = name
            self._colormap_preview_changed = True
            self._colormap_history_timer.stop()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if not self._ui_built:  # the watched widgets may not exist yet
            return super().eventFilter(watched, event)
        if event.type() in (
            QEvent.Type.MouseButtonRelease,
            QEvent.Type.KeyRelease,
        ) and isinstance(watched, QWidget):
            self._note_used_setting(watched)
        if watched is self.roi_view_image and isinstance(event, QMouseEvent):
            return self._roi_view_mouse(event)
        if watched is self.sidebar.column and event.type() in (
            QEvent.Type.Show,
            QEvent.Type.Hide,
        ):
            QTimer.singleShot(0, self._refresh_bottom_bar)
            return False
        if event.type() == QEvent.Type.Resize and isinstance(watched, QDockWidget):
            self._mark_layout_interaction()  # draw less while panels are resized
            return False
        dropdown = self.colormap_dropdown
        if watched is self._colormap_popup_view and event.type() == QEvent.Type.Hide:
            QTimer.singleShot(0, lambda: self._finish_colormap_preview(dropdown.get()))
        return super().eventFilter(watched, event)

    def _finish_colormap_preview(self, selected: str) -> None:
        self._on_colormap_change(selected)
        if self._colormap_preview_changed:
            self._colormap_preview_changed = False
            self._colormap_history_timer.start()

    def _colormap_entries(self):
        return list(dict.fromkeys(("Default", *self._recent_colormaps, *COLORMAPS)))

    def _commit_recent_colormap(self):
        name = self._committed_colormap
        if name is None or name == "Default":
            return
        self._recent_colormaps = list(dict.fromkeys((name, *self._recent_colormaps)))
        if not self.gui_state.do_not_save_on_next_close:
            self.gui_state.setValue("display/recent_colormaps", self._recent_colormaps)
            self.gui_state.sync()

    def _set_fit_overlay(self, key: str, visible: bool) -> None:
        setattr(self.settings, key, bool(visible))
        self._sync_fit_demand()

    def _finish_build(self) -> None:
        """Bring the widgets up to date with what was set while they were built."""
        self._ui_built = True
        self._watch_sidebar_settings()
        self.stability_panel.set_quantities(self.settings.stability_quantities)
        self.roi_metrics_plot_widget.set_history_window(self.settings.metrics_history_s)
        self._toggle_ruler(self.ruler_checkbox.get())
        self._sync_fit_width_controls()
        self._on_bottom_settings_change()

    def _sync_fit_demand(self, *_signal_args: object) -> None:
        if not self._ui_built:
            return
        settings = self.settings
        visible = set() if settings.window_minimized else self._visible_docks
        image_overlay = bool(visible.intersection(("full", "roi"))) and (
            settings.show_fit
            or settings.show_fit_minor
            or settings.show_fit_major
            or settings.show_fit_center
        )
        profile_overlay = any(
            key in visible and checkbox.get()
            for key, checkbox in self.profile_fits.items()
        )
        fit_plot = settings.metrics_history_active and any(
            self.metric_checkboxes[key].get()
            for key in (*FIT_METRIC_PLOTS, "fit_error")
        )
        fit_readout = not settings.window_minimized and (
            self._bottom_requires_fit_error() or self.bottom_readouts["fit_error"].get()
        )
        demand = (
            image_overlay
            or ("height_map" in visible and self.height_map_panel.show_fit.get())
            or profile_overlay
            or fit_plot
            or fit_readout
            or self._log_needs_fit
            or "stability" in self._active_operations
        )
        if settings.fit_enabled != demand:
            settings.fit_enabled = demand
            self._invalidate_fit()

    def _toggle_symmetric_fit(self, state: bool) -> None:
        if self.settings.symmetric_fit != bool(state):
            self.settings.symmetric_fit = bool(state)
            self._invalidate_fit()

    def _change_fit_constraint(self, name: str, value: object) -> None:
        if getattr(self.settings, name) != value:
            setattr(self.settings, name, value)
            self._invalidate_fit()

    def _make_fit_width_fields(self, unit: str, key: str):
        fields = []
        for name in ("min", "max"):
            field = FloatSelector(
                None, start_value=0, min_float=0, max_float=1e9, step=1,
                decimals=0 if key == "px" else 2,
                label=f"{name.title()} width [{unit}]", empty_at_minimum=True,
            )  # fmt: skip
            field.trigger_function = lambda _value, key=key: self._on_fit_width_change(
                key
            )
            field.setObjectName(f"fit_{name}_width_{key}")
            field.setToolTip(
                "Applies to both Gaussian 1/e² diameters. Leave blank for no limit."
            )
            fields.append(field)
        return fields

    def _on_fit_intensity_change(self, _value):
        bounds = tuple(
            tuple(
                field.get() if field.get() != field.get_minimum() else None
                for field in fields
            )
            for fields in self.fit_intensity_fields.values()
        )
        invalid = any(
            low is not None and high is not None and low > high for low, high in bounds
        )
        if not invalid:
            (a_min, a_max), (o_min, o_max), (p_min, p_max) = bounds
            lowest_peak = (a_min or 0) + o_min if o_min is not None else None
            highest_peak = (
                a_max + o_max if a_max is not None and o_max is not None else None
            )
            invalid = (
                p_min is not None and highest_peak is not None and p_min > highest_peak
            ) or (p_max is not None and lowest_peak is not None and p_max < lowest_peak)
        self.fit_intensity_message.setText(
            "These intensity limits have no common solution."
        )
        self.fit_intensity_message.setVisible(invalid)
        self._change_fit_constraint("fit_intensity_bounds", bounds)

    def _on_fit_intensity_unit_change(self, unit: str) -> None:
        for name, fields in self.fit_intensity_fields.items():
            for edge, field in zip(("Min", "Max"), fields):
                field.label.setText(f"{edge} {name} [{unit}]")
        self._change_fit_constraint("fit_intensity_unit", unit)

    def _on_fit_width_unit_change(self, unit: str) -> None:
        self._change_fit_constraint("fit_width_limit_unit", unit)
        self._sync_fit_width_controls()

    def _on_fit_width_change(self, key: str) -> None:
        fields = self.fit_width_fields if key == "px" else self.fit_width_um_fields
        minimum, maximum = (field.get() or None for field in fields)
        self._change_fit_constraint(f"fit_width_limits_{key}", (minimum, maximum))
        self._sync_fit_width_controls()

    def _sync_fit_width_controls(self):
        calibrated = self.settings.pixel_size_um is not None
        physical = self.settings.fit_width_limit_unit == "µm"
        model = self.fit_width_unit.widget.model()
        micrometers = model.item(1) if isinstance(model, QStandardItemModel) else None
        if micrometers is not None:
            micrometers.setEnabled(calibrated)
        for field in self.fit_width_fields:
            field.setVisible(not physical)
        for field in self.fit_width_um_fields:
            field.setVisible(physical)
            field.setEnabled(calibrated)
        minimum, maximum = (
            self.settings.fit_width_limits_um
            if physical
            else self.settings.fit_width_limits_px
        )
        message = ""
        if physical and not calibrated:
            message = "µm limits paused. Set Camera → Pixel size."
        elif minimum is not None and maximum is not None and minimum > maximum:
            message = "Min width is greater than max width."
        self.fit_width_message.setText(message)
        self.fit_width_message.setVisible(bool(message))

    def _on_fit_error_threshold_change(self, _value):
        yellow, orange, red = (field.get() for field in self.fit_error_fields)
        valid = yellow <= orange <= red
        self.fit_error_threshold_message.setVisible(not valid)
        if valid:
            self._fit_error_thresholds = (yellow, orange, red)
            self.roi_metrics_plot_widget.fit_error_plot.set_thresholds(
                self._fit_error_thresholds
            )
            self._refresh_bottom_bar()

    def _invalidate_fit(self):
        self.shared.fit_epoch.set(self.shared.fit_epoch.get() + 1)
        self.shared.fit_job.set(None)
        self.shared.fit_result.set(None)
        self.shared.fit_limit_result.set(None)
        self.shared.fit_result_time.set(float("-inf"))
        self._last_status = replace(
            self._last_status, fit_summary=None, fit_limits=(), fit_fps=None
        )
        self._refresh_bottom_bar()

    def _set_roi_mode(self, mode: int | None) -> None:
        mode = RoiMode(mode if mode is not None else RoiMode.ROI)
        self.settings.use_roi = mode != RoiMode.FULL
        view = self.image_view
        if (mode == RoiMode.ZOOMED) != view.zoom_enabled:
            view.set_zoom_enabled(mode == RoiMode.ZOOMED, view.current_roi())
        view.set_roi_visible(mode == RoiMode.ROI and self.show_roi_checkbox.get())
        self.show_roi_checkbox.setEnabled(mode == RoiMode.ROI)
        self.roi_same_cmap_checkbox.setEnabled(mode != RoiMode.FULL)
        roi_dock = self.docks.get("roi")
        if roi_dock is not None:
            if mode == RoiMode.ROI:
                self.workspace.mode_hidden.discard(roi_dock)
            else:
                self.workspace.mode_hidden.add(roi_dock)
            if roi_dock.isHidden() != (mode != RoiMode.ROI):
                # Full shows the whole image and Zoomed the region itself: no ROI view
                roi_dock.setVisible(mode == RoiMode.ROI)

    def _on_stability_activity(self, active: bool) -> None:
        if not active:  # a finished run takes the quantities chosen meanwhile
            self._on_stability_quantities()

    def _on_stability_quantities(self) -> None:
        if self._ui_built and self.stability_panel.run.running:
            return  # a running measurement keeps its quantities
        chosen = frozenset(
            key for key, checkbox in self.stability_checkboxes.items() if checkbox.get()
        )
        self.settings.stability_quantities = chosen
        if self._ui_built:
            self.stability_panel.set_quantities(chosen)

    def _on_normalize_d80(self, enabled: bool) -> None:
        self.roi_metrics_plot_widget.set_d80_normalized(bool(enabled))
        self._refresh_bottom_bar()

    def _on_metrics_history_change(self, seconds: float) -> None:
        self.settings.metrics_history_s = float(seconds)
        if self._ui_built:
            self.roi_metrics_plot_widget.set_history_window(seconds)

    def _on_marker_snap_change(self, _mode):
        for selector, marker in zip(self.marker_snap.values(), self.image_view.markers):
            marker.set_locked(selector.get() != "Manual")  # no dragging against "Peak"
        self._snap_markers()

    def _on_metrics_background_change(self, active: bool) -> None:
        was_collecting = self.settings.metrics_history_active
        self.settings.metrics_in_background = bool(active)
        self._on_metrics_visibility(was_collecting)
        self._sync_fit_demand()

    def _on_metrics_visibility(self, was_collecting: bool | None = None) -> None:
        if was_collecting is None:
            was_collecting = self.settings.metrics_history_active
        self.settings.metrics_enabled = (
            "metrics" in self._visible_docks or self.settings.metrics_in_background
        )
        if was_collecting and not self.settings.metrics_history_active:
            self.metrics_loop.pause_history()

    def _set_metric_visible(self, key: str, visible: bool) -> None:
        if key != "fit_error":
            self.roi_metrics_plot_widget.set_metric_visible(key, visible)
        if key in FIT_METRIC_PLOTS or key == "fit_error":
            self._sync_required_fit_error_plot()
            self._sync_fit_demand()
        if key in SIZE_PLOT_LABELS:
            selected = self.settings.size_plots
            self.settings.size_plots = selected | {key} if visible else selected - {key}

    def _sync_required_fit_error_plot(self):
        required = any(self.metric_checkboxes[key].get() for key in FIT_METRIC_PLOTS)
        checkbox = self.metric_checkboxes["fit_error"]
        checkbox.setVisible(not required)
        self.roi_metrics_plot_widget.set_metric_visible(
            "fit_error", required or checkbox.get()
        )

    def _reset_peak_hold(self):
        self.acquisition.reset_peak_hold()

    def _show_shortcuts(self):
        QMessageBox.information(self, "Shortcuts and Mouse", SHORTCUT_HELP)

    def _on_log_click(self):
        if self.data_log.running:
            self._stop_log()
            return
        keys = self.log_metrics_list.get_saved_state()
        if not keys:
            log.log(PROBLEM, "Tick at least one value to log")
            return
        base = strip_ending(
            resolve_save_path(self.log_path_selector.get(), "logs"), SNAPSHOT_ENDINGS
        )
        target = self._output_target(base, ".csv", "Data log file")
        if target is None:
            return
        path = unique_path(target[0], ".csv", target[1])
        self.data_log.start(
            path,
            keys,
            self.log_interval_selector.get(),
            self.log_duration_selector.get() * 60,
        )
        self.settings.logged_sizes = frozenset(
            key
            for column in keys
            if (key := column.rsplit("_", 1)[0]) in MODEL_FREE_SIZES
        )
        self.settings.logging_enabled = True
        self._log_needs_fit = any(k.startswith("fit_") or k == "width_um" for k in keys)
        self._sync_fit_demand()
        self._set_operation_active("data log", True)
        self._log_timer.start(50)
        self.log_button.widget.setText("Stop Data Log (Ctrl+L)")
        self._update_activity()
        log.info(f"Logging to {path.name} ...")

    def _log_tick(self):
        values: dict[str, float | None] = dict(self.shared.latest_metrics.get() or {})
        status = self._last_status
        values["frame_max_percent"] = status.max_percent
        values["fps"] = status.fps
        try:
            if self.data_log.add(values):
                return
        except OSError as error:
            log.error(f"Could not write the data log: {error}")
        self._stop_log()

    def _stop_log(self):
        was_running = self._log_timer.isActive()
        try:
            self.data_log.stop()
        except OSError as error:
            log.error(f"Could not close the data log: {error}")
        self._log_timer.stop()
        self.settings.logging_enabled = False
        self.settings.logged_sizes = frozenset()
        self._log_needs_fit = False
        self._sync_fit_demand()
        self._set_operation_active("data log", False)
        self.log_button.widget.setText("Start Data Log (Ctrl+L)")
        self._update_activity()
        if was_running and self.data_log.path is not None:
            log.info(f"Logged {self.data_log.rows} rows")
            self._print_html(saved_path_html(self.data_log.path))

    def _update_activity(self):
        parts = []
        if self.acquisition.recorder.is_recording:
            parts.append("● REC")
        if self.data_log.running:
            parts.append("● LOG")
        self.status_activity.setText("  ".join(parts))

    def _set_operation_active(self, operation: str, active: bool) -> None:
        if active:
            self._active_operations.add(operation)
        else:
            self._active_operations.discard(operation)
        self._update_sleep_request()
        if operation == "stability":
            self.settings.stability_enabled = active
            self._sync_fit_demand()

    def _update_sleep_request(self):
        active = bool(self._active_operations)
        if self.settings.capture_active == active:
            return
        self.settings.capture_active = active
        try:
            set_windows_awake(active)
        except OSError as error:
            log.warning(f"{error}")

    # --- Worker signals ---

    @Slot(object)
    def _on_status(self, status: Status):
        self._last_status = status
        if status.max_percent is not None:
            self.power_bar.set(status.max_percent)
            self.power_label.setText(f"{status.max_percent:.1f}")
        self._update_power_markers(status)
        self._update_power_palette()
        self._update_warning_banner()
        self._auto_lower_exposure(status)
        now = time.monotonic()
        if now - self._last_range_update >= 0.2:
            self._last_range_update = now
            for label, title, values in (
                (
                    self.cmap_range_label,
                    "Current full range",
                    status.image_range_percent,
                ),
                (
                    self.cmap_roi_range_label,
                    "Current ROI range",
                    status.roi_range_percent,
                ),
            ):
                text = (
                    f"{values[0]:.1f} to {values[1]:.1f} %"
                    if values is not None
                    else "—"
                )
                label.setText(f"{title}: {text}")
        if not self._bottom_timer.isActive():
            remaining = 1 / self.bottom_rate.get() - (
                time.monotonic() - self._last_bottom_update
            )
            if remaining <= 0:
                self._refresh_bottom_bar()
            else:
                self._bottom_timer.start(ceil(1000 * remaining))

    def _on_two_photon_change(self, enabled: bool) -> None:
        enabled = bool(enabled)
        if enabled != self.settings.two_photon_correction:
            self.settings.two_photon_correction = enabled
            self._invalidate_fit()
            self.metrics_loop.request_reset()
            self.roi_metrics_plot_widget.reset_history()
            for plot in self.profile_plots.values():
                plot.reset_history()

    def _on_power_level_dragged(self, fraction: float) -> None:
        self._reminder_level = fraction
        self.gui_state.setValue("power_bar/reminder_percent", round(100 * fraction, 1))
        self._sync_power_level()

    def _sync_power_level(self):
        auto = None
        if self._camera is not None and self._auto_exposure_available():
            auto = self.auto_exposure_level.get() / 100
        progress = self.power_bar.progress
        progress.set_draggable_level(self._reminder_level)
        progress.set_draggable_level(auto, "exposure")

    def _on_power_arrow_moved(self, key: str, fraction: float) -> None:
        if key == "exposure":
            self.auto_exposure_level.set_and_trigger(round(100 * fraction, 1))

    def _auto_exposure_available(self) -> bool:
        camera = self._camera
        return (
            camera is not None
            and self.auto_exposure_checkbox.get()
            and camera.exposure_unit not in (None, "OpenCV units")  # log2 values
            and self.exposure_selector.isEnabled()
        )

    def _auto_lower_exposure(self, status: Status) -> None:
        """Shorten the exposure once the peak reaches the black arrow (see its setting)."""
        peak = status.max_percent
        if peak is None or not self._auto_exposure_available():
            return
        trigger = self.auto_exposure_level.get()
        now = time.monotonic()
        if peak < trigger or now < self._auto_exposure_hold_until:
            return
        current = self.settings.exposure
        camera = self._camera
        if camera is None or current is None or current <= 0:
            return
        # a clipped peak hides how bright the beam really is: halve and look again
        factor = 0.5 if peak >= 99.5 else self.auto_exposure_target.get() / peak
        limits = camera.exposure_limits()
        new = max(current * factor, limits[0] if limits else 0.0)
        # frames already on their way still show the old exposure
        fps = max(self.acquisition.fps or 30.0, 1.0)
        self._auto_exposure_hold_until = now + 1.0 + 3 / fps
        unit = camera.exposure_unit
        if new >= current * 0.999:
            if not self._warned_minimum_exposure:
                self._warned_minimum_exposure = True
                log.warning(
                    f"Peak at {peak:.0f} %, but the exposure is already at "
                    f"its minimum ({current:.4g} {unit}). Lower the power."
                )
            return
        self._warned_minimum_exposure = False
        self.exposure_selector.set_and_trigger(new)
        log.warning(
            f"Peak reached {peak:.0f} % (limit {trigger:g} %): camera exposure "
            f"lowered from {current:.4g} to {new:.4g} {unit}."
        )

    # --- connection, power scale, camera folder ---

    def _toggle_connection(self):
        """Disconnect (keeping the choice) or reconnect the last camera."""
        if self.settings.source:
            self._paused_source = self.settings.source
            self._apply_camera_selection("")
            log.info("Camera disconnected. Click Connect to use it again.")
        elif self._paused_source:
            self._on_source_selected(self._paused_source)
        else:
            log.log(PROBLEM, "Pick a camera in the dropdown first")
        self._update_connect_button()

    def _update_connect_button(self):
        connected = bool(self.settings.source)
        self.connect_button.widget.setText("Disconnect" if connected else "Connect")
        self.connect_button.setEnabled(connected or bool(self._paused_source))

    def _set_power_scale(
        self, zero: float | None = None, full: float | None = None
    ) -> None:
        camera = self._camera
        if camera is None:
            return
        zero = camera.zero_level if zero is None else float(zero)
        full = camera.full_scale if full is None else float(full)
        if (zero, full) == (camera.zero_level, camera.full_scale):
            return
        if not full > zero:
            log.log(PROBLEM, "The 100 % value must be above the 0 % value")
            self._load_power_scale(camera)
            return
        previous = camera.zero_level, camera.full_scale
        camera.zero_level, camera.full_scale = zero, full
        try:
            save_camera_limits(camera)
        except OSError as error:
            camera.zero_level, camera.full_scale = previous
            log.error(f"Could not save the power scale: {error}")
        self._load_power_scale(camera)

    def _reset_power_scale(self):
        camera = self._camera
        if camera is not None and camera.default_power_scale is not None:
            zero, full = camera.default_power_scale
            camera.zero_level = zero  # both at once: the pair stays valid
            self._set_power_scale(zero=zero, full=full)

    def _load_power_scale(self, camera: Camera | None) -> None:
        for selector, value in (
            (self.zero_level_selector, camera.zero_level if camera else 0.0),
            (self.full_scale_selector, camera.full_scale if camera else 255.0),
        ):
            selector.setEnabled(camera is not None)
            selector.set(value)
        changed = camera is not None and (
            (camera.zero_level, camera.full_scale) != camera.default_power_scale
        )
        self.power_scale_default_button.setEnabled(changed)
        self.open_camera_folder_button.setEnabled(camera is not None)

    def _open_camera_folder(self):
        if self._camera is None:
            return
        folder = camera_data_path(self._camera)
        folder.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    # --- distance measuring ---

    def _toggle_measure(self):
        self.image_view.set_measure_mode(not self.image_view.measure_mode)

    def _on_measure_mode_changed(self, enabled: bool) -> None:
        self.status_measure_button.widget.setText("Stop" if enabled else "Measure")
        if enabled:
            log.info("Measuring: click two points in the image (Esc ends).")

    def _on_distance_measured(self, dx: float, dy: float) -> None:
        log.info(f"Distance: {distance_text(dx, dy, self.settings.pixel_size_um)}")

    # --- file names ---

    def _output_target(
        self, base: Path, ending: str, title: str = "Save"
    ) -> tuple[Path, bool] | None:
        """(base path, overwrite) for a new file by the naming setting; None = cancelled."""
        choice = self.file_naming_dropdown.get()
        if choice == FILE_NAMING["replace"]:
            return base, True
        if choice == FILE_NAMING["time"]:
            stamped = f"{base.name}_{datetime.now():%Y-%m-%d_%H-%M-%S}"
            return base.with_name(stamped), False
        if choice == FILE_NAMING["ask"]:
            base.parent.mkdir(parents=True, exist_ok=True)
            selected, _ = QFileDialog.getSaveFileName(
                self, title, str(base.with_name(base.name + ending)), f"*{ending}"
            )
            if not selected:
                return None
            path = Path(selected)
            if path.suffix.lower() == ending.lower():
                path = path.with_suffix("")
            return path, True  # the dialog already asked before replacing
        return base, False

    def _update_power_palette(self):
        status = self._last_status
        progress = self.power_bar.progress
        rows = max(2, progress.height() - 2)
        key = None
        if self.power_bar_colormap.get() and status.colormap_limits_percent is not None:
            key = (
                status.colormap_name,
                status.colormap_limits_percent,
                status.two_photon_corrected,
                rows,
            )
        if key == self._power_palette_key:
            return
        self._power_palette_key = key
        if key is None:
            progress.set_fill_image(None)
            return
        name, (low, high), corrected, rows = key
        signal = np.linspace(100, 0, rows, dtype=np.float32)
        if corrected:
            signal = linearize_two_photon(signal, PowerScale(0, 100))
        indices = np.clip((signal - low) * (255 / (high - low)), 0, 255).astype(
            np.uint8
        )
        rgb = colormap_lut(name)[indices, 0, :]
        progress.set_fill_image(
            QImage(rgb.tobytes(), 1, rows, 3, QImage.Format.Format_RGB888).copy()
        )

    def _update_power_markers(self, status: Status) -> None:
        roi_range = status.roi_power_range_percent or status.roi_range_percent
        markers = (
            (
                roi_range[0] if roi_range is not None else None,
                _MIN_COLOR,
                "Blue · minimum",
            ),
            (status.low_percent, _LOW_COLOR, "Cyan · 5th percentile"),
            (status.median_percent, _MEDIAN_COLOR, "White · median"),
            (status.mean_percent, _MEAN_COLOR, "Violet · mean"),
            (status.high_percent, _HIGH_COLOR, "Yellow · 95th percentile"),
            (status.peak_hold_percent, _PEAK_COLOR, "Red “MAX” · highest since reset"),
        )
        bar_markers: list[tuple[float, str] | tuple[float, str, str]] = [
            (value, color) for value, color, _ in markers[:-1] if value is not None
        ]
        if status.peak_hold_percent is not None:
            # labelled, thicker line: the only marker that holds its value over time
            bar_markers.append((status.peak_hold_percent, _PEAK_COLOR, "MAX"))
        self.power_bar.set_markers(bar_markers)
        text = ["Brightest pixel. Double click, right click or Ctrl+P resets the peak."]
        if self._reminder_level is not None:
            text.append(
                f"The gold arrow only marks a level to remember "
                f"({100 * self._reminder_level:.1f} %); drag it by its grip. "
                "The warning level is Advanced → Power warning [%]."
            )
        if self._camera is not None and self._auto_exposure_available():
            text.append(
                f"Drag the black arrow to set where the exposure is lowered "
                f"automatically ({self.auto_exposure_level.get():g} %, down to "
                f"{self.auto_exposure_target.get():g} %)."
            )
        if status.max_percent is not None:
            text[0] = (
                f"Brightest pixel in the full camera frame: {status.max_percent:.1f} %"
            )
            clipped = clipped_text(status)
            if clipped is not None:
                text.insert(1, f"Clipped pixels (at or above 100 %): {clipped}")
            text.append(
                "The thick red MAX line holds the highest bar value since the last "
                "reset. The thin lines use averaged ROI pixels "
                "(full image in the Full region mode)."
            )
            text.extend(
                f"{label}: {value:.1f} %"
                for value, _, label in markers
                if value is not None
            )
            text.append("Double click, right click or Ctrl+P resets the peak.")
        self.power_column.setToolTip("\n".join(text))

    @Slot(str)
    def _notify_camera_run(self, camera_name: str) -> None:
        message = (
            f"{camera_name} has been acquiring continuously for 24 hours. "
            "Minimize Camaconda to pause acquisition when Record while minimized is off "
            "and no capture, stability run, or log is active."
        )
        log.warning(f"{message}")
        self._show_tray_message(
            "Camaconda camera reminder",
            message,
            QSystemTrayIcon.MessageIcon.Information,
        )

    def _show_tray_message(
        self, title: str, message: str, icon_type: QSystemTrayIcon.MessageIcon
    ) -> None:
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        if self._tray_notification is None:
            icon = self.windowIcon()
            if icon.isNull():
                icon = self.style().standardIcon(QStyle.StandardPixmap.SP_ComputerIcon)
            self._tray_notification = QSystemTrayIcon(icon, self)
            self._tray_notification.setToolTip(config.APP_NAME)
            self._tray_notification.show()
        self._tray_notification.showMessage(title, message, icon_type)

    @Slot(float)
    def _notify_saturation(self, value: float) -> None:
        if QApplication.platformName() == "windows":
            QApplication.alert(self, 6000)
            self._show_tray_message(
                "Camaconda power warning",
                f"Full-frame raw power reached {value:.1f} % of camera full scale.",
                QSystemTrayIcon.MessageIcon.Warning,
            )

    @Slot(object)
    def _on_source_changed(self, camera: Camera | None) -> None:
        if (
            camera is not None
            and camera is self.acquisition.camera.camera
            and self._restore_background_on_connect
        ):
            self._restore_background_on_connect = False
            self._set_background_subtraction(self.acquisition.background_exists())
        if camera is not self._camera:
            self._dead_pixel_history.clear()  # undo belongs to one camera
            self.undo_dead_button.setEnabled(False)
        self._camera = camera
        self._load_camera_limits(camera)
        if camera is not None:
            self._disconnected_source = None
            connected_key = self.acquisition.camera.source
            if (
                not camera.is_simulated
                and connected_key
                and connected_key == self.settings.source
            ):
                source = self._camera_sources.get(connected_key)
                key = source.history_key if source is not None else connected_key
                if not self._recent_cameras or self._recent_cameras[0] != key:
                    self._recent_cameras = list(
                        dict.fromkeys((key, *self._recent_cameras))
                    )
                    if not self.gui_state.do_not_save_on_next_close:
                        self.gui_state.setValue(
                            "camera/recent_successes", self._recent_cameras
                        )
                        self.gui_state.sync()
        simulated = camera is not None and camera.is_simulated
        self.power_bar.set_override_color(
            config.SIMULATED_BAR_COLOR if simulated else None
        )
        title = config.APP_NAME  # the camera is shown in the sidebar, not here
        if simulated:
            title += "   [NOT A REAL CAMERA]"
        self.setWindowTitle(title)
        self.docks["roi"].setWindowTitle(
            f"ROI View ({config.SIMULATED_TEXT})" if simulated else "ROI View",
        )
        self._last_status = Status()
        self.power_bar.set(0.0)
        self.power_label.setText("--")
        self._last_range_update = float("-inf")
        self.cmap_range_label.setText("Current full range: —")
        self.cmap_roi_range_label.setText("Current ROI range: —")
        self._update_power_markers(self._last_status)
        self._update_power_palette()
        self._update_warning_banner(immediate=True)
        for plot in self.profile_plots.values():
            plot.reset_history()
        self.roi_metrics_plot_widget.reset_history()
        self.metrics_loop.request_reset()
        self._load_camera_settings(camera)
        self._refresh_bottom_bar()

    def _on_bottom_settings_change(self, *_):
        if not self._ui_built:
            return
        font = self.status_readouts.font()
        if font.pointSize() != self.bottom_font_size.get():
            font.setPointSize(self.bottom_font_size.get())
            for widget in self.statusBar().findChildren(QWidget):
                widget.setFont(font)
        self.settings.bottom_size_readouts = frozenset(
            key for key in MODEL_FREE_SIZES if self.bottom_readouts[key].get()
        )
        self.bottom_readouts["fit_error"].setVisible(
            not self._bottom_requires_fit_error()
        )
        self._sync_fit_demand()
        self._refresh_bottom_bar()

    def _bottom_requires_fit_error(self):
        return any(self.bottom_readouts[key].get() for key in FIT_BOTTOM_VALUES)

    def _edit_bottom_order(self):
        order = edit_item_order(
            self, "Bottom bar readout order", BOTTOM_READOUTS, self._bottom_order
        )
        if order is not None:
            self._bottom_order = order
            if not self.gui_state.do_not_save_on_next_close:
                self.gui_state.setValue("bottom_bar/readout_order", order)
            self._refresh_bottom_bar()

    def _refresh_bottom_bar(self):
        self._bottom_timer.stop()
        self._last_bottom_update = time.monotonic()
        status = self._last_status
        markers = {}
        for key, marker in (
            ("x_marker", self.image_view.x_marker),
            ("circle_marker", self.image_view.circle_marker),
        ):
            if self.bottom_readouts[key].get() and marker.isVisible():
                center = marker.center_in_image()
                markers[key] = (center.x(), center.y())
        values = readout_values(
            status,
            fit_enabled=self.settings.fit_enabled,
            pixel_size_um=self.settings.pixel_size_um,
            normalize_d80=self.normalize_d80.get(),
            marker_positions=markers,
            metrics_fps=self._metrics_fps,
            show_metrics_fps="metrics" in self._visible_docks,
        )
        near_limit = (
            self.settings.fit_enabled
            and status.fit_summary is not None
            and bool(status.fit_limits)
        )
        self._set_bottom_readouts(
            values,
            force_fit_error=self._bottom_requires_fit_error(),
            limit_reasons=status.fit_limits if near_limit else (),
        )

    def _set_bottom_readouts(
        self,
        values: dict[str, Readout],
        *,
        force_fit_error: bool = False,
        limit_reasons: Iterable[str] = (),
    ) -> None:
        enabled = {key for key, box in self.bottom_readouts.items() if box.get()}
        segments = readout_segments(
            values,
            self._bottom_order,
            enabled,
            force_fit_error=force_fit_error,
            limit_reasons=limit_reasons,
            fit_error_thresholds=self._fit_error_thresholds,
        )
        details = segments.details
        fit_segments = segments.fit
        general_segments = segments.general
        rate_segments = segments.rates
        label = self.status_readouts
        buttons = self._update_bottom_controls()
        controls = sum(
            max(control.sizeHint().width(), control.minimumWidth()) + 5
            for control in (self.status_controls[key] for key in buttons)
        )
        activity = (
            self.status_activity.sizeHint().width()
            if self.status_activity.text()
            else 0
        )
        # the sidebar shows the messages itself while it is open
        show_message = self.bottom_messages.get() and not self.sidebar.is_expanded()
        message = (
            self.status_message.sizeHint().width() + 5
            if show_message and self.status_message.text()
            else 0
        )
        available = self.width() - controls - activity - 40
        if label.segment_width(fit_segments + general_segments) + message > available:
            if "help" in buttons:
                buttons.remove("help")
                available += self.status_help_button.sizeHint().width() + 5
            general_segments = [
                segment for segment in general_segments if segment not in rate_segments
            ]
            show_message = show_message and (
                label.segment_width(fit_segments + general_segments) + message
                <= available
            )
        for key, control in self.status_controls.items():
            control.setVisible(key in buttons)
        self.status_message.setVisible(show_message)
        label.fit_segments = fit_segments
        label.general_segments = general_segments
        segments = fit_segments + general_segments
        label.setText(READOUT_SEPARATOR.join(text for text, _, _ in segments))
        label.setToolTip("\n".join(details))
        label.setVisible(bool(segments))
        label.update()

    # --- Qt events ---

    def get_image(self):
        return self.shared.display_rgb.get()

    def changeEvent(self, event: QEvent) -> None:
        if event.type() == event.Type.WindowStateChange:
            was_collecting = self.settings.metrics_history_active
            self.settings.window_minimized = self.isMinimized()
            if was_collecting and not self.settings.metrics_history_active:
                self.metrics_loop.pause_history()
            if self._ui_built:
                self._sync_fit_demand()
                self._sync_profile_averages()
            self._last_metrics_plot_draw_t = 0.0
            self._metrics_fps = None
        if event.type() in THEME_REFRESH_EVENT_TYPES:
            if self._ui_built:
                self.status_snapshot_button.widget.setIcon(
                    _snapshot_icon(self.palette().buttonText().color())
                )
            for plot in self.findChildren(LivePlot):
                plot.apply_theme()
            if self._ui_built:
                self.height_map_panel.apply_theme()
        super().changeEvent(event)

    def moveEvent(self, event: QMoveEvent) -> None:
        super().moveEvent(event)
        self._mark_layout_interaction()  # keeps dragging the window smooth

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._mark_layout_interaction()
        if self._ui_built:
            self._refresh_bottom_bar()

    def closeEvent(self, event: QCloseEvent) -> None:
        try:
            self._stop_log()
            try:
                self.stability_panel.stop()
            except OSError as error:
                log.error(f"Could not save the stability run: {error}")
            super().closeEvent(event)  # saves the GUI state and stops the loop threads
            self.acquisition.shutdown()
            self.fit_loop.shutdown()
        finally:
            self._active_operations.clear()
            self._update_sleep_request()

    # --- Painting ---

    def _repaint_image(self):
        if self.current_image is None:
            return
        now = time.perf_counter()
        interacting = self._ui_interaction_active()
        if (
            interacting
            and now - self._last_interaction_display_t
            < config.INTERACTIVE_DISPLAY_REFRESH_S
        ):
            return
        self._last_interaction_display_t = now
        rgb = self.current_image
        h, w, ch = rgb.shape
        self.image_view.setPixmap(
            QPixmap.fromImage(
                QImage(rgb.data, w, h, ch * w, QImage.Format.Format_RGB888)
            )
        )
        self._snap_markers()
        mode = self.roi_mode_radio.get()
        if mode == RoiMode.ROI:
            roi = self.image_view.current_roi()
        elif mode == RoiMode.ZOOMED:
            roi = self.image_view.visible_image_rect()
        else:
            roi = QRectF(0.0, 0.0, float(w), float(h))
        self.settings.roi_rect = (
            int(roi.x()),
            int(roi.y()),
            int(roi.width()),
            int(roi.height()),
        )

        # Refresh the selected panel less often during layout interaction.
        if (
            interacting
            and now - self._last_interaction_aux_t
            < config.INTERACTIVE_SIDE_PANEL_REFRESH_S
        ):
            return
        self._last_interaction_aux_t = now
        visible = self._visible_docks
        if "roi" in visible:
            self._update_roi_view(rgb)
        profiles = {
            key
            for key in visible & self.profile_plots.keys()
            if now - self._last_profile_plot_t.get(key, 0.0)
            >= _redraw_period(self.profile_rate_fields[key].get())
        }
        if profiles:
            for key in self._update_profile_plots(profiles):
                self._last_profile_plot_t[key] = now
        if (
            "metrics" in visible
            and not self.roi_metrics_plot_widget.is_resizing()
            and now - self._last_metrics_plot_draw_t
            >= _redraw_period(self.roi_metrics_plot_widget.redraw_rate.get())
        ):
            series = self.shared.metrics_series.get()
            if series is not None and len(series["t"]):
                if self._last_metrics_plot_draw_t:
                    self._metrics_fps = 1 / (now - self._last_metrics_plot_draw_t)
                self._last_metrics_plot_draw_t = now
                self.roi_metrics_plot_widget.update_plot(
                    series,
                    seconds_back=self.metrics_seconds_selector.get(),
                    pixel_size_um=self.settings.pixel_size_um,
                )
        if (
            "height_map" in visible
            and self.height_map_panel.ready_for_frame
            and now - self._last_height_map_t
            >= _redraw_period(self.height_map_panel.rate_selector.get())
        ):
            self._last_height_map_t = now
            self._update_height_map()

    def _update_height_map(self):
        frame = self.shared.display_frame.get()
        if frame is None or self.settings.roi_rect is None:
            return
        x, y, w, h = self.settings.roi_rect
        x, y = max(0, x), max(0, y)
        crop = frame[y : y + h, x : x + w]
        if not crop.size:
            return
        panel = self.height_map_panel
        same_colors = panel.match_full_colors.get()
        limits = colormap_limits(
            frame if same_colors else crop,
            self.settings.colormap_mode if same_colors else ColormapMode.RELATIVE,
            self.shared.power_scale.get(),
            bool(self.shared.background_subtracted.get()),
            self.settings.colormap_custom_percent,
            digital_gain=self.settings.digital_gain,
        )
        fit = self.shared.fit_result.get() if panel.show_fit.get() else None
        panel.update_map(
            crop,
            limits,
            self.settings.colormap,
            self._to_percent,
            fit=fit,
            origin=(x, y),
        )

    # --- Helpers ---

    def _on_screenshot_click(self):
        try:
            self._save_annotated_screenshot(self._snapshot_base_path("screenshots"))
        except OSError as error:
            log.error(f"Could not save screenshot: {error}")

    def _save_annotated_screenshot(self, base_path: Path):
        """PNG of the visible panels with the title text and settings written below."""
        shot = self.main_widget.grab().toImage()
        self.height_map_panel.paint_3d_into(shot, self.main_widget)
        status = self._last_status
        pixel = self.settings.pixel_size_um
        pixel_text = "unset" if pixel is None else f"{pixel:g} µm"
        lines = [
            (
                f"{config.APP_NAME}   {timestamp()}   "
                f"{self._camera.description if self._camera else 'no camera'}"
            ),
            strip_html(status.fit_texts[0]) or "Fit: off",
            (
                f"Max shown: {status.image_range_percent[1]:.1f} %"
                if status.image_range_percent is not None
                else ""
            ),
            (
                f"FPS: {status.fps}   Background subtracted: "
                f"{self.settings.subtract_background}   Avgs. camera/fit: "
                f"{self.settings.camera_average_frames}/"
                f"{self.settings.analysis_average_frames}   Pixel size: {pixel_text}"
            ),
        ]
        lines = [line for line in lines if line]
        font = QFont(self.font())
        font.setPointSize(11)
        metrics = QFontMetrics(font)
        footer_h = metrics.lineSpacing() * len(lines) + 16
        image = QImage(
            shot.width(), shot.height() + footer_h, QImage.Format.Format_RGB32
        )
        image.fill(QColor("#101418"))
        painter = QPainter(image)
        painter.drawImage(0, 0, shot)
        painter.setFont(font)
        painter.setPen(QColor("white"))
        y = shot.height() + 8 + metrics.ascent()
        for line in lines:
            painter.drawText(10, y, line)
            y += metrics.lineSpacing()
        painter.end()
        target = self._output_target(
            base_path.with_name(base_path.name + "_screen"), ".png", "Screenshot file"
        )
        if target is None:
            return
        path = unique_path(target[0], ".png", target[1])
        path.parent.mkdir(parents=True, exist_ok=True)
        if not image.save(str(path)):
            raise OSError(f"Could not write {path}")
        log.info(f"Saved screenshot {path.name}")

    def _update_roi_view(self, rgb: np.ndarray) -> None:
        if self.settings.roi_rect is None:
            return
        h, w = rgb.shape[:2]
        x, y, rw, rh = self.settings.roi_rect
        x, y = max(0, x), max(0, y)
        rw, rh = min(w - x, rw), min(h - y, rh)
        if rw <= 0 or rh <= 0:
            return
        same_colors = self.roi_same_cmap_checkbox.get()
        settings = self.settings
        frame = self.shared.display_frame.get()
        if same_colors and (not settings.fit_enabled or frame is None):
            # copy: the overlays below draw in place and must not touch the main image
            roi_rgb = rgb[y : y + rh, x : x + rw].copy()
        else:
            # Reapply the full-image color mapping without copying its baked-in fit.
            if frame is None or frame.shape[:2] != (h, w):
                return
            crop = frame[y : y + rh, x : x + rw]
            roi_rgb = apply_colormap(
                crop,
                colormap_limits(
                    frame if same_colors else crop,
                    settings.colormap_mode if same_colors else ColormapMode.RELATIVE,
                    self.shared.power_scale.get(),
                    bool(self.shared.background_subtracted.get())
                    if same_colors
                    else False,
                    settings.colormap_custom_percent if same_colors else None,
                    digital_gain=settings.digital_gain,
                ),
                self.settings.colormap,
            )
        factor = (
            _ROI_VIEW_SUPERSAMPLE_FACTOR
            if min(rw, rh) < _ROI_VIEW_SUPERSAMPLE_BELOW_PX
            else 1
        )
        if factor > 1:
            roi_rgb = np.repeat(np.repeat(roi_rgb, factor, axis=0), factor, axis=1)

        for marker in self.image_view.markers:
            if not marker.isVisible():
                continue
            center = marker.center_in_image()
            if x <= center.x() < x + rw and y <= center.y() < y + rh:
                # The scene uses pixel edges, OpenCV pixel centers: shift by 0.5.
                invert_marker_inplace(
                    roi_rgb,
                    center.x() - x - 0.5,
                    center.y() - y - 0.5,
                    max(3.0, marker.half_size_in_image()),
                    supersample_factor=factor,
                    circle=marker is self.image_view.circle_marker,
                )
        roi_rgb = np.ascontiguousarray(roi_rgb)
        rh2, rw2 = roi_rgb.shape[:2]
        pixmap = QPixmap.fromImage(
            QImage(roi_rgb.data, rw2, rh2, 3 * rw2, QImage.Format.Format_RGB888).copy()
        )
        pixmap = pixmap.scaled(
            self.roi_view_image.contentsRect().size(),
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.FastTransformation,
        )
        fit = self.shared.fit_result.get() if settings.fit_enabled else None
        if (
            fit is not None
            and not pixmap.isNull()
            and (
                settings.show_fit
                or settings.show_fit_minor
                or settings.show_fit_major
                or settings.show_fit_center
            )
        ):
            pixmap = self._draw_roi_fit(pixmap, fit, x, y, rw, rh)
        if self._grid_lines > 0 and not pixmap.isNull():
            # Nearest-neighbor scaling can skip or duplicate a one-pixel line.
            painter = QPainter(pixmap)
            draw_image_grid(painter, QRectF(pixmap.rect()), self._grid_lines)
            painter.end()
        if self.edge_numbers_checkbox.get() and not pixmap.isNull():
            with QPainter(pixmap) as painter:
                draw_edge_numbers(painter, QRectF(pixmap.rect()), QRectF(x, y, rw, rh))
        if self.ruler_checkbox.get() and not pixmap.isNull():  # Display → Show Ruler
            pixel = settings.pixel_size_um
            with QPainter(pixmap) as painter:
                draw_image_ruler(
                    painter,
                    QRectF(pixmap.rect()),
                    (pixel or 1.0) * rw / pixmap.width(),
                    "µm" if pixel else "px",  # image pixels until the size is set
                    pixel,
                )
        self.roi_view_image.setPixmap(pixmap)
        self._roi_view_region = (x, y, rw, rh)

    def _roi_view_point(self, position: QPointF) -> QPointF | None:
        """Image coordinates (pixel edges, as the scene) of a ROI View position."""
        pixmap = self.roi_view_image.pixmap()
        if self._roi_view_region is None or pixmap.isNull():
            return None
        x, y, rw, _rh = self._roi_view_region
        box = self.roi_view_image.contentsRect()
        left = box.left() + (box.width() - pixmap.width()) / 2
        top = box.top() + (box.height() - pixmap.height()) / 2
        scale = rw / max(pixmap.width(), 1)
        return QPointF(
            x + (position.x() - left) * scale, y + (position.y() - top) * scale
        )

    def _roi_view_marker_at(self, point: QPointF) -> XMarkerItem | None:
        """The movable (Manual) marker under ``point``; the X has priority."""
        pixmap = self.roi_view_image.pixmap()
        if self._roi_view_region is None:
            return None
        reach = 8 * self._roi_view_region[2] / max(pixmap.width(), 1)  # 8 screen px
        for selector, marker in zip(self.marker_snap.values(), self.image_view.markers):
            if not marker.isVisible() or selector.get() != "Manual":
                continue
            offset = point - marker.center_in_image()
            distance = (offset.x() ** 2 + offset.y() ** 2) ** 0.5
            if distance <= max(reach, marker.half_size_in_image()):
                return marker
        return None

    def _roi_view_mouse(self, event: QMouseEvent) -> bool:
        point = self._roi_view_point(event.position())
        kind = event.type()
        if point is None:
            return False
        left_press = (
            kind == QEvent.Type.MouseButtonPress
            and event.button() == Qt.MouseButton.LeftButton
        )
        if left_press:
            self._roi_drag_marker = self._roi_view_marker_at(point)
            return self._roi_drag_marker is not None
        if kind == QEvent.Type.MouseMove:
            if self._roi_drag_marker is not None:
                marker = self._roi_drag_marker
                marker.set_center(point.x(), point.y(), user_positioned=True)
                return True
            over = self._roi_view_marker_at(point) is not None
            self.roi_view_image.setCursor(
                Qt.CursorShape.SizeAllCursor if over else Qt.CursorShape.ArrowCursor
            )
        if kind == QEvent.Type.MouseButtonRelease and self._roi_drag_marker is not None:
            self._roi_drag_marker = None
            return True
        return False

    def _draw_roi_fit(
        self, pixmap: QPixmap, fit: FitResult, x: int, y: int, rw: int, rh: int
    ):
        settings = self.settings
        image = pixmap.toImage().convertToFormat(QImage.Format.Format_RGB888)
        width, height = image.width(), image.height()
        pixels = np.ndarray(
            (height, width, 3),
            dtype=np.uint8,
            buffer=image.bits(),
            strides=(image.bytesPerLine(), 3, 1),
        )
        shorter_side = min(width, height)
        thickness = max(1, round(shorter_side / 240))
        scale = min(width / rw, height / rh)
        _, fx, fy, dx, dy, angle, *_ = fit
        cx = (fx - x + 0.5) * width / rw - 0.5
        cy = (fy - y + 0.5) * height / rh - 0.5
        if settings.show_fit:
            blend_two_tone_fit_ellipse_inplace(
                pixels,
                cx,
                cy,
                dx * scale / 2,
                dy * scale / 2,
                np.degrees(angle),
                parse_color_to_rgb(config.FIT_ELLIPSE_COLORS[0]),
                parse_color_to_rgb(config.FIT_ELLIPSE_COLORS[1]),
                config.FIT_ELLIPSE_ALPHA,
                dash_period=config.FIT_ELLIPSE_DASH_PERIOD * thickness,
                dash_on=config.FIT_ELLIPSE_DASH_PERIOD * thickness / 2,
                thickness=thickness,
            )
        if (
            settings.show_fit_minor
            or settings.show_fit_major
            or settings.show_fit_center
        ):
            draw_fit_guides(
                pixels,
                cx,
                cy,
                dx * scale,
                dy * scale,
                angle,
                minor=settings.show_fit_minor,
                major=settings.show_fit_major,
                center=settings.show_fit_center,
                thickness=thickness,
                center_radius=max(5, round(shorter_side * 0.02)),
            )
        return QPixmap.fromImage(image)

    def _snap_markers(self):
        point = self._last_status.peak_xy_px
        if point is None:
            return
        for selector, marker in zip(self.marker_snap.values(), self.image_view.markers):
            if not marker.isVisible() or marker.is_interacting():
                continue
            if selector.get() == "Peak":
                # Camera coordinates refer to pixel centers; the scene uses pixel edges.
                marker.set_center(point[0] + 0.5, point[1] + 0.5)

    def _update_profile_plots(self, profiles: Collection[str]):
        sample = self.shared.profiles.get()
        if sample is None:
            return ()
        (x1, y1, x2, y2), values = sample
        fit = self.shared.fit_result.get() if self.settings.fit_enabled else None
        model = None
        updated = profiles & values.keys()
        for key in updated:
            plot = self.profile_plots[key]
            reduce = np.max if key == "profile_max" else np.mean
            if fit is not None and self.profile_fits[key].get():
                if model is None:
                    model = gaussian_image(fit, x1, y1, x2 - x1, y2 - y1)
                plot.set_fit_curves(
                    self._to_percent(reduce(model, axis=0)),
                    self._to_percent(reduce(model, axis=1)),
                )
            else:
                plot.set_fit_curves()
            horizontal, vertical = values[key]
            plot.update_plot(self._to_percent(horizontal), self._to_percent(vertical))
        return updated

    def _store_dead_pixels(
        self, pixels: Iterable[tuple[int, int]], undoable: bool = True
    ) -> None:
        if self._camera is None:
            return
        pixels = tuple(sorted(set(pixels)))
        previous = tuple(self._camera.dead_pixels)
        try:
            save_dead_pixels(self._camera, pixels)
        except OSError as error:
            log.error(f"Could not save dead pixels: {error}")
            return
        if undoable and pixels != previous:
            self._dead_pixel_history.append(previous)
            del self._dead_pixel_history[: -config.DEAD_PIXEL_UNDO_STEPS]
        self._camera.dead_pixels = pixels
        self.undo_dead_button.setEnabled(bool(self._dead_pixel_history))
        self._update_dead_pixel_label()

    def _undo_dead_pixels(self) -> None:
        if self._camera is None or not self._dead_pixel_history:
            return
        previous = self._dead_pixel_history.pop()
        self._store_dead_pixels(previous, undoable=False)
        if self._camera.dead_pixels != previous:  # saving failed: keep the step
            self._dead_pixel_history.append(previous)
            self.undo_dead_button.setEnabled(True)
            return
        log.info(f"Undone: {len(previous)} pixel(s) marked as dead")

    def _update_dead_pixel_label(self):
        count = len(self._camera.dead_pixels) if self._camera is not None else 0
        self.dead_count_label.setText(
            f"{count} pixel(s) marked. Ctrl+click the image to mark/unmark one."
        )

    def _toggle_dead_pixel(self, x: int, y: int) -> None:
        frame = self.shared.analysis_frame.get()
        if frame is None or not (0 <= y < frame.shape[0] and 0 <= x < frame.shape[1]):
            return
        pixel = displayed_to_raw_pixel(
            (y, x), frame.shape[:2], self.settings.rotation_deg, self.settings.mirror
        )
        if self._camera is None:
            return
        pixels = set(self._camera.dead_pixels)
        pixels.symmetric_difference_update({pixel})
        self._store_dead_pixels(pixels)
        state = "marked" if pixel in pixels else "unmarked"
        log.info(f"Pixel row {pixel[0]}, column {pixel[1]} {state} as dead")

    def _detect_dead_pixels(self):
        if self._camera is None:
            log.log(PROBLEM, "Connect a camera first")
            return
        try:
            background = load_background(self._camera)
        except (OSError, ValueError) as error:
            log.log(PROBLEM, f"Could not read the background ({error}). Retake it")
            return
        if background is None:
            log.log(PROBLEM, "Take a background first: dead pixels are found in it")
            return
        found = find_outlier_pixels(background, self.dead_sigma_selector.get())
        if len(found) > 0.01 * background.size:
            log.warning(f"{len(found)} pixels found: too many, raise the threshold")
            return
        marked = set(self._camera.dead_pixels)
        new = sorted(set(found) - marked)
        if not new:
            log.info(f"No new hot/dead pixels in the background ({len(found)} known)")
            return
        # preview: circle the candidates in the shown (rotated/mirrored) image
        shown = raw_to_displayed_pixels(
            new, background.shape[:2], self.settings.rotation_deg, self.settings.mirror
        )
        self.image_view.set_highlighted_pixels([(col, row) for row, col in shown])
        try:
            answer = QMessageBox.question(
                self,
                "Detected dead pixels",
                f"Found {len(new)} new hot/dead pixel(s) in the background, circled "
                "in the image. Mark them as dead?\n\nUndo Last Change removes them "
                "again.",
            )
        finally:
            self.image_view.set_highlighted_pixels([])
        if answer != QMessageBox.StandardButton.Yes:
            log.info("Detected pixels discarded")
            return
        self._store_dead_pixels(marked | set(new))
        log.info(f"Marked {len(new)} hot/dead pixel(s) found in the background")

    def _clear_dead_pixels(self):
        self._store_dead_pixels(())

    def _camera_key(self, name: str) -> str:
        camera = self._camera
        camera_type = camera.type_name if camera else "none"
        return f"camera/{camera_type}/{name}"

    def _load_camera_limits(self, camera: Camera | None) -> None:
        self.max_power_selector.setEnabled(camera is not None)
        self._load_power_scale(camera)
        self._update_connect_button()
        self._sync_power_level()
        self.correction_interval_selector.setVisible(
            camera is not None and camera.supports_self_correction
        )
        if camera is None:
            self._update_dead_pixel_label()
            return
        for name, selector in (
            ("max_power_allowed_percent", self.max_power_selector),
            ("run_self_correction_every_s", self.correction_interval_selector),
        ):
            selector.set(getattr(camera, name))

    def _set_camera_limit(self, name: str, value: float) -> None:
        camera = self._camera
        if camera is None:
            return
        previous = getattr(camera, name)
        setattr(camera, name, value)
        try:
            save_camera_limits(camera)
        except OSError as error:
            setattr(camera, name, previous)
            self._load_camera_limits(camera)
            log.error(f"Could not save camera limits: {error}")
        self._sync_power_level()
        self._update_warning_banner()

    def _load_camera_settings(self, camera: Camera | None) -> None:
        """Pixel size, exposure and gain are remembered per camera type."""
        self.pixel_size_selector.setEnabled(camera is not None)
        pixel = None
        if camera is not None:
            pixel = self.gui_state.value(
                self._camera_key("pixel_size_um"), camera.pixel_size_um
            )
        self.pixel_size_selector.set(float(str(pixel)) if pixel is not None else 0.0)
        self._set_pixel_size(self.pixel_size_selector.get() or None)
        self._toggle_ruler(self.ruler_checkbox.get())
        if camera is None:
            for selector in (
                self.exposure_selector,
                self.gain_selector,
                self.status_exposure_selector,
            ):
                selector.set_slider_range(None)
                selector.setEnabled(False)
            self.settings.exposure = self.settings.gain = None
            return
        for name, selector, unit, limits in (
            (
                "exposure",
                self.exposure_selector,
                camera.exposure_unit,
                camera.exposure_limits(),
            ),
            ("gain", self.gain_selector, camera.gain_unit, camera.gain_limits()),
        ):
            selector.setEnabled(unit is not None)
            # exposure times: logarithmic (equal slider steps = equal factors); OpenCV's
            # exposure is already a log2 value
            log = name == "exposure" and unit != "OpenCV units"
            selector.set_slider_range(limits if unit else None, logarithmic=log)
            label = selector.label
            if label is not None:
                label.setText(
                    f"Camera {name} [{unit}]" if unit else f"Camera {name} (n/a)"
                )
                if selector.slider is not None:
                    selector.slider.setAccessibleName(label.text())
                selector.widget.setAccessibleName(label.text())
            if name == "exposure":
                bottom = self.status_exposure_selector
                bottom.setEnabled(unit is not None)
                bottom.set_slider_range(limits if unit else None, logarithmic=log)
                bottom.setToolTip(f"Camera exposure [{unit}]" if unit else "")
            stored = self.gui_state.value(self._camera_key(name))
            setattr(self.settings, name, float(stored) if stored is not None else None)
            if stored is not None:
                selector.set(float(stored))
                if name == "exposure":
                    self.status_exposure_selector.set(float(stored))
            elif name == "exposure" and unit is not None:
                self._start_with_minimum_exposure(camera)
        self._update_dead_pixel_label()
        self._sync_power_level()

    def _start_with_minimum_exposure(self, camera: Camera) -> None:
        """First time this camera type is seen: shortest exposure (safe for the sensor)."""
        minimum = camera.minimum_exposure()
        if minimum is None:
            return
        self.exposure_selector.set_and_trigger(minimum)  # also remembers it
        log.info(
            f"First time with {camera.type_name}: camera exposure set to its minimum "
            f"({minimum:g} {camera.exposure_unit})."
        )

    def _on_pixel_size_change(self, value: float) -> None:
        self._set_pixel_size(float(value) or None)
        self.metrics_loop.request_reset()
        if self._camera is not None:
            self.gui_state.setValue(self._camera_key("pixel_size_um"), float(value))
        if self._ui_built:
            self._toggle_ruler(self.ruler_checkbox.get())

    def _set_pixel_size(self, pixel_size: float | None) -> None:
        changed = self.settings.pixel_size_um != pixel_size
        self.settings.pixel_size_um = pixel_size
        self.image_view.set_pixel_size(pixel_size)
        if changed and self.settings.fit_width_limit_unit == "µm":
            self._invalidate_fit()
        if self._ui_built:
            self._sync_fit_width_controls()
        if changed and self._ui_built:
            self.m2_panel.refresh()

    def _on_camera_control(self, name: str, value: float) -> None:
        """Exposure/gain: the camera thread sends it to the camera."""
        setattr(self.settings, name, float(value))
        if name == "exposure" and self.status_exposure_selector.get() != value:
            self.status_exposure_selector.set(value)
        if self._camera is not None:
            self.gui_state.setValue(self._camera_key(name), float(value))

    def _make_digital_gain_selector(self, *, inline: bool = False) -> FloatSelector:
        selector = FloatSelector(
            None,
            start_value=self.settings.digital_gain,
            min_float=0.1,
            max_float=10.0,
            step=0.1,
            label="Gain" if inline else "Visual gain",
            label_pos="left" if inline else "top",
            restore_closed_state=not inline,
        )
        selector.widget.setSuffix(" ×")
        # With two decimals, each logarithmic step must move at least 0.01 at 0.1×.
        slider = selector.add_slider(steps=46, inline=inline)
        selector.set_slider_range(
            (selector.get_minimum(), selector.get_maximum()), logarithmic=True
        )
        slider.setAccessibleName("Visual gain")
        selector.widget.setAccessibleName("Visual gain")
        selector.setToolTip(
            "Software brightness. 1× leaves colors unchanged. Measurements and raw data are unaffected."
        )
        selector.trigger_function = self._on_digital_gain_change
        return selector

    def _on_digital_gain_change(self, value: float) -> None:
        self.settings.digital_gain = value
        for selector in (self.digital_gain_selector, self.status_digital_gain_selector):
            if selector.get() != value:
                selector.set(value)

    def _on_source_selected(self, key: str) -> None:
        source = self._camera_sources.get(key)
        if source is not None and source.install_packages:
            # an "Install support" entry: keep the current camera, offer the install
            self.source_dropdown.set(self.settings.source)
            self.source_dropdown.forget_last_trigger()
            self._install_packages(
                source.install_packages, _camera_install_note(source)
            )
            return
        if source is not None and source.setup_for:
            self.source_dropdown.set(self.settings.source)
            self.source_dropdown.forget_last_trigger()
            self._show_camera_setup(source.setup_for)
            return
        if key != SIMULATED_KEY:
            self._last_camera_source = key
        self._apply_camera_selection(key)
        if not self.gui_state.do_not_save_on_next_close:
            self.gui_state.setValue(
                "camera/source_selection",
                {"active": key, "last_camera": self._last_camera_source},
            )
            self.gui_state.sync()

    def _show_camera_setup(self, type_name: str) -> None:
        """Explain the vendor software a connected camera needs and where it goes."""
        cls = next((c for c in camera_types() if c.type_name == type_name), None)
        if cls is None:
            return
        folder = Path(sys.modules[cls.__module__].__file__ or "").parent
        box = QMessageBox(self)
        box.setWindowTitle(f"Set up {type_name}")
        box.setText(
            f"A {type_name} camera seems to be connected, but it needs software "
            f"that can't be installed from here: {cls.missing_software()}."
        )
        box.setInformativeText(
            (cls.setup_steps or "Install it from the manufacturer's website.")
            + "\n\nThen restart Camaconda; the camera appears in the dropdown."
        )
        download = (
            box.addButton("Open Download Page", QMessageBox.ButtonRole.ActionRole)
            if cls.setup_url
            else None
        )
        settings_button = box.addButton(
            "Open Settings Folder", QMessageBox.ButtonRole.ActionRole
        )
        box.addButton(QMessageBox.StandardButton.Close)
        box.exec()
        if download is not None and box.clickedButton() is download:
            QDesktopServices.openUrl(QUrl(cls.setup_url))
        elif box.clickedButton() is settings_button:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    def _install_packages(self, packages: Iterable[str], note: str) -> None:
        """Ask, then pip-install ``packages`` into this Python in the background."""
        if self.package_installer.running:
            log.log(PROBLEM, "Another package installation is still running")
            return
        command = " ".join(install_command(tuple(packages)))
        answer = QMessageBox.question(
            self,
            "Install Python packages",
            f"Install {', '.join(packages)} for {note}\n\n"
            f"This runs (needs internet access):\n{command}",
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        if self.package_installer.install(tuple(packages)):
            log.info(f"Installing {' '.join(packages)} in the background...")

    def _on_packages_installed(
        self, packages: tuple[str, ...], ok: bool, output: str
    ) -> None:
        names = " ".join(packages)
        if not ok:
            tail = "\n".join(output.strip().splitlines()[-6:])
            log.log(PROBLEM, f"Installing {names} failed:\n{tail}")
            return
        if "PyOpenGL" in packages:
            log.info(f"Installed {names}. Restart Camaconda to use the 3D Height Map.")
        else:
            log.info(f"Installed {names}. Pick the camera in the camera dropdown.")

    def _on_subtract_background_change(self, state: bool) -> None:
        self._restore_background_on_connect = False
        if self._enable_after_background:
            return
        if not state or self.acquisition.background_exists():
            self._set_background_subtraction(state)
            return

        self._set_background_subtraction(False)
        if self._start_background_capture():
            self._enable_after_background = True
            self.bg_checkbox.setEnabled(False)
            self.status_bg_checkbox.setEnabled(False)

    def _set_background_subtraction(self, enabled: bool) -> None:
        self.bg_checkbox.set(enabled)
        self.status_bg_checkbox.set(enabled)
        self.settings.subtract_background = bool(enabled)
        if not self.gui_state.do_not_save_on_next_close:
            self.gui_state.setValue("value/subtract_background", bool(enabled))

    def _on_colormap_mode_change(self, value: int | None) -> None:
        mode = ColormapMode(int(value or 0))
        custom = mode == ColormapMode.CUSTOM
        for widget in (
            self.cmap_min_selector,
            self.cmap_max_selector,
        ):
            widget.setEnabled(custom)
        self._on_custom_range_change()
        self.settings.colormap_mode = mode

    def _on_custom_range_change(self):
        self.settings.colormap_custom_percent = (
            float(self.cmap_min_selector.get()),
            float(self.cmap_max_selector.get()),
        )

    def _use_current_range(self, *, roi: bool = False) -> None:
        status = self._last_status
        image_range = status.roi_range_percent if roi else status.image_range_percent
        if image_range is not None:
            self.cmap_min_selector.set(image_range[0])
            self.cmap_max_selector.set(image_range[1])
        self.cmap_radio.set_and_trigger(ColormapMode.CUSTOM)

    def _toggle_x_marker(self, state: bool) -> None:
        self.image_view.set_x_marker_visible(bool(state))

    def _toggle_ruler(self, state: bool) -> None:
        self.image_view.set_ruler(state, self.settings.pixel_size_um)

    def _set_grid_lines(self, value: int) -> None:
        self._grid_lines = max(0, int(value))
        self.image_view.set_grid_line_count(self._grid_lines)

    def _snapshot_base_path(self, group: str = "snapshots") -> Path:
        return strip_ending(
            resolve_save_path(self.snapshot_path_selector.get(), group),
            SNAPSHOT_ENDINGS,
        )

    def _on_snapshot_click(self):
        if not self.acquisition.camera.connected:
            log.log(PROBLEM, "Connect a camera first")
            return
        if not self.status_snapshot_button.widget.isEnabled():
            return
        fmt = next(
            f for f in SnapshotFormat if f.label == self.snapshot_format_dropdown.get()
        )
        target = self._output_target(
            self._snapshot_base_path(), fmt.ending, "Snapshot file"
        )
        if target is None:
            return
        base, overwrite = target
        self._set_operation_active("snapshot", True)
        started = False
        try:
            if self.screenshot_checkbox.get():
                self._on_screenshot_click()
            self.acquisition.request_snapshot(
                base,
                fmt,
                int(self.snapshot_avg_selector.get()),
                overwrite,
            )
            self.snapshot_button.start_running_appearance("Saving Snapshot...")
            self.status_snapshot_button.start_running_appearance("")
            started = True
        finally:
            if not started:
                self._set_operation_active("snapshot", False)

    def _on_take_background_click(self):
        self._start_background_capture()

    def _start_background_capture(self):
        if self._background_request is not None:
            return True
        request = self.acquisition.request_background(self.bg_seconds_selector.get())
        if request is None:
            log.log(PROBLEM, "Connect a camera first")
            return False
        self._background_request = request
        self._set_operation_active("background", True)
        self.take_bg_button.start_running_appearance("Saving Background...")
        self.status_bg_button.start_running_appearance("BG…")
        return True

    @Slot(object, bool)
    def _on_background_finished(self, request: BackgroundRequest, saved: bool) -> None:
        if request is not self._background_request:
            return
        self._background_request = None
        self._set_operation_active("background", False)
        self.take_bg_button.stop_running_appearance()
        self.status_bg_button.stop_running_appearance()
        if self._enable_after_background:
            self._enable_after_background = False
            self.bg_checkbox.setEnabled(True)
            self.status_bg_checkbox.setEnabled(True)
            camera = self.acquisition.camera
            self._set_background_subtraction(
                saved
                and camera.camera is request.camera
                and camera.source == self.settings.source
            )

    def _on_record_click(self):
        recorder = self.acquisition.recorder
        if recorder.is_recording:
            recorder.stop(wait=False)
            if recorder.is_finishing:
                self.record_button.widget.setText("Finishing recording...")
            return
        if "recording" in self._active_operations:
            return  # The writer still has queued frames to finish.
        if not self.acquisition.camera.connected:
            log.log(PROBLEM, "Connect a camera first")
            return
        fmt = next(
            f for f in RecordingFormat if f.label == self.record_format_dropdown.get()
        )
        base = strip_ending(
            resolve_save_path(self.record_path_selector.get(), "recordings"),
            SNAPSHOT_ENDINGS,
        )
        target = self._output_target(base, fmt.ending, "Recording file")
        if target is None:
            return
        base, overwrite = target
        fps = self.acquisition.fps or 30.0
        path = recorder.start(
            base,
            fmt,
            self.shared.power_scale.get(),
            fps,
            max_seconds=self.record_seconds_selector.get(),
            every_nth=self.record_every_selector.get(),
            overwrite=overwrite,
            info=self.acquisition.snapshot_info(),
        )
        self._set_operation_active("recording", True)
        log.info(f"Recording to {path.name} ...")
        self.record_button.widget.setText("Stop Recording (Ctrl+R)")
        self._update_activity()
        self.record_button.widget.setStyleSheet(
            "QPushButton { color: #e5484d; font-weight: 700; }"
        )

    @Slot(str)
    def _on_action_finished(self, action: str) -> None:
        self._set_operation_active(action, False)
        if action == "snapshot":
            self.snapshot_button.stop_running_appearance()
            self.status_snapshot_button.stop_running_appearance()
        elif action == "recording":
            self.record_button.widget.setText("Start Recording (Ctrl+R)")
            self._update_activity()
            self.record_button.widget.setStyleSheet("")

    @Slot(str)
    def _print_html(self, html: str) -> None:
        if self.output_terminal is not None:
            self.output_terminal.log(html)
        else:
            log.info(strip_html(html))

    @Slot(str)
    def _on_connection_lost(self, source: str) -> None:
        if source == self.settings.source:
            self._disconnected_source = source
            self._update_warning_banner()

    def _update_warning_banner(self, immediate: bool = False) -> None:
        """Show the power/disconnect banner; hide it once the cause is gone a while.

        ``immediate``: hide without waiting (a camera was chosen or disconnected).
        """
        value = self._last_status.max_percent
        limit = (
            self._camera.max_power_allowed_percent
            if self._camera
            else Camera.max_power_allowed_percent
        )
        saturated = (
            self._disconnected_source is None and value is not None and value >= 100
        )
        if saturated != self._saturation_tint:
            self._saturation_tint = saturated
            palette = QPalette()
            if saturated:
                palette.setColor(QPalette.ColorRole.Window, QColor("#a32828"))
            central = self.centralWidget()
            if central is not None:
                central.setPalette(palette)
                central.setAutoFillBackground(saturated)
        if self._disconnected_source is not None:
            self.set_banner_colors("#e8a100", "#151515")
            self.set_banner_text("CAMERA DISCONNECTED")
        elif (
            saturated
            or self.simulate_warning_checkbox.get()
            or (value is not None and value > limit)
        ):
            self.set_banner_colors("#ff0000", "#ffffff")
            shown = f"{value:.1f}%" if value is not None else "(simulated)"
            self.set_banner_text(f"TOO MUCH POWER! {shown}")
        else:
            # brief dips below the limit must not make the banner flicker
            now = time.perf_counter()
            if self._banner_clear_since is None:
                self._banner_clear_since = now
            waited = now - self._banner_clear_since
            if immediate or waited >= config.BANNER_HOLD_S:
                self.set_banner_showing_state(False)
            elif self.get_banner_showing_state():
                self._banner_timer.start(
                    max(1, round((config.BANNER_HOLD_S - waited) * 1000))
                )
            return
        self._banner_clear_since = None
        self._banner_timer.stop()
        self.set_banner_showing_state(True)

    def _mark_layout_interaction(self, *_args):
        self._layout_interaction_deadline = (
            time.perf_counter() + config.INTERACTION_HOLD_S
        )

    def _ui_interaction_active(self):
        return (
            self.image_view.roi.is_interacting()
            or any(marker.is_interacting() for marker in self.image_view.markers)
            or (time.perf_counter() < self._layout_interaction_deadline)
        )

    def _to_percent(self, raw: ArrayLike) -> np.ndarray:
        scale = self.shared.power_scale.get()
        return scale.to_percent(raw, bool(self.shared.background_subtracted.get()))


def _camera_install_note(source: Source) -> str:
    """Which camera types the install is for and what vendor software they also need."""
    packages = set(source.install_packages)
    types = [
        cls
        for cls in camera_types()
        if packages & {package for _module, package in cls.pip_requirements}
    ]
    note = ", ".join(cls.type_name for cls in types) or "cameras"
    vendor = [
        f"{cls.type_name}: {cls.install_hint}"
        + (f" ({cls.setup_url})" if cls.setup_url else "")
        for cls in types
        if getattr(cls, "install_hint", "")
        and getattr(cls, "install_hint", "") != f"pip install {' '.join(packages)}"
    ]
    if vendor:
        note += ".\n\nThe vendor software must be installed too:\n" + "\n".join(vendor)
    else:
        note += "."
    return note


def _toggle_button(text: str, tooltip: str):
    button = QPushButton(text)
    button.setCheckable(True)
    button.setToolTip(tooltip)
    button.setFixedWidth(44)
    return button


# --- Private helpers ---

_Copyable = Checkbox | FloatSelector | IntSelector | Dropdown | RadioButtons
_COPYABLE = (Checkbox, FloatSelector, IntSelector, Dropdown, RadioButtons)
_V = TypeVar("_V")
_W = TypeVar("_W", bound=QWidget)


def _copy_setting(original: _Copyable) -> tuple[QWidget, Callable[[], None]]:
    """A second control for ``original`` and a function that keeps it up to date.

    Changing the copy changes ``original`` (with its usual effects).
    """
    name = original.objectName().replace("_", " ").capitalize()
    label = original.label.text() if original.label else name
    if isinstance(original, Checkbox):
        check = Checkbox(original.set_and_trigger, label, restore_closed_state=False)
        return check, partial(_follow, check, original)
    if isinstance(original, Dropdown):
        dropdown = Dropdown(
            _dropdown_entries(original),
            original.set_and_trigger,
            label,
            restore_closed_state=False,
        )

        def sync_dropdown() -> None:
            entries = _dropdown_entries(original)
            if _dropdown_entries(dropdown) != entries:
                dropdown.set_values(entries)
            _follow(dropdown, original)

        return dropdown, sync_dropdown
    if isinstance(original, RadioButtons):
        radio = RadioButtons(
            original.set_and_trigger,
            original.button_labels,
            original.rows,
            original.columns,
            original.get(),
            label,
            restore_closed_state=False,
        )
        return radio, partial(_follow, radio, original)
    if isinstance(original, IntSelector):
        integer = IntSelector(
            original.set_and_trigger,
            original.get(),
            original.get_minimum(),
            original.get_maximum(),
            original.widget.singleStep(),
            label,
            restore_closed_state=False,
        )
        integer.widget.setSpecialValueText(original.widget.specialValueText())
        integer.widget.setSuffix(original.widget.suffix())

        def sync_integer() -> None:
            integer.set_minimum(original.get_minimum())
            integer.set_maximum(original.get_maximum())
            _follow(integer, original)

        return integer, sync_integer
    number = FloatSelector(
        original.set_and_trigger,
        original.get(),
        original.get_minimum(),
        original.get_maximum(),
        original.widget.singleStep(),
        original.widget.decimals(),
        label,
        restore_closed_state=False,
    )
    number.widget.setSpecialValueText(original.widget.specialValueText())
    number.widget.setSuffix(original.widget.suffix())

    def sync_number() -> None:
        if number.get_minimum() != original.get_minimum():
            number.set_minimum(original.get_minimum())
        if number.get_maximum() != original.get_maximum():
            number.set_maximum(original.get_maximum())
        _follow(number, original)

    return number, sync_number


def _follow(copy: ValueWidget[_V, _W], original: ValueWidget[_V, _W]) -> None:
    copy.setEnabled(original.isEnabled())
    value = original.get()
    if copy.get() != value:
        copy.set(value)


def _dropdown_entries(dropdown: Dropdown) -> list[str]:
    combo = dropdown.widget
    return [combo.itemText(index) for index in range(combo.count())]


def _str_list(value: object) -> list[str]:
    """A saved list setting as strings ([] if it isn't a list)."""
    if isinstance(value, str):  # QSettings stores a one-item list as plain text
        return [value]
    return [str(item) for item in value] if isinstance(value, list) else []


def _fraction_or_none(percent: object) -> float | None:
    """Saved percent (0..100) as a fraction of the power bar; None if invalid."""
    if percent is None:
        return None
    try:
        value = float(str(percent))
    except ValueError:
        return None
    return min(1.0, max(0.0, value / 100)) if isfinite(value) else None


def _add_plot_setting(
    menu: QMenu, label: str, control: Checkbox | IntSelector | FloatSelector
) -> None:
    if isinstance(control, Checkbox):
        action = menu.addAction(label)
        action.setCheckable(True)
        action.setChecked(control.get())
        action.triggered.connect(control.set_and_trigger)
    else:
        action = menu.addAction(f"{label}…")

        action.triggered.connect(
            lambda: _edit_numeric_control(menu.parentWidget(), label, control)
        )
    action.setEnabled(control.isEnabled())


def _edit_numeric_control(
    parent: QWidget | None, label: str, control: IntSelector | FloatSelector
) -> None:
    current, low, high = control.get(), control.get_minimum(), control.get_maximum()
    if isinstance(control, IntSelector) or control.widget.decimals() == 0:
        number, ok = QInputDialog.getInt(
            parent, label, label, int(current), int(low), int(high)
        )
        if ok:
            control.set_and_trigger(number)
        return
    value, ok = QInputDialog.getDouble(
        parent, label, label, current, low, high, control.widget.decimals()
    )
    if ok:
        control.set_and_trigger(value)


def _snapshot_icon(color: QColor) -> QIcon:
    pixmap = QPixmap(16, 16)
    pixmap.fill(Qt.GlobalColor.transparent)
    with QPainter(pixmap) as painter:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(color, 1.3))
        painter.drawRoundedRect(QRectF(1.5, 5, 13, 9), 1.5, 1.5)
        painter.drawEllipse(QRectF(5.5, 7, 5, 5))
        painter.drawLine(5, 3, 10, 3)
    return QIcon(pixmap)


# ROIs smaller than this [px] show their pixels repeated (sharper lines in the ROI View)
_ROI_VIEW_SUPERSAMPLE_BELOW_PX = 150
_ROI_VIEW_SUPERSAMPLE_FACTOR = 3
_MEDIAN_COLOR = "#ffffff"
_MIN_COLOR = "#4f8fff"
_LOW_COLOR = "#7cf2c8"
_MEAN_COLOR = "#9454ed"
_HIGH_COLOR = "#ffda44"
_PEAK_COLOR = "#ff3b30"


class _LogMetricsList(QListWidget):
    def get_saved_state(self) -> list[str]:
        return [
            item.data(Qt.ItemDataRole.UserRole)
            for index in range(self.count())
            if (item := self.item(index)).checkState() == Qt.CheckState.Checked
        ]

    def restore_saved_state(self, keys: Iterable[str]) -> None:
        selected = set(keys)
        for index in range(self.count()):
            item = self.item(index)
            checked = item.data(Qt.ItemDataRole.UserRole) in selected
            item.setCheckState(
                Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
            )


def _redraw_period(fps: float | None) -> float:
    return 1 / fps if fps else 0.0
