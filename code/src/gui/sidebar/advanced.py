"""Sidebar "Advanced" section: warning level, camera list, debug and GUI settings."""

from __future__ import annotations  # MainWindow only in annotations: see TYPE_CHECKING

import logging
from pathlib import Path
from typing import TYPE_CHECKING

import pyapp_api
from cameras import Camera
from PySide6.QtWidgets import QFileDialog, QLabel, QMessageBox
from src import config
from src.gui.qt_helpers import (
    Button,
    Checkbox,
    CollapsibleSection,
    FloatSelector,
    IntSelector,
)
from src.gui.sidebar.diagnostics import Diagnostics

if TYPE_CHECKING:
    from src.gui.main_window import MainWindow

log = logging.getLogger(__name__)


class AdvancedControls:
    """Rarely changed settings; changes go to ``window``'s handlers."""

    def __init__(self, window: MainWindow) -> None:
        self._window = window
        self.diagnostics = Diagnostics(window.acquisition)
        self.max_power_selector = FloatSelector(
            lambda value: window._set_camera_limit("max_power_allowed_percent", value),
            start_value=Camera.max_power_allowed_percent,
            min_float=0,
            max_float=1e6,
            decimals=2,
            label="High power warning [%]",
            restore_closed_state=False,
        )
        self.max_power_selector.setToolTip(
            "Red banner above this peak power. Not remembered: every connection "
            "starts at the camera's own level (MAX_POWER_ALLOWED_PERCENT in its "
            "settings.py, normally 99 %)."
        )
        self.max_power_selector.setEnabled(False)
        self.max_power_note = QLabel("Not remembered: resets to the camera's level.")
        self.max_power_note.setWordWrap(True)
        self.max_power_note.setEnabled(False)  # grey: a note, not a control
        self.disable_power_warning_checkbox = Checkbox(
            window._set_power_warning_disabled,
            "Disable high power banner for this camera",
            restore_closed_state=False,
        )
        self.disable_power_warning_checkbox.setEnabled(False)
        self.disable_power_warning_checkbox.setToolTip(
            "No red banner, red window and system alert at high power for the "
            "connected camera; remembered for it. The messages in the output follow "
            "'Disable high power messages'."
        )
        self.disable_power_messages_checkbox = Checkbox(
            lambda disabled: setattr(
                window.settings, "print_power_warnings", not disabled
            ),
            "Disable high power messages",
        )
        self.disable_power_messages_checkbox.setObjectName("disable_power_messages")
        self.disable_power_messages_checkbox.setToolTip(
            "No 'Power above ... %' and 'Power was above ...' messages in the "
            "output (all cameras). The banner follows its own setting."
        )
        self.hide_integrated_camera = Checkbox(
            label="Hide integrated cameras", start_value=False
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
            lambda _v: window._update_warning_banner(), "Simulate High Power Warning"
        )
        self.simulate_warning_checkbox.setToolTip(
            "Show the high power warning banner for testing"
        )
        self.simulated_beam_checkbox = Checkbox(
            window._toggle_simulated_beam, "Debug: Simulated Beam Instead of Camera"
        )
        self.simulated_beam_checkbox.restore_closed_state = False
        self.simulated_beam_checkbox.setToolTip(
            "For trying things out without a camera: a synthetic beam (settings in "
            "cameras/simulated/settings.py) replaces the camera chosen above"
        )
        # the section is built later than this control: look it up when it changes
        self.recent_settings_count = IntSelector(
            lambda count: window.recent_settings.set_count(count),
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
        self.report_button = Button(
            window._report_problem, "Report a Problem or Request a Feature…"
        )
        launched = pyapp_api.launched()
        self.report_button.setEnabled(launched)
        self.report_button.setToolTip(
            "Opens a GitHub draft with versions and camera information. PyApp also "
            "includes recent cleaned output in the link. Review the draft before "
            "submitting it."
            if launched
            else "Start Camaconda through PyApp to send feedback."
        )

    def section(self) -> CollapsibleSection:
        # camera first, then the camera list, the interface, and tools for problems
        window = self._window
        return CollapsibleSection(
            "Advanced",
            CollapsibleSection(
                "Camera",
                window.camera_controls.calibration_section(),
                window.dead_pixel_controls.section(),
                window.camera_controls.correction_interval_selector,
            ),
            CollapsibleSection(
                "Warnings",
                self.max_power_selector,
                self.max_power_note,
                self.disable_power_warning_checkbox,
                self.disable_power_messages_checkbox,
                self.simulate_warning_checkbox,
            ),
            CollapsibleSection(
                "Camera list",
                self.hide_integrated_camera,
                self.offer_package_installs,
                self.simulated_beam_checkbox,
            ),
            CollapsibleSection(
                "Interface",
                self.recent_settings_count,
                Button(window._edit_important_settings, "Important settings…"),
                Button(window._edit_sidebar_order, "Sidebar section order…"),
                Button(self.save_gui_profile, "Save GUI Settings…"),
                Button(self.load_gui_profile, "Load GUI Settings…"),
                self.reset_gui_button,
            ),
            CollapsibleSection("Troubleshooting", self.diagnostics, self.report_button),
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
