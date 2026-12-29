"""Choosing, connecting and controlling the camera."""

import html
import logging
import re
import sys
import threading
import time
from collections.abc import Iterable
from math import prod
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np
from cameras import (
    Camera,
    Source,
    camera_types,
    list_network_sources,
    list_sources,
    usb_camera_name,
    usb_driver,
)
from cameras.base import VIDEO_DEVICE_PREFIX
from cameras.file_source import FILE_PREFIX, FileCamera
from cameras.flir_pointgrey.camera import PointGreyCamera
from cameras.simulated import SIMULATED_KEY
from cameras.simulated.benchmark import BENCHMARK_PREFIX
from pyapp.DONT_CHANGE.toolkit.choices import SourceDropdown
from pyapp.DONT_CHANGE.toolkit.log import PROBLEM
from pyapp.DONT_CHANGE.toolkit.number_fields import FloatSelector, IntSelector
from PySide6.QtCore import QObject, QSignalBlocker, QUrl, Signal, Slot
from PySide6.QtGui import QDesktopServices
from PySide6.QtNetwork import QNetworkInterface
from PySide6.QtWidgets import QMessageBox
from shiboken6 import isValid
from src import config
from src.core.capture_requests import averaging_bytes
from src.core.packages import install_description
from src.core.saving import camera_data_path, save_camera_limits
from src.core.state import Settings, Status
from src.gui.per_camera import with_note
from src.gui.sidebar.advanced import SIMULATED_LABEL, UNDO_USB_DRIVER_TEXT
from src.gui.window.camera_view import METRICS_LINES_PREFERENCE, remembers_view

if TYPE_CHECKING:
    from src.gui.main_window import MainWindow

log = logging.getLogger(__name__)

#: per source key, as the depth is needed before the camera is open and tells its serial
#: number; the keys of cameras that offer a choice contain it
BIT_DEPTH_STATE = "camera/bit_depths/{}"
NETWORK_SEARCH_PAUSE_S = 10  # opening the camera list sooner doesn't search again

# Windows doesn't let programs explain themselves in its own prompt
_ADMIN_PROMPT_TEXT = (
    "Next, Windows asks if an app from an unknown publisher may make changes to your "
    f'device. It shows "{Path(sys.executable).name}", the program that runs Camaconda, '
    "and not the reason: it is for this camera driver. Only an administrator can "
    "confirm it."
)


def _is_install_entry(source: Source) -> bool:
    return bool(source.install_packages or source.setup_for or source.driver_for)


def _has_wired_network() -> bool:
    active = (
        QNetworkInterface.InterfaceFlag.IsUp | QNetworkInterface.InterfaceFlag.IsRunning
    )
    return any(
        interface.type() == QNetworkInterface.InterfaceType.Ethernet
        and interface.flags() & active == active
        for interface in QNetworkInterface.allInterfaces()
    )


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


class CameraManager(QObject):
    """Choosing, connecting and controlling the camera."""

    #: from the driver thread: action, what went wrong (else "")
    _driver_changed = Signal(str, str)
    #: from the search thread: what list_network_sources() found
    _network_searched = Signal(object)
    #: from the search thread: what list_sources() found, None after an error
    _sources_searched = Signal(object)
    #: after the search for the selected camera, also if it found nothing
    search_finished = Signal()

    def __init__(self, window: "MainWindow") -> None:
        super().__init__()
        self.window = window
        self._driver_change_running = False
        self._driver_changed.connect(self._on_driver_changed)
        self._network_sources: dict[type[Camera], list[Source]] = {}
        self._network_search_running = False
        self._next_network_search = 0.0  # time.monotonic()
        self._network_searched.connect(self._on_network_searched)
        self.searching = False  # for the selected camera, in the background
        self._sources_searched.connect(self._on_sources_searched)

    def source_entries(self):
        if self.searching:  # one search at a time: the list updates when it is done
            sources = list(self.window._camera_sources.values())
        else:
            sources = list_sources(
                all_installs=self.window.advanced_controls.offer_package_installs.get(),
                network=self._network_sources,
            )
            self.window._camera_sources = {source.key: source for source in sources}
        recency = {key: index for index, key in enumerate(self.window._recent_cameras)}
        sources.sort(
            key=lambda source: (
                # after real cameras
                _is_install_entry(source),
                source.integrated,
                -source.usb_arrival,
                recency.get(source.history_key, len(recency)),
            )
        )
        entries = [
            (source.key, source.description)
            for source in sources
            if not (
                self.window.advanced_controls.hide_integrated_camera.get()
                and source.integrated
            )
        ]
        selected = self.window.settings.source
        if selected.startswith(FILE_PREFIX):
            entries.insert(0, (selected, self.source_text(selected)))
        if self.window.advanced_controls.simulated_beam_checkbox.get():
            entries.insert(0, (SIMULATED_KEY, SIMULATED_LABEL))
        return entries

    def source_text(self, key: str) -> str:
        """What the dropdown shows for a source, without looking for cameras."""
        if key.startswith(FILE_PREFIX):
            return "Offline — " + Path(key[len(FILE_PREFIX) :]).name
        if key == SIMULATED_KEY:
            return SIMULATED_LABEL
        if key.startswith(BENCHMARK_PREFIX):
            return "Performance test"
        source = self.window._camera_sources.get(key)
        if source is not None:
            return source.description
        return "Looking for the camera…" if self.searching else f"{key} (not found)"

    def restore_camera_selection(self):
        selection = self.window.gui_state.value("camera/source_selection")
        saved: dict[object, object] = selection if isinstance(selection, dict) else {}
        self._last_camera_source = str(saved.get("last_camera", ""))
        active = str(saved.get("active", ""))
        if active.startswith(FILE_PREFIX) or (
            active.startswith("boson:")
            and not self.window.gui_state.value(
                f"camera/pairings/{active}", False, type=bool
            )
        ):
            active = ""
        self._apply_camera_selection(active)

    def toggle_simulated_beam(self, state: bool) -> None:
        self.on_source_selected(SIMULATED_KEY if state else self._last_camera_source)

    def search_network_cameras(self) -> None:
        """Look for network cameras in the background and add them to the open list."""
        now = time.monotonic()
        if self._network_search_running or now < self._next_network_search:
            return
        # GigE cameras are wired: don't send searches into other networks
        if not (
            _has_wired_network()
            or self.window.advanced_controls.offer_package_installs.get()
        ):
            self._network_sources = {}
            return
        self._network_search_running = True

        def search() -> None:
            found = list_network_sources()
            if isValid(self):  # else the window was closed meanwhile
                self._network_searched.emit(found)

        threading.Thread(target=search, daemon=True).start()

    @Slot(object)
    def _on_network_searched(self, found: dict[type[Camera], list[Source]]) -> None:
        self._network_search_running = False
        self._next_network_search = time.monotonic() + NETWORK_SEARCH_PAUSE_S
        # an open list drops down again for new entries: not for "nothing found"
        found = {cls: sources for cls, sources in found.items() if sources}
        if found == self._network_sources:
            return
        self._network_sources = found
        for dropdown in self.window.findChildren(SourceDropdown):
            dropdown.refresh_if_open()

    def _search_sources(self) -> None:
        """Look for cameras in the background, for the name of the selected one."""
        if self.searching:
            return
        self.searching = True
        all_installs = self.window.advanced_controls.offer_package_installs.get()
        network = self._network_sources

        def search() -> None:
            found = None
            try:
                found = list_sources(all_installs=all_installs, network=network)
            except Exception:
                log.exception("Could not look for cameras")
            if isValid(self):  # else the window was closed meanwhile
                self._sources_searched.emit(found)

        threading.Thread(target=search, name="camera-search", daemon=True).start()

    @Slot(object)
    def _on_sources_searched(self, found: list[Source] | None) -> None:
        self.searching = False
        before = self.window._camera_sources
        if found is not None:
            self.window._camera_sources = {source.key: source for source in found}
        for dropdown in self.window.findChildren(SourceDropdown):
            dropdown.update_text()
            if self.window._camera_sources != before:  # it drops down again
                dropdown.refresh_if_open()
        self.search_finished.emit()

    def _apply_camera_selection(self, key: str) -> None:
        debug_enabled = key == SIMULATED_KEY
        debug_changed = (
            self.window.advanced_controls.simulated_beam_checkbox.get() != debug_enabled
        )
        self.window.advanced_controls.simulated_beam_checkbox.set(debug_enabled)
        if (
            self.window.camera_controls.source_dropdown.get() != key
            or debug_changed
            or self.window.settings.source != key
        ):
            if (
                key
                and not key.startswith((SIMULATED_KEY, FILE_PREFIX, BENCHMARK_PREFIX))
                and key not in self.window._camera_sources
            ):
                self._search_sources()
            self.window.camera_controls.source_dropdown.set(key)
            self.window.camera_controls.source_dropdown.forget_last_trigger()
        if self.window.settings.source != key:
            if self.window._ui_built and self.window.stability_panel.run.running:
                log.log(PROBLEM, "Long-term run stopped because the camera changed")
                self.window.stability_panel.stop()
            self.window.settings.exposure = self.window.settings.gain = None
            bits = self.window.gui_state.value(
                BIT_DEPTH_STATE.format(key), Settings.bit_depth, type=int
            )
            assert isinstance(bits, int)  # by its type argument
            self.window.settings.bit_depth = bits  # before the source: used to connect
            self.window.settings.source = key
            self.window._disconnected_source = None
            self.window.status_reports.update_warning_banner(immediate=True)
            self.window.acquisition.request_reconnect()
        self.window.camera_chooser.set_shown(not key)

    def auto_exposure_available(self) -> bool:
        camera = self.window._camera
        return (
            camera is not None
            and self.window.camera_controls.auto_exposure_checkbox.get()
            and camera.exposure_unit not in (None, "OpenCV units")  # log2 values
            and self.window.camera_controls.exposure_selector.isEnabled()
        )

    def auto_lower_exposure(self, status: Status) -> None:
        """Shorten the exposure once the peak reaches the black arrow (see its setting)."""
        peak = status.max_percent
        if (
            peak is None
            or self.window.acquisition.averaging_capture
            or not self.auto_exposure_available()
        ):
            return
        trigger = self.window.camera_controls.auto_exposure_level.get()
        if self.window.camera_controls.auto_exposure_target.get() >= trigger:
            self.window.status_reports.sync_power_level()
            return
        now = time.monotonic()
        if peak < trigger or now < self.window._auto_exposure_hold_until:
            return
        current = self.window.settings.exposure
        camera = self.window._camera
        if camera is None or current is None or current <= 0:
            return
        # a clipped peak hides how bright the beam really is: halve and look again
        factor = (
            0.5
            if peak >= 99.5
            else self.window.camera_controls.auto_exposure_target.get() / peak
        )
        limits = camera.exposure_limits()
        low = limits[0] if limits else 0.0
        new = camera.nearest_exposure(max(current * factor, low))
        if new >= current and factor < 1:  # rounded up to the camera's current step
            new = camera.nearest_exposure(max(current * 0.5, low))
        # frames already on their way still show the old exposure
        fps = max(self.window.acquisition.fps or 30.0, 1.0)
        self.window._auto_exposure_hold_until = now + 1.0 + 3 / fps
        unit, divisor = _exposure_display_units(camera.exposure_unit)
        if new >= current * 0.999:
            if not self.window._warned_minimum_exposure:
                self.window._warned_minimum_exposure = True
                log.warning(
                    f"Peak at {peak:.0f} %, but the exposure is already at "
                    f"its minimum ({current / divisor:.4g} {unit}). Reduce the light reaching the camera."
                )
            return
        self.window._warned_minimum_exposure = False
        self._set_native_exposure(new)
        log.warning(
            f"Peak reached {peak:.0f} % (limit {trigger:g} %): camera exposure "
            f"lowered from {current / divisor:.4g} to {new / divisor:.4g} {unit}."
        )

    def toggle_connection(self):
        """Disconnect (keeping the choice) or reconnect the last camera."""
        if self.window.settings.source.startswith(FILE_PREFIX):
            self._apply_camera_selection("")
            self.update_connect_button()
            return
        if self.window.settings.source:
            self.window._paused_source = self.window.settings.source
            self._apply_camera_selection("")
            log.info("Camera disconnected. Click Connect to use it again.")
        elif self.window._paused_source:
            self.on_source_selected(self.window._paused_source)
        else:
            log.log(PROBLEM, "Pick a camera in the dropdown first")
        self.update_connect_button()

    def update_connect_button(self):
        connected = bool(self.window.settings.source)
        self.window.camera_controls.connect_button.widget.setText(
            "Close file"
            if self.window.settings.source.startswith(FILE_PREFIX)
            else ("Disconnect" if connected else "Connect")
        )
        self.window.camera_controls.connect_button.setEnabled(
            connected or bool(self.window._paused_source)
        )

    def set_power_scale(
        self, zero: float | None = None, full: float | None = None
    ) -> None:
        camera = self.window._camera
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

    def reset_power_scale(self):
        camera = self.window._camera
        if camera is not None and camera.default_power_scale is not None:
            zero, full = camera.default_power_scale
            camera.zero_level = zero  # both at once: the pair stays valid
            self.set_power_scale(zero=zero, full=full)

    def _load_power_scale(self, camera: Camera | None) -> None:
        for selector, value in (
            (
                self.window.camera_controls.zero_level_selector,
                camera.zero_level if camera else 0.0,
            ),
            (
                self.window.camera_controls.full_scale_selector,
                camera.full_scale if camera else 255.0,
            ),
        ):
            selector.setEnabled(camera is not None)
            selector.set(value)
        changed = camera is not None and (
            (camera.zero_level, camera.full_scale) != camera.default_power_scale
        )
        self.window.camera_controls.power_scale_default_button.setEnabled(changed)
        self.window.camera_controls.open_camera_folder_button.setEnabled(
            camera is not None
        )

    def open_camera_folder(self):
        if self.window._camera is None:
            return
        folder = camera_data_path(self.window._camera)
        folder.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    def open_camera_types_folder(self) -> None:
        folder = config.CODE_DIR / "cameras"
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    def exposure_text(self, space: str = "") -> str:
        """The set exposure with its unit, ``space`` between them; empty if unknown."""
        camera, exposure = self.window._camera, self.window.settings.exposure
        if camera is None or exposure is None:
            return ""
        unit, divisor = _exposure_display_units(camera.exposure_unit)
        return f"{exposure / divisor:.4g}{space}{unit or ''}".rstrip()

    @Slot(object)
    def on_source_changed(self, camera: Camera | None) -> None:
        if (
            camera is not None
            and not isinstance(camera, FileCamera)
            and camera is self.window.acquisition.camera.camera
            and self.window._restore_background_on_connect
        ):
            self.window._restore_background_on_connect = False
            self.window.captures.set_background_subtraction(
                self.window.acquisition.background_exists()
            )
        new_camera = camera is not self.window._camera
        if new_camera:
            self.window.camera_views.save_camera_view()
            self.window.dead_pixel_controls.forget_history()
        self.window._camera = camera
        self.load_camera_limits(camera)
        if new_camera and camera is not None and remembers_view(camera):
            self.window.camera_views.load_image_settings(camera)
            self.window.camera_views.load_camera_settings(camera)
        if camera is not None:
            self.window._disconnected_source = None
            connected_key = self.window.acquisition.camera.source
            if (
                not camera.is_simulated
                and not isinstance(camera, FileCamera)
                and connected_key
                and connected_key == self.window.settings.source
            ):
                source = self.window._camera_sources.get(connected_key)
                key = source.history_key if source is not None else connected_key
                if (
                    not self.window._recent_cameras
                    or self.window._recent_cameras[0] != key
                ):
                    self.window._recent_cameras = list(
                        dict.fromkeys((key, *self.window._recent_cameras))
                    )
                    if not self.window.gui_state.do_not_save_on_next_close:
                        self.window.gui_state.setValue(
                            "camera/recent_successes", self.window._recent_cameras
                        )
                        self.window.gui_state.sync()
            self.window.save_controls.session.save_details()
        simulated = camera is not None and camera.is_simulated
        self.window.power_bar.set_override_color(
            config.SIMULATED_BAR_COLOR if simulated else None
        )
        self.window.status_reports.update_window_title()
        self.window.docks["roi"].setWindowTitle(
            f"ROI View ({config.SIMULATED_TEXT})" if simulated else "ROI View",
        )
        self.window._last_status = Status()
        self.window.power_column.show_value(None)
        self.window._last_range_update = float("-inf")
        self.window.display_controls.cmap_range_label.setText("Current full range: —")
        self.window.display_controls.cmap_roi_range_label.setText(
            "Current ROI range: —"
        )
        self.window.status_reports.update_power_markers(self.window._last_status)
        self.window.status_reports.update_power_palette()
        self.window.status_reports.update_warning_banner(immediate=True)
        for panel in self.window.profile_panels.values():
            panel.reset_history()
        self.window.roi_metrics_plot_widget.reset_history()
        self.window.metrics_loop.request_reset()
        self.window.shared.metrics_series.set(None)
        self._load_camera_settings(camera)
        if camera is not None:
            self.window.acquisition.controls_restored(camera)
        if new_camera:
            self.window._camera_view_pending = remembers_view(camera)
            if camera is not None and self.window._camera_view_pending:
                lines = self.window.camera_preferences.get_state(
                    camera, METRICS_LINES_PREFERENCE
                )
                if lines:
                    self.window.roi_metrics_plot_widget.restore_lines_state(lines)
        self.window.camera_views.load_start_zoom(camera)
        self._sync_offline_controls(camera)
        self.window.bars.refresh_bottom_bar()

    def _sync_offline_controls(self, camera: Camera | None) -> None:
        file = camera if isinstance(camera, FileCamera) else None
        self.window.drawing.sync_fit_demand()
        controls = self.window.camera_controls
        dead = self.window.dead_pixel_controls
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
            self.window.bars.status_bg_checkbox,
            dead.dead_correct_checkbox,
            dead.dead_sigma_selector,
            dead.detect_dead_button,
            dead.clear_dead_button,
            self.window.save_controls.record_button,
            self.window.save_controls.snapshot_seconds_selector,
            self.window.save_controls.record_average_selector,
            self.window.fit_controls.analysis_avg_selector,
            self.window.metrics_controls.metrics_avg_selector,
            self.window.m2_panel.capture_button,
            *(panel.average_frames for panel in self.window.profile_panels.values()),
        ):
            widget.setEnabled(file is None)
        if file:
            for widget in (
                controls.zero_level_selector,
                controls.full_scale_selector,
                controls.power_scale_default_button,
                controls.open_camera_folder_button,
                self.window.advanced_controls.disable_power_warning_checkbox,
            ):
                widget.setEnabled(False)

    def load_camera_limits(self, camera: Camera | None) -> None:
        warning_checkbox = self.window.advanced_controls.disable_power_warning_checkbox
        warning_checkbox.setEnabled(camera is not None)
        warning_checkbox.set(camera is not None and not camera.power_warning_enabled)
        messages_checkbox = (
            self.window.advanced_controls.disable_power_messages_checkbox
        )
        messages_checkbox.setEnabled(camera is not None)
        messages_checkbox.set(camera is not None and not camera.power_messages_enabled)
        self.window.advanced_controls.max_power_selector.setEnabled(
            camera is not None and camera.power_warning_enabled
        )
        self.window.drawing.sync_display_modes()
        self._load_power_scale(camera)
        self.update_connect_button()
        self.window.status_reports.sync_power_level()
        self._sync_bit_depths(camera)
        self.window.camera_controls.correction_interval_selector.setVisible(
            camera is not None and camera.supports_self_correction
        )
        if camera is None:
            self.window.dead_pixel_controls.update_label()
            return
        for name, selector in (
            (
                "max_power_allowed_percent",
                self.window.advanced_controls.max_power_selector,
            ),
            (
                "run_self_correction_every_s",
                self.window.camera_controls.correction_interval_selector,
            ),
        ):
            selector.set(getattr(camera, name))

    def set_camera_limit(self, name: str, value: float) -> None:
        camera = self.window._camera
        if camera is None:
            return
        previous = getattr(camera, name)
        setattr(camera, name, value)
        try:
            save_camera_limits(camera)
        except OSError as error:
            setattr(camera, name, previous)
            self.load_camera_limits(camera)
            log.error(f"Could not save camera limits: {error}")
        self.window.status_reports.sync_power_level()
        self.window.status_reports.update_warning_banner()

    def _load_camera_settings(self, camera: Camera | None) -> None:
        """Restore acquisition and calibration settings for this camera unit."""
        limit = self.window.camera_controls.max_fps_selector
        limit.setEnabled(camera is not None and not isinstance(camera, FileCamera))
        max_fps = 0
        self.window.camera_controls.pixel_size_selector.setEnabled(camera is not None)
        pixel = None
        if isinstance(camera, FileCamera):
            pixel = camera.pixel_size_um
        elif camera is not None:
            if camera.serial_number is None and not camera.is_simulated:
                log.info(
                    "[Info] No camera serial number. Preferences depend on the device path or source and may change after reconnecting."
                )
            pixel = self.window.camera_preferences.get(
                camera, "pixel_size_um", camera.pixel_size_um
            )
            max_fps = int(self.window.camera_preferences.get(camera, "max_fps", 0) or 0)
        limit.set(max(0, min(max_fps, limit.widget.maximum())))
        self.window.settings.camera_max_fps = limit.get()
        self.window.camera_controls.pixel_size_selector.set(
            pixel if pixel is not None else 0.0
        )
        self._set_pixel_size(
            self.window.camera_controls.pixel_size_selector.get() or None
        )
        self.window.drawing.toggle_ruler(
            self.window.display_controls.ruler_checkbox.get()
        )
        if camera is None:
            for selector in (
                self.window.camera_controls.exposure_selector,
                self.window.camera_controls.gain_selector,
                self.window.bars.status_exposure_selector,
            ):
                selector.set_slider_range(None)
                selector.setEnabled(False)
            self.window.settings.exposure = self.window.settings.gain = None
            return
        for name, selector, unit, limits in (
            (
                "exposure",
                self.window.camera_controls.exposure_selector,
                camera.exposure_unit,
                camera.exposure_limits(),
            ),
            (
                "gain",
                self.window.camera_controls.gain_selector,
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
                else self.window.camera_preferences.get(camera, name)
            )
            if isinstance(camera, PointGreyCamera) and limits is not None:
                if stored is None and name == "gain":
                    stored = 0.0
                if stored is not None:
                    stored = min(max(stored, limits[0]), limits[1])
            if name == "exposure" and stored is not None:
                stored = camera.nearest_exposure(stored)
            setattr(self.window.settings, name, stored)
            if stored is not None:
                selector.set(stored / divisor)
                if name == "exposure":
                    self.window.bars.status_exposure_selector.set(stored / divisor)
            elif name == "exposure" and unit is not None:
                self._start_with_minimum_exposure(camera)
        self.window.dead_pixel_controls.update_label()
        self.window.status_reports.sync_power_level()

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

    def on_max_fps_change(self, value: int) -> None:
        if self.window._camera is not None and not isinstance(
            self.window._camera, FileCamera
        ):
            self.window.settings.camera_max_fps = value
            self.window.camera_preferences.set(self.window._camera, "max_fps", value)

    def on_pixel_size_change(self, value: float) -> None:
        self._set_pixel_size(float(value) or None)
        self.window.metrics_loop.request_reset()
        if self.window._camera is not None and not isinstance(
            self.window._camera, FileCamera
        ):
            self.window.camera_preferences.set(
                self.window._camera, "pixel_size_um", value
            )
        if self.window._ui_built:
            self.window.drawing.toggle_ruler(
                self.window.display_controls.ruler_checkbox.get()
            )

    def _set_pixel_size(self, pixel_size: float | None) -> None:
        changed = self.window.settings.pixel_size_um != pixel_size
        if (
            changed
            and self.window._ui_built
            and self.window.stability_panel.run.running
        ):
            log.log(PROBLEM, "Long-term run stopped because the pixel size changed")
            self.window.stability_panel.stop()
        self.window.settings.pixel_size_um = pixel_size
        self.window.image_view.set_pixel_size(pixel_size)
        if changed and self.window.settings.fit_width_limit_unit == "µm":
            self.window.drawing.invalidate_fit()
        if self.window._ui_built:
            self.window.fit_controls.sync_width_controls()
        if changed and self.window._ui_built:
            self.window.m2_panel.refresh()

    def _sync_bit_depths(self, camera: Camera | None) -> None:
        """Offer the bit depths of ``camera``, if it has several."""
        depths = camera.bit_depths if camera is not None else ()
        dropdown = self.window.camera_controls.bit_depth_dropdown
        dropdown.setVisible(len(depths) > 1)
        if camera is None or len(depths) < 2:
            return
        dropdown.set_values(f"{bits} bit" for bits in depths)
        dropdown.set(f"{camera.choose_bit_depth(depths)} bit")

    def on_bit_depth_selected(self, text: str) -> None:
        bits = int(text.split()[0]) if text else self.window.settings.bit_depth
        if bits == self.window.settings.bit_depth:
            return
        self.window.settings.bit_depth = bits
        self.window.gui_state.setValue(
            BIT_DEPTH_STATE.format(self.window.settings.source), bits
        )
        self.window.captures.set_background_subtraction(False)
        self.window._restore_background_on_connect = False
        self.window.acquisition.request_reconnect()

    def _configure_exposure_display(
        self,
        unit: str | None,
        limits: tuple[float, float] | None,
        divisor: float,
        logarithmic: bool,
        steps: int | None = None,
    ) -> None:
        bottom = self.window.bars.status_exposure_selector
        bottom.setEnabled(unit is not None)
        bottom.setToolTip(with_note(f"Camera exposure [{unit}]") if unit else "")
        for selector in (self.window.camera_controls.exposure_selector, bottom):
            with QSignalBlocker(selector.widget):
                selector.widget.setDecimals(5 if unit == "ms" else 2)
                selector.widget.setSingleStep(1 / divisor)
                selector.set_minimum(-1e6 / divisor)
                selector.set_maximum(1e7 / divisor)
            selector.set_slider_range(limits, logarithmic, steps)

    def _set_native_exposure(self, value: float) -> None:
        unit = (
            self.window._camera.exposure_unit
            if self.window._camera is not None
            else None
        )
        _, divisor = _exposure_display_units(unit)
        selector = self.window.camera_controls.exposure_selector
        selector.set(value / divisor)
        self.on_camera_control("exposure", selector.get() * divisor)

    def on_exposure_change(self, displayed_value: float) -> None:
        unit = (
            self.window._camera.exposure_unit
            if self.window._camera is not None
            else None
        )
        _, divisor = _exposure_display_units(unit)
        self.on_camera_control("exposure", displayed_value * divisor)

    def _average_controls(self) -> dict[str, IntSelector]:
        return {
            "camera_average_frames": self.window.camera_controls.camera_avg_selector,
            "metrics_average_frames": self.window.metrics_controls.metrics_avg_selector,
            "analysis_average_frames": self.window.fit_controls.analysis_avg_selector,
        }

    def reset_large_averages(self, lengths: tuple[int, int, int]) -> None:
        controls = self._average_controls()
        if tuple(getattr(self.window.settings, k) for k in controls) != lengths:
            return
        log.log(
            PROBLEM,
            "Averaging exceeds the live memory budget at this resolution. Resetting camera, Metrics and fit averaging to one frame.",
        )
        for name, selector in controls.items():
            setattr(self.window.settings, name, 1)
            selector.set(1)
        self.window.drawing.invalidate_fit()

    def set_average(self, name: str, value: int) -> None:
        previous = getattr(self.window.settings, name)
        if previous == value:
            return
        frame = self.window.acquisition.frame_info
        if frame is not None and value > previous:
            controls = self._average_controls()
            camera, metrics, fit = (
                value if k == name else getattr(self.window.settings, k)
                for k in controls
            )
            required = averaging_bytes(
                prod(frame.shape),
                np.dtype(frame.dtype),
                (camera, metrics, fit),
                corrected=self.window.settings.subtract_background
                or self.window.settings.two_photon_correction,
            )
            if required > config.RECORDING_AVERAGE_BYTES:
                controls[name].set(previous)
                log.log(
                    PROBLEM,
                    f"Combined live averaging needs up to {required / 1024**2:.1f} MiB. Limit is {config.RECORDING_AVERAGE_BYTES / 1024**2:g} MiB. Reduce the frame counts.",
                )
                return
        setattr(self.window.settings, name, value)
        if name == "analysis_average_frames":
            self.window.drawing.invalidate_fit()

    def on_camera_control(self, name: str, value: float) -> None:
        """Exposure/gain: the camera thread sends it to the camera."""
        if name == "exposure" and self.window._camera is not None:
            value = self.window._camera.nearest_exposure(value)
        setattr(self.window.settings, name, float(value))
        if name == "exposure":
            unit = (
                self.window._camera.exposure_unit
                if self.window._camera is not None
                else None
            )
            _, divisor = _exposure_display_units(unit)
            self.window.camera_controls.exposure_selector.set(value / divisor)
            self.window.bars.status_exposure_selector.set(value / divisor)
            self.window.bars.update_bar_exposure_hint(
                not self.window.bars.status_exposure_selector.isHidden()
            )
        if self.window._camera is not None:
            self.window.camera_preferences.set(self.window._camera, name, value)

    def make_digital_gain_selector(self, *, inline: bool = False) -> FloatSelector:
        selector = FloatSelector(
            None,
            start_value=self.window.settings.digital_gain,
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
        self.window.settings.digital_gain = value
        for selector in (
            self.window.display_controls.digital_gain_selector,
            self.window.bars.status_digital_gain_selector,
        ):
            if selector.get() != value:
                selector.set(value)

    def on_source_selected(self, key: str) -> None:
        if key.startswith(FILE_PREFIX):
            return
        source = self.window._camera_sources.get(key)
        if source is not None and source.confirm_pairing:
            preference = f"camera/pairings/{key}"
            if not self.window.gui_state.value(preference, False, type=bool):
                answer = QMessageBox.question(
                    self.window,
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
                    self.window.camera_controls.source_dropdown.set(
                        self.window.settings.source
                    )
                    self.window.camera_controls.source_dropdown.forget_last_trigger()
                    return
                if "::" not in key:
                    self.window.gui_state.setValue(preference, True)
        if source is not None and source.install_packages and not source.driver_for:
            # an "Install support" entry: keep the current camera, offer the install
            self.window.camera_controls.source_dropdown.set(self.window.settings.source)
            self.window.camera_controls.source_dropdown.forget_last_trigger()
            self.install_packages(source.install_packages, _camera_install_note(source))
            return
        if source is not None and source.driver_for:
            self.window.camera_controls.source_dropdown.set(self.window.settings.source)
            self.window.camera_controls.source_dropdown.forget_last_trigger()
            if source.replaces_driver:
                self.switch_usb_driver(instance=source.driver_for)
            else:
                self._install_usb_driver(source)
            return
        if source is not None and source.setup_for:
            self.window.camera_controls.source_dropdown.set(self.window.settings.source)
            self.window.camera_controls.source_dropdown.forget_last_trigger()
            self._show_camera_setup(source.setup_for)
            return
        if key != SIMULATED_KEY:
            self._last_camera_source = key
        self._apply_camera_selection(key)
        if not self.window.gui_state.do_not_save_on_next_close:
            self.window.gui_state.setValue(
                "camera/source_selection",
                {"active": key, "last_camera": self._last_camera_source},
            )
            self.window.gui_state.sync()

    def _install_usb_driver(self, source: Source) -> None:
        """Ask, then give a camera without a driver the WinUSB driver of Windows."""
        answer = QMessageBox.question(
            self.window,
            "Install USB driver",
            f"{source.description}?\n\n"
            "Windows has no driver for this camera. Camaconda can assign the WinUSB "
            "driver that is part of Windows. Nothing is downloaded and only this camera "
            f"changes.\n\n{_ADMIN_PROMPT_TEXT}\n\n"
            + (
                f"Camaconda also installs {', '.join(source.install_packages)} from the "
                "internet, which the camera needs.\n\n"
                if source.install_packages
                else ""
            )
            + "The manufacturer's programs (such as FlyCapture2, Spinnaker or pylon) don't "
            "find the camera while it uses this driver. If you want to use them, choose No "
            "and install the manufacturer's driver instead. You can undo this with "
            f"Advanced → Camera list → {UNDO_USB_DRIVER_TEXT}",
        )
        if answer == QMessageBox.StandardButton.Yes:
            self._change_usb_driver(usb_driver.INSTALL, source.driver_for)
            if source.install_packages:
                self._start_package_install(source.install_packages)

    def switch_usb_driver(
        self, vendor_ids: tuple[int, ...] | None = None, *, instance: str = ""
    ) -> None:
        """Ask, then replace the vendor's driver of a connected camera by WinUSB.

        ``vendor_ids`` limits it to the cameras of these USB vendors, ``instance`` to
        the camera with this Windows device ID.
        """
        devices = [
            device
            for device in usb_driver.cameras_to_switch()
            if (vendor_ids is None or device.vendor_id in vendor_ids)
            and instance in ("", device.instance)
        ]
        if not devices:
            QMessageBox.information(
                self.window,
                "Switch to WinUSB",
                "No connected USB3 Vision camera uses a manufacturer's driver. A camera "
                "without any driver has the entry 'Install USB driver' in the camera "
                "dropdown.",
            )
            return
        for device in devices:
            answer = QMessageBox.warning(
                self.window,
                "Switch to WinUSB",
                f"Replace the driver of this camera?\n{usb_camera_name(device)}, driver "
                f"{device.service}\n\n"
                "The manufacturer's programs (such as FlyCapture2, Spinnaker or pylon) "
                "will no longer find this camera. Camaconda then uses it without them, "
                "through Aravis. It counts as a new camera there: its calibration and "
                "settings start with the defaults.\n\n"
                f"Advanced → Camera list → {UNDO_USB_DRIVER_TEXT} brings the "
                f"manufacturer's driver back.\n\n{_ADMIN_PROMPT_TEXT}",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer == QMessageBox.StandardButton.Yes:
                self._change_usb_driver(usb_driver.SWITCH, device.instance)
                return

    def undo_usb_driver(self) -> None:
        """Ask, then remove the WinUSB driver that Camaconda gave a connected camera."""
        devices = usb_driver.cameras_to_undo()
        if not devices:
            QMessageBox.information(
                self.window,
                "Undo USB driver",
                "No connected camera uses a USB driver installed by Camaconda.",
            )
            return
        for device in devices:
            answer = QMessageBox.question(
                self.window,
                "Undo USB driver",
                f"Remove the USB driver that Camaconda installed for this camera?\n"
                f"{device.instance}\n\n"
                "Windows then uses the manufacturer's driver if it is installed. "
                f"Otherwise the camera has no driver again.\n\n{_ADMIN_PROMPT_TEXT}",
            )
            if answer == QMessageBox.StandardButton.Yes:
                self._change_usb_driver(usb_driver.UNDO, device.instance)
                return

    def _change_usb_driver(self, action: str, instance: str) -> None:
        if self._driver_change_running:
            log.log(PROBLEM, "Another USB driver change is still running")
            return
        self._driver_change_running = True
        source = self.window.settings.source
        if source and not source.startswith(
            (VIDEO_DEVICE_PREFIX, FILE_PREFIX, SIMULATED_KEY)
        ):
            self.toggle_connection()  # Windows can't change the driver of an open camera

        def change() -> None:
            deadline = time.monotonic() + 5
            while self.window._camera is not None and time.monotonic() < deadline:
                time.sleep(0.05)  # until it is closed
            try:
                problem = usb_driver.change_driver(action, instance)
            except OSError as error:
                problem = str(error)
            self._driver_changed.emit(action, problem)

        log.info(
            f"Changing the camera's USB driver. Confirm the Windows prompt for "
            f"{Path(sys.executable).name}..."
        )
        threading.Thread(target=change, daemon=True).start()

    @Slot(str, str)
    def _on_driver_changed(self, action: str, problem: str) -> None:
        self._driver_change_running = False
        if problem:
            log.log(PROBLEM, f"USB driver: {problem}")
            QMessageBox.warning(self.window, "USB driver", problem)
            return
        self.window._paused_source = ""  # has another entry with the other driver
        self.update_connect_button()
        done = "removed" if action == usb_driver.UNDO else "installed"
        log.info(f"USB driver {done}. Pick the camera in the camera dropdown.")

    def _show_camera_setup(self, type_name: str) -> None:
        """Explain the vendor software a connected camera needs and where it goes."""
        cls = next((c for c in camera_types() if c.type_name == type_name), None)
        if cls is None:
            return
        folder = Path(sys.modules[cls.__module__].__file__ or "").parent
        box = QMessageBox(self.window)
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
        switch_button = (
            box.addButton("Use Without It…", QMessageBox.ButtonRole.ActionRole)
            if any(
                device.vendor_id in cls.usb_vendor_ids
                for device in usb_driver.cameras_to_switch()
            )
            else None
        )
        box.addButton(QMessageBox.StandardButton.Close)
        box.exec()
        clicked = box.clickedButton()
        if switch_button is not None and clicked is switch_button:
            self.switch_usb_driver(cls.usb_vendor_ids)
        elif download is not None and clicked is download:
            QDesktopServices.openUrl(QUrl(cls.setup_url))
        elif sdk_button is not None and clicked is sdk_button:
            sdk_folder = cls.not_synced_sdk_folder()
            # git-ignored, so a fresh checkout doesn't have it
            sdk_folder.mkdir(exist_ok=True)
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(sdk_folder)))
        elif settings_button is not None and clicked is settings_button:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    def install_packages(self, packages: Iterable[str], note: str) -> None:
        """Ask, then pip-install ``packages`` into this Python in the background."""
        if self.window.package_installer.running:
            log.log(PROBLEM, "Another package installation is still running")
            return
        command = install_description(tuple(packages))
        answer = QMessageBox.question(
            self.window,
            "Install Python packages",
            _with_links(
                f"Install {', '.join(packages)} for {note}\n\n"
                f"This runs (needs internet access):\n{command}"
            ),
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self._start_package_install(tuple(packages))

    def _start_package_install(self, packages: tuple[str, ...]) -> None:
        if self.window.package_installer.install(packages):
            log.info(f"Installing {' '.join(packages)} in the background...")

    def on_packages_installed(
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

    @Slot(str)
    def on_connection_lost(self, source: str) -> None:
        if source == self.window.settings.source:
            self.window._disconnected_source = source
            self.window.status_reports.update_warning_banner()


# --- Private helpers ---


def _exposure_display_units(camera_unit: str | None) -> tuple[str | None, float]:
    return ("ms", 1000.0) if camera_unit == "µs" else (camera_unit, 1.0)
