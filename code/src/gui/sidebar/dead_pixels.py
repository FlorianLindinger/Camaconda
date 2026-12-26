"""Sidebar "Dead Pixels" part: mark, detect, clear and undo dead pixels."""

import logging
from collections.abc import Callable, Iterable

from cameras import Camera
from pyapp.DONT_CHANGE.toolkit.buttons import Button
from pyapp.DONT_CHANGE.toolkit.choices import Checkbox
from pyapp.DONT_CHANGE.toolkit.log import PROBLEM
from pyapp.DONT_CHANGE.toolkit.number_fields import FloatSelector
from pyapp.DONT_CHANGE.toolkit.sidebar import CollapsibleSection
from PySide6.QtWidgets import QLabel, QMessageBox
from src import config
from src.analysis.dead_pixels import (
    displayed_to_raw_pixel,
    find_outlier_pixels,
    raw_to_displayed_pixels,
)
from src.core.saving import load_background, save_dead_pixels
from src.core.state import Settings, SharedData
from src.gui.image_view import ImageView

log = logging.getLogger(__name__)


class DeadPixelControls:
    """Dead pixel list of the connected camera, saved in its folder.

    Parameters
    ----------
    settings
        Gets ``correct_dead_pixels``; its rotation and mirroring map clicked pixels.
    shared
        Its ``analysis_frame`` gives the shown image size.
    image_view
        Circles detected pixels while asking whether to mark them.
    camera
        Returns the connected camera, or None.
    show_preview
        Opens the before/after comparison of the current frame.
    """

    def __init__(
        self,
        settings: Settings,
        shared: SharedData,
        image_view: ImageView,
        camera: Callable[[], Camera | None],
        show_preview: Callable[[], object] = lambda: None,
    ) -> None:
        self._settings = settings
        self._shared = shared
        self._image_view = image_view
        self._camera = camera
        # earlier dead pixel sets of the current camera, newest last
        self._history: list[tuple[tuple[int, int], ...]] = []
        self.dead_correct_checkbox = Checkbox(
            lambda v: setattr(settings, "correct_dead_pixels", v),
            "Correct Dead Pixels",
            start_value=True,
        )
        self.dead_correct_checkbox.setObjectName("correct_dead_pixels")
        self.dead_correct_checkbox.setToolTip(
            "Replace marked pixels by their neighbors' median"
        )
        self.dead_sigma_selector = FloatSelector(
            None, start_value=8.0, min_float=2.0, max_float=100.0, step=1, decimals=1,
            label="Threshold [σ]",
        )  # fmt: skip
        self.dead_sigma_selector.setObjectName("dead_pixel_sigma")
        self.dead_sigma_selector.setToolTip(
            "Detection: how far (in robust standard deviations) a background pixel may "
            "differ from its neighbors"
        )
        self.detect_dead_button = Button(self.detect, "Detect in Background")
        self.detect_dead_button.setToolTip(
            "Find hot/dead pixels in the saved background. They are saved for each camera."
        )
        self.clear_dead_button = Button(self.clear, "Clear Dead Pixels")
        self.clear_dead_button.setToolTip("Forget all marked pixels")
        self.undo_dead_button = Button(self.undo, "Undo Last Change")
        self.undo_dead_button.setEnabled(False)
        self.undo_dead_button.setToolTip(
            "Restore the marked pixels before the last change "
            "(detection, clearing or Ctrl+Alt+click)"
        )
        self.preview_button = Button(show_preview, "Show Correction…")
        self.preview_button.setToolTip(
            "The current frame before and after replacing the marked pixels, and the "
            "difference, side by side with the marked pixels circled"
        )
        self.dead_count_label = QLabel("Ctrl+Alt+click the image to mark a pixel")
        self.dead_count_label.setWordWrap(True)

    def section(self) -> CollapsibleSection:
        return CollapsibleSection(
            "Dead Pixels",
            self.dead_correct_checkbox,
            self.dead_sigma_selector,
            self.detect_dead_button,
            self.clear_dead_button,
            self.undo_dead_button,
            self.preview_button,
            self.dead_count_label,
        )

    def forget_history(self) -> None:
        """Drop the undo steps (they belong to the previous camera)."""
        self._history.clear()
        self.undo_dead_button.setEnabled(False)

    def update_label(self) -> None:
        camera = self._camera()
        count = len(camera.dead_pixels) if camera is not None else 0
        self.dead_count_label.setText(
            f"{count} pixel(s) marked. Ctrl+Alt+click the image to mark/unmark one."
        )

    def toggle_pixel(self, x: int, y: int) -> None:
        """Mark or unmark the pixel at column ``x``, row ``y`` of the shown image."""
        frame = self._shared.analysis_frame.get()
        if frame is None or not (0 <= y < frame.shape[0] and 0 <= x < frame.shape[1]):
            return
        settings = self._settings
        pixel = displayed_to_raw_pixel(
            (y, x), frame.shape[:2], settings.rotation_deg, settings.mirror
        )
        camera = self._camera()
        if camera is None:
            return
        pixels = set(camera.dead_pixels)
        pixels.symmetric_difference_update({pixel})
        self._store(pixels)
        state = "marked" if pixel in pixels else "unmarked"
        log.info(f"Pixel row {pixel[0]}, column {pixel[1]} {state} as dead")

    def detect(self) -> None:
        """Find outliers in the background and mark them if the user agrees."""
        camera = self._camera()
        if camera is None:
            log.log(PROBLEM, "Connect a camera first")
            return
        try:
            background = load_background(camera)
        except (OSError, ValueError) as error:
            log.log(PROBLEM, f"Could not read the background ({error}). Retake it")
            return
        if background is None:
            log.log(PROBLEM, "Take a background first: dead pixels are found in it")
            return
        found = find_outlier_pixels(background, self.dead_sigma_selector.get())
        if len(found) > 0.01 * background.size:
            log.warning(f"{len(found)} pixels found: too many, raise the threshold")
            return
        marked = set(camera.dead_pixels)
        new = sorted(set(found) - marked)
        if not new:
            log.info(f"No new hot/dead pixels in the background ({len(found)} known)")
            return
        # preview: circle the candidates in the shown (rotated/mirrored) image
        shown = raw_to_displayed_pixels(
            new,
            background.shape[:2],
            self._settings.rotation_deg,
            self._settings.mirror,
        )
        self._image_view.set_highlighted_pixels([(col, row) for row, col in shown])
        try:
            answer = QMessageBox.question(
                self.detect_dead_button.window(),
                "Detected dead pixels",
                f"Found {len(new)} new hot/dead pixel(s) in the background, circled "
                "in the image. Mark them as dead?\n\nUndo Last Change removes them "
                "again.",
            )
        finally:
            self._image_view.set_highlighted_pixels([])
        if answer != QMessageBox.StandardButton.Yes:
            log.info("Detected pixels discarded")
            return
        self._store(marked | set(new))
        log.info(f"Marked {len(new)} hot/dead pixel(s) found in the background")

    def clear(self) -> None:
        self._store(())

    def undo(self) -> None:
        camera = self._camera()
        if camera is None or not self._history:
            return
        previous = self._history.pop()
        self._store(previous, undoable=False)
        if camera.dead_pixels != previous:  # saving failed: keep the step
            self._history.append(previous)
            self.undo_dead_button.setEnabled(True)
            return
        log.info(f"Undone: {len(previous)} pixel(s) marked as dead")

    def _store(self, pixels: Iterable[tuple[int, int]], undoable: bool = True) -> None:
        camera = self._camera()
        if camera is None:
            return
        pixels = tuple(sorted(set(pixels)))
        previous = tuple(camera.dead_pixels)
        try:
            save_dead_pixels(camera, pixels)
        except OSError as error:
            log.error(f"Could not save dead pixels: {error}")
            return
        if undoable and pixels != previous:
            self._history.append(previous)
            del self._history[: -config.DEAD_PIXEL_UNDO_STEPS]
        camera.dead_pixels = pixels
        self.undo_dead_button.setEnabled(bool(self._history))
        self.update_label()
