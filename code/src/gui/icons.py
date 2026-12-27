"""Symbols of buttons, drawn instead of written.

The Windows font lacks characters such as 📌 or ⚡. The first one shown makes Windows load its
replacement fonts, which would delay the start by about 0.3 s.
"""

from collections.abc import Callable

from PySide6.QtCore import QEvent, QObject, QPointF, QRectF, Qt
from PySide6.QtGui import QIcon, QPainter, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import QPushButton


def set_symbol(button: QPushButton, draw: Callable[[QPainter], object]) -> None:
    """Show a symbol on ``button`` in the text color of the theme, also after it changes.

    Parameters
    ----------
    button
    draw
        Draws the symbol on a grid of 16 x 16, e.g. `draw_pin`.
    """
    _Symbol(button, draw)


def draw_pin(painter: QPainter) -> None:
    painter.drawPolygon(_polygon((5, 2), (11, 2), (10, 8), (12, 10), (4, 10), (6, 8)))
    painter.drawLine(QPointF(8, 10), QPointF(8, 15))


def draw_flag(painter: QPainter) -> None:
    painter.drawLine(QPointF(3.5, 1.5), QPointF(3.5, 15))
    painter.setBrush(painter.pen().color())
    painter.drawPolygon(_polygon((3.5, 2), (13.5, 5.5), (3.5, 9)))


def draw_target(painter: QPainter) -> None:
    painter.drawEllipse(QRectF(3.5, 3.5, 9, 9))
    for x, y in ((0, 1), (0, -1), (1, 0), (-1, 0)):
        painter.drawLine(QPointF(8 + 2 * x, 8 + 2 * y), QPointF(8 + 7 * x, 8 + 7 * y))


def draw_bolt(painter: QPainter) -> None:
    painter.setBrush(painter.pen().color())
    painter.drawPolygon(
        _polygon((9.5, 1.5), (4, 9), (7.5, 9), (6.5, 14.5), (12, 7), (8.5, 7))
    )


# --- Private helpers ---


class _Symbol(QObject):
    def __init__(self, button: QPushButton, draw: Callable[[QPainter], object]) -> None:
        super().__init__(button)
        self._button = button
        self._draw = draw
        self._update()
        button.installEventFilter(self)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if event.type() in (QEvent.Type.PaletteChange, QEvent.Type.StyleChange):
            self._update()
        return super().eventFilter(watched, event)

    def _update(self) -> None:
        # 4 times the grid: stays sharp when the font is larger
        pixmap = QPixmap(64, 64)
        pixmap.fill(Qt.GlobalColor.transparent)
        with QPainter(pixmap) as painter:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.scale(4, 4)
            painter.setPen(QPen(self._button.palette().buttonText().color(), 1.3))
            self._draw(painter)
        self._button.setIcon(QIcon(pixmap))


def _polygon(*corners: tuple[float, float]) -> QPolygonF:
    return QPolygonF([QPointF(x, y) for x, y in corners])
