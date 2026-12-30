"""Live pixel differences against a persistent TIFF reference."""

from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import numpy as np
from pyapp.DONT_CHANGE.toolkit.buttons import Button
from pyapp.DONT_CHANGE.toolkit.choices import Dropdown
from pyapp.DONT_CHANGE.toolkit.live_label import LiveLabel
from pyapp.DONT_CHANGE.toolkit.number_fields import FloatSelector
from pyapp.DONT_CHANGE.toolkit.toolbar import ScrollingRow
from PySide6.QtCore import Qt, QTimer, Slot
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QFileDialog,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)
from src.core.acquisition import AcquisitionLoop
from src.core.diff_reference import (
    DiffFrame,
    DiffReference,
    compare_frames,
    read_diff_tiff,
    tiff_signature,
    write_diff_reference,
)
from src.gui.image_view import ImageView
from src.gui.panels.comparison_dialog import ComparisonDialog
from src.gui.panels.empty_hint import EmptyHint

_TIFF_ERRORS = (OSError, ValueError, TypeError, KeyError, IndexError, RuntimeError)


class DiffPanel(QWidget):
    """Compare live camera counts with a captured or imported reference."""

    def __init__(
        self,
        acquisition: AcquisitionLoop,
        cache: Path,
        average_seconds: Callable[[], float],
        capture_active: Callable[[bool], None],
    ) -> None:
        super().__init__()
        self._acquisition = acquisition
        self._cache = cache
        self._average_seconds = average_seconds
        self._capture_active = capture_active
        self._capturing = False
        self._last_frame: DiffFrame | None = None
        self._reference: DiffReference | None = None
        self._checked_signature: tuple[int, ...] | None = None

        self.use_live_button = QPushButton("Use Live")
        self.use_live_button.setToolTip(
            "Average the live frames for the Snapshot's 'Average over' time and use "
            "them as the reference"
        )
        self.use_live_button.clicked.connect(self._use_live)
        self.load_button = QPushButton("Load TIFF…")
        self.load_button.setToolTip("Use a saved TIFF as the reference")
        self.load_button.clicked.connect(self._choose_file)
        self.comparison: ComparisonDialog | None = None
        self.compare_button = QPushButton("Compare TIFFs…")
        self.compare_button.setToolTip("Compare two saved TIFFs side by side")
        self.compare_button.clicked.connect(self._compare_saved)
        self.reload_button = QPushButton("Reload")
        self.reload_button.setToolTip("Read the reference TIFF again")
        self.reload_button.clicked.connect(self.reload)
        self.clear_button = QPushButton("Clear")
        self.clear_button.setToolTip("Forget the reference")
        self.clear_button.clicked.connect(self._clear_reference)

        self._mode = Dropdown(
            ["Signed", "Absolute"],
            lambda _v: self._redraw(),
            label="Show",
            restore_closed_state=False,
        )
        self.mode = self._mode.widget
        self._mode.setToolTip("Signed shows increases in red and decreases in blue")
        self._span = FloatSelector(
            lambda _v: self._redraw(), start_value=0, min_float=0, max_float=1e12,
            decimals=2, label="Span", restore_closed_state=False,
        )  # fmt: skip
        self.span = self._span.widget
        self.span.setSpecialValueText("Auto")
        self.span.setSuffix(" counts")
        self._span.setToolTip(
            "Difference at full color. Auto uses the largest difference."
        )
        self.plain_corrected = QCheckBox("TIFF already background-subtracted")
        self.plain_corrected.setToolTip(
            "Select this for a corrected reference TIFF. Enable live background subtraction to compare it."
        )
        self.plain_corrected.toggled.connect(self._change_plain_basis)

        self.source_label = QLabel()
        self.source_label.setTextFormat(Qt.TextFormat.PlainText)
        self.source_label.setWordWrap(True)
        self.source_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        self.notice = QLabel()
        self.notice.setTextFormat(Qt.TextFormat.PlainText)
        self.notice.setWordWrap(True)
        self.summary = LiveLabel()
        self.summary.setWordWrap(True)
        self.image = ImageView(QPixmap())
        self.image.set_roi_visible(False)
        self.image.set_grid_line_count(0)
        self.image.set_zoom_enabled(True)

        self.hint_live_button = Button(
            self._use_live, "Use live image", tooltip=self.use_live_button.toolTip()
        )
        self.hint_load_button = Button(
            self._choose_file, "Load TIFF…", tooltip=self.load_button.toolTip()
        )
        self.hint = EmptyHint(
            "Compare the live image with a reference.",
            self.hint_live_button,
            self.hint_load_button,
        )

        layout = QVBoxLayout(self)
        layout.setContentsMargins(2, 2, 2, 2)
        layout.setSpacing(2)
        tools = ScrollingRow()
        tools.addWidget(self.use_live_button)
        tools.addWidget(self.load_button)
        for widget in (
            self.reload_button,
            self.clear_button,
            self._mode,
            self._span,
            self.compare_button,
        ):
            tools.addWidget(widget, optional=True)
        tools.row.addStretch()
        layout.addWidget(tools)
        layout.addWidget(self.source_label)
        layout.addWidget(self.plain_corrected)
        layout.addWidget(self.notice)
        layout.addWidget(self.summary)
        layout.addWidget(self.image, 1)
        layout.addWidget(self.hint, 1)

        self._live_timer = QTimer(self, interval=100)
        self._live_timer.timeout.connect(self._update_live)
        self._file_timer = QTimer(self, interval=1000)
        self._file_timer.timeout.connect(self._check_source)
        acquisition.signals.diff_reference_finished.connect(self._on_captured)

        try:
            self._set_reference(read_diff_tiff(cache))
        except FileNotFoundError:
            self._set_reference(None)
        except _TIFF_ERRORS as error:
            self._set_reference(None)
            self._warn(f"Could not read the app's reference copy: {error}")
        self._check_source()

    def set_active(self, visible: bool) -> None:
        """Only calculate and render differences while the panel is visible."""
        if visible:
            self._live_timer.start()
            self._check_source()
            self._redraw()
        else:
            self._live_timer.stop()

    def stop(self) -> None:
        """Stop refreshing when the main window closes."""
        self._live_timer.stop()
        self._file_timer.stop()

    def load_reference(self, source: Path) -> bool:
        """Load a TIFF and keep a recoverable copy with its original path."""
        source = source.absolute()
        if source.resolve() == self._cache.resolve():
            self._warn("Choose a TIFF outside the app's reference copy.")
            return False
        return self._refresh_source(source, force=True)

    def reload(self) -> None:
        """Re-read the original TIFF even if its file information is unchanged."""
        if self._reference is not None and self._reference.source is not None:
            self._refresh_source(self._reference.source, force=True)

    def _compare_saved(self) -> None:
        if self.comparison is None:
            self.comparison = ComparisonDialog(self)
            if self._reference is not None and self._reference.source is not None:
                self.comparison.select_file(0, self._reference.source)
        self.comparison.show()
        self.comparison.raise_()
        self.comparison.activateWindow()

    def _choose_file(self) -> None:
        start = self._reference.source if self._reference is not None else None
        selected, _ = QFileDialog.getOpenFileName(
            self, "Load Diff Reference", str(start or ""), "TIFF images (*.tif *.tiff)"
        )
        if selected:
            self.load_reference(Path(selected))

    def _use_live(self) -> None:
        seconds = self._average_seconds()
        if self._capturing or not self._acquisition.request_diff_reference(
            1, seconds=seconds
        ):
            return
        self._capturing = True
        self._capture_active(True)
        self._update_controls()
        self._warn(f"Averaging the live frames of {seconds:g} s…")

    @Slot(object, str)
    def _on_captured(self, frame: DiffFrame | None, error: str) -> None:
        self._capturing = False
        self._capture_active(False)
        if frame is None:
            self._warn(f"Could not capture reference: {error}")
        else:
            self._save_reference(DiffReference(frame))
        self._update_controls()

    def _set_reference(self, reference: DiffReference | None) -> None:
        self._reference = reference
        source = reference.source if reference is not None else None
        self._checked_signature = reference.signature if source and reference else None
        if source is not None:
            self.source_label.setText(f"Reference: {source}")
            if not self._file_timer.isActive():
                self._file_timer.start()
        else:
            self._file_timer.stop()
            count = reference.frame.info.get("averaged_frames", 1) if reference else 0
            self.source_label.setText(
                f"Reference: live capture ({count} {'frame' if count == 1 else 'frames'})"
                if reference is not None
                else ""
            )
        self.source_label.setVisible(reference is not None)
        self.summary.setVisible(reference is not None)
        self.hint.setVisible(reference is None)
        plain = reference is not None and reference.plain_tiff
        self.plain_corrected.blockSignals(True)
        self.plain_corrected.setVisible(plain)
        self.plain_corrected.setChecked(
            reference is not None and plain and reference.frame.raw is None
        )
        self.plain_corrected.blockSignals(False)
        self._update_controls()
        self._redraw()

    def _save_reference(self, reference: DiffReference) -> bool:
        try:
            write_diff_reference(self._cache, reference)
        except (OSError, ValueError, TypeError) as error:
            self._warn(f"Could not save the app's reference copy: {error}")
            return False
        self._warn("")
        self._set_reference(reference)
        return True

    def _clear_reference(self) -> None:
        try:
            self._cache.unlink(missing_ok=True)
        except OSError as error:
            self._warn(f"Could not clear the app's reference copy: {error}")
            return
        self._warn("")
        self._set_reference(None)

    def _change_plain_basis(self, corrected: bool) -> None:
        reference = self._reference
        if reference is None or not reference.plain_tiff:
            return
        if not self._save_reference(_plain_basis(reference, corrected)):
            self.plain_corrected.blockSignals(True)
            self.plain_corrected.setChecked(not corrected)
            self.plain_corrected.blockSignals(False)

    def _check_source(self) -> None:
        if not self._capturing and self._reference is not None:
            source = self._reference.source
            if source is not None:
                self._refresh_source(source)

    def _refresh_source(self, source: Path, *, force: bool = False) -> bool:
        previous = self._reference
        same = previous is not None and previous.source == source
        try:
            signature = tiff_signature(source)
        except OSError as error:
            if same:
                self._checked_signature = None
            message = (
                "TIFF not found."
                if isinstance(error, FileNotFoundError)
                else str(error)
            )
            self._load_warning(message, same)
            return False
        if same and not force and signature == self._checked_signature:
            return True
        try:
            loaded = read_diff_tiff(source)
            if tiff_signature(source) != signature:
                self._load_warning(
                    "TIFF is changing. Waiting for the write to finish.", same
                )
                return False
        except _TIFF_ERRORS as error:
            if same:
                self._checked_signature = signature
            self._load_warning(f"Could not read TIFF: {error}", same)
            return False
        if (
            previous is not None
            and same
            and previous.plain_tiff
            and previous.frame.raw is None
            and loaded.plain_tiff
        ):
            loaded = _plain_basis(loaded, True)
        if self._save_reference(replace(loaded, source=source, signature=signature)):
            return True
        if same:
            self._checked_signature = signature
            self._load_warning(self.notice.text(), True)
        return False

    def _load_warning(self, message: str, same: bool) -> None:
        if same:
            message += " Using the app's saved copy."
        elif self._reference is not None:
            message += " Keeping the current reference."
        self._warn(message)

    def _warn(self, message: str) -> None:
        if self.notice.text() != message:
            self.notice.setText(message)
        self.notice.setVisible(bool(message))

    def _update_controls(self) -> None:
        reference = self._reference
        self.use_live_button.setEnabled(
            not self._capturing
            and self._acquisition.shared.diff_frame.get() is not None
        )
        self.load_button.setEnabled(not self._capturing)
        self.hint_live_button.setEnabled(self.use_live_button.isEnabled())
        self.hint_load_button.setEnabled(self.load_button.isEnabled())
        self.reload_button.setEnabled(
            not self._capturing
            and reference is not None
            and reference.source is not None
        )
        self.clear_button.setEnabled(not self._capturing and reference is not None)
        self.plain_corrected.setEnabled(not self._capturing)

    def _redraw(self) -> None:
        self._last_frame = None
        self._update_live()

    def _update_live(self) -> None:
        live = self._acquisition.shared.diff_frame.get()
        self._update_controls()
        reference = self._reference
        if live is None or reference is None:
            self.image.hide()
            self.summary.setText(
                "Waiting for a live frame." if reference is not None else ""
            )
            return
        if live is self._last_frame:
            return
        self._last_frame = live
        try:
            delta, basis = compare_frames(live, reference.frame)
        except ValueError as error:
            self.image.hide()
            self.summary.setText(str(error))
            return
        magnitude = np.abs(delta)
        peak = float(magnitude.max())
        span = self.span.value() or peak
        absolute = self.mode.currentIndex() == 1
        rgb = _colored_difference(delta, magnitude, span or 1.0, absolute)
        height, width = delta.shape
        pixmap = QPixmap.fromImage(
            QImage(rgb.data, width, height, 3 * width, QImage.Format.Format_RGB888)
        )
        self.image.setPixmap(pixmap)
        self.image.show()
        changed = _changed_conditions(live, reference.frame)
        self.summary.setText(
            f"{basis} · Mean absolute {magnitude.mean():.3g} · Peak {peak:.3g} counts"
            f" · Color span {span:.3g} counts"
            f"{'' if absolute else ' · Red: increase / Blue: decrease'}"
            f"{' · Settings differ: ' + changed if changed else ''}"
        )


# --- Private helpers ---


def _plain_basis(reference: DiffReference, corrected: bool) -> DiffReference:
    plane = reference.frame.raw
    if plane is None:
        plane = reference.frame.corrected
    frame = DiffFrame(None, plane) if corrected else DiffFrame(plane, None)
    return replace(reference, frame=frame)


def _colored_difference(
    delta: np.ndarray, magnitude: np.ndarray, span: float, absolute: bool
) -> np.ndarray:
    intensity = np.rint(np.minimum(magnitude / span, 1) * 255).astype(np.uint8)
    if absolute:
        return np.repeat(intensity[..., None], 3, axis=2)
    rgb = np.zeros((*delta.shape, 3), dtype=np.uint8)
    rgb[..., 0] = np.where(delta > 0, intensity, 0)
    rgb[..., 2] = np.where(delta < 0, intensity, 0)
    return rgb


def _changed_conditions(live: DiffFrame, reference: DiffFrame) -> str:
    keys = {
        "camera": "camera",
        "exposure": "exposure",
        "gain": "gain",
        "power_zero_level": "power zero",
        "power_full_scale": "power scale",
    }
    return ", ".join(
        title
        for key, title in keys.items()
        if key in live.info
        and key in reference.info
        and live.info[key] != reference.info[key]
    )
