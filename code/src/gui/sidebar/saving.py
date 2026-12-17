"""Sidebar "Capture" section: snapshot, screenshot and recording settings."""

from __future__ import annotations  # MainWindow only in annotations: see TYPE_CHECKING

from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtWidgets import QFileDialog, QLabel
from src import config
from src.core.annotation import ANNOTATIONS
from src.core.saving import RecordingFormat, SnapshotFormat, resolve_save_path
from src.gui.file_naming import FILE_NAMING
from src.gui.qt_widgets import (
    Button,
    Checkbox,
    CollapsibleSection,
    Dropdown,
    FilePathSelector,
    FloatSelector,
    IntSelector,
)

if TYPE_CHECKING:
    from src.gui.main_window import MainWindow

#: file endings stripped from a chosen save path before the format's own is added
SNAPSHOT_ENDINGS = list(
    dict.fromkeys(
        [ending for fmt in SnapshotFormat for ending in fmt.endings]
        + [fmt.ending for fmt in RecordingFormat]
        + [".mp4", ".csv"]
    )
)


class SaveControls:
    """Snapshot, screenshot and recording buttons and their settings."""

    def __init__(self, window: MainWindow) -> None:
        self._build_snapshot(window)
        self._build_screenshot(window)
        self._build_recording(window)
        self.open_folder_button = Button(
            window._open_captures_folder, "Open Captures Folder"
        )
        self.open_folder_button.setToolTip(
            "Where relative paths are saved, with a folder for each kind of file"
        )

    def section(self) -> CollapsibleSection:
        """The "Capture" sidebar section."""
        return CollapsibleSection(
            "Capture",
            self.open_folder_button,
            CollapsibleSection(
                "Snapshot",
                self.snapshot_button,
                self.snapshot_seconds_selector,
                self.snapshot_format_dropdown,
                self.annotate_checkbox,
                CollapsibleSection(
                    "Annotations",
                    *self.annotation_checkboxes.values(),
                    expanded=False,
                ),
                self.snapshot_path_selector,
                self.file_naming_dropdown,
                self.screenshot_checkbox,
            ),
            CollapsibleSection(
                "Screenshot",
                self.screenshot_button,
                self.screenshot_path_selector,
                self.screenshot_naming_dropdown,
                self.screenshot_snapshot_checkbox,
            ),
            CollapsibleSection(
                "Recording",
                self.record_button,
                self.record_format_dropdown,
                self.record_average_selector,
                self.record_seconds_selector,
                self.record_every_selector,
                self.record_path_selector,
                self.record_naming_dropdown,
            ),
            expanded=False,
        )

    def _build_snapshot(self, window: MainWindow) -> None:
        self.snapshot_button = Button(
            window._on_snapshot_click, "Save Snapshot (Ctrl+S)"
        )
        self.snapshot_button.setToolTip(
            "Save the averaged image in the chosen format (Ctrl+S)"
        )
        self.snapshot_seconds_selector = average_seconds_selector(
            "snapshot_average_s", 1.0
        )
        self.snapshot_seconds_selector.setToolTip(
            "Average the frames of this many seconds (at least one frame). Also for "
            "the snapshot saved with a screenshot and the Diff tab's live reference."
        )
        self.snapshot_format_dropdown = Dropdown(
            [fmt.label for fmt in SnapshotFormat], on_select_function=lambda _v: None
        )
        self.snapshot_format_dropdown.setObjectName("snapshot_format")
        self.snapshot_format_dropdown.setToolTip(
            "The TIFFs hold the raw camera counts (and the counts minus the background "
            "when it is subtracted). NumPy: the same as arrays 'raw' and "
            "'raw_minus_background'. CSV: the analyzed counts (minus the background "
            "when it is subtracted). PNG, NumPy and CSV get the settings in a .json file "
            "beside them."
        )
        self.annotate_checkbox = Checkbox(
            lambda v: setattr(window.settings, "annotate_color_image", v),
            "Annotate Color Image",
            start_value=window.settings.annotate_color_image,
        )
        self.annotate_checkbox.setObjectName("annotate_color_image")
        self.annotate_checkbox.setToolTip(
            "Add a color bar with min, max, mean, median and percentiles, and below the "
            "image the time, camera, pixel size, settings and fit. Applies to the PNG and "
            "the TIFF's preview page; the raw data pages stay as they are. Annotations "
            "below chooses the parts."
        )
        self.annotation_checkboxes: dict[str, Checkbox] = {}
        for key, label in ANNOTATIONS.items():
            checkbox = Checkbox(
                lambda shown, key=key: _show_annotation(window, key, shown),
                label,
                start_value=True,
            )
            checkbox.setObjectName(f"annotate_{key}")
            if key in ("min_max", "mean_median", "percentiles"):
                checkbox.setToolTip("Marked beside the color bar, which must be on")
            elif key.startswith("fit_"):
                checkbox.setToolTip("Written below the image while the fit runs")
            elif key == "beam_sizes":
                checkbox.setToolTip("Written below the image while they are measured")
            self.annotation_checkboxes[key] = checkbox
        self.snapshot_path_selector = SavePathSelector(
            "snapshots", "snapshot", "Snapshot path"
        )
        self.snapshot_path_selector.setObjectName("snapshot_path")
        self.snapshot_path_selector.setToolTip(
            "Relative paths are saved in captures/snapshots"
        )
        self.file_naming_dropdown = file_naming_dropdown("file_naming")
        self.screenshot_checkbox = Checkbox(label="Also Save Annotated Screenshot")
        self.screenshot_checkbox.setObjectName("save_screenshot")
        self.screenshot_checkbox.setToolTip(
            "Also save a PNG of the visible main panel and power bar with measurement "
            "details below (Screenshot settings)"
        )

    def _build_screenshot(self, window: MainWindow) -> None:
        self.screenshot_button = Button(window._on_screenshot_click, "Save Screenshot")
        self.screenshot_button.setToolTip(
            "Save a PNG of the visible main panel and power bar with measurement "
            "details below"
        )
        self.screenshot_path_selector = SavePathSelector(
            "screenshots", "screenshot", "Screenshot path"
        )
        self.screenshot_path_selector.setObjectName("screenshot_path")
        self.screenshot_path_selector.setToolTip(
            "Relative paths are saved in captures/screenshots"
        )
        self.screenshot_naming_dropdown = file_naming_dropdown("screenshot_file_naming")
        self.screenshot_snapshot_checkbox = Checkbox(
            label="Also Save Snapshot", start_value=True
        )
        self.screenshot_snapshot_checkbox.setObjectName("screenshot_with_snapshot")
        self.screenshot_snapshot_checkbox.setToolTip(
            "Also save the camera image with the Snapshot settings"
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
            "tifffile). The color videos record the image as shown and are small; "
            "'+ color MP4' writes one beside the TIFF to watch in any video player."
        )
        self.record_average_selector = average_seconds_selector(
            "recording_average_s", 0.0
        )
        self.record_average_selector.setToolTip(
            "Each recorded frame is the mean of the frames of the last this many "
            "seconds (0 = no extra averaging)"
        )
        self.record_seconds_selector = FloatSelector(
            None, start_value=0.0, min_float=0.0, max_float=7 * 24 * 3600.0, step=10,
            decimals=1, label="Max. length [s]", empty_at_minimum=True,
        )  # fmt: skip
        self.record_seconds_selector.setObjectName("recording_max_length_s")
        self.record_seconds_selector.setToolTip(
            "The recording stops by itself after this time. Empty: until stopped."
        )
        self.record_every_selector = IntSelector(
            None, label="Keep every n-th frame", start_value=1, min_int=1, max_int=10000
        )
        self.record_every_selector.setObjectName("recording_every_nth")
        self.record_path_selector = SavePathSelector(
            "recordings", "recording", "Recording path"
        )
        self.record_path_selector.setObjectName("recording_path")
        self.record_path_selector.setToolTip(
            "Relative paths are saved in captures/recordings"
        )
        self.record_naming_dropdown = file_naming_dropdown("recording_file_naming")


class SavePathSelector(FilePathSelector):
    """Name or path of the files to save, with the folder they go to.

    Parameters
    ----------
    group
        Folder in captures/ for names without a folder.
    start_value
        The file name at first, without an ending.
    placeholder
        Text shown while the field is empty.
    """

    def __init__(self, group: str, start_value: str, placeholder: str) -> None:
        self._group = group
        super().__init__(label="…", box_pos="left", placeholder_text=placeholder)
        self.widget.setFixedWidth(28)
        self.widget.setToolTip("Select folder: choose where these files are saved")
        self.widget.setAccessibleName("Select folder")
        self.folder_label = QLabel()
        self.folder_label.setWordWrap(True)
        self.folder_label.setEnabled(False)  # gray: a hint, not a control
        layout = self.layout()
        assert layout is not None  # made by FilePathSelector
        layout.addWidget(self.folder_label)
        self.path_box.textChanged.connect(self._show_folder)
        self.set(start_value)

    def choose_folder(self, folder: Path) -> None:
        """Save into ``folder``, keeping the file name."""
        name = resolve_save_path(self.get(), self._group).name
        own = config.CAPTURES_DIR / self._group
        inside = folder.is_relative_to(own)
        path = folder.relative_to(own) / name if inside else folder / name
        self.set_and_trigger(str(path))

    def _on_open_file_path_menu(self, _checked: bool) -> None:
        start = resolve_save_path(self.get(), self._group).parent
        while not start.is_dir() and start != start.parent:
            start = start.parent
        folder = QFileDialog.getExistingDirectory(
            self, "Select the folder to save in", str(start)
        )
        if folder:  # empty if the dialog was cancelled
            self.choose_folder(Path(folder))

    def _show_folder(self, _text: str) -> None:
        folder = resolve_save_path(self.get(), self._group).parent
        self.folder_label.setToolTip(str(folder))
        if folder.is_relative_to(config.CAPTURES_DIR.parent):
            folder = folder.relative_to(config.CAPTURES_DIR.parent)
        # a zero-width space after each separator lets long paths wrap there
        text = str(folder).replace("\\", "\\\u200b").replace("/", "/\u200b")
        self.folder_label.setText(f"Folder: {text}")


def file_naming_dropdown(name: str) -> Dropdown:
    """The "If the name is taken" choice of one kind of saved file."""
    dropdown = Dropdown(
        tuple(FILE_NAMING.values()), lambda _v: None, "If the name is taken", "top"
    )
    dropdown.setObjectName(name)
    dropdown.setToolTip(
        "Add a number or the date and time to the name, replace the old file, or ask "
        "for a name each time"
    )
    return dropdown


def average_seconds_selector(name: str, seconds: float) -> FloatSelector:
    """An "Average over [s]" field like the background's."""
    selector = FloatSelector(
        None, start_value=seconds, min_float=0.0, max_float=600.0, step=0.5,
        decimals=1, label="Average over [s]",
    )  # fmt: skip
    selector.setObjectName(name)
    return selector


# --- Private helpers ---


def _show_annotation(window: MainWindow, key: str, shown: bool) -> None:
    """Write a part of ``ANNOTATIONS`` on saved color images, or leave it out."""
    hidden = window.settings.hidden_annotations
    window.settings.hidden_annotations = hidden - {key} if shown else hidden | {key}
