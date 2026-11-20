"""The main window: sidebar settings, live image, ROI view, plots and power bar."""

import json
import time

import cv2
import numpy as np
from PySide6.QtCore import QRectF, Qt, Slot
from PySide6.QtGui import QColor, QFont, QFontMetrics, QImage, QPainter, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QSplitter,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

import config
from analysis.processing import (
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
from core.acquisition import AcquisitionLoop, FitLoop, MetricsLoop
from core.saving import (
    RecordingFormat,
    SnapshotFormat,
    load_background,
    resolve_save_path,
    strip_ending,
    timestamp,
    unique_path,
)
from core.state import AppSignals, Settings, SharedData, Status
from gui.image_view import THEME_REFRESH_EVENT_TYPES, ImageView
from gui.panels import M2Panel, StabilityPanel
from gui.plots import MetricsTimePlots, toggle_button_stylesheet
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
    ProfilePlot,
    RadioButtons,
    SourceDropdown,
    Switch,
    refresh_widget_style,
)

SNAPSHOT_ENDINGS = [fmt.ending for fmt in SnapshotFormat] + [
    fmt.ending for fmt in RecordingFormat
]


class MainWindow(ImageWindow):
    def __init__(self, state_file_path=config.GUI_STATE_PATH):
        self.settings = Settings()
        self.shared = SharedData()
        self.signals = AppSignals()
        self.acquisition = AcquisitionLoop(self.settings, self.shared, self.signals)
        self.fit_loop = FitLoop(self.settings, self.shared)
        self.metrics_loop = MetricsLoop(self.settings, self.shared)
        self._camera = None
        self._last_status = Status()
        self._power_scale = None

        image_view = ImageView(QPixmap(640, 512))
        image_view.setObjectName("main_image_view")
        power_column = self._build_power_column()
        self.power_column = power_column
        super().__init__(
            title=config.APP_NAME,
            icon_path=str(config.ICON_PATH),
            default_width=1600,
            default_height=900,
            default_sidebar_width=260,
            state_file_path=state_file_path,
            add_output_terminal=True,
            image_widget=image_view,
            side_widget=power_column,
        )
        self.signals.status.connect(self._on_status)
        self.signals.source_changed.connect(self._on_source_changed)
        self.signals.action_finished.connect(self._on_action_finished)
        self.signals.background_switched_off.connect(
            lambda: self.bg_checkbox.set_and_trigger(False)
        )
        self.signals.print_html.connect(self._print_html)

        self._build_title_bar()
        self._build_sidebar()
        self._build_side_panels()
        self._add_tooltips()

        self.threads = [
            LoopThread(self, self.acquisition.step),
            LoopThread(self, self.fit_loop.step),
            LoopThread(self, self.metrics_loop.step),
        ]
        self._last_metrics_plot_draw_t = 0.0
        self._last_profile_plot_t = 0.0
        self._last_stability_refresh_t = 0.0
        self._layout_interaction_deadline = 0.0
        self._last_interaction_display_t = 0.0
        self._last_interaction_aux_t = 0.0
        for splitter in self.findChildren(QSplitter):
            splitter.splitterMoved.connect(self._mark_layout_interaction)
        self.image.pixel_ctrl_clicked.connect(self._toggle_dead_pixel)
        self._sync_all()

    # ------------------------------------------------------------------ building

    def _build_power_column(self):
        self.power_bar = ColoredProgressBar(min_val=0.0, max_val=100.0, label=False)
        self.power_bar.progress.setOrientation(Qt.Orientation.Vertical)
        self.power_bar.progress.set_tick_overlay(True, tick_count=11)
        self.power_bar.setSizePolicy(
            QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Expanding
        )
        # The value sits above the bar (saves title bar space) and shows the real value,
        # also above 100 %, while the bar itself stops at the top.
        self.power_label = QLabel("--%")
        self.power_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        font = QFont(self.power_label.font())
        font.setBold(True)
        font.setPointSize(10)
        self.power_label.setFont(font)
        self.power_label.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed
        )
        column = QWidget()
        column.setFixedWidth(config.POWER_BAR_WIDTH_PX)
        layout = QVBoxLayout(column)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        layout.addWidget(self.power_label)
        layout.addWidget(self.power_bar, 1)
        return column

    def _build_title_bar(self):
        for label, size in ((self.fps_label, 14),):
            font = QFont(label.font())
            font.setBold(True)
            font.setPointSize(size)
            label.setFont(font)
        self.fps_label.setContentsMargins(0, 0, 6, 0)
        self.fit_fps_label = QLabel("| Fit FPS: --")
        self.fit_fps_label.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )
        self.fit_fps_label.setFont(self.fps_label.font())
        self.fit_fps_label.setContentsMargins(0, 0, 6, 0)
        self.fit_fps_label.hide()
        self._full_top_line_text = ""
        self._medium_top_line_text = ""
        self._compact_top_line_text = ""
        self._fps_value_text = "--"
        self._fit_fps_value_text = None
        self.top_line_layout.removeWidget(self.fps_label)
        self.top_line_layout.insertWidget(1, self.fps_label)
        self.top_line_layout.insertWidget(2, self.fit_fps_label)
        # The title bar adapts to the window, not the other way around: no label demands a
        # minimum width; _update_top_bar_fps_labels picks shorter texts and smaller fonts.
        for label in (self.top_line, self.fps_label, self.fit_fps_label):
            label.setMinimumWidth(0)
            label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self._title_base_point_sizes = {
            label: label.font().pointSizeF()
            for label in (self.top_line, self.fps_label, self.fit_fps_label)
        }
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
        self.digital_exposure_selector = FloatSelector(
            lambda v: setattr(s, "digital_exposure", float(v)), start_value=1.0,
            min_float=0.01, max_float=1000.0, step=0.1, decimals=2,
            label="Digital exposure ×",
        )  # fmt: skip
        self.digital_exposure_selector.setObjectName("digital_exposure")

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
            label="Avgs. (shown image)",
            start_value=1,
            min_int=1,
            max_int=1000,
        )
        self.display_avg_selector.setObjectName("display_average_frames")
        self.cmap_radio = RadioButtons(
            on_change=self._on_colormap_mode_change,
            button_labels=["Rel.", "Abs.", "Cust."],
            columns=3,
            start_value=0,
            label="Color Map",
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
        self.cmap_range_label = QLabel("Image: -- … -- %")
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
        self.roi_same_cmap_checkbox = Checkbox(label="ROI same Cmap as full")
        self.roi_same_cmap_checkbox.setObjectName("roi_same_cmap")
        self.analysis_avg_selector = IntSelector(
            lambda v: setattr(s, "analysis_average_frames", int(v)),
            label="Avgs. (fit and plots)",
            start_value=1,
            min_int=1,
            max_int=1000,
        )
        self.analysis_avg_selector.setObjectName("analysis_average_frames")
        self.fit_checkbox = Checkbox(self._toggle_fit, "Fit Gaussian")
        self.fit_checkbox.setObjectName("fit_gaussian")
        self.show_fit_checkbox = Checkbox(
            lambda v: setattr(s, "show_fit", bool(v)), "Show Fit", start_value=True
        )
        self.show_fit_checkbox.setObjectName("show_fit")
        self.plot_panel_checkbox = Checkbox(
            self._toggle_plot_panel, "Show Plot Panel", start_value=True
        )
        self.plot_panel_checkbox.setObjectName("show_plot_panel")
        self.profile_fit_checkbox = Checkbox(
            label="Show Fit in Profile", start_value=True
        )
        self.profile_fit_checkbox.setObjectName("profile_show_fit")
        self.profile_mode_switch = Switch(
            start_value=0,
            left_text="Mean",
            right_text="Max",
            on_change=self._update_profile_title,
        )
        self.profile_mode_switch.setObjectName("profile_max")
        self.metrics_seconds_selector = IntSelector(
            None,
            label="History [s]",
            start_value=30,
            min_int=1,
            max_int=config.METRICS_MAX_HISTORY_S,
        )
        self.metrics_seconds_selector.setObjectName("metrics_history_s")

        # snapshot
        self.snapshot_button = Button(self._on_snapshot_click, "Save Snapshot")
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
        self.record_button = Button(self._on_record_click, "Start Recording")
        self.record_format_dropdown = Dropdown(
            [fmt.label for fmt in RecordingFormat], on_select_function=lambda _v: None
        )
        self.record_format_dropdown.setObjectName("recording_format")
        self.record_seconds_selector = IntSelector(
            None, label="Max. Length [s] (0 = no limit)", start_value=60, min_int=0,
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

        # reference marker and fiber coupling
        self.reference_button = Button(
            self._set_reference, "Set Reference at Fit Center"
        )
        self.clear_reference_button = Button(self._clear_reference, "Clear Reference")
        self.mfd_selector = FloatSelector(
            self._on_mfd_change, start_value=0.0, min_float=0.0, max_float=10000.0,
            step=0.5, decimals=1, label="Fiber MFD [µm]",
        )  # fmt: skip
        self.mfd_selector.setObjectName("fiber_mfd_um")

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

        # advanced
        self.simulate_warning_checkbox = Checkbox(
            lambda _v: self._update_power_banner(), "Simulate Power Warning"
        )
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
                self.digital_exposure_selector,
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
                self.plot_panel_checkbox,
                self.profile_mode_switch,
                self.profile_fit_checkbox,
                self.metrics_seconds_selector,
            ),
            CollapsibleSection(
                "Reference / Fiber",
                self.reference_button,
                self.clear_reference_button,
                self.mfd_selector,
                expanded=False,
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
                "Advanced",
                self.simulate_warning_checkbox,
                self.reset_gui_button,
                expanded=False,
            ),
        ]
        for section in sections:
            self.sidebar.add(section)

    def _build_side_panels(self):
        # ROI view
        self.roi_view_widget = QWidget()
        roi_layout = QVBoxLayout(self.roi_view_widget)
        roi_layout.setContentsMargins(0, 0, 0, 0)
        roi_layout.setSpacing(0)
        self.roi_view_title = QLabel("ROI View")
        self.roi_view_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        font = QFont(self.roi_view_title.font())
        font.setBold(True)
        font.setPointSize(16)
        self.roi_view_title.setFont(font)
        self.roi_view_title.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed
        )
        self.roi_view_image = QLabel()
        self.roi_view_image.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.roi_view_image.setStyleSheet("border: 1px solid gray;")
        # Ignored: the label must not grow with a large pixmap
        self.roi_view_image.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored
        )
        self.roi_view_image.setMinimumSize(100, 100)
        roi_layout.addWidget(self.roi_view_title, 0, Qt.AlignmentFlag.AlignTop)
        roi_layout.addWidget(self.roi_view_image, 1)

        splitter = self.content_horizontal_splitter
        splitter.setChildrenCollapsible(False)
        splitter.setStyleSheet(_SPLITTER_STYLE)
        splitter.addWidget(self.roi_view_widget)

        # intensity profile
        self.intensity_plot_widget = ProfilePlot()
        self.intensity_plot_widget.axes.set_title("")
        self.intensity_plot_container = QWidget()
        profile_layout = QVBoxLayout(self.intensity_plot_container)
        profile_layout.setContentsMargins(0, 0, 0, 0)
        profile_layout.setSpacing(0)
        self.intensity_plot_title = _bold_label("", 11)
        self.intensity_pin_button = _toggle_button(
            "\U0001f4cc", "Pin current X/Y profile peaks", 34
        )
        self.intensity_pin_button.toggled.connect(self._on_intensity_pin_toggled)
        self.intensity_track_max_button = _toggle_button(
            "Max", "Track the highest X/Y profile peaks seen after enabling", 44
        )
        self.intensity_track_max_button.toggled.connect(
            self._on_intensity_track_max_toggled
        )
        title_row = QHBoxLayout()
        title_row.addWidget(self.intensity_plot_title, 1)
        title_row.addWidget(
            self.intensity_track_max_button, 0, Qt.AlignmentFlag.AlignRight
        )
        title_row.addWidget(self.intensity_pin_button, 0, Qt.AlignmentFlag.AlignRight)
        profile_layout.addLayout(title_row)
        profile_layout.addWidget(self.intensity_plot_widget, 1)
        self._update_intensity_pin_button_style(False)
        self._update_intensity_track_max_button_style(False)

        # plot panel: tabs, only the visible one is updated
        self.roi_metrics_plot_widget = MetricsTimePlots()
        self.stability_panel = StabilityPanel(self.metrics_loop, self.settings)
        self.m2_panel = M2Panel(self.shared, self.settings, self._ensure_fit)
        self.plot_tabs = QTabWidget()
        self.plot_tabs.setObjectName("plot_tabs")
        for widget, name, tip in (
            (
                self.intensity_plot_container,
                "Profile",
                "Mean/max intensity along x and y",
            ),
            (self.roi_metrics_plot_widget, "Metrics", "Width and power over time"),
            (
                self.stability_panel,
                "Stability",
                "Pointing/power/width statistics over minutes",
            ),
            (self.m2_panel, "M²", "Beam quality from a scan along the beam"),
        ):
            index = self.plot_tabs.addTab(widget, name)
            self.plot_tabs.setTabToolTip(index, tip)
        self.plot_tabs.currentChanged.connect(lambda _i: self._on_plot_tab_changed())
        self.analysis_panels_container = QWidget()
        analysis_layout = QVBoxLayout(self.analysis_panels_container)
        analysis_layout.setContentsMargins(0, 0, 0, 0)
        analysis_layout.setSpacing(0)
        hint = QLabel("Right-click a plot to set its Y limits")
        hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hint.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        analysis_layout.addWidget(hint)
        analysis_layout.addWidget(self.plot_tabs, 1)
        splitter.addWidget(self.analysis_panels_container)
        for i in range(3):
            splitter.setStretchFactor(i, 1)
        splitter.setSizes([1000, 1000, 1000])  # equal start; the GUI state may restore

    def _add_tooltips(self):
        tips = {
            self.source_dropdown: "Camera to use. The type (FLIR Boson, PointGrey, generic) is "
            "detected from the device; a COM port is a Boson's control port.",
            self.rotation_radio: "Rotate the image (counter-clockwise)",
            self.mirror_checkbox: "Mirror the image left-right",
            self.take_bg_button: "Block the beam! Averages the frames of 'Average over' "
            "and saves them as background",
            self.bg_checkbox: "Subtract the saved background from every frame",
            self.display_avg_selector: "Moving average of the shown image only",
            self.cmap_radio: "Color map range: Rel. = image min..max, Abs. = 0..100 %, "
            "Cust. = your range",
            self.cmap_use_current_button: "Set the custom range to the current image range",
            self.grid_lines_selector: "Number of grid lines over the image (0 = off)",
            self.show_x_checkbox: "Movable X marker (arrow keys move it by 1 pixel)",
            self.ruler_checkbox: "Scale bar (uses the pixel size of the Camera section)",
            self.use_roi_checkbox: "Limit fit, profile and metrics to the red rectangle",
            self.roi_same_cmap_checkbox: "Color the ROI view like the full image (else its own range)",
            self.analysis_avg_selector: "Moving average used for fit, profile and metrics "
            "(separate from the shown image)",
            self.fit_checkbox: "Fit a rotated 2-D Gaussian: 1/e² diameters, ellipticity, angle",
            self.show_fit_checkbox: "Draw the fitted 1/e² ellipse",
            self.plot_panel_checkbox: "Tabs with profile, metrics, stability and M²",
            self.profile_fit_checkbox: "Dashed: the same profile of the fitted Gaussian",
            self.pixel_size_selector: "Pixel pitch of this camera; remembered per camera type",
            self.exposure_selector: "The camera's real exposure time, in its own unit; only "
            "for cameras that support it. Remembered per camera type.",
            self.gain_selector: "The camera's real gain, in its own unit; remembered per "
            "camera type",
            self.digital_exposure_selector: "Brightens (×>1) or darkens the shown image in "
            "software. Only the display changes: power %, fit and saved raw data keep the "
            "real values. Has no visible effect with the 'Rel.' color map.",
            self.bg_seconds_selector: "How long to average for the background "
            "(at least one frame)",
            self.reference_button: "Drop a crosshair at the current fit center. The title "
            "then shows the offset of the beam from it (e.g. to re-align onto a fiber).",
            self.clear_reference_button: "Remove the reference crosshair",
            self.mfd_selector: "Fiber mode field diameter. With a reference set, the title "
            "estimates the coupling efficiency (Gaussian overlap; assumes the camera sees "
            "the fiber plane 1:1 and flat wavefronts). 0 = off.",
            self.dead_correct_checkbox: "Replace marked pixels by the median of their "
            "neighbors (before everything else)",
            self.dead_sigma_selector: "Detection: how far (in robust standard deviations) "
            "a background pixel may differ from its neighbors",
            self.detect_dead_button: "Find hot/dead pixels in the saved background",
            self.clear_dead_button: "Forget all marked pixels",
            self.metrics_seconds_selector: "Time span of the Metrics tab",
            self.snapshot_button: "Save the averaged image in the chosen format",
            self.snapshot_format_dropdown: "TIFFs hold a color preview plus the raw data",
            self.snapshot_path_selector: "Relative paths are saved in the captures folder",
            self.screenshot_checkbox: "Also save a PNG of the window content with the fit "
            "results and settings written below it",
            self.record_button: "Record a video with the settings below",
            self.record_format_dropdown: "Raw TIFF keeps all bits and can be played back with "
            "the 'Video file' camera source",
            self.simulate_warning_checkbox: "Show the power warning banner for testing",
            self.reset_gui_button: "Start with default settings next time",
        }
        for widget, text in tips.items():
            widget.setToolTip(text)

    def _sync_all(self):
        self._toggle_roi(self.use_roi_checkbox.get())
        self._toggle_x_marker(self.show_x_checkbox.get())
        self._toggle_ruler(self.ruler_checkbox.get())
        self._set_grid_lines(self.grid_lines_selector.get())
        self._toggle_plot_panel(self.plot_panel_checkbox.get())
        self._load_dead_pixels()
        self._on_colormap_mode_change(self.cmap_radio.get())
        self._update_profile_title()
        self._sync_analysis_control_states()
        self._update_top_bar_fps_labels()

    # ------------------------------------------------------------------ settings

    def _on_source_selected(self, key):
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

    def _toggle_fit(self, state):
        if state and not self.settings.fit_enabled:
            # start fresh: an old fit would be the start guess for a beam that moved
            self.shared.fit_result.set(None)
            self.shared.fit_epoch.set(self.shared.fit_epoch.get() + 1)
        self.settings.fit_enabled = bool(state)
        self._fit_fps_value_text = "--" if state else None
        self._sync_analysis_control_states()
        self._update_top_bar_fps_labels()

    def _toggle_roi(self, state):
        self.settings.use_roi = bool(state)
        self.image.set_roi_visible(bool(state))
        self.roi_view_widget.setVisible(bool(state))
        self._sync_analysis_control_states()
        self._sync_aux_panel_minimum_widths()

    def _toggle_x_marker(self, state):
        self.image.set_x_marker_visible(bool(state))

    def _toggle_ruler(self, state):
        self.image.set_ruler(self.settings.pixel_size_um if state else None)

    def _set_grid_lines(self, value):
        self._grid_lines = max(0, int(value))
        self.image.set_grid_line_count(self._grid_lines)

    def _toggle_plot_panel(self, state):
        self.analysis_panels_container.setVisible(bool(state))
        self._on_plot_tab_changed()
        self._sync_aux_panel_minimum_widths()

    def _on_plot_tab_changed(self):
        metrics_visible = (
            self.plot_panel_checkbox.get()
            and self.plot_tabs.currentWidget() is self.roi_metrics_plot_widget
        )
        if metrics_visible and not self.settings.metrics_enabled:
            self.metrics_loop.request_reset()
        self.settings.metrics_enabled = bool(metrics_visible)
        self._sync_analysis_control_states()

    def _visible_tab(self):
        return (
            self.plot_tabs.currentWidget() if self.plot_panel_checkbox.get() else None
        )

    def _update_profile_title(self, *_args):
        kind = "Max" if self.profile_mode_switch.get() else "Mean"
        self.intensity_plot_title.setText(f"{kind} Intensity Profile [% Power]")

    def _sync_analysis_control_states(self):
        self.show_fit_checkbox.setEnabled(self.fit_checkbox.get())
        self.profile_mode_switch.setEnabled(self.plot_panel_checkbox.get())
        self.roi_same_cmap_checkbox.setEnabled(self.use_roi_checkbox.get())
        self.metrics_seconds_selector.setEnabled(self.plot_panel_checkbox.get())

    # ------------------------------------------------------------------ per camera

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
        for name, selector, unit in (
            ("exposure", self.exposure_selector, camera.exposure_unit),
            ("gain", self.gain_selector, camera.gain_unit),
        ):
            selector.setEnabled(unit is not None)
            label = getattr(selector, "label", None)
            if isinstance(label, QLabel):
                label.setText(
                    f"Camera {name} [{unit}]" if unit else f"Camera {name} (n/a)"
                )
            stored = self.gui_state.value(self._camera_key(name))
            setattr(self.settings, name, float(stored) if stored is not None else None)
            if stored is not None:
                selector.set(float(stored))
        self._load_dead_pixels()

    def _on_pixel_size_change(self, value):
        self.settings.pixel_size_um = float(value)
        if self._camera is not None:
            self.gui_state.setValue(self._camera_key("pixel_size_um"), float(value))
        if hasattr(self, "ruler_checkbox"):  # not while the sidebar is being built
            self._toggle_ruler(self.ruler_checkbox.get())
            self._update_reference_marker()

    def _on_camera_control(self, name, value):
        """Exposure/gain: the camera thread sends it to the camera."""
        setattr(self.settings, name, float(value))
        if self._camera is not None:
            self.gui_state.setValue(self._camera_key(name), float(value))

    # ------------------------------------------------------------------ reference / fiber

    def _set_reference(self):
        fit = self.shared.fit_result.get()
        if not self.settings.fit_enabled or fit is None:
            print(
                "[Problem] Switch on Fit Gaussian first: the reference goes to the fit center"
            )
            return
        self.settings.reference_px = (float(fit[1]), float(fit[2]))
        self._update_reference_marker()
        print(f"Reference set at x = {fit[1]:.1f} px, y = {fit[2]:.1f} px")

    def _clear_reference(self):
        self.settings.reference_px = None
        self._update_reference_marker()

    def _on_mfd_change(self, value):
        self.settings.fiber_mfd_um = float(value)
        self._update_reference_marker()

    def _update_reference_marker(self):
        reference = self.settings.reference_px
        if reference is None:
            self.image.set_reference(None)
            return
        circle_px = self.settings.fiber_mfd_um / max(self.settings.pixel_size_um, 1e-9)
        self.image.set_reference(*reference, circle_px)

    def _ensure_fit(self):
        if not self.fit_checkbox.get():
            self.fit_checkbox.set_and_trigger(True)

    # ------------------------------------------------------------------ dead pixels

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
        background = load_background()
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

    # ------------------------------------------------------------------ actions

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
        self.record_button.widget.setText("Stop Recording")
        self.record_button.widget.setStyleSheet(
            "QPushButton { color: #e5484d; font-weight: 700; }"
        )

    def _save_annotated_screenshot(self, base_path):
        """PNG of the visible panels with the title text and settings written below."""
        shot = self.main_widget.grab().toImage()
        status = self._last_status
        lines = [
            f"{config.APP_NAME}   {timestamp()}   "
            f"{self._camera.description if self._camera else 'no camera'}",
            strip_html(status.fit_texts[0]) or "Fit: off",
            f"Max power: {status.max_percent:.1f} %"
            if status.max_percent is not None
            else "",
            f"FPS: {status.fps}   Background subtracted: {self.settings.subtract_background}   "
            f"Avgs. shown/analysis: {self.settings.display_average_frames}/"
            f"{self.settings.analysis_average_frames}   Pixel size: {self.settings.pixel_size_um:g} µm",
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

    # ------------------------------------------------------------------ worker signals

    @Slot(object)
    def _on_status(self, status: Status):
        self._last_status = status
        (
            self._full_top_line_text,
            self._medium_top_line_text,
            self._compact_top_line_text,
        ) = status.fit_texts
        if status.max_percent is not None:
            self.power_bar.set(status.max_percent)
            self.power_label.setText(f"{status.max_percent:.1f}%")
        if status.median_percent is not None:
            self.power_bar.set_markers(
                [
                    (status.median_percent, _MEDIAN_COLOR),
                    (status.low_percent, _LOW_COLOR),
                ]
            )
            self.power_column.setToolTip(
                f"Number and bar: brightest pixel, {status.max_percent:.1f} % "
                "(the bar stops at 100 %, the number doesn't)\n"
                f"White line: median of all pixels, {status.median_percent:.1f} %\n"
                f"Cyan line: 5 % of the pixels are below {status.low_percent:.1f} %\n"
                "(median and 5 % show the background level and its noise)"
            )
        self._update_power_banner()
        self._fps_value_text = str(status.fps) if status.fps is not None else "--"
        if self.settings.fit_enabled:
            self._fit_fps_value_text = str(status.fit_fps) if status.fit_fps else "--"
        else:
            self._fit_fps_value_text = None
        if status.image_range_percent is not None:
            low, high = status.image_range_percent
            self.cmap_range_label.setText(f"Shown range: {low:.1f} … {high:.1f} %")
        self._update_top_bar_fps_labels()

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
        self.roi_view_title.setText(
            f"ROI View ({config.SIMULATED_TEXT})" if simulated else "ROI View"
        )
        self._last_status = Status()
        self._full_top_line_text = self._medium_top_line_text = (
            self._compact_top_line_text
        ) = ""
        self._fps_value_text = "--"
        self.power_bar.set(0.0)
        self.power_label.setText("--%")
        self._update_power_banner()
        self.intensity_plot_widget.reset_history()
        self.roi_metrics_plot_widget.reset_history()
        self.metrics_loop.request_reset()
        self._load_camera_settings(camera)
        self._update_top_bar_fps_labels()

    @Slot(str)
    def _on_action_finished(self, action):
        if action == "snapshot":
            self.snapshot_button.stop_running_appearance()
        elif action == "background":
            self.take_bg_button.stop_running_appearance()
        elif action == "recording":
            self.record_button.widget.setText("Start Recording")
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
        if not simulate and value <= config.MAX_POWER_ALLOWED_PERCENT:
            self.set_banner_showing_state(False)
            return
        shown = f"{value:.1f}%" if value is not None else "(simulated)"
        self.set_banner_text(f"TOO MUCH POWER! {shown}")
        self.set_banner_showing_state(True)

    # ------------------------------------------------------------------ Qt events

    def get_image(self):
        return self.shared.display_rgb.get()

    def changeEvent(self, event):
        if event.type() == event.Type.WindowStateChange:
            self.settings.window_minimized = self.isMinimized()
        if event.type() in THEME_REFRESH_EVENT_TYPES:
            self._refresh_theme_styles()
        super().changeEvent(event)

    def moveEvent(self, event):
        super().moveEvent(event)
        if hasattr(self, "_layout_interaction_deadline"):
            self._mark_layout_interaction()  # keeps dragging the window smooth

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "_layout_interaction_deadline"):
            self._mark_layout_interaction()
            self._update_top_bar_fps_labels()
            self._sync_aux_panel_minimum_widths()

    def closeEvent(self, event):
        super().closeEvent(event)  # saves the GUI state and stops the loop threads
        self.acquisition.shutdown()
        self.fit_loop.shutdown()

    def _refresh_theme_styles(self):
        if hasattr(self, "intensity_pin_button"):
            self._update_intensity_pin_button_style(
                self.intensity_pin_button.isChecked()
            )
            self._update_intensity_track_max_button_style(
                self.intensity_track_max_button.isChecked()
            )
        if hasattr(self, "roi_metrics_plot_widget"):
            self.roi_metrics_plot_widget.refresh_button_styles()
        if hasattr(self, "_title_base_point_sizes"):
            self._update_top_bar_fps_labels()

    # ------------------------------------------------------------------ helpers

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

    def _scaled_font(self, label, scale):
        font = QFont(label.font())
        base = self._title_base_point_sizes.get(label, font.pointSizeF())
        font.setPointSizeF(max(6.0, base * scale))
        return font

    def _scaled_font_metrics(self, label, scale):
        return QFontMetrics(self._scaled_font(label, scale))

    def _title_bar_static_width(self):
        spacing = max(0, self.top_line_layout.spacing())
        margins = self.top_line_layout.contentsMargins()
        width = margins.left() + margins.right()
        static_widgets = [self.sidebar.toggle_button]
        visible_widgets = [widget for widget in static_widgets if widget is not None]
        for idx, widget in enumerate(visible_widgets):
            width += max(widget.sizeHint().width(), widget.minimumSizeHint().width())
            if idx > 0:
                width += spacing
        return width

    def _update_top_bar_fps_labels(self):
        title_options = []
        for candidate in (
            self._full_top_line_text,
            self._medium_top_line_text,
            self._compact_top_line_text,
            "",
        ):
            candidate_text = str(candidate or "")
            if candidate_text not in title_options:
                title_options.append(candidate_text)
        fps_value = str(self._fps_value_text or "--")
        fit_value = (
            None
            if self._fit_fps_value_text in ["", None]
            else str(self._fit_fps_value_text)
        )
        row_width = self.top_line_layout.geometry().width()
        if row_width <= 0 and hasattr(self, "right_side_container"):
            row_width = self.right_side_container.width()
        if row_width <= 0:
            row_width = self.width()
        dynamic_width_budget = max(0, row_width - self._title_bar_static_width())
        spacing = max(0, self.top_line_layout.spacing())

        if fit_value is None:
            options = [
                (f"FPS: {fps_value}", None),
                (fps_value, None),
                (None, None),
            ]
        else:
            options = [
                (f"FPS: {fps_value}", f"| Fit FPS: {fit_value}"),
                (f"FPS: {fps_value}", f"| Fit: {fit_value}"),
                (fps_value, f"| Fit: {fit_value}"),
                (fps_value, f"| {fit_value}"),
                (f"FPS: {fps_value}", None),
                (fps_value, None),
                (None, None),
            ]

        # Prefer the longest text; shrink the font a bit before switching to shorter text.
        title_candidates = [
            (text, scale)
            for text in title_options
            for scale in ((1.0, 0.85, 0.7) if text else (1.0,))
        ]
        chosen_title_text, chosen_scale = title_candidates[-1]
        chosen_fps_text, chosen_fit_text = options[-1]
        for title_text, scale in title_candidates:
            plain_title_text = strip_html(title_text)
            title_target_width = self._title_bar_label_width(
                self.top_line, plain_title_text, scale
            )
            if title_text and title_target_width > dynamic_width_budget:
                continue
            counter_budget = max(0, dynamic_width_budget - title_target_width)
            for fps_text, fit_text in options:
                needed_width = self._title_bar_label_width(self.fps_label, fps_text)
                if fps_text and fit_text:
                    needed_width += spacing
                needed_width += self._title_bar_label_width(
                    self.fit_fps_label, fit_text
                )
                if needed_width <= counter_budget:
                    chosen_title_text, chosen_scale = title_text, scale
                    chosen_fps_text, chosen_fit_text = fps_text, fit_text
                    break
            else:
                continue
            break

        title_font = self._scaled_font(self.top_line, chosen_scale)
        if self.top_line.font() != title_font:
            self.top_line.setFont(title_font)
        if self.top_line.text() != chosen_title_text:
            self.top_line.setText(chosen_title_text)

        if chosen_fps_text:
            if self.fps_label.text() != chosen_fps_text:
                self.fps_label.setText(chosen_fps_text)
            if self.fps_label.isHidden():
                self.fps_label.show()
        elif not self.fps_label.isHidden():
            self.fps_label.hide()

        if chosen_fit_text:
            if self.fit_fps_label.text() != chosen_fit_text:
                self.fit_fps_label.setText(chosen_fit_text)
            if self.fit_fps_label.isHidden():
                self.fit_fps_label.show()
        elif not self.fit_fps_label.isHidden():
            self.fit_fps_label.hide()

    def _sync_aux_panel_minimum_widths(self):
        splitter = getattr(self, "content_horizontal_splitter", None)
        if splitter is None or splitter.count() <= 0:
            return
        image_panel = splitter.widget(0)
        image_panel_min_width = 0
        if image_panel is not None:
            image_panel_min_width = max(
                0,
                int(image_panel.minimumWidth()),
                int(image_panel.minimumSizeHint().width()),
            )
        panels = (
            getattr(self, "roi_view_widget", None),
            getattr(self, "analysis_panels_container", None),
        )
        for panel in panels:
            if panel is not None:
                panel.setMinimumWidth(image_panel_min_width)
        if hasattr(self, "roi_view_image"):
            self.roi_view_image.setMinimumWidth(image_panel_min_width)

    def _update_intensity_pin_button_style(self, enabled):
        self.intensity_pin_button.setStyleSheet(
            toggle_button_stylesheet(self.intensity_pin_button, bool(enabled))
        )
        refresh_widget_style(self.intensity_pin_button)

    def _update_intensity_track_max_button_style(self, enabled):
        self.intensity_track_max_button.setStyleSheet(
            toggle_button_stylesheet(self.intensity_track_max_button, bool(enabled))
        )
        refresh_widget_style(self.intensity_track_max_button)

    def _on_intensity_pin_toggled(self, enabled):
        self._update_intensity_pin_button_style(bool(enabled))
        self.intensity_plot_widget.set_pin_lines_enabled(bool(enabled))

    def _on_intensity_track_max_toggled(self, enabled):
        self._update_intensity_track_max_button_style(bool(enabled))
        self.intensity_plot_widget.set_max_tracking_enabled(bool(enabled))

    def _mark_layout_interaction(self, *_args):
        self._layout_interaction_deadline = (
            time.perf_counter() + config.INTERACTION_HOLD_S
        )

    def _ui_interaction_active(self):
        return (
            self.image.roi.is_interacting()
            or self.image.x_marker.is_interacting()
            or (time.perf_counter() < self._layout_interaction_deadline)
        )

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
        self.image.setPixmap(
            QPixmap.fromImage(
                QImage(rgb.data, w, h, ch * w, QImage.Format.Format_RGB888)
            )
        )
        use_roi = self.use_roi_checkbox.get()
        roi = (
            self.image.current_roi()
            if use_roi
            else QRectF(0.0, 0.0, float(w), float(h))
        )
        self.settings.roi_rect = (
            int(roi.x()),
            int(roi.y()),
            int(roi.width()),
            int(roi.height()),
        )

        # side panels refresh less often while the user drags something
        if (
            interacting
            and now - self._last_interaction_aux_t
            < config.INTERACTIVE_SIDE_PANEL_REFRESH_S
        ):
            return
        self._last_interaction_aux_t = now
        if use_roi:
            self._update_roi_view(rgb)
        tab = self._visible_tab()
        if (
            tab is self.intensity_plot_container
            and now - self._last_profile_plot_t >= config.PROFILE_PLOT_REFRESH_S
        ):
            self._last_profile_plot_t = now
            self._update_profile_plot()
        elif (
            tab is self.roi_metrics_plot_widget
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
            if tab is self.stability_panel or self.stability_panel.run.running:
                self.stability_panel.refresh()

    def _to_percent(self, raw):
        scale = self.shared.power_scale.get()
        return scale.to_percent(raw, bool(self.shared.background_subtracted.get()))

    def _update_roi_view(self, rgb):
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
                colormap_limits(crop, ColormapMode.RELATIVE, None, False, None),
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
                *(parse_color_to_rgb(c) for c in config.FIT_ELLIPSE_COLORS),
                config.FIT_ELLIPSE_ALPHA,
                dash_period=config.FIT_ELLIPSE_DASH_PERIOD,
                dash_on=config.FIT_ELLIPSE_DASH_PERIOD / 2,
                thickness=1,
            )
        if self.show_x_checkbox.get():
            center = self.image.x_marker_center()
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
                    max(3.0, float(self.image.x_marker_half_size())),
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
        if frame is None:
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


# --- Private helpers ---

_MEDIAN_COLOR = "#ffffff"
_LOW_COLOR = "#7cf2c8"


def _read_dead_pixel_file() -> dict:
    try:
        return json.loads(config.DEAD_PIXELS_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


_SPLITTER_STYLE = "QSplitter::handle { background-color: #dddddd; } QSplitter::handle:horizontal { width: 1px; }"


def _bold_label(text, point_size):
    label = QLabel(text)
    label.setAlignment(Qt.AlignmentFlag.AlignCenter)
    font = QFont(label.font())
    font.setBold(True)
    font.setPointSize(point_size)
    label.setFont(font)
    label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
    return label


def _toggle_button(text, tooltip, width):
    button = QPushButton(text)
    button.setCheckable(True)
    button.setToolTip(tooltip)
    button.setFixedWidth(width)
    return button


def run() -> int:
    """Start the GUI (``main.py`` shows the splash screen first)."""
    app = QApplication.instance() or QApplication([])
    window = MainWindow()
    app.output_terminal = window.output_terminal
    window.show()
    return app.exec()
