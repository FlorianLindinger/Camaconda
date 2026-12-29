"""The main image view: image with ROI rectangle, markers, grid, ruler and optional zoom."""

import math
from collections.abc import Iterable, Sequence
from enum import IntEnum
from typing import NamedTuple

import numpy as np
from PySide6.QtCore import (
    QEasingCurve,
    QEvent,
    QLineF,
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
    QBrush,
    QColor,
    QContextMenuEvent,
    QCursor,
    QFont,
    QFontMetrics,
    QKeyEvent,
    QMouseEvent,
    QNativeGestureEvent,
    QPainter,
    QPainterPath,
    QPalette,
    QPen,
    QPixmap,
    QResizeEvent,
    QTransform,
    QWheelEvent,
    qGray,
)
from PySide6.QtWidgets import (
    QGraphicsItem,
    QGraphicsPixmapItem,
    QGraphicsRectItem,
    QGraphicsScene,
    QGraphicsSceneHoverEvent,
    QGraphicsSceneMouseEvent,
    QGraphicsView,
    QStyleOptionGraphicsItem,
    QWidget,
)
from src import config
from src.analysis.processing import parse_color_to_rgb
from src.gui.animations import animations_enabled

THEME_REFRESH_EVENT_TYPES = {
    event_type
    for event_type in (
        getattr(QEvent.Type, "ThemeChange", None),
        getattr(QEvent.Type, "ApplicationPaletteChange", None),
        getattr(QEvent.Type, "PaletteChange", None),
    )
    if event_type is not None
}


def qcolor(color_value: str) -> QColor:
    """CSS color name or "#rrggbb" -> QColor."""
    return QColor(*parse_color_to_rgb(color_value))


class _DragMode(IntEnum):
    NONE = 0
    MOVE = 1
    L = 2
    R = 3
    T = 4
    B = 5
    TL = 6
    TR = 7
    BL = 8
    BR = 9


class ROIRect(QGraphicsRectItem):
    def __init__(self, img_rect: QRectF, width: float = 120, height: float = 120):
        super().__init__(0, 0, width, height)
        self.setPen(self._build_pen(_ROI_COLORS[0]))
        self.setBrush(QBrush(Qt.BrushStyle.NoBrush))
        self.setAcceptHoverEvents(True)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsFocusable, True)
        self.img_rect = img_rect
        self._mode = _DragMode.NONE
        self._press_pos = QPointF()
        self._press_rect = QRectF()
        self._anchor = QPointF()  # fixed corner during resize
        self._edge_grab_margin = max(1.0, float(config.ROI_EDGE_GRAB_MARGIN_PX))
        self._corner_grab_margin = max(
            self._edge_grab_margin, float(config.ROI_CORNER_GRAB_MARGIN_PX)
        )

    def is_interacting(self) -> bool:
        return self._mode != _DragMode.NONE

    @staticmethod
    def _build_pen(color: QColor, *, dashed: bool = False) -> QPen:
        pen = QPen(color)
        pen.setWidth(max(1, round(float(config.ROI_RECT_THICKNESS))))
        pen.setCosmetic(True)
        pen.setJoinStyle(Qt.PenJoinStyle.MiterJoin)
        if dashed:
            dash_period = max(1.0, float(config.ROI_RECT_DASH_PERIOD))
            dash_on = max(0.0, min(float(config.ROI_RECT_DASH_PERIOD / 2), dash_period))
            if dash_on <= 0.0:
                pen.setStyle(Qt.PenStyle.NoPen)
                return pen
            if dash_on >= dash_period:
                pen.setStyle(Qt.PenStyle.SolidLine)
                return pen
            dash_unit = max(1.0, pen.widthF())
            pen.setStyle(Qt.PenStyle.CustomDashLine)
            pen.setDashPattern(
                [dash_on / dash_unit, (dash_period - dash_on) / dash_unit]
            )
        return pen

    def paint(
        self,
        painter: QPainter,
        option: QStyleOptionGraphicsItem,
        widget: QWidget | None = None,
    ) -> None:
        del option, widget
        painter.save()
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(self._build_pen(_ROI_COLORS[0]))
        painter.drawRect(self.rect())
        dash_pen = self._build_pen(_ROI_COLORS[1], dashed=True)
        if dash_pen.style() != Qt.PenStyle.NoPen:
            painter.setPen(dash_pen)
            painter.drawRect(self.rect())
        painter.restore()

    def set_roi_geometry(self, x: float, y: float, w: float, h: float) -> None:
        self.setRect(0, 0, w, h)
        self.setPos(x, y)

    def _rect_global(self):
        return QRectF(self.pos(), self.rect().size())

    def _hit(self, p: QPointF) -> _DragMode:
        r = self.rect()
        x, y = p.x(), p.y()
        w, h = r.width(), r.height()
        edge_x = min(self._edge_grab_margin, max(0.0, w * 0.5))
        edge_y = min(self._edge_grab_margin, max(0.0, h * 0.5))
        corner_x = min(self._corner_grab_margin, max(0.0, w * 0.5))
        corner_y = min(self._corner_grab_margin, max(0.0, h * 0.5))

        L = 0 <= x <= edge_x
        R = w - edge_x <= x <= w
        T = 0 <= y <= edge_y
        B = h - edge_y <= y <= h

        TL = 0 <= x <= corner_x and 0 <= y <= corner_y
        TR = w - corner_x <= x <= w and 0 <= y <= corner_y
        BL = 0 <= x <= corner_x and h - corner_y <= y <= h
        BR = w - corner_x <= x <= w and h - corner_y <= y <= h

        if TL:
            return _DragMode.TL
        if TR:
            return _DragMode.TR
        if BL:
            return _DragMode.BL
        if BR:
            return _DragMode.BR
        if L:
            return _DragMode.L
        if R:
            return _DragMode.R
        if T:
            return _DragMode.T
        if B:
            return _DragMode.B
        return _DragMode.MOVE

    def _set_cursor(self, m: _DragMode) -> None:
        c = Qt.CursorShape.ArrowCursor
        if m in (_DragMode.L, _DragMode.R):
            c = Qt.CursorShape.SizeHorCursor
        elif m in (_DragMode.T, _DragMode.B):
            c = Qt.CursorShape.SizeVerCursor
        elif m in (_DragMode.TL, _DragMode.BR):
            c = Qt.CursorShape.SizeFDiagCursor
        elif m in (_DragMode.TR, _DragMode.BL):
            c = Qt.CursorShape.SizeBDiagCursor
        elif m == _DragMode.MOVE:
            c = Qt.CursorShape.SizeAllCursor
        self.setCursor(QCursor(c))

    def hoverMoveEvent(self, ev: QGraphicsSceneHoverEvent) -> None:
        self._set_cursor(self._hit(ev.pos()))
        super().hoverMoveEvent(ev)

    def mousePressEvent(self, ev: QGraphicsSceneMouseEvent) -> None:
        if ev.button() != Qt.MouseButton.LeftButton:
            return super().mousePressEvent(ev)
        self.setFocus(Qt.FocusReason.MouseFocusReason)
        self._mode = self._hit(ev.pos())
        self._press_pos = ev.scenePos()
        self._press_rect = self._rect_global()
        # No anchor logic needed here anymore, we'll use QRectF methods
        ev.accept()
        return None

    def mouseMoveEvent(self, ev: QGraphicsSceneMouseEvent) -> None:
        if self._mode == _DragMode.NONE:
            return super().mouseMoveEvent(ev)

        r0 = self._press_rect
        pos = ev.scenePos()

        # clamp mouse to image rect
        px = min(max(self.img_rect.left(), pos.x()), self.img_rect.right())
        py = min(max(self.img_rect.top(), pos.y()), self.img_rect.bottom())
        p = QPointF(px, py)

        if self._mode == _DragMode.MOVE:
            # translate and clamp
            tl = r0.topLeft() + (p - self._press_pos)
            w, h = r0.width(), r0.height()
            tl.setX(min(max(self.img_rect.left(), tl.x()), self.img_rect.right() - w))
            tl.setY(min(max(self.img_rect.top(), tl.y()), self.img_rect.bottom() - h))
            self.setPos(tl)
        else:
            # Resizing logic
            new_r = QRectF(r0)
            if self._mode in (_DragMode.L, _DragMode.TL, _DragMode.BL):
                new_r.setLeft(p.x())
            if self._mode in (_DragMode.R, _DragMode.TR, _DragMode.BR):
                new_r.setRight(p.x())
            if self._mode in (_DragMode.T, _DragMode.TL, _DragMode.TR):
                new_r.setTop(p.y())
            if self._mode in (_DragMode.B, _DragMode.BL, _DragMode.BR):
                new_r.setBottom(p.y())

            # Constrain to min size and image bounds
            min_size = 8.0
            # Ensure width/height don't flip and respect minimum size
            # If we're dragging the left side, don't let it pass Right-min_size
            left, right = (
                (_DragMode.L, _DragMode.TL, _DragMode.BL),
                (
                    _DragMode.R,
                    _DragMode.TR,
                    _DragMode.BR,
                ),
            )
            top, bottom = (
                (_DragMode.T, _DragMode.TL, _DragMode.TR),
                (
                    _DragMode.B,
                    _DragMode.BL,
                    _DragMode.BR,
                ),
            )
            if self._mode in left and new_r.left() > r0.right() - min_size:
                new_r.setLeft(r0.right() - min_size)
            if self._mode in right and new_r.right() < r0.left() + min_size:
                new_r.setRight(r0.left() + min_size)
            if self._mode in top and new_r.top() > r0.bottom() - min_size:
                new_r.setTop(r0.bottom() - min_size)
            if self._mode in bottom and new_r.bottom() < r0.top() + min_size:
                new_r.setBottom(r0.top() + min_size)

            self.setPos(new_r.topLeft())
            self.setRect(0, 0, new_r.width(), new_r.height())

        ev.accept()
        return None

    def mouseReleaseEvent(self, ev: QGraphicsSceneMouseEvent) -> None:
        self._mode = _DragMode.NONE
        super().mouseReleaseEvent(ev)

    def _move_by(self, dx: float, dy: float) -> None:
        r = self._rect_global()
        tl = r.topLeft()
        tl.setX(tl.x() + float(dx))
        tl.setY(tl.y() + float(dy))
        max_x = self.img_rect.right() - r.width()
        max_y = self.img_rect.bottom() - r.height()
        tl.setX(min(max(self.img_rect.left(), tl.x()), max_x))
        tl.setY(min(max(self.img_rect.top(), tl.y()), max_y))
        self.setPos(tl)

    def keyPressEvent(self, ev: QKeyEvent) -> None:
        step = 30 if (ev.modifiers() & Qt.KeyboardModifier.ShiftModifier) else 3
        k = ev.key()
        if k == Qt.Key.Key_Left:
            self._move_by(-step, 0)
            ev.accept()
            return
        if k == Qt.Key.Key_Right:
            self._move_by(step, 0)
            ev.accept()
            return
        if k == Qt.Key.Key_Up:
            self._move_by(0, -step)
            ev.accept()
            return
        if k == Qt.Key.Key_Down:
            self._move_by(0, step)
            ev.accept()
            return
        super().keyPressEvent(ev)

    def roi_rect_in_image(self) -> QRectF:
        return QRectF(self.pos(), self.rect().size())


class XMarkerItem(QGraphicsRectItem):
    def __init__(self, img_rect: QRectF, size: float = config.X_MARKER_SIZE_PX):
        super().__init__(-1.0, -1.0, 2.0, 2.0)
        self.setBrush(QBrush(Qt.BrushStyle.NoBrush))
        self.setAcceptHoverEvents(True)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsFocusable, True)
        self.img_rect = img_rect
        self._size = max(4.0, float(size))
        # size in image pixels that keeps the marker readable when zoomed out
        self._min_size = 0.0
        self._dragging = False
        self._press_pos = QPointF()
        self._press_center = QPointF()
        self._user_positioned = False
        # where it belongs: kept while a smaller image (no camera yet) limits it
        self._wanted_center = img_rect.center()
        self.locked = False
        self.setCursor(QCursor(Qt.CursorShape.SizeAllCursor))
        self.update_size_for_image(img_rect)

    def is_interacting(self) -> bool:
        return self._dragging

    def set_locked(self, locked: bool):
        """Locked: mouse and arrow keys can't move it (snapping to the peak still can)."""
        self.locked = locked
        self._dragging = False
        self.setAcceptedMouseButtons(
            Qt.MouseButton.NoButton if self.locked else Qt.MouseButton.AllButtons
        )
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsFocusable, not self.locked)
        if self.locked:
            self.unsetCursor()
            self.clearFocus()
        else:
            self.setCursor(QCursor(Qt.CursorShape.SizeAllCursor))

    def has_user_position(self) -> bool:
        return self._user_positioned

    def set_view_scale(self, screen_px_per_image_px: float) -> None:
        """Zoomed out: keep ``config.MARKER_MIN_SCREEN_SCALE`` × the size on screen."""
        if screen_px_per_image_px <= 0:
            return
        minimum = self._size * config.MARKER_MIN_SCREEN_SCALE / screen_px_per_image_px
        if not math.isclose(minimum, self._min_size, rel_tol=1e-3):
            self._min_size = minimum
            self.update_size_for_image()

    @staticmethod
    def _build_pen() -> QPen:
        pen = QPen(QColor("white"))
        pen.setWidthF(max(1.0, float(config.X_MARKER_THICKNESS)))
        pen.setCosmetic(True)  # screen pixels: as sharp at every zoom
        pen.setJoinStyle(Qt.PenJoinStyle.MiterJoin)
        return pen

    def paint(
        self,
        painter: QPainter,
        option: QStyleOptionGraphicsItem,
        widget: QWidget | None = None,
    ) -> None:
        del option, widget
        rect = self.rect()
        tl = rect.topLeft()
        tr = rect.topRight()
        bl = rect.bottomLeft()
        br = rect.bottomRight()
        painter.save()
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Difference)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(self._build_pen())
        painter.drawLine(tl, br)
        painter.drawLine(bl, tr)
        painter.restore()

    def hoverMoveEvent(self, ev: QGraphicsSceneHoverEvent) -> None:
        self.setCursor(QCursor(Qt.CursorShape.SizeAllCursor))
        super().hoverMoveEvent(ev)

    def _clamped_center(self, center: QPointF) -> QPointF:
        half_w = max(0.0, self.rect().width() * 0.5)
        half_h = max(0.0, self.rect().height() * 0.5)
        min_x = float(self.img_rect.left()) + half_w
        max_x = float(self.img_rect.right()) - half_w
        min_y = float(self.img_rect.top()) + half_h
        max_y = float(self.img_rect.bottom()) - half_h
        if max_x < min_x:
            mid_x = 0.5 * (float(self.img_rect.left()) + float(self.img_rect.right()))
            min_x = mid_x
            max_x = mid_x
        if max_y < min_y:
            mid_y = 0.5 * (float(self.img_rect.top()) + float(self.img_rect.bottom()))
            min_y = mid_y
            max_y = mid_y
        return QPointF(
            min(max(float(center.x()), min_x), max_x),
            min(max(float(center.y()), min_y), max_y),
        )

    def update_size_for_image(self, img_rect: QRectF | None = None) -> None:
        if img_rect is not None:
            self.img_rect = img_rect
        size = max(self._size, self._min_size)
        half_size = max(4.0, size * 0.5)
        self.setRect(-half_size, -half_size, half_size * 2.0, half_size * 2.0)
        self.setPos(self._clamped_center(self._wanted_center))

    def base_half_size(self) -> float:
        """Half the configured size in image pixels, without the zoom-out minimum."""
        return max(4.0, self._size * 0.5)

    def half_size_in_image(self) -> float:
        return max(0.0, self.rect().width() * 0.5)

    def set_center(self, x: float, y: float, *, user_positioned: bool = False) -> None:
        center = self._clamped_center(QPointF(float(x), float(y)))
        self.setPos(center)
        self._wanted_center = center
        if user_positioned:
            self._user_positioned = True

    def clamp_to_image(self):
        self.set_center(
            self.pos().x(), self.pos().y(), user_positioned=self._user_positioned
        )

    def cancel_interaction(self):
        self._dragging = False
        self.update()

    def center_in_image(self) -> QPointF:
        return QPointF(self.pos())

    def center_to_save(self) -> QPointF:
        """The center, also when the present image is too small for it."""
        return QPointF(self._wanted_center)

    def restore_state(
        self, x: float, y: float, *, user_positioned: bool = False
    ) -> None:
        self._user_positioned = user_positioned
        self.set_center(x, y, user_positioned=user_positioned)
        self._wanted_center = QPointF(float(x), float(y))

    def mousePressEvent(self, ev: QGraphicsSceneMouseEvent) -> None:
        if ev.button() != Qt.MouseButton.LeftButton or self.locked:
            return super().mousePressEvent(ev)
        self.setFocus(Qt.FocusReason.MouseFocusReason)
        self._dragging = True
        self.update()  # a circle shows its center meanwhile
        self._press_pos = ev.scenePos()
        self._press_center = self.center_in_image()
        ev.accept()
        return None

    def mouseMoveEvent(self, ev: QGraphicsSceneMouseEvent) -> None:
        if not self._dragging:
            return super().mouseMoveEvent(ev)
        center = self._press_center + (ev.scenePos() - self._press_pos)
        self.set_center(center.x(), center.y(), user_positioned=True)
        ev.accept()
        return None

    def mouseReleaseEvent(self, ev: QGraphicsSceneMouseEvent) -> None:
        self._dragging = False
        self.update()
        super().mouseReleaseEvent(ev)

    def _move_by(self, dx: float, dy: float) -> None:
        center = self.center_in_image()
        self.set_center(
            center.x() + float(dx), center.y() + float(dy), user_positioned=True
        )

    def keyPressEvent(self, ev: QKeyEvent) -> None:
        if self.locked:
            super().keyPressEvent(ev)
            return
        step = 10 if ev.modifiers() & Qt.KeyboardModifier.ShiftModifier else 1
        k = ev.key()
        if k == Qt.Key.Key_Left:
            self._move_by(-step, 0)
            ev.accept()
            return
        if k == Qt.Key.Key_Right:
            self._move_by(step, 0)
            ev.accept()
            return
        if k == Qt.Key.Key_Up:
            self._move_by(0, -step)
            ev.accept()
            return
        if k == Qt.Key.Key_Down:
            self._move_by(0, step)
            ev.accept()
            return
        super().keyPressEvent(ev)


class CircleMarkerItem(XMarkerItem):
    """Circle to move by its inside and to resize, around its center, by its edge."""

    EDGE_GRAB_SCREEN_PX = 6.0  # how close to the edge a press resizes
    CENTER_CROSS_SCREEN_PX = 8.0  # arm length of the cross shown while dragging

    def __init__(self, img_rect: QRectF, size: float) -> None:
        self._view_scale = 1.0  # screen pixels per image pixel
        self._resizing = False
        self._grab_offset = 0.0  # pressed this far outside the edge [image px]
        self._user_sized = False
        super().__init__(img_rect, size)

    @property
    def user_diameter(self) -> float | None:
        """Diameter [image px] set by the user, None for the default size."""
        return self._size if self._user_sized else None

    def set_diameter(self, diameter: float | None) -> None:
        """Set the size [image px], then kept at every zoom; None: the default size."""
        self._user_sized = diameter is not None
        if diameter is None:
            self._size = float(config.CIRCLE_MARKER_DIAMETER_PX)
            self.set_view_scale(self._view_scale)
            self.update_size_for_image()
            return
        self._size = max(8.0, float(diameter))
        self._min_size = 0.0
        self.update_size_for_image()

    def set_view_scale(self, screen_px_per_image_px: float) -> None:
        if screen_px_per_image_px > 0:
            self.prepareGeometryChange()  # the grab area follows the zoom
            self._view_scale = screen_px_per_image_px
        if not self._user_sized:
            super().set_view_scale(screen_px_per_image_px)

    def is_on_edge(self, position: QPointF) -> bool:
        """Whether ``position`` (relative to the center) resizes instead of moving."""
        radius, grab = self.half_size_in_image(), self._edge_grab()
        # the middle of a small circle always moves it
        inner = radius - min(grab, radius / 3)
        return inner <= math.hypot(position.x(), position.y()) <= radius + grab

    def boundingRect(self) -> QRectF:
        margin = max(3.0, self._edge_grab())
        return self.rect().adjusted(-margin, -margin, margin, margin)

    def shape(self) -> QPainterPath:
        grab = self._edge_grab()
        path = QPainterPath()
        path.addEllipse(self.rect().adjusted(-grab, -grab, grab, grab))
        return path

    def paint(
        self,
        painter: QPainter,
        option: QStyleOptionGraphicsItem,
        widget: QWidget | None = None,
    ) -> None:
        painter.save()
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Difference)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(self._build_pen())
        painter.drawEllipse(self.rect())
        if self._dragging:
            arm = min(
                self.CENTER_CROSS_SCREEN_PX / self._view_scale,
                self.half_size_in_image() / 2,
            )
            painter.drawLine(QPointF(-arm, 0), QPointF(arm, 0))
            # two parts: where lines cross, the difference mode would undo itself
            gap = 1 / self._view_scale
            painter.drawLine(QPointF(0, -arm), QPointF(0, -gap))
            painter.drawLine(QPointF(0, gap), QPointF(0, arm))
        painter.restore()

    def hoverMoveEvent(self, ev: QGraphicsSceneHoverEvent) -> None:
        super().hoverMoveEvent(ev)
        if self.is_on_edge(ev.pos()):
            self.setCursor(QCursor(_radial_cursor(ev.pos())))

    def mousePressEvent(self, ev: QGraphicsSceneMouseEvent) -> None:
        super().mousePressEvent(ev)
        self._resizing = self._dragging and self.is_on_edge(ev.pos())
        distance = math.hypot(ev.pos().x(), ev.pos().y())
        self._grab_offset = distance - self.half_size_in_image()

    def mouseMoveEvent(self, ev: QGraphicsSceneMouseEvent) -> None:
        if not self._dragging or not self._resizing:
            super().mouseMoveEvent(ev)
            return
        center = self.center_in_image()
        away = ev.scenePos() - center
        image = self.img_rect
        # the circle stays in the image without moving its center
        room = min(
            center.x() - image.left(), image.right() - center.x(),
            center.y() - image.top(), image.bottom() - center.y(),
        )  # fmt: skip
        radius = math.hypot(away.x(), away.y()) - self._grab_offset
        self._user_positioned = True
        self.set_diameter(2 * min(radius, room))
        self._redraw_label()
        ev.accept()

    def mouseReleaseEvent(self, ev: QGraphicsSceneMouseEvent) -> None:
        super().mouseReleaseEvent(ev)
        self._redraw_label()

    @property
    def is_resizing(self) -> bool:
        return self._dragging and self._resizing

    def _redraw_label(self) -> None:
        if (scene := self.scene()) is not None:
            scene.update()  # the view draws the diameter outside the circle

    def _edge_grab(self) -> float:
        return self.EDGE_GRAB_SCREEN_PX / self._view_scale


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
                f"⌀ {_length_text(diameter * self._pixel_size_um)} ({diameter:.1f} px)"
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


def draw_image_ruler(
    painter: QPainter,
    rect: QRectF,
    um_per_screen_px: float,
    unit: str = "µm",
    pixel_size_um: float | None = None,
):
    """Draw a scale bar whose marked tick centers delimit the labeled length.

    ``unit``: "µm" (shown as mm from 1000 µm), or e.g. "px" with image pixels per
    screen pixel in ``um_per_screen_px``. ``pixel_size_um`` adds the length in camera
    pixels to a µm label.
    """
    if rect.isEmpty() or not um_per_screen_px:
        return
    length_um = _nice_length(
        config.RULER_TARGET_FRACTION * rect.width() * um_per_screen_px
    )
    start = QPointF(
        rect.left() + 0.04 * rect.width(), rect.bottom() - max(9, 0.05 * rect.height())
    )
    end = start + QPointF(length_um / um_per_screen_px, 0)
    if unit != "µm":
        label = f"{length_um:g} {unit}"
    elif length_um >= 1000:
        label = f"{length_um / 1000:g} mm"
    else:
        label = f"{length_um:g} µm"
    if unit == "µm" and pixel_size_um:
        label += f" = {length_um / pixel_size_um:.3g} px"
    painter.save()
    for color, width in ((QColor(0, 0, 0, 200), 6), (QColor("white"), 3)):
        pen = QPen(color)
        pen.setWidth(width)
        pen.setCapStyle(Qt.PenCapStyle.FlatCap)
        painter.setPen(pen)
        painter.drawLine(start, end)
        painter.drawLine(start - QPointF(0, 6), start + QPointF(0, 6))
        painter.drawLine(end - QPointF(0, 6), end + QPointF(0, 6))
    font = QFont(painter.font())
    font.setBold(True)
    painter.setFont(font)
    text_pos = QPointF(start.x(), start.y() - 10)
    painter.setPen(QColor(0, 0, 0, 220))
    painter.drawText(text_pos + QPointF(1, 1), label)
    painter.setPen(QColor("white"))
    painter.drawText(text_pos, label)
    painter.restore()


def draw_edge_numbers(
    painter: QPainter,
    screen: QRectF,
    image: QRectF,
    pixel_size_um: float | None = None,
    image_height: float | None = None,
):
    """Coordinates along the bottom and left edges of ``screen``.

    ``image`` is the part of the image (in image pixels) that ``screen`` shows.
    With ``pixel_size_um`` the numbers are distances from the image origin in µm,
    or in mm once the spacing reaches 1 mm; else image pixels.
    ``image_height`` (whole image, pixels): the origin is the bottom-left corner and
    vertical values grow upward; None counts from the top of ``image``'s frame.
    """
    if screen.isEmpty() or image.isEmpty():
        return
    painter.save()
    font = QFont(painter.font())
    font.setPointSize(7)
    painter.setFont(font)
    # the layout only changes with the view, so repaints reuse it (it takes most of
    # the time when computed for every frame)
    device = painter.device()
    key = (
        screen.getRect(),
        image.getRect(),
        pixel_size_um,
        image_height,
        font.key(),
        device.logicalDpiX() if device is not None else 0,
    )
    labels = _edge_label_cache.get(key)
    if labels is None:
        labels = _edge_labels(
            painter.fontMetrics(), screen, image, pixel_size_um, image_height
        )
        if len(_edge_label_cache) >= _EDGE_LABEL_CACHE_SIZE:
            _edge_label_cache.clear()
        _edge_label_cache[key] = labels
    shadow, white = QColor(0, 0, 0, 200), QColor("white")
    for text, shadow_point, point, tick in labels:
        painter.setPen(shadow)
        painter.drawText(shadow_point, text)
        painter.setPen(white)
        painter.drawText(point, text)
        painter.drawLine(*tick)
    painter.restore()


def distance_text(dx: float, dy: float, pixel_size_um: float | None) -> str:
    """ "123.4 px (Δx 100, Δy 72)", with µm values when the pixel size is known."""
    length = float(np.hypot(dx, dy))
    text = f"{length:.1f} px (Δx {abs(dx):.1f}, Δy {abs(dy):.1f})"
    if pixel_size_um:
        um = pixel_size_um
        text = (
            f"{_length_text(length * um)} (Δx {_length_text(abs(dx) * um)}, "
            f"Δy {_length_text(abs(dy) * um)}) · " + text
        )
    return text


def draw_image_grid(
    painter: QPainter,
    image_rect: QRectF,
    count: int,
    visible_rect: QRectF | None = None,
    subdivisions: int = 1,
):
    """Draw a square grid with one-device-pixel lines inside the image.

    One line of each direction runs through the image center. ``count`` lines span the
    longer side (an even number gets one more, for the same number on both sides of the
    center); ``subdivisions`` splits each cell further (zoomed in), keeping the coarse
    lines in place.
    """
    if count <= 0:
        return
    draw_rect = (
        image_rect if visible_rect is None else visible_rect.intersected(image_rect)
    )
    if draw_rect.isEmpty():
        return
    subdivisions = max(1, subdivisions)
    spacing = max(image_rect.width(), image_rect.height()) / (count + 1)
    spacing /= subdivisions
    r, g, b = parse_color_to_rgb(config.GRID_COLOR)
    alpha = int(np.clip(config.GRID_ALPHA, 0.0, 1.0) * 255)
    pen = QPen(QColor(r, g, b, alpha))
    pen.setCosmetic(True)
    pen.setWidth(1)
    painter.save()
    painter.setPen(pen)
    # only the indices inside the drawn part (many lines when zoomed in)
    lines: list[QLineF] = []
    for axis in ("x", "y"):
        center, half, low, high = (
            (
                image_rect.center().x(),
                image_rect.width() / 2,
                draw_rect.left(),
                draw_rect.right(),
            )
            if axis == "x"
            else (
                image_rect.center().y(),
                image_rect.height() / 2,
                draw_rect.top(),
                draw_rect.bottom(),
            )
        )
        last = math.ceil(half / spacing - 1e-6) - 1  # the image edges get no line
        first = max(-last, math.ceil((low - center) / spacing))
        stop = min(last, math.floor((high - center) / spacing))
        for i in range(first, stop + 1):
            value = center + i * spacing
            if axis == "x":
                lines.append(QLineF(value, draw_rect.top(), value, draw_rect.bottom()))
            else:
                lines.append(QLineF(draw_rect.left(), value, draw_rect.right(), value))
    painter.drawLines(lines)  # one call: much faster than one per line
    painter.restore()


# --- Private helpers ---

_FIT_IN_VIEW_DELAY_MS = 16  # fit the image to a resized view this much later
_MAX_HIGHLIGHTED_PIXELS = 5000  # more circles would only slow down drawing
_EDGE_LABEL_CACHE_SIZE = 8  # edge number layouts kept (one per view and size)
# text, shadow and text position, tick
_EdgeLabel = tuple[str, QPointF, QPointF, tuple[QPointF, QPointF]]
_edge_label_cache: dict[tuple[object, ...], list[_EdgeLabel]] = {}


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


def _edge_labels(
    metrics: QFontMetrics,
    screen: QRectF,
    image: QRectF,
    pixel_size_um: float | None,
    image_height: float | None,
) -> list[_EdgeLabel]:
    """Text, shadow and text position, and tick of each ``draw_edge_numbers`` label."""
    labels: list[_EdgeLabel] = []
    um = pixel_size_um or 1.0
    # from here on in µm (or px without a pixel size); "scale": screen px per unit
    image = QRectF(
        image.x() * um, image.y() * um, image.width() * um, image.height() * um
    )
    # vertical value = top_value - scene y (top_value None: value = scene y)
    top_value = image_height * um if image_height is not None else None
    scale = screen.width() / image.width()
    # about one number per 70 screen pixels, at round pixel values
    step = _nice_length(70 / scale)
    if not pixel_size_um:
        step = max(step if scale < 70 else 1.0, 1.0)  # whole pixels
    divisor, suffix = (1000.0, " mm") if pixel_size_um and step >= 1000 else (1.0, "")
    if pixel_size_um and not suffix:
        suffix = " µm"
    for axis in ("x", "y"):
        if axis == "x":
            low, high = image.left(), image.right()
        elif top_value is None:
            low, high = image.top(), image.bottom()
        else:
            low, high = top_value - image.bottom(), top_value - image.top()
        value = np.ceil(low / step) * step
        first = True
        while value <= high:
            # the unit once per axis, on its first number
            text = f"{round(value / divisor, 9):g}" + (suffix if first else "")
            first = False
            if axis == "x":
                x = screen.left() + (value - image.left()) * scale
                point = QPointF(
                    x - metrics.horizontalAdvance(text) / 2,
                    screen.bottom() - metrics.descent() - 4,
                )
                tick = (QPointF(x, screen.bottom()), QPointF(x, screen.bottom() - 3))
            else:
                scene_y = value if top_value is None else top_value - value
                y = screen.top() + (scene_y - image.top()) * scale
                point = QPointF(screen.left() + 5, y + metrics.ascent() / 2 - 1)
                tick = (QPointF(screen.left(), y), QPointF(screen.left() + 3, y))
            labels.append((text, point + QPointF(1, 1), point, tick))
            value += step
    return labels


def _length_text(um: float) -> str:
    return f"{um / 1000:.3g} mm" if um >= 1000 else f"{um:.4g} µm"


def _nice_length(value: float) -> float:
    """Largest 1, 2 or 5 times a power of ten that is <= value."""
    if value <= 0:
        return 1.0
    magnitude = 10 ** np.floor(np.log10(value))
    for step in (5, 2, 1):
        if step * magnitude <= value:
            return float(step * magnitude)
    return float(magnitude)


_ROI_COLORS = tuple(qcolor(c) for c in config.ROI_RECT_COLORS)


def _radial_cursor(direction: QPointF) -> Qt.CursorShape:
    """Resize cursor along ``direction`` (from a circle's center to its edge)."""
    angle = math.degrees(math.atan2(direction.y(), direction.x())) % 180
    return (
        Qt.CursorShape.SizeHorCursor,
        Qt.CursorShape.SizeFDiagCursor,  # y runs down: 45° is the lower right
        Qt.CursorShape.SizeVerCursor,
        Qt.CursorShape.SizeBDiagCursor,
    )[round(angle / 45) % 4]
