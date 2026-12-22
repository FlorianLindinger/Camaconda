"""The main window: sidebar settings, live image, signal bar, and analysis tabs."""

import html
import logging
import re
import sys
import threading
import time
from collections.abc import Callable, Collection, Iterable
from dataclasses import replace
from functools import partial
from math import ceil, isfinite, prod
from pathlib import Path

import numpy as np
import pyapp_api
from cameras import Camera, Source, camera_types, list_sources
from cameras.file_source import FILE_PREFIX, FileCamera
from cameras.flir_pointgrey.camera import PointGreyCamera
from cameras.simulated import SIMULATED_KEY
from numpy.typing import ArrayLike
from PySide6.QtCore import (
    QEvent,
    QLocale,
    QObject,
    QPoint,
    QPointF,
    QRectF,
    QSignalBlocker,
    QSize,
    Qt,
    QTimer,
    QUrl,
    Slot,
)
from PySide6.QtGui import (
    QAction,
    QCloseEvent,
    QColor,
    QDesktopServices,
    QIcon,
    QImage,
    QKeySequence,
    QMoveEvent,
    QPainter,
    QPalette,
    QPen,
    QPixmap,
    QPolygonF,
    QResizeEvent,
)
from PySide6.QtWidgets import (
    QApplication,
    QBoxLayout,
    QDockWidget,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QSizePolicy,
    QSplitter,
    QStatusBar,
    QStyle,
    QSystemTrayIcon,
    QToolButton,
    QWidget,
)
from src import config
from src.analysis.processing import (
    COLORMAPS,
    ColormapMode,
    beam_contours,
    colormap_limits,
    gaussian_image,
    strip_html,
)
from src.core.acquisition import (
    AcquisitionLoop,
    BackgroundRequest,
    FitLoop,
    MetricsLoop,
    averaging_bytes,
)
from src.core.licenses import write_license_file
from src.core.log import PROBLEM
from src.core.packages import PackageInstaller, install_description
from src.core.power import set_windows_awake
from src.core.saving import (
    RecordingFormat,
    SnapshotFormat,
    camera_data_path,
    recording_memory_error,
    save_camera_limits,
    saved_path_html,
    unique_path,
)
from src.core.session import active_session, captures_folder
from src.core.state import AppSignals, Settings, SharedData, Status
from src.gui.alignment_panel import AlignmentPanel, Position
from src.gui.bottom_bar import (
    BAR_BUTTON_SETTINGS,
    BOTTOM_READOUTS,
    FIT_BOTTOM_VALUES,
    MODEL_FREE_SIZES,
    QUALITY_TITLE,
    BarPlacement,
    BottomReadoutLabel,
    Readout,
    fit_limit_help,
    readout_segments,
    readout_values,
)
from src.gui.camera_preferences import CameraPreferences
from src.gui.dead_pixel_preview import DeadPixelPreview
from src.gui.diff_panel import DiffPanel
from src.gui.docks import DockWorkspace
from src.gui.feedback import open_issue_page
from src.gui.file_naming import FILE_NAMING, output_target, placeholder_values
from src.gui.image_view import (
    THEME_REFRESH_EVENT_TYPES,
    ImageView,
    XMarkerItem,
    distance_text,
)
from src.gui.label_field import LabelField
from src.gui.panels import (
    HeightMapPanel,
    M2Panel,
    StabilityPanel,
)
from src.gui.plot_menus import PlotMenus
from src.gui.plots import (
    PLOT_HELP,
    SIZE_PLOT_LABELS,
    LazyPlotPanel,
    LivePlot,
    MaxOnExposure,
    MetricsTimePlots,
)
from src.gui.power_column import PowerColumn
from src.gui.profile_panel import ProfilePanel
from src.gui.readiness import Check, ReadinessDialog, readiness_checks
from src.gui.recent_settings import ImportantSettings, RecentSettings
from src.gui.roi_view import RoiView
from src.gui.saved_state import CamacondaStateStore, open_saved_profile
from src.gui.screenshot import annotate, screenshot_lines
from src.gui.sidebar.active_modes import ActiveModes
from src.gui.sidebar.advanced import REPORT_TEXT, SIMULATED_LABEL, AdvancedControls
from src.gui.sidebar.bottom_bar import BarControls
from src.gui.sidebar.camera import CameraControls
from src.gui.sidebar.dead_pixels import DeadPixelControls
from src.gui.sidebar.display import (
    POWER_BAR_FILLS,
    START_ZOOM_CHOICES,
    DisplayControls,
    RoiMode,
    StartZoom,
)
from src.gui.sidebar.fit import FitControls
from src.gui.sidebar.metrics import MetricsControls
from src.gui.sidebar.saving import SaveControls, SavePathSelector
from src.gui.widgets.buttons import Button
from src.gui.widgets.choices import Checkbox, Dropdown
from src.gui.widgets.image_window import ImageWindow
from src.gui.widgets.item_order import complete_order, edit_item_order
from src.gui.widgets.number_fields import FloatSelector, IntSelector
from src.gui.widgets.saved_profile import SavedProfile
from src.gui.widgets.sidebar import CollapsibleSection
from src.gui.widgets.terminal import message_color
from src.gui.widgets.threads import LoopThread
from src.gui.widgets.toolbar import ScrollingRow
from src.outputs import Overwrite

log = logging.getLogger(__name__)

FIT_METRIC_PLOTS = {"width", "fit_x", "fit_y", "fit_d_short", "fit_d_long", "fit_angle"}
#: object names of the settings in the sidebar's Important section until the user
#: chooses others (Advanced → Interface → Important settings); it leaves out those that
#: a bar shows
IMPORTANT_SETTINGS = (
    "camera_source",
    "pixel_size",
    "camera_exposure",
    "camera_gain",
    "take_background",
    "subtract_background",
    "camera_average_frames",
    "roi_mode",
    "show_fit_ellipse",
    "show_x",
    "show_circle",
    "colormap",
    "colormap_mode",
    "digital_gain",
)
#: sidebar sections of copied settings: on top until the user moves them
COPY_SECTIONS = ("Important", "Recently used")
#: the long measurements' sidebar section and tab
LONG_TERM_TITLE = "Long-term"
FULL_IMAGE_TITLE = "Full Image"
ZOOMED_IMAGE_TITLE = "Zoomed Image"  # the image tab's title while zoomed in
#: per source key, as the depth is needed before the camera is open and tells its serial
#: number; the keys of cameras that offer a choice contain it
BIT_DEPTH_STATE = "camera/bit_depths/{}"
IMAGE_VIEW_PREFERENCE = "image_view"  # per camera: ROI, markers and zoom
ALIGNMENT_PREFERENCE = "alignment"  # per camera: target for each image orientation
METRICS_LINES_PREFERENCE = "metrics_lines"  # per camera: max, min and pin lines
IMAGE_SETTINGS_PREFERENCE = "image_settings"  # per camera: orientation, color range
#: set once any camera has its own image settings; until then, the settings of older
#: versions, shared by all cameras, apply to a camera without its own
OWN_IMAGE_SETTINGS_STATE = "camera/own_image_settings"
START_ZOOM_PREFERENCE = "start_zoom"  # per camera: index in START_ZOOM_CHOICES
TAB_TOOLTIPS = {
    "full": "The live camera image with the overlays chosen under Image → Display",
    "metrics": "Beam power, size and position over time. Choose the plots in the "
    "sidebar under Metrics.",
    "roi": "The ROI enlarged (ROI mode only)",
    "profile": "Horizontal and vertical profiles: mean over the analyzed region",
    "profile_max": "Horizontal and vertical profiles: maximum over the analyzed region",
    "stability": "Long-term run: record the chosen quantities and summarize their "
    "spread and drift (settings: sidebar → Long-term)",
    "height_map": "The analyzed region as a 3D surface",
    "m2": "Beam quality M² from widths captured at several positions along the beam",
    "alignment": "Distance of the beam from a target position, for aligning optics. "
    "Full Screen makes it readable from afar.",
    "diff": "Difference between the live image and a saved reference image",
}
SHORTCUT_HELP = (
    """<b>Keyboard</b><br>
Ctrl+S: save snapshot<br>
Ctrl+R: start/stop recording<br>
Ctrl+B: take background<br>
Ctrl+P: reset the power bar's peak line<br>
Arrow keys: move the selected ROI, X, or circle (Shift: faster)<br>
Shift+Arrow keys: move the focused slider 10 steps<br>
Ctrl+Alt+click on the image: mark/unmark a dead pixel<br><br>
<b>Plots</b><br>
"""
    + PLOT_HELP.replace(" | ", "<br>")
    + """<br><br>
Right-click or double-click a plot for its settings. Use A to reset the axes of 2D plots.<br><br>
<b>3D</b><br>
Left drag rotates, right drag zooms. Front, Back, Left, Right, and Top set the view.<br><br>
<b>Panels</b><br>
Drag a tab out of its strip or drag a panel by its title bar to rearrange the layout.
Drag along the strip to reorder tabs. The minus button on a split panel returns it to the tab strip.
In Metrics, drag plot title bars to rearrange plots and dividers to resize them.<br><br>
<b>Problem or idea?</b> Advanced → Report a Problem or Request a Feature."""
)


class MainWindow(ImageWindow):
    state_store_type = CamacondaStateStore

    def __init__(
        self, open_profile: Callable[[], SavedProfile | None] = open_saved_profile
    ) -> None:
        locale = QLocale.c()
        locale.setNumberOptions(
            QLocale.NumberOption.OmitGroupSeparator
            | QLocale.NumberOption.RejectGroupSeparator
        )
        QLocale.setDefault(locale)
        self.settings = Settings(
            colormap=config.DEFAULT_COLORMAP,
            digital_gain=config.DEFAULT_VISUAL_GAIN,
            wait_for_controls=True,
        )
        self.shared = SharedData()
        self.signals = AppSignals()
        self.fit_loop = FitLoop(self.settings, self.shared)
        self.acquisition = AcquisitionLoop(
            self.settings, self.shared, self.signals, self.fit_loop.fit
        )
        self.metrics_loop = MetricsLoop(self.settings, self.shared)
        self.package_installer = PackageInstaller()
        self.package_installer.finished.connect(self._on_packages_installed)
        self._active_operations: set[str] = set()
        self._always_awake = False  # the user's choice, also without an operation
        self._awake_requested = False
        self._camera: Camera | None = None
        self._readiness_dialog: ReadinessDialog | None = None  # made when first opened
        self._camera_sources: dict[str, Source] = {}
        self._disconnected_source: str | None = None
        self._last_status = Status()
        self._last_frame_id: int | None = None  # the analyzed frame last repainted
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
        self._view_moving_until = 0.0  # time.perf_counter()
        self._last_interaction_display_t = 0.0
        self._last_interaction_aux_t = 0.0

        image_view = ImageView(QPixmap(640, 512))
        image_view.setObjectName("main_image_view")
        self.power_column = self._build_power_column()
        super().__init__(
            title=config.APP_NAME,
            default_width=1600,
            default_height=900,
            default_sidebar_width=260,
            sidebar_max_width=config.SIDEBAR_MAX_WIDTH_PX,
            open_profile=open_profile,
            add_output_terminal=True,
            image_widget=image_view,
            side_widget=self.power_column,
            side_widget_position="left",  # always next to the sidebar
        )
        self.setLocale(locale)
        self._bottom_order = complete_order(
            self.gui_state.string_list("bottom_bar/readout_order", ["fit_error"]),
            BOTTOM_READOUTS,
        )
        self._recent_cameras = self.gui_state.string_list("camera/recent_successes", [])
        self._recent_colormaps = [
            name
            for name in self.gui_state.string_list("display/recent_colormaps", [])
            if name in COLORMAPS
        ]
        self._colormap_history_timer = QTimer(self, singleShot=True)
        self._colormap_history_timer.setInterval(config.COLORMAP_HISTORY_DELAY_MS)
        self._colormap_history_timer.timeout.connect(self._commit_recent_colormap)
        self.image_view = image_view  # same widget as self.image, with its real type
        self.signals.status.connect(self._on_status)
        self.signals.averaging_over_budget.connect(self._reset_large_averages)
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
        self._metrics_fps_shown_t = 0.0
        self._metrics_draws = 0  # redraws since the shown rate was measured
        self._taskbar_progress: tuple[float | None, str] | None = None
        self._recording_for_run: int | None = None
        self._tray_notification: QSystemTrayIcon | None = None
        self._saturation_tint = False
        self._banner_clear_since: float | None = None  # warning cause gone since
        self._banner_timer = QTimer(self, singleShot=True)
        self._banner_timer.timeout.connect(self._update_warning_banner)
        self._start_zoom_checked: set[str] = set()  # cameras seen since the start
        self._camera_view_pending = False  # waiting for its first frame as well
        self._camera_turned = False  # it changed the rotation: first frames are older
        self._camera_image_shown = False  # else: a message like "No Camera Selected"
        self._start_zoom_pending = False  # waiting for a new camera's first frame
        self._paused_source = ""  # source to connect again after "Disconnect"
        # gold signal bar arrow: only a mark to remember a level, no effect
        self._reminder_level = _fraction_or_none(
            self.gui_state.value("power_bar/reminder_percent", 50.0)
        )
        self._auto_exposure_hold_until = 0.0
        self._warned_minimum_exposure = False
        self.sidebar.toggle_button.setToolTip("Show or hide the sidebar")
        self.mode_banner = self._build_mode_banner()
        self.start_zoom_banner = self._build_start_zoom_banner()
        self._build_sidebar()
        state_path = self.gui_state.path or config.DATA_DIR / "gui-state.json"
        self._build_docks(state_path.with_suffix(".diff.tiff"))
        self._build_shortcuts()
        self._build_status_bar()
        self._finish_build()
        self._update_connect_button()
        self._restore_camera_selection()

        self.threads = [
            LoopThread(self.acquisition.step),
            LoopThread(self.fit_loop.step),
            LoopThread(self.metrics_loop.step),
        ]
        self._last_profile_plot_t = {}
        self._last_height_map_t = 0.0
        for splitter in self.findChildren(QSplitter):
            splitter.splitterMoved.connect(self._mark_layout_interaction)
        # scrolling the settings: the side panels redraw less meanwhile, so the
        # scrolling stays smooth while busy plots (Metrics) are shown
        self.sidebar.verticalScrollBar().valueChanged.connect(
            self._mark_layout_interaction
        )
        # dragging a dock separator resizes docks without a splitter signal
        for dock in self.docks.values():
            dock.installEventFilter(self)
        self.sidebar.column.installEventFilter(self)  # bottom bar message on/off
        self.image_view.pixel_ctrl_clicked.connect(
            self.dead_pixel_controls.toggle_pixel
        )
        self.image_view.distance_measured.connect(self._on_distance_measured)
        # side panels redraw less often meanwhile, so the image follows the mouse
        self.image_view.view_moved.connect(self._on_view_moved)
        self.image_view.measure_mode_changed.connect(self._on_measure_mode_changed)
        self.image_view.context_menu_requested.connect(self.plot_menus.show_image_menu)
        self.power_bar.progress.level_moved.connect(self._on_power_arrow_moved)
        self._sync_all()

    # --- Building ---

    def _build_power_column(self) -> PowerColumn:
        column = PowerColumn(self._reset_peak_hold)
        self.power_bar = column.bar
        self.power_label = column.value_label
        column.bar.progress.level_changed.connect(self._on_power_level_dragged)
        column.setToolTip(
            "Brightest pixel. Double click or right click: reset the red peak line"
        )
        return column

    def _build_mode_banner(self) -> QLabel:
        """Narrow strip above the panels naming the display modes that are on."""
        banner = QLabel()
        banner.setObjectName("mode_banner")
        banner.setAlignment(Qt.AlignmentFlag.AlignCenter)
        banner.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        banner.setStyleSheet(
            "background: #7b2ff7; color: #ffffff; font-weight: 700; padding: 2px;"
        )
        banner.hide()
        # below the high signal warning banner, above the panels
        self.main_area_layout.insertWidget(1, banner)
        return banner

    def _build_start_zoom_banner(self) -> ScrollingRow:
        """Strip above the panels that asks about a camera that starts zoomed in."""
        banner = ScrollingRow()
        banner.setObjectName("start_zoom_banner")
        self._start_zoom_label = QLabel()
        self._start_zoom_label.setStyleSheet("color: #f5a524; font-weight: 700;")
        banner.addWidget(self._start_zoom_label)
        for text, tip, choice, zoom_out in (
            ("Zoom out", "Show the whole image now", None, True),
            ("Keep", "Stay zoomed in; ask again next time", None, False),
            (
                "Always zoom out",
                "Start this camera with the whole image from now on",
                StartZoom.ZOOM_OUT,
                True,
            ),
            (
                "Never warn again",
                "Keep the zoom of this camera without asking from now on",
                StartZoom.KEEP,
                False,
            ),
        ):
            if choice is not None:
                tip += " (change it under Display → Zoomed in at start)"
            answer = partial(self._answer_start_zoom, choice, zoom_out)
            banner.addWidget(Button(answer, text, tooltip=tip))
        banner.row.addStretch()
        banner.hide()
        self.main_area_layout.insertWidget(2, banner)
        return banner

    def _build_sidebar(self) -> None:
        """Make the sidebar controls, then its sections in the saved order."""
        self.camera_controls = CameraControls(self)
        self.display_controls = DisplayControls(self)
        self.fit_controls = FitControls(self)
        self.metrics_controls = MetricsControls(self)
        self.bar_controls = BarControls(self)
        self.dead_pixel_controls = DeadPixelControls(
            self.settings,
            self.shared,
            self.image_view,
            lambda: None if isinstance(self._camera, FileCamera) else self._camera,
            self._show_dead_pixel_preview,
        )
        self.save_controls = SaveControls(self)
        self._recent_labels = self.gui_state.string_list("capture/recent_labels", [])
        self.save_controls.label_field.set_recent(self._recent_labels)
        self.path_selectors: tuple[SavePathSelector, ...] = (
            self.save_controls.snapshot_path_selector,
            self.save_controls.screenshot_path_selector,
            self.save_controls.record_path_selector,
            self.metrics_controls.run_path_selector,
        )
        for selector in self.path_selectors:
            selector.values = self._placeholder_values
        save = self.save_controls
        for selector, naming in zip(
            self.path_selectors,
            (
                save.file_naming_dropdown,
                save.screenshot_naming_dropdown,
                save.record_naming_dropdown,
                self.metrics_controls.run_naming_dropdown,
            ),
            strict=True,
        ):
            selector.preview = partial(self._preview_target, selector, naming)
            naming.widget.currentTextChanged.connect(selector.show_target)
        save.snapshot_format_dropdown.widget.currentTextChanged.connect(
            save.snapshot_path_selector.show_target
        )
        save.record_format_dropdown.widget.currentTextChanged.connect(
            save.record_path_selector.show_target
        )
        self.advanced_controls = AdvancedControls(self)
        camera = self.camera_controls
        sections = [
            camera.section(),
            CollapsibleSection(
                "Image",
                self.display_controls.colors_section(),
                camera.background_section(),
                CollapsibleSection(
                    "Orientation", camera.rotation_radio, camera.mirror_checkbox
                ),
                camera.two_photon_checkbox,
                expanded=False,
            ),
            self.display_controls.display_section(),
            self.fit_controls.section(),
            self.metrics_controls.metrics_section(),
            self.metrics_controls.run_section(),
            self.save_controls.section(),
            self.bar_controls.section(),
            self.advanced_controls.section(),
        ]
        self.camera_preferences = CameraPreferences(self.gui_state)
        self.important_settings = ImportantSettings(
            self.gui_state, list(IMPORTANT_SETTINGS)
        )
        self.recent_settings = RecentSettings(
            self.gui_state,
            self.advanced_controls.recent_settings_count.get(),
            config.RECENT_SETTINGS_MAX,
        )
        # copies of the modes that change what the image shows, on top while on
        self.active_modes = ActiveModes(
            (
                self.camera_controls.two_photon_checkbox,
                self.display_controls.log_colors_checkbox,
            )
        )
        self.sidebar.add(
            self.active_modes.section,
            self.important_settings.section,
            self.recent_settings.section,
            *sections,
        )
        self._sidebar_sections = {
            section.title: section
            for section in (
                self.important_settings.section,
                self.recent_settings.section,
                *sections,
            )
        }
        self.sidebar.set_unsearched(self.recent_settings.section)  # only copies
        self._apply_sidebar_order(
            self.gui_state.string_list("sidebar/section_order", [])
        )

    def _apply_sidebar_order(self, saved: Iterable[str]) -> None:
        # Earlier profiles ordered the individual sections. The first member
        # encountered determines the position of its parent group.
        groups = {
            "Colors": "Image",
            "Measurement": "Fit",
            "Stability": LONG_TERM_TITLE,
            "Data Log": LONG_TERM_TITLE,
            "Save": "Capture",
        }
        order = dict.fromkeys(groups.get(name, name) for name in saved)
        missing = [name for name in COPY_SECTIONS if name not in order]
        self._sidebar_order = complete_order([*missing, *order], self._sidebar_sections)
        self.sidebar.set_section_order(
            [
                self.active_modes.section,  # always on top
                *(self._sidebar_sections[key] for key in self._sidebar_order),
            ]
        )

    def _edit_important_settings(self) -> None:
        """Choose and order the settings of the sidebar's Important section."""
        important = self.important_settings
        labels = important.labels()
        chosen = [name for name in important.names if name in labels]
        rest = sorted(set(labels) - set(chosen), key=labels.__getitem__)
        names = edit_item_order(
            self, "Important settings", labels, [*chosen, *rest], checked=chosen
        )
        if names is not None:
            important.set_names(names)

    def _edit_sidebar_order(self):
        labels = {name: name for name in self._sidebar_sections}
        order = edit_item_order(
            self, "Sidebar section order", labels, self._sidebar_order
        )
        if order is not None:
            self._apply_sidebar_order(order)
            if not self.gui_state.do_not_save_on_next_close:
                self.gui_state.setValue("sidebar/section_order", self._sidebar_order)

    def _build_docks(self, diff_cache: Path):
        self.roi_view_image = RoiView(self.settings, self.shared, self.image_view)
        self.diff_panel = DiffPanel(
            self.acquisition,
            diff_cache,
            self.save_controls.snapshot_seconds_selector.get,
            partial(self._set_operation_active, "diff_reference"),
        )

        self._visible_docks = set()
        self.profile_panels = {
            key: ProfilePanel(key, self._sync_fit_demand, self._sync_profile_averages)
            for key in ("profile", "profile_max")
        }

        self.roi_metrics_plot_widget = MetricsTimePlots(
            self.metrics_controls.metrics_seconds_selector,
            self._on_metrics_background_change,
        )
        self.stability_panel = StabilityPanel(self.metrics_loop)
        self.stability_panel.sample_every = self.metrics_controls.run_every_selector.get
        self.stability_panel.output_target = self._run_target
        self.stability_panel.activity_changed.connect(
            partial(self._set_operation_active, "stability")
        )
        # choices made during a run apply once it has finished
        self.stability_panel.activity_changed.connect(self._on_stability_activity)
        self.stability_panel.files_finished.connect(self._show_save_paths)
        self.m2_panel = M2Panel(self.settings, self.acquisition)
        self.height_map_panel = HeightMapPanel(self._sync_fit_demand)
        self.height_map_panel.install_requested.connect(
            lambda: self._install_packages(
                ("PyOpenGL",), "the 3D tab. Restart Camaconda afterwards."
            )
        )
        self.alignment_panel = AlignmentPanel(
            self.settings,
            self.shared,
            load_target=self._load_alignment_target,
            save_target=self._save_alignment_target,
            target_scope=lambda: (self._camera, self._orientation_key()),
            marker_position=lambda: self._marker_position(self.image_view.x_marker),
            on_source_change=self._sync_fit_demand,
        )
        self.plot_menus = PlotMenus(self)
        self.plot_menus.install()

        self.workspace = DockWorkspace()
        self.workspace.setObjectName("dock_workspace")
        # the saved layout is restored after the ROI mode and may show the ROI View
        self.workspace.layout_restored.connect(
            lambda: self._set_roi_mode(self.display_controls.roi_mode_radio.get())
        )
        image_parent = self.image_view.parentWidget()
        image_layout = image_parent.layout() if image_parent is not None else None
        assert image_layout is not None  # the image box made by ImageWindow
        image_layout.replaceWidget(self.image_view, self.workspace)
        image_layout.setContentsMargins(0, 0, 0, 0)
        for key, title, widget in (
            ("full", FULL_IMAGE_TITLE, self.image_view),
            ("metrics", "Metrics", self.roi_metrics_plot_widget),
            ("roi", "ROI View", self.roi_view_image),
            ("profile", "Profile Mean", self.profile_panels["profile"]),
            ("profile_max", "Profile Max", self.profile_panels["profile_max"]),
            ("stability", LONG_TERM_TITLE, self.stability_panel),
            ("height_map", "3D", self.height_map_panel),
            ("m2", "M²", self.m2_panel),
            ("diff", "Diff", self.diff_panel),
            ("alignment", "Alignment", self.alignment_panel),
        ):
            dock = self.workspace.add_panel(f"view_{key}", title, widget)
            dock.setTitleBarWidget(self._make_dock_title(dock))
            self.workspace.tab_tooltips[dock] = TAB_TOOLTIPS[key]
            self.docks[key] = dock
            dock.visibilityChanged.connect(partial(self._on_dock_visibility, key))
            if key != "full":
                self.workspace.tabifyDockWidget(self.docks["full"], dock)
        self.docks["full"].raise_()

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
            layout.addWidget(self.display_controls.roi_same_cmap_checkbox)
        return_button = QToolButton(title_bar)
        return_button.setObjectName("return_to_tabs")
        return_button.setIcon(
            self.style().standardIcon(QStyle.StandardPixmap.SP_TitleBarMinButton)
        )
        return_button.setToolTip("Back to tabs")
        return_button.setAccessibleName("Back to tabs")
        return_button.setAutoRaise(True)
        return_button.clicked.connect(
            lambda: self.workspace.return_to_tabs(dock, show=False)
        )
        return_button.hide()
        layout.addWidget(return_button)
        self.workspace.watch_dock(dock, return_button, title)
        return title_bar

    def _on_dock_visibility(self, key: str, visible: bool) -> None:
        if visible:
            self._visible_docks.add(key)
        else:
            self._visible_docks.discard(key)
        if key == "diff":
            self.diff_panel.set_active(visible)
        if key == "alignment":
            self.settings.alignment_shown = visible
        if key == "metrics":
            self._last_metrics_plot_draw_t = 0.0
            self._metrics_fps = None
            self._show_metrics_fps()
            self._on_metrics_visibility()
        if key in self.profile_panels:
            self._sync_profile_averages()
        if key == "height_map" and visible:
            # every dock is visible for a moment while the window is built: load
            # OpenGL (about 1 s) only if the 3D tab is still in front afterwards
            QTimer.singleShot(0, self, self._load_3d_view_if_shown)
        if visible and isinstance(self.docks[key].widget(), LazyPlotPanel):
            if self._ui_built and self.isVisible():
                self._build_plots_if_shown(key)
            else:  # as above: only for the tabs still in front afterwards
                QTimer.singleShot(0, self, partial(self._build_plots_if_shown, key))
        if key in _SCENE_DOCKS and visible:
            QTimer.singleShot(0, self._repaint_image)  # skipped while hidden
        QTimer.singleShot(0, self._sync_fit_demand)

    def _load_3d_view_if_shown(self) -> None:
        if "height_map" in self._visible_docks:
            self.height_map_panel.load_3d_view()

    def _build_plots_if_shown(self, key: str) -> None:
        panel = self.docks[key].widget()
        if key in self._visible_docks and isinstance(panel, LazyPlotPanel):
            panel.build_plots()

    def _sync_profile_averages(self, *_):
        self.settings.profile_averages = {
            key: panel.average_frames.get()
            for key, panel in self.profile_panels.items()
            if key in self._visible_docks and not self.settings.window_minimized
        }

    def _build_shortcuts(self):
        for text, shortcut, slot in (
            ("Save Snapshot", "Ctrl+S", self._on_snapshot_click),
            ("Start/Stop Recording", "Ctrl+R", self._on_record_click),
            ("Take Background", "Ctrl+B", self._on_take_background_click),
            ("Reset Power Peak Line", "Ctrl+P", self._reset_peak_hold),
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
        # coarse (the default): Windows has few precise timers and warns when they run out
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
        self.status_readouts.quality_clicked.connect(self._check_conditions)
        # (short text, details); None without a camera
        self._quality: tuple[str, str] | None = None
        self.health_timer = QTimer(self)
        self.health_timer.timeout.connect(self._refresh_health)
        self.health_timer.start(250)
        self._quality_timer = QTimer(self)
        self._quality_timer.timeout.connect(self._refresh_quality)
        self._quality_timer.start(round(1000 * config.QUALITY_UPDATE_PERIOD_S))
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
        self.status_label_field = LabelField(
            self._on_label_change, self._on_snapshot_click
        )
        self.status_label_field.set_recent(self._recent_labels)
        self.status_snapshot_button = Button(
            self._on_snapshot_click, "", tooltip="Save snapshot (Ctrl+S)"
        )
        self.status_screenshot_button = Button(
            self._on_screenshot_click,
            "Screen",
            tooltip="Save annotated screenshot",
        )
        self.status_screenshot_button.widget.setAccessibleName(
            "Save annotated screenshot"
        )
        self.status_bg_checkbox = Checkbox(
            self._on_subtract_background_change, restore_closed_state=False
        )
        # the symbol goes to the right of the text
        self.status_bg_button.widget.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.status_bg_button.widget.setAccessibleName("Take background")
        self._set_snapshot_icons()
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
            label="Exp.", label_pos="left", restore_closed_state=False, compact=True,
            significant_digits=3,
        )  # fmt: skip
        self.status_exposure_selector.add_slider(inline=True)
        self.status_exposure_selector.add_step_buttons()
        self.status_exposure_selector.trigger_function = (
            self.camera_controls.exposure_selector.set_and_trigger
        )
        self.status_conditions_button = Button(
            self._check_conditions,
            "Check",
            tooltip="Check conditions: list what could spoil a measurement now",
        )
        self.status_measure_button = Button(
            self._toggle_measure, "Measure", tooltip="Measure a distance: click two "
            "points in the image (M). Esc or right click ends it."
        )  # fmt: skip
        self.status_record_button = Button(
            self._on_record_click, "", tooltip="Start or stop recording (Ctrl+R)"
        )
        self.status_record_button.widget.setAccessibleName("Record")
        self._record_icons = (
            _record_icon(self.palette().buttonText().color()),
            _stop_icon(),
        )
        self.status_record_button.widget.setIcon(self._record_icons[0])
        self.status_captures_button = Button(
            self._open_captures_folder, "", tooltip="Open the captures folder"
        )
        self.status_captures_button.widget.setAccessibleName("Open captures folder")
        self.status_captures_button.widget.setIcon(
            _folder_icon(self.palette().buttonText().color())
        )
        self.status_report_button = Button(
            self._report_problem, "⚑", tooltip=REPORT_TEXT.removesuffix("…")
        )
        self.status_report_button.widget.setAccessibleName("Report a problem")
        self.status_average_selector = IntSelector(
            self.camera_controls.camera_avg_selector.set_and_trigger,
            label="Avg.", start_value=1, min_int=1, max_int=1000,
            restore_closed_state=False,
        )  # fmt: skip
        self.status_average_selector.setToolTip(
            "Average frames: moving average for the image, measurements and saves"
        )
        self.status_auto_exposure_checkbox = Checkbox(
            self.camera_controls.auto_exposure_checkbox.set_and_trigger,
            "Auto exp.",
            restore_closed_state=False,
        )
        self.status_auto_exposure_checkbox.setToolTip(
            self.camera_controls.auto_exposure_checkbox.toolTip()
        )
        self.status_digital_gain_selector = self._make_digital_gain_selector(
            inline=True
        )
        self.status_zoom_controls = QWidget()
        zoom_layout = QHBoxLayout(self.status_zoom_controls)
        zoom_layout.setContentsMargins(0, 0, 0, 0)
        zoom_layout.setSpacing(2)
        self._zoom_buttons: list[Button] = []
        for text, factor, name in (("+", 1.25, "Zoom in"), ("−", 1 / 1.25, "Zoom out")):
            button = Button(
                partial(self._zoom_region, factor),
                text,
                tooltip=f"{name}: the ROI in ROI mode, the view in Zoomed mode",
            )
            button.widget.setAccessibleName(name)
            zoom_layout.addWidget(button)
            self._zoom_buttons.append(button)
        # widths and icons grow with the font size chosen for their bar
        self._bar_base_point_size = max(1, status_bar.font().pointSize())
        self.status_controls = {
            "help": self.status_help_button,
            "report": self.status_report_button,
            "averaging": self.status_average_selector,
            "auto_exposure": self.status_auto_exposure_checkbox,
            "background": self.status_bg_button,
            "subtract": self.status_bg_checkbox,
            "label": self.status_label_field,
            "snapshot": self.status_snapshot_button,
            "screenshot": self.status_screenshot_button,
            "record": self.status_record_button,
            "captures": self.status_captures_button,
            "exposure": self.status_exposure_selector,
            "visual_gain": self.status_digital_gain_selector,
            "conditions": self.status_conditions_button,
            "measure": self.status_measure_button,
            "zoom": self.status_zoom_controls,
        }
        for control in self.status_controls.values():
            status_bar.addWidget(control)
        status_bar.addWidget(self.status_readouts, 1)
        for label in (
            self.status_activity,
            self.status_message,
        ):
            status_bar.addPermanentWidget(label)
        self._build_top_bar()
        # which bar holds each control and the messages now (an "Off" item stays put)
        self._control_bar = dict.fromkeys(self.status_controls, BarPlacement.BOTTOM)
        self._message_bar = BarPlacement.BOTTOM
        self._scale_bottom_controls()
        if self.output_terminal is not None:
            self.output_terminal.message_changed.connect(self._on_message_changed)

    def _build_top_bar(self) -> None:
        """Bar above the panels with the items placed "Top"; hidden while empty."""
        self.top_bar = QStatusBar()
        self.top_bar.setObjectName("top_bar")
        self.top_bar.setSizeGripEnabled(False)
        self.top_bar.setStyleSheet(self.statusBar().styleSheet())
        self.top_readouts = BottomReadoutLabel()
        self.top_readouts.setTextFormat(Qt.TextFormat.PlainText)
        self.top_readouts.setMinimumWidth(1)
        self.top_readouts.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred
        )
        self.top_readouts.hide()
        self.top_readouts.quality_clicked.connect(self._check_conditions)
        self.top_bar.addWidget(self.top_readouts, 1)
        self.top_bar.hide()
        # full width: above the sidebar and the main area (with its banners)
        index = self.frame_layout.indexOf(self.sidebar_main_splitter)
        self.frame_layout.insertWidget(index, self.top_bar)
        self._bars = {
            BarPlacement.TOP: self.top_bar,
            BarPlacement.BOTTOM: self.statusBar(),
        }
        self._bar_readouts = {
            BarPlacement.TOP: self.top_readouts,
            BarPlacement.BOTTOM: self.status_readouts,
        }
        self._bar_scale = dict.fromkeys(self._bars, 1.0)

    def _update_bottom_controls(self) -> set[str]:
        """Keys of the bar controls to show (in either bar); fits button widths."""
        recording = self.acquisition.recorder.is_recording
        self.status_record_button.widget.setIcon(self._record_icons[recording])
        self.status_record_button.widget.setToolTip(
            "Stop recording (Ctrl+R)" if recording else "Start recording (Ctrl+R)"
        )
        # the bar copies follow their sidebar settings
        camera = self.camera_controls
        average, auto = self.status_average_selector, self.status_auto_exposure_checkbox
        average.setEnabled(camera.camera_avg_selector.isEnabled())
        if average.get() != camera.camera_avg_selector.get():
            average.set(camera.camera_avg_selector.get())
        auto.setEnabled(camera.auto_exposure_checkbox.isEnabled())
        if auto.get() != camera.auto_exposure_checkbox.get():
            auto.set(camera.auto_exposure_checkbox.get())
        selected = set()
        for key, control in self.status_controls.items():
            place = self.bar_controls.button_places[key].get()
            enabled = place != BarPlacement.OFF
            if key == "exposure":
                enabled = enabled and self.camera_controls.exposure_selector.isEnabled()
            elif key == "report":
                enabled = enabled and self.advanced_controls.report_button.isEnabled()
            elif key == "zoom":  # nothing to zoom while the whole image is shown
                enabled = (
                    enabled
                    and self.display_controls.roi_mode_radio.get() != RoiMode.FULL
                )
            if enabled:
                selected.add(key)
            if isinstance(control, Button):
                button = control.widget
                scale = self._bar_scale[self._control_bar[key]]
                content = button.fontMetrics().horizontalAdvance(button.text())
                if button.text() and not button.icon().isNull():
                    content += button.iconSize().width() + round(4 * scale)
                width = max(round(27 * scale), content + round(14 * scale))
                if button.width() != width or button.minimumWidth() != width:
                    button.setFixedWidth(width)
        return selected

    def _set_snapshot_icons(self) -> None:
        icon = _snapshot_icon(self.palette().buttonText().color())
        self.status_snapshot_button.widget.setIcon(icon)
        self.status_bg_button.widget.setIcon(icon)

    def _scale_bottom_controls(self) -> None:
        """Size the fixed-width bar controls for the font size of their bar."""

        def scale(key: str) -> float:
            return self._bar_scale[self._control_bar[key]]

        self.status_exposure_selector.setFixedWidth(round(260 * scale("exposure")))
        self.status_digital_gain_selector.setFixedWidth(
            round(206 * scale("visual_gain"))
        )
        for button in self._zoom_buttons:
            button.widget.setFixedWidth(round(27 * scale("zoom")))
        self.status_average_selector.setFixedWidth(round(90 * scale("averaging")))
        # shrinks in a narrow window
        self.status_label_field.setMinimumWidth(round(100 * scale("label")))
        self.status_label_field.setMaximumWidth(round(420 * scale("label")))
        for key, button in (
            ("background", self.status_bg_button),
            ("snapshot", self.status_snapshot_button),
            ("record", self.status_record_button),
            ("captures", self.status_captures_button),
        ):
            icon_size = round(16 * scale(key))
            button.widget.setIconSize(QSize(icon_size, icon_size))

    def _on_message_changed(self, message: str) -> None:
        if message.startswith(("Connected to ", "Disconnected from ", "Traceback (")):
            return
        self.status_message.setText(
            message if len(message) <= 24 else message[:21] + "..."
        )
        self.status_message.setToolTip(message)
        color = message_color(message)
        self.status_message.setStyleSheet(f"color: {color};" if color else "")
        self._refresh_bottom_bar()

    def _sync_all(self):
        self._set_roi_mode(self.display_controls.roi_mode_radio.get())
        self._on_stability_quantities()
        self._toggle_x_marker(self.display_controls.show_x_checkbox.get())
        self.image_view.set_edge_numbers(
            self.display_controls.edge_numbers_checkbox.get()
        )
        self.fit_controls.sync_width_controls()
        self._on_metrics_history_change(
            self.metrics_controls.metrics_seconds_selector.get()
        )
        self._toggle_ruler(self.display_controls.ruler_checkbox.get())
        self._set_grid_lines(self.display_controls.grid_lines_selector.get())
        self._on_colormap_change(self.display_controls.colormap_dropdown.get())
        self._on_colormap_mode_change(self.display_controls.cmap_radio.get())
        self._on_metrics_visibility()
        self.dead_pixel_controls.update_label()
        self._sync_required_fit_error_plot()
        self._on_bottom_settings_change()

    # --- Small handlers ---

    def _source_entries(self):
        sources = list_sources(
            all_installs=self.advanced_controls.offer_package_installs.get(),
            include_alternate_backends=self.advanced_controls.show_aravis_cameras.get(),
        )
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
            if not (
                self.advanced_controls.hide_integrated_camera.get()
                and source.integrated
            )
        ]
        selected = self.settings.source
        if selected.startswith(FILE_PREFIX):
            entries.insert(
                0, (selected, "Offline — " + Path(selected[len(FILE_PREFIX) :]).name)
            )
        if self.advanced_controls.simulated_beam_checkbox.get():
            entries.insert(0, (SIMULATED_KEY, SIMULATED_LABEL))
        return entries

    def _restore_camera_selection(self):
        selection = self.gui_state.value("camera/source_selection")
        saved: dict[object, object] = selection if isinstance(selection, dict) else {}
        self._last_camera_source = str(saved.get("last_camera", ""))
        active = str(saved.get("active", ""))
        if active.startswith(FILE_PREFIX) or (
            active.startswith("boson:")
            and not self.gui_state.value(f"camera/pairings/{active}", False, type=bool)
        ):
            active = ""
        self._apply_camera_selection(active)

    def _toggle_simulated_beam(self, state: bool) -> None:
        self._on_source_selected(SIMULATED_KEY if state else self._last_camera_source)

    def _apply_camera_selection(self, key: str) -> None:
        debug_enabled = key == SIMULATED_KEY
        debug_changed = (
            self.advanced_controls.simulated_beam_checkbox.get() != debug_enabled
        )
        self.advanced_controls.simulated_beam_checkbox.set(debug_enabled)
        if (
            self.camera_controls.source_dropdown.get() != key
            or debug_changed
            or self.settings.source != key
        ):
            self.camera_controls.source_dropdown.set(key)
            if key.startswith(FILE_PREFIX):
                combo = self.camera_controls.source_dropdown.widget
                combo.setItemText(
                    combo.currentIndex(),
                    "Offline — " + Path(key[len(FILE_PREFIX) :]).name,
                )
            self.camera_controls.source_dropdown.forget_last_trigger()
        if self.settings.source != key:
            if self._ui_built and self.stability_panel.run.running:
                log.log(PROBLEM, "Long-term run stopped because the camera changed")
                self.stability_panel.stop()
            self.settings.exposure = self.settings.gain = None
            bits = self.gui_state.value(
                BIT_DEPTH_STATE.format(key), Settings.bit_depth, type=int
            )
            assert isinstance(bits, int)  # by its type argument
            self.settings.bit_depth = bits  # before the source: used to connect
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
            self.display_controls.colormap_dropdown.widget.view().isVisible()
            and name in COLORMAPS
            and name != self.settings.colormap
        ):
            self.settings.colormap = name
            self._colormap_preview_changed = True
            self._colormap_history_timer.stop()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if not self._ui_built:  # the watched widgets may not exist yet
            return super().eventFilter(watched, event)
        if watched is self.sidebar.column and event.type() in (
            QEvent.Type.Show,
            QEvent.Type.Hide,
        ):
            QTimer.singleShot(0, self._refresh_bottom_bar)
            return False
        if event.type() == QEvent.Type.Resize and isinstance(watched, QDockWidget):
            self._mark_layout_interaction()  # draw less while panels are resized
            return False
        dropdown = self.display_controls.colormap_dropdown
        if (
            watched is self.display_controls.colormap_popup_view
            and event.type() == QEvent.Type.Hide
        ):
            QTimer.singleShot(0, lambda: self._finish_colormap_preview(dropdown.get()))
        return super().eventFilter(watched, event)

    def _finish_colormap_preview(self, selected: str) -> None:
        self._on_colormap_change(selected)
        if self._colormap_preview_changed:
            self._colormap_preview_changed = False
            self._colormap_history_timer.start()

    def _colormap_entries(self):
        return list(
            dict.fromkeys(
                (config.DEFAULT_COLORMAP, *self._recent_colormaps, *COLORMAPS)
            )
        )

    def _commit_recent_colormap(self):
        name = self._committed_colormap
        if name in (None, config.DEFAULT_COLORMAP):
            return
        self._recent_colormaps = list(dict.fromkeys((name, *self._recent_colormaps)))
        if not self.gui_state.do_not_save_on_next_close:
            self.gui_state.setValue("display/recent_colormaps", self._recent_colormaps)
            self.gui_state.sync()

    def _finish_build(self) -> None:
        """Bring the widgets up to date with what was set while they were built."""
        self._ui_built = True
        content = self.sidebar.widget()
        assert content is not None  # the sidebar's settings column
        self.recent_settings.watch(content)
        self.important_settings.watch(content)
        self._hide_bar_settings_in_important()
        self.stability_panel.set_quantities(self.settings.stability_quantities)
        self.roi_metrics_plot_widget.set_history_window(self.settings.metrics_history_s)
        for key, checkbox in self.metrics_controls.metric_checkboxes.items():
            self._set_metric_visible(key, checkbox.get())
        self._toggle_ruler(self.display_controls.ruler_checkbox.get())
        self.fit_controls.sync_width_controls()
        self._on_bottom_settings_change()
        self._sync_display_modes()

    def _sync_fit_demand(self, *_signal_args: object) -> None:
        if not self._ui_built:
            return
        settings = self.settings
        visible = set() if settings.window_minimized else self._visible_docks
        settings.image_shown = bool(visible.intersection((*_SCENE_DOCKS, "roi")))
        image_overlay = bool(visible.intersection(("full", "roi"))) and (
            settings.show_fit
            or settings.show_fit_minor
            or settings.show_fit_major
            or settings.show_fit_center
            or settings.crosshair_fit
        )
        profile_overlay = any(
            key in visible and panel.show_fit.get()
            for key, panel in self.profile_panels.items()
        )
        fit_plot = settings.metrics_history_active and any(
            self.metrics_controls.metric_checkboxes[key].get()
            for key in (*FIT_METRIC_PLOTS, "fit_error")
        )
        fit_readout = not settings.window_minimized and (
            self._bottom_requires_fit_error()
            or self.bar_controls.readout_places["fit_error"].get() != BarPlacement.OFF
        )
        demand = (
            image_overlay
            or ("height_map" in visible and self.height_map_panel.show_fit.get())
            or profile_overlay
            or fit_plot
            or fit_readout
            or ("alignment" in visible and self.alignment_panel.uses_fit)
            or (
                "stability" in self._active_operations
                and any(key.startswith("fit_") for key in settings.stability_quantities)
            )
        )
        if settings.fit_enabled != demand:
            settings.fit_enabled = demand
            self._invalidate_fit()

    def _invalidate_fit(self):
        self.shared.invalidate_fit()
        self._last_status = replace(
            self._last_status, fit_summary=None, fit_limits=(), fit_fps=None
        )
        self._refresh_bottom_bar()

    def _set_roi_mode(self, mode: int | None) -> None:
        mode = RoiMode(mode if mode is not None else RoiMode.ROI)
        use_roi = mode != RoiMode.FULL
        if self.settings.use_roi != use_roi:
            self.settings.use_roi = use_roi
            if self._ui_built:
                self._invalidate_fit()
        view = self.image_view
        if (mode == RoiMode.ZOOMED) != view.zoom_enabled:
            view.set_zoom_enabled(mode == RoiMode.ZOOMED, view.current_roi())
        view.set_roi_visible(
            mode == RoiMode.ROI and self.display_controls.show_roi_checkbox.get()
        )
        self.display_controls.show_roi_checkbox.setEnabled(mode == RoiMode.ROI)
        self.display_controls.roi_same_cmap_checkbox.setEnabled(mode != RoiMode.FULL)
        self._sync_image_title()
        roi_dock = self.docks.get("roi")
        if roi_dock is not None:
            if mode == RoiMode.ROI:
                if roi_dock in self.workspace.mode_hidden:
                    self.workspace.mode_hidden.discard(roi_dock)
                    roi_dock.show()
            else:
                self.workspace.mode_hidden.add(roi_dock)
                roi_dock.hide()
            if all(dock.isHidden() for dock in self.docks.values()):
                self.docks["full"].show()
        if self._ui_built:
            self._refresh_bottom_bar()  # the zoom buttons depend on the mode

    def _zoomed_in(self) -> bool:
        """Whether the Zoomed mode shows only a part of the image."""
        return self.image_view.zoomed_in

    def _sync_image_title(self) -> None:
        dock = self.docks.get("full")
        title = ZOOMED_IMAGE_TITLE if self._zoomed_in() else FULL_IMAGE_TITLE
        if dock is not None and dock.windowTitle() != title:
            dock.setWindowTitle(title)

    def _check_start_zoom(self) -> None:
        """Once per new camera: warn about or undo a zoom its first image starts with."""
        if not self._zoomed_in():
            self.start_zoom_banner.hide()
        camera = self._camera
        if (
            not self._start_zoom_pending
            or self._camera_view_pending
            or camera is None
            or self._last_status.max_percent is None  # no frame of this camera yet
        ):
            return
        self._start_zoom_pending = False
        if not self._zoomed_in():
            return
        choice = self._start_zoom_choice(camera)
        if choice == StartZoom.ZOOM_OUT:
            self.image_view.reset_zoom()
            self._sync_image_title()
        elif choice == StartZoom.ASK:
            shown = 100 * self.image_view.visible_fraction()
            self._start_zoom_label.setText(
                f"Zoomed in: only {shown:.0f} % of the camera image is shown and analyzed."
            )
            self.start_zoom_banner.show()

    def _start_zoom_choice(self, camera: Camera) -> StartZoom:
        value = self.camera_preferences.get(camera, START_ZOOM_PREFERENCE, 0.0)
        try:
            return StartZoom(int(value or 0))
        except ValueError:
            return StartZoom.ASK

    def _set_start_zoom_choice(self, choice: int) -> None:
        if self._camera is not None:
            self.camera_preferences.set(self._camera, START_ZOOM_PREFERENCE, choice)

    def _answer_start_zoom(self, choice: StartZoom | None, zoom_out: bool) -> None:
        self.start_zoom_banner.hide()
        if zoom_out:
            self.image_view.reset_zoom()
            self._sync_image_title()
        if choice is not None:
            self._set_start_zoom_choice(choice)
            self.display_controls.start_zoom_dropdown.set(START_ZOOM_CHOICES[choice])

    def _zoom_region(self, factor: float) -> None:
        """Zoom in (``factor`` > 1) or out: the ROI in ROI mode, the view in Zoomed."""
        view = self.image_view
        mode = RoiMode(self.display_controls.roi_mode_radio.get())
        if mode == RoiMode.ZOOMED:
            view.zoom_by(factor)
        elif mode == RoiMode.ROI:
            bounds = view.img_item.sceneBoundingRect()
            roi = view.current_roi()
            center = roi.center()
            width = min(max(2.0, round(roi.width() / factor)), bounds.width())
            height = min(max(2.0, round(roi.height() / factor)), bounds.height())
            x = min(
                max(bounds.left(), round(center.x() - width / 2)),
                bounds.right() - width,
            )
            y = min(
                max(bounds.top(), round(center.y() - height / 2)),
                bounds.bottom() - height,
            )
            view.set_roi_rect((x, y, width, height))
            view.viewport().update()

    def _on_stability_activity(self, active: bool) -> None:
        recorder = self.acquisition.recorder
        if active and self.metrics_controls.run_record_checkbox.get():
            if recorder.is_recording:
                log.log(PROBLEM, "Already recording: the run adds no video")
            elif self._toggle_recording(self.stability_panel.run.duration_s):
                self._recording_for_run = recorder.recording_id
        elif not active:
            if (
                self._recording_for_run == recorder.recording_id
                and recorder.is_recording
            ):
                self._toggle_recording()
            self._recording_for_run = None
            # a finished run takes the quantities chosen meanwhile
            self._on_stability_quantities()
        self._update_activity()

    def _on_stability_quantities(self) -> None:
        controls = self.metrics_controls
        for key, checkbox in controls.run_plot_checkboxes.items():
            checkbox.setEnabled(controls.record_checkboxes[key].get())
        if self._ui_built:
            self.stability_panel.set_plotted(
                [k for k, box in controls.run_plot_checkboxes.items() if box.get()]
            )
            if self.stability_panel.run.running:
                return  # a running measurement keeps recording its quantities
        chosen = frozenset(
            key
            for key, checkbox in controls.record_checkboxes.items()
            if checkbox.get()
        )
        self.settings.stability_quantities = chosen
        if self._ui_built:
            self.stability_panel.set_quantities(chosen)

    def _on_normalize_d80(self, enabled: bool) -> None:
        self.roi_metrics_plot_widget.set_d80_normalized(enabled)
        self._refresh_bottom_bar()

    def _on_metrics_max_choice(self, choice: int | None) -> None:
        self.roi_metrics_plot_widget.max_on_exposure = MaxOnExposure(choice or 0)

    def _on_metrics_average_line(self, *_: object) -> None:
        controls = self.metrics_controls
        shown = controls.average_line_checkbox.get()
        self.roi_metrics_plot_widget.set_average_window(
            controls.average_line_selector.get() if shown else 0.0
        )

    def _on_metrics_history_change(self, seconds: float) -> None:
        self.settings.metrics_history_s = float(seconds)
        if self._ui_built:
            self.roi_metrics_plot_widget.set_history_window(seconds)

    def _show_metrics_fps(self, *, drawn: bool = False) -> None:
        """The Metrics redraw rate in its tab and next to its limit in the sidebar.

        ``drawn``: count a redraw; the rate shown is the mean since the last update,
        at the bars' update rate. Without it the rate is unknown again (a reset).
        """
        now = time.monotonic()
        if not drawn:
            self._metrics_draws = 0
            self._metrics_fps_shown_t = now
        else:
            self._metrics_draws += 1
            elapsed = now - self._metrics_fps_shown_t
            if elapsed < 1 / self.bar_controls.rate.get():
                return  # each update repaints its widgets
            self._metrics_fps = self._metrics_draws / elapsed
            self._metrics_draws = 0
            self._metrics_fps_shown_t = now
        if self._ui_built:
            self.roi_metrics_plot_widget.show_redraw_rate(self._metrics_fps)
            self.metrics_controls.show_redraw_rate(self._metrics_fps)

    def _on_metrics_background_change(self, active: bool) -> None:
        was_collecting = self.settings.metrics_history_active
        self.settings.metrics_in_background = active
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
        if key in SIZE_PLOT_LABELS or key == "d4s_angle":
            selected = self.settings.size_plots
            self.settings.size_plots = selected | {key} if visible else selected - {key}

    def _processing_notes(self) -> str:
        """How the Metrics values are made, for the hover text of the plot titles."""
        settings = self.settings
        if self.display_controls.roi_mode_radio.get() == RoiMode.ROI:
            region = "the red ROI rectangle"
        else:
            region = "the visible part" if self._zoomed_in() else "the full image"
        notes = [f"Analyzed region: {region}."]
        if settings.two_photon_correction:
            notes.append("Two-photon correction (square root) is on.")
        if settings.camera_average_frames > 1:
            notes.append(f"Camera frames averaged: {settings.camera_average_frames}.")
        if settings.metrics_average_frames > 1:
            notes.append(
                "Further averaging of power, peak position, D4σ and D80: "
                f"{settings.metrics_average_frames} frames."
            )
        return "\n".join(notes)

    def _sync_required_fit_error_plot(self):
        # only when chosen: fit plots no longer pull the fit error plot in
        checkbox = self.metrics_controls.metric_checkboxes["fit_error"]
        self.roi_metrics_plot_widget.set_metric_visible("fit_error", checkbox.get())

    def _show_dead_pixel_preview(self) -> None:
        camera = self._camera
        raw = self.acquisition.last_raw
        if camera is None or isinstance(camera, FileCamera) or raw is None:
            log.log(PROBLEM, "Connect a camera first")
            return
        if not camera.dead_pixels:
            log.log(PROBLEM, "No dead pixels marked: nothing to correct")
            return
        DeadPixelPreview(
            raw,
            self.acquisition.correct_dead_pixels(raw, force=True),
            tuple(camera.dead_pixels),
            self.settings.rotation_deg,
            self.settings.mirror,
            self.settings.colormap,
            self,
        ).show()

    def _reset_peak_hold(self):
        self.acquisition.reset_peak_hold()

    def _show_shortcuts(self):
        QMessageBox.information(self, "Shortcuts and Mouse", SHORTCUT_HELP)

    def _report_problem(self) -> None:
        """New GitHub issue in the browser, with the versions and camera type."""
        camera = self._camera
        if not open_issue_page(
            camera.type_name if camera is not None else None,
            camera.description if camera is not None else None,
        ):
            log.log(PROBLEM, "PyApp could not open the feedback form.")

    def _readiness(self) -> list[Check]:
        return readiness_checks(
            self.acquisition.quality_flags(),
            self.acquisition.camera.camera,
            self.settings,
            self.shared.beam_sizes.get() or {},
            self.acquisition.background_status(),
        )

    def _check_conditions(self) -> None:
        """Open the list of what could spoil a measurement."""
        if self._readiness_dialog is None:
            self._readiness_dialog = ReadinessDialog(
                self,
                self._readiness,
                {
                    "background": ("Take Background", self._retake_background),
                    "pixel_size": (
                        "Show Setting",
                        partial(self._find_setting, "pixel size"),
                    ),
                },
            )
        self._readiness_dialog.show()
        self._readiness_dialog.raise_()

    def _retake_background(self) -> None:
        """Take a background and subtract it once it is saved."""
        if self._start_background_capture():
            self._enable_after_background = True

    def _find_setting(self, text: str) -> None:
        self.sidebar.set_expanded_state(True)
        self.sidebar.search.setText(text)

    def _refresh_health(self) -> None:
        self._update_activity()
        self._sync_image_title()
        self._check_start_zoom()

    def _refresh_quality(self) -> None:
        issues = self.acquisition.quality_flags()
        reasons = [reason for found in issues.values() for reason in found]
        details = f"{QUALITY_TITLE} (click for all checks)\n" + "\n".join(
            f"{method} · {reason}"
            for method, found in issues.items()
            for reason in found
        )
        limits = self._last_status.fit_limits
        if limits and self.settings.fit_enabled:
            details += "\n" + "\n".join(fit_limit_help(reason) for reason in limits)
        # the bar names the first problem briefly, the hover text explains them all
        text = reasons[0].split(" — ")[0] if reasons else ""
        if len(reasons) > 1:
            text += f" (+{len(reasons) - 1})"
        connected = self.acquisition.camera.connected
        quality = (text, details) if connected and reasons else None
        if quality != self._quality:
            self._quality = quality
            if self.bar_controls.readout_places["quality"].get() != BarPlacement.OFF:
                self._refresh_bottom_bar()

    def _update_activity(self):
        parts = []
        if self.acquisition.recorder.is_recording:
            parts.append("● " + self.acquisition.recorder.health())
        if self.stability_panel.run.running:
            parts.append("● RUN")
        self.status_activity.setText("  ".join(parts))
        self._update_taskbar_progress()

    def _update_taskbar_progress(self) -> None:
        """The taskbar button shows how far long measurements are (PyApp only)."""
        run = self.stability_panel.run
        measurements = (
            (
                self.acquisition.recorder.is_recording,
                self.acquisition.recorder.progress,
            ),
            (run.running, run.progress if run.duration_s > 0 else None),
        )
        active = [progress for running, progress in measurements if running]
        timed = [progress for progress in active if progress is not None]
        if timed:  # the one that ends last
            state: tuple[float | None, str] | None = (round(min(timed), 2), "normal")
        elif active:
            state = (0.0, "indeterminate")
        else:
            state = None
        if state == self._taskbar_progress:
            return
        self._taskbar_progress = state
        if state is None:
            pyapp_api.set_progress(None)
        else:
            pyapp_api.set_progress(*state)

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
        self.settings.capture_active = active
        awake = active or self._always_awake
        if awake == self._awake_requested:
            return
        self._awake_requested = awake
        try:
            set_windows_awake(awake)
        except OSError as error:
            log.warning(f"{error}")

    def _set_always_awake(self, always: bool) -> None:
        self._always_awake = always
        self._update_sleep_request()

    # --- Worker signals ---

    @Slot(object)
    def _on_status(self, status: Status):
        self._last_status = status
        if status.max_percent is not None:
            self.power_column.show_value(status.max_percent)
        self._update_power_markers(status)
        self._update_power_palette()
        self._update_warning_banner()
        self._auto_lower_exposure(status)
        now = time.monotonic()
        if now - self._last_range_update >= 0.2:
            self._last_range_update = now
            rates = self.shared.size_rates.get()
            self.metrics_controls.size_rate_label.setText(
                f"D4σ {rates[1]:.1f} Hz   D80 {rates[2]:.1f} Hz"
                if rates and time.perf_counter() - rates[0] < 2
                else "D4σ —   D80 —"
            )
            for label, title, values in (
                (
                    self.display_controls.cmap_range_label,
                    "Current full range",
                    status.image_range_percent,
                ),
                (
                    self.display_controls.cmap_roi_range_label,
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
            remaining = 1 / self.bar_controls.rate.get() - (
                time.monotonic() - self._last_bottom_update
            )
            if remaining <= 0:
                self._refresh_bottom_bar()
            else:
                self._bottom_timer.start(ceil(1000 * remaining))

    def _on_two_photon_change(self, enabled: bool) -> None:
        if enabled != self.settings.two_photon_correction:
            self.settings.two_photon_correction = enabled
            self._invalidate_fit()
            self.metrics_loop.request_reset()
            self.roi_metrics_plot_widget.reset_history()
            for panel in self.profile_panels.values():
                panel.reset_history()
        self._sync_display_modes()

    def _on_log_colors_change(self, enabled: bool) -> None:
        self.settings.colormap_log = enabled
        self._sync_display_modes()

    def _sync_display_modes(self) -> None:
        """Banner and Active modes section for the display modes that are on."""
        if not self._ui_built:
            return  # _finish_build calls it once the widgets exist
        self.active_modes.sync()
        warning_disabled = not self._power_warning_enabled() and not isinstance(
            self._camera, FileCamera
        )
        modes = [
            text
            for on, text in (
                (
                    self.settings.two_photon_correction,
                    "TWO-PHOTON CORRECTION ON: values show √power",
                ),
                (isinstance(self._camera, FileCamera), "OFFLINE · Saved TIFF"),
                (self.settings.colormap_log, "LOG COLORS ON: 1000:1 color range"),
                (warning_disabled, "HIGH POWER BANNER DISABLED"),
            )
            if on
        ]
        self.mode_banner.setText("     ·     ".join(modes))
        self.mode_banner.setToolTip(
            "Re-enable the high power banner under Advanced → Warnings."
            if warning_disabled
            else "Switch the modes off under Active modes, atop the sidebar."
        )
        self.mode_banner.setVisible(bool(modes))

    def _on_power_level_dragged(self, fraction: float) -> None:
        self._reminder_level = fraction
        self.gui_state.setValue("power_bar/reminder_percent", round(100 * fraction, 1))
        self._sync_power_level()

    def _sync_power_level(self):
        auto = None
        self.camera_controls.auto_exposure_target.set_maximum(
            self.camera_controls.auto_exposure_level.get() - 0.1
        )
        if self._camera is not None and self._auto_exposure_available():
            auto = self.camera_controls.auto_exposure_level.get() / 100
        progress = self.power_bar.progress
        progress.set_draggable_level(self._reminder_level)
        progress.set_draggable_level(auto, "exposure")

    def _on_power_arrow_moved(self, key: str, fraction: float) -> None:
        if key == "exposure":
            self.camera_controls.auto_exposure_level.set_and_trigger(
                round(100 * fraction, 1)
            )

    def _auto_exposure_available(self) -> bool:
        camera = self._camera
        return (
            camera is not None
            and self.camera_controls.auto_exposure_checkbox.get()
            and camera.exposure_unit not in (None, "OpenCV units")  # log2 values
            and self.camera_controls.exposure_selector.isEnabled()
        )

    def _auto_lower_exposure(self, status: Status) -> None:
        """Shorten the exposure once the peak reaches the black arrow (see its setting)."""
        peak = status.max_percent
        if (
            peak is None
            or self.acquisition.averaging_capture
            or not self._auto_exposure_available()
        ):
            return
        trigger = self.camera_controls.auto_exposure_level.get()
        if self.camera_controls.auto_exposure_target.get() >= trigger:
            self._sync_power_level()
            return
        now = time.monotonic()
        if peak < trigger or now < self._auto_exposure_hold_until:
            return
        current = self.settings.exposure
        camera = self._camera
        if camera is None or current is None or current <= 0:
            return
        # a clipped peak hides how bright the beam really is: halve and look again
        factor = (
            0.5
            if peak >= 99.5
            else self.camera_controls.auto_exposure_target.get() / peak
        )
        limits = camera.exposure_limits()
        low = limits[0] if limits else 0.0
        new = camera.nearest_exposure(max(current * factor, low))
        if new >= current and factor < 1:  # rounded up to the camera's current step
            new = camera.nearest_exposure(max(current * 0.5, low))
        # frames already on their way still show the old exposure
        fps = max(self.acquisition.fps or 30.0, 1.0)
        self._auto_exposure_hold_until = now + 1.0 + 3 / fps
        unit, divisor = _exposure_display_units(camera.exposure_unit)
        if new >= current * 0.999:
            if not self._warned_minimum_exposure:
                self._warned_minimum_exposure = True
                log.warning(
                    f"Peak at {peak:.0f} %, but the exposure is already at "
                    f"its minimum ({current / divisor:.4g} {unit}). Reduce the light reaching the camera."
                )
            return
        self._warned_minimum_exposure = False
        self._set_native_exposure(new)
        log.warning(
            f"Peak reached {peak:.0f} % (limit {trigger:g} %): camera exposure "
            f"lowered from {current / divisor:.4g} to {new / divisor:.4g} {unit}."
        )

    # --- connection, signal scale, camera folder ---

    def _toggle_connection(self):
        """Disconnect (keeping the choice) or reconnect the last camera."""
        if self.settings.source.startswith(FILE_PREFIX):
            self._apply_camera_selection("")
            self._update_connect_button()
            return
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
        self.camera_controls.connect_button.widget.setText(
            "Close file"
            if self.settings.source.startswith(FILE_PREFIX)
            else ("Disconnect" if connected else "Connect")
        )
        self.camera_controls.connect_button.setEnabled(
            connected or bool(self._paused_source)
        )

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
            (
                self.camera_controls.zero_level_selector,
                camera.zero_level if camera else 0.0,
            ),
            (
                self.camera_controls.full_scale_selector,
                camera.full_scale if camera else 255.0,
            ),
        ):
            selector.setEnabled(camera is not None)
            selector.set(value)
        changed = camera is not None and (
            (camera.zero_level, camera.full_scale) != camera.default_power_scale
        )
        self.camera_controls.power_scale_default_button.setEnabled(changed)
        self.camera_controls.open_camera_folder_button.setEnabled(camera is not None)

    def _open_camera_folder(self):
        if self._camera is None:
            return
        folder = camera_data_path(self._camera)
        folder.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    def _open_camera_types_folder(self) -> None:
        folder = config.CODE_DIR / "cameras"
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    def _open_data_folder(self) -> None:
        folder = config.DATA_DIR
        folder.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    def _show_licenses(self) -> None:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(write_license_file())))

    def _open_captures_folder(self) -> None:
        folder = captures_folder()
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

    def _placeholder_values(self) -> dict[str, str]:
        """What the placeholders in file names stand for now."""
        camera = self._camera
        return placeholder_values(
            self.settings.label,
            camera.type_name if camera else "",
            self._exposure_text(),
        )

    def _exposure_text(self, space: str = "") -> str:
        """The set exposure with its unit, ``space`` between them; empty if unknown."""
        camera, exposure = self._camera, self.settings.exposure
        if camera is None or exposure is None:
            return ""
        unit, divisor = _exposure_display_units(camera.exposure_unit)
        return f"{exposure / divisor:.4g}{space}{unit or ''}".rstrip()

    def _on_label_change(self, label: str) -> None:
        self.settings.label = label
        for field in (self.save_controls.label_field, self.status_label_field):
            if field.get() != label:
                field.set(label)
        self._show_save_paths()

    def _remember_label(self) -> None:
        """Offer the label in use in the list of recent ones."""
        label = self.settings.label
        if not label or self._recent_labels[:1] == [label]:
            return
        recent = dict.fromkeys((label, *self._recent_labels))
        self._recent_labels = list(recent)[: config.RECENT_LABELS]
        for field in (self.save_controls.label_field, self.status_label_field):
            field.set_recent(self._recent_labels)
        if not self.gui_state.do_not_save_on_next_close:
            self.gui_state.setValue("capture/recent_labels", self._recent_labels)

    def _preview_target(
        self, selector: SavePathSelector, naming: Dropdown, base: Path
    ) -> Path:
        choice = naming.get()
        if choice == FILE_NAMING["ask"]:
            return base
        save = self.save_controls
        endings: tuple[str, ...]
        if selector is save.snapshot_path_selector:
            endings = next(
                f.endings
                for f in SnapshotFormat
                if f.label == save.snapshot_format_dropdown.get()
            )
        elif selector is save.record_path_selector:
            fmt = next(
                f
                for f in RecordingFormat
                if f.label == save.record_format_dropdown.get()
            )
            endings = (fmt.ending, *fmt.companions)
        elif selector is save.screenshot_path_selector:
            endings = (".png",)
        else:
            endings = (".csv", "_stats.csv")
        resolved = output_target(self, choice, base, endings[0], also=endings[1:])
        assert resolved is not None
        return unique_path(
            resolved[0], endings[0], resolved[1], endings[1:]
        ).with_suffix("")

    def _show_save_paths(self) -> None:
        for selector in self.path_selectors:
            if selector.isVisible():  # else shown once it appears
                selector.show_target()

    def _on_session_changed(self) -> None:
        self._update_window_title()
        self._show_save_paths()
        folder = active_session()
        self.status_captures_button.widget.setToolTip(
            f"Open the session folder {folder.name}"
            if folder
            else "Open the captures folder"
        )
        outside = [
            selector.get()
            for selector in self.path_selectors
            if Path(selector.get()).is_absolute()
        ]
        if folder and outside:
            log.warning(f"Not saved in the session folder: {', '.join(outside)}")

    def _output_target(
        self,
        base: Path,
        ending: str,
        title: str = "Save",
        naming: str | None = None,
        *,
        also: tuple[str, ...] = (),
    ) -> tuple[Path, Overwrite] | None:
        """(base path, overwrite) for a new file; None = cancelled.

        ``naming``: a `FILE_NAMING` label; None uses the Snapshot's choice.
        """
        if naming is None:
            naming = self.save_controls.file_naming_dropdown.get()
        return output_target(self, naming, base, ending, title, also=also)

    def _run_target(self) -> tuple[Path, Overwrite] | None:
        """Where a long-term run saves its CSV files (sidebar: Long-term)."""
        controls = self.metrics_controls
        self._remember_label()
        return self._output_target(
            controls.run_path_selector.target(),
            ".csv",
            "Long-term run file",
            controls.run_naming_dropdown.get(),
            also=("_stats.csv",),
        )

    def _update_power_palette(self) -> None:
        self.power_column.show_fill_colors(
            self._last_status,
            self.display_controls.power_bar_colormap.get() == POWER_BAR_FILLS[0],
        )

    def _update_power_markers(self, status: Status) -> None:
        notes = []
        if self._reminder_level is not None:
            notes.append(
                f"The gold arrow only marks a level to remember "
                f"({100 * self._reminder_level:.1f} %); drag it by its grip. "
                "The warning level is Advanced → Warnings → High power warning [%]."
            )
        if self._camera is not None and self._auto_exposure_available():
            notes.append(
                f"Drag the black arrow to set where the exposure is lowered "
                f"automatically ({self.camera_controls.auto_exposure_level.get():g} %, down to "
                f"{self.camera_controls.auto_exposure_target.get():g} %)."
            )
        self.power_column.show_statistics(status, notes)

    @Slot(str)
    def _notify_camera_run(self, camera_name: str) -> None:
        message = (
            f"{camera_name} has been acquiring continuously for 24 hours. "
            "Minimize Camaconda to pause acquisition when Record while not shown is off "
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
        """A Windows notification: PyApp's when launched by it, else Qt's tray icon."""
        if pyapp_api.launched():
            # a toast takes about a second: not on the GUI thread
            threading.Thread(
                target=pyapp_api.notify,
                args=(title, message),
                name="notification",
                daemon=True,
            ).start()
            return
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
        if self._power_warning_enabled() and QApplication.platformName() == "windows":
            if not pyapp_api.flash():
                QApplication.alert(self, 6000)
            if not self.advanced_controls.power_notification_checkbox.get():
                return
            self._show_tray_message(
                "Camaconda high power warning",
                f"Full-frame raw power reached {value:.1f} % of camera full scale.",
                QSystemTrayIcon.MessageIcon.Warning,
            )

    @Slot(object)
    def _on_source_changed(self, camera: Camera | None) -> None:
        if (
            camera is not None
            and not isinstance(camera, FileCamera)
            and camera is self.acquisition.camera.camera
            and self._restore_background_on_connect
        ):
            self._restore_background_on_connect = False
            self._set_background_subtraction(self.acquisition.background_exists())
        new_camera = camera is not self._camera
        if new_camera:
            self._save_camera_view()
            self.dead_pixel_controls.forget_history()
        self._camera = camera
        self._load_camera_limits(camera)
        if new_camera and camera is not None and _remembers_view(camera):
            self._load_image_settings(camera)
        if camera is not None:
            self._disconnected_source = None
            connected_key = self.acquisition.camera.source
            if (
                not camera.is_simulated
                and not isinstance(camera, FileCamera)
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
            self.save_controls.session.save_details()
        simulated = camera is not None and camera.is_simulated
        self.power_bar.set_override_color(
            config.SIMULATED_BAR_COLOR if simulated else None
        )
        self._update_window_title()
        self.docks["roi"].setWindowTitle(
            f"ROI View ({config.SIMULATED_TEXT})" if simulated else "ROI View",
        )
        self._last_status = Status()
        self.power_column.show_value(None)
        self._last_range_update = float("-inf")
        self.display_controls.cmap_range_label.setText("Current full range: —")
        self.display_controls.cmap_roi_range_label.setText("Current ROI range: —")
        self._update_power_markers(self._last_status)
        self._update_power_palette()
        self._update_warning_banner(immediate=True)
        for panel in self.profile_panels.values():
            panel.reset_history()
        self.roi_metrics_plot_widget.reset_history()
        self.metrics_loop.request_reset()
        self.shared.metrics_series.set(None)
        self._load_camera_settings(camera)
        if camera is not None:
            self.acquisition.controls_restored(camera)
        if new_camera:
            self._camera_view_pending = _remembers_view(camera)
            if camera is not None and self._camera_view_pending:
                lines = self.camera_preferences.get_state(
                    camera, METRICS_LINES_PREFERENCE
                )
                if lines:
                    self.roi_metrics_plot_widget.restore_lines_state(lines)
        self._load_start_zoom(camera)
        self._sync_offline_controls(camera)
        self._refresh_bottom_bar()

    def _save_camera_view(self) -> None:
        """Remember orientation, colors, ROI, zoom, ... for the connected camera."""
        camera = self._camera
        if camera is None or not _remembers_view(camera):
            return
        self.camera_preferences.set_state(
            camera,
            IMAGE_SETTINGS_PREFERENCE,
            {
                "rotation": self.camera_controls.rotation_radio.get(),
                "mirror": self.camera_controls.mirror_checkbox.get(),
                "colormap_mode": self.display_controls.cmap_radio.get(),
                "colormap_min": self.display_controls.cmap_min_selector.get(),
                "colormap_max": self.display_controls.cmap_max_selector.get(),
            },
        )
        if not self.gui_state.do_not_save_on_next_close:
            self.gui_state.setValue(OWN_IMAGE_SETTINGS_STATE, True)
        self.camera_preferences.set_state(
            camera,
            METRICS_LINES_PREFERENCE,
            self.roi_metrics_plot_widget.get_lines_state(),
        )
        if self._camera_view_pending or not self._camera_image_shown:
            return  # the view belongs to another image
        self.camera_preferences.set_state(
            camera,
            IMAGE_VIEW_PREFERENCE,
            {
                "positions": self.image_view.get_saved_state(),
                "zoom": self.image_view.get_zoom_state(),
            },
        )

    def _load_image_settings(self, camera: Camera) -> None:
        """Orientation and color range of ``camera``, or the defaults if it is new."""
        state = self.camera_preferences.get_state(camera, IMAGE_SETTINGS_PREFERENCE)
        if not state and not self.gui_state.value(
            OWN_IMAGE_SETTINGS_STATE, False, type=bool
        ):
            return

        def number(name: str, default: float) -> float:
            value = state.get(name)
            return value if isinstance(value, (int, float)) else default

        before = self.settings.rotation_deg
        self.camera_controls.rotation_radio.set_and_trigger(int(number("rotation", 0)))
        self.camera_controls.mirror_checkbox.set_and_trigger(bool(state.get("mirror")))
        colors = self.display_controls
        colors.cmap_min_selector.set(number("colormap_min", 0.0))
        colors.cmap_max_selector.set(number("colormap_max", 100.0))
        colors.cmap_radio.set_and_trigger(
            int(number("colormap_mode", ColormapMode.ABSOLUTE))
        )
        self._camera_turned = self.settings.rotation_deg != before

    def _restore_camera_view(self) -> None:
        """Once a new camera's image is shown: its ROI, markers and zoom."""
        if self._camera is None or self._last_status.max_percent is None:
            return  # no frame of this camera yet
        if self._camera_turned:
            # an image of the former rotation would move the ROI and end the zoom
            info = self.acquisition.frame_info
            frame = self.shared.display_frame.get()
            if (
                info is None
                or frame is None
                or info.rotation != self.settings.rotation_deg
                or info.image_shape[:2] != frame.shape[:2]
            ):
                return
            self._camera_turned = False
        self._camera_view_pending = False
        view = self.camera_preferences.get_state(self._camera, IMAGE_VIEW_PREFERENCE)
        if view:
            self.image_view.restore_saved_state(view.get("positions", ""))
            self.image_view.restore_zoom_state(str(view.get("zoom", "")))

    def _load_start_zoom(self, camera: Camera | None) -> None:
        live = camera is not None and not isinstance(camera, FileCamera)
        dropdown = self.display_controls.start_zoom_dropdown
        dropdown.setEnabled(live)
        self.start_zoom_banner.hide()
        self._start_zoom_pending = False
        if camera is None or not live:
            return
        dropdown.set(START_ZOOM_CHOICES[self._start_zoom_choice(camera)])
        # not again after a reconnection: the zoom is the user's choice by then
        self._start_zoom_pending = (
            camera.calibration_key not in self._start_zoom_checked
        )
        self._start_zoom_checked.add(camera.calibration_key)

    def _sync_offline_controls(self, camera: Camera | None) -> None:
        file = camera if isinstance(camera, FileCamera) else None
        self._sync_fit_demand()
        controls = self.camera_controls
        dead = self.dead_pixel_controls
        for widget in (
            controls.rotation_radio,
            controls.mirror_checkbox,
            controls.camera_avg_selector,
            controls.auto_exposure_checkbox,
            controls.auto_exposure_level,
            controls.auto_exposure_target,
            controls.take_bg_button,
            controls.bg_seconds_selector,
            controls.bg_checkbox,
            self.status_bg_checkbox,
            dead.dead_correct_checkbox,
            dead.dead_sigma_selector,
            dead.detect_dead_button,
            dead.clear_dead_button,
            self.save_controls.record_button,
            self.save_controls.snapshot_seconds_selector,
            self.save_controls.record_average_selector,
            self.fit_controls.analysis_avg_selector,
            self.metrics_controls.metrics_avg_selector,
            self.m2_panel.capture_button,
            *(panel.average_frames for panel in self.profile_panels.values()),
        ):
            widget.setEnabled(file is None)
        if file:
            for widget in (
                controls.zero_level_selector,
                controls.full_scale_selector,
                controls.power_scale_default_button,
                controls.open_camera_folder_button,
                self.advanced_controls.disable_power_warning_checkbox,
            ):
                widget.setEnabled(False)

    def _on_bottom_settings_change(self, *_):
        if not self._ui_built:
            return
        self._place_bar_items()
        controls = self.bar_controls
        for place, size in (
            (BarPlacement.TOP, controls.top_font_size.get()),
            (BarPlacement.BOTTOM, controls.bottom_font_size.get()),
        ):
            for widget in self._bars[place].findChildren(QWidget):
                if widget.font().pointSize() != size:
                    font = widget.font()
                    font.setPointSize(size)
                    widget.setFont(font)
            self._bar_scale[place] = size / self._bar_base_point_size
        self._scale_bottom_controls()
        self.settings.bottom_size_readouts = frozenset(
            key
            for key in MODEL_FREE_SIZES
            if controls.readout_places[key].get() != BarPlacement.OFF
        )
        controls.readout_places["fit_error"].setVisible(
            not self._bottom_requires_fit_error()
        )
        self._sync_fit_demand()
        self._hide_bar_settings_in_important()
        self._refresh_bottom_bar()

    def _speed_tips(self) -> str:
        """What the user could change while processing limits the frame rate.

        Ordered by the effect measured with the simulated camera: the fit, the
        Metrics and profile redraws, then frame averaging.
        """
        if not self._last_status.fps_limit.startswith("processing"):
            return ""
        visible = self._visible_docks
        fit_rate = self.fit_controls.fit_rate_selector.get()
        tips = [
            text
            for active, text in (
                (
                    self.settings.fit_enabled and (fit_rate == 0 or fit_rate > 5),
                    "lower Fit → Max fit rate or hide the fit overlay and readouts",
                ),
                (
                    "metrics" in visible,
                    "lower Metrics → Max redraw FPS or hide the Metrics tab",
                ),
                (
                    bool(visible & {"profile", "profile_max"}),
                    "lower the profile redraw limit (plot menu) or hide the tab",
                ),
                (
                    self.settings.camera_average_frames > 1,
                    "average fewer frames",
                ),
                ("height_map" in visible, "hide the 3D tab"),
                (
                    self.acquisition.recorder.is_recording,
                    "record raw TIFF only or keep every n-th frame",
                ),
            )
            if active
        ]
        return "\nFaster: " + "; ".join(tips) if tips else ""

    def _hide_bar_settings_in_important(self) -> None:
        """The Important section leaves out the settings a bar shows."""
        places = self.bar_controls.button_places
        self.important_settings.set_hidden(
            frozenset(
                name
                for key, name in BAR_BUTTON_SETTINGS.items()
                if places[key].get() != BarPlacement.OFF
            )
        )

    def _place_bar_items(self) -> None:
        """Move the bar controls and the messages into the bar chosen for them."""
        keys = list(self.status_controls)
        for key, control in self.status_controls.items():
            place = self.bar_controls.placement(self.bar_controls.button_places[key])
            if place == BarPlacement.OFF or place == self._control_bar[key]:
                continue  # an "Off" control is hidden where it is
            self._bars[self._control_bar[key]].removeWidget(control)
            # keep the controls in their usual order in the new bar too
            index = sum(
                1
                for other in keys[: keys.index(key)]
                if self._control_bar[other] == place
            )
            self._bars[place].insertWidget(index, control)
            self._control_bar[key] = place
        place = self.bar_controls.placement(self.bar_controls.messages)
        if place not in (BarPlacement.OFF, self._message_bar):
            self._bars[self._message_bar].removeWidget(self.status_message)
            self._bars[place].addPermanentWidget(self.status_message)
            self._message_bar = place

    def _bottom_requires_fit_error(self):
        """A fit value is shown: its bar shows the fit error too."""
        return any(
            self.bar_controls.readout_places[key].get() != BarPlacement.OFF
            for key in FIT_BOTTOM_VALUES
        )

    def _edit_bottom_order(self):
        order = edit_item_order(
            self, "Bar readout order", BOTTOM_READOUTS, self._bottom_order
        )
        if order is not None:
            self._bottom_order = order
            if not self.gui_state.do_not_save_on_next_close:
                self.gui_state.setValue("bottom_bar/readout_order", order)
            self._refresh_bottom_bar()

    def _refresh_bottom_bar(self):
        """Update the readouts, controls and message of the top and bottom bars."""
        self._bottom_timer.stop()
        self._last_bottom_update = time.monotonic()
        status = self._last_status
        markers = {}
        for key, marker in (
            ("x_marker", self.image_view.x_marker),
            ("circle_marker", self.image_view.circle_marker),
        ):
            if (
                self.bar_controls.readout_places[key].get() != BarPlacement.OFF
                and marker.isVisible()
            ):
                markers[key] = self._marker_position(marker)
        values = readout_values(
            status,
            fit_enabled=self.settings.fit_enabled,
            pixel_size_um=self.settings.pixel_size_um,
            normalize_d80=self.metrics_controls.normalize_d80.get(),
            marker_positions=markers,
            quality=self._quality,
        )
        buttons = self._update_bottom_controls()
        self._update_bar_exposure_hint("exposure" in buttons)
        for place in self._bars:
            self._set_bar_readouts(place, values, buttons)

    def _update_bar_exposure_hint(self, shown: bool) -> None:
        """Highlight the bar's exposure label when a live peak can be corrected."""
        label = self.status_exposure_selector.label
        if label is None:
            return
        camera = self._camera
        exposure = self.settings.exposure
        peak = self._last_status.max_percent
        text, hint = "Exp.", ""
        if (
            shown
            and camera is not None
            and self._disconnected_source is None
            and exposure is not None
            and isfinite(exposure)
            and peak is not None
            and isfinite(peak)
            and (peak < 5 or peak > config.HIGH_SIGNAL_PERCENT)
        ):
            limits = camera.exposure_limits()
            if limits is not None:
                low, high = limits
                if isfinite(low) and isfinite(high) and low < high:
                    if peak < 5 and exposure < high:
                        text, hint = (
                            "Exp. ↑",
                            "Increase exposure. The signal peak is below 5%.",
                        )
                    elif peak > config.HIGH_SIGNAL_PERCENT and exposure > low:
                        text, hint = (
                            "Exp. ↓",
                            "Decrease exposure. The signal peak is above 95%.",
                        )
        if label.text() != text:
            label.setText(text)
            label.setToolTip(hint)
            label.setStyleSheet(
                "background-color: #ffd37a; color: #201600; border-radius: 3px;"
                if hint
                else ""
            )

    def _marker_position(self, marker: XMarkerItem) -> Position:
        """Its center like measured positions: whole numbers at pixel centers.

        y counts up from the image's bottom row.
        """
        center = marker.center_in_image()
        # the scene starts at the image's top left corner, half a pixel before the
        # center of the first pixel, and its y runs down
        height = self.image_view.img_item.sceneBoundingRect().height()
        return center.x() - 0.5, height - 0.5 - center.y()

    def _orientation_key(self) -> str:
        return f"{self.settings.rotation_deg}_{self.settings.mirror}"

    def _load_alignment_target(self) -> Position | None:
        camera = self._camera
        if camera is None or not _remembers_view(camera):
            return None
        saved = self.camera_preferences.get_state(camera, ALIGNMENT_PREFERENCE)
        try:
            x, y = map(float, str(saved[self._orientation_key()]).split())
        except (KeyError, ValueError):
            return None
        return x, y

    def _save_alignment_target(self, target: Position) -> None:
        camera = self._camera
        if camera is None or not _remembers_view(camera):
            return
        saved = self.camera_preferences.get_state(camera, ALIGNMENT_PREFERENCE)
        saved[self._orientation_key()] = f"{target[0]} {target[1]}"
        self.camera_preferences.set_state(camera, ALIGNMENT_PREFERENCE, saved)

    def _set_bar_readouts(
        self, place: BarPlacement, values: dict[str, Readout], buttons: set[str]
    ) -> None:
        """Fill one bar's readouts; drop the help button and rates if too narrow."""
        bar = self._bars[place]
        enabled = {
            key
            for key, row in self.bar_controls.readout_places.items()
            if row.get() == place
        }
        # the fit error goes with the fit values (its own choice is hidden then)
        force_fit_error = bool(enabled & FIT_BOTTOM_VALUES)
        if self._bottom_requires_fit_error():
            enabled.discard("fit_error")
        segments = readout_segments(
            values,
            self._bottom_order,
            enabled,
            force_fit_error=force_fit_error,
            fit_error_thresholds=self.fit_controls.error_thresholds,
            dimmed=(
                {"fit_angle": "not fitted: symmetric fit"}
                if self.settings.symmetric_fit
                else None
            ),
            fps_limit=self._last_status.fps_limit + self._speed_tips(),
            quality_details=self._quality[1] if self._quality else "",
        )
        fit_segments = segments.fit
        general_segments = segments.general
        rate_segments = segments.rates
        label = self._bar_readouts[place]
        shown = {key for key in buttons if self._control_bar[key] == place}
        controls = sum(
            min(
                max(control.sizeHint().width(), control.minimumWidth()),
                control.maximumWidth(),  # less than the hint with a fixed width
            )
            + 5
            for control in (self.status_controls[key] for key in shown)
        )
        if "label" in shown:  # what it got beyond its usual width is still available
            field = self.status_label_field
            wide = min(field.sizeHint().width(), field.maximumWidth())
            controls -= max(0, wide - field.sizeHint().width() + field.extra_width)
        activity = (
            self.status_activity.sizeHint().width()
            if place == BarPlacement.BOTTOM and self.status_activity.text()
            else 0
        )
        show_message = (
            self._message_bar == place
            and self.bar_controls.messages.get() != BarPlacement.OFF
            and not self.sidebar.is_expanded()
        )
        message = (
            self.status_message.sizeHint().width() + 5
            if show_message and self.status_message.text()
            else 0
        )
        if place == BarPlacement.BOTTOM:
            width = self.width()
        else:  # the top bar spans the window's frame
            area = bar.parentWidget()
            width = area.width() if area is not None else self.width()
        available = width - controls - activity - 40
        excess = (
            label.segment_width(fit_segments + general_segments) + message - available
        )
        if excess > 0:
            fit_segments = label.shorten_quality(fit_segments, excess)
        if label.segment_width(fit_segments + general_segments) + message > available:
            if "help" in shown:
                shown.remove("help")
                available += self.status_help_button.sizeHint().width() + 5
            general_segments = [
                segment for segment in general_segments if segment not in rate_segments
            ]
            if show_message and (
                label.segment_width(fit_segments + general_segments) + message
                > available
            ):
                show_message = False

        # Apply the final layout once. Otherwise each refresh briefly reveals
        # controls that did not fit on the previous frame either.
        for key, control in self.status_controls.items():
            if self._control_bar[key] == place:
                control.setVisible(key in shown)
        if self._message_bar == place:
            self.status_message.setVisible(show_message)
        label.set_segments(fit_segments, general_segments)
        segments = fit_segments + general_segments
        label.setVisible(bool(segments))
        if "label" in shown:
            used = label.segment_width(segments) + (message if show_message else 0)
            field = self.status_label_field
            usual = field.sizeHint().width() - field.extra_width
            field.offer_width(min(available - used, field.maximumWidth() - usual))
        if place == BarPlacement.TOP:
            bar.setVisible(
                bool(segments)
                or bool(shown)
                or (show_message and bool(self.status_message.text()))
            )

    # --- Qt events ---

    def get_image(self):
        return self.shared.display_rgb.get()

    def update_image(self) -> None:
        # Side panels follow every analyzed frame, also while no panel shows the colored
        # image (the loop then skips coloring and the image stays the same object).
        frame_id = id(self.shared.display_frame.get())
        if frame_id != self._last_frame_id:
            self._last_frame_id = frame_id
            self._last_image_id = None
        super().update_image()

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
            self._show_metrics_fps()
        if event.type() in THEME_REFRESH_EVENT_TYPES:
            if self._ui_built:
                self._set_snapshot_icons()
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
            self.diff_panel.stop()
            self.alignment_panel.close_full_screen()
            try:
                self.stability_panel.stop()
            except OSError as error:
                log.error(f"Could not save the stability run: {error}")
            self.save_controls.session.end()
            self._save_camera_view()
            super().closeEvent(event)  # saves the GUI state and stops the loop threads
            self.acquisition.shutdown()
            self.fit_loop.shutdown()
            self.stability_panel.wait_until_saved()
        finally:
            self._active_operations.clear()
            self._set_always_awake(False)

    # --- Painting ---

    def _repaint_image(self):
        if self.current_image is None:
            return
        now = time.perf_counter()
        interacting = self._ui_interaction_active()
        # dragging the 3D view: its redraws come first, so only a visible full image
        # updates, and rarely (side panels redrawing in between made the drag stutter)
        dragging_3d = self.height_map_panel.dragging
        if dragging_3d and (
            "full" not in self._visible_docks
            or now - self._last_interaction_display_t < config.DRAG_3D_IMAGE_REFRESH_S
        ):
            return
        if (
            interacting
            and now - self._last_interaction_display_t
            < config.INTERACTIVE_DISPLAY_REFRESH_S
        ):
            return
        self._last_interaction_display_t = now
        rgb = self.current_image
        rows, columns, ch = rgb.shape
        frame = self.shared.display_frame.get()
        # small images come with every pixel doubled, for finer lines
        doubled = frame is not None and (rows, columns) == (
            2 * frame.shape[0],
            2 * frame.shape[1],
        )
        scale = 2 if doubled else 1
        h, w = rows // scale, columns // scale
        # a hidden image needs no new pixmap, unless its size (the ROI's frame) changes
        if self._visible_docks.intersection(
            _SCENE_DOCKS
        ) or self.image_view.sceneRect() != QRectF(0.0, 0.0, float(w), float(h)):
            pixmap = QPixmap.fromImage(
                QImage(
                    rgb.data, columns, rows, ch * columns, QImage.Format.Format_RGB888
                )
            )
            pixmap.setDevicePixelRatio(scale)
            self.image_view.setPixmap(pixmap)
        self._camera_image_shown = frame is not None and frame.shape[:2] == (h, w)
        if self._camera_view_pending and self._camera_image_shown:
            self._restore_camera_view()
        visible = self.image_view.visible_image_rect()
        self.settings.visible_shape = (int(visible.height()), int(visible.width()))
        mode = self.display_controls.roi_mode_radio.get()
        if mode == RoiMode.ROI:
            roi = self.image_view.current_roi()
        elif mode == RoiMode.ZOOMED and self._zoomed_in():
            roi = visible
        else:
            roi = QRectF(0.0, 0.0, float(w), float(h))
        rect = (int(roi.x()), int(roi.y()), int(roi.width()), int(roi.height()))
        if rect != self.settings.roi_rect:
            self.settings.roi_rect = rect
            if self.settings.use_roi and self.settings.fit_enabled:
                self._invalidate_fit()

        # Refresh the selected panel less often during layout interaction.
        if dragging_3d or (
            interacting
            and now - self._last_interaction_aux_t
            < (
                config.ZOOM_SIDE_PANEL_REFRESH_S
                if now < self._view_moving_until
                else config.INTERACTIVE_SIDE_PANEL_REFRESH_S
            )
        ):
            return
        self._last_interaction_aux_t = now
        visible = self._visible_docks
        if "roi" in visible:
            self._update_roi_view(rgb[::scale, ::scale])
        profiles = {
            key
            for key in visible & self.profile_panels.keys()
            if now - self._last_profile_plot_t.get(key, 0.0)
            >= _redraw_period(self.profile_panels[key].redraw_rate.get())
        }
        if profiles:
            for key in self._update_profile_plots(profiles):
                self._last_profile_plot_t[key] = now
        if (
            "metrics" in visible
            and not self.roi_metrics_plot_widget.is_resizing()
            and now - self._last_metrics_plot_draw_t
            >= _redraw_period(self.metrics_controls.redraw_rate.get())
        ):
            series = self.shared.metrics_series.get()
            if series is not None and len(series["t"]):
                if self._last_metrics_plot_draw_t:
                    self._show_metrics_fps(drawn=True)
                self._last_metrics_plot_draw_t = now
                self.roi_metrics_plot_widget.set_fit_angle_dimmed(
                    self.settings.symmetric_fit
                )
                self.roi_metrics_plot_widget.set_processing(
                    self.shared.background_subtracted.get(),
                    self._processing_notes(),
                    part_of_image=mode == RoiMode.ROI or self._zoomed_in(),
                )
                self.roi_metrics_plot_widget.update_plot(
                    series,
                    seconds_back=self.metrics_controls.metrics_seconds_selector.get(),
                    pixel_size_um=self.settings.pixel_size_um,
                )
        period = _redraw_period(self.height_map_panel.rate_selector.get())
        if (
            "height_map" in visible
            and self.height_map_panel.ready_for_frame
            and now - self._last_height_map_t >= period
        ):
            # Counted from when it was due, not from now: images come at their own
            # times, and waiting a full period after each would miss the set rate.
            self._last_height_map_t = max(
                self._last_height_map_t + period, now - period
            )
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
            self.shared.background_subtracted.get(),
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
            contours=self._height_map_contours(crop, frame),
        )

    def _height_map_contours(
        self, region: np.ndarray, frame: np.ndarray
    ) -> list[tuple[tuple[int, int, int], np.ndarray]]:
        """(color, outline) of the beam contours that are on, for the 3D view."""
        levels = [
            level
            for level in config.BEAM_CONTOURS
            if level[0] in self.settings.shown_contours
        ]
        if not levels or not self.height_map_panel.show_contours.get():
            return []
        own_levels = region.shape == frame.shape or self.settings.contours_of_region
        found = beam_contours(
            region,
            [fraction for fraction, _color in levels],
            reference=None if own_levels else frame,
        )
        return [
            (color, outline)
            for (_fraction, color), outlines in zip(levels, found)
            for outline in outlines
        ]

    # --- Helpers ---

    def _on_screenshot_click(self) -> None:
        """PNG of the visible panels with the title text and settings written below."""
        shot = self.main_widget.grab().toImage()
        self.height_map_panel.paint_3d_into(shot, self.main_widget)
        x_marker, circle = self.image_view.markers
        lines = screenshot_lines(
            self._last_status,
            self.settings,
            self._camera.description if self._camera else "no camera",
            self._marker_position(x_marker) if x_marker.isVisible() else None,
            (*self._marker_position(circle), 2 * circle.half_size_in_image())
            if circle.isVisible()
            else None,
            self._exposure_text(" "),
        )
        image = annotate(shot, lines, self.font())
        controls = self.save_controls
        try:
            target = self._output_target(
                controls.screenshot_path_selector.target(),
                ".png",
                "Screenshot file",
                controls.screenshot_naming_dropdown.get(),
            )
            if target is None:
                return
            self._remember_label()
            path = unique_path(target[0], ".png", target[1])
            path.parent.mkdir(parents=True, exist_ok=True)
            if not image.save(str(path)):
                raise OSError(f"Could not write {path}")
        except OSError as error:
            log.error(f"Could not save screenshot: {error}")
            return
        self.signals.print_html.emit(saved_path_html(path))
        self._show_save_paths()

    def _update_roi_view(self, rgb: np.ndarray) -> None:
        self.roi_view_image.update_view(
            rgb,
            same_colors=self.display_controls.roi_same_cmap_checkbox.get(),
            grid_lines=self._grid_lines,
            edge_numbers=self.display_controls.edge_numbers_checkbox.get(),
            ruler=self.display_controls.ruler_checkbox.get(),
        )

    def _update_profile_plots(self, profiles: Collection[str]):
        sample = self.shared.profiles.get()
        if sample is None:
            return ()
        (x1, y1, x2, y2), values = sample
        fit = self.shared.fit_result.get() if self.settings.fit_enabled else None
        model = None
        updated = profiles & values.keys()
        for key in updated:
            panel = self.profile_panels[key]
            shown_fit = offset = None
            if fit is not None and panel.show_fit.get():
                if model is None:
                    model = gaussian_image(fit, x1, y1, x2 - x1, y2 - y1)
                shown_fit = model
                offset = float(fit[6])
            horizontal, vertical = values[key]
            panel.show_profiles(
                horizontal, vertical, shown_fit, self._to_percent, offset
            )
        return updated

    def _load_camera_limits(self, camera: Camera | None) -> None:
        warning_checkbox = self.advanced_controls.disable_power_warning_checkbox
        warning_checkbox.setEnabled(camera is not None)
        warning_checkbox.set(camera is not None and not camera.power_warning_enabled)
        messages_checkbox = self.advanced_controls.disable_power_messages_checkbox
        messages_checkbox.setEnabled(camera is not None)
        messages_checkbox.set(camera is not None and not camera.power_messages_enabled)
        self.advanced_controls.max_power_selector.setEnabled(
            camera is not None and camera.power_warning_enabled
        )
        self._sync_display_modes()
        self._load_power_scale(camera)
        self._update_connect_button()
        self._sync_power_level()
        self._sync_bit_depths(camera)
        self.camera_controls.correction_interval_selector.setVisible(
            camera is not None and camera.supports_self_correction
        )
        if camera is None:
            self.dead_pixel_controls.update_label()
            return
        for name, selector in (
            ("max_power_allowed_percent", self.advanced_controls.max_power_selector),
            (
                "run_self_correction_every_s",
                self.camera_controls.correction_interval_selector,
            ),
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

    def _power_warning_enabled(self) -> bool:
        return self._camera is None or self._camera.power_warning_enabled

    def _set_power_warning_disabled(self, disabled: bool) -> None:
        camera = self._camera
        enabled = not disabled
        if camera is None or enabled == camera.power_warning_enabled:
            return
        warning_checkbox = self.advanced_controls.disable_power_warning_checkbox
        if disabled:
            answer = QMessageBox.question(
                self,
                "Disable high power banner?",
                "Disable the high power banner for this camera? Camaconda will remember "
                "this choice and stop alerting you about high power. The messages in "
                "the output are switched off separately.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if self._camera is not camera:
                return
            if answer != QMessageBox.StandardButton.Yes:
                warning_checkbox.set(False)
                return
        camera.power_warning_enabled = enabled
        try:
            save_camera_limits(camera)
        except OSError as error:
            camera.power_warning_enabled = disabled
            log.error(f"Could not save camera limits: {error}")
        self._load_camera_limits(camera)
        self._update_warning_banner(immediate=True)

    def _set_power_messages_disabled(self, disabled: bool) -> None:
        camera = self._camera
        if camera is None or disabled != camera.power_messages_enabled:
            return
        camera.power_messages_enabled = not disabled
        try:
            save_camera_limits(camera)
        except OSError as error:
            camera.power_messages_enabled = disabled
            self._load_camera_limits(camera)
            log.error(f"Could not save camera limits: {error}")

    def _update_window_title(self) -> None:
        camera = self._camera
        title = config.APP_NAME  # the camera is shown in the sidebar, not here
        folder = active_session()
        if folder is not None:
            title += f"   [SESSION — {folder.name}]"
        if camera is not None and camera.is_simulated:
            title += "   [NOT A REAL CAMERA]"
        if isinstance(camera, FileCamera):
            title += f"   [OFFLINE — {camera.path.name}]"
        self.setWindowTitle(title)

    def _load_camera_settings(self, camera: Camera | None) -> None:
        """Restore acquisition and calibration settings for this camera unit."""
        limit = self.camera_controls.max_fps_selector
        limit.setEnabled(camera is not None and not isinstance(camera, FileCamera))
        max_fps = 0
        self.camera_controls.pixel_size_selector.setEnabled(camera is not None)
        pixel = None
        if isinstance(camera, FileCamera):
            pixel = camera.pixel_size_um
        elif camera is not None:
            if camera.serial_number is None and not camera.is_simulated:
                log.info(
                    "[Info] No camera serial number. Preferences depend on the device path or source and may change after reconnecting."
                )
            pixel = self.camera_preferences.get(
                camera, "pixel_size_um", camera.pixel_size_um
            )
            max_fps = int(self.camera_preferences.get(camera, "max_fps", 0) or 0)
        limit.set(max(0, min(max_fps, limit.widget.maximum())))
        self.settings.camera_max_fps = limit.get()
        self.camera_controls.pixel_size_selector.set(
            pixel if pixel is not None else 0.0
        )
        self._set_pixel_size(self.camera_controls.pixel_size_selector.get() or None)
        self._toggle_ruler(self.display_controls.ruler_checkbox.get())
        if camera is None:
            for selector in (
                self.camera_controls.exposure_selector,
                self.camera_controls.gain_selector,
                self.status_exposure_selector,
            ):
                selector.set_slider_range(None)
                selector.setEnabled(False)
            self.settings.exposure = self.settings.gain = None
            return
        for name, selector, unit, limits in (
            (
                "exposure",
                self.camera_controls.exposure_selector,
                camera.exposure_unit,
                camera.exposure_limits(),
            ),
            (
                "gain",
                self.camera_controls.gain_selector,
                camera.gain_unit,
                camera.gain_limits(),
            ),
        ):
            selector.setEnabled(unit is not None)
            # exposure times: logarithmic (equal slider steps = equal factors); OpenCV's
            # exposure is already a log2 value
            logarithmic = name == "exposure" and unit != "OpenCV units"
            display_unit, divisor = (
                _exposure_display_units(unit) if name == "exposure" else (unit, 1.0)
            )
            display_limits = (
                (limits[0] / divisor, limits[1] / divisor) if limits and unit else None
            )
            if name == "exposure":
                self._configure_exposure_display(
                    display_unit,
                    display_limits,
                    divisor,
                    logarithmic,
                    camera.exposure_steps,
                )
            else:
                selector.set_slider_range(display_limits)
            label = selector.label
            if label is not None:
                label.setText(
                    f"Camera {name} [{display_unit}]"
                    if unit
                    else f"Camera {name} (n/a)"
                )
                if selector.slider is not None:
                    selector.slider.setAccessibleName(label.text())
                selector.widget.setAccessibleName(label.text())
            stored = (
                None
                if isinstance(camera, FileCamera)
                else self.camera_preferences.get(camera, name)
            )
            if isinstance(camera, PointGreyCamera) and limits is not None:
                if stored is None and name == "gain":
                    stored = 0.0
                if stored is not None:
                    stored = min(max(stored, limits[0]), limits[1])
            if name == "exposure" and stored is not None:
                stored = camera.nearest_exposure(stored)
            setattr(self.settings, name, stored)
            if stored is not None:
                selector.set(stored / divisor)
                if name == "exposure":
                    self.status_exposure_selector.set(stored / divisor)
            elif name == "exposure" and unit is not None:
                self._start_with_minimum_exposure(camera)
        self.dead_pixel_controls.update_label()
        self._sync_power_level()

    def _start_with_minimum_exposure(self, camera: Camera) -> None:
        """First time this camera is seen: shortest exposure (safe for the sensor)."""
        minimum = camera.minimum_exposure()
        if minimum is None:
            return
        self._set_native_exposure(minimum)  # also remembers it
        unit, divisor = _exposure_display_units(camera.exposure_unit)
        log.info(
            f"First time with {camera.type_name}: camera exposure set to its minimum "
            f"({minimum / divisor:g} {unit})."
        )

    def _on_max_fps_change(self, value: int) -> None:
        if self._camera is not None and not isinstance(self._camera, FileCamera):
            self.settings.camera_max_fps = value
            self.camera_preferences.set(self._camera, "max_fps", value)

    def _on_pixel_size_change(self, value: float) -> None:
        self._set_pixel_size(float(value) or None)
        self.metrics_loop.request_reset()
        if self._camera is not None and not isinstance(self._camera, FileCamera):
            self.camera_preferences.set(self._camera, "pixel_size_um", value)
        if self._ui_built:
            self._toggle_ruler(self.display_controls.ruler_checkbox.get())

    def _set_pixel_size(self, pixel_size: float | None) -> None:
        changed = self.settings.pixel_size_um != pixel_size
        if changed and self._ui_built and self.stability_panel.run.running:
            log.log(PROBLEM, "Long-term run stopped because the pixel size changed")
            self.stability_panel.stop()
        self.settings.pixel_size_um = pixel_size
        self.image_view.set_pixel_size(pixel_size)
        if changed and self.settings.fit_width_limit_unit == "µm":
            self._invalidate_fit()
        if self._ui_built:
            self.fit_controls.sync_width_controls()
        if changed and self._ui_built:
            self.m2_panel.refresh()

    def _sync_bit_depths(self, camera: Camera | None) -> None:
        """Offer the bit depths of ``camera``, if it has several."""
        depths = camera.bit_depths if camera is not None else ()
        dropdown = self.camera_controls.bit_depth_dropdown
        dropdown.setVisible(len(depths) > 1)
        if camera is None or len(depths) < 2:
            return
        dropdown.set_values(f"{bits} bit" for bits in depths)
        dropdown.set(f"{camera.choose_bit_depth(depths)} bit")

    def _on_bit_depth_selected(self, text: str) -> None:
        bits = int(text.split()[0]) if text else self.settings.bit_depth
        if bits == self.settings.bit_depth:
            return
        self.settings.bit_depth = bits
        self.gui_state.setValue(BIT_DEPTH_STATE.format(self.settings.source), bits)
        self._set_background_subtraction(False)
        self._restore_background_on_connect = False
        self.acquisition.request_reconnect()

    def _configure_exposure_display(
        self,
        unit: str | None,
        limits: tuple[float, float] | None,
        divisor: float,
        logarithmic: bool,
        steps: int | None = None,
    ) -> None:
        bottom = self.status_exposure_selector
        bottom.setEnabled(unit is not None)
        bottom.setToolTip(f"Camera exposure [{unit}]" if unit else "")
        for selector in (self.camera_controls.exposure_selector, bottom):
            with QSignalBlocker(selector.widget):
                selector.widget.setDecimals(5 if unit == "ms" else 2)
                selector.widget.setSingleStep(1 / divisor)
                selector.set_minimum(-1e6 / divisor)
                selector.set_maximum(1e7 / divisor)
            selector.set_slider_range(limits, logarithmic, steps)

    def _set_native_exposure(self, value: float) -> None:
        unit = self._camera.exposure_unit if self._camera is not None else None
        _, divisor = _exposure_display_units(unit)
        selector = self.camera_controls.exposure_selector
        selector.set(value / divisor)
        self._on_camera_control("exposure", selector.get() * divisor)

    def _on_exposure_change(self, displayed_value: float) -> None:
        unit = self._camera.exposure_unit if self._camera is not None else None
        _, divisor = _exposure_display_units(unit)
        self._on_camera_control("exposure", displayed_value * divisor)

    def _average_controls(self) -> dict[str, IntSelector]:
        return {
            "camera_average_frames": self.camera_controls.camera_avg_selector,
            "metrics_average_frames": self.metrics_controls.metrics_avg_selector,
            "analysis_average_frames": self.fit_controls.analysis_avg_selector,
        }

    def _reset_large_averages(self, lengths: tuple[int, int, int]) -> None:
        controls = self._average_controls()
        if tuple(getattr(self.settings, k) for k in controls) != lengths:
            return
        log.log(
            PROBLEM,
            "Averaging exceeds the live memory budget at this resolution. Resetting camera, Metrics and fit averaging to one frame.",
        )
        for name, selector in controls.items():
            setattr(self.settings, name, 1)
            selector.set(1)
        self._invalidate_fit()

    def _set_average(self, name: str, value: int) -> None:
        previous = getattr(self.settings, name)
        if previous == value:
            return
        frame = self.acquisition.frame_info
        if frame is not None and value > previous:
            controls = self._average_controls()
            camera, metrics, fit = (
                value if k == name else getattr(self.settings, k) for k in controls
            )
            required = averaging_bytes(
                prod(frame.shape),
                np.dtype(frame.dtype),
                (camera, metrics, fit),
                corrected=self.settings.subtract_background
                or self.settings.two_photon_correction,
            )
            if required > config.RECORDING_AVERAGE_BYTES:
                controls[name].set(previous)
                log.log(
                    PROBLEM,
                    f"Combined live averaging needs up to {required / 1024**2:.1f} MiB. Limit is {config.RECORDING_AVERAGE_BYTES / 1024**2:g} MiB. Reduce the frame counts.",
                )
                return
        setattr(self.settings, name, value)
        if name == "analysis_average_frames":
            self._invalidate_fit()

    def _on_camera_control(self, name: str, value: float) -> None:
        """Exposure/gain: the camera thread sends it to the camera."""
        if name == "exposure" and self._camera is not None:
            value = self._camera.nearest_exposure(value)
        setattr(self.settings, name, float(value))
        if name == "exposure":
            unit = self._camera.exposure_unit if self._camera is not None else None
            _, divisor = _exposure_display_units(unit)
            self.camera_controls.exposure_selector.set(value / divisor)
            self.status_exposure_selector.set(value / divisor)
            self._update_bar_exposure_hint(not self.status_exposure_selector.isHidden())
        if self._camera is not None:
            self.camera_preferences.set(self._camera, name, value)

    def _make_digital_gain_selector(self, *, inline: bool = False) -> FloatSelector:
        selector = FloatSelector(
            None,
            start_value=self.settings.digital_gain,
            min_float=0.01,  # the smallest positive value with two decimals
            max_float=1e6,
            step=0.1,
            label="Gain" if inline else "Visual gain",
            label_pos="left" if inline else "top",
            restore_closed_state=not inline,
            compact=inline,
        )
        # With two decimals, each logarithmic step must move at least 0.01 at 1×.
        slider = selector.add_slider(steps=100, inline=inline)
        selector.add_step_buttons()
        selector.set_slider_range((1.0, 5.0), logarithmic=True)
        slider.setAccessibleName("Visual gain")
        selector.widget.setAccessibleName("Visual gain")
        selector.setToolTip(
            "Brightens the display. At 2×, half the signal range reaches the highest color. Measurements and raw data stay unchanged."
        )
        selector.trigger_function = self._on_digital_gain_change
        return selector

    def _on_digital_gain_change(self, value: float) -> None:
        self.settings.digital_gain = value
        for selector in (
            self.display_controls.digital_gain_selector,
            self.status_digital_gain_selector,
        ):
            if selector.get() != value:
                selector.set(value)

    def _on_source_selected(self, key: str) -> None:
        if key.startswith(FILE_PREFIX):
            return
        source = self._camera_sources.get(key)
        if source is not None and source.confirm_pairing:
            preference = f"camera/pairings/{key}"
            if not self.gui_state.value(preference, False, type=bool):
                answer = QMessageBox.question(
                    self,
                    "Confirm camera pairing",
                    f"{source.description}?\nConfirm only if both belong to the same camera. "
                    + (
                        "No port serial available. Confirm again next time."
                        if "::" in key
                        else "This pairing will be remembered."
                    ),
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No,
                )
                if answer != QMessageBox.StandardButton.Yes:
                    self.camera_controls.source_dropdown.set(self.settings.source)
                    self.camera_controls.source_dropdown.forget_last_trigger()
                    return
                if "::" not in key:
                    self.gui_state.setValue(preference, True)
        if source is not None and source.install_packages:
            # an "Install support" entry: keep the current camera, offer the install
            self.camera_controls.source_dropdown.set(self.settings.source)
            self.camera_controls.source_dropdown.forget_last_trigger()
            self._install_packages(
                source.install_packages, _camera_install_note(source)
            )
            return
        if source is not None and source.setup_for:
            self.camera_controls.source_dropdown.set(self.settings.source)
            self.camera_controls.source_dropdown.forget_last_trigger()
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
            f"{type_name} cameras need software that can't be installed from here: "
            f"{cls.missing_software()}."
        )
        python = f"{sys.version_info.major}.{sys.version_info.minor}"
        box.setInformativeText(
            _with_links(
                (cls.setup_steps or "Install it from the manufacturer's website.")
                + (
                    f"\n\nCamaconda runs Python {python} (cp{python.replace('.', '')})."
                    if cls.not_synced_wheels
                    else "\n\nThen restart Camaconda; the camera appears in the dropdown."
                )
            )
        )
        download = (
            box.addButton("Open Download Page", QMessageBox.ButtonRole.ActionRole)
            if cls.setup_url
            else None
        )
        sdk_button = (
            box.addButton("Open SDK Folder", QMessageBox.ButtonRole.ActionRole)
            if cls.not_synced_wheels and not config.COMPILED
            else None
        )
        # the single .exe has its files in a temporary folder
        settings_button = (
            None
            if config.COMPILED
            else box.addButton(
                "Open Settings Folder", QMessageBox.ButtonRole.ActionRole
            )
        )
        box.addButton(QMessageBox.StandardButton.Close)
        box.exec()
        clicked = box.clickedButton()
        if download is not None and clicked is download:
            QDesktopServices.openUrl(QUrl(cls.setup_url))
        elif sdk_button is not None and clicked is sdk_button:
            sdk_folder = cls.not_synced_sdk_folder()
            # git-ignored, so a fresh checkout doesn't have it
            sdk_folder.mkdir(exist_ok=True)
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(sdk_folder)))
        elif settings_button is not None and clicked is settings_button:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    def _install_packages(self, packages: Iterable[str], note: str) -> None:
        """Ask, then pip-install ``packages`` into this Python in the background."""
        if self.package_installer.running:
            log.log(PROBLEM, "Another package installation is still running")
            return
        command = install_description(tuple(packages))
        answer = QMessageBox.question(
            self,
            "Install Python packages",
            _with_links(
                f"Install {', '.join(packages)} for {note}\n\n"
                f"This runs (needs internet access):\n{command}"
            ),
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
            log.info(f"Installed {names}. Restart Camaconda to use the 3D tab.")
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
            self.camera_controls.bg_checkbox.setEnabled(False)
            self.status_bg_checkbox.setEnabled(False)

    def _set_background_subtraction(self, enabled: bool) -> None:
        self.camera_controls.bg_checkbox.set(enabled)
        self.status_bg_checkbox.set(enabled)
        self.settings.subtract_background = enabled
        if not self.gui_state.do_not_save_on_next_close:
            self.gui_state.setValue("value/subtract_background", enabled)

    def _on_colormap_mode_change(self, value: int | None) -> None:
        mode = ColormapMode(value or 0)
        custom = mode == ColormapMode.CUSTOM
        for widget in (
            self.display_controls.cmap_min_selector,
            self.display_controls.cmap_max_selector,
        ):
            widget.setEnabled(custom)
        self._on_custom_range_change()
        self.settings.colormap_mode = mode

    def _on_custom_range_change(self):
        self.settings.colormap_custom_percent = (
            float(self.display_controls.cmap_min_selector.get()),
            float(self.display_controls.cmap_max_selector.get()),
        )

    def _use_current_range(self, *, roi: bool = False) -> None:
        status = self._last_status
        image_range = status.roi_range_percent if roi else status.image_range_percent
        if image_range is not None:
            self.display_controls.cmap_min_selector.set(image_range[0])
            self.display_controls.cmap_max_selector.set(image_range[1])
        self.display_controls.cmap_radio.set_and_trigger(ColormapMode.CUSTOM)

    def _set_image_overlay(self, key: str, visible: bool) -> None:
        """Switch an image annotation (a ``Settings`` flag) on or off."""
        setattr(self.settings, key, visible)
        self._sync_fit_demand()  # the fit crosshair needs the fit

    def _toggle_x_marker(self, state: bool) -> None:
        self.image_view.set_x_marker_visible(state)

    def _toggle_ruler(self, state: bool) -> None:
        self.image_view.set_ruler(state, self.settings.pixel_size_um)

    def _set_grid_lines(self, value: int) -> None:
        self._grid_lines = max(0, value)
        self.image_view.set_grid_line_count(self._grid_lines)

    def _on_snapshot_click(self) -> None:
        if not self.acquisition.camera.connected:
            log.log(PROBLEM, "Connect a camera first")
            return
        if not self.status_snapshot_button.widget.isEnabled():
            return
        fmt = next(
            f
            for f in SnapshotFormat
            if f.label == self.save_controls.snapshot_format_dropdown.get()
        )
        target = self._output_target(
            self.save_controls.snapshot_path_selector.target(),
            fmt.ending,
            "Snapshot file",
            also=fmt.endings[1:],
        )
        if target is None:
            return
        base, overwrite = target
        self._remember_label()
        self._set_operation_active("snapshot", True)
        started = False
        try:
            if self.save_controls.screenshot_checkbox.get():
                self._on_screenshot_click()
            self.acquisition.request_snapshot(
                base,
                fmt,
                1,  # replaced by the time below
                overwrite,
                seconds=self.save_controls.snapshot_seconds_selector.get(),
            )
            self.save_controls.snapshot_button.start_running_appearance(
                "Saving Snapshot..."
            )
            self.status_snapshot_button.start_running_appearance("")
            started = True
        finally:
            if not started:
                self._set_operation_active("snapshot", False)

    def _on_take_background_click(self):
        self._start_background_capture()

    def _start_background_capture(self):
        if isinstance(self._camera, FileCamera):
            return False
        if self._background_request is not None:
            return True
        request = self.acquisition.request_background(
            self.camera_controls.bg_seconds_selector.get()
        )
        if request is None:
            log.log(PROBLEM, "Connect a camera first")
            return False
        self._background_request = request
        self._set_operation_active("background", True)
        self.camera_controls.take_bg_button.start_running_appearance(
            "Saving Background..."
        )
        self.status_bg_button.start_running_appearance("BG")
        return True

    @Slot(object, bool)
    def _on_background_finished(self, request: BackgroundRequest, saved: bool) -> None:
        if request is not self._background_request:
            return
        self._background_request = None
        self._set_operation_active("background", False)
        self.camera_controls.take_bg_button.stop_running_appearance()
        self.status_bg_button.stop_running_appearance()
        if self._enable_after_background:
            self._enable_after_background = False
            self.camera_controls.bg_checkbox.setEnabled(True)
            self.status_bg_checkbox.setEnabled(True)
            camera = self.acquisition.camera
            self._set_background_subtraction(
                saved
                and camera.camera is request.camera
                and camera.source == self.settings.source
            )

    def _on_record_click(self):
        self._toggle_recording()

    def _toggle_recording(self, max_seconds: float | None = None) -> bool:
        """Start or stop recording; True if a recording started.

        ``max_seconds``: length limit; None uses Capture → Recording's, 0 none.
        """
        if isinstance(self._camera, FileCamera):
            return False
        recorder = self.acquisition.recorder
        if recorder.is_recording:
            recorder.stop(wait=False)
            if recorder.is_finishing:
                self.save_controls.record_button.widget.setText(
                    "Finishing recording..."
                )
            return False
        if "recording" in self._active_operations:
            return False  # The writer still has queued frames to finish.
        if not self.acquisition.camera.connected:
            log.log(PROBLEM, "Connect a camera first")
            return False
        fmt = next(
            f
            for f in RecordingFormat
            if f.label == self.save_controls.record_format_dropdown.get()
        )
        controls = self.save_controls
        target = self._output_target(
            controls.record_path_selector.target(),
            fmt.ending,
            "Recording file",
            controls.record_naming_dropdown.get(),
            also=fmt.companions,
        )
        if target is None:
            return False
        base, overwrite = target
        self._remember_label()
        fps = self.acquisition.fps or 30.0
        if self.settings.camera_max_fps:
            fps = min(fps, self.settings.camera_max_fps)
        average_frames = max(1, round(controls.record_average_selector.get() * fps))
        frame = self.shared.diff_frame.get()
        if frame is not None and frame.raw is not None:
            reason = recording_memory_error(frame.raw, fmt, average_frames)
            if reason:
                log.log(PROBLEM, reason)
                return False
        path = recorder.start(
            base,
            fmt,
            self.shared.power_scale.get(),
            fps,
            max_seconds=max_seconds
            if max_seconds is not None
            else controls.record_seconds_selector.get(),
            every_nth=controls.record_every_selector.get(),
            overwrite=overwrite,
            info=self.acquisition.snapshot_info(),
            signature=self.acquisition.recording_signature,
            average_frames=average_frames,
        )
        self._set_operation_active("recording", True)
        log.info(f"Recording to {path.name} ...")
        self.save_controls.record_button.widget.setText("Stop Recording (Ctrl+R)")
        self._update_activity()
        self.save_controls.record_button.widget.setStyleSheet(
            "QPushButton { color: #e5484d; font-weight: 700; }"
        )
        return True

    @Slot(str)
    def _on_action_finished(self, action: str) -> None:
        self._set_operation_active(action, False)
        if action == "snapshot":
            self.save_controls.snapshot_button.stop_running_appearance()
            self.status_snapshot_button.stop_running_appearance()
            self._show_save_paths()  # the next number
        elif action == "recording":
            self._recording_for_run = None
            self._show_save_paths()
            self.save_controls.record_button.widget.setText("Start Recording (Ctrl+R)")
            self._update_activity()
            self.save_controls.record_button.widget.setStyleSheet("")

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
        """Show the signal/disconnect banner; hide it once the cause is gone a while.

        ``immediate``: hide without waiting (a camera was chosen or disconnected).
        """
        value = self._last_status.max_percent
        limit = (
            self._camera.max_power_allowed_percent
            if self._camera
            else Camera.max_power_allowed_percent
        )
        warning_enabled = self._power_warning_enabled()
        # the window turns red whenever the red banner is due
        high_power = (
            warning_enabled
            and self._disconnected_source is None
            and (
                self.advanced_controls.simulate_warning_checkbox.get()
                or (value is not None and (value >= 100 or value > limit))
            )
        )
        if high_power != self._saturation_tint:
            self._saturation_tint = high_power
            palette = QPalette()
            if high_power:
                palette.setColor(QPalette.ColorRole.Window, QColor("#a32828"))
            central = self.centralWidget()
            if central is not None:
                central.setPalette(palette)
                central.setAutoFillBackground(high_power)
        if self._disconnected_source is not None:
            self.set_banner_colors("#e8a100", "#151515")
            self.set_banner_text("CAMERA DISCONNECTED")
        elif high_power:
            self.set_banner_colors("#ff0000", "#ffffff")
            shown = f"{value:.1f}%" if value is not None else "(simulated)"
            self.set_banner_text(f"HIGH POWER! {shown}")
        else:
            # brief dips below the limit must not make the banner flicker
            now = time.perf_counter()
            if self._banner_clear_since is None:
                self._banner_clear_since = now
            waited = now - self._banner_clear_since
            if immediate or not warning_enabled or waited >= config.BANNER_HOLD_S:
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

    def _on_view_moved(self) -> None:
        self._mark_layout_interaction()
        self._view_moving_until = self._layout_interaction_deadline

    def _ui_interaction_active(self):
        return (
            self.image_view.roi.is_interacting()
            or any(marker.is_interacting() for marker in self.image_view.markers)
            or (time.perf_counter() < self._layout_interaction_deadline)
            # keep the GUI thread free for the 3D view while it is dragged
            or self.height_map_panel.dragging
        )

    def _to_percent(self, raw: ArrayLike) -> np.ndarray:
        scale = self.shared.power_scale.get()
        return scale.to_percent(raw, self.shared.background_subtracted.get())


def _with_links(text: str) -> str:
    """Plain text as HTML, with its web addresses as links."""
    shown = html.escape(text, quote=False).replace("\n", "<br>")
    return re.sub(r"https://[^\s<]+", r'<a href="\g<0>">\g<0></a>', shown)


def _camera_install_note(source: Source) -> str:
    """Which camera types the install is for and what vendor software they also need."""
    packages = set(source.install_packages)
    types = [
        cls
        for cls in camera_types()
        if packages
        & {package for _module, package in cls.pip_requirements}.union(
            cls.missing_packages()  # includes wheels from not_synced_sdk
        )
    ]
    note = ", ".join(cls.type_name for cls in types) or "cameras"
    vendor = [
        f"{cls.type_name}: {getattr(cls, 'install_hint', '') or 'driver'}"
        + (f" ({cls.setup_url})" if cls.setup_url else "")
        + (f"\n{cls.setup_steps}" if cls.setup_steps else "")
        for cls in types
        if cls.setup_steps
        or getattr(cls, "install_hint", "")
        not in ("", f"pip install {' '.join(packages)}")
    ]
    if vendor:
        note += ".\n\nThe vendor software must be installed too:\n\n" + "\n\n".join(
            vendor
        )
    else:
        note += "."
    return note


# --- Private helpers ---

# panels that show the full image's scene (the image view itself and its previews)
_SCENE_DOCKS = ("full",)


def _remembers_view(camera: Camera | None) -> bool:
    return camera is not None and not isinstance(camera, FileCamera)


def _exposure_display_units(camera_unit: str | None) -> tuple[str | None, float]:
    return ("ms", 1000.0) if camera_unit == "µs" else (camera_unit, 1.0)


def _fraction_or_none(percent: object) -> float | None:
    """Saved percent (0..100) as a fraction of the signal bar; None if invalid."""
    if percent is None:
        return None
    try:
        value = float(str(percent))
    except ValueError:
        return None
    return min(1.0, max(0.0, value / 100)) if isfinite(value) else None


def _snapshot_icon(color: QColor) -> QIcon:
    # drawn on a 16 px grid at 4x: stays sharp when the bottom bar font is larger
    pixmap = QPixmap(64, 64)
    pixmap.fill(Qt.GlobalColor.transparent)
    with QPainter(pixmap) as painter:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.scale(4, 4)
        painter.setPen(QPen(color, 1.3))
        painter.drawRoundedRect(QRectF(1.5, 5, 13, 9), 1.5, 1.5)
        painter.drawEllipse(QRectF(5.5, 7, 5, 5))
        painter.drawLine(5, 3, 10, 3)
    return QIcon(pixmap)


def _folder_icon(color: QColor) -> QIcon:
    pixmap = QPixmap(64, 64)
    pixmap.fill(Qt.GlobalColor.transparent)
    with QPainter(pixmap) as painter:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.scale(4, 4)
        painter.setPen(QPen(color, 1.3))
        corners = ((1.5, 13), (1.5, 3.5), (6, 3.5), (7.5, 5.5), (14.5, 5.5), (14.5, 13))
        painter.drawPolygon(QPolygonF([QPointF(x, y) for x, y in corners]))
    return QIcon(pixmap)


def _record_icon(color: QColor) -> QIcon:
    """A video camera: body with a lens cone to the right."""
    pixmap = QPixmap(64, 64)
    pixmap.fill(Qt.GlobalColor.transparent)
    with QPainter(pixmap) as painter:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.scale(4, 4)
        painter.setPen(QPen(color, 1.3))
        painter.drawRoundedRect(QRectF(1, 4.5, 9.5, 7), 1.5, 1.5)
        painter.drawPolygon(
            QPolygonF([QPointF(10.5, 8), QPointF(15, 5), QPointF(15, 11)])
        )
    return QIcon(pixmap)


def _stop_icon() -> QIcon:
    """A red square, as on a camera's stop button."""
    pixmap = QPixmap(64, 64)
    pixmap.fill(Qt.GlobalColor.transparent)
    with QPainter(pixmap) as painter:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#e5484d"))
        painter.drawRoundedRect(QRectF(10, 10, 44, 44), 6, 6)
    return QIcon(pixmap)


def _redraw_period(fps: float | None) -> float:
    return 1 / fps if fps else 0.0
