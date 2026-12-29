"""Sidebar "Advanced" section: feedback, camera calibration, warnings and GUI settings."""

from __future__ import annotations  # MainWindow only in annotations: see TYPE_CHECKING

import logging
import sys
from pathlib import Path
from typing import TYPE_CHECKING

import pyapp_api
from cameras import Camera
from pyapp.DONT_CHANGE.toolkit.buttons import Button
from pyapp.DONT_CHANGE.toolkit.choices import Checkbox
from pyapp.DONT_CHANGE.toolkit.number_fields import FloatSelector, IntSelector
from pyapp.DONT_CHANGE.toolkit.sidebar import CollapsibleSection
from PySide6.QtWidgets import QFileDialog, QMessageBox
from src import config
from src.gui.sidebar.diagnostics import Diagnostics

if TYPE_CHECKING:
    from src.gui.main_window import MainWindow

log = logging.getLogger(__name__)

SIMULATED_LABEL = "Debug: Simulated beam"
UNDO_USB_DRIVER_TEXT = "Undo USB Driver Install…"
REPORT_TEXT = "Report a Problem or Request a Feature…"


class AdvancedControls:
    """Rarely changed settings; changes go to ``window``'s handlers."""

    def __init__(self, window: MainWindow) -> None:
        self._window = window
        self.diagnostics = Diagnostics(window.acquisition)
        self.max_power_selector = FloatSelector(
            lambda value: window.camera_manager.set_camera_limit(
                "max_power_allowed_percent", value
            ),
            start_value=Camera.max_power_allowed_percent,
            min_float=0,
            max_float=1e6,
            decimals=2,
            label="High power warning [%]",
            restore_closed_state=False,
        )
        self.max_power_selector.setToolTip(
            "Red banner and window above this peak power (default: "
            " MAX_POWER_ALLOWED_PERCENT in its settings.py, "
            "normally 99 %)."
        )
        self.max_power_selector.setEnabled(False)
        self.disable_power_warning_checkbox = Checkbox(
            window.status_reports.set_power_warning_disabled,
            "Disable high power banner for this camera",
            restore_closed_state=False,
        )
        self.disable_power_warning_checkbox.setEnabled(False)
        self.disable_power_warning_checkbox.setToolTip(
            "No red banner, red window and system alert at high power for the "
            "connected camera. The messages in the output follow "
            "their own setting."
        )
        self.disable_power_messages_checkbox = Checkbox(
            window.status_reports.set_power_messages_disabled,
            "Disable high power messages for this camera",
            restore_closed_state=False,
        )
        self.disable_power_messages_checkbox.setEnabled(False)
        self.disable_power_messages_checkbox.setToolTip(
            "No 'Power above ... %' and 'Power was above ...' messages in the output "
            "for the connected camera. The banner follows its own "
            "setting."
        )
        self.power_notification_checkbox = Checkbox(
            label="Windows notification at 100 % power", start_value=False
        )
        self.power_notification_checkbox.setObjectName("power_notification")
        self.power_notification_checkbox.setToolTip(
            "Also show a Windows notification when the power reaches 100 % of the "
            "camera range. The banner and the flashing taskbar button appear without it."
        )
        self.hide_integrated_camera = Checkbox(
            label="Hide integrated cameras", start_value=False
        )
        self.hide_integrated_camera.setObjectName("hide_integrated_camera")
        self.hide_integrated_camera.setToolTip(
            "Hide built-in webcams from the camera list. Clear this to select one again."
        )
        self.offer_package_installs = Checkbox(
            label="List installs for all camera types", start_value=False
        )
        self.offer_package_installs.setObjectName("offer_all_package_installs")
        self.offer_package_installs.setToolTip(
            "List 'Install support: ...' entries in the camera dropdown for every "
            "camera type whose Python package is missing. Off: only for cameras found "
            "on USB (network cameras need this on). Also looks for GigE Vision cameras "
            "without a wired network connection."
        )
        self.switch_usb_driver_button = Button(
            lambda: window.camera_installer.switch_usb_driver(),
            "Switch Camera to WinUSB…",
        )
        self.switch_usb_driver_button.setToolTip(
            "Use a connected USB3 Vision camera without the manufacturer's software: "
            "replaces its driver by the WinUSB driver of Windows. The manufacturer's "
            "programs then no longer find it. Needs an administrator. The camera "
            "dropdown offers this by itself if the manufacturer's software is missing."
        )
        self.switch_usb_driver_button.setEnabled(sys.platform == "win32")
        self.undo_usb_driver_button = Button(
            window.camera_installer.undo_usb_driver, UNDO_USB_DRIVER_TEXT
        )
        self.undo_usb_driver_button.setToolTip(
            "Remove the WinUSB driver that Camaconda gave a camera through 'Install USB "
            "driver' or 'Switch Camera to WinUSB'. Windows then uses the manufacturer's "
            "driver again if it is installed. Needs an administrator."
        )
        self.undo_usb_driver_button.setEnabled(sys.platform == "win32")
        self.open_camera_types_button = Button(
            window.camera_manager.open_camera_types_folder, "Open Camera Types Folder"
        )
        self.open_camera_types_button.setToolTip(
            "code/cameras: a folder with code and settings.py for each camera type, and "
            "the template for adding one. The connected camera's own files are under "
            "'Camera power scale'."
        )
        self.test_camera_button = Button(window.open_camera_test, "Test Camera…")
        self.test_camera_button.setToolTip(
            "Check the connection, frames, exposure and gain of the selected camera. "
            "The report helps with a bug report or when you add a camera type."
        )
        self.always_awake_checkbox = Checkbox(
            window.status_reports.set_always_awake, "Prevent screen dimming and sleep"
        )
        self.always_awake_checkbox.setObjectName("always_awake")
        self.always_awake_checkbox.setToolTip(
            "Keep the screen and computer on while Camaconda is open (Windows). "
            "Off: only during captures and long-term runs."
        )
        self.simulate_warning_checkbox = Checkbox(
            lambda _v: window.status_reports.update_warning_banner(),
            "Simulate High Power Warning",
        )
        self.simulate_warning_checkbox.restore_closed_state = False
        self.simulate_warning_checkbox.setToolTip(
            "Show the high power warning banner for testing"
        )
        self.simulated_beam_checkbox = Checkbox(
            window.camera_manager.toggle_simulated_beam, SIMULATED_LABEL
        )
        self.simulated_beam_checkbox.restore_closed_state = False
        self.simulated_beam_checkbox.setToolTip(
            "For trying things out without a camera: a synthetic beam (settings in "
            "cameras/simulated/settings.py) replaces the camera chosen above"
        )
        # the section is built later than this control: look it up when it changes
        self.recent_settings_count = IntSelector(
            lambda count: window.recently_used.set_count(count),
            start_value=config.RECENT_SETTINGS,
            min_int=1,
            max_int=config.RECENT_SETTINGS_MAX,
            label="Recently used entries",
        )
        self.recent_settings_count.setObjectName("recent_settings_count")
        self.recent_settings_count.setToolTip(
            "How many of the last changed settings 'Recently used' shows"
        )
        self.reset_gui_button = Button(
            lambda: window.gui_state.reset(), "Reset GUI on Next Start"
        )
        self.reset_gui_button.setToolTip("Start with default settings next time")
        self.report_button = Button(window.report_problem, REPORT_TEXT)
        launched = pyapp_api.launched()
        self.report_button.setEnabled(launched)
        self.report_button.setToolTip(
            "Opens a GitHub draft with versions and camera information. PyApp also "
            "includes recent cleaned output in the link. Review the draft before "
            "submitting it."
            if launched
            else "Start Camaconda through PyApp to send feedback."
        )
        self.open_camera_types_button.setEnabled(not config.COMPILED)

    def section(self) -> CollapsibleSection:
        # feedback on top, then the camera's calibration, warnings, the interface
        window = self._window
        return CollapsibleSection(
            "Advanced",
            self.report_button,
            window.camera_controls.calibration_section(),
            window.dead_pixel_controls.section(),
            CollapsibleSection(
                "Warnings",
                self.max_power_selector,
                self.disable_power_warning_checkbox,
                self.disable_power_messages_checkbox,
                self.power_notification_checkbox,
            ),
            window.performance.section(),
            CollapsibleSection(
                "Camera list",
                self.hide_integrated_camera,
                self.offer_package_installs,
                self.switch_usb_driver_button,
                self.undo_usb_driver_button,
            ),
            CollapsibleSection(
                "Interface",
                self.always_awake_checkbox,
                self.recent_settings_count,
                Button(lambda: window.important.choose(), "Important settings…"),
                Button(window.edit_sidebar_order, "Sidebar section order…"),
                Button(self.save_gui_profile, "Save GUI Settings…"),
                Button(self.load_gui_profile, "Load GUI Settings…"),
                self.reset_gui_button,
            ),
            CollapsibleSection(
                "Debug",
                self.simulated_beam_checkbox,
                self.simulate_warning_checkbox,
                self.diagnostics,
                self.test_camera_button,
                self.open_camera_types_button,
                expanded=False,
            ),
            Button(
                window.open_data_folder,
                "Open Data Folder",
                tooltip="Settings and camera calibrations on this computer. "
                "Close Camaconda before you change or delete them.",
            ),
            Button(
                window.show_licenses,
                "Licenses…",
                tooltip="License texts of Camaconda, Qt, Python and all packages",
            ),
            expanded=False,
        )

    def save_gui_profile(self) -> None:
        """Ask for a file and write the GUI settings to it."""
        window = self._window
        selected, _ = QFileDialog.getSaveFileName(
            window,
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
            window.gui_state.export_profile(path)
        except (OSError, TypeError, ValueError) as error:
            QMessageBox.warning(window, "Save GUI Settings", str(error))
        else:
            log.info(f"Saved GUI settings to {path.name}")

    def load_gui_profile(self) -> None:
        """Ask for a settings file; it applies at the next start."""
        window = self._window
        selected, _ = QFileDialog.getOpenFileName(
            window, "Load GUI Settings", "", "Camaconda settings (*.json)"
        )
        if not selected:
            return
        try:
            window.gui_state.load_profile(Path(selected))
        except (OSError, TypeError, ValueError) as error:
            QMessageBox.warning(window, "Load GUI Settings", str(error))
        else:
            message = "GUI settings will apply the next time Camaconda starts."
            log.info(message)
            QMessageBox.information(window, "Load GUI Settings", message)
