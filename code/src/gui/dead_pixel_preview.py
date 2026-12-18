"""Popup comparing the current frame before and after the dead pixel correction."""

import numpy as np
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QDialog, QGridLayout, QLabel, QWidget
from src.analysis.dead_pixels import raw_to_displayed_pixels
from src.analysis.processing import apply_colormap, orient

#: longest side of each of the three images on screen [px]
PREVIEW_SIZE_PX = 420
MARK_COLOR = "#00e5ff"  # circles around the marked pixels


class DeadPixelPreview(QDialog):
    """The frame as the camera sent it, after the correction, and their difference.

    Parameters
    ----------
    raw
        Camera frame before the correction, unoriented.
    corrected
        The same frame after replacing the marked pixels.
    pixels
        Marked (row, col) pixels in raw coordinates; circled in all three images.
    rotation_deg, mirror
        How the image is shown (see `orient`).
    colormap
        Color map of the first two images; the difference is gray (0 = mid gray).
    parent
        Owner window.
    """

    def __init__(
        self,
        raw: np.ndarray,
        corrected: np.ndarray,
        pixels: tuple[tuple[int, int], ...],
        rotation_deg: float | str,
        mirror: bool,
        colormap: str,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Dead pixel correction")
        original = orient(raw, rotation_deg, mirror).astype(np.float32)
        fixed = orient(corrected, rotation_deg, mirror).astype(np.float32)
        difference = fixed - original
        shown = raw_to_displayed_pixels(pixels, raw.shape[:2], rotation_deg, mirror)
        low, high = float(original.min()), float(original.max())
        if not high > low:
            high = low + 1.0
        maximum = float(np.abs(difference).max())
        spread = maximum or 1.0
        layout = QGridLayout(self)
        for column, (title, image, limits, name) in enumerate(
            (
                ("Original", original, (low, high), colormap),
                ("Corrected", fixed, (low, high), colormap),
                (
                    "Difference (corrected − original)",
                    difference,
                    (-spread, spread),
                    "Gray",
                ),
            )
        ):
            heading = QLabel(title)
            heading.setAlignment(Qt.AlignmentFlag.AlignCenter)
            layout.addWidget(heading, 0, column)
            picture = QLabel()
            picture.setAlignment(Qt.AlignmentFlag.AlignCenter)
            picture.setPixmap(
                _marked_pixmap(apply_colormap(image, limits, name), shown)
            )
            layout.addWidget(picture, 1, column)
        changed = int(np.count_nonzero(difference))
        summary = QLabel(
            f"{len(pixels)} marked pixel(s), circled; {changed} changed by the "
            f"correction, by up to {maximum:.4g} camera units. The images use the "
            "current frame."
        )
        summary.setWordWrap(True)
        layout.addWidget(summary, 2, 0, 1, 3)


# --- Private helpers ---


def _marked_pixmap(rgb: np.ndarray, pixels: list[tuple[int, int]]) -> QPixmap:
    """``rgb`` scaled to the preview size with a circle around each (row, col) pixel."""
    rgb = np.ascontiguousarray(rgb)
    height, width = rgb.shape[:2]
    image = QImage(rgb.data, width, height, 3 * width, QImage.Format.Format_RGB888)
    pixmap = QPixmap.fromImage(image.copy()).scaled(
        PREVIEW_SIZE_PX,
        PREVIEW_SIZE_PX,
        Qt.AspectRatioMode.KeepAspectRatio,
        Qt.TransformationMode.FastTransformation,
    )
    scale = pixmap.width() / width
    radius = max(5.0, scale)
    with QPainter(pixmap) as painter:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor(MARK_COLOR), 1.5))
        for row, col in pixels:
            center = QPointF((col + 0.5) * scale, (row + 0.5) * scale)
            painter.drawEllipse(center, radius, radius)
    return pixmap
