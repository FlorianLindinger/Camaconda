"""The main window: sidebar settings, live image, power bar, and analysis tabs."""

import json
import time
from dataclasses import replace
from decimal import Decimal
from math import ceil, isfinite

import cv2
import numpy as np
from PySide6.QtCore import (
    QCoreApplication,
    QEvent,
    QLocale,
    QPointF,
    QRectF,
    Qt,
    QTimer,
    Slot,
)
from PySide6.QtGui import (
    QAction,
    QColor,
    QFont,
    QFontMetrics,
    QImage,
    QKeySequence,
    QMouseEvent,
    QPainter,
    QPixmap,
)
from PySide6.QtWidgets import (
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QStyle,
    QSplitter,
    QToolButton,
    QVBoxLayout,
    QWidget,
    QApplication,
    QDockWidget,
    QTabBar,
)

import config
from analysis.processing import (
    COLORMAPS,
    ColormapMode,
    apply_colormap,
    blend_two_tone_fit_ellipse_inplace,
    colormap_limits,
    draw_fit_guides,
    fit_error_color,
    gaussian_image,
    invert_marker_inplace,
    orient,
    parse_color_to_rgb,
    strip_html,
)
from analysis.second_moments import D80_TO_GAUSSIAN_DIAMETER
from cameras import Source, list_sources
from cameras.simulated import SIMULATED_KEY
from core.acquisition import AcquisitionLoop, BackgroundRequest, FitLoop, MetricsLoop
from core.data_log import LOG_METRICS, DataLogger
from core.power import set_windows_awake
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
from gui.image_view import THEME_REFRESH_EVENT_TYPES, ImageView, draw_image_grid
from gui.panels import HeightMapPanel, StabilityPanel
from gui.plots import (
    METRIC_LABELS,
    PLOT_HELP,
    SIZE_PLOT_LABELS,
    LivePlot,
    MetricsTimePlots,
    ProfilePlot,
)
from gui.qt_helpers import (
    Button,
    Checkbox,
    CollapsibleSection,
    ColoredProgressBar,
    DockArea,
    Dropdown,
    FilePathSelector,
    FloatSelector,
    ImageWindow,
    IntSelector,
    LoopThread,
    RadioButtons,
    SourceDropdown,
)

SNAPSHOT_ENDINGS = (
    [fmt.ending for fmt in SnapshotFormat]
    + [fmt.ending for fmt in RecordingFormat]
    + [".csv"]
)
DEFAULT_LOG_METRICS = ("frame_max_percent", "max", "width_um", "fit_x_um", "fit_y_um")
BOTTOM_READOUTS = {
    "fit_minor": "Fit minor diameter",
    "fit_major": "Fit major diameter",
    "fit_average": "Fit average diameter",
    "fit_error": "Fit error",
    "fit_ellipticity": "Fit ellipticity",
    "fit_angle": "Fit angle",
    "fit_x": "Fit center X",
    "fit_y": "Fit center Y",
    "d4s_minor": "D4σ minor width",
    "d4s_major": "D4σ major width",
    "d80": "D80",
    "frame_max": "Full image max power",
    "roi_max": "ROI max power",
    "roi_mean": "ROI mean power",
    "roi_sum": "ROI sum power",
    "peak_x": "Peak pixel X",
    "peak_y": "Peak pixel Y",
    "fps": "Camera FPS",
    "fit_fps": "Fit FPS",
}
DEFAULT_BOTTOM_READOUTS = {
    "fps",
    "fit_fps",
}
MODEL_FREE_SIZES = ("d4s_minor", "d4s_major", "d80")
FIT_BOTTOM_VALUES = {
    "fit_minor",
    "fit_major",
    "fit_average",
    "fit_ellipticity",
    "fit_angle",
    "fit_x",
    "fit_y",
}
FIT_METRIC_PLOTS = {"width", "fit_x", "fit_y", "fit_d_short", "fit_d_long"}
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


class DockWorkspace(DockArea):
    """Dock area embedded beside the sidebar."""

    def __init__(self):
        super().__init__()
        self._tab_press = None
        self._return_buttons = {}
        self._layout_timer = QTimer(self, singleShot=True, interval=0)
        self._layout_timer.timeout.connect(self._refresh_tab_controls)
        self._layout_timer.start()

    def watch_dock(self, dock: QDockWidget, button: QToolButton):
        self._return_buttons[dock] = button
        dock.visibilityChanged.connect(lambda _visible: self._layout_timer.start())

    def return_to_tabs(self, dock):
        home = self._main_tab_group() - {dock}
        if home:
            anchor = next(panel for panel in self._return_buttons if panel in home)
            self.tabifyDockWidget(anchor, dock)
        dock.show()
        dock.raise_()
        self._layout_timer.start()

    def get_saved_state(self):
        return self.saveState()

    def restore_saved_state(self, state):
        if isinstance(state, dict):
            self.restoreState(state["layout"])
            for dock in self._return_buttons:
                if dock.objectName() in state.get("minimized", ()):
                    self.return_to_tabs(dock)
        else:
            self.restoreState(state)
        self._layout_timer.start()

    def _main_tab_group(self):
        groups = (
            {dock, *self.tabifiedDockWidgets(dock)}
            for dock in self._return_buttons
            if not dock.isHidden()
        )
        return max(groups, key=len, default=set())

    def _refresh_tab_controls(self):
        for tab_bar in self.findChildren(
            QTabBar, options=Qt.FindChildOption.FindDirectChildrenOnly
        ):
            tab_bar.installEventFilter(self)
        home = self._main_tab_group()
        for dock, button in self._return_buttons.items():
            button.setVisible(dock not in home)

    def event(self, event):
        if event.type() == QEvent.Type.LayoutRequest and hasattr(self, "_layout_timer"):
            self._layout_timer.start()
        return super().event(event)

    def eventFilter(self, tab_bar, event):
        if isinstance(tab_bar, QTabBar):
            kind = event.type()
            if (
                kind == QEvent.Type.MouseButtonPress
                and event.button() == Qt.MouseButton.LeftButton
            ):
                index = tab_bar.tabAt(event.position().toPoint())
                title = tab_bar.tabText(index) if index >= 0 else ""
                dock = next(
                    (
                        dock
                        for dock in self._return_buttons
                        if dock.windowTitle() == title
                        and self.tabifiedDockWidgets(dock)
                    ),
                    None,
                )
                self._tab_press = (tab_bar, dock) if dock is not None else None
            elif kind == QEvent.Type.MouseButtonRelease:
                self._tab_press = None
            elif (
                kind == QEvent.Type.MouseMove
                and self._tab_press
                and event.buttons() & Qt.MouseButton.LeftButton
            ):
                bar, dock = self._tab_press
                margin = QApplication.startDragDistance()
                if bar is tab_bar and not bar.rect().adjusted(
                    -margin, -margin, margin, margin
                ).contains(event.position().toPoint()):
                    self._tab_press = None
                    self._start_dock_drag(bar, dock, event)
                    return True
        return super().eventFilter(tab_bar, event)

    def _start_dock_drag(self, bar, dock, move):
        release = QMouseEvent(
            QEvent.Type.MouseButtonRelease,
            move.position(),
            move.globalPosition(),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.NoButton,
            move.modifiers(),
        )
        QCoreApplication.sendEvent(bar, release)
        dock.raise_()
        # Hand the gesture to Qt's native title-bar drag, including its docking preview.
        local = QPointF(dock.titleBarWidget().geometry().topLeft()) + QPointF(8, 6)
        press = QMouseEvent(
            QEvent.Type.MouseButtonPress,
            local,
            dock.mapToGlobal(local),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            move.modifiers(),
        )
        QCoreApplication.sendEvent(dock, press)
        motion = QMouseEvent(
            QEvent.Type.MouseMove,
            dock.mapFromGlobal(move.globalPosition()),
            move.globalPosition(),
            Qt.MouseButton.NoButton,
            Qt.MouseButton.LeftButton,
            move.modifiers(),
        )
        QCoreApplication.sendEvent(dock, motion)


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
        self._active_operations: set[str] = set()
        self._log_needs_fit = False
        self._camera = None
        self._camera_sources: dict[str, Source] = {}
        self._disconnected_source = None
        self._last_status = Status()
        self._fit_error_thresholds = config.FIT_ERROR_THRESHOLDS
        self._last_bottom_update = float("-inf")
        self._grid_lines = 0
        self._background_request: BackgroundRequest | None = None
        self._enable_after_background = False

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
        self.setLocale(locale)
        self._recent_cameras = self.gui_state.value(
            "camera/recent_successes", [], type=list
        )
        self._recent_colormaps = [
            name
            for name in self.gui_state.value("display/recent_colormaps", [], type=list)
            if name in COLORMAPS
        ]
        self.image_view = image_view  # same widget as self.image, with its real type
        self.signals.status.connect(self._on_status)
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
        self.power_column.layout().insertWidget(
            0, self.sidebar.toggle_button, alignment=Qt.AlignmentFlag.AlignHCenter
        )
        self._build_sidebar()
        self._build_docks()
        self._build_shortcuts()
        self._build_status_bar()
        self._add_tooltips()
        self._restore_camera_selection()

        self.threads = [
            LoopThread(self, self.acquisition.step),
            LoopThread(self, self.fit_loop.step),
            LoopThread(self, self.metrics_loop.step),
        ]
        self._log_timer = QTimer(self)
        self._log_timer.timeout.connect(self._log_tick)
        self._last_metrics_plot_draw_t = 0.0
        self._last_profile_plot_t = 0.0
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

    def _build_sidebar(self):
        s = self.settings
        # camera
        self.source_dropdown = SourceDropdown(
            self._source_entries,
            on_change=self._on_source_selected,
            empty_text="No camera selected",
        )
        self.source_dropdown.restore_closed_state = False
        self.pixel_size_selector = FloatSelector(
            self._on_pixel_size_change, start_value=0.0, min_float=0.0,
            max_float=1000.0, step=0.1, decimals=2, label="Pixel size [µm]",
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
        # Keep the previous preference when the averaging control moves to Camera.
        self.camera_avg_selector.setObjectName("display_average_frames")

        # background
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

        # display
        self.colormap_dropdown = Dropdown(
            self._colormap_entries(),
            on_select_function=self._on_colormap_change,
            label="Colors",
        )
        self.colormap_dropdown.widget.textActivated.connect(self._remember_colormap)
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
        )  # fmt: skip
        self.cmap_min_selector.setObjectName("colormap_min")
        self.cmap_max_selector = FloatSelector(
            lambda _v: self._on_custom_range_change(), start_value=100.0, min_float=-1e6,
            max_float=1e6, step=0.5, decimals=1, label="Max [%]",
        )  # fmt: skip
        self.cmap_max_selector.setObjectName("colormap_max")
        self.cmap_range_label = QLabel("Shown range -- - -- %")
        self.cmap_use_current_button = Button(
            self._use_current_range, "Use Current Range"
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
        for marker, label in (("x", "X follows"), ("circle", "Circle follows")):
            selector = Dropdown(
                ("Manual", "Snap to peak"),
                on_select_function=self._on_marker_snap_change,
                label=label,
                trigger_on_restored_state=False,
            )
            selector.setToolTip(
                "Follow the brightest pixel in the active ROI, or the full image with ROI off."
            )
            selector.setObjectName(f"{marker}_snap")
            self.marker_snap[marker] = selector
        self.ruler_checkbox = Checkbox(
            self._toggle_ruler, "Show Ruler", start_value=True
        )
        self.ruler_checkbox.setObjectName("show_ruler")

        # analysis
        self.use_roi_checkbox = Checkbox(
            self._toggle_roi, "Use ROI (for all)", start_value=True
        )
        self.use_roi_checkbox.setObjectName("use_roi")
        self.roi_same_cmap_checkbox = Checkbox()
        self.roi_same_cmap_checkbox.widget.setText("Match Full Image colors")
        self.roi_same_cmap_checkbox.setObjectName("roi_same_cmap")
        self.analysis_avg_selector = IntSelector(
            lambda v: setattr(s, "analysis_average_frames", int(v)),
            label="Avgs. (fit and plots)", start_value=1, min_int=1, max_int=1000,
        )  # fmt: skip
        self.analysis_avg_selector.setObjectName("analysis_average_frames")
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
            "When off, cap the fit's X and Y diameters at the ROI width and height."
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
        )
        self.show_fit_checkbox.setObjectName("show_fit")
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
        self.metric_checkboxes = {}
        for key, label in METRIC_LABELS.items():
            checkbox = Checkbox(
                lambda visible, key=key: self._set_metric_visible(key, bool(visible)),
                label,
                start_value=key not in SIZE_PLOT_LABELS and key != "fit_error",
            )
            checkbox.setObjectName(f"metric_visible_{key}")
            self.metric_checkboxes[key] = checkbox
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
        self.bottom_messages.setToolTip("Show the latest message in the bottom bar.")
        self.bottom_readouts = {}
        for key, label in BOTTOM_READOUTS.items():
            checkbox = Checkbox(
                self._on_bottom_settings_change,
                label,
                start_value=key in DEFAULT_BOTTOM_READOUTS,
            )
            checkbox.setObjectName(f"bottom_bar_{key}")
            self.bottom_readouts[key] = checkbox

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
            lambda _v: self._update_warning_banner(), "Simulate Power Warning"
        )
        self.simulated_beam_checkbox = Checkbox(
            self._toggle_simulated_beam, "Debug: Simulated Beam Instead of Camera"
        )
        self.simulated_beam_checkbox.restore_closed_state = False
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
                self.digital_gain_selector,
                self.rotation_radio,
                self.mirror_checkbox,
                self.camera_avg_selector,
            ),
            CollapsibleSection(
                "Background",
                self.take_bg_button,
                self.bg_seconds_selector,
                self.bg_checkbox,
            ),
            CollapsibleSection(
                "Display",
                self.colormap_dropdown,
                self.cmap_radio,
                self.cmap_min_selector,
                self.cmap_max_selector,
                self.cmap_range_label,
                self.cmap_use_current_button,
                self.cmap_use_roi_range_button,
                self.grid_lines_selector,
                self.show_x_checkbox,
                self.show_circle_checkbox,
                *self.marker_snap.values(),
                self.ruler_checkbox,
            ),
            CollapsibleSection("ROI", self.use_roi_checkbox),
            CollapsibleSection(
                "Fit",
                self.analysis_avg_selector,
                self.symmetric_fit_checkbox,
                self.fit_center_outside_roi,
                self.fit_width_larger_than_roi,
                self.fit_width_unit,
                *self.fit_width_fields,
                *self.fit_width_um_fields,
                self.fit_width_message,
                CollapsibleSection(
                    "Fit error colors",
                    *self.fit_error_fields,
                    self.fit_error_threshold_message,
                    expanded=False,
                ),
                self.show_fit_checkbox,
                *self.fit_guides,
            ),
            CollapsibleSection(
                "Metrics",
                *self.metric_checkboxes.values(),
                self.normalize_d80,
                expanded=False,
            ),
            CollapsibleSection(
                "Bottom bar",
                self.bottom_rate,
                self.bottom_messages,
                *self.bottom_readouts.values(),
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
                CollapsibleSection(
                    "Dead Pixels",
                    self.dead_correct_checkbox,
                    self.dead_sigma_selector,
                    self.detect_dead_button,
                    self.clear_dead_button,
                    self.dead_count_label,
                    expanded=False,
                ),
                expanded=False,
            ),
        ]
        for section in sections:
            self.sidebar.add(section)

    def _build_docks(self):
        self.roi_view_image = QLabel()
        self.roi_view_image.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.roi_view_image.setStyleSheet("border: 1px solid gray;")
        self.roi_view_image.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored
        )
        self.roi_view_image.setMinimumSize(100, 100)

        self.profile_plots = {}
        self.profile_fits = {}
        self.profile_panels = {}
        for key in ("profile", "profile_max"):
            self._build_profile_panel(key)

        self.roi_metrics_plot_widget = MetricsTimePlots(
            self.metrics_seconds_selector, self._on_metrics_background_change
        )
        self.stability_panel = StabilityPanel(self.metrics_loop)
        self.stability_panel.activity_changed.connect(
            lambda active: self._set_operation_active("stability", active)
        )
        self.height_map_panel = HeightMapPanel()
        self._install_plot_settings()

        self.workspace = DockWorkspace()
        self.workspace.setObjectName("dock_workspace")
        image_layout = self.image_view.parentWidget().layout()
        image_layout.replaceWidget(self.image_view, self.workspace)
        image_layout.setContentsMargins(0, 0, 0, 0)
        self.docks = {}
        self._visible_docks = set()
        for key, title, widget in (
            ("full", "Full Image", self.image_view),
            ("roi", "ROI View", self.roi_view_image),
            ("profile", "Profile Mean", self.profile_panels["profile"]),
            ("profile_max", "Profile Max", self.profile_panels["profile_max"]),
            ("metrics", "Metrics", self.roi_metrics_plot_widget),
            ("stability", "Stability", self.stability_panel),
            ("height_map", "3D Height Map", self.height_map_panel),
        ):
            dock = self.workspace.add_panel(f"view_{key}", title, widget)
            dock.setTitleBarWidget(self._make_dock_title(dock))
            self.docks[key] = dock
            dock.visibilityChanged.connect(
                lambda visible, key=key: self._on_dock_visibility(key, visible)
            )
            if key != "full":
                self.workspace.tabifyDockWidget(self.docks["full"], dock)
        previous = self.gui_state.value("custom/view_tabs", {})
        if self.gui_state.value("custom/dock_workspace") is None:
            active = previous.get("active", "full")
            if active == "profile" and self.gui_state.value(
                "value/profile_max", 0, type=int
            ):
                active = "profile_max"
        else:
            active = "full"
        self.docks.get(active, self.docks["full"]).raise_()

    def _install_plot_settings(self):
        groups = {
            "metrics": self.roi_metrics_plot_widget.tracked_plots,
            "stability": self.stability_panel.plots.values(),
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

    def _populate_plot_settings(self, menu, panel):
        menu.clear()
        _add_plot_setting(menu, "Use ROI (for all)", self.use_roi_checkbox)
        _add_plot_setting(menu, "Subtract background", self.bg_checkbox)
        if panel == "height_map":
            self._add_height_map_settings(menu)
            return
        _add_plot_setting(
            menu, "Analysis averaging [frames]", self.analysis_avg_selector
        )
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
        elif panel == "stability":
            _add_plot_setting(
                menu, "Duration [min]", self.stability_panel.duration_selector
            )
            button = self.stability_panel.start_button.widget
            menu.addAction(button.text(), button.click)
        elif panel == "metrics":
            metrics = self.roi_metrics_plot_widget
            _add_plot_setting(menu, "History [s]", self.metrics_seconds_selector)
            _add_plot_setting(menu, "Show X axis", metrics.show_x_axis)
            _add_plot_setting(menu, "Background history", metrics.background_history)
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

    def _add_height_map_settings(self, menu):
        _add_plot_setting(menu, "Average frames", self.camera_avg_selector)
        colors = menu.addMenu("Colors")
        for name in self._colormap_entries():
            action = colors.addAction(name)
            action.setCheckable(True)
            action.setChecked(name == self.colormap_dropdown.get())
            action.triggered.connect(
                lambda _checked, name=name: self._select_plot_colormap(name)
            )
        color_range = menu.addMenu("Color range")
        for value, label in enumerate(("Image", "100%", "Custom")):
            action = color_range.addAction(label)
            action.setCheckable(True)
            action.setChecked(value == self.cmap_radio.get())
            action.triggered.connect(
                lambda _checked, value=value: self.cmap_radio.set_and_trigger(value)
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

    def _select_plot_colormap(self, name):
        self.colormap_dropdown.set_and_trigger(name)
        self._remember_colormap(name)

    def _build_profile_panel(self, key):
        plot = ProfilePlot()
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(2, 2, 2, 2)
        header = QHBoxLayout()
        show_fit = Checkbox(self._sync_fit_demand, label="Show Fit", start_value=True)
        name = "profile_show_fit" if key == "profile" else "profile_max_show_fit"
        show_fit.setObjectName(name)
        if key == "profile_max":
            previous = self.gui_state.value("value/profile_show_fit", True, type=bool)
            show_fit.set(previous)
        pin = _toggle_button("📌", "Pin the current profile peaks")
        pin.toggled.connect(plot.set_pin_lines_enabled)
        track = _toggle_button(
            "Max", "Show the highest profile peaks since switching on"
        )
        track.toggled.connect(plot.set_max_tracking_enabled)
        header.addStretch()
        for control in (show_fit, track, pin):
            header.addWidget(control)
        layout.addLayout(header)
        layout.addWidget(plot, 1)
        self.profile_plots[key] = plot
        self.profile_fits[key] = show_fit
        self.profile_panels[key] = panel

    def _make_dock_title(self, dock):
        title_bar = QWidget(dock)
        layout = QHBoxLayout(title_bar)
        layout.setContentsMargins(4, 0, 4, 0)
        title = QLabel(dock.windowTitle())
        title.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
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
        self.workspace.watch_dock(dock, return_button)
        return title_bar

    def _on_dock_visibility(self, key, visible):
        if visible:
            self._visible_docks.add(key)
        else:
            self._visible_docks.discard(key)
        if key == "metrics":
            self._on_metrics_visibility()
        QTimer.singleShot(0, self._sync_fit_demand)

    def _build_shortcuts(self):
        for text, shortcut, slot in (
            ("Save Snapshot", "Ctrl+S", self._on_snapshot_click),
            ("Start/Stop Recording", "Ctrl+R", self._on_record_click),
            ("Start/Stop Data Log", "Ctrl+L", self._on_log_click),
            ("Take Background", "Ctrl+B", self._on_take_background_click),
            ("Reset Power Peak Line", "Ctrl+P", self._reset_peak_hold),
            ("Show/Hide Sidebar", "Ctrl+H", self.sidebar.toggle_expanded),
        ):
            action = QAction(text, self)
            action.setShortcut(QKeySequence(shortcut))
            action.triggered.connect(slot)
            self.addAction(action)

    def _build_status_bar(self):
        status_bar = self.statusBar()
        self._bottom_timer = QTimer(self)
        self._bottom_timer.setSingleShot(True)
        self._bottom_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._bottom_timer.timeout.connect(self._refresh_bottom_bar)
        self.status_message = QLabel()
        self.status_message.setTextFormat(Qt.TextFormat.PlainText)
        self.status_message.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )
        self.status_fit = _BottomReadoutLabel()
        self.status_sizes = _BottomReadoutLabel()
        self.status_power = _BottomReadoutLabel()
        for label in (self.status_fit, self.status_sizes, self.status_power):
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setMinimumWidth(1)
            label.hide()
        self.status_fps = QLabel()
        self.status_fit_fps = QLabel("")
        self.status_activity = QLabel("")
        self.status_activity.setStyleSheet("color: #e5484d; font-weight: 700;")
        self.status_bg_button = Button(
            self._on_take_background_click,
            "Take BG",
            tooltip="Take background (Ctrl+B)",
        )
        self.status_snapshot_button = Button(
            self._on_snapshot_click, "Snapshot", tooltip="Save snapshot (Ctrl+S)"
        )
        self.status_bg_checkbox = Checkbox(
            self._on_subtract_background_change, restore_closed_state=False
        )
        self.status_bg_checkbox.widget.setText("Subtract BG")
        self.status_bg_checkbox.setToolTip(
            "Subtract the saved background. Block the beam first if no background is saved."
        )
        status_bar.addWidget(self.status_bg_button)
        status_bar.addWidget(self.status_bg_checkbox)
        status_bar.addWidget(self.status_snapshot_button)
        self.status_help_button = Button(
            self._show_shortcuts,
            "Help",
            tooltip="Keyboard shortcuts and mouse controls",
        )
        status_bar.insertWidget(0, self.status_help_button)
        self.status_digital_gain_selector = self._make_digital_gain_selector(
            inline=True
        )
        self.status_digital_gain_selector.setFixedWidth(204)
        status_bar.addWidget(self.status_digital_gain_selector)
        status_bar.addWidget(self.status_fit)
        status_bar.addWidget(self.status_sizes)
        status_bar.addWidget(self.status_power)
        status_bar.addWidget(QWidget(status_bar), 1)
        for label in (
            self.status_activity,
            self.status_fit_fps,
            self.status_fps,
            self.status_message,
        ):
            status_bar.addPermanentWidget(label)
        if self.output_terminal is not None:
            self.output_terminal.message_changed.connect(self._on_message_changed)

    def _on_message_changed(self, message):
        if message.startswith(("Connected to ", "Disconnected from ", "Traceback (")):
            return
        self.status_message.setText(
            message if len(message) <= 15 else message[:12] + "..."
        )
        self.status_message.setToolTip(message)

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
            self.ruler_checkbox: "Scale bar (uses the pixel size of the Camera section)",
            self.use_roi_checkbox: "Limit fit, profile and measurements to the red rectangle",
            self.roi_same_cmap_checkbox: "Color the ROI view like the full image (else its "
            "own min..max)",
            self.analysis_avg_selector: "Additional averaging for fit, profile and metrics",
            self.show_fit_checkbox: "Draw the fitted 1/e² ellipse",
            self.metrics_seconds_selector: "Time span of the Metrics panel",
            self.dead_correct_checkbox: "Replace marked pixels by their neighbors' median",
            self.dead_sigma_selector: "Detection: how far (in robust standard deviations) "
            "a background pixel may differ from its neighbors",
            self.detect_dead_button: "Find hot/dead pixels in the saved background",
            self.clear_dead_button: "Forget all marked pixels",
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
        self._toggle_roi(self.use_roi_checkbox.get())
        self._toggle_x_marker(self.show_x_checkbox.get())
        self._sync_fit_width_controls()
        self._on_metrics_history_change(self.metrics_seconds_selector.get())
        self._toggle_ruler(self.ruler_checkbox.get())
        self._set_grid_lines(self.grid_lines_selector.get())
        self._on_colormap_mode_change(self.cmap_radio.get())
        self._on_metrics_visibility()
        self._load_dead_pixels()
        self._sync_required_fit_error_plot()
        self._on_bottom_settings_change()

    # ------------------------------------------------------------------ small handlers

    def _source_entries(self):
        sources = list_sources()
        self._camera_sources = {source.key: source for source in sources}
        recency = {key: index for index, key in enumerate(self._recent_cameras)}
        sources.sort(
            key=lambda source: (
                source.integrated,
                -source.usb_arrival,
                recency.get(source.history_key, len(recency)),
            )
        )
        entries = [(source.key, source.description) for source in sources]
        if self.simulated_beam_checkbox.get():
            entries.insert(0, (SIMULATED_KEY, "Debug: Simulated Beam"))
        return entries

    def _restore_camera_selection(self):
        selection = self.gui_state.value("camera/source_selection")
        if selection is None:
            active = self.gui_state.value("value/camera_source", "")
            self._last_camera_source = (
                active
                if active and active != SIMULATED_KEY
                else self.gui_state.value("camera/last_source", "")
            )
            debug = self.gui_state.value("value/debug_simulated_beam")
            if debug is not None:
                active = (
                    SIMULATED_KEY
                    if str(debug).lower() in ("true", "1")
                    else self._last_camera_source
                )
        else:
            active = selection["active"]
            self._last_camera_source = selection["last_camera"]
        self._apply_camera_selection(active)

    def _toggle_simulated_beam(self, state):
        self._on_source_selected(SIMULATED_KEY if state else self._last_camera_source)

    def _apply_camera_selection(self, key):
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
            self._update_warning_banner()
            self.acquisition.request_reconnect()

    def _on_colormap_change(self, name):
        if name in COLORMAPS:
            self.settings.colormap = name

    def _colormap_entries(self):
        return list(dict.fromkeys((*self._recent_colormaps, *COLORMAPS)))

    def _remember_colormap(self, name):
        self._recent_colormaps = list(dict.fromkeys((name, *self._recent_colormaps)))
        if not self.gui_state.do_not_save_on_next_close:
            self.gui_state.setValue("display/recent_colormaps", self._recent_colormaps)
            self.gui_state.sync()

    def _set_fit_overlay(self, key, visible):
        setattr(self.settings, key, bool(visible))
        self._sync_fit_demand()

    def _sync_fit_demand(self, *_):
        if not hasattr(self, "_bottom_timer"):
            return
        settings = self.settings
        visible = self._visible_docks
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
        fit_plot = settings.metrics_enabled and any(
            self.metric_checkboxes[key].get()
            for key in (*FIT_METRIC_PLOTS, "fit_error")
        )
        fit_readout = (
            self._bottom_requires_fit_error() or self.bottom_readouts["fit_error"].get()
        )
        demand = (
            image_overlay
            or profile_overlay
            or fit_plot
            or fit_readout
            or self._log_needs_fit
            or "stability" in self._active_operations
        )
        if settings.fit_enabled != demand:
            settings.fit_enabled = demand
            self._invalidate_fit()

    def _toggle_symmetric_fit(self, state):
        if self.settings.symmetric_fit != bool(state):
            self.settings.symmetric_fit = bool(state)
            self._invalidate_fit()

    def _change_fit_constraint(self, name, value):
        if getattr(self.settings, name) != value:
            setattr(self.settings, name, value)
            self._invalidate_fit()

    def _make_fit_width_fields(self, unit, key):
        fields = []
        for name in ("min", "max"):
            field = FloatSelector(
                None, start_value=0, min_float=0, max_float=1e9, step=1,
                decimals=2, label=f"{name.title()} width [{unit}]", empty_at_minimum=True,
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

    def _on_fit_width_unit_change(self, unit):
        self._change_fit_constraint("fit_width_limit_unit", unit)
        self._sync_fit_width_controls()

    def _on_fit_width_change(self, key):
        fields = self.fit_width_fields if key == "px" else self.fit_width_um_fields
        minimum, maximum = (field.get() or None for field in fields)
        self._change_fit_constraint(f"fit_width_limits_{key}", (minimum, maximum))
        self._sync_fit_width_controls()

    def _sync_fit_width_controls(self):
        calibrated = self.settings.pixel_size_um is not None
        physical = self.settings.fit_width_limit_unit == "µm"
        self.fit_width_unit.widget.model().item(1).setEnabled(calibrated)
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

    def _toggle_roi(self, state):
        self.settings.use_roi = bool(state)
        self.image_view.set_roi_visible(bool(state))
        self.roi_same_cmap_checkbox.setEnabled(bool(state))

    def _on_normalize_d80(self, enabled):
        self.roi_metrics_plot_widget.set_d80_normalized(bool(enabled))
        self._refresh_bottom_bar()

    def _on_metrics_history_change(self, seconds):
        if hasattr(self, "roi_metrics_plot_widget"):
            self.roi_metrics_plot_widget.set_history_window(seconds)

    def _on_marker_snap_change(self, _mode):
        self._snap_markers()

    def _on_metrics_background_change(self, active):
        self.settings.metrics_in_background = bool(active)
        self._on_metrics_visibility()
        self._sync_fit_demand()

    def _on_metrics_visibility(self):
        collect = (
            "metrics" in self._visible_docks or self.settings.metrics_in_background
        )
        if collect and not self.settings.metrics_enabled:
            self.metrics_loop.request_reset()
        self.settings.metrics_enabled = collect

    def _set_metric_visible(self, key, visible):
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
        keys = [
            self.log_metrics_list.item(i).data(Qt.ItemDataRole.UserRole)
            for i in range(self.log_metrics_list.count())
            if self.log_metrics_list.item(i).checkState() == Qt.CheckState.Checked
        ]
        if not keys:
            print("[Problem] Tick at least one value to log")
            return
        base = strip_ending(
            resolve_save_path(self.log_path_selector.get(), "logs"), SNAPSHOT_ENDINGS
        )
        path = unique_path(base, ".csv", self.overwrite_checkbox.get())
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
        print(f"Logging to {path.name} ...")

    def _log_tick(self):
        values = dict(self.shared.latest_metrics.get() or {})
        status = self._last_status
        values["frame_max_percent"] = (
            status.image_range_percent[1]
            if status.image_range_percent is not None
            else None
        )
        values["fps"] = status.fps
        try:
            if self.data_log.add(values):
                return
        except OSError as error:
            print(f"[Error] Could not write the data log: {error}")
        self._stop_log()

    def _stop_log(self):
        was_running = self._log_timer.isActive()
        try:
            self.data_log.stop()
        except OSError as error:
            print(f"[Error] Could not close the data log: {error}")
        self._log_timer.stop()
        self.settings.logging_enabled = False
        self.settings.logged_sizes = frozenset()
        self._log_needs_fit = False
        self._sync_fit_demand()
        self._set_operation_active("data log", False)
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

    def _set_operation_active(self, operation, active):
        if active:
            self._active_operations.add(operation)
        else:
            self._active_operations.discard(operation)
        self._update_sleep_request()
        if operation == "stability":
            self._sync_fit_demand()

    def _update_sleep_request(self):
        active = bool(self._active_operations)
        if self.settings.capture_active == active:
            return
        self.settings.capture_active = active
        try:
            set_windows_awake(active)
        except OSError as error:
            print(f"[Warning] {error}")

    # ------------------------------------------------------------------ worker signals

    @Slot(object)
    def _on_status(self, status: Status):
        self._last_status = status
        if status.max_percent is not None:
            self.power_bar.set(status.max_percent)
            self.power_label.setText(f"{status.max_percent:.1f}%")
        self._update_power_markers(status)
        self._update_warning_banner()
        if status.image_range_percent is not None:
            low, high = status.image_range_percent
            self.cmap_range_label.setText(f"Shown range {low:.1f} - {high:.1f} %")
        if not self._bottom_timer.isActive():
            remaining = 1 / self.bottom_rate.get() - (
                time.monotonic() - self._last_bottom_update
            )
            if remaining <= 0:
                self._refresh_bottom_bar()
            else:
                self._bottom_timer.start(ceil(1000 * remaining))

    def _update_power_markers(self, status):
        markers = (
            (status.low_percent, _LOW_COLOR, "Cyan · 5th percentile"),
            (status.median_percent, _MEDIAN_COLOR, "White · median"),
            (status.mean_percent, _MEAN_COLOR, "Violet · mean"),
            (status.high_percent, _HIGH_COLOR, "Yellow · 95th percentile"),
            (status.peak_hold_percent, _PEAK_COLOR, "Red · peak since reset"),
        )
        self.power_bar.set_markers(
            [(value, color) for value, color, _ in markers if value is not None]
        )
        text = ["Brightest pixel. Double click, right click or Ctrl+P resets the peak."]
        if status.max_percent is not None:
            text[0] = (
                f"Brightest pixel in the full camera frame: {status.max_percent:.1f} %"
            )
            text.append(
                "Lines: averaged pixels in the ROI (full image with Use ROI off)."
            )
            text.extend(
                f"{label}: {value:.1f} %"
                for value, _, label in markers
                if value is not None
            )
            text.append("Double click, right click or Ctrl+P resets the peak.")
        self.power_column.setToolTip("\n".join(text))

    @Slot(object)
    def _on_source_changed(self, camera):
        if (
            camera is not None
            and camera is self.acquisition.camera.camera
            and self._restore_background_on_connect
        ):
            self._restore_background_on_connect = False
            self._set_background_subtraction(self.acquisition.background_exists())
        self._camera = camera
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
        title = config.APP_NAME
        if camera is not None:
            title += f" - {camera.description}"
        if simulated:
            title += "   [NOT A REAL CAMERA]"
        self.setWindowTitle(title)
        self.docks["roi"].setWindowTitle(
            f"ROI View ({config.SIMULATED_TEXT})" if simulated else "ROI View",
        )
        self._last_status = Status()
        self.power_bar.set(0.0)
        self.power_label.setText("--%")
        self.cmap_range_label.setText("Shown range -- - -- %")
        self._update_power_markers(self._last_status)
        self._update_warning_banner()
        for plot in self.profile_plots.values():
            plot.reset_history()
        self.roi_metrics_plot_widget.reset_history()
        self.metrics_loop.request_reset()
        self._load_camera_settings(camera)
        self._refresh_bottom_bar()

    def _on_bottom_settings_change(self, *_):
        self.settings.bottom_size_readouts = frozenset(
            key for key in MODEL_FREE_SIZES if self.bottom_readouts[key].get()
        )
        self.bottom_readouts["fit_error"].setVisible(
            not self._bottom_requires_fit_error()
        )
        self._sync_fit_demand()
        self.status_message.setVisible(self.bottom_messages.get())
        self._refresh_bottom_bar()

    def _bottom_requires_fit_error(self):
        return any(self.bottom_readouts[key].get() for key in FIT_BOTTOM_VALUES)

    def _refresh_bottom_bar(self):
        self._bottom_timer.stop()
        self._last_bottom_update = time.monotonic()
        status = self._last_status
        fit_values = {}
        fit = status.fit_summary if self.settings.fit_enabled else None
        if fit is not None:
            scale = fit.pixel_size_um or 1.0
            unit = "µm" if fit.pixel_size_um is not None else "px"
            short, long = fit.d_short_px * scale, fit.d_long_px * scale
            fit_values = {
                "fit_error": ("Fit err", fit.error_percent, "%"),
                "fit_minor": ("Minor", short, unit),
                "fit_major": ("Major", long, unit),
                "fit_average": ("Avg", (short + long) / 2, unit),
                "fit_ellipticity": ("Fit ellipticity", fit.ellipticity, ""),
                "fit_angle": ("Fit angle", fit.angle_deg, "°"),
                "fit_x": ("Fit X", fit.center_x_px, "px"),
                "fit_y": ("Fit Y", fit.center_y_px, "px"),
            }
        pixel_size = self.settings.pixel_size_um
        scale = pixel_size or 1.0
        unit = "µm" if pixel_size is not None else "px"
        size_values = {}
        if status.d4s_px is not None:
            minor, major, _ = status.d4s_px
            size_values["d4s_minor"] = ("D4σ min", minor * scale, unit)
            size_values["d4s_major"] = ("D4σ maj", major * scale, unit)
        if status.d80_px is not None:
            normalized = self.normalize_d80.get()
            diameter = status.d80_px * (D80_TO_GAUSSIAN_DIAMETER if normalized else 1.0)
            size_values["d80"] = (
                "D80 (1/e² eq.)" if normalized else "D80",
                diameter * scale,
                unit,
            )
        roi_max = (
            status.roi_range_percent[1]
            if status.roi_range_percent is not None
            else None
        )
        peak_x, peak_y = status.peak_xy_px or (None, None)
        power_values = {
            "frame_max": ("Max", status.max_percent, "%"),
            "roi_max": ("ROI max", roi_max, "%"),
            "roi_mean": ("ROI mean", status.mean_percent, "%"),
            "roi_sum": ("ROI sum", status.roi_sum_percent, "%·px/1000"),
            "peak_x": ("Peak X", peak_x, "px"),
            "peak_y": ("Peak Y", peak_y, "px"),
        }
        show_fit_readings = self._bottom_requires_fit_error()
        near_limit = (
            fit is not None
            and (show_fit_readings or self.bottom_readouts["fit_error"].get())
            and bool(status.fit_limits)
        )
        self._set_bottom_readouts(
            self.status_fit,
            fit_values,
            force_fit_error=show_fit_readings,
            limit_reasons=status.fit_limits if near_limit else (),
        )
        self._set_bottom_readouts(self.status_sizes, size_values)
        self._set_bottom_readouts(self.status_power, power_values)
        self._set_bottom_readouts(
            self.status_fps, {"fps": ("FPS", status.fps, "")}, placeholders=True
        )
        fit_rates = (
            {"fit_fps": ("Fit FPS", status.fit_fps, "")}
            if self.settings.fit_enabled
            else {}
        )
        self._set_bottom_readouts(self.status_fit_fps, fit_rates, placeholders=True)

    def _set_bottom_readouts(
        self,
        label,
        values,
        *,
        placeholders=False,
        force_fit_error=False,
        limit_reasons=(),
    ):
        texts = []
        details = []
        segments = []
        limit_color = config.FIT_ERROR_COLORS[-1] if limit_reasons else None
        if limit_reasons:
            warning = "Near fit limit"
            texts.append(warning)
            details.append(warning)
            details.extend(_fit_limit_help(reason) for reason in limit_reasons)
            segments.append((warning, limit_color, True))
        for key, (short, value, unit) in values.items():
            displayed = _format_bottom_value(value)
            if (
                unit == "px"
                and "." in displayed
                and key
                in (
                    "fit_minor",
                    "fit_major",
                    "fit_average",
                    "d4s_minor",
                    "d4s_major",
                    "d80",
                )
            ):
                displayed = displayed.rstrip("0").rstrip(".")
            if displayed or placeholders:
                reading = " ".join(filter(None, (displayed or "--", unit)))
                if self.bottom_readouts[key].get() or (
                    key == "fit_error" and force_fit_error
                ):
                    details.append(f"{BOTTOM_READOUTS[key]}: {reading}")
                    text = f"{short}: {reading}"
                    texts.append(text)
                    if key == "fit_error" and value is not None:
                        segments.append(
                            (
                                text,
                                fit_error_color(value, self._fit_error_thresholds),
                                True,
                            )
                        )
                    else:
                        segments.append((text, limit_color, bool(limit_color)))
        if isinstance(label, _BottomReadoutLabel):
            changed = segments != label.segments
            label.segments = segments
            if changed:
                label.updateGeometry()
        label.setText(" · ".join(texts))
        label.update()
        label.setToolTip("\n".join(details))
        label.setVisible(bool(texts))

    # ------------------------------------------------------------------ Qt events

    def get_image(self):
        return self.shared.display_rgb.get()

    def changeEvent(self, event):
        if event.type() == event.Type.WindowStateChange:
            self.settings.window_minimized = self.isMinimized()
        if event.type() in THEME_REFRESH_EVENT_TYPES:
            for plot in self.findChildren(LivePlot):
                plot.apply_theme()
            if hasattr(self, "height_map_panel"):
                self.height_map_panel.apply_theme()
        super().changeEvent(event)

    def moveEvent(self, event):
        super().moveEvent(event)
        if hasattr(self, "_layout_interaction_deadline"):
            self._mark_layout_interaction()  # keeps dragging the window smooth

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "_layout_interaction_deadline"):
            self._mark_layout_interaction()

    def closeEvent(self, event):
        try:
            self._stop_log()
            try:
                self.stability_panel.stop()
            except OSError as error:
                print(f"[Error] Could not save the stability run: {error}")
            super().closeEvent(event)  # saves the GUI state and stops the loop threads
            self.acquisition.shutdown()
            self.fit_loop.shutdown()
        finally:
            self._active_operations.clear()
            self._update_sleep_request()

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
        self._snap_markers()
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
        profiles = visible & self.profile_plots.keys()
        if (
            profiles
            and now - self._last_profile_plot_t >= config.PROFILE_PLOT_REFRESH_S
        ):
            self._last_profile_plot_t = now
            self._update_profile_plots(profiles)
        if (
            "metrics" in visible
            and not self.roi_metrics_plot_widget.is_resizing()
            and now - self._last_metrics_plot_draw_t >= config.METRICS_PLOT_REFRESH_S
        ):
            self._last_metrics_plot_draw_t = now
            series = self.shared.metrics_series.get()
            if series is not None and len(series["t"]):
                self.roi_metrics_plot_widget.update_plot(
                    series,
                    seconds_back=self.metrics_seconds_selector.get(),
                    pixel_size_um=self.settings.pixel_size_um,
                )
        if (
            "height_map" in visible
            and now - self._last_height_map_t >= config.HEIGHT_MAP_REFRESH_S
        ):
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
            digital_gain=self.settings.digital_gain,
        )
        self.height_map_panel.update_map(
            crop, limits, self.settings.colormap, self._to_percent
        )

    # ------------------------------------------------------------------ helpers (kept)

    def _save_annotated_screenshot(self, base_path):
        """PNG of the visible panels with the title text and settings written below."""
        shot = self.main_widget.grab().toImage()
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
                f"{self.settings.subtract_background}   Avgs. camera/analysis: "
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
            config.ROI_VIEW_SUPERSAMPLE_FACTOR
            if min(rw, rh) < config.ROI_VIEW_SUPERSAMPLE_BELOW_PX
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
        self.roi_view_image.setPixmap(pixmap)

    def _draw_roi_fit(self, pixmap, fit, x, y, rw, rh):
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
            if selector.get() == "Snap to peak":
                # Camera coordinates refer to pixel centers; the scene uses pixel edges.
                marker.set_center(point[0] + 0.5, point[1] + 0.5)

    def _update_profile_plots(self, profiles):
        frame = self.shared.analysis_frame.get()
        if frame is None or self.settings.roi_rect is None:
            return
        x, y, w, h = self.settings.roi_rect
        img_h, img_w = frame.shape[:2]
        x1, y1, x2, y2 = max(0, x), max(0, y), min(img_w, x + w), min(img_h, y + h)
        if x2 <= x1 or y2 <= y1:
            return
        crop = frame[y1:y2, x1:x2]
        fit = self.shared.fit_result.get() if self.settings.fit_enabled else None
        model = None
        for key in profiles:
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
            plot.update_plot(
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
        self.pixel_size_selector.setEnabled(camera is not None)
        pixel = None
        if camera is not None:
            pixel = self.gui_state.value(
                self._camera_key("pixel_size_um"), camera.pixel_size_um
            )
        self.pixel_size_selector.set(float(pixel) if pixel is not None else 0.0)
        self._set_pixel_size(self.pixel_size_selector.get() or None)
        self._toggle_ruler(self.ruler_checkbox.get())
        if camera is None:
            for selector in (self.exposure_selector, self.gain_selector):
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
            label = getattr(selector, "label", None)
            if isinstance(label, QLabel):
                label.setText(
                    f"Camera {name} [{unit}]" if unit else f"Camera {name} (n/a)"
                )
                selector.slider.setAccessibleName(label.text())
                selector.widget.setAccessibleName(label.text())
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
        self._set_pixel_size(float(value) or None)
        self.metrics_loop.request_reset()
        if self._camera is not None:
            self.gui_state.setValue(self._camera_key("pixel_size_um"), float(value))
        if hasattr(self, "ruler_checkbox"):  # not while the sidebar is being built
            self._toggle_ruler(self.ruler_checkbox.get())

    def _set_pixel_size(self, pixel_size):
        changed = self.settings.pixel_size_um != pixel_size
        self.settings.pixel_size_um = pixel_size
        if changed and self.settings.fit_width_limit_unit == "µm":
            self._invalidate_fit()
        if hasattr(self, "fit_width_unit"):
            self._sync_fit_width_controls()

    def _on_camera_control(self, name, value):
        """Exposure/gain: the camera thread sends it to the camera."""
        setattr(self.settings, name, float(value))
        if self._camera is not None:
            self.gui_state.setValue(self._camera_key(name), float(value))

    def _make_digital_gain_selector(self, *, inline=False):
        selector = FloatSelector(
            None,
            start_value=self.settings.digital_gain,
            min_float=0.1,
            max_float=10.0,
            step=0.1,
            label="Digital gain",
            label_pos="left" if inline else "top",
            restore_closed_state=not inline,
        )
        selector.widget.setSuffix(" ×")
        # With two decimals, each logarithmic step must move at least 0.01 at 0.1×.
        selector.add_slider(steps=46, inline=inline)
        selector.set_slider_range(
            (selector.get_minimum(), selector.get_maximum()), logarithmic=True
        )
        selector.slider.setAccessibleName("Digital gain")
        selector.widget.setAccessibleName("Digital gain")
        selector.setToolTip(
            "Software brightness. 1× leaves colors unchanged. Measurements and raw data are unaffected."
        )
        selector.trigger_function = self._on_digital_gain_change
        return selector

    def _on_digital_gain_change(self, value):
        self.settings.digital_gain = value
        for selector in (self.digital_gain_selector, self.status_digital_gain_selector):
            if selector.get() != value:
                selector.set(value)

    def _on_source_selected(self, key):
        if key != SIMULATED_KEY:
            self._last_camera_source = key
        self._apply_camera_selection(key)
        if not self.gui_state.do_not_save_on_next_close:
            self.gui_state.setValue(
                "camera/source_selection",
                {"active": key, "last_camera": self._last_camera_source},
            )
            self.gui_state.sync()

    def _on_subtract_background_change(self, state):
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

    def _set_background_subtraction(self, enabled):
        self.bg_checkbox.set(enabled)
        self.status_bg_checkbox.set(enabled)
        self.settings.subtract_background = bool(enabled)
        if not self.gui_state.do_not_save_on_next_close:
            self.gui_state.setValue("value/subtract_background", bool(enabled))

    def _on_colormap_mode_change(self, value):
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

    def _use_current_range(self, *, roi=False):
        status = self._last_status
        image_range = status.roi_range_percent if roi else status.image_range_percent
        if image_range is not None:
            self.cmap_min_selector.set(image_range[0])
            self.cmap_max_selector.set(image_range[1])
        self.cmap_radio.set_and_trigger(ColormapMode.CUSTOM)

    def _toggle_x_marker(self, state):
        self.image_view.set_x_marker_visible(bool(state))

    def _toggle_ruler(self, state):
        self.image_view.set_ruler(self.settings.pixel_size_um if state else None)

    def _set_grid_lines(self, value):
        self._grid_lines = max(0, int(value))
        self.image_view.set_grid_line_count(self._grid_lines)

    def _snapshot_base_path(self, group="snapshots"):
        return strip_ending(
            resolve_save_path(self.snapshot_path_selector.get(), group),
            SNAPSHOT_ENDINGS,
        )

    def _on_snapshot_click(self):
        if not self.acquisition.camera.connected:
            print("[Problem] Connect a camera first")
            return
        if not self.status_snapshot_button.widget.isEnabled():
            return
        fmt = next(
            f for f in SnapshotFormat if f.label == self.snapshot_format_dropdown.get()
        )
        base = self._snapshot_base_path()
        self._set_operation_active("snapshot", True)
        started = False
        try:
            if self.screenshot_checkbox.get():
                self._save_annotated_screenshot(self._snapshot_base_path("screenshots"))
            self.acquisition.request_snapshot(
                base,
                fmt,
                int(self.snapshot_avg_selector.get()),
                self.overwrite_checkbox.get(),
            )
            self.snapshot_button.start_running_appearance("Saving Snapshot...")
            self.status_snapshot_button.start_running_appearance("Saving…")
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
            print("[Problem] Connect a camera first")
            return False
        self._background_request = request
        self._set_operation_active("background", True)
        self.take_bg_button.start_running_appearance("Saving Background...")
        self.status_bg_button.start_running_appearance("Taking BG…")
        return True

    @Slot(object, bool)
    def _on_background_finished(self, request, saved):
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
            return
        if "recording" in self._active_operations:
            return  # The writer still has queued frames to finish.
        if not self.acquisition.camera.connected:
            print("[Problem] Connect a camera first")
            return
        fmt = next(
            f for f in RecordingFormat if f.label == self.record_format_dropdown.get()
        )
        base = strip_ending(
            resolve_save_path(self.record_path_selector.get(), "recordings"),
            SNAPSHOT_ENDINGS,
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
        self._set_operation_active("recording", True)
        print(f"Recording to {path.name} ...")
        self.record_button.widget.setText("Stop Recording (Ctrl+R)")
        self._update_activity()
        self.record_button.widget.setStyleSheet(
            "QPushButton { color: #e5484d; font-weight: 700; }"
        )

    @Slot(str)
    def _on_action_finished(self, action):
        self._set_operation_active(action, False)
        if action == "snapshot":
            self.snapshot_button.stop_running_appearance()
            self.status_snapshot_button.stop_running_appearance()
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

    @Slot(str)
    def _on_connection_lost(self, source):
        if source == self.settings.source:
            self._disconnected_source = source
            self._update_warning_banner()

    def _update_warning_banner(self):
        value = self._last_status.max_percent
        if self._disconnected_source is not None:
            self.set_banner_colors("#e8a100", "#151515")
            self.set_banner_text("CAMERA DISCONNECTED")
        elif self.simulate_warning_checkbox.get() or (
            value is not None and value > config.MAX_POWER_ALLOWED_PERCENT
        ):
            self.set_banner_colors("#ff0000", "#ffffff")
            shown = f"{value:.1f}%" if value is not None else "(simulated)"
            self.set_banner_text(f"TOO MUCH POWER! {shown}")
        else:
            self.set_banner_showing_state(False)
            return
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

    def _to_percent(self, raw):
        scale = self.shared.power_scale.get()
        return scale.to_percent(raw, bool(self.shared.background_subtracted.get()))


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


def _toggle_button(text, tooltip):
    button = QPushButton(text)
    button.setCheckable(True)
    button.setToolTip(tooltip)
    button.setFixedWidth(44)
    return button


# --- Private helpers ---


def _add_plot_setting(menu, label, control):
    if isinstance(control, Checkbox):
        action = menu.addAction(label)
        action.setCheckable(True)
        action.setChecked(control.get())
        action.triggered.connect(control.set_and_trigger)
    else:
        action = menu.addAction(f"{label}…")

        def edit():
            numeric_input = (
                QInputDialog.getInt
                if isinstance(control, IntSelector)
                else QInputDialog.getDouble
            )
            args = (
                menu.parentWidget(),
                label,
                label,
                control.get(),
                control.get_minimum(),
                control.get_maximum(),
            )
            if isinstance(control, FloatSelector):
                args += (control.widget.decimals(),)
            value, ok = numeric_input(*args)
            if ok:
                control.set_and_trigger(value)

        action.triggered.connect(edit)
    action.setEnabled(control.isEnabled())


def _fit_limit_help(reason):
    if reason == "ROI edge":
        return "Center near ROI edge. Enable Fit → Allow center outside ROI, or resize the ROI."
    if reason == "ROI width":
        return "Width near ROI size. Enable Fit → Allow widths larger than ROI, or resize the ROI."
    if reason == "frame edge":
        return "Center near camera frame edge. Move the beam farther inside the frame."
    setting = reason[0].upper() + reason[1:]
    return f"Width near the numeric limit. Change Fit → {setting}."


_MEDIAN_COLOR = "#ffffff"
_LOW_COLOR = "#7cf2c8"
_MEAN_COLOR = "#9454ed"
_HIGH_COLOR = "#ffda44"
_PEAK_COLOR = "#ff3b30"


class _BottomReadoutLabel(QLabel):
    def __init__(self):
        super().__init__()
        self.segments = []

    def sizeHint(self):
        hint = super().sizeHint()
        hint.setWidth(hint.width() + 4 * sum(badge for _, _, badge in self.segments))
        return hint

    def paintEvent(self, event):
        rect = self.contentsRect()
        metrics = self.fontMetrics()
        normal = self.palette().windowText().color()
        x = rect.left()
        with QPainter(self) as painter:
            for index, (text, color, badge) in enumerate(self.segments):
                if index:
                    painter.setPen(normal)
                    painter.drawText(
                        x,
                        rect.top(),
                        rect.right() - x + 1,
                        rect.height(),
                        Qt.AlignmentFlag.AlignVCenter,
                        " · ",
                    )
                    x += metrics.horizontalAdvance(" · ")
                remaining = rect.right() - x + 1
                if remaining <= (4 if badge else 0):
                    break
                text = metrics.elidedText(
                    text, Qt.TextElideMode.ElideRight, remaining - (4 if badge else 0)
                )
                width = metrics.horizontalAdvance(text)
                if badge:
                    painter.fillRect(
                        x, rect.top(), width + 4, rect.height(), QColor("#252525")
                    )
                painter.setPen(QColor(color) if color else normal)
                painter.drawText(
                    x + (2 if badge else 0),
                    rect.top(),
                    width + 1,
                    rect.height(),
                    Qt.AlignmentFlag.AlignVCenter,
                    text,
                )
                x += width + (4 if badge else 0)


def _format_bottom_value(value) -> str:
    if value is None or not isfinite(value):
        return ""
    if value == 0:
        return "0"
    number = Decimal(str(value))
    decimals = max(0, 2 - number.adjusted())
    rounded = Decimal(format(number, f".{decimals}f"))
    return format(rounded, f".{max(0, 2 - rounded.adjusted())}f")


def _read_dead_pixel_file() -> dict:
    try:
        return json.loads(config.DEAD_PIXELS_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
