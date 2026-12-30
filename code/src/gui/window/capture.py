"""Snapshots, screenshots, recordings, backgrounds and the names of their files."""

import logging
import threading
from pathlib import Path
from typing import TYPE_CHECKING

from cameras.file_source import FileCamera
from pyapp.DONT_CHANGE.toolkit.choices import Dropdown
from pyapp.DONT_CHANGE.toolkit.log import PROBLEM
from PySide6.QtCore import QObject, QUrl, Slot
from PySide6.QtGui import QDesktopServices
from shiboken6 import isValid
from src import config
from src.core.capture_requests import BackgroundRequest
from src.core.recording_recovery import crashed_recordings, recover_recordings
from src.core.saving import (
    RecordingFormat,
    SnapshotFormat,
    recording_memory_error,
    saved_path_html,
    unique_path,
)
from src.core.session import active_session, captures_folder
from src.gui.dead_pixel_preview import DeadPixelPreview
from src.gui.file_naming import FILE_NAMING, output_target, placeholder_values
from src.gui.screenshot import annotate, screenshot_lines
from src.gui.sidebar.saving import SavePathSelector
from src.outputs import Overwrite

if TYPE_CHECKING:
    from src.gui.main_window import MainWindow

log = logging.getLogger(__name__)


class Captures(QObject):
    """Snapshots, screenshots, recordings, backgrounds and the names of their files."""

    def __init__(self, window: "MainWindow") -> None:
        super().__init__()
        self.window = window
        self._background_request: BackgroundRequest | None = None
        self._enable_after_background = False
        self._recording_for_run: int | None = None

    def on_stability_activity(self, active: bool) -> None:
        recorder = self.window.acquisition.recorder
        if active and self.window.metrics_controls.run_record_checkbox.get():
            if recorder.is_recording:
                log.log(PROBLEM, "Already recording: the run adds no video")
            elif self._toggle_recording(self.window.stability_panel.run.duration_s):
                self._recording_for_run = recorder.recording_id
        elif not active:
            if (
                self._recording_for_run == recorder.recording_id
                and recorder.is_recording
            ):
                self._toggle_recording()
            self._recording_for_run = None
            # a finished run takes the quantities chosen meanwhile
            self.on_stability_quantities()
        self.window.status_reports.update_activity()

    def on_stability_quantities(self) -> None:
        controls = self.window.metrics_controls
        for key, checkbox in controls.run_plot_checkboxes.items():
            checkbox.setEnabled(controls.record_checkboxes[key].get())
        if self.window.state.ui_built:
            self.window.stability_panel.set_plotted(
                [k for k, box in controls.run_plot_checkboxes.items() if box.get()]
            )
            if self.window.stability_panel.run.running:
                return  # a running measurement keeps recording its quantities
        chosen = frozenset(
            key
            for key, checkbox in controls.record_checkboxes.items()
            if checkbox.get()
        )
        self.window.settings.stability_quantities = chosen
        if self.window.state.ui_built:
            self.window.stability_panel.set_quantities(chosen)

    def show_dead_pixel_preview(self) -> None:
        camera = self.window.state.camera
        raw = self.window.acquisition.last_raw
        if camera is None or isinstance(camera, FileCamera) or raw is None:
            log.log(PROBLEM, "Connect a camera first")
            return
        if not camera.dead_pixels:
            log.log(PROBLEM, "No dead pixels marked: nothing to correct")
            return
        DeadPixelPreview(
            raw,
            self.window.acquisition.correct_dead_pixels(raw, force=True),
            tuple(camera.dead_pixels),
            self.window.settings.rotation_deg,
            self.window.settings.mirror,
            self.window.settings.colormap,
            self.window,
        ).show()

    def retake_background(self) -> None:
        """Take a background and subtract it once it is saved."""
        if self._start_background_capture():
            self._enable_after_background = True

    def recover_recordings(self) -> None:
        """Save what a crash left of recordings, in the background, and tell where."""
        if not crashed_recordings():
            return

        def recover() -> None:
            for path, frames, readable in recover_recordings():
                what = "The video" if frames is None else f"Its first {frames} frames"
                state = "kept" if readable else "kept, but can't be read"
                log.warning(
                    f"Camaconda ended during a recording. {what}: {state} as {path.name}"
                )
                if isValid(self):  # else the window was closed meanwhile
                    self.window.signals.print_html.emit(saved_path_html(path))

        threading.Thread(target=recover, name="recording-recovery", daemon=True).start()

    def open_captures_folder(self) -> None:
        folder = captures_folder()
        folder.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    def placeholder_values(self) -> dict[str, str]:
        """What the placeholders in file names stand for now."""
        camera = self.window.state.camera
        return placeholder_values(
            self.window.settings.label,
            camera.type_name if camera else "",
            self.window.camera_manager.exposure_text(),
        )

    def on_label_change(self, label: str) -> None:
        self.window.settings.label = label
        for field in (
            self.window.save_controls.label_field,
            self.window.bars.status_label_field,
        ):
            if field.get() != label:
                field.set(label)
        self.show_save_paths()

    def _remember_label(self) -> None:
        """Offer the label in use in the list of recent ones."""
        label = self.window.settings.label
        if not label or self.window.state.recent_labels[:1] == [label]:
            return
        recent = dict.fromkeys((label, *self.window.state.recent_labels))
        self.window.state.recent_labels = list(recent)[: config.RECENT_LABELS]
        for field in (
            self.window.save_controls.label_field,
            self.window.bars.status_label_field,
        ):
            field.set_recent(self.window.state.recent_labels)
        if not self.window.gui_state.do_not_save_on_next_close:
            self.window.gui_state.setValue(
                "capture/recent_labels", self.window.state.recent_labels
            )

    def preview_target(
        self, selector: SavePathSelector, naming: Dropdown, base: Path
    ) -> Path:
        choice = naming.get()
        if choice == FILE_NAMING["ask"]:
            return base
        save = self.window.save_controls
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
        resolved = output_target(
            self.window, choice, base, endings[0], also=endings[1:]
        )
        assert resolved is not None
        return unique_path(
            resolved[0], endings[0], resolved[1], endings[1:]
        ).with_suffix("")

    def show_save_paths(self) -> None:
        for selector in self.window.path_selectors:
            if selector.isVisible():  # else shown once it appears
                selector.show_target()

    def on_session_changed(self) -> None:
        self.window.status_reports.update_window_title()
        self.show_save_paths()
        folder = active_session()
        self.window.bars.status_captures_button.widget.setToolTip(
            f"Open the session folder {folder.name}"
            if folder
            else "Open the captures folder"
        )
        outside = [
            selector.get()
            for selector in self.window.path_selectors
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
            naming = self.window.save_controls.file_naming_dropdown.get()
        return output_target(self.window, naming, base, ending, title, also=also)

    def run_target(self) -> tuple[Path, Overwrite] | None:
        """Where a long-term run saves its CSV files (sidebar: Long-term)."""
        controls = self.window.metrics_controls
        self._remember_label()
        return self._output_target(
            controls.run_path_selector.target(),
            ".csv",
            "Long-term run file",
            controls.run_naming_dropdown.get(),
            also=("_stats.csv",),
        )

    def on_screenshot_click(self) -> None:
        """PNG of the visible panels with the title text and settings written below."""
        shot = self.window.main_widget.grab().toImage()
        self.window.height_map_panel.paint_3d_into(shot, self.window.main_widget)
        x_marker, circle = self.window.image_view.markers
        lines = screenshot_lines(
            self.window.state.last_status,
            self.window.settings,
            self.window.state.camera.description
            if self.window.state.camera
            else "no camera",
            self.window.camera_views.marker_position(x_marker)
            if x_marker.isVisible()
            else None,
            (
                *self.window.camera_views.marker_position(circle),
                2 * circle.half_size_in_image(),
            )
            if circle.isVisible()
            else None,
            self.window.camera_manager.exposure_text(" "),
        )
        image = annotate(shot, lines, self.window.font())
        controls = self.window.save_controls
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
        self.window.signals.print_html.emit(saved_path_html(path))
        self.show_save_paths()

    def on_subtract_background_change(self, state: bool) -> None:
        self.window.state.restore_background_on_connect = False
        if self._enable_after_background:
            return
        if not state or self.window.acquisition.background_exists():
            self.set_background_subtraction(state)
            return

        self.set_background_subtraction(False)
        if self._start_background_capture():
            self._enable_after_background = True
            self.window.camera_controls.bg_checkbox.setEnabled(False)
            self.window.bars.status_bg_checkbox.setEnabled(False)

    def set_background_subtraction(self, enabled: bool) -> None:
        self.window.camera_controls.bg_checkbox.set(enabled)
        self.window.bars.status_bg_checkbox.set(enabled)
        self.window.settings.subtract_background = enabled
        if not self.window.gui_state.do_not_save_on_next_close:
            self.window.gui_state.setValue("value/subtract_background", enabled)

    def on_snapshot_click(self) -> None:
        if not self.window.acquisition.camera.connected:
            log.log(PROBLEM, "Connect a camera first")
            return
        if not self.window.bars.status_snapshot_button.widget.isEnabled():
            return
        fmt = next(
            f
            for f in SnapshotFormat
            if f.label == self.window.save_controls.snapshot_format_dropdown.get()
        )
        target = self._output_target(
            self.window.save_controls.snapshot_path_selector.target(),
            fmt.ending,
            "Snapshot file",
            also=fmt.endings[1:],
        )
        if target is None:
            return
        base, overwrite = target
        self._remember_label()
        self.window.status_reports.set_operation_active("snapshot", True)
        started = False
        try:
            if self.window.save_controls.screenshot_checkbox.get():
                self.on_screenshot_click()
            self.window.acquisition.request_snapshot(
                base,
                fmt,
                1,  # replaced by the time below
                overwrite,
                seconds=self.window.save_controls.snapshot_seconds_selector.get(),
            )
            self.window.save_controls.snapshot_button.start_running_appearance(
                "Saving Snapshot..."
            )
            self.window.bars.status_snapshot_button.start_running_appearance("")
            started = True
        finally:
            if not started:
                self.window.status_reports.set_operation_active("snapshot", False)

    def on_take_background_click(self):
        self._start_background_capture()

    def _start_background_capture(self):
        if isinstance(self.window.state.camera, FileCamera):
            return False
        if self._background_request is not None:
            return True
        request = self.window.acquisition.request_background(
            self.window.camera_controls.bg_seconds_selector.get()
        )
        if request is None:
            log.log(PROBLEM, "Connect a camera first")
            return False
        self._background_request = request
        self.window.status_reports.set_operation_active("background", True)
        self.window.camera_controls.take_bg_button.start_running_appearance(
            "Saving Background..."
        )
        self.window.bars.status_bg_button.start_running_appearance("Take BG")
        return True

    @Slot(object, bool)
    def on_background_finished(self, request: BackgroundRequest, saved: bool) -> None:
        if request is not self._background_request:
            return
        self._background_request = None
        self.window.status_reports.set_operation_active("background", False)
        self.window.camera_controls.take_bg_button.stop_running_appearance()
        self.window.bars.status_bg_button.stop_running_appearance()
        if self._enable_after_background:
            self._enable_after_background = False
            self.window.camera_controls.bg_checkbox.setEnabled(True)
            self.window.bars.status_bg_checkbox.setEnabled(True)
            camera = self.window.acquisition.camera
            self.set_background_subtraction(
                saved
                and camera.camera is request.camera
                and camera.source == self.window.settings.source
            )

    def on_record_click(self):
        self._toggle_recording()

    def _toggle_recording(self, max_seconds: float | None = None) -> bool:
        """Start or stop recording; True if a recording started.

        ``max_seconds``: length limit; None uses Capture → Recording's, 0 none.
        """
        if isinstance(self.window.state.camera, FileCamera):
            return False
        recorder = self.window.acquisition.recorder
        if recorder.is_recording:
            recorder.stop(wait=False)
            if recorder.is_finishing:
                self.window.save_controls.record_button.widget.setText(
                    "Finishing recording..."
                )
            return False
        if "recording" in self.window.state.active_operations:
            return False  # The writer still has queued frames to finish.
        if not self.window.acquisition.camera.connected:
            log.log(PROBLEM, "Connect a camera first")
            return False
        fmt = next(
            f
            for f in RecordingFormat
            if f.label == self.window.save_controls.record_format_dropdown.get()
        )
        controls = self.window.save_controls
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
        fps = self.window.acquisition.fps or 30.0
        if self.window.settings.camera_max_fps:
            fps = min(fps, self.window.settings.camera_max_fps)
        average_frames = max(1, round(controls.record_average_selector.get() * fps))
        frame = self.window.shared.diff_frame.get()
        if frame is not None and frame.raw is not None:
            reason = recording_memory_error(frame.raw, fmt, average_frames)
            if reason:
                log.log(PROBLEM, reason)
                return False
        path = recorder.start(
            base,
            fmt,
            self.window.shared.power_scale.get(),
            fps,
            max_seconds=max_seconds
            if max_seconds is not None
            else controls.record_seconds_selector.get(),
            every_nth=controls.record_every_selector.get(),
            overwrite=overwrite,
            info=self.window.acquisition.snapshot_info(),
            signature=self.window.acquisition.recording_signature,
            average_frames=average_frames,
        )
        self.window.status_reports.set_operation_active("recording", True)
        log.info(f"Recording to {path.name} ...")
        self.window.save_controls.record_button.widget.setText(
            "Stop Recording (Ctrl+R)"
        )
        self.window.status_reports.update_activity()
        self.window.save_controls.record_button.widget.setStyleSheet(
            "QPushButton { color: #e5484d; font-weight: 700; }"
        )
        return True

    @Slot(str)
    def on_action_finished(self, action: str) -> None:
        self.window.status_reports.set_operation_active(action, False)
        if action == "snapshot":
            self.window.save_controls.snapshot_button.stop_running_appearance()
            self.window.bars.status_snapshot_button.stop_running_appearance()
            self.show_save_paths()  # the next number
        elif action == "recording":
            self._recording_for_run = None
            self.show_save_paths()
            self.window.save_controls.record_button.widget.setText(
                "Start Recording (Ctrl+R)"
            )
            self.window.status_reports.update_activity()
            self.window.save_controls.record_button.widget.setStyleSheet("")
