"""The main window: sidebar settings, live image, signal bar, and analysis tabs."""

import logging
import time
from collections.abc import Callable, Iterable
from functools import partial
from math import isfinite
from pathlib import Path

from cameras import Camera, Source
from cameras.file_source import FileCamera
from pyapp.DONT_CHANGE.toolkit.docks import DockWorkspace
from pyapp.DONT_CHANGE.toolkit.image_window import ImageWindow
from pyapp.DONT_CHANGE.toolkit.item_order import complete_order, edit_item_order
from pyapp.DONT_CHANGE.toolkit.log import PROBLEM
from pyapp.DONT_CHANGE.toolkit.recent_settings import ImportantSettings, RecentSettings
from pyapp.DONT_CHANGE.toolkit.saved_profile import SavedProfile
from pyapp.DONT_CHANGE.toolkit.sidebar import CollapsibleSection
from pyapp.DONT_CHANGE.toolkit.threads import LoopThread
from PySide6.QtCore import QEvent, QLocale, QObject, QPoint, Qt, QTimer, QUrl
from PySide6.QtGui import (
    QAction,
    QCloseEvent,
    QDesktopServices,
    QKeySequence,
    QMoveEvent,
    QPixmap,
    QResizeEvent,
)
from PySide6.QtWidgets import (
    QApplication,
    QBoxLayout,
    QDockWidget,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QSplitter,
    QStyle,
    QSystemTrayIcon,
    QToolButton,
    QWidget,
)
from src import config
from src.analysis.processing import COLORMAPS
from src.core.acquisition import AcquisitionLoop
from src.core.capture_requests import BackgroundRequest
from src.core.fit_loop import FitLoop
from src.core.metrics_loop import MetricsLoop
from src.core.packages import PackageInstaller
from src.core.state import AppSignals, Settings, SharedData, Status
from src.gui.bottom_bar import BOTTOM_READOUTS
from src.gui.camera_chooser import CameraChooser
from src.gui.camera_preferences import CameraPreferences
from src.gui.camera_test import CameraTestDialog
from src.gui.feedback import open_issue_page
from src.gui.image_view import THEME_REFRESH_EVENT_TYPES, ImageView
from src.gui.panels.alignment import AlignmentPanel
from src.gui.panels.diff import DiffPanel
from src.gui.panels.height_map import HeightMapPanel
from src.gui.panels.live_plot import PLOT_HELP, LazyPlotPanel, LivePlot
from src.gui.panels.m2 import M2Panel
from src.gui.panels.metrics import MetricsTimePlots
from src.gui.panels.profile import ProfilePanel
from src.gui.panels.roi_view import RoiView
from src.gui.panels.stability import StabilityPanel
from src.gui.per_camera import copy_hover_text
from src.gui.performance_test import PerformanceTestDialog
from src.gui.plot_menus import PlotMenus
from src.gui.power_column import PowerColumn
from src.gui.readiness import ReadinessDialog
from src.gui.saved_state import CamacondaStateStore, open_saved_profile
from src.gui.sidebar.active_modes import ActiveModes
from src.gui.sidebar.advanced import AdvancedControls
from src.gui.sidebar.bottom_bar import BarControls
from src.gui.sidebar.camera import CameraControls
from src.gui.sidebar.dead_pixels import DeadPixelControls
from src.gui.sidebar.display import DisplayControls
from src.gui.sidebar.fit import FitControls
from src.gui.sidebar.metrics import MetricsControls
from src.gui.sidebar.performance import PerformanceControls
from src.gui.sidebar.saving import SaveControls, SavePathSelector
from src.gui.warning_banner import WarningBanner
from src.gui.window.bars import Bars
from src.gui.window.camera import CameraManager
from src.gui.window.camera_view import FULL_IMAGE_TITLE, CameraViews
from src.gui.window.capture import Captures
from src.gui.window.display import SCENE_DOCKS, Drawing
from src.gui.window.status import StatusReports

log = logging.getLogger(__name__)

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
        # Qt rolls down a picture of an opening list, then shows an empty frame before
        # the real list: it seems to open twice. Remove this with launcher 2.6.0: its lists
        # fade in (then use its PopupComboBox in label_field.py too).
        QApplication.setEffectEnabled(Qt.UIEffect.UI_AnimateCombo, False)
        # QObjects of the GUI thread: the worker threads' signals reach them queued
        self.bars = Bars(self)
        self.camera_manager = CameraManager(self)
        self.camera_views = CameraViews(self)
        self.drawing = Drawing(self)
        self.captures = Captures(self)
        self.status_reports = StatusReports(self)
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
        self.package_installer.finished.connect(
            self.camera_manager.on_packages_installed
        )
        self._active_operations: set[str] = set()
        self._quality: tuple[str, str] | None = None  # short text, details
        self._always_awake = False  # the user's choice, also without an operation
        self._awake_requested = False
        self._camera: Camera | None = None
        self._readiness_dialog: ReadinessDialog | None = None  # made when first opened
        self._report_dialog: CameraTestDialog | PerformanceTestDialog | None = None
        self._camera_sources: dict[str, Source] = {}
        self._disconnected_source: str | None = None
        self._last_status = Status()
        self._last_frame_id: int | None = None  # the analyzed frame last repainted
        self._next_image_update = 0.0  # time.perf_counter(), see display_max_fps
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
        image_view.set_message_shown(True)  # until the first camera image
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
        self._colormap_history_timer.timeout.connect(
            self.drawing.commit_recent_colormap
        )
        self.image_view = image_view  # same widget as self.image, with its real type
        self.signals.status.connect(self.status_reports.on_status)
        self.signals.averaging_over_budget.connect(
            self.camera_manager.reset_large_averages
        )
        self.signals.camera_run_reminder.connect(self.status_reports.notify_camera_run)
        self.signals.power_saturated.connect(self.status_reports.notify_saturation)
        self.signals.source_changed.connect(self.camera_manager.on_source_changed)
        self.signals.connection_lost.connect(self.camera_manager.on_connection_lost)
        self.signals.action_finished.connect(self.captures.on_action_finished)
        self.signals.snapshot_saved.connect(image_view.flash)
        self.signals.background_finished.connect(self.captures.on_background_finished)
        self.signals.background_switched_off.connect(
            lambda: self.captures.set_background_subtraction(False)
        )
        self._restore_background_on_connect = str(
            self.gui_state.value("value/subtract_background", False)
        ).lower() in ("true", "1")
        self.signals.print_html.connect(self.status_reports.print_html)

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
        self._banner_timer.timeout.connect(self.status_reports.update_warning_banner)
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
        self.mode_banner = self.status_reports.build_mode_banner()
        self._build_sidebar()
        self._build_docks(config.CAMERA_DATA_DIR / "diff-reference.tiff")
        self._build_shortcuts()
        self.bars.build_status_bar()
        self._finish_build()
        self.camera_manager.update_connect_button()
        self.camera_chooser = CameraChooser(
            self.camera_controls.source_dropdown, self.image_view
        )
        self.camera_manager.restore_camera_selection()

        # some camera SDKs can't be searched and opened at the same time
        self._camera_waits = self.camera_manager.searching
        self.threads = [
            LoopThread(self.acquisition.step, start_running=not self._camera_waits),
            LoopThread(self.fit_loop.step),
            LoopThread(self.metrics_loop.step),
        ]
        if self._camera_waits:
            self.camera_manager.search_finished.connect(self._start_camera)
            QTimer.singleShot(
                config.CAMERA_SEARCH_WAIT_MS, self, self._start_camera_during_search
            )
        self._last_profile_plot_t = {}
        self._last_height_map_t = 0.0
        for splitter in self.findChildren(QSplitter):
            splitter.splitterMoved.connect(self._mark_layout_interaction)
        # scrolling the settings: the side panels redraw less meanwhile, so the
        # scrolling stays smooth while busy plots (Metrics) are shown
        self.sidebar.verticalScrollBar().valueChanged.connect(self._on_view_moved)
        # dragging a dock separator resizes docks without a splitter signal
        for dock in self.docks.values():
            dock.installEventFilter(self)
        self.sidebar.column.installEventFilter(self)  # bottom bar message on/off
        self.image_view.pixel_ctrl_clicked.connect(
            self.dead_pixel_controls.toggle_pixel
        )
        self.image_view.distance_measured.connect(self.bars.on_distance_measured)
        # side panels redraw less often meanwhile, so the image follows the mouse
        self.image_view.view_moved.connect(self._on_view_moved)
        self.image_view.measure_mode_changed.connect(self.bars.on_measure_mode_changed)
        self.image_view.context_menu_requested.connect(self.plot_menus.show_image_menu)
        self.power_bar.progress.level_moved.connect(
            self.status_reports.on_power_arrow_moved
        )
        self._sync_all()

    def _start_camera(self) -> None:
        """Let the camera thread connect, once the first search is over."""
        if self._camera_waits:
            self._camera_waits = False
            self.threads[0].start()

    def _start_camera_during_search(self) -> None:
        if self._camera_waits:
            log.log(
                PROBLEM,
                "The search for cameras takes longer than usual. Connecting meanwhile.",
            )
            self._start_camera()

    # --- Building ---

    def _build_power_column(self) -> PowerColumn:
        column = PowerColumn(self.status_reports.reset_peak_hold)
        self.power_bar = column.bar
        self.power_label = column.value_label
        column.bar.progress.level_changed.connect(
            self.status_reports.on_power_level_dragged
        )
        column.setToolTip(
            "Brightest pixel. Double click or right click: reset the red peak line"
        )
        return column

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
            self.captures.show_dead_pixel_preview,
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
            selector.values = self.captures.placeholder_values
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
            selector.preview = partial(self.captures.preview_target, selector, naming)
            naming.widget.currentTextChanged.connect(selector.show_target)
        save.snapshot_format_dropdown.widget.currentTextChanged.connect(
            save.snapshot_path_selector.show_target
        )
        save.record_format_dropdown.widget.currentTextChanged.connect(
            save.record_path_selector.show_target
        )
        self.performance = PerformanceControls(self)
        self.advanced_controls = AdvancedControls(self)
        self.camera_views.mark_camera_settings()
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
        self.important = ImportantSettings(self.gui_state, IMPORTANT_SETTINGS)
        self.important.choose_button.hide()  # it is under Advanced instead
        self.important.section.toggle.setToolTip(
            "Settings you need often, copied from the sections below. "
            "Choose them under Advanced → Interface → Important settings."
        )
        self.recently_used = RecentSettings(
            self.gui_state, self.advanced_controls.recent_settings_count.get()
        )
        self.important.on_copy = copy_hover_text
        self.recently_used.on_copy = copy_hover_text
        # copies of the modes that change what the image shows, on top while on
        self.active_modes = ActiveModes(
            (
                self.camera_controls.two_photon_checkbox,
                self.display_controls.log_colors_checkbox,
            )
        )
        self.sidebar.add(
            self.active_modes.section,
            self.important.section,
            self.recently_used.section,
            *sections,
        )
        self._sidebar_sections = {
            section.title: section
            for section in (
                self.important.section,
                self.recently_used.section,
                *sections,
            )
        }
        self.sidebar.set_unsearched(self.recently_used.section)  # only copies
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
            partial(self.status_reports.set_operation_active, "diff_reference"),
        )

        self._visible_docks = set()
        self.profile_panels = {
            key: ProfilePanel(
                key, self.drawing.sync_fit_demand, self._sync_profile_averages
            )
            for key in ("profile", "profile_max")
        }

        self.roi_metrics_plot_widget = MetricsTimePlots(
            self.metrics_controls.metrics_seconds_selector,
            self.drawing.on_metrics_background_change,
        )
        self.stability_panel = StabilityPanel(self.metrics_loop)
        self.stability_panel.sample_every = self.metrics_controls.run_every_selector.get
        self.stability_panel.output_target = self.captures.run_target
        self.stability_panel.activity_changed.connect(
            partial(self.status_reports.set_operation_active, "stability")
        )
        # choices made during a run apply once it has finished
        self.stability_panel.activity_changed.connect(
            self.captures.on_stability_activity
        )
        self.stability_panel.files_finished.connect(self.captures.show_save_paths)
        self.m2_panel = M2Panel(self.settings, self.acquisition)
        self.height_map_panel = HeightMapPanel(self.drawing.sync_fit_demand)
        self.height_map_panel.install_requested.connect(
            lambda: self.camera_manager.install_packages(
                ("PyOpenGL",), "the 3D tab. Restart Camaconda afterwards."
            )
        )
        self.alignment_panel = AlignmentPanel(
            self.settings,
            self.shared,
            load_target=self.camera_views.load_alignment_target,
            save_target=self.camera_views.save_alignment_target,
            target_scope=lambda: (self._camera, self.camera_views.orientation_key()),
            marker_position=lambda: self.camera_views.marker_position(
                self.image_view.x_marker
            ),
            on_source_change=self.drawing.sync_fit_demand,
        )
        self.plot_menus = PlotMenus(self)
        self.plot_menus.install()

        self.workspace = DockWorkspace()
        self.workspace.setObjectName("dock_workspace")
        # the saved layout is restored after the ROI mode and may show the ROI View
        self.workspace.layout_restored.connect(
            lambda: self.camera_views.set_roi_mode(
                self.display_controls.roi_mode_radio.get()
            )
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
            if key == "metrics":  # beside the image, which has the other tabs
                self.workspace.splitDockWidget(
                    self.docks["full"], dock, Qt.Orientation.Horizontal
                )
            elif key != "full":
                self.workspace.tabifyDockWidget(self.docks["full"], dock)
        self.docks["full"].raise_()
        self.workspace.resizeDocks(
            [self.docks["full"], self.docks["metrics"]],
            [1000, 1000],  # halves
            Qt.Orientation.Horizontal,
        )
        self.warning_banner = WarningBanner(
            self.top_banner, self.workspace, self.docks.values()
        )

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
            self.workspace.keeps_title_bar.add(dock)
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
            self.drawing.show_metrics_fps()
            self.drawing.on_metrics_visibility()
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
        if key in SCENE_DOCKS and visible:
            QTimer.singleShot(0, self.drawing.repaint_image)  # skipped while hidden
        QTimer.singleShot(0, self.drawing.sync_fit_demand)

    def _load_3d_view_if_shown(self) -> None:
        if "height_map" in self._visible_docks:
            self.height_map_panel.load_3d_view()
            window = self.height_map_panel.native_window
            if window is not None:
                self.warning_banner.cut_out_of(window)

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
            ("Save Snapshot", "Ctrl+S", self.captures.on_snapshot_click),
            ("Start/Stop Recording", "Ctrl+R", self.captures.on_record_click),
            ("Take Background", "Ctrl+B", self.captures.on_take_background_click),
            ("Reset Power Peak Line", "Ctrl+P", self.status_reports.reset_peak_hold),
            ("Measure Distance", "M", self.bars.toggle_measure),
        ):
            action = QAction(text, self)
            action.setShortcut(QKeySequence(shortcut))
            action.triggered.connect(slot)
            self.addAction(action)

    def _sync_all(self):
        self.camera_views.set_roi_mode(self.display_controls.roi_mode_radio.get())
        self.captures.on_stability_quantities()
        self.drawing.toggle_x_marker(self.display_controls.show_x_checkbox.get())
        self.image_view.set_edge_numbers(
            self.display_controls.edge_numbers_checkbox.get()
        )
        self.fit_controls.sync_width_controls()
        self.drawing.on_metrics_history_change(
            self.metrics_controls.metrics_seconds_selector.get()
        )
        self.drawing.toggle_ruler(self.display_controls.ruler_checkbox.get())
        self.drawing.set_grid_lines(self.display_controls.grid_lines_selector.get())
        self.drawing.on_colormap_change(self.display_controls.colormap_dropdown.get())
        self.drawing.on_colormap_mode_change(self.display_controls.cmap_radio.get())
        self.drawing.on_metrics_visibility()
        self.dead_pixel_controls.update_label()
        self.drawing.sync_required_fit_error_plot()
        self.bars.on_bottom_settings_change()

    # --- Small handlers ---

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if not self._ui_built:  # the watched widgets may not exist yet
            return super().eventFilter(watched, event)
        if watched is self.sidebar.column and event.type() in (
            QEvent.Type.Show,
            QEvent.Type.Hide,
        ):
            QTimer.singleShot(0, self.bars.refresh_bottom_bar)
            return False
        if event.type() == QEvent.Type.Resize and isinstance(watched, QDockWidget):
            self._mark_layout_interaction()  # draw less while panels are resized
            return False
        dropdown = self.display_controls.colormap_dropdown
        if (
            watched is self.display_controls.colormap_popup_view
            and event.type() == QEvent.Type.Hide
        ):
            QTimer.singleShot(
                0, lambda: self.drawing.finish_colormap_preview(dropdown.get())
            )
        return super().eventFilter(watched, event)

    def _finish_build(self) -> None:
        """Bring the widgets up to date with what was set while they were built."""
        self._ui_built = True
        content = self.sidebar.widget()
        assert content is not None  # the sidebar's settings column
        self.recently_used.watch(content)
        self.important.watch(content)
        self.bars.hide_bar_settings_in_important()
        self.stability_panel.set_quantities(self.settings.stability_quantities)
        self.roi_metrics_plot_widget.set_history_window(self.settings.metrics_history_s)
        for key, checkbox in self.metrics_controls.metric_checkboxes.items():
            self.drawing.set_metric_visible(key, checkbox.get())
        self.drawing.toggle_ruler(self.display_controls.ruler_checkbox.get())
        self.fit_controls.sync_width_controls()
        self.bars.on_bottom_settings_change()
        self.drawing.sync_display_modes()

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

    # --- connection, signal scale, camera folder ---

    def _open_data_folder(self) -> None:
        folder = config.DATA_DIR
        folder.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    def _show_licenses(self) -> None:
        from src.core.licenses import write_license_file  # rarely needed

        QDesktopServices.openUrl(QUrl.fromLocalFile(str(write_license_file())))

    # --- Qt events ---

    def get_image(self):
        return self.shared.display_rgb.get()

    def _repaint_image(self) -> None:
        self.drawing.repaint_image()

    def update_image(self) -> None:
        now = time.perf_counter()
        if now < self._next_image_update:
            return  # the image not taken yet also keeps the loop from coloring others
        # Side panels follow every analyzed frame, also while no panel shows the colored
        # image (the loop then skips coloring and the image stays the same object).
        # Otherwise wait for its colors: the last image again would be drawn in vain.
        frame_id = id(self.shared.display_frame.get())
        if frame_id != self._last_frame_id and not self.settings.image_shown:
            self._last_frame_id = frame_id
            self._last_image_id = None
        shown = self._last_image_id
        super().update_image()
        limit = self.settings.display_max_fps
        if limit <= 0:
            self._next_image_update = 0.0
        elif self._last_image_id != shown:
            # from the planned time, so timer steps that don't fit the rate average out
            self._next_image_update = max(
                self._next_image_update + 1 / limit, now + 0.5 / limit
            )

    def changeEvent(self, event: QEvent) -> None:
        if event.type() == event.Type.WindowStateChange:
            was_collecting = self.settings.metrics_history_active
            self.settings.window_minimized = self.isMinimized()
            if was_collecting and not self.settings.metrics_history_active:
                self.metrics_loop.pause_history()
            if self._ui_built:
                self.drawing.sync_fit_demand()
                self._sync_profile_averages()
            self._last_metrics_plot_draw_t = 0.0
            self._metrics_fps = None
            self.drawing.show_metrics_fps()
        if event.type() in THEME_REFRESH_EVENT_TYPES:
            if self._ui_built:
                self.bars.set_icons()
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
            self.bars.refresh_bottom_bar()

    def closeEvent(self, event: QCloseEvent) -> None:
        try:
            if self._report_dialog is not None:
                self._report_dialog.wait_until_stopped()
            self.diff_panel.stop()
            self.alignment_panel.close_full_screen()
            try:
                self.stability_panel.stop()
            except OSError as error:
                log.error(f"Could not save the stability run: {error}")
            self.save_controls.session.end()
            self.camera_views.save_camera_view()
            self.performance.restore()  # save the rates for a plugged-in computer
            super().closeEvent(event)  # saves the GUI state and stops the loop threads
            self.acquisition.shutdown()
            self.fit_loop.shutdown()
            self.stability_panel.wait_until_saved()
        finally:
            self._active_operations.clear()
            self.status_reports.set_always_awake(False)

    # --- Tests ---

    def open_camera_test(self) -> None:
        self._show_report_dialog(CameraTestDialog)

    def open_performance_test(self) -> None:
        self._show_report_dialog(PerformanceTestDialog)

    def busy_reason(self) -> str:
        """Why the camera must stay connected now; empty if it may be disconnected."""
        if self._active_operations or self.acquisition.recorder.is_recording:
            return "Stop the running capture or measurement first."
        return ""

    def _show_report_dialog(
        self, kind: type[CameraTestDialog | PerformanceTestDialog]
    ) -> None:
        if self._report_dialog is None or not self._report_dialog.running:
            if self._report_dialog is not None:
                self._report_dialog.deleteLater()
            self._report_dialog = kind(self)
        self._report_dialog.show()  # a camera test that is still ending shows again

    # --- Helpers ---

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


# --- Private helpers ---


def _fraction_or_none(percent: object) -> float | None:
    """Saved percent (0..100) as a fraction of the signal bar; None if invalid."""
    if percent is None:
        return None
    try:
        value = float(str(percent))
    except ValueError:
        return None
    return min(1.0, max(0.0, value / 100)) if isfinite(value) else None
