"""Warnings, notifications and the state of running measurements."""

import logging
import threading
import time
from functools import partial
from math import ceil, isfinite
from typing import TYPE_CHECKING

import pyapp_api
from cameras import Camera
from cameras.file_source import FileCamera
from PySide6.QtCore import QObject, Qt, QTimer, QUrl, Slot
from PySide6.QtGui import QColor, QDesktopServices, QPalette
from PySide6.QtWidgets import (
    QApplication,
    QLabel,
    QMessageBox,
    QSizePolicy,
    QStyle,
    QSystemTrayIcon,
)
from src import config
from src.analysis.processing import strip_html
from src.core.power import set_windows_awake
from src.core.saving import save_camera_limits
from src.core.session import active_session
from src.core.state import Status
from src.gui.bottom_bar import QUALITY_TITLE, BarPlacement, fit_limit_help
from src.gui.readiness import Check, ReadinessDialog, readiness_checks
from src.gui.sidebar.display import POWER_BAR_FILLS

if TYPE_CHECKING:
    from src.gui.main_window import MainWindow

log = logging.getLogger(__name__)


class StatusReports(QObject):
    """Warnings, notifications and the state of running measurements."""

    def __init__(self, window: "MainWindow") -> None:
        super().__init__()
        self.window = window
        self._always_awake = False  # the user's choice, also without an operation
        self._awake_requested = False
        self._readiness_dialog: ReadinessDialog | None = None  # made when first opened
        self._taskbar_progress: tuple[float | None, str] | None = None
        self._tray_notification: QSystemTrayIcon | None = None
        self._saturation_tint = False
        self._banner_clear_since: float | None = None  # warning cause gone since
        self._reminder_level: float | None = None

    def load_state(self) -> None:
        """Read the saved mark of the signal bar, once the window has its settings."""
        # gold signal bar arrow: only a mark to remember a level, no effect
        self._reminder_level = _fraction_or_none(
            self.window.gui_state.value("power_bar/reminder_percent", 50.0)
        )
        self._banner_timer = QTimer(self.window, singleShot=True)
        self._banner_timer.timeout.connect(self.update_warning_banner)

    def build_mode_banner(self) -> QLabel:
        """Narrow strip above the panels naming the display modes that are on."""
        banner = QLabel()
        banner.setObjectName("mode_banner")
        banner.setAlignment(Qt.AlignmentFlag.AlignCenter)
        banner.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        banner.setStyleSheet(
            "background: #7b2ff7; color: #ffffff; font-weight: 700; padding: 2px;"
        )
        banner.hide()
        # above the panels; the high power warning is drawn over them (WarningBanner)
        self.window.main_area_layout.insertWidget(1, banner)
        return banner

    def reset_peak_hold(self):
        self.window.acquisition.reset_peak_hold()

    def _readiness(self) -> list[Check]:
        return readiness_checks(
            self.window.acquisition.quality_flags(),
            self.window.acquisition.camera.camera,
            self.window.settings,
            self.window.shared.beam_sizes.get() or {},
            self.window.acquisition.background_status(),
        )

    def check_conditions(self) -> None:
        """Open the list of what could spoil a measurement."""
        if self._readiness_dialog is None:
            self._readiness_dialog = ReadinessDialog(
                self.window,
                self._readiness,
                {
                    "background": (
                        "Take Background",
                        self.window.captures.retake_background,
                    ),
                    "pixel_size": (
                        "Show Setting",
                        partial(self._find_setting, "pixel size"),
                    ),
                },
            )
        self._readiness_dialog.show()
        self._readiness_dialog.raise_()

    def _find_setting(self, text: str) -> None:
        self.window.sidebar.set_expanded_state(True)
        self.window.sidebar.search.setText(text)

    def refresh_health(self) -> None:
        self.update_activity()
        self.window.camera_views.sync_image_title()
        self.window.camera_views.check_start_zoom()

    def refresh_quality(self) -> None:
        issues = self.window.acquisition.quality_flags()
        reasons = [reason for found in issues.values() for reason in found]
        details = f"{QUALITY_TITLE} (click for all checks)\n" + "\n".join(
            f"{method} · {reason}"
            for method, found in issues.items()
            for reason in found
        )
        limits = self.window.state.last_status.fit_limits
        if limits and self.window.settings.fit_enabled:
            details += "\n" + "\n".join(fit_limit_help(reason) for reason in limits)
        # the bar names the first problem briefly, the hover text explains them all
        text = reasons[0].split(" — ")[0] if reasons else ""
        if len(reasons) > 1:
            text += f" (+{len(reasons) - 1})"
        connected = self.window.acquisition.camera.connected
        quality = (text, details) if connected and reasons else None
        if quality != self.window.state.quality:
            self.window.state.quality = quality
            if (
                self.window.bar_controls.readout_places["quality"].get()
                != BarPlacement.OFF
            ):
                self.window.bars.refresh_bottom_bar()

    def update_activity(self):
        parts = []
        if self.window.acquisition.recorder.is_recording:
            parts.append("● " + self.window.acquisition.recorder.health())
        if self.window.stability_panel.run.running:
            parts.append("● RUN")
        self.window.bars.status_activity.setText("  ".join(parts))
        self._update_taskbar_progress()

    def _update_taskbar_progress(self) -> None:
        """The taskbar button shows how far long measurements are (PyApp only)."""
        run = self.window.stability_panel.run
        measurements = (
            (
                self.window.acquisition.recorder.is_recording,
                self.window.acquisition.recorder.progress,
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

    def set_operation_active(self, operation: str, active: bool) -> None:
        if active:
            self.window.state.active_operations.add(operation)
        else:
            self.window.state.active_operations.discard(operation)
        self._update_sleep_request()
        if operation == "stability":
            self.window.settings.stability_enabled = active
            self.window.drawing.sync_fit_demand()

    def _update_sleep_request(self):
        active = bool(self.window.state.active_operations)
        self.window.settings.capture_active = active
        awake = active or self._always_awake
        if awake == self._awake_requested:
            return
        self._awake_requested = awake
        try:
            set_windows_awake(awake)
        except OSError as error:
            log.warning(f"{error}")

    def set_always_awake(self, always: bool) -> None:
        self._always_awake = always
        self._update_sleep_request()

    @Slot(object)
    def on_status(self, status: Status):
        self.window.state.last_status = status
        if status.max_percent is not None:
            self.window.power_column.show_value(status.max_percent)
        self.update_power_markers(status)
        self.update_power_palette()
        self.update_warning_banner()
        self.window.camera_manager.auto_lower_exposure(status)
        now = time.monotonic()
        if now - self.window.state.last_range_update >= 0.2:
            self.window.state.last_range_update = now
            rates = self.window.shared.size_rates.get()
            self.window.metrics_controls.size_rate_label.setText(
                f"D4σ {rates[1]:.1f} Hz   D80 {rates[2]:.1f} Hz"
                if rates and time.perf_counter() - rates[0] < 2
                else "D4σ —   D80 —"
            )
            for label, title, values in (
                (
                    self.window.display_controls.cmap_range_label,
                    "Current full range",
                    status.image_range_percent,
                ),
                (
                    self.window.display_controls.cmap_roi_range_label,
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
        if not self.window.bars.bottom_timer.isActive():
            remaining = 1 / self.window.bar_controls.rate.get() - (
                time.monotonic() - self.window.state.last_bottom_update
            )
            if remaining <= 0:
                self.window.bars.refresh_bottom_bar()
            else:
                self.window.bars.bottom_timer.start(ceil(1000 * remaining))

    def on_power_level_dragged(self, fraction: float) -> None:
        self._reminder_level = fraction
        self.window.gui_state.setValue(
            "power_bar/reminder_percent", round(100 * fraction, 1)
        )
        self.sync_power_level()

    def sync_power_level(self):
        auto = None
        self.window.camera_controls.auto_exposure_target.set_maximum(
            self.window.camera_controls.auto_exposure_level.get() - 0.1
        )
        if (
            self.window.state.camera is not None
            and self.window.camera_manager.auto_exposure_available()
        ):
            auto = self.window.camera_controls.auto_exposure_level.get() / 100
        progress = self.window.power_bar.progress
        progress.set_draggable_level(self._reminder_level)
        progress.set_draggable_level(auto, "exposure")

    def on_power_arrow_moved(self, key: str, fraction: float) -> None:
        if key == "exposure":
            self.window.camera_controls.auto_exposure_level.set_and_trigger(
                round(100 * fraction, 1)
            )

    def update_power_palette(self) -> None:
        self.window.power_column.show_fill_colors(
            self.window.state.last_status,
            self.window.display_controls.power_bar_colormap.get() == POWER_BAR_FILLS[0],
        )

    def update_power_markers(self, status: Status) -> None:
        notes = []
        if self._reminder_level is not None:
            notes.append(
                f"The gold arrow only marks a level to remember "
                f"({100 * self._reminder_level:.1f} %); drag it by its grip. "
                "The warning level is Advanced → Warnings → High power warning [%]."
            )
        if (
            self.window.state.camera is not None
            and self.window.camera_manager.auto_exposure_available()
        ):
            notes.append(
                f"Drag the black arrow to set where the exposure is lowered "
                f"automatically ({self.window.camera_controls.auto_exposure_level.get():g} %, down to "
                f"{self.window.camera_controls.auto_exposure_target.get():g} %)."
            )
        self.window.power_column.show_statistics(status, notes)

    def show_start_message(self, message: str) -> None:
        """Say where the data folder is, without holding up the live image."""
        box = QMessageBox(self.window)
        box.setObjectName("start_message")
        box.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        box.setIcon(QMessageBox.Icon.Information)
        box.setWindowTitle("Welcome to Camaconda")
        box.setText(message)
        folder = QUrl.fromLocalFile(str(config.DATA_DIR))
        box.addButton("Open Folder", QMessageBox.ButtonRole.ActionRole).clicked.connect(
            lambda: QDesktopServices.openUrl(folder)
        )
        ok = box.addButton(QMessageBox.StandardButton.Ok)
        box.setDefaultButton(ok)
        box.setEscapeButton(ok)  # else the box refuses to close with the app
        box.setModal(False)
        box.show()

    @Slot(str)
    def notify_camera_run(self, camera_name: str) -> None:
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
        """A Windows notification: PyApp's where it works, else Qt's tray icon."""
        if config.COMPILED or pyapp_api.launched():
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
            icon = self.window.windowIcon()
            if icon.isNull():
                icon = self.window.style().standardIcon(
                    QStyle.StandardPixmap.SP_ComputerIcon
                )
            self._tray_notification = QSystemTrayIcon(icon, self.window)
            self._tray_notification.setToolTip(config.APP_NAME)
            self._tray_notification.show()
        self._tray_notification.showMessage(title, message, icon_type)

    @Slot(float)
    def notify_saturation(self, value: float) -> None:
        if self.power_warning_enabled() and QApplication.platformName() == "windows":
            if not pyapp_api.flash():
                QApplication.alert(self.window, 6000)
            if not self.window.advanced_controls.power_notification_checkbox.get():
                return
            self._show_tray_message(
                "Camaconda high power warning",
                f"Full-frame raw power reached {value:.1f} % of camera full scale.",
                QSystemTrayIcon.MessageIcon.Warning,
            )

    def power_warning_enabled(self) -> bool:
        return (
            self.window.state.camera is None
            or self.window.state.camera.power_warning_enabled
        )

    def set_power_warning_disabled(self, disabled: bool) -> None:
        camera = self.window.state.camera
        enabled = not disabled
        if camera is None or enabled == camera.power_warning_enabled:
            return
        warning_checkbox = self.window.advanced_controls.disable_power_warning_checkbox
        if disabled:
            answer = QMessageBox.question(
                self.window,
                "Disable high power banner?",
                "Disable the high power banner for this camera? Camaconda will remember "
                "this choice and stop alerting you about high power. The messages in "
                "the output are switched off separately.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if self.window.state.camera is not camera:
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
        self.window.camera_manager.load_camera_limits(camera)
        self.update_warning_banner(immediate=True)

    def set_power_messages_disabled(self, disabled: bool) -> None:
        camera = self.window.state.camera
        if camera is None or disabled != camera.power_messages_enabled:
            return
        camera.power_messages_enabled = not disabled
        try:
            save_camera_limits(camera)
        except OSError as error:
            camera.power_messages_enabled = disabled
            self.window.camera_manager.load_camera_limits(camera)
            log.error(f"Could not save camera limits: {error}")

    def update_window_title(self) -> None:
        camera = self.window.state.camera
        title = config.APP_NAME  # the camera is shown in the sidebar, not here
        folder = active_session()
        if folder is not None:
            title += f"   [SESSION — {folder.name}]"
        if camera is not None and camera.is_simulated:
            title += "   [NOT A REAL CAMERA]"
        if isinstance(camera, FileCamera):
            title += f"   [OFFLINE — {camera.path.name}]"
        self.window.setWindowTitle(title)

    @Slot(str)
    def print_html(self, html: str) -> None:
        if self.window.output_terminal is not None:
            self.window.output_terminal.log(html)
        else:
            log.info(strip_html(html))

    def update_warning_banner(self, immediate: bool = False) -> None:
        """Show the signal/disconnect banner; hide it once the cause is gone a while.

        ``immediate``: hide without waiting (a camera was chosen or disconnected).
        """
        value = self.window.state.last_status.max_percent
        limit = (
            self.window.state.camera.max_power_allowed_percent
            if self.window.state.camera
            else Camera.max_power_allowed_percent
        )
        warning_enabled = self.power_warning_enabled()
        # the window turns red whenever the red banner is due
        high_power = (
            warning_enabled
            and self.window.state.disconnected_source is None
            and (
                self.window.advanced_controls.simulate_warning_checkbox.get()
                or (value is not None and (value >= 100 or value > limit))
            )
        )
        if high_power != self._saturation_tint:
            self._saturation_tint = high_power
            palette = QPalette()
            if high_power:
                palette.setColor(QPalette.ColorRole.Window, QColor("#a32828"))
            central = self.window.centralWidget()
            if central is not None:
                central.setPalette(palette)
                central.setAutoFillBackground(high_power)
        if self.window.state.disconnected_source is not None:
            self.window.set_banner_colors("#e8a100", "#151515")
            self.window.set_banner_text("CAMERA DISCONNECTED")
        elif high_power:
            self.window.set_banner_colors("#ff0000", "#ffffff")
            shown = f"{value:.1f}%" if value is not None else "(simulated)"
            self.window.set_banner_text(f"HIGH POWER! {shown}")
        else:
            # brief dips below the limit must not make the banner flicker
            now = time.perf_counter()
            if self._banner_clear_since is None:
                self._banner_clear_since = now
            waited = now - self._banner_clear_since
            if immediate or not warning_enabled or waited >= config.BANNER_HOLD_S:
                self.window.set_banner_showing_state(False)
            elif self.window.get_banner_showing_state():
                self._banner_timer.start(
                    max(1, round((config.BANNER_HOLD_S - waited) * 1000))
                )
            return
        self._banner_clear_since = None
        self._banner_timer.stop()
        self.window.set_banner_showing_state(True)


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
