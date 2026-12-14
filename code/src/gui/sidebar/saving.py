"""Sidebar "Save" section: snapshot and recording settings."""

from __future__ import annotations  # MainWindow only in annotations: see TYPE_CHECKING

from collections.abc import Callable
from typing import TYPE_CHECKING

from src.core.saving import RecordingFormat, SnapshotFormat
from src.gui.file_naming import FILE_NAMING
from src.gui.qt_helpers import (
    Button,
    Checkbox,
    CollapsibleSection,
    Dropdown,
    FilePathSelector,
    IntSelector,
)

if TYPE_CHECKING:
    from src.gui.main_window import MainWindow

#: file endings stripped from a chosen save path before the format's own is added
SNAPSHOT_ENDINGS = (
    [fmt.ending for fmt in SnapshotFormat]
    + [fmt.ending for fmt in RecordingFormat]
    + [".csv"]
)


class SaveControls:
    """Snapshot and recording buttons and their settings."""

    def __init__(self, window: MainWindow) -> None:
        self._build_snapshot(window)
        self._build_recording(window)

    def section(self, data_log: Callable[[], CollapsibleSection]) -> CollapsibleSection:
        """The "Capture" sidebar section; ``data_log`` makes its last part."""
        return CollapsibleSection(
            "Capture",
            CollapsibleSection(
                "Snapshot",
                self.snapshot_button,
                self.snapshot_avg_selector,
                self.snapshot_format_dropdown,
                self.snapshot_path_selector,
                self.file_naming_dropdown,
                self.screenshot_checkbox,
            ),
            CollapsibleSection(
                "Recording",
                self.record_button,
                self.record_format_dropdown,
                self.record_mp4_checkbox,
                self.record_seconds_selector,
                self.record_every_selector,
                self.record_path_selector,
            ),
            data_log(),
            expanded=False,
        )

    def _build_snapshot(self, window: MainWindow) -> None:
        self.snapshot_button = Button(
            window._on_snapshot_click, "Save Snapshot (Ctrl+S)"
        )
        self.snapshot_button.setToolTip(
            "Save the averaged image in the chosen format (Ctrl+S)"
        )
        self.snapshot_avg_selector = IntSelector(
            None, label="Avgs. for Snapshot", start_value=1, min_int=1, max_int=999
        )
        self.snapshot_avg_selector.setObjectName("snapshot_average_frames")
        self.snapshot_format_dropdown = Dropdown(
            [fmt.label for fmt in SnapshotFormat], on_select_function=lambda _v: None
        )
        self.snapshot_format_dropdown.setObjectName("snapshot_format")
        self.snapshot_format_dropdown.setToolTip(
            "TIFF holds a color preview plus the raw data"
        )
        self.snapshot_path_selector = FilePathSelector(
            start_value="snapshot",
            label="Select Path",
            placeholder_text="Snapshot path",
        )
        self.snapshot_path_selector.setObjectName("snapshot_path")
        self.snapshot_path_selector.setToolTip(
            "Relative paths are saved in captures/snapshots"
        )
        self.file_naming_dropdown = Dropdown(
            tuple(FILE_NAMING.values()), lambda _v: None, "If the name is taken", "top"
        )
        self.file_naming_dropdown.setObjectName("file_naming")
        self.file_naming_dropdown.setToolTip(
            "Snapshots, screenshots, recordings and logs: add a number or the date and "
            "time to the name, replace the old file, or ask for a name each time"
        )
        self.screenshot_checkbox = Checkbox(label="Also Save Annotated Screenshot")
        self.screenshot_checkbox.setObjectName("save_screenshot")
        self.screenshot_checkbox.setToolTip(
            "Also save a PNG of the visible main panel and power bar with measurement "
            "details below"
        )

    def _build_recording(self, window: MainWindow) -> None:
        self.record_button = Button(window._on_record_click, "Start Recording (Ctrl+R)")
        self.record_button.setToolTip("Record a video with the settings below (Ctrl+R)")
        self.record_format_dropdown = Dropdown(
            [fmt.label for fmt in RecordingFormat], on_select_function=lambda _v: None
        )
        self.record_format_dropdown.setObjectName("recording_format")
        self.record_format_dropdown.setToolTip(
            "Raw TIFF keeps all bits of the camera (read it e.g. with Python's "
            "tifffile). Color MP4 records the image as shown and is small."
        )
        self.record_mp4_checkbox = Checkbox(
            label="Also save a color MP4", start_value=True
        )
        self.record_mp4_checkbox.setObjectName("recording_also_mp4")
        self.record_mp4_checkbox.setToolTip(
            "With Raw TIFF: also write the image as shown to an MP4 of the same name, "
            "to watch the recording in any video player"
        )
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
        self.record_path_selector.setToolTip(
            "Relative paths are saved in captures/recordings"
        )
