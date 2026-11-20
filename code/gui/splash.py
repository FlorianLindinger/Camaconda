"""Start-up splash screen (Qt only, so it can show before the heavy imports).

A black card with a slowly turning neon glow around it, the icon, the name and a snake pun
that changes while the app loads.
"""

import random
from pathlib import Path

from PySide6.QtCore import QEasingCurve, QPointF, QPropertyAnimation, QRectF, Qt, QTimer
from PySide6.QtGui import (
    QBrush,
    QColor,
    QConicalGradient,
    QFont,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QRadialGradient,
)
from PySide6.QtWidgets import QApplication, QSplashScreen

PUNS = [
    "Uncoiling the photons ...",
    "Hiss-togramming the pixels ...",
    "Sssampling the beam profile ...",
    "Shedding old frames ...",
    "Constricting the Gaussian ...",
    "Scaling up the scales ...",
    "Charming the cameras out of their basket ...",
    "Warming up the cold-blooded sensors ...",
    "Slithering through the color map ...",
    "Python inside, no venom included ...",
    "Measuring the waist, kindly ...",
    "Coiling the fibers ...",
]

_CARD_W, _CARD_H, _RADIUS, _MARGIN = 560, 300, 26, 46
_GLOW_COLORS = ("#ff8fd8", "#a17dff", "#4f8dff", "#4fe3e0", "#a17dff", "#ff8fd8")
_ICON_PATH = Path(__file__).with_name("icon.png")


class Splash(QSplashScreen):
    """Drawing a frame takes a few ms. Imports block the event loop, so the glow turns and
    the pun changes whenever events get processed (and at each ``step``)."""

    def __init__(self):
        self._size = (_CARD_W + 2 * _MARGIN, _CARD_H + 2 * _MARGIN)
        icon = QPixmap(str(_ICON_PATH))
        self._icon = (
            icon.scaled(
                180,
                180,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            if not icon.isNull()
            else None
        )
        self._puns = random.sample(PUNS, len(PUNS))
        self._pun_index = 0
        self._status = ""
        self._angle = random.uniform(0, 360)
        super().__init__(self._draw(), Qt.WindowType.WindowStaysOnTopHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.show()
        self._glow_timer = QTimer(self)
        self._glow_timer.timeout.connect(self._turn_glow)
        self._glow_timer.start(40)
        self._pun_timer = QTimer(self)
        self._pun_timer.timeout.connect(self._next_pun)
        self._pun_timer.start(900)
        QApplication.processEvents()

    def step(self, status: str) -> None:
        """Show what is loading now (and a new pun)."""
        self._status = status
        self._next_pun()

    def finish(self, window) -> None:
        """Fade out after the main window is shown (costs no start-up time)."""
        self._pun_timer.stop()
        self._fade = QPropertyAnimation(self, b"windowOpacity", self)
        self._fade.setDuration(400)
        self._fade.setStartValue(1.0)
        self._fade.setEndValue(0.0)
        self._fade.setEasingCurve(QEasingCurve.Type.InQuad)
        self._fade.finished.connect(self._glow_timer.stop)
        self._fade.finished.connect(lambda: QSplashScreen.finish(self, window))
        self._fade.start()

    def _next_pun(self):
        self._pun_index = (self._pun_index + 1) % len(self._puns)
        self.setPixmap(self._draw())
        QApplication.processEvents()

    def _turn_glow(self):
        self._angle = (self._angle + 3) % 360
        self.setPixmap(self._draw())

    def _draw(self) -> QPixmap:
        width, height = self._size
        pixmap = QPixmap(width, height)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        card = QRectF(_MARGIN, _MARGIN, _CARD_W, _CARD_H)

        # neon glow: wide faint strokes to narrow bright ones, colors turning around
        gradient = QConicalGradient(card.center(), self._angle)
        for i, color in enumerate(_GLOW_COLORS):
            gradient.setColorAt(i / (len(_GLOW_COLORS) - 1), QColor(color))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        for stroke, opacity in (
            (70, 0.05),
            (50, 0.07),
            (34, 0.1),
            (22, 0.15),
            (12, 0.25),
        ):
            painter.setOpacity(opacity)
            painter.setPen(QPen(QBrush(gradient), stroke))
            painter.drawRoundedRect(card, _RADIUS, _RADIUS)
        painter.setOpacity(0.95)
        painter.setPen(QPen(QBrush(gradient), 2.5))
        painter.drawRoundedRect(card, _RADIUS, _RADIUS)
        painter.setOpacity(1.0)

        path = QPainterPath()
        path.addRoundedRect(card, _RADIUS, _RADIUS)
        painter.fillPath(path, QColor("#050608"))
        # a soft beam spot behind the icon
        glow = QRadialGradient(QPointF(card.left() + 140, card.center().y()), 130)
        glow.setColorAt(0.0, QColor(255, 170, 60, 70))
        glow.setColorAt(1.0, QColor(0, 0, 0, 0))
        painter.fillPath(path, glow)
        if self._icon is not None:
            painter.drawPixmap(
                round(card.left() + 140 - self._icon.width() / 2),
                round(card.center().y() - self._icon.height() / 2),
                self._icon,
            )

        left = card.left() + 265
        title_font = QFont("Segoe UI", 34)
        title_font.setBold(True)
        title = QPainterPath()
        title.addText(QPointF(left, card.top() + 122), title_font, "Camaconda")
        title_gradient = QLinearGradient(left, 0, left + 260, 0)
        title_gradient.setColorAt(0.0, QColor("#ff8fd8"))
        title_gradient.setColorAt(0.5, QColor("#a17dff"))
        title_gradient.setColorAt(1.0, QColor("#4fe3e0"))
        painter.fillPath(title, title_gradient)
        painter.setFont(QFont("Segoe UI", 12))
        painter.setPen(QColor(220, 225, 240, 200))
        painter.drawText(QPointF(left + 3, card.top() + 152), "live beam profiling")
        painter.setFont(QFont("Segoe UI", 10))
        painter.setPen(QColor(200, 190, 255, 230))
        painter.drawText(
            QRectF(left + 3, card.top() + 186, 270, 44),
            Qt.TextFlag.TextWordWrap,
            self._puns[self._pun_index],
        )
        painter.setPen(QColor(200, 205, 220, 140))
        painter.drawText(
            QRectF(left, card.bottom() - 34, 270, 20),
            Qt.AlignmentFlag.AlignRight,
            self._status,
        )
        painter.end()
        return pixmap
