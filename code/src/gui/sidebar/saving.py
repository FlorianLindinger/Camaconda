"""Sidebar "Capture" section: snapshot, screenshot and recording settings."""

from __future__ import annotations  # MainWindow only in annotations: see TYPE_CHECKING

from collections.abc import Callable, Mapping
from pathlib import Path
from typing import TYPE_CHECKING

from pyapp.DONT_CHANGE.toolkit.buttons import Button, FilePathSelector
from pyapp.DONT_CHANGE.toolkit.choices import Checkbox, Dropdown
from pyapp.DONT_CHANGE.toolkit.number_fields import FloatSelector, IntSelector
from pyapp.DONT_CHANGE.toolkit.sidebar import CollapsibleSection
from PySide6.QtGui import QShowEvent
from PySide6.QtWidgets import QFileDialog, QHBoxLayout, QLabel, QMenu, QToolButton
from src import config
from src.core.annotation import ANNOTATIONS
from src.core.saving import (
    RecordingFormat,
    SnapshotFormat,
    resolve_save_path,
    strip_ending,
)
from src.core.session import captures_folder
from src.gui.file_naming import (
    FILE_NAMING,
    PLACEHOLDERS,
    expand_save_path,
    placeholder_values,
)
from src.gui.label_field import LabelField
from src.gui.sidebar.session import SessionControls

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
            window.captures.open_captures_folder, "Open Captures Folder"
        )
        self.open_folder_button.setToolTip(
            "Where relative paths are saved, with a folder for each kind of file"
        )
        self.label_field = LabelField(
            window.captures.on_label_change, window.captures.on_snapshot_click
        )
        self.label_field.setObjectName("capture_label")
        self.session = SessionControls(window)
        self.conditions_button = Button(
            window.status_reports.check_conditions,
            "Check Conditions…",
            tooltip="List what could spoil a measurement now: exposure, background, "
            "saturation, pixel size, ROI and averages",
        )

    def section(self) -> CollapsibleSection:
        """The "Capture" sidebar section."""
        return CollapsibleSection(
            "Capture",
            self.open_folder_button,
            self.label_field,
            self.conditions_button,
            self.session.section(),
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
            window.captures.on_snapshot_click, "Save Snapshot (Ctrl+S)"
        )
        self.snapshot_button.setToolTip(
            "Save the averaged image in the chosen format (Ctrl+S)"
        )
        self.snapshot_seconds_selector = average_seconds_selector(
            "snapshot_average_s", 1.0
        )
        self.snapshot_seconds_selector.setToolTip(
            "Average the frames of this many seconds (at least one frame). Also for "
            "the Diff tab's live reference."
        )
        self.snapshot_format_dropdown = Dropdown(
            [fmt.label for fmt in SnapshotFormat], on_change=lambda _v: None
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
            else:
                checkbox.setToolTip(
                    {
                        "overlays": "Include the enabled drawing guides in the color image. Raw pixels stay unchanged.",
                        "color_bar": "Show the signal scale beside the preview. Statistics markers need this bar.",
                        "time_camera": "Identify the capture time, camera and experiment label below the image.",
                        "image_size": "Print the image dimensions and pixel calibration below the image.",
                        "roi": "Print the position and dimensions of the analyzed region.",
                        "camera_settings": "Print the capture settings and background subtraction state below the image.",
                    }[key]
                )
            self.annotation_checkboxes[key] = checkbox
        self.snapshot_path_selector = SavePathSelector(
            "snapshots", "snapshot", "Snapshot path"
        )
        self.snapshot_path_selector.setObjectName("snapshot_path")
        self.snapshot_path_selector.setToolTip(
            "Relative paths are saved in Documents/Camaconda/snapshots"
        )
        self.file_naming_dropdown = file_naming_dropdown("file_naming")
        self.screenshot_checkbox = Checkbox(label="Also Save Annotated Screenshot")
        self.screenshot_checkbox.setObjectName("save_screenshot")
        self.screenshot_checkbox.setToolTip(
            "Also save a PNG of the visible main panel and power bar with measurement "
            "details below (Screenshot settings)"
        )

    def _build_screenshot(self, window: MainWindow) -> None:
        self.screenshot_button = Button(
            window.captures.on_screenshot_click, "Save Screenshot"
        )
        self.screenshot_button.setToolTip(
            "Save a PNG of the visible main panel and power bar with measurement "
            "details below"
        )
        self.screenshot_path_selector = SavePathSelector(
            "screenshots", "screenshot", "Screenshot path"
        )
        self.screenshot_path_selector.setObjectName("screenshot_path")
        self.screenshot_path_selector.setToolTip(
            "Relative paths are saved in Documents/Camaconda/screenshots"
        )
        self.screenshot_naming_dropdown = file_naming_dropdown("screenshot_file_naming")

    def _build_recording(self, window: MainWindow) -> None:
        self.record_button = Button(
            window.captures.on_record_click, "Start Recording (Ctrl+R)"
        )
        self.record_button.setToolTip("Record a video with the settings below (Ctrl+R)")
        # Earlier profiles stored the original dropdown text.
        key = "value/recording_format"
        previous = window.gui_state.value(key)
        for fmt in (RecordingFormat.COLOR_MP4, RecordingFormat.COLOR_AVI):
            if previous == fmt.label.replace("no overlays", "as shown"):
                window.gui_state.setValue(key, fmt.label)
        self.record_format_dropdown = Dropdown(
            [fmt.label for fmt in RecordingFormat], on_change=lambda _v: None
        )
        self.record_format_dropdown.setObjectName("recording_format")
        self.record_format_dropdown.setToolTip(
            "BigTIFF preserves camera counts. Color video uses the color map without overlays or saturation highlighting. Odd dimensions are padded with black."
        )
        self.record_average_selector = average_seconds_selector(
            "recording_average_s", 0.0
        )
        self.record_average_selector.setToolTip(
            "Average the most recent frames. The starting camera rate fixes the frame count. Set 0 for no extra averaging."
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
        self.record_every_selector.setToolTip(
            "Save every n-th camera frame. At 60 FPS, 3 saves 20 FPS. Averaging still uses intervening frames."
        )
        self.record_path_selector = SavePathSelector(
            "recordings", "recording", "Recording path"
        )
        self.record_path_selector.setObjectName("recording_path")
        self.record_path_selector.setToolTip(
            "Relative paths are saved in Documents/Camaconda/recordings"
        )
        self.record_naming_dropdown = file_naming_dropdown("recording_file_naming")


class SavePathSelector(FilePathSelector):
    """Name or path of the files to save, with the folder they go to.

    Parameters
    ----------
    group
        Folder in the captures folder for names without a folder.
    start_value
        The file name at first, without an ending. A label replaces it.
    placeholder
        Text shown while the field is empty.

    Notes
    -----
    The name may hold the `PLACEHOLDERS`; a hint below shows what they become.
    """

    def __init__(self, group: str, start_value: str, placeholder: str) -> None:
        self._group = group
        self._default_name = start_value
        self.preview: Callable[[Path], Path] | None = None
        #: text for the placeholders now; the main window sets it
        self.values: Callable[[], Mapping[str, str]] = _no_values
        super().__init__(label="…", box_pos="left", placeholder_text=placeholder)
        self.widget.setFixedWidth(28)
        self.widget.setToolTip("Select folder: choose where these files are saved")
        self.widget.setAccessibleName("Select folder")
        self.placeholder_button = QToolButton()
        self.placeholder_button.setText("{ }")
        self.placeholder_button.setToolTip(
            "Insert the date, time, label, camera, exposure or a running number"
        )
        self.placeholder_button.setAccessibleName("Insert placeholder")
        self.placeholder_button.setPopupMode(
            QToolButton.ToolButtonPopupMode.InstantPopup
        )
        self._placeholder_menu = QMenu(self.placeholder_button)
        for key, title in PLACEHOLDERS.items():
            self._placeholder_menu.addAction(
                f"{title}  {{{key}}}", lambda key=key: self._insert(f"{{{key}}}")
            )
        self.placeholder_button.setMenu(self._placeholder_menu)
        self.folder_label = QLabel()
        self.folder_label.setWordWrap(True)
        self.folder_label.setEnabled(False)  # gray: a hint, not a control
        layout = self.layout()
        assert layout is not None  # made by FilePathSelector
        first = layout.itemAt(0)
        row = first.layout() if first is not None else None
        if isinstance(row, QHBoxLayout):  # beside the folder button
            row.addWidget(self.placeholder_button)
        layout.addWidget(self.folder_label)
        self.path_box.textChanged.connect(self.show_target)
        self.set(start_value)

    def target(self) -> Path:
        """Where the next file goes, without its ending."""
        typed = strip_ending(Path(self.get().strip() or "capture"), SNAPSHOT_ENDINGS)
        return expand_save_path(
            str(typed), self._group, self.values(), self._default_name
        )

    def choose_folder(self, folder: Path) -> None:
        """Save into ``folder``, keeping the file name."""
        name = resolve_save_path(self.get(), self._group).name
        own = captures_folder() / self._group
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

    def showEvent(self, event: QShowEvent) -> None:
        self.show_target()  # the time and the files changed meanwhile
        super().showEvent(event)

    def show_target(self, *_signal_args: object) -> None:
        """Update the hint below: the folder, and the name if it is not the typed one."""
        target = self.target()
        if self.preview is not None:
            target = self.preview(target)
        folder = target.parent
        self.folder_label.setToolTip(str(folder))
        if folder.is_relative_to(config.CAPTURES_DIR.parent):
            folder = folder.relative_to(config.CAPTURES_DIR.parent)
        # a zero-width space after each separator lets long paths wrap there
        text = str(folder).replace("\\", "\\\u200b").replace("/", "/\u200b")
        text = f"Folder: {text}"
        if target.name != strip_ending(Path(self.get()), SNAPSHOT_ENDINGS).name:
            text += f"\nName: {target.name}"
        self.folder_label.setText(text)

    def _insert(self, placeholder: str) -> None:
        self.path_box.insert(placeholder)  # at the cursor
        self.path_box.setFocus()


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


def _no_values() -> Mapping[str, str]:
    return placeholder_values("", "", "")


def _show_annotation(window: MainWindow, key: str, shown: bool) -> None:
    """Write a part of ``ANNOTATIONS`` on saved color images, or leave it out."""
    hidden = window.settings.hidden_annotations
    window.settings.hidden_annotations = hidden - {key} if shown else hidden | {key}
