"""The main image view: the image with its overlays, zoom and mouse control."""

import math
from collections.abc import Iterable, Sequence
from typing import NamedTuple

from PySide6.QtCore import (
    QEasingCurve,
    QEvent,
    QPoint,
    QPointF,
    QRect,
    QRectF,
    QSize,
    Qt,
    QTimer,
    QVariantAnimation,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QContextMenuEvent,
    QFont,
    QFontMetrics,
    QKeyEvent,
    QMouseEvent,
    QNativeGestureEvent,
    QPainter,
    QPalette,
    QPen,
    QPixmap,
    QResizeEvent,
    QTransform,
    QWheelEvent,
    qGray,
)
from PySide6.QtWidgets import QGraphicsPixmapItem, QGraphicsScene, QGraphicsView
from src import config
from src.gui.animations import animations_enabled
from src.gui.image_drawing import (
    distance_text,
    draw_edge_numbers,
    draw_image_grid,
    draw_image_ruler,
    length_text,
)
from src.gui.image_items import CircleMarkerItem, ROIRect, XMarkerItem

THEME_REFRESH_EVENT_TYPES = {
    event_type
    for event_type in (
        getattr(QEvent.Type, "ThemeChange", None),
        getattr(QEvent.Type, "ApplicationPaletteChange", None),
        getattr(QEvent.Type, "PaletteChange", None),
    )
    if event_type is not None
}


class _Glide(NamedTuple):
    """A smooth zoom or move that is still running; scenes are in image pixels."""

    start_center: QPointF
    start_scale: float
    end_center: QPointF
    end_scale: float
    end_scroll: tuple[int, int]
    end_rect: QRectF  # as visible_image_rect


class ImageView(QGraphicsView):
    """Image with ROI rectangle, markers, grid and ruler.

    Ctrl+Alt+click emits ``pixel_ctrl_clicked(x, y)`` (image pixel), to mark dead
    pixels: rare enough not to happen while dragging the ROI or a marker.
    With zoom enabled (:meth:`set_zoom_enabled`) the mouse wheel and pinch zoom, and
    dragging or two-finger scrolling moves the image.
    """

    MAX_ZOOM = 64.0  # screen pixels per image pixel
    WHEEL_ZOOM_PER_NOTCH = 1.25
    GLIDE_MS = 150
    FLASH_MS = 250  # fades out: bright for a little over half of it
    FLASH_WIDTH_PX = 5

    pixel_ctrl_clicked = Signal(int, int)
    #: a distance measurement was completed: (dx, dy) in image pixels
    distance_measured = Signal(float, float)
    #: measure mode turned on or off (button, M key or Esc)
    measure_mode_changed = Signal(bool)
    #: right click on the image (not while measuring): global position for a menu
    context_menu_requested = Signal(QPoint)
    #: zoomed or panned
    view_moved = Signal()

    def __init__(self, pixmap: QPixmap):
        super().__init__()
        self._skip_context_menu = False
        # before any item is added: adding items already sends viewport events
        self._zoom_wanted = False  # by the mode; off while a message is shown
        self._zoom_enabled = False
        self._message_shown = False
        self._zoom_before_message = ""  # as from get_zoom_state
        self._pan_origin: QPointF | None = None
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        # Explicitly disable smoothing/aliasing to see pixels as pixels
        self.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        self.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, False)
        self.setViewportUpdateMode(
            QGraphicsView.ViewportUpdateMode.BoundingRectViewportUpdate
        )
        # a divider moved beside a zoomed image: it loses or gains the same on both sides
        self.setResizeAnchor(QGraphicsView.ViewportAnchor.AnchorViewCenter)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setOptimizationFlag(
            QGraphicsView.OptimizationFlag.DontAdjustForAntialiasing, True
        )
        self._fit_view_pending = False
        self._follow_view_size = False  # showed the whole image before a resize
        self._fit_view_timer = QTimer(self)
        self._fit_view_timer.setSingleShot(True)
        self._fit_view_timer.setInterval(_FIT_IN_VIEW_DELAY_MS)
        self._fit_view_timer.timeout.connect(self._apply_fit_in_view)

        self._scene = QGraphicsScene(self)
        self.setScene(self._scene)

        self.img_item = QGraphicsPixmapItem(pixmap)
        self._scene.addItem(self.img_item)

        img_rect = QRectF(pixmap.rect())
        self.roi = ROIRect(
            img_rect, width=pixmap.width() * 0.25, height=pixmap.height() * 0.25
        )
        # center
        cx = (img_rect.width() - self.roi.rect().width()) / 2
        cy = (img_rect.height() - self.roi.rect().height()) / 2
        self.roi.setPos(cx, cy)
        self._scene.addItem(self.roi)
        self.x_marker = XMarkerItem(img_rect, size=config.X_MARKER_SIZE_PX)
        self.circle_marker = CircleMarkerItem(
            img_rect, size=config.CIRCLE_MARKER_DIAMETER_PX
        )
        self.markers = (self.x_marker, self.circle_marker)
        for marker in self.markers:
            marker.setZValue(2.0)
            marker.setVisible(False)
            self._scene.addItem(marker)

        self.x_marker.setZValue(3.0)  # The X receives clicks where the markers overlap.
        self._marker_view_scale = 0.0  # view scale the markers were sized for
        self.setSceneRect(img_rect)
        self._queue_fit_in_view()
        self._grid_line_count = 7
        self._ruler_pixel_size_um: float | None = None
        self._ruler_shown = False
        self._pixel_size_um: float | None = None  # for distances, also without a ruler
        self._edge_numbers = False
        self._measure_mode = False
        self._measure_points: list[QPointF] = []  # 0, 1 or 2 points in image pixels
        self._highlighted_pixels: list[tuple[int, int]] = []  # (x, y) to circle
        self._measure_hover: QPointF | None = None
        self._glide: _Glide | None = None
        self._glide_animation = QVariantAnimation(self)
        self._glide_animation.setDuration(self.GLIDE_MS)
        self._glide_animation.setStartValue(0.0)
        self._glide_animation.setEndValue(1.0)
        self._glide_animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._glide_animation.valueChanged.connect(self._show_glide)
        self._glide_animation.finished.connect(self._finish_glide)
        self._flash_opacity = 0.0
        self._flash_animation = QVariantAnimation(self)
        self._flash_animation.setDuration(self.FLASH_MS)
        self._flash_animation.setStartValue(1.0)
        self._flash_animation.setEndValue(0.0)
        self._flash_animation.setEasingCurve(QEasingCurve.Type.InQuad)
        self._flash_animation.valueChanged.connect(self._show_flash)

    def _queue_fit_in_view(self):
        if self._fit_view_pending:
            return
        self._fit_view_pending = True
        self._fit_view_timer.start()

    def _apply_fit_in_view(self):
        self._finish_glide()
        self._fit_view_pending = False
        if not self.sceneRect().isValid():
            return
        viewport_rect = self.viewport().rect()
        if not viewport_rect.isValid() or viewport_rect.isEmpty():
            return
        shows_all, self._follow_view_size = self._follow_view_size, False
        if (
            self._zoom_enabled
            and not shows_all
            and self.transform().m11() > self._fit_scale()
        ):
            return  # keep the user's zoom; it never shows less than the whole image
        self.fitInView(self.sceneRect(), Qt.AspectRatioMode.KeepAspectRatio)

    # --- zoom ---

    @property
    def zoom_enabled(self) -> bool:
        """Whether the mode allows zooming (also while a message pauses it)."""
        return self._zoom_wanted

    def set_zoom_enabled(self, enabled: bool, start_rect: QRectF | None = None):
        """Allow zooming and moving; ``start_rect`` (image pixels) is shown first.

        While a message is shown, the next image starts whole instead.
        """
        self._finish_glide()
        self._zoom_wanted = enabled
        self._zoom_enabled = enabled and not self._message_shown
        self._zoom_before_message = ""
        self._pan_origin = None
        self.viewport().unsetCursor()
        if self._zoom_enabled and start_rect is not None and not start_rect.isEmpty():
            self.fitInView(start_rect, Qt.AspectRatioMode.KeepAspectRatio)
            self._clamp_zoom()
        else:
            self.reset_zoom()

    def set_message_shown(self, shown: bool, *, keep_zoom: bool = True) -> None:
        """Show a message instead of a camera image: whole, without zooming or moving.

        Parameters
        ----------
        shown
            Call with True before the message replaces the image, with False after an
            image replaced the message.
        keep_zoom
            Return to the zoom from before the message; False shows the whole image.
        """
        if shown == self._message_shown:
            return
        if shown:
            self._zoom_before_message = self.get_zoom_state()
        self._message_shown = shown
        self._zoom_enabled = self._zoom_wanted and not shown
        self._pan_origin = None
        self.viewport().unsetCursor()
        self.reset_zoom()
        if not shown and keep_zoom:
            self.restore_zoom_state(self._zoom_before_message)

    def visible_fraction(self) -> float:
        """Part of the image area that is shown (1 = the whole image)."""
        image, shown = self.img_item.sceneBoundingRect(), self.visible_image_rect()
        area = image.width() * image.height()
        return shown.width() * shown.height() / area if area else 1.0

    @property
    def zoomed_in(self) -> bool:
        """Whether the zoom shows only a part of the image."""
        # rounding to whole screen pixels may cut a little off a fully shown image
        return self._zoom_enabled and self.visible_fraction() < 0.99

    def reset_zoom(self):
        """Show the whole image."""
        self._finish_glide()
        self._fit_view_pending = False
        self._fit_view_timer.stop()
        if self.sceneRect().isValid() and not self.viewport().rect().isEmpty():
            self.fitInView(self.sceneRect(), Qt.AspectRatioMode.KeepAspectRatio)

    def _sync_marker_view_scale(self) -> None:
        for marker in self.markers:
            marker.set_view_scale(self.transform().m11())

    def zoom_by(
        self, factor: float, anchor: QPointF | None = None, *, smooth: bool = False
    ) -> None:
        """Zoom by ``factor`` around ``anchor`` (viewport position, default: center).

        ``smooth``: glide there, see `_glide_from`.
        """
        if not self._zoom_enabled or factor <= 0:
            return
        start = self._shown_center(), self.transform().m11()
        self._finish_glide()
        if anchor is None:
            anchor = QPointF(self.viewport().rect().center())
        before = self.mapToScene(anchor.toPoint())
        scale = self.transform().m11()
        target = min(max(scale * factor, self._fit_scale()), self.MAX_ZOOM)
        if target == scale:
            return
        self._follow_view_size = False
        self.scale(target / scale, target / scale)
        # keep the image point under the anchor in place
        after = self.mapToScene(anchor.toPoint())
        self._scroll_by_scene(before - after)
        if smooth:
            self._glide_from(*start)

    def center_on(self, point: QPointF, *, smooth: bool = False) -> None:
        """Move the zoomed view to an image position, as far as the image reaches."""
        if self._zoom_enabled:
            start = self._shown_center(), self.transform().m11()
            self._finish_glide()
            self._scroll_by_scene(point - self._shown_center())
            if smooth:
                self._glide_from(*start)

    def _shown_center(self) -> QPointF:
        return self.mapToScene(self.viewport().rect()).boundingRect().center()

    def _glide_from(self, center: QPointF, scale: float) -> None:
        """Show the way from there to the present view, which counts from now on.

        ``visible_image_rect`` already is the end: the analysis never uses a region in
        between.
        """
        end = _Glide(
            center,
            scale,
            self._shown_center(),
            self.transform().m11(),
            (self.horizontalScrollBar().value(), self.verticalScrollBar().value()),
            self.visible_image_rect(),
        )
        if animations_enabled() and self.isVisible():
            self._glide = end
            self._show_glide(0.0)
            self._glide_animation.start()

    def _show_glide(self, progress: float) -> None:
        glide = self._glide
        if glide is None:
            return
        first, last = glide.start_scale, glide.end_scale
        scale = first * (last / first) ** progress
        # zooming: this share of the way keeps the point under the anchor in place
        way = progress
        if abs(last / first - 1) > 1e-6:
            way = (1 / first - 1 / scale) / (1 / first - 1 / last)
        self.setTransform(QTransform.fromScale(scale, scale))
        self.centerOn(
            glide.start_center + (glide.end_center - glide.start_center) * way
        )

    def _finish_glide(self) -> None:
        glide, self._glide = self._glide, None
        if glide is None:
            return
        self._glide_animation.stop()
        self.setTransform(QTransform.fromScale(glide.end_scale, glide.end_scale))
        self.horizontalScrollBar().setValue(glide.end_scroll[0])
        self.verticalScrollBar().setValue(glide.end_scroll[1])

    def flash(self) -> None:
        """Light up the border of the image for a moment, e.g. after saving it."""
        if animations_enabled() and self.isVisible():
            self._flash_animation.stop()
            self._flash_animation.start()

    def _show_flash(self, opacity: float) -> None:
        self._flash_opacity = opacity
        self.viewport().update()

    def _draw_flash(self, painter: QPainter) -> None:
        image = self.viewportTransform().mapRect(self.img_item.sceneBoundingRect())
        half = self.FLASH_WIDTH_PX / 2
        border = image.intersected(QRectF(self.viewport().rect()))
        painter.save()
        painter.resetTransform()
        painter.setOpacity(self._flash_opacity)
        pen = QPen(QColor("white"), self.FLASH_WIDTH_PX)
        pen.setJoinStyle(Qt.PenJoinStyle.MiterJoin)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(border.adjusted(half, half, -half, -half))
        painter.restore()

    def visible_image_rect(self) -> QRectF:
        """Part of the image inside the viewport, in image pixels."""
        if self._glide is not None:
            return QRectF(self._glide.end_rect)
        shown = self.mapToScene(self.viewport().rect()).boundingRect()
        return shown.intersected(self.img_item.sceneBoundingRect())

    def wheelEvent(self, event: QWheelEvent) -> None:
        if not self._zoom_enabled:
            return super().wheelEvent(event)
        delta = event.angleDelta()
        if _is_touchpad_scroll(event):
            pixels = event.pixelDelta()
            if pixels.isNull():  # Windows touchpads only report angles
                pixels = delta / 2
            scale = self.transform().m11()
            self._scroll_by_scene(QPointF(-pixels.x() / scale, -pixels.y() / scale))
        elif delta.y():
            self.zoom_by(
                self.WHEEL_ZOOM_PER_NOTCH ** (delta.y() / 120), event.position()
            )
        event.accept()
        return None

    def viewportEvent(self, event: QEvent) -> bool:
        if (
            self._zoom_enabled
            and isinstance(event, QNativeGestureEvent)
            and event.gestureType() == Qt.NativeGestureType.ZoomNativeGesture
        ):  # macOS pinch
            self.zoom_by(1.0 + event.value(), event.position())
            return True
        return super().viewportEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        if self._zoom_enabled and event.button() == Qt.MouseButton.LeftButton:
            item = self.itemAt(event.position().toPoint())
            if item is None or item is self.img_item:
                self.reset_zoom()
                event.accept()
                return
        super().mouseDoubleClickEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._measure_mode and len(self._measure_points) == 1:
            self._measure_hover = self._clamped(
                self.mapToScene(event.position().toPoint())
            )
            self.viewport().update()
        if self._pan_origin is not None:
            position = event.position()
            scale = self.transform().m11()
            shift = (self._pan_origin - position) / scale
            self._pan_origin = position
            self._scroll_by_scene(shift)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if self._pan_origin is not None and event.button() == Qt.MouseButton.LeftButton:
            self._pan_origin = None
            self.viewport().unsetCursor()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def _fit_scale(self, size: QSize | None = None) -> float:
        """Scale that shows the whole image in ``size`` (None: the view's size)."""
        scene = self.sceneRect()
        size = self.viewport().size() if size is None else size
        if scene.isEmpty() or size.isEmpty():
            return 1.0
        return min(size.width() / scene.width(), size.height() / scene.height())

    def _clamp_zoom(self):
        scale = self.transform().m11()
        target = min(max(scale, self._fit_scale()), self.MAX_ZOOM)
        if target != scale:
            self.scale(target / scale, target / scale)

    def _scroll_by_scene(self, shift: QPointF):
        """Move the view by ``shift`` image pixels (limited to the image)."""
        self._finish_glide()
        scale = self.transform().m11()
        for bar, value in (
            (self.horizontalScrollBar(), shift.x()),
            (self.verticalScrollBar(), shift.y()),
        ):
            bar.setValue(bar.value() + round(value * scale))
        self.view_moved.emit()

    def setPixmap(self, pixmap: QPixmap):
        self.img_item.setPixmap(pixmap)
        # a device pixel ratio of 2: two drawn pixels per camera pixel
        img_rect = QRectF(QPointF(), pixmap.deviceIndependentSize())
        if self.sceneRect() != img_rect:
            self.setSceneRect(img_rect)
            self.roi.img_rect = img_rect
            self._clamp_roi_to_image(img_rect)
            if self._zoom_enabled:
                self.reset_zoom()  # a new camera: start with the whole image
            self._queue_fit_in_view()
            for marker in self.markers:
                marker.update_size_for_image(img_rect)
                if not marker.has_user_position():
                    marker.set_center(img_rect.center().x(), img_rect.center().y())

    def _clamp_roi_to_image(self, img_rect: QRectF):
        """Keep the ROI inside the image when the camera (and so the image size) changes."""
        x, y, w, h = self.get_roi_rect()
        img_w, img_h = float(img_rect.width()), float(img_rect.height())
        if img_w <= 0 or img_h <= 0:
            return
        w = min(max(8.0, w), img_w)
        h = min(max(8.0, h), img_h)
        x = min(max(0.0, x), img_w - w)
        y = min(max(0.0, y), img_h - h)
        self.roi.set_roi_geometry(x, y, w, h)

    def set_roi_visible(self, visible: bool):
        self.roi.setVisible(visible)

    def set_x_marker_visible(self, visible: bool):
        self._set_marker_visible(self.x_marker, visible)

    def set_circle_marker_visible(self, visible: bool):
        self._set_marker_visible(self.circle_marker, visible)

    def _set_marker_visible(self, marker: XMarkerItem, visible: bool) -> None:
        marker.setVisible(visible)
        if visible:
            if not marker.has_user_position():
                # the middle of the part on screen, so it is seen at every zoom
                shown = self.visible_image_rect()
                if shown.isEmpty():
                    shown = self.img_item.sceneBoundingRect()
                marker.set_center(shown.center().x(), shown.center().y())
            self._focus_marker(marker)
        else:
            marker.cancel_interaction()

    def _focus_marker(self, marker: XMarkerItem) -> None:
        self.setFocus(Qt.FocusReason.OtherFocusReason)
        marker.setFocus(Qt.FocusReason.OtherFocusReason)

    def focus_x_marker(self):
        self._focus_marker(self.x_marker)

    def x_marker_center(self):
        return self.x_marker.center_in_image() if self.x_marker.isVisible() else None

    def x_marker_half_size(self):
        return self.x_marker.half_size_in_image()

    def get_x_marker_state(self):
        return self._marker_state(self.x_marker)

    def set_x_marker_state(self, state_tuple: Sequence[float] | None) -> None:
        if state_tuple and len(state_tuple) >= 3:
            self._restore_marker_state(self.x_marker, state_tuple[:3])

    def set_markers_locked(self, locked: bool):
        for marker in self.markers:
            marker.set_locked(locked)

    def set_grid_line_count(self, count: int):
        self._grid_line_count = max(0, count)
        self.viewport().update()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if self._measure_mode and event.button() == Qt.MouseButton.LeftButton:
            self._add_measure_point(self.mapToScene(event.position().toPoint()))
            event.accept()
            return
        if self._measure_mode and event.button() == Qt.MouseButton.RightButton:
            self.set_measure_mode(False)
            self._skip_context_menu = True  # this right click only ends measuring
            event.accept()
            return
        dead_pixel_keys = (
            Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier
        )
        if (
            event.button() == Qt.MouseButton.LeftButton
            and event.modifiers() & dead_pixel_keys == dead_pixel_keys
        ):
            point = self.mapToScene(event.position().toPoint())
            self.pixel_ctrl_clicked.emit(int(point.x()), int(point.y()))
            event.accept()
            return
        if self._zoom_enabled and event.button() == Qt.MouseButton.LeftButton:
            item = self.itemAt(event.position().toPoint())
            if item is None or item is self.img_item or getattr(item, "locked", False):
                self._pan_origin = event.position()
                self.viewport().setCursor(Qt.CursorShape.ClosedHandCursor)
                event.accept()
                return
        super().mousePressEvent(event)

    def contextMenuEvent(self, event: QContextMenuEvent) -> None:
        skip, self._skip_context_menu = self._skip_context_menu, False
        if not skip and not self._measure_mode:
            self.context_menu_requested.emit(event.globalPos())
        event.accept()

    # --- distance measuring ---

    @property
    def measure_mode(self) -> bool:
        return self._measure_mode

    def set_measure_mode(self, enabled: bool):
        """Click two points to measure their distance; off clears the measurement."""
        if enabled == self._measure_mode:
            return
        self._measure_mode = enabled
        self._measure_points = []
        self._measure_hover = None
        self.setMouseTracking(enabled)
        self.viewport().setMouseTracking(enabled)
        if enabled:
            self.viewport().setCursor(Qt.CursorShape.CrossCursor)
        else:
            self.viewport().unsetCursor()
        self.viewport().update()
        self.measure_mode_changed.emit(enabled)

    def measurement(self) -> tuple[float, float] | None:
        """(dx, dy) in image pixels of the last two clicked points."""
        if len(self._measure_points) != 2:
            return None
        start, end = self._measure_points
        return end.x() - start.x(), end.y() - start.y()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if self._measure_mode and event.key() == Qt.Key.Key_Escape:
            self.set_measure_mode(False)
            event.accept()
            return
        super().keyPressEvent(event)

    def set_pixel_size(self, pixel_size_um: float | None):
        """Pixel pitch for distances in µm (independent of the ruler being shown)."""
        self._pixel_size_um = pixel_size_um or None
        self.viewport().update()

    def set_edge_numbers(self, enabled: bool):
        """Coordinates (µm/mm with a pixel size, else pixels) along the image edges."""
        self._edge_numbers = enabled
        self.viewport().update()

    def _clamped(self, point: QPointF) -> QPointF:
        rect = self.img_item.sceneBoundingRect()
        return QPointF(
            min(max(point.x(), rect.left()), rect.right()),
            min(max(point.y(), rect.top()), rect.bottom()),
        )

    def _add_measure_point(self, point: QPointF):
        if len(self._measure_points) == 2:
            self._measure_points = []
        self._measure_points.append(self._clamped(point))
        self._measure_hover = None
        self.viewport().update()
        distance = self.measurement()
        if distance is not None:
            self.distance_measured.emit(*distance)

    def set_ruler(self, shown: bool, pixel_size_um: float | None = None):
        """Show a scale bar in µm, or in image pixels while the pixel size is unset."""
        self._ruler_shown = shown
        self._ruler_pixel_size_um = pixel_size_um
        self.viewport().update()

    def get_saved_state(self) -> str:
        """Save the ROI, the marker positions and the circle's size."""
        fields = [",".join(f"{v:.1f}" for v in self.get_roi_rect())]
        for marker in self.markers:
            x, y, positioned = self._marker_state(marker)
            fields.append(f"{x:.1f},{y:.1f},{positioned}")
        if self.circle_marker.user_diameter is not None:
            fields[-1] += f",{self.circle_marker.user_diameter:.1f}"
        return ";".join(fields)

    def restore_saved_state(self, text: object) -> None:
        roi_text, *marker_fields = str(text).split(";")
        try:
            self.set_roi_rect(tuple(float(v) for v in roi_text.split(",")))
        except ValueError:
            pass
        for marker, field in zip(self.markers, marker_fields):
            self._restore_marker_state(marker, field.split(","))

    def get_zoom_state(self) -> str:
        """The shown center and the scale as x,y,scale; "full" for the whole image.

        Empty while zooming is off.
        """
        if not self._zoom_enabled:
            return ""
        self._finish_glide()
        if self.transform().m11() <= self._fit_scale() * 1.001:
            return "full"
        center = self.visible_image_rect().center()
        return f"{center.x():.2f},{center.y():.2f},{self.transform().m11():.6g}"

    def restore_zoom_state(self, text: str) -> None:
        """Show the part of the image from ``get_zoom_state`` (only while zoomable)."""
        if not self._zoom_enabled or not text:
            return
        if text == "full":
            self.reset_zoom()
            return
        try:
            x, y, scale = (float(v) for v in text.split(","))
        except ValueError:
            return
        if not (math.isfinite(x) and math.isfinite(y) and 0 < scale < math.inf):
            return
        self._finish_glide()
        self._follow_view_size = False
        self.setTransform(QTransform.fromScale(scale, scale))
        self._clamp_zoom()
        self.centerOn(x, y)

    @staticmethod
    def _marker_state(marker: XMarkerItem) -> tuple[float, float, int]:
        center = marker.center_to_save()
        return center.x(), center.y(), int(marker.has_user_position())

    @staticmethod
    def _restore_marker_state(
        marker: XMarkerItem, state: Iterable[str | float]
    ) -> None:
        try:
            x, y, positioned, *diameter = (float(v) for v in state)
            if isinstance(marker, CircleMarkerItem):
                marker.set_diameter(diameter[0] if diameter else None)
            marker.restore_state(x, y, user_positioned=bool(round(positioned)))
        except (TypeError, ValueError):
            pass

    def drawForeground(self, painter: QPainter, rect: QRectF | QRect) -> None:
        super().drawForeground(painter, rect)
        self._draw_ruler(painter)
        scale = self.transform().m11()
        if scale != self._marker_view_scale:
            self._marker_view_scale = scale
            # not while painting the scene: resize the markers right after
            QTimer.singleShot(0, self._sync_marker_view_scale)
        # zoomed in 2×, 4×, ...: halve the grid cells each time
        zoom = scale / max(self._fit_scale(), 1e-9)
        draw_image_grid(
            painter,
            self.img_item.sceneBoundingRect(),
            self._grid_line_count,
            QRectF(rect),
            subdivisions=2 ** max(0, math.floor(math.log2(max(zoom, 1.0)) + 1e-9)),
        )
        if self._edge_numbers:
            self._draw_edge_numbers(painter)
        if self._measure_points:
            self._draw_measurement(painter)
        if self._highlighted_pixels:
            self._draw_highlighted_pixels(painter)
        if self.circle_marker.is_resizing:
            self._draw_circle_diameter(painter)
        if self.zoomed_in:
            self._draw_zoom_badge(painter)
        if self._flash_opacity > 0:
            self._draw_flash(painter)

    def scrollContentsBy(self, dx: int, dy: int) -> None:
        super().scrollContentsBy(dx, dy)
        self.viewport().update()  # what is drawn at a fixed place must not move along

    def set_highlighted_pixels(self, pixels: list[tuple[int, int]]) -> None:
        """Circle these (x, y) image pixels, e.g. dead pixel candidates; [] = none."""
        self._highlighted_pixels = list(pixels)
        self.viewport().update()

    def current_roi(self) -> QRectF:
        return self.roi.roi_rect_in_image()

    def resizeEvent(self, event: QResizeEvent) -> None:
        self._finish_glide()
        super().resizeEvent(event)
        if self.sceneRect().isValid():
            old = event.oldSize()
            if not old.isEmpty() and (
                self.transform().m11() <= self._fit_scale(old) * 1.001
            ):
                self._follow_view_size = True  # until the view is fitted
            self._queue_fit_in_view()

    def get_roi_rect(self) -> tuple[float, float, float, float]:
        r = self.roi.rect()
        p = self.roi.pos()
        return (p.x(), p.y(), r.width(), r.height())

    def set_roi_rect(self, rect_tuple: Sequence[float] | None) -> None:
        if not rect_tuple or len(rect_tuple) != 4:
            return
        x, y, w, h = rect_tuple
        self.roi.set_roi_geometry(x, y, w, h)

    def _draw_edge_numbers(self, painter: QPainter) -> None:
        """Coordinates along the bottom and left edges of the visible image."""
        img_rect = self.img_item.sceneBoundingRect()
        on_screen = self.viewportTransform().mapRect(img_rect)
        visible = on_screen.intersected(QRectF(self.viewport().rect()))
        if visible.isEmpty():
            return
        shown = self.viewportTransform().inverted()[0].mapRect(visible)
        painter.save()
        painter.resetTransform()
        draw_edge_numbers(
            painter, visible, shown, self._pixel_size_um, img_rect.height()
        )
        painter.restore()

    def _draw_highlighted_pixels(self, painter: QPainter) -> None:
        """Circles that stay visible however far the image is zoomed out."""
        to_screen = self.viewportTransform()
        pixel = to_screen.mapRect(QRectF(0, 0, 1, 1)).width()
        radius = max(6.0, pixel)
        painter.save()
        painter.resetTransform()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        shown = self._highlighted_pixels[:_MAX_HIGHLIGHTED_PIXELS]
        centers = [
            to_screen.map(QPointF(x + 0.5, y + 0.5))  # scene = image pixels
            for x, y in shown
        ]
        for color, width in ((QColor(0, 0, 0, 210), 4), (QColor("#ff3b30"), 2)):
            painter.setPen(QPen(color, width))
            for center in centers:
                painter.drawEllipse(center, radius, radius)
        painter.restore()

    def _draw_measurement(self, painter: QPainter) -> None:
        """Line between the measured points with its length, Δx and Δy."""
        points = list(self._measure_points)
        if len(points) == 1 and self._measure_hover is not None:
            points.append(self._measure_hover)
        to_screen = self.viewportTransform()
        screen = [to_screen.map(point) for point in points]
        painter.save()
        painter.resetTransform()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        for color, width in ((QColor(0, 0, 0, 210), 4), (QColor("#ffe14d"), 2)):
            painter.setPen(QPen(color, width))
            if len(screen) == 2:
                painter.drawLine(screen[0], screen[1])
            for point in screen:
                painter.drawEllipse(point, 4, 4)
        if len(points) == 2:
            dx, dy = points[1].x() - points[0].x(), points[1].y() - points[0].y()
            text = distance_text(dx, dy, self._pixel_size_um)
            font = QFont(painter.font())
            font.setBold(True)
            painter.setFont(font)
            middle = (screen[0] + screen[1]) / 2 + QPointF(8, -8)
            for color, offset in ((QColor(0, 0, 0, 220), 1), (QColor("#ffe14d"), 0)):
                painter.setPen(color)
                painter.drawText(middle + QPointF(offset, offset), text)
        painter.restore()

    def _draw_circle_diameter(self, painter: QPainter) -> None:
        """The circle's diameter above it, or inside where the view ends."""
        circle = self.circle_marker
        diameter = 2 * circle.half_size_in_image()
        text = f"⌀ {diameter:.1f} px"
        if self._pixel_size_um:
            text = (
                f"⌀ {length_text(diameter * self._pixel_size_um)} ({diameter:.1f} px)"
            )
        center = circle.center_in_image()
        top = self.viewportTransform().map(center - QPointF(0, diameter / 2))
        painter.save()
        painter.resetTransform()
        font = QFont(painter.font())
        font.setBold(True)
        painter.setFont(font)
        metrics = QFontMetrics(font)
        width = metrics.horizontalAdvance(text)
        left = min(max(top.x() - width / 2, 4), self.viewport().width() - width - 4)
        baseline = top.y() - metrics.descent() - 4
        if baseline < metrics.ascent() + 4:
            baseline = max(top.y(), 0) + metrics.ascent() + 6
        for color, offset in ((QColor(0, 0, 0, 220), 1), (QColor("#ffe14d"), 0)):
            painter.setPen(color)
            painter.drawText(QPointF(left + offset, baseline + offset), text)
        painter.restore()

    def _draw_zoom_badge(self, painter: QPainter) -> None:
        """Say in the top right corner that only a part of the image is shown."""
        painter.save()
        painter.resetTransform()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        font = QFont(painter.font())
        font.setBold(True)
        painter.setFont(font)
        text = "Zoomed"
        size = QFontMetrics(font).size(0, text)
        badge = QRectF(0, 0, size.width() + 16, size.height() + 8)
        badge.moveTopRight(QPointF(self.viewport().width() - 8, 8))
        field = self._contrast_color(badge)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(field)
        painter.drawRoundedRect(badge, 4, 4)
        painter.setPen(QColor("black" if qGray(field.rgb()) > 127 else "white"))
        painter.drawText(badge, Qt.AlignmentFlag.AlignCenter, text)
        painter.restore()

    def _contrast_color(self, area: QRectF) -> QColor:
        """Inverted mean color of the image below ``area`` (viewport pixels)."""
        pixmap = self.img_item.pixmap()
        shown = self.viewportTransform().inverted()[0].mapRect(area)
        shown = shown.intersected(self.img_item.sceneBoundingRect())
        if shown.isEmpty():  # beside the image
            return self.palette().color(QPalette.ColorRole.WindowText)
        ratio = pixmap.devicePixelRatio()
        pixels = QRectF(shown.topLeft() * ratio, shown.size() * ratio).toAlignedRect()
        mean = (
            pixmap.copy(pixels.intersected(pixmap.rect()))
            .toImage()
            .scaled(
                1,
                1,
                Qt.AspectRatioMode.IgnoreAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            .pixelColor(0, 0)
        )
        inverted = QColor(255 - mean.red(), 255 - mean.green(), 255 - mean.blue())
        gray = qGray(mean.rgb())
        if abs(qGray(inverted.rgb()) - gray) < 80:  # medium colors invert to themselves
            return QColor("black" if gray > 127 else "white")
        return inverted

    def _draw_ruler(self, painter: QPainter) -> None:
        """Scale bar in the bottom left corner, drawn in screen pixels (stays sharp)."""
        img_rect = self.img_item.sceneBoundingRect()
        if not self._ruler_shown or img_rect.isEmpty():
            return
        size_per_px = self._ruler_pixel_size_um or 1.0
        unit = "µm" if self._ruler_pixel_size_um else "px"
        image_on_screen = self.viewportTransform().mapRect(img_rect)
        # zoomed in, the image is larger than the view: keep the bar on screen
        screen_rect = image_on_screen.intersected(QRectF(self.viewport().rect()))
        if screen_rect.isEmpty():
            return
        painter.save()
        painter.resetTransform()
        draw_image_ruler(
            painter,
            screen_rect,
            size_per_px * img_rect.width() / image_on_screen.width(),
            unit,
            self._ruler_pixel_size_um,
        )
        painter.restore()


# --- Private helpers ---

_FIT_IN_VIEW_DELAY_MS = 16  # fit the image to a resized view this much later
_MAX_HIGHLIGHTED_PIXELS = 5000  # more circles would only slow down drawing


def _is_touchpad_scroll(event: QWheelEvent) -> bool:
    """Two-finger touchpad scrolling (moves the image) rather than a wheel notch.

    Ctrl+wheel is always a zoom: Windows sends touchpad pinches that way.
    """
    if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
        return False
    device = event.pointingDevice()
    if device is not None and device.type() == device.DeviceType.TouchPad:
        return True
    delta = event.angleDelta()
    # touchpads report pixels or fractions of a 120-unit notch, and sideways movement
    return not event.pixelDelta().isNull() or delta.x() != 0 or delta.y() % 120 != 0
