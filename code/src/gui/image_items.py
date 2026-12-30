"""What the user moves on an image: the ROI rectangle, the X and the circle."""

import math
from enum import IntEnum

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QBrush,
    QColor,
    QCursor,
    QKeyEvent,
    QPainter,
    QPainterPath,
    QPen,
)
from PySide6.QtWidgets import (
    QGraphicsItem,
    QGraphicsRectItem,
    QGraphicsSceneHoverEvent,
    QGraphicsSceneMouseEvent,
    QStyleOptionGraphicsItem,
    QWidget,
)
from src import config
from src.analysis.processing import parse_color_to_rgb


def qcolor(color_value: str) -> QColor:
    """CSS color name or "#rrggbb" -> QColor."""
    return QColor(*parse_color_to_rgb(color_value))


_ROI_COLORS = tuple(qcolor(c) for c in config.ROI_RECT_COLORS)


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


# --- Private helpers ---


def _radial_cursor(direction: QPointF) -> Qt.CursorShape:
    """Resize cursor along ``direction`` (from a circle's center to its edge)."""
    angle = math.degrees(math.atan2(direction.y(), direction.x())) % 180
    return (
        Qt.CursorShape.SizeHorCursor,
        Qt.CursorShape.SizeFDiagCursor,  # y runs down: 45° is the lower right
        Qt.CursorShape.SizeVerCursor,
        Qt.CursorShape.SizeBDiagCursor,
    )[round(angle / 45) % 4]
