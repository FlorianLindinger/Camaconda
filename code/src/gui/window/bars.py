"""The top and bottom bars: their readouts, buttons and settings."""

import logging
import time
from functools import partial
from math import isfinite
from typing import TYPE_CHECKING

from pyapp.DONT_CHANGE.toolkit.buttons import Button
from pyapp.DONT_CHANGE.toolkit.choices import Checkbox
from pyapp.DONT_CHANGE.toolkit.item_order import complete_order, edit_item_order
from pyapp.DONT_CHANGE.toolkit.number_fields import FloatSelector, IntSelector
from pyapp.DONT_CHANGE.toolkit.terminal import message_color
from PySide6.QtCore import QObject, QPointF, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import QHBoxLayout, QLabel, QSizePolicy, QStatusBar, QWidget
from src import config
from src.gui.bottom_bar import (
    BAR_BUTTON_SETTINGS,
    BOTTOM_READOUTS,
    FIT_BOTTOM_VALUES,
    MODEL_FREE_SIZES,
    BarPlacement,
    BottomReadoutLabel,
    Readout,
    readout_segments,
    readout_values,
)
from src.gui.icons import (
    draw_bolt,
    draw_flag,
    draw_target,
    draw_window,
    draw_zoom_in,
    draw_zoom_out,
    set_symbol,
)
from src.gui.image_drawing import distance_text
from src.gui.label_field import LabelField
from src.gui.per_camera import camera_icon, with_note
from src.gui.sidebar.advanced import REPORT_TEXT
from src.gui.sidebar.display import RoiMode
from src.gui.sidebar.performance import SHORT_NAMES

if TYPE_CHECKING:
    from src.gui.main_window import MainWindow

log = logging.getLogger(__name__)


class Bars(QObject):
    """The top and bottom bars: their readouts, buttons and settings."""

    def __init__(self, window: "MainWindow") -> None:
        super().__init__()
        self.window = window
        self._bottom_order: list[str] = []

    def load_state(self) -> None:
        """Read the saved order of the readouts, once the window has its settings."""
        self._bottom_order = complete_order(
            self.window.gui_state.string_list(
                "bottom_bar/readout_order", ["fit_error"]
            ),
            BOTTOM_READOUTS,
        )

    def build_status_bar(self):
        status_bar = self.window.statusBar()
        status_bar.setStyleSheet("QStatusBar::item { border: none; }")
        self.bottom_timer = QTimer(self.window)
        self.bottom_timer.setSingleShot(True)
        # coarse (the default): Windows has few precise timers and warns when they run out
        self.bottom_timer.timeout.connect(self.refresh_bottom_bar)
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
        self.status_readouts.quality_clicked.connect(
            self.window.status_reports.check_conditions
        )
        self.health_timer = QTimer(self.window)
        self.health_timer.timeout.connect(self.window.status_reports.refresh_health)
        self.health_timer.start(250)
        self._quality_timer = QTimer(self.window)
        self._quality_timer.timeout.connect(self.window.status_reports.refresh_quality)
        self._quality_timer.start(round(1000 * config.QUALITY_UPDATE_PERIOD_S))
        self.status_activity = QLabel("")
        self.status_activity.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        self.status_activity.setStyleSheet("color: #e5484d; font-weight: 700;")
        self.status_bg_button = Button(
            self.window.captures.on_take_background_click,
            "Take BG",
            tooltip="Take background (Ctrl+B)",
        )
        self.status_label_field = LabelField(
            self.window.captures.on_label_change, self.window.captures.on_snapshot_click
        )
        self.status_label_field.set_recent(self.window.state.recent_labels)
        self.status_snapshot_button = Button(
            self.window.captures.on_snapshot_click, "", tooltip="Save snapshot (Ctrl+S)"
        )
        self.status_screenshot_button = Button(
            self.window.captures.on_screenshot_click,
            "",
            tooltip="Save annotated screenshot",
        )
        set_symbol(self.status_screenshot_button.widget, draw_window)
        self.status_screenshot_button.widget.setAccessibleName(
            "Save annotated screenshot"
        )
        self.status_bg_checkbox = Checkbox(
            self.window.captures.on_subtract_background_change,
            restore_closed_state=False,
        )
        self.status_bg_button.widget.setAccessibleName("Take background")
        self.status_snapshot_button.widget.setAccessibleName("Snapshot")
        self.status_bg_checkbox.widget.setText("Sub. BG")
        self.status_bg_checkbox.setToolTip(
            "Subtract the saved background. Block the beam first if no background is saved."
        )
        self.status_help_button = Button(
            self.window.show_shortcuts,
            "?",
            tooltip="Keyboard shortcuts and mouse controls",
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
            self.window.camera_controls.exposure_selector.set_and_trigger
        )
        self.status_conditions_button = Button(
            self.window.status_reports.check_conditions,
            "Check",
            tooltip="Check conditions: list what could spoil a measurement now",
        )
        self.status_measure_button = Button(
            self.toggle_measure, "Measure", tooltip="Measure a distance: click two "
            "points in the image (M). Esc or right click ends it."
        )  # fmt: skip
        self.status_record_button = Button(
            self.window.captures.on_record_click,
            "",
            tooltip="Start or stop recording (Ctrl+R)",
        )
        self.status_record_button.widget.setAccessibleName("Record")
        self.status_captures_button = Button(
            self.window.captures.open_captures_folder,
            "",
            tooltip="Open the captures folder",
        )
        self.status_captures_button.widget.setAccessibleName("Open captures folder")
        self.set_icons()
        self.status_report_button = Button(
            self.window.report_problem, "", tooltip=REPORT_TEXT.removesuffix("…")
        )
        set_symbol(self.status_report_button.widget, draw_flag)
        self.status_report_button.widget.setAccessibleName("Report a problem")
        self.status_average_selector = IntSelector(
            self.window.camera_controls.camera_avg_selector.set_and_trigger,
            label="Avg.", start_value=1, min_int=1, max_int=1000,
            restore_closed_state=False,
        )  # fmt: skip
        self.status_average_selector.setToolTip(
            with_note(
                "Average frames: moving average for the image, measurements and saves"
            )
        )
        self.status_auto_exposure_checkbox = Checkbox(
            self.window.camera_controls.auto_exposure_checkbox.set_and_trigger,
            "Auto exp.",
            restore_closed_state=False,
        )
        self.status_auto_exposure_checkbox.setToolTip(
            self.window.camera_controls.auto_exposure_checkbox.toolTip()
        )
        self.status_digital_gain_selector = (
            self.window.camera_manager.make_digital_gain_selector(inline=True)
        )
        self.status_zoom_controls = QWidget()
        zoom_layout = QHBoxLayout(self.status_zoom_controls)
        zoom_layout.setContentsMargins(0, 0, 0, 0)
        zoom_layout.setSpacing(2)
        self._zoom_buttons: list[Button] = []
        for draw, factor, name in (
            (draw_zoom_in, 1.25, "Zoom in"),
            (draw_zoom_out, 1 / 1.25, "Zoom out"),
        ):
            button = Button(
                partial(self.window.camera_views.zoom_region, factor),
                "",
                tooltip=f"{name}: the ROI in ROI mode, the view in Zoomed mode",
            )
            set_symbol(button.widget, draw)
            button.widget.setAccessibleName(name)
            zoom_layout.addWidget(button)
            self._zoom_buttons.append(button)
        self.status_center_button = Button(
            self.window.camera_views.center_on_peak,
            "",
            tooltip="Center on the brightest pixel of the whole image: moves the ROI in "
            "ROI mode, the view in Zoomed mode",
        )
        set_symbol(self.status_center_button.widget, draw_target)
        self.status_center_button.widget.setAccessibleName("Center on peak")
        self.status_performance_button = Button(self._cycle_performance, "")
        set_symbol(self.status_performance_button.widget, draw_bolt)
        self.status_performance_button.widget.setAccessibleName("Performance preset")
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
            "center_peak": self.status_center_button,
            "zoom": self.status_zoom_controls,
            "performance": self.status_performance_button,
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
        if self.window.output_terminal is not None:
            self.window.output_terminal.message_changed.connect(
                self._on_message_changed
            )

    def _build_top_bar(self) -> None:
        """Bar above the panels with the items placed "Top"; hidden while empty."""
        self.top_bar = QStatusBar()
        self.top_bar.setObjectName("top_bar")
        self.top_bar.setSizeGripEnabled(False)
        self.top_bar.setStyleSheet(self.window.statusBar().styleSheet())
        self.top_readouts = BottomReadoutLabel()
        self.top_readouts.setTextFormat(Qt.TextFormat.PlainText)
        self.top_readouts.setMinimumWidth(1)
        self.top_readouts.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred
        )
        self.top_readouts.hide()
        self.top_readouts.quality_clicked.connect(
            self.window.status_reports.check_conditions
        )
        self.top_bar.addWidget(self.top_readouts, 1)
        self.top_bar.hide()
        # full width: above the sidebar and the main area (with its banners)
        index = self.window.frame_layout.indexOf(self.window.sidebar_main_splitter)
        self.window.frame_layout.insertWidget(index, self.top_bar)
        self._bars = {
            BarPlacement.TOP: self.top_bar,
            BarPlacement.BOTTOM: self.window.statusBar(),
        }
        self._bar_readouts = {
            BarPlacement.TOP: self.top_readouts,
            BarPlacement.BOTTOM: self.status_readouts,
        }
        self._bar_scale = dict.fromkeys(self._bars, 1.0)

    def _update_bottom_controls(self) -> set[str]:
        """Keys of the bar controls to show (in either bar); fits button widths."""
        recording = self.window.acquisition.recorder.is_recording
        self.status_record_button.widget.setIcon(self._record_icons[recording])
        self.status_record_button.widget.setToolTip(
            "Stop recording (Ctrl+R)" if recording else "Start recording (Ctrl+R)"
        )
        # the bar copies follow their sidebar settings
        camera = self.window.camera_controls
        average, auto = self.status_average_selector, self.status_auto_exposure_checkbox
        average.setEnabled(camera.camera_avg_selector.isEnabled())
        if average.get() != camera.camera_avg_selector.get():
            average.set(camera.camera_avg_selector.get())
        auto.setEnabled(camera.auto_exposure_checkbox.isEnabled())
        if auto.get() != camera.auto_exposure_checkbox.get():
            auto.set(camera.auto_exposure_checkbox.get())
        performance = self.window.performance
        preset = performance.preset_dropdown.get()
        self.status_performance_button.widget.setText(SHORT_NAMES[preset])
        self.status_performance_button.widget.setToolTip(
            f"Performance: {preset}. Click for {performance.next_preset}."
        )
        selected = set()
        for key, control in self.status_controls.items():
            place = self.window.bar_controls.button_places[key].get()
            enabled = place != BarPlacement.OFF
            if key == "exposure":
                enabled = (
                    enabled
                    and self.window.camera_controls.exposure_selector.isEnabled()
                )
            elif key == "report":
                enabled = (
                    enabled and self.window.advanced_controls.report_button.isEnabled()
                )
            elif key in ("zoom", "center_peak"):  # not for the whole image
                enabled = (
                    enabled
                    and self.window.display_controls.roi_mode_radio.get()
                    != RoiMode.FULL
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

    def _cycle_performance(self) -> None:
        self.window.performance.cycle()
        self.refresh_bottom_bar()

    def set_icons(self) -> None:
        """Draw the icons in the text color, also after it changed."""
        color = self.window.palette().buttonText().color()
        self.status_snapshot_button.widget.setIcon(camera_icon(color))
        self.status_captures_button.widget.setIcon(_folder_icon(color))
        self._record_icons = (_record_icon(color), _stop_icon())
        recording = self.window.acquisition.recorder.is_recording
        self.status_record_button.widget.setIcon(self._record_icons[recording])

    def _scale_bottom_controls(self) -> None:
        """Size the fixed-width bar controls for the font size of their bar."""

        def scale(key: str) -> float:
            return self._bar_scale[self._control_bar[key]]

        self.status_exposure_selector.setFixedWidth(round(260 * scale("exposure")))
        self.status_digital_gain_selector.setFixedWidth(
            round(206 * scale("visual_gain"))
        )
        self.status_average_selector.setFixedWidth(round(90 * scale("averaging")))
        # shrinks in a narrow window
        self.status_label_field.setMinimumWidth(round(100 * scale("label")))
        self.status_label_field.setMaximumWidth(round(420 * scale("label")))
        for key, button in (
            ("snapshot", self.status_snapshot_button),
            ("screenshot", self.status_screenshot_button),
            ("record", self.status_record_button),
            ("captures", self.status_captures_button),
            ("report", self.status_report_button),
            ("center_peak", self.status_center_button),
            *(("zoom", button) for button in self._zoom_buttons),
            ("performance", self.status_performance_button),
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
        self.refresh_bottom_bar()

    def toggle_measure(self):
        self.window.image_view.set_measure_mode(not self.window.image_view.measure_mode)

    def on_measure_mode_changed(self, enabled: bool) -> None:
        self.status_measure_button.widget.setText("Stop" if enabled else "Measure")
        if enabled:
            log.info("Measuring: click two points in the image (Esc ends).")

    def on_distance_measured(self, dx: float, dy: float) -> None:
        log.info(
            f"Distance: {distance_text(dx, dy, self.window.settings.pixel_size_um)}"
        )

    def on_bottom_settings_change(self, *_):
        if not self.window.state.ui_built:
            return
        self._place_bar_items()
        controls = self.window.bar_controls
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
        self.window.settings.bottom_size_readouts = frozenset(
            key
            for key in MODEL_FREE_SIZES
            if controls.readout_places[key].get() != BarPlacement.OFF
        )
        controls.readout_places["fit_error"].setVisible(
            not self.bottom_requires_fit_error()
        )
        self.window.drawing.sync_fit_demand()
        self.hide_bar_settings_in_important()
        self.refresh_bottom_bar()

    def _speed_tips(self) -> str:
        """What the user could change while processing limits the frame rate.

        Ordered by the effect measured with the simulated camera: the fit, the
        Metrics and profile redraws, then frame averaging.
        """
        if not self.window.state.last_status.fps_limit.startswith("processing"):
            return ""
        visible = self.window.state.visible_docks
        fit_rate = self.window.fit_controls.fit_rate_selector.get()
        tips = [
            text
            for active, text in (
                (
                    self.window.settings.fit_enabled
                    and (fit_rate == 0 or fit_rate > 5),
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
                    self.window.settings.camera_average_frames > 1,
                    "average fewer frames",
                ),
                ("height_map" in visible, "hide the 3D tab"),
                (
                    self.window.acquisition.recorder.is_recording,
                    "record raw TIFF only or keep every n-th frame",
                ),
            )
            if active
        ]
        return "\nFaster: " + "; ".join(tips) if tips else ""

    def hide_bar_settings_in_important(self) -> None:
        """The Important section leaves out the settings a bar shows."""
        places = self.window.bar_controls.button_places
        self.window.important.leave_out(
            name
            for key, name in BAR_BUTTON_SETTINGS.items()
            if places[key].get() != BarPlacement.OFF
        )

    def _place_bar_items(self) -> None:
        """Move the bar controls and the messages into the bar chosen for them."""
        keys = list(self.status_controls)
        for key, control in self.status_controls.items():
            place = self.window.bar_controls.placement(
                self.window.bar_controls.button_places[key]
            )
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
        place = self.window.bar_controls.placement(self.window.bar_controls.messages)
        if place not in (BarPlacement.OFF, self._message_bar):
            self._bars[self._message_bar].removeWidget(self.status_message)
            self._bars[place].addPermanentWidget(self.status_message)
            self._message_bar = place

    def bottom_requires_fit_error(self):
        """A fit value is shown: its bar shows the fit error too."""
        return any(
            self.window.bar_controls.readout_places[key].get() != BarPlacement.OFF
            for key in FIT_BOTTOM_VALUES
        )

    def edit_bottom_order(self):
        order = edit_item_order(
            self.window, "Bar readout order", BOTTOM_READOUTS, self._bottom_order
        )
        if order is not None:
            self._bottom_order = order
            if not self.window.gui_state.do_not_save_on_next_close:
                self.window.gui_state.setValue("bottom_bar/readout_order", order)
            self.refresh_bottom_bar()

    def refresh_bottom_bar(self):
        """Update the readouts, controls and message of the top and bottom bars."""
        self.bottom_timer.stop()
        self.window.state.last_bottom_update = time.monotonic()
        status = self.window.state.last_status
        markers = {}
        for key, marker in (
            ("x_marker", self.window.image_view.x_marker),
            ("circle_marker", self.window.image_view.circle_marker),
        ):
            if (
                self.window.bar_controls.readout_places[key].get() != BarPlacement.OFF
                and marker.isVisible()
            ):
                markers[key] = self.window.camera_views.marker_position(marker)
        values = readout_values(
            status,
            fit_enabled=self.window.settings.fit_enabled,
            pixel_size_um=self.window.settings.pixel_size_um,
            normalize_d80=self.window.metrics_controls.normalize_d80.get(),
            marker_positions=markers,
            quality=self.window.state.quality,
        )
        buttons = self._update_bottom_controls()
        self.update_bar_exposure_hint("exposure" in buttons)
        for place in self._bars:
            self._set_bar_readouts(place, values, buttons)

    def update_bar_exposure_hint(self, shown: bool) -> None:
        """Highlight the bar's exposure label when a live peak can be corrected."""
        label = self.status_exposure_selector.label
        if label is None:
            return
        camera = self.window.state.camera
        exposure = self.window.settings.exposure
        peak = self.window.state.last_status.max_percent
        text, hint = "Exp.", ""
        if (
            shown
            and camera is not None
            and self.window.state.disconnected_source is None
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

    def _set_bar_readouts(
        self, place: BarPlacement, values: dict[str, Readout], buttons: set[str]
    ) -> None:
        """Fill one bar's readouts; drop the help button and rates if too narrow."""
        bar = self._bars[place]
        enabled = {
            key
            for key, row in self.window.bar_controls.readout_places.items()
            if row.get() == place
        }
        # the fit error goes with the fit values (its own choice is hidden then)
        force_fit_error = bool(enabled & FIT_BOTTOM_VALUES)
        if self.bottom_requires_fit_error():
            enabled.discard("fit_error")
        segments = readout_segments(
            values,
            self._bottom_order,
            enabled,
            force_fit_error=force_fit_error,
            fit_error_thresholds=self.window.fit_controls.error_thresholds,
            dimmed=(
                {"fit_angle": "not fitted: symmetric fit"}
                if self.window.settings.symmetric_fit
                else None
            ),
            fps_limit=self.window.state.last_status.fps_limit + self._speed_tips(),
            quality_details=self.window.state.quality[1]
            if self.window.state.quality
            else "",
            fitted_beam_px=self.window.state.last_status.fitted_beam_px,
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
            and self.window.bar_controls.messages.get() != BarPlacement.OFF
            and not self.window.sidebar.is_expanded()
        )
        message = (
            self.status_message.sizeHint().width() + 5
            if show_message and self.status_message.text()
            else 0
        )
        if place == BarPlacement.BOTTOM:
            width = self.window.width()
        else:  # the top bar spans the window's frame
            area = bar.parentWidget()
            width = area.width() if area is not None else self.window.width()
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


# --- Private helpers ---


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
