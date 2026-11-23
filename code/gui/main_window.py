"""The main window: sidebar settings, live image, power bar, dock panels, menus."""

import json
import time

import cv2
import numpy as np
from PySide6.QtCore import QRectF, Qt, QTimer, Slot
from PySide6.QtGui import (
    QAction,
    QColor,
    QFont,
    QFontMetrics,
    QImage,
    QKeySequence,
    QPainter,
    QPixmap,
)
from PySide6.QtWidgets import (
    QDockWidget,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

import config
from analysis.processing import (
    COLORMAPS,
    ColormapMode,
    apply_colormap,
    blend_two_tone_fit_ellipse_inplace,
    colormap_limits,
    draw_grid_lines_inplace,
    gaussian_image,
    invert_x_marker_inplace,
    orient,
    parse_color_to_rgb,
    strip_html,
)
from cameras import list_sources
from cameras.simulated import SIMULATED_KEY
from core.acquisition import AcquisitionLoop, FitLoop, MetricsLoop
from core.data_log import LOG_METRICS, DataLogger
from core.saving import (
    RecordingFormat,
    SnapshotFormat,
    load_background,
    resolve_save_path,
    saved_path_html,
    strip_ending,
    timestamp,
    unique_path,
)
from core.state import AppSignals, Settings, SharedData, Status
from gui.image_view import THEME_REFRESH_EVENT_TYPES, ImageView
from gui.panels import HeightMapPanel, StabilityPanel
from gui.plots import PLOT_HELP, LivePlot, MetricsTimePlots, ProfilePlot
from gui.qt_helpers import (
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
    SourceDropdown,
    Switch,
)

SNAPSHOT_ENDINGS = (
    [fmt.ending for fmt in SnapshotFormat]
    + [fmt.ending for fmt in RecordingFormat]
    + [".csv"]
)
DEFAULT_LOG_METRICS = ("frame_max_percent", "max", "width_um", "fit_x_um", "fit_y_um")
SHORTCUT_HELP = (
    """<b>Keyboard</b><br>
Ctrl+S: save snapshot<br>
Ctrl+R: start/stop recording<br>
Ctrl+L: start/stop data log<br>
Ctrl+B: take background<br>
Ctrl+P: reset the power bar's peak line<br>
Ctrl+Q: quit<br>
Arrow keys: move the selected ROI or X marker (Shift: faster)<br>
Ctrl+click on the image: mark/unmark a dead pixel<br><br>
<b>Plots</b><br>
"""
    + PLOT_HELP.replace(" | ", "<br>")
    + """<br><br>
<b>Panels</b><br>
Drag a panel's title bar to move it, onto another panel to make tabs, or out of the window
to float it. The View menu shows hidden panels and resets the layout."""
)


class PowerColumn(QWidget):
    """Power bar with its value. Double click or right click: reset the peak line."""

    def __init__(self, on_reset_peak):
        super().__init__()
        self._on_reset_peak = on_reset_peak

    def mouseDoubleClickEvent(self, event):
        self._on_reset_peak()
        event.accept()

    def contextMenuEvent(self, event):
        menu = QMenu(self)
        reset = menu.addAction("Reset peak line (Ctrl+P)")
        if menu.exec(event.globalPos()) is reset:
            self._on_reset_peak()


class MainWindow(ImageWindow):
    def __init__(self, state_file_path=config.GUI_STATE_PATH):
        self.settings = Settings(colormap=config.DEFAULT_COLORMAP)
        self.shared = SharedData()
        self.signals = AppSignals()
        self.acquisition = AcquisitionLoop(self.settings, self.shared, self.signals)
        self.fit_loop = FitLoop(self.settings, self.shared)
        self.metrics_loop = MetricsLoop(self.settings, self.shared)
        self.data_log = DataLogger()
        self._camera = None
        self._last_status = Status()
        self._grid_lines = 0

        image_view = ImageView(QPixmap(640, 512))
        image_view.setObjectName("main_image_view")
        self.power_column = self._build_power_column()
        super().__init__(
            title=config.APP_NAME,
            icon_path=str(config.ICON_PATH),
            default_width=1600,
            default_height=900,
            default_sidebar_width=260,
            state_file_path=state_file_path,
            add_output_terminal=True,
            image_widget=image_view,
            side_widget=self.power_column,
            side_widget_position="left",  # always next to the sidebar
        )
        self.image_view = image_view  # same widget as self.image, with its real type
        self.signals.status.connect(self._on_status)
        self.signals.source_changed.connect(self._on_source_changed)
        self.signals.action_finished.connect(self._on_action_finished)
        self.signals.background_switched_off.connect(
            lambda: self.bg_checkbox.set_and_trigger(False)
        )
        self.signals.print_html.connect(self._print_html)

        self._build_title_bar()
        self._build_sidebar()
        self._build_docks()
        self._build_menus()
        self._build_status_bar()
        self._add_tooltips()

        self.threads = [
            LoopThread(self, self.acquisition.step),
            LoopThread(self, self.fit_loop.step),
            LoopThread(self, self.metrics_loop.step),
        ]
        self._log_timer = QTimer(self)
        self._log_timer.timeout.connect(self._log_tick)
        self._last_metrics_plot_draw_t = 0.0
        self._last_profile_plot_t = 0.0
        self._last_stability_refresh_t = 0.0
        self._last_height_map_t = 0.0
        self._layout_interaction_deadline = 0.0
        self._last_interaction_display_t = 0.0
        self._last_interaction_aux_t = 0.0
        for splitter in self.findChildren(QSplitter):
            splitter.splitterMoved.connect(self._mark_layout_interaction)
        self.image_view.pixel_ctrl_clicked.connect(self._toggle_dead_pixel)
        self._sync_all()

    # ------------------------------------------------------------------ building

    def _build_power_column(self):
        self.power_bar = ColoredProgressBar(min_val=0.0, max_val=100.0, label=False)
        self.power_bar.progress.setOrientation(Qt.Orientation.Vertical)
        self.power_bar.progress.set_tick_overlay(True, tick_count=11)
        self.power_bar.setSizePolicy(
            QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Expanding
        )
        # the value shows the real number, also above 100 %; the bar stops at the top
        self.power_label = QLabel("--%")
        self.power_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        font = QFont(self.power_label.font())
        font.setBold(True)
        font.setPointSize(10)
        self.power_label.setFont(font)
        self.power_label.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed
        )
        column = PowerColumn(self._reset_peak_hold)
        column.setFixedWidth(config.POWER_BAR_WIDTH_PX)
        layout = QVBoxLayout(column)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        layout.addWidget(self.power_label)
        layout.addWidget(self.power_bar, 1)
        return column

    def _build_title_bar(self):
        """The title row only shows the fit (and D4σ) results; FPS etc. are in the
        status bar. The text gets shorter / smaller instead of widening the window."""
        self.fps_label.hide()
        self.top_line_layout.removeWidget(self.fps_label)
        self.top_line.setMinimumWidth(0)
        self.top_line.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed
        )
        self._title_base_point_sizes = {
            self.top_line: self.top_line.font().pointSizeF()
        }
        self._title_texts = ("", "", "")
        self.top_line.show()

    def _build_sidebar(self):
        s = self.settings
        # camera
        self.source_dropdown = SourceDropdown(
            lambda: [(src.key, src.description) for src in list_sources()],
            on_change=self._on_source_selected,
            empty_text="No camera selected",
        )
        self.source_dropdown.setObjectName("camera_source")
        self.pixel_size_selector = FloatSelector(
            self._on_pixel_size_change, start_value=12.0, min_float=0.01,
            max_float=1000.0, step=0.1, decimals=2, label="Pixel size [µm]",
        )  # fmt: skip
        self.pixel_size_selector.restore_closed_state = False  # remembered per camera
        self.exposure_selector = FloatSelector(
            lambda v: self._on_camera_control("exposure", v), start_value=0.0,
            min_float=-1e6, max_float=1e7, step=1, decimals=2, label="Camera exposure",
        )  # fmt: skip
        self.exposure_selector.restore_closed_state = False
        self.gain_selector = FloatSelector(
            lambda v: self._on_camera_control("gain", v), start_value=1.0,
            min_float=-100.0, max_float=1000.0, step=0.5, decimals=2, label="Camera gain",
        )  # fmt: skip
        self.gain_selector.restore_closed_state = False
        # sliders over the camera's range (shown once a camera tells its limits)
        self.exposure_selector.add_slider()
        self.gain_selector.add_slider()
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

        # background
        self.take_bg_button = Button(self._on_take_background_click, "Take Background")
        self.bg_seconds_selector = FloatSelector(
            None, start_value=2.0, min_float=0.0, max_float=600.0, step=0.5, decimals=1,
            label="Average over [s]",
        )  # fmt: skip
        self.bg_seconds_selector.setObjectName("background_seconds")
        self.bg_checkbox = Checkbox(
            self._on_subtract_background_change, "Subtract Background"
        )
        self.bg_checkbox.setObjectName("subtract_background")

        # display
        self.display_avg_selector = IntSelector(
            lambda v: setattr(s, "display_average_frames", int(v)),
            label="Avgs. (shown image)", start_value=1, min_int=1, max_int=1000,
        )  # fmt: skip
        self.display_avg_selector.setObjectName("display_average_frames")
        self.colormap_dropdown = Dropdown(
            list(COLORMAPS), on_select_function=self._on_colormap_change, label="Colors"
        )
        self.colormap_dropdown.setObjectName("colormap")
        self.colormap_dropdown.set(config.DEFAULT_COLORMAP)
        self.cmap_radio = RadioButtons(
            on_change=self._on_colormap_mode_change,
            button_labels=["Rel.", "Abs.", "Cust."],
            columns=3,
            start_value=0,
            label="Color Range",
            label_pos="top",
        )
        self.cmap_radio.setObjectName("colormap_mode")
        self.cmap_min_selector = FloatSelector(
            lambda _v: self._on_custom_range_change(), start_value=0.0, min_float=-100.0,
            max_float=1000.0, step=0.5, decimals=1, label="Min [%]",
        )  # fmt: skip
        self.cmap_min_selector.setObjectName("colormap_min")
        self.cmap_max_selector = FloatSelector(
            lambda _v: self._on_custom_range_change(), start_value=100.0, min_float=-100.0,
            max_float=1000.0, step=0.5, decimals=1, label="Max [%]",
        )  # fmt: skip
        self.cmap_max_selector.setObjectName("colormap_max")
        self.cmap_range_label = QLabel("Shown range: -- … -- %")
        self.cmap_use_current_button = Button(
            self._use_current_range, "Use Current Range"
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
        self.ruler_checkbox = Checkbox(
            self._toggle_ruler, "Show Ruler", start_value=True
        )
        self.ruler_checkbox.setObjectName("show_ruler")

        # analysis
        self.use_roi_checkbox = Checkbox(
            self._toggle_roi, "Use ROI (for all)", start_value=True
        )
        self.use_roi_checkbox.setObjectName("use_roi")
        self.roi_same_cmap_checkbox = Checkbox(label="ROI View same colors as full")
        self.roi_same_cmap_checkbox.setObjectName("roi_same_cmap")
        self.analysis_avg_selector = IntSelector(
            lambda v: setattr(s, "analysis_average_frames", int(v)),
            label="Avgs. (fit and plots)", start_value=1, min_int=1, max_int=1000,
        )  # fmt: skip
        self.analysis_avg_selector.setObjectName("analysis_average_frames")
        self.fit_checkbox = Checkbox(self._toggle_fit, "Fit Gaussian")
        self.fit_checkbox.setObjectName("fit_gaussian")
        self.show_fit_checkbox = Checkbox(
            lambda v: setattr(s, "show_fit", bool(v)), "Show Fit", start_value=True
        )
        self.show_fit_checkbox.setObjectName("show_fit")
        self.second_moments_checkbox = Checkbox(
            lambda v: setattr(s, "second_moments_enabled", bool(v)),
            "ISO 11146 widths (D4σ)",
        )
        self.second_moments_checkbox.setObjectName("second_moments")
        self.profile_mode_switch = Switch(
            start_value=0,
            left_text="Mean",
            right_text="Max",
            on_change=self._update_profile_title,
        )
        self.profile_mode_switch.setObjectName("profile_max")
        self.profile_fit_checkbox = Checkbox(
            label="Show Fit in Profile", start_value=True
        )
        self.profile_fit_checkbox.setObjectName("profile_show_fit")
        self.metrics_seconds_selector = IntSelector(
            None, label="Metrics history [s]", start_value=30, min_int=1,
            max_int=config.METRICS_MAX_HISTORY_S,
        )  # fmt: skip
        self.metrics_seconds_selector.setObjectName("metrics_history_s")

        # dead pixels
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
        self.dead_count_label = QLabel("Ctrl+click the image to mark a pixel")
        self.dead_count_label.setWordWrap(True)

        # snapshot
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
        self.overwrite_checkbox = Checkbox(label="Overwrite Files")
        self.overwrite_checkbox.setObjectName("overwrite")
        self.screenshot_checkbox = Checkbox(label="Also Save Annotated Screenshot")
        self.screenshot_checkbox.setObjectName("save_screenshot")

        # recording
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

        # data log
        self.log_button = Button(self._on_log_click, "Start Data Log (Ctrl+L)")
        self.log_metrics_list = QListWidget()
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

        # advanced
        self.simulate_warning_checkbox = Checkbox(
            lambda _v: self._update_power_banner(), "Simulate Power Warning"
        )
        self.simulated_beam_checkbox = Checkbox(
            self._toggle_simulated_beam, "Debug: Simulated Beam Instead of Camera"
        )
        self.simulated_beam_checkbox.setObjectName("debug_simulated_beam")
        self.reset_gui_button = Button(
            lambda: self.gui_state.reset(), "Reset GUI on Next Start"
        )

        sections = [
            CollapsibleSection(
                "Camera",
                self.source_dropdown,
                self.pixel_size_selector,
                self.exposure_selector,
                self.gain_selector,
                self.rotation_radio,
                self.mirror_checkbox,
            ),
            CollapsibleSection(
                "Background",
                self.take_bg_button,
                self.bg_seconds_selector,
                self.bg_checkbox,
            ),
            CollapsibleSection(
                "Display",
                self.display_avg_selector,
                self.colormap_dropdown,
                self.cmap_radio,
                self.cmap_min_selector,
                self.cmap_max_selector,
                self.cmap_range_label,
                self.cmap_use_current_button,
                self.grid_lines_selector,
                self.show_x_checkbox,
                self.ruler_checkbox,
            ),
            CollapsibleSection(
                "Analysis",
                self.use_roi_checkbox,
                self.roi_same_cmap_checkbox,
                self.analysis_avg_selector,
                self.fit_checkbox,
                self.show_fit_checkbox,
                self.second_moments_checkbox,
                self.profile_mode_switch,
                self.profile_fit_checkbox,
                self.metrics_seconds_selector,
            ),
            CollapsibleSection(
                "Dead Pixels",
                self.dead_correct_checkbox,
                self.dead_sigma_selector,
                self.detect_dead_button,
                self.clear_dead_button,
                self.dead_count_label,
                expanded=False,
            ),
            CollapsibleSection(
                "Snapshot",
                self.snapshot_button,
                self.snapshot_avg_selector,
                self.snapshot_format_dropdown,
                self.snapshot_path_selector,
                self.overwrite_checkbox,
                self.screenshot_checkbox,
            ),
            CollapsibleSection(
                "Recording",
                self.record_button,
                self.record_format_dropdown,
                self.record_seconds_selector,
                self.record_every_selector,
                self.record_path_selector,
                expanded=False,
            ),
            CollapsibleSection(
                "Data Log",
                self.log_button,
                self.log_metrics_list,
                self.log_interval_selector,
                self.log_duration_selector,
                self.log_path_selector,
                expanded=False,
            ),
            CollapsibleSection(
                "Advanced",
                self.simulated_beam_checkbox,
                self.simulate_warning_checkbox,
                self.reset_gui_button,
                expanded=False,
            ),
        ]
        for section in sections:
            self.sidebar.add(section)

    def _build_docks(self):
        """Side panels as dock widgets: move, tab, float or close them; Qt saves the
        layout with the other GUI state."""
        self.setDockNestingEnabled(True)
        self.roi_view_image = QLabel()
        self.roi_view_image.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.roi_view_image.setStyleSheet("border: 1px solid gray;")
        self.roi_view_image.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored
        )
        self.roi_view_image.setMinimumSize(100, 100)

        self.intensity_plot_widget = ProfilePlot()
        profile = QWidget()
        profile_layout = QVBoxLayout(profile)
        profile_layout.setContentsMargins(2, 2, 2, 2)
        header = QHBoxLayout()
        self.intensity_plot_title = QLabel()
        self.intensity_plot_title.setStyleSheet("font-weight: 700;")
        self.intensity_pin_button = _toggle_button(
            "📌", "Pin the current profile peaks"
        )
        self.intensity_pin_button.toggled.connect(
            self.intensity_plot_widget.set_pin_lines_enabled
        )
        self.intensity_track_max_button = _toggle_button(
            "Max", "Show the highest profile peaks since switching on"
        )
        self.intensity_track_max_button.toggled.connect(
            self.intensity_plot_widget.set_max_tracking_enabled
        )
        header.addWidget(self.intensity_plot_title, 1)
        header.addWidget(self.intensity_track_max_button)
        header.addWidget(self.intensity_pin_button)
        profile_layout.addLayout(header)
        profile_layout.addWidget(self.intensity_plot_widget, 1)

        self.roi_metrics_plot_widget = MetricsTimePlots()
        self.stability_panel = StabilityPanel(self.metrics_loop, self.settings)
        self.height_map_panel = HeightMapPanel()

        self.roi_dock = self._dock("ROI View", self.roi_view_image)
        self.profile_dock = self._dock("Profile", profile)
        self.metrics_dock = self._dock("Metrics", self.roi_metrics_plot_widget)
        self.stability_dock = self._dock("Stability", self.stability_panel)
        self.height_map_dock = self._dock("3D Height Map", self.height_map_panel)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.roi_dock)
        self.splitDockWidget(
            self.roi_dock, self.profile_dock, Qt.Orientation.Horizontal
        )
        for dock in (self.metrics_dock, self.stability_dock, self.height_map_dock):
            self.tabifyDockWidget(self.profile_dock, dock)
        self.profile_dock.raise_()
        self.resizeDocks(
            [self.roi_dock, self.profile_dock], [450, 450], Qt.Orientation.Horizontal
        )
        self.metrics_dock.visibilityChanged.connect(self._on_metrics_visibility)
        self._default_dock_state = self.saveState()

    def _dock(self, title, widget):
        dock = QDockWidget(title, self)
        dock.setObjectName(f"dock_{title}")  # needed to save/restore the layout
        dock.setWidget(widget)
        dock.setFeatures(
            QDockWidget.DockWidgetFeature.DockWidgetMovable
            | QDockWidget.DockWidgetFeature.DockWidgetFloatable
            | QDockWidget.DockWidgetFeature.DockWidgetClosable
        )
        return dock

    @property
    def docks(self):
        return (
            self.roi_dock,
            self.profile_dock,
            self.metrics_dock,
            self.stability_dock,
            self.height_map_dock,
        )

    def _build_menus(self):
        menu_bar = self.menuBar()
        file_menu = menu_bar.addMenu("&File")
        self._add_action(file_menu, "Save &Snapshot", "Ctrl+S", self._on_snapshot_click)
        self._add_action(
            file_menu, "Start/Stop &Recording", "Ctrl+R", self._on_record_click
        )
        self._add_action(
            file_menu, "Start/Stop Data &Log", "Ctrl+L", self._on_log_click
        )
        self._add_action(
            file_menu, "Take &Background", "Ctrl+B", self._on_take_background_click
        )
        file_menu.addSeparator()
        self._add_action(file_menu, "&Quit", "Ctrl+Q", self.close)
        view_menu = menu_bar.addMenu("&View")
        for dock in self.docks:
            view_menu.addAction(dock.toggleViewAction())
        view_menu.addSeparator()
        self._add_action(
            view_menu, "Reset Power &Peak Line", "Ctrl+P", self._reset_peak_hold
        )
        self._add_action(
            view_menu, "Show/Hide &Sidebar", "Ctrl+H", self.sidebar.toggle_expanded
        )
        self._add_action(view_menu, "Reset Panel &Layout", None, self._reset_layout)
        help_menu = menu_bar.addMenu("&Help")
        self._add_action(help_menu, "&Shortcuts and Mouse", "F1", self._show_shortcuts)
        self._add_action(help_menu, "&About", None, self._show_about)

    def _add_action(self, menu, text, shortcut, slot):
        action = QAction(text, self)
        if shortcut:
            action.setShortcut(QKeySequence(shortcut))
        action.triggered.connect(lambda _checked=False: slot())
        menu.addAction(action)
        return action

    def _build_status_bar(self):
        status_bar = self.statusBar()
        self.status_camera = QLabel("No camera")
        self.status_fps = QLabel("FPS: --")
        self.status_fit_fps = QLabel("")
        self.status_activity = QLabel("")
        self.status_activity.setStyleSheet("color: #e5484d; font-weight: 700;")
        status_bar.addWidget(self.status_camera, 1)
        for label in (self.status_activity, self.status_fit_fps, self.status_fps):
            status_bar.addPermanentWidget(label)

    def _add_tooltips(self):
        tips = {
            self.source_dropdown: "Camera to use. The type is detected from the device; "
            "a COM port is a FLIR Boson's control port.",
            self.pixel_size_selector: "Pixel pitch of this camera; remembered per type",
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
            self.bg_checkbox: "Subtract the saved background from every frame",
            self.display_avg_selector: "Moving average of the shown image only",
            self.colormap_dropdown: "Colors of the image, the ROI view and the 3D map",
            self.cmap_radio: "Which values span the colors: Rel. = image min..max "
            "(automatic, like an auto exposure of the display), Abs. = 0..100 %, "
            "Cust. = your range",
            self.cmap_use_current_button: "Set the custom range to the current image range",
            self.grid_lines_selector: "Number of grid lines over the image (0 = off)",
            self.show_x_checkbox: "Movable X marker (arrow keys move it by 1 pixel)",
            self.ruler_checkbox: "Scale bar (uses the pixel size of the Camera section)",
            self.use_roi_checkbox: "Limit fit, profile, D4σ and metrics to the red rectangle",
            self.roi_same_cmap_checkbox: "Color the ROI view like the full image (else its "
            "own min..max)",
            self.analysis_avg_selector: "Moving average used for fit, profile and metrics "
            "(separate from the shown image)",
            self.fit_checkbox: "Fit a rotated 2-D Gaussian: 1/e² diameters, ellipticity, "
            "angle",
            self.show_fit_checkbox: "Draw the fitted 1/e² ellipse",
            self.second_moments_checkbox: "Beam widths from second moments (ISO 11146): "
            "model-free; equal to the 1/e² diameter for a Gaussian (Gaussian equivalent) "
            "and still correct for non-Gaussian beams. Shown in the title.",
            self.profile_mode_switch: "Profile panel: mean or max along each axis",
            self.profile_fit_checkbox: "Profile panel: dashed profiles of the fit",
            self.metrics_seconds_selector: "Time span of the Metrics panel",
            self.dead_correct_checkbox: "Replace marked pixels by their neighbors' median",
            self.dead_sigma_selector: "Detection: how far (in robust standard deviations) "
            "a background pixel may differ from its neighbors",
            self.detect_dead_button: "Find hot/dead pixels in the saved background",
            self.clear_dead_button: "Forget all marked pixels",
            self.snapshot_button: "Save the averaged image in the chosen format (Ctrl+S)",
            self.snapshot_format_dropdown: "TIFF holds a color preview plus the raw data",
            self.snapshot_path_selector: "Relative paths are saved in the captures folder",
            self.screenshot_checkbox: "Also save a PNG of the window content with the "
            "results written below it",
            self.record_button: "Record a video with the settings below (Ctrl+R)",
            self.record_format_dropdown: "Raw TIFF keeps all bits and can be played back "
            "with the 'Video file' camera source",
            self.log_button: "Write the ticked values to a CSV file every 'Every' seconds "
            "(Ctrl+L)",
            self.log_metrics_list: "Tick the values to log",
            self.log_path_selector: "Relative paths are saved in the captures folder",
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
        self._toggle_roi(self.use_roi_checkbox.get())
        self._toggle_x_marker(self.show_x_checkbox.get())
        self._toggle_ruler(self.ruler_checkbox.get())
        self._set_grid_lines(self.grid_lines_selector.get())
        self._on_colormap_mode_change(self.cmap_radio.get())
        self._update_profile_title()
        self._on_metrics_visibility()
        self._load_dead_pixels()
        self._update_title()

    # ------------------------------------------------------------------ small handlers

    def _toggle_simulated_beam(self, state):
        """The dropdown stays usable: picking a camera there ends the simulation."""
        self.settings.source = SIMULATED_KEY if state else self.source_dropdown.get()
        if state:
            self.source_dropdown.forget_last_trigger()  # re-picking a camera counts
        self.acquisition.request_reconnect()

    def _on_colormap_change(self, name):
        if name in COLORMAPS:
            self.settings.colormap = name

    def _toggle_fit(self, state):
        if state and not self.settings.fit_enabled:
            # start fresh: an old fit would be the start guess for a beam that moved
            self.shared.fit_result.set(None)
            self.shared.fit_epoch.set(self.shared.fit_epoch.get() + 1)
        self.settings.fit_enabled = bool(state)
        self.show_fit_checkbox.setEnabled(bool(state))

    def _toggle_roi(self, state):
        self.settings.use_roi = bool(state)
        self.image_view.set_roi_visible(bool(state))
        self.roi_same_cmap_checkbox.setEnabled(bool(state))

    def _update_profile_title(self, *_args):
        kind = "Max" if self.profile_mode_switch.get() else "Mean"
        self.intensity_plot_title.setText(f"{kind} intensity profile")

    def _on_metrics_visibility(self, visible=None):
        visible = _shown(self.metrics_dock) if visible is None else bool(visible)
        if visible and not self.settings.metrics_enabled:
            self.metrics_loop.request_reset()
        self.settings.metrics_enabled = visible

    def _reset_peak_hold(self):
        self.acquisition.reset_peak_hold()
        print("Peak line reset")

    def _reset_layout(self):
        self.restoreState(self._default_dock_state)
        for dock in self.docks:
            dock.show()

    def _show_shortcuts(self):
        QMessageBox.information(self, "Shortcuts and Mouse", SHORTCUT_HELP)

    def _show_about(self):
        QMessageBox.about(
            self,
            f"About {config.APP_NAME}",
            f"<b>{config.APP_NAME}</b><br>Live beam profiler.<br>MIT license.",
        )

    # ------------------------------------------------------------------ data log

    def _on_log_click(self):
        if self.data_log.running:
            self._stop_log()
            return
        keys = [
            self.log_metrics_list.item(i).data(Qt.ItemDataRole.UserRole)
            for i in range(self.log_metrics_list.count())
            if self.log_metrics_list.item(i).checkState() == Qt.CheckState.Checked
        ]
        if not keys:
            print("[Problem] Tick at least one value to log")
            return
        if any(k.startswith("fit_") or k == "width_um" for k in keys):
            self._ensure_fit()
        if any(k.startswith("d4s") for k in keys):
            self.second_moments_checkbox.set_and_trigger(True)
        base = strip_ending(
            resolve_save_path(self.log_path_selector.get()), SNAPSHOT_ENDINGS
        )
        path = unique_path(base, ".csv", self.overwrite_checkbox.get())
        self.settings.logging_enabled = True
        self.data_log.start(
            path,
            keys,
            self.log_interval_selector.get(),
            self.log_duration_selector.get() * 60,
        )
        self._log_timer.start(50)
        self.log_button.widget.setText("Stop Data Log (Ctrl+L)")
        self._update_activity()
        print(f"Logging to {path.name} ...")

    def _log_tick(self):
        values = dict(self.shared.latest_metrics.get() or {})
        status = self._last_status
        values["frame_max_percent"] = status.max_percent
        values["fps"] = status.fps
        values.update(self.shared.second_moments.get() or {})
        if not self.data_log.add(values):
            self._stop_log()

    def _stop_log(self):
        was_running = self._log_timer.isActive()
        self.data_log.stop()
        self._log_timer.stop()
        self.settings.logging_enabled = False
        self.log_button.widget.setText("Start Data Log (Ctrl+L)")
        self._update_activity()
        if was_running and self.data_log.path is not None:
            print(f"Logged {self.data_log.rows} rows")
            self._print_html(saved_path_html(self.data_log.path))

    def _update_activity(self):
        parts = []
        if self.acquisition.recorder.is_recording:
            parts.append("● REC")
        if self.data_log.running:
            parts.append("● LOG")
        self.status_activity.setText("  ".join(parts))

    # ------------------------------------------------------------------ worker signals

    @Slot(object)
    def _on_status(self, status: Status):
        self._last_status = status
        full, medium, compact = status.fit_texts
        moments_full, moments_short = status.second_moment_texts
        joiner = " || " if full and moments_full else ""
        self._title_texts = (
            full + joiner + moments_full,
            medium + joiner + moments_short,
            compact + (" | " if compact and moments_short else "") + moments_short,
        )
        if status.max_percent is not None:
            self.power_bar.set(status.max_percent)
            self.power_label.setText(f"{status.max_percent:.1f}%")
        if status.median_percent is not None:
            markers = [
                (status.median_percent, _MEDIAN_COLOR),
                (status.low_percent, _LOW_COLOR),
            ]
            if status.peak_hold_percent is not None:
                markers.append((status.peak_hold_percent, _PEAK_COLOR))
            self.power_bar.set_markers(markers)
            peak = status.peak_hold_percent or 0.0
            self.power_column.setToolTip(
                f"Number and bar: brightest pixel now, {status.max_percent:.1f} % (the "
                "bar stops at 100 %, the number doesn't)\n"
                f"Red line: brightest pixel since the last reset, {peak:.1f} % "
                "(double click, right click or Ctrl+P resets it)\n"
                f"White line: median of all pixels, {status.median_percent:.1f} %\n"
                f"Cyan line: 5 % of the pixels are below {status.low_percent:.1f} %"
            )
        self._update_power_banner()
        fps = status.fps if status.fps is not None else "--"
        self.status_fps.setText(f"FPS: {fps}")
        self.status_fit_fps.setText(
            f"Fit FPS: {status.fit_fps or '--'}" if self.settings.fit_enabled else ""
        )
        if status.image_range_percent is not None:
            low, high = status.image_range_percent
            self.cmap_range_label.setText(f"Shown range: {low:.1f} … {high:.1f} %")
        self._update_title()

    @Slot(object)
    def _on_source_changed(self, camera):
        self._camera = camera
        simulated = camera is not None and camera.is_simulated
        self.power_bar.set_override_color(
            config.SIMULATED_BAR_COLOR if simulated else None
        )
        title = config.APP_NAME
        if camera is not None:
            title += f" - {camera.description}"
        if simulated:
            title += "   [NOT A REAL CAMERA]"
        self.setWindowTitle(title)
        self.status_camera.setText(
            f"Connected: {camera.description}" if camera is not None else "No camera"
        )
        self.roi_dock.setWindowTitle(
            f"ROI View ({config.SIMULATED_TEXT})" if simulated else "ROI View"
        )
        self._last_status = Status()
        self._title_texts = ("", "", "")
        self.power_bar.set(0.0)
        self.power_label.setText("--%")
        self._update_power_banner()
        self.intensity_plot_widget.reset_history()
        self.roi_metrics_plot_widget.reset_history()
        self.metrics_loop.request_reset()
        self._load_camera_settings(camera)
        self._update_title()

    def _update_title(self):
        """Longest result text that fits; shrink the font a bit before shortening."""
        available = max(0, self.top_line_layout.geometry().width() - 40)
        if available <= 0:
            available = max(0, self.width() - 400)
        candidates = [
            (text, scale)
            for text in dict.fromkeys(self._title_texts)
            if text
            for scale in (1.0, 0.85, 0.7)
        ] + [("", 1.0)]
        text, scale = candidates[-1]
        for text, scale in candidates:  # the first that fits stays
            width = self._title_bar_label_width(self.top_line, strip_html(text), scale)
            if width <= available:
                break
        font = self._scaled_font(self.top_line, scale)
        if self.top_line.font() != font:
            self.top_line.setFont(font)
        if self.top_line.text() != text:
            self.top_line.setText(text)

    # ------------------------------------------------------------------ Qt events

    def get_image(self):
        return self.shared.display_rgb.get()

    def changeEvent(self, event):
        if event.type() == event.Type.WindowStateChange:
            self.settings.window_minimized = self.isMinimized()
        if event.type() in THEME_REFRESH_EVENT_TYPES:
            for plot in self.findChildren(LivePlot):
                plot.apply_theme()
        super().changeEvent(event)

    def moveEvent(self, event):
        super().moveEvent(event)
        if hasattr(self, "_layout_interaction_deadline"):
            self._mark_layout_interaction()  # keeps dragging the window smooth

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "_layout_interaction_deadline"):
            self._mark_layout_interaction()
            self._update_title()

    def closeEvent(self, event):
        self._stop_log()
        super().closeEvent(event)  # saves the GUI state and stops the loop threads
        self.acquisition.shutdown()
        self.fit_loop.shutdown()

    # ------------------------------------------------------------------ painting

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
        use_roi = self.use_roi_checkbox.get()
        roi = (
            self.image_view.current_roi()
            if use_roi
            else QRectF(0.0, 0.0, float(w), float(h))
        )
        self.settings.roi_rect = (
            int(roi.x()),
            int(roi.y()),
            int(roi.width()),
            int(roi.height()),
        )

        # docks refresh less often while the user drags something, hidden ones not at all
        if (
            interacting
            and now - self._last_interaction_aux_t
            < config.INTERACTIVE_SIDE_PANEL_REFRESH_S
        ):
            return
        self._last_interaction_aux_t = now
        if _shown(self.roi_dock):
            self._update_roi_view(rgb)
        if (
            _shown(self.profile_dock)
            and now - self._last_profile_plot_t >= config.PROFILE_PLOT_REFRESH_S
        ):
            self._last_profile_plot_t = now
            self._update_profile_plot()
        if (
            _shown(self.metrics_dock)
            and now - self._last_metrics_plot_draw_t >= config.METRICS_PLOT_REFRESH_S
        ):
            self._last_metrics_plot_draw_t = now
            series = self.shared.metrics_series.get()
            if series is not None and len(series["t"]):
                self.roi_metrics_plot_widget.update_plot(
                    series, seconds_back=self.metrics_seconds_selector.get()
                )
        if now - self._last_stability_refresh_t >= 1.0:
            self._last_stability_refresh_t = now
            if _shown(self.stability_dock) or self.stability_panel.run.running:
                self.stability_panel.refresh()
        if _shown(self.height_map_dock) and now - self._last_height_map_t >= 0.5:
            self._last_height_map_t = now
            self._update_height_map()

    def _update_height_map(self):
        frame = self.shared.display_frame.get()
        if frame is None or self.settings.roi_rect is None:
            return
        x, y, w, h = self.settings.roi_rect
        crop = frame[max(0, y) : max(0, y + h), max(0, x) : max(0, x + w)]
        limits = colormap_limits(
            frame,
            self.settings.colormap_mode,
            self.shared.power_scale.get(),
            bool(self.shared.background_subtracted.get()),
            self.settings.colormap_custom_percent,
        )
        self.height_map_panel.update_map(
            crop, limits, self.settings.colormap, self._to_percent
        )

    # ------------------------------------------------------------------ helpers (kept)

    def _save_annotated_screenshot(self, base_path):
        """PNG of the visible panels with the title text and settings written below."""
        shot = self.main_widget.grab().toImage()
        status = self._last_status
        lines = [
            (
                f"{config.APP_NAME}   {timestamp()}   "
                f"{self._camera.description if self._camera else 'no camera'}"
            ),
            strip_html(status.fit_texts[0]) or "Fit: off",
            (
                f"Max power: {status.max_percent:.1f} %"
                if status.max_percent is not None
                else ""
            ),
            (
                f"FPS: {status.fps}   Background subtracted: "
                f"{self.settings.subtract_background}   Avgs. shown/analysis: "
                f"{self.settings.display_average_frames}/"
                f"{self.settings.analysis_average_frames}   Pixel size: "
                f"{self.settings.pixel_size_um:g} µm"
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
        path = unique_path(
            base_path.with_name(base_path.name + "_screen"),
            ".png",
            self.overwrite_checkbox.get(),
        )
        path.parent.mkdir(parents=True, exist_ok=True)
        image.save(str(path))
        print(f"Saved screenshot {path.name}")

    def _update_roi_view(self, rgb):
        if self.settings.roi_rect is None:
            return
        h, w = rgb.shape[:2]
        x, y, rw, rh = self.settings.roi_rect
        x, y = max(0, x), max(0, y)
        rw, rh = min(w - x, rw), min(h - y, rh)
        if rw <= 0 or rh <= 0:
            return
        if self.roi_same_cmap_checkbox.get():
            # copy: the overlays below draw in place and must not touch the main image
            roi_rgb = rgb[y : y + rh, x : x + rw].copy()
        else:
            frame = self.shared.display_frame.get()
            if frame is None or frame.shape[:2] != (h, w):
                return
            crop = frame[y : y + rh, x : x + rw]
            roi_rgb = apply_colormap(
                crop,
                colormap_limits(
                    crop,
                    ColormapMode.RELATIVE,
                    self.shared.power_scale.get(),
                    False,
                    None,
                ),
                self.settings.colormap,
            )
        factor = (
            config.ROI_VIEW_SUPERSAMPLE_FACTOR
            if min(rw, rh) < config.ROI_VIEW_SUPERSAMPLE_BELOW_PX
            else 1
        )
        if factor > 1:
            roi_rgb = np.repeat(np.repeat(roi_rgb, factor, axis=0), factor, axis=1)

        fit = self.shared.fit_result.get()
        if self.settings.fit_enabled and self.settings.show_fit and fit is not None:
            _amp, fx, fy, d_x, d_y, angle_rad, *_ = fit

            def to_view(v, origin):
                return (v - origin) * factor + (factor - 1) * 0.5

            blend_two_tone_fit_ellipse_inplace(
                roi_rgb,
                to_view(fx, x),
                to_view(fy, y),
                max(1, round(d_x / 2 * factor)),
                max(1, round(d_y / 2 * factor)),
                np.degrees(angle_rad),
                parse_color_to_rgb(config.FIT_ELLIPSE_COLORS[0]),
                parse_color_to_rgb(config.FIT_ELLIPSE_COLORS[1]),
                config.FIT_ELLIPSE_ALPHA,
                dash_period=config.FIT_ELLIPSE_DASH_PERIOD,
                dash_on=config.FIT_ELLIPSE_DASH_PERIOD / 2,
                thickness=1,
            )
        if self.show_x_checkbox.get():
            center = self.image_view.x_marker_center()
            if (
                center is not None
                and x <= center.x() < x + rw
                and y <= center.y() < y + rh
            ):
                # The scene uses pixel edges, OpenCV pixel centers: shift by 0.5.
                invert_x_marker_inplace(
                    roi_rgb,
                    center.x() - x - 0.5,
                    center.y() - y - 0.5,
                    max(3.0, float(self.image_view.x_marker_half_size())),
                    supersample_factor=factor,
                )
        if self._grid_lines > 0:
            draw_grid_lines_inplace(
                roi_rgb,
                line_count=self._grid_lines,
                color=parse_color_to_rgb(config.GRID_COLOR),
                alpha=config.GRID_ALPHA,
            )
        roi_rgb = np.ascontiguousarray(roi_rgb)
        rh2, rw2 = roi_rgb.shape[:2]
        pixmap = QPixmap.fromImage(
            QImage(roi_rgb.data, rw2, rh2, 3 * rw2, QImage.Format.Format_RGB888).copy()
        )
        self.roi_view_image.setPixmap(
            pixmap.scaled(
                self.roi_view_image.contentsRect().size(),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.FastTransformation,
            )
        )

    def _update_profile_plot(self):
        frame = self.shared.analysis_frame.get()
        if frame is None or self.settings.roi_rect is None:
            return
        x, y, w, h = self.settings.roi_rect
        img_h, img_w = frame.shape[:2]
        x1, y1, x2, y2 = max(0, x), max(0, y), min(img_w, x + w), min(img_h, y + h)
        if x2 <= x1 or y2 <= y1:
            return
        crop = frame[y1:y2, x1:x2]
        reduce = np.max if self.profile_mode_switch.get() else np.mean
        fit = self.shared.fit_result.get()
        if (
            self.profile_fit_checkbox.get()
            and self.settings.fit_enabled
            and fit is not None
        ):
            model = gaussian_image(fit, x1, y1, x2 - x1, y2 - y1)
            self.intensity_plot_widget.set_fit_curves(
                self._to_percent(reduce(model, axis=0)),
                self._to_percent(reduce(model, axis=1)),
            )
        else:
            self.intensity_plot_widget.set_fit_curves(None, None)
        self.intensity_plot_widget.update_plot(
            self._to_percent(reduce(crop, axis=0)),
            self._to_percent(reduce(crop, axis=1)),
        )

    def _load_dead_pixels(self):
        if self._camera is None:
            return
        stored = _read_dead_pixel_file().get(self._camera.type_name, [])
        self.settings.dead_pixels = tuple(tuple(p) for p in stored)
        self._update_dead_pixel_label()

    def _store_dead_pixels(self, pixels):
        self.settings.dead_pixels = tuple(sorted(set(pixels)))
        if self._camera is not None:
            data = _read_dead_pixel_file()
            data[self._camera.type_name] = [list(p) for p in self.settings.dead_pixels]
            config.DEAD_PIXELS_PATH.write_text(json.dumps(data), encoding="utf-8")
        self._update_dead_pixel_label()

    def _update_dead_pixel_label(self):
        count = len(self.settings.dead_pixels)
        self.dead_count_label.setText(
            f"{count} pixel(s) marked. Ctrl+click the image to mark/unmark one."
        )

    def _toggle_dead_pixel(self, x, y):
        frame = self.shared.analysis_frame.get()
        if frame is None or not (0 <= y < frame.shape[0] and 0 <= x < frame.shape[1]):
            return
        pixel = displayed_to_raw_pixel(
            (y, x), frame.shape[:2], self.settings.rotation_deg, self.settings.mirror
        )
        pixels = set(self.settings.dead_pixels)
        pixels.symmetric_difference_update({pixel})
        self._store_dead_pixels(pixels)
        state = "marked" if pixel in pixels else "unmarked"
        print(f"Pixel row {pixel[0]}, column {pixel[1]} {state} as dead")

    def _detect_dead_pixels(self):
        if self._camera is None:
            print("[Problem] Connect a camera first")
            return
        background = load_background(self._camera.type_name)
        if background is None:
            print("[Problem] Take a background first: dead pixels are found in it")
            return
        found = find_outlier_pixels(background, self.dead_sigma_selector.get())
        if len(found) > 0.01 * background.size:
            print(f"[Warning] {len(found)} pixels found: too many, raise the threshold")
            return
        self._store_dead_pixels(set(self.settings.dead_pixels) | set(found))
        print(f"Found {len(found)} hot/dead pixel(s) in the background")

    def _clear_dead_pixels(self):
        self._store_dead_pixels(())

    def _camera_key(self, name):
        camera_type = self._camera.type_name if self._camera else "none"
        return f"camera/{camera_type}/{name}"

    def _load_camera_settings(self, camera):
        """Pixel size, exposure and gain are remembered per camera type."""
        if camera is None:
            return
        default_pixel = camera.pixel_size_um or config.DEFAULT_PIXEL_SIZE_UM
        pixel = float(
            self.gui_state.value(self._camera_key("pixel_size_um"), default_pixel)
        )
        self.pixel_size_selector.set_and_trigger(pixel)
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
            label = getattr(selector, "label", None)
            if isinstance(label, QLabel):
                label.setText(
                    f"Camera {name} [{unit}]" if unit else f"Camera {name} (n/a)"
                )
            stored = self.gui_state.value(self._camera_key(name))
            setattr(self.settings, name, float(stored) if stored is not None else None)
            if stored is not None:
                selector.set(float(stored))
            elif name == "exposure" and unit is not None:
                self._start_with_minimum_exposure(camera)
        self._load_dead_pixels()

    def _start_with_minimum_exposure(self, camera):
        """First time this camera type is seen: shortest exposure (safe for the sensor)."""
        minimum = camera.minimum_exposure()
        if minimum is None:
            return
        self.exposure_selector.set_and_trigger(minimum)  # also remembers it
        print(
            f"First time with {camera.type_name}: camera exposure set to its minimum "
            f"({minimum:g} {camera.exposure_unit})."
        )

    def _on_pixel_size_change(self, value):
        self.settings.pixel_size_um = float(value)
        if self._camera is not None:
            self.gui_state.setValue(self._camera_key("pixel_size_um"), float(value))
        if hasattr(self, "ruler_checkbox"):  # not while the sidebar is being built
            self._toggle_ruler(self.ruler_checkbox.get())

    def _on_camera_control(self, name, value):
        """Exposure/gain: the camera thread sends it to the camera."""
        setattr(self.settings, name, float(value))
        if self._camera is not None:
            self.gui_state.setValue(self._camera_key(name), float(value))

    def _on_source_selected(self, key):
        if self.simulated_beam_checkbox.get():
            self.simulated_beam_checkbox.set(
                False
            )  # a picked camera ends the simulation
        self.settings.source = key or ""
        self.acquisition.request_reconnect()

    def _on_subtract_background_change(self, state):
        if state and not self.acquisition.background_exists():
            print("[Problem] Take a background first")
            self.bg_checkbox.set(False)
            state = False
        self.settings.subtract_background = bool(state)

    def _on_colormap_mode_change(self, value):
        self.settings.colormap_mode = ColormapMode(int(value or 0))
        custom = self.settings.colormap_mode == ColormapMode.CUSTOM
        for widget in (
            self.cmap_min_selector,
            self.cmap_max_selector,
            self.cmap_use_current_button,
        ):
            widget.setEnabled(custom)
        self._on_custom_range_change()

    def _on_custom_range_change(self):
        self.settings.colormap_custom_percent = (
            float(self.cmap_min_selector.get()),
            float(self.cmap_max_selector.get()),
        )

    def _use_current_range(self):
        image_range = self._last_status.image_range_percent
        if image_range is None:
            return
        self.cmap_min_selector.set_and_trigger(round(image_range[0], 1))
        self.cmap_max_selector.set_and_trigger(round(image_range[1], 1))

    def _toggle_x_marker(self, state):
        self.image_view.set_x_marker_visible(bool(state))

    def _toggle_ruler(self, state):
        self.image_view.set_ruler(self.settings.pixel_size_um if state else None)

    def _set_grid_lines(self, value):
        self._grid_lines = max(0, int(value))
        self.image_view.set_grid_line_count(self._grid_lines)

    def _snapshot_base_path(self):
        return strip_ending(
            resolve_save_path(self.snapshot_path_selector.get()), SNAPSHOT_ENDINGS
        )

    def _on_snapshot_click(self):
        if not self.acquisition.camera.connected:
            print("[Problem] Connect a camera first")
            return
        fmt = next(
            f for f in SnapshotFormat if f.label == self.snapshot_format_dropdown.get()
        )
        base = self._snapshot_base_path()
        if self.screenshot_checkbox.get():
            self._save_annotated_screenshot(base)
        self.snapshot_button.start_running_appearance("Saving Snapshot...")
        self.acquisition.request_snapshot(
            base,
            fmt,
            int(self.snapshot_avg_selector.get()),
            self.overwrite_checkbox.get(),
        )

    def _on_take_background_click(self):
        if not self.acquisition.camera.connected:
            print("[Problem] Connect a camera first")
            return
        self.take_bg_button.start_running_appearance("Saving Background...")
        self.acquisition.request_background(self.bg_seconds_selector.get())

    def _on_record_click(self):
        recorder = self.acquisition.recorder
        if recorder.is_recording:
            recorder.stop(wait=False)
            return
        if not self.acquisition.camera.connected:
            print("[Problem] Connect a camera first")
            return
        fmt = next(
            f for f in RecordingFormat if f.label == self.record_format_dropdown.get()
        )
        base = strip_ending(
            resolve_save_path(self.record_path_selector.get()), SNAPSHOT_ENDINGS
        )
        fps = self.acquisition.fps or 30.0
        path = recorder.start(
            base,
            fmt,
            self.shared.power_scale.get(),
            fps,
            max_seconds=self.record_seconds_selector.get(),
            every_nth=self.record_every_selector.get(),
            overwrite=self.overwrite_checkbox.get(),
        )
        print(f"Recording to {path.name} ...")
        self.record_button.widget.setText("Stop Recording (Ctrl+R)")
        self._update_activity()
        self.record_button.widget.setStyleSheet(
            "QPushButton { color: #e5484d; font-weight: 700; }"
        )

    @Slot(str)
    def _on_action_finished(self, action):
        if action == "snapshot":
            self.snapshot_button.stop_running_appearance()
        elif action == "background":
            self.take_bg_button.stop_running_appearance()
        elif action == "recording":
            self.record_button.widget.setText("Start Recording (Ctrl+R)")
            self._update_activity()
            self.record_button.widget.setStyleSheet("")

    @Slot(str)
    def _print_html(self, html):
        if self.output_terminal is not None:
            self.output_terminal.log(html)
        else:
            print(strip_html(html))

    def _update_power_banner(self):
        value = self._last_status.max_percent
        simulate = self.simulate_warning_checkbox.get()
        if value is None and not simulate:
            self.set_banner_showing_state(False)
            return
        if not simulate and (
            value is None or value <= config.MAX_POWER_ALLOWED_PERCENT
        ):
            self.set_banner_showing_state(False)
            return
        shown = f"{value:.1f}%" if value is not None else "(simulated)"
        self.set_banner_text(f"TOO MUCH POWER! {shown}")
        self.set_banner_showing_state(True)

    def _mark_layout_interaction(self, *_args):
        self._layout_interaction_deadline = (
            time.perf_counter() + config.INTERACTION_HOLD_S
        )

    def _ui_interaction_active(self):
        return (
            self.image_view.roi.is_interacting()
            or self.image_view.x_marker.is_interacting()
            or (time.perf_counter() < self._layout_interaction_deadline)
        )

    def _to_percent(self, raw):
        scale = self.shared.power_scale.get()
        return scale.to_percent(raw, bool(self.shared.background_subtracted.get()))

    def _scaled_font(self, label, scale):
        font = QFont(label.font())
        base = self._title_base_point_sizes.get(label, font.pointSizeF())
        font.setPointSizeF(max(6.0, base * scale))
        return font

    def _scaled_font_metrics(self, label, scale):
        return QFontMetrics(self._scaled_font(label, scale))

    def _title_bar_label_width(self, label, text, scale=1.0):
        if not text:
            return 0
        margins = label.contentsMargins()
        return (
            self._scaled_font_metrics(label, scale).horizontalAdvance(text)
            + margins.left()
            + margins.right()
            + 4
        )

    def _ensure_fit(self):
        if not self.fit_checkbox.get():
            self.fit_checkbox.set_and_trigger(True)


def displayed_to_raw_pixel(row_col, displayed_shape, rotation_deg, mirror):
    """(row, col) in the rotated/mirrored image -> (row, col) in the raw camera image."""
    rotated = (int(rotation_deg) // 90) % 2 == 1
    raw_shape = displayed_shape[::-1] if rotated else displayed_shape
    index = np.arange(raw_shape[0] * raw_shape[1]).reshape(raw_shape)
    raw_index = int(orient(index, rotation_deg, mirror)[row_col])
    return divmod(raw_index, raw_shape[1])


def find_outlier_pixels(image, sigma) -> list[tuple[int, int]]:
    """Pixels that differ from the median of their neighbors by > sigma robust std devs."""
    image = np.asarray(image)
    source = image if image.dtype in (np.uint8, np.uint16) else image.astype(np.float32)
    diff = image.astype(np.float64) - cv2.medianBlur(source, 3).astype(np.float64)
    spread = 1.4826 * np.median(np.abs(diff - np.median(diff)))
    rows, cols = np.nonzero(np.abs(diff) > sigma * max(spread, 1e-12))
    return list(zip(rows.tolist(), cols.tolist()))


def _shown(dock) -> bool:
    """True if the dock's content is on screen (not closed, not a hidden tab)."""
    widget = dock.widget()
    return dock.isVisible() and widget is not None and widget.isVisible()


def _toggle_button(text, tooltip):
    button = QPushButton(text)
    button.setCheckable(True)
    button.setToolTip(tooltip)
    button.setFixedWidth(44)
    return button


# --- Private helpers ---

_MEDIAN_COLOR = "#ffffff"
_LOW_COLOR = "#7cf2c8"
_PEAK_COLOR = "#ff3b30"


def _read_dead_pixel_file() -> dict:
    try:
        return json.loads(config.DEAD_PIXELS_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
