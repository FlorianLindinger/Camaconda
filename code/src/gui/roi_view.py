"""The ROI View panel: the analyzed region enlarged, with markers, fit and grid."""

import numpy as np
from PySide6.QtCore import QEvent, QPointF, QRectF, Qt
from PySide6.QtGui import QImage, QMouseEvent, QPainter, QPixmap
from PySide6.QtWidgets import QLabel, QSizePolicy
from src import config
from src.analysis.processing import (
    ColormapMode,
    apply_colormap,
    colormap_limits,
    draw_beam_contours,
    draw_crosshairs,
    draw_fit_ellipse,
    draw_fit_guides,
    draw_size_overlays,
    invert_marker_inplace,
    overlay_thickness,
    parse_color_to_rgb,
)
from src.core.state import FitResult, Settings, SharedData
from src.gui.image_view import (
    ImageView,
    XMarkerItem,
    draw_edge_numbers,
    draw_image_grid,
    draw_image_ruler,
)


class RoiView(QLabel):
    """The ROI of the shown image, scaled to the panel; the markers can be dragged.

    Parameters
    ----------
    settings, shared
        The app's settings and the data from the camera and fit threads.
    image_view
        The main image (its ROI and markers).
    """

    def __init__(
        self, settings: Settings, shared: SharedData, image_view: ImageView
    ) -> None:
        super().__init__()
        self.settings = settings
        self.shared = shared
        self.image_view = image_view
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setStyleSheet("border: 1px solid gray;")
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.setMinimumSize(100, 100)
        self.setMouseTracking(True)  # cursor over a movable marker
        #: (x, y, w, h) of the image region shown
        self.region: tuple[int, int, int, int] | None = None
        self._dragged: XMarkerItem | None = None

    def mousePressEvent(self, ev: QMouseEvent) -> None:
        if not self._handle_mouse(ev):
            super().mousePressEvent(ev)

    def mouseMoveEvent(self, ev: QMouseEvent) -> None:
        if not self._handle_mouse(ev):
            super().mouseMoveEvent(ev)

    def mouseReleaseEvent(self, ev: QMouseEvent) -> None:
        if not self._handle_mouse(ev):
            super().mouseReleaseEvent(ev)

    def update_view(
        self,
        rgb: np.ndarray,
        *,
        same_colors: bool,
        grid_lines: int,
        edge_numbers: bool,
        ruler: bool,
    ) -> None:
        """Show the ROI of ``rgb`` (the colored full image) with the overlays.

        Parameters
        ----------
        rgb
            The full image as shown.
        same_colors
            Keep the full image's colors; else the color map spans the ROI's range.
        grid_lines
            Grid lines across the view (0 = none).
        edge_numbers
            Pixel coordinates along the edges.
        ruler
            A scale bar.
        """
        if self.settings.roi_rect is None:
            return
        h, w = rgb.shape[:2]
        x, y, rw, rh = self.settings.roi_rect
        x, y = max(0, x), max(0, y)
        rw, rh = min(w - x, rw), min(h - y, rh)
        if rw <= 0 or rh <= 0:
            return
        settings = self.settings
        frame = self.shared.display_frame.get()
        sizes_shown = settings.show_d4s_ellipse or settings.show_d80_circle
        annotations = self.shared.annotations.get()
        crosshairs = annotations.crosshairs(
            settings, self.shared.beam_sizes.get(), self.shared.fit_result.get()
        )
        # overlays drawn into the full image (the saturation color can stay)
        baked = (
            settings.fit_enabled
            or sizes_shown
            or bool(crosshairs)
            or bool(annotations.contours)
        )
        if same_colors and (not baked or frame is None):
            # copy: the overlays below draw in place and must not touch the main image
            roi_rgb = rgb[y : y + rh, x : x + rw].copy()
        else:
            # Reapply the full-image color mapping without its baked-in overlays.
            if frame is None or frame.shape[:2] != (h, w):
                return
            crop = frame[y : y + rh, x : x + rw]
            roi_rgb = apply_colormap(
                crop,
                colormap_limits(
                    frame if same_colors else crop,
                    settings.colormap_mode if same_colors else ColormapMode.RELATIVE,
                    self.shared.power_scale.get(),
                    bool(self.shared.background_subtracted.get())
                    if same_colors
                    else False,
                    settings.colormap_custom_percent if same_colors else None,
                    digital_gain=settings.digital_gain,
                ),
                self.settings.colormap,
                self.settings.colormap_log,
            )
            saturated = annotations.saturated
            if saturated is not None and saturated.shape == (h, w):
                roi_rgb[saturated[y : y + rh, x : x + rw]] = config.SATURATED_COLOR
        factor = _SUPERSAMPLE_FACTOR if min(rw, rh) < _SUPERSAMPLE_BELOW_PX else 1
        if factor > 1:
            roi_rgb = np.repeat(np.repeat(roi_rgb, factor, axis=0), factor, axis=1)

        for marker in self.image_view.markers:
            if not marker.isVisible():
                continue
            center = marker.center_in_image()
            if x <= center.x() < x + rw and y <= center.y() < y + rh:
                # The scene uses pixel edges, OpenCV pixel centers: shift by 0.5.
                invert_marker_inplace(
                    roi_rgb,
                    center.x() - x - 0.5,
                    center.y() - y - 0.5,
                    max(3.0, marker.base_half_size()),
                    supersample_factor=factor,
                    circle=marker is self.image_view.circle_marker,
                )
        roi_rgb = np.ascontiguousarray(roi_rgb)
        rh2, rw2 = roi_rgb.shape[:2]
        pixmap = QPixmap.fromImage(
            QImage(roi_rgb.data, rw2, rh2, 3 * rw2, QImage.Format.Format_RGB888).copy()
        )
        pixmap = pixmap.scaled(
            self.contentsRect().size(),
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.FastTransformation,
        )
        # bottom to top as in the full image: the fit stays visible over the contours
        if (annotations.contours or crosshairs) and not pixmap.isNull():
            pixmap = self._draw_annotations(
                pixmap, annotations.contours, crosshairs, x, y, rw, rh
            )
        if sizes_shown and not pixmap.isNull():
            pixmap = self._draw_sizes(pixmap, x, y, rw, rh)
        fit = self.shared.fit_result.get() if settings.fit_enabled else None
        if (
            fit is not None
            and not pixmap.isNull()
            and (
                settings.show_fit
                or settings.show_fit_minor
                or settings.show_fit_major
                or settings.show_fit_center
            )
        ):
            pixmap = self._draw_fit(pixmap, fit, x, y, rw, rh)
        if grid_lines > 0 and not pixmap.isNull():
            # Nearest-neighbor scaling can skip or duplicate a one-pixel line.
            painter = QPainter(pixmap)
            draw_image_grid(painter, QRectF(pixmap.rect()), grid_lines)
            painter.end()
        if edge_numbers and not pixmap.isNull():
            with QPainter(pixmap) as painter:
                draw_edge_numbers(
                    painter,
                    QRectF(pixmap.rect()),
                    QRectF(x, y, rw, rh),
                    settings.pixel_size_um,
                    h,
                )
        if ruler and not pixmap.isNull():  # Display → Show Ruler
            pixel = settings.pixel_size_um
            with QPainter(pixmap) as painter:
                draw_image_ruler(
                    painter,
                    QRectF(pixmap.rect()),
                    (pixel or 1.0) * rw / pixmap.width(),
                    "µm" if pixel else "px",  # image pixels until the size is set
                    pixel,
                )
        self.setPixmap(pixmap)
        self.region = (x, y, rw, rh)

    def _image_point(self, position: QPointF) -> QPointF | None:
        """Image coordinates (pixel edges, as the scene) of a ROI View position."""
        pixmap = self.pixmap()
        if self.region is None or pixmap.isNull():
            return None
        x, y, rw, _rh = self.region
        box = self.contentsRect()
        left = box.left() + (box.width() - pixmap.width()) / 2
        top = box.top() + (box.height() - pixmap.height()) / 2
        scale = rw / max(pixmap.width(), 1)
        return QPointF(
            x + (position.x() - left) * scale, y + (position.y() - top) * scale
        )

    def _marker_at(self, point: QPointF) -> XMarkerItem | None:
        """The marker under ``point``; the X has priority."""
        pixmap = self.pixmap()
        if self.region is None:
            return None
        reach = 8 * self.region[2] / max(pixmap.width(), 1)  # 8 screen px
        for marker in self.image_view.markers:
            if not marker.isVisible():
                continue
            offset = point - marker.center_in_image()
            distance = (offset.x() ** 2 + offset.y() ** 2) ** 0.5
            if distance <= max(reach, marker.half_size_in_image()):
                return marker
        return None

    def _handle_mouse(self, event: QMouseEvent) -> bool:
        """Drag a movable marker; True if the event was used."""
        point = self._image_point(event.position())
        kind = event.type()
        if point is None:
            return False
        left_press = (
            kind == QEvent.Type.MouseButtonPress
            and event.button() == Qt.MouseButton.LeftButton
        )
        if left_press:
            self._dragged = self._marker_at(point)
            return self._dragged is not None
        if kind == QEvent.Type.MouseMove:
            if self._dragged is not None:
                marker = self._dragged
                marker.set_center(point.x(), point.y(), user_positioned=True)
                return True
            over = self._marker_at(point) is not None
            self.setCursor(
                Qt.CursorShape.SizeAllCursor if over else Qt.CursorShape.ArrowCursor
            )
        if kind == QEvent.Type.MouseButtonRelease and self._dragged is not None:
            self._dragged = None
            return True
        return False

    def _draw_sizes(self, pixmap: QPixmap, x: int, y: int, rw: int, rh: int):
        """D4σ ellipse and centroid, D80 circle (as chosen) on the scaled ROI."""
        image = pixmap.toImage().convertToFormat(QImage.Format.Format_RGB888)
        width, height = image.width(), image.height()
        pixels = np.ndarray(
            (height, width, 3),
            dtype=np.uint8,
            buffer=image.bits(),
            strides=(image.bytesPerLine(), 3, 1),
        )
        draw_size_overlays(
            pixels,
            self.shared.beam_sizes.get() or {},
            d4s=self.settings.show_d4s_ellipse,
            d80=self.settings.show_d80_circle,
            origin=(x, y),
            scale=(width / rw, height / rh),
            thickness=overlay_thickness(
                pixels.shape, self.settings.double_lines_from_px
            ),
        )
        return QPixmap.fromImage(image)

    def _draw_annotations(
        self,
        pixmap: QPixmap,
        contours: tuple[tuple[np.ndarray, ...], ...],
        crosshairs: dict[str, tuple[float, float]],
        x: int,
        y: int,
        rw: int,
        rh: int,
    ) -> QPixmap:
        """Measured beam contours and crosshairs on the scaled ROI."""
        image = pixmap.toImage().convertToFormat(QImage.Format.Format_RGB888)
        width, height = image.width(), image.height()
        pixels = np.ndarray(
            (height, width, 3),
            dtype=np.uint8,
            buffer=image.bits(),
            strides=(image.bytesPerLine(), 3, 1),
        )
        placement = {
            "origin": (float(x), float(y)),
            "scale": (width / rw, height / rh),
        }
        if contours:
            draw_beam_contours(
                pixels,
                contours,
                [color for _fraction, color in config.BEAM_CONTOURS],
                thickness=overlay_thickness(
                    pixels.shape, self.settings.double_outlines_from_px
                ),
                **placement,
            )
        if crosshairs:
            draw_crosshairs(
                pixels,
                crosshairs,
                config.CROSSHAIR_STYLES,
                thickness=overlay_thickness(
                    pixels.shape, self.settings.double_lines_from_px
                ),
                **placement,
            )
        return QPixmap.fromImage(image)

    def _draw_fit(
        self, pixmap: QPixmap, fit: FitResult, x: int, y: int, rw: int, rh: int
    ):
        settings = self.settings
        image = pixmap.toImage().convertToFormat(QImage.Format.Format_RGB888)
        width, height = image.width(), image.height()
        pixels = np.ndarray(
            (height, width, 3),
            dtype=np.uint8,
            buffer=image.bits(),
            strides=(image.bytesPerLine(), 3, 1),
        )
        shorter_side = min(width, height)
        thickness = overlay_thickness(pixels.shape, self.settings.double_lines_from_px)
        scale = min(width / rw, height / rh)
        _, fx, fy, dx, dy, angle, *_ = fit
        cx = (fx - x + 0.5) * width / rw - 0.5
        cy = (fy - y + 0.5) * height / rh - 0.5
        if settings.show_fit:
            rim, dashes = config.FIT_ELLIPSE_COLORS
            draw_fit_ellipse(
                pixels,
                cx,
                cy,
                dx * scale / 2,
                dy * scale / 2,
                np.degrees(angle),
                (parse_color_to_rgb(rim), parse_color_to_rgb(dashes)),
                thickness=overlay_thickness(
                    pixels.shape, self.settings.double_outlines_from_px
                ),
            )
        if (
            settings.show_fit_minor
            or settings.show_fit_major
            or settings.show_fit_center
        ):
            draw_fit_guides(
                pixels,
                cx,
                cy,
                dx * scale,
                dy * scale,
                angle,
                minor=settings.show_fit_minor,
                major=settings.show_fit_major,
                center=settings.show_fit_center,
                thickness=thickness,
                center_radius=max(5, round(shorter_side * 0.02)),
            )
        return QPixmap.fromImage(image)


# --- Private helpers ---

# ROIs smaller than this [px] show their pixels repeated (sharper lines)
_SUPERSAMPLE_BELOW_PX = 150
_SUPERSAMPLE_FACTOR = 3
