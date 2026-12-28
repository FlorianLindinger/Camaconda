"""A progress bar with colored levels, ticks and markers."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import Any, ClassVar

import numpy as np
from PySide6.QtCore import QEvent, QPoint, QRect, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QImage,
    QMouseEvent,
    QPainter,
    QPaintEvent,
    QPalette,
    QPen,
    QPolygon,
)
from PySide6.QtWidgets import QHBoxLayout, QLabel, QProgressBar, QWidget

from .base import blend_colors


class ColoredProgressBar(QWidget):
    """A bar from blue (low) to red (high) with its value beside it.

    ``progress`` is the bar itself: it can be vertical and has ticks, a text and arrows that
    the user can drag (``set_draggable_level``).

    Parameters
    ----------
    label_text
        Text before the value.
    unit
        Text after the value.
    min_val, max_val
        Values of the empty and the full bar.
    label
        Show the value.
    label_right
        Show it right of the bar instead of left.
    """

    label: None | QLabel

    def __init__(
        self,
        label_text: str = "",
        unit: str = "",
        min_val: float = 0.0,
        max_val: float = 100.0,
        label: bool = True,
        label_right: bool = True,
    ) -> None:
        super().__init__()

        self.min_val = float(min_val)
        self.max_val = float(max_val)
        # Qt's bar has 32-bit integers: a million steps for the largest value
        self._scale = 1e6 / (max(abs(self.min_val), abs(self.max_val)) or 1.0)
        self._current_float_val = self.min_val
        self._override_color: str | QColor | None = None
        self._last_style_key: str | None = None
        self.progress = _TickedProgressBar()
        self.progress.setRange(
            int(self.min_val * self._scale), int(self.max_val * self._scale)
        )
        self.progress.setValue(int(self.min_val * self._scale))
        self.progress.value_scale = self._scale
        self.progress.setTextVisible(False)  # hide default text inside bar

        layout = QHBoxLayout()
        self.label_text = label_text
        self.unit = unit
        if label:
            self.label = QLabel()
            self._show_value()
            if label_right:
                layout.addWidget(self.progress)
                layout.addWidget(self.label)
            else:
                layout.addWidget(self.label)
                layout.addWidget(self.progress)
        else:
            layout.addWidget(self.progress)
            self.label = None
        self.setLayout(layout)

    def set(self, value: float) -> None:
        value = float(value)
        self._current_float_val = value
        self._show_value()
        # Clamped: the bar stops at its ends while the label shows the real value.
        scaled = int(np.clip(value, self.min_val, self.max_val) * self._scale)
        if self._override_color is not None:  # e.g. marks a simulated source
            self.progress.set_fill(scaled)
            self._update_frame_style()
            self.progress.set_chunk_color(QColor(self._override_color))
            return
        self.progress.set_fill(scaled)
        self._update_color()

    def get(self) -> float:
        return self._current_float_val

    def get_fill_percent(self) -> float:
        lo = float(self.progress.minimum())
        hi = float(self.progress.maximum())
        v = float(self.progress.fill_value)
        if hi <= lo:
            return 0.0
        return float(np.clip((v - lo) / (hi - lo) * 100.0, 0.0, 100.0))

    def set_markers(self, markers: Iterable[Sequence[Any]]) -> None:
        """Marks on the bar: list of (value, color[, label]) in the bar's units."""
        self.progress.set_markers(
            [
                (int(np.clip(v, self.min_val, self.max_val) * self._scale), c, *label)
                for v, c, *label in markers
            ]
        )

    def set_override_color(self, color: str | QColor | None = None) -> None:
        """Fixed bar color instead of the value-dependent one (``None`` = normal)."""
        self._override_color = color
        self.set(self._current_float_val)

    def _show_value(self) -> None:
        if self.label is not None:
            value = self._current_float_val
            display = round(value, 2) if value != int(value) else int(value)
            self.label.setText(f"{self.label_text}{display}{self.unit}")

    def _jet_colormap(self, frac: float) -> QColor:
        """Return QColor from 0..1 using jet colormap"""
        frac = max(frac, 0)
        frac = min(frac, 1)

        if frac < 0.25:  # blue → cyan
            r = 0
            g = int(4 * frac * 255)
            b = 255
        elif frac < 0.5:  # cyan → green
            r = 0
            g = 255
            b = int((1 - 4 * (frac - 0.25)) * 255)
        elif frac < 0.75:  # green → yellow
            r = int(4 * (frac - 0.5) * 255)
            g = 255
            b = 0
        else:  # yellow → red
            r = 255
            g = int((1 - 4 * (frac - 0.75)) * 255)
            b = 0

        return QColor(r, g, b)

    def _update_color(self) -> None:
        frac = (self._current_float_val - self.min_val) / max(
            1e-9, self.max_val - self.min_val
        )
        self._update_frame_style()
        # The chunk is painted by the bar itself: changing a style sheet on every value
        # re-styles the widget each time, which made the whole GUI sluggish.
        self.progress.set_chunk_color(self._jet_colormap(frac))

    def _update_frame_style(self) -> None:
        palette = self.progress.palette()
        window_color = palette.color(QPalette.ColorRole.Window)
        text_color = palette.color(QPalette.ColorRole.WindowText)
        border_color = blend_colors(
            window_color, text_color, 0.4 if window_color.value() < 128 else 0.22
        )
        border_css = _qcolor_to_css(border_color)
        if border_css == self._last_style_key:
            return
        self.setStyleSheet(f"""
            QProgressBar {{
                border: 1px solid {border_css};
                border-radius: 3px;
                text-align: center;
            }}
            QProgressBar::chunk {{
                background-color: transparent;
            }}
        """)
        self._last_style_key = border_css


# --- Private helpers ---


class _TickedProgressBar(QProgressBar):
    """Progress bar painted by hand: fill, marks, ticks and draggable level arrows."""

    #: the gold "reminder" arrow was dragged to this fraction
    level_changed = Signal(float)
    #: any arrow was dragged: (key, fraction)
    level_moved = Signal(str, float)
    #: arrow colors (fill, outline) by key; unknown keys use the first
    LEVEL_COLORS: ClassVar[dict[str, tuple[str, str]]] = {
        "reminder": ("#ffdd66", "#111111"),
        "exposure": ("#111111", "#f2f2f2"),
    }
    GRAB_PX = 9  # how close (vertically) a press must be to grab an arrow
    value_scale = 1.0  # bar units per shown unit

    def __init__(self) -> None:
        super().__init__()
        self._show_ticks = False
        self._tick_count = 11
        self._overlay_text = ""
        self._chunk_color: QColor | None = None
        self._fill: int | None = None
        self._markers: list[Sequence[Any]] = []  # (value, color[, label])
        self._fill_image: QImage | None = None
        self._levels: dict[str, float] = {}
        self._dragging_level: str | None = None
        self._hover_level: str | None = None

    def paint_colors(self, painter: QPainter, area: QRect) -> None:
        """Fill ``area``, as high as the bar, with the bar's color at each level."""
        if self._fill_image is not None:
            painter.drawImage(area, self._fill_image)
        elif self._chunk_color is not None:
            painter.fillRect(area, self._chunk_color)

    def set_fill_image(self, image: QImage | None) -> None:
        self._fill_image = image
        self.update()

    def set_draggable_level(
        self, fraction: float | None, key: str = "reminder"
    ) -> None:
        """Show arrow ``key`` at ``fraction`` (0..1) of the bar; ``None`` hides it."""
        if fraction is None and self._dragging_level == key:
            self._dragging_level = None
        if self._dragging_level == key or self._levels.get(key) == fraction:
            return
        if fraction is None:
            self._levels.pop(key, None)
        else:
            self._levels[key] = fraction
        self.setMouseTracking(bool(self._levels))
        if not self._levels:
            self.unsetCursor()
        self.update()

    def draggable_level(self, key: str = "reminder") -> float | None:
        return self._levels.get(key)

    def _level_y(self, rect: QRect, fraction: float) -> int:
        return round(rect.bottom() - fraction * max(1, rect.height() - 1))

    def _level_at(self, y: float) -> str | None:
        """Arrow nearest to ``y`` within the grab distance."""
        if self.orientation() != Qt.Orientation.Vertical:
            return None
        rect = self.rect().adjusted(1, 1, -1, -1)
        hits = [
            (abs(y - self._level_y(rect, fraction)), key)
            for key, fraction in self._levels.items()
            if abs(y - self._level_y(rect, fraction)) <= self.GRAB_PX
        ]
        return min(hits)[1] if hits else None

    def _move_level(self, event: QMouseEvent, key: str) -> None:
        rect = self.rect().adjusted(1, 1, -1, -1)
        fraction = (rect.bottom() - event.position().y()) / max(1, rect.height() - 1)
        self._levels[key] = min(1.0, max(0.0, fraction))
        self.update()
        event.accept()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        key = self._level_at(event.position().y())
        if key is not None and event.button() == Qt.MouseButton.LeftButton:
            self._dragging_level = key
            self.setCursor(Qt.CursorShape.SizeVerCursor)
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._dragging_level is not None:
            self._move_level(event, self._dragging_level)
            return
        key = self._level_at(event.position().y())
        if key != self._hover_level:
            self._hover_level = key
            self.update()  # the arrow under the mouse is drawn highlighted
        if key is not None:
            self.setCursor(Qt.CursorShape.SizeVerCursor)
        else:
            self.unsetCursor()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event: QEvent) -> None:
        if self._hover_level is not None:
            self._hover_level = None
            self.update()
        super().leaveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        key = self._dragging_level
        if key is not None and event.button() == Qt.MouseButton.LeftButton:
            self._move_level(event, key)
            self._dragging_level = None
            self.unsetCursor()
            fraction = self._levels[key]
            self.level_moved.emit(key, fraction)
            if key == "reminder":
                self.level_changed.emit(fraction)
        else:
            super().mouseReleaseEvent(event)

    @property
    def fill_value(self) -> int:
        return self._fill if self._fill is not None else self.minimum()

    def set_fill(self, value: int) -> None:
        """Like setValue, but only schedules a repaint.

        QProgressBar.setValue repaints synchronously, which cost ~10 ms per update.
        """
        if value != self._fill:
            self._fill = value
            self.update()

    def set_markers(self, markers: Iterable[Sequence[Any]]) -> None:
        """Horizontal marks: list of (value in bar units, color[, label]).

        A labelled mark is drawn thicker, with edge triangles and its label text.
        """
        if markers != self._markers:
            self._markers = list(markers)
            self.update()

    def set_chunk_color(self, color: QColor | str) -> None:
        """Color of the filled part. Painted here instead of via a style sheet (cheap)."""
        color = QColor(color)
        if color != self._chunk_color:
            self._chunk_color = color
            self.update()

    def set_tick_overlay(self, enabled: bool = True, tick_count: int = 11) -> None:
        self._show_ticks = enabled
        self._tick_count = max(2, tick_count)
        self.update()

    def set_overlay_text(self, text: str | None = "") -> None:
        self._overlay_text = text if text is not None else ""
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:
        super().paintEvent(event)
        painter = QPainter(self)
        r = self.rect().adjusted(1, 1, -1, -1)

        span = self.maximum() - self.minimum()
        if span > 0 and (self._chunk_color is not None or self._fill_image is not None):
            frac = min(1.0, max(0.0, (self.fill_value - self.minimum()) / span))
            if self.orientation() == Qt.Orientation.Vertical:
                fill_h = round(frac * r.height())
                chunk = r.adjusted(0, r.height() - fill_h, 0, 0)
            else:
                chunk = r.adjusted(0, 0, -(r.width() - round(frac * r.width())), 0)
            if not chunk.isEmpty():
                if self._fill_image is None:
                    if self._chunk_color is not None:
                        painter.fillRect(chunk, self._chunk_color)
                else:
                    painter.save()
                    painter.setClipRect(chunk)
                    painter.drawImage(r, self._fill_image)
                    painter.restore()
        for value, color, *label in self._markers if span > 0 else ():
            frac = min(1.0, max(0.0, (value - self.minimum()) / span))
            if label and self.orientation() == Qt.Orientation.Vertical:
                y = round(r.bottom() - frac * (r.height() - 1))
                _draw_labelled_marker(painter, r, y, QColor(color), label[0])
                continue
            painter.setPen(QPen(QColor(0, 0, 0, 200), 4))
            if self.orientation() == Qt.Orientation.Vertical:
                y = round(r.bottom() - frac * (r.height() - 1))
                painter.drawLine(r.left(), y, r.right(), y)
                painter.setPen(QPen(QColor(color), 2))
                painter.drawLine(r.left(), y, r.right(), y)
            else:
                x = round(r.left() + frac * (r.width() - 1))
                painter.drawLine(x, r.top(), x, r.bottom())
                painter.setPen(QPen(QColor(color), 2))
                painter.drawLine(x, r.top(), x, r.bottom())

        if self._show_ticks:
            palette = self.palette()
            window_color = palette.color(QPalette.ColorRole.Window)
            text_color = palette.color(QPalette.ColorRole.WindowText)
            tick_color = blend_colors(
                window_color, text_color, 0.5 if window_color.value() < 128 else 0.24
            )
            tick_color.setAlpha(170 if window_color.value() < 128 else 110)
            painter.setPen(QPen(tick_color, 1))
            if self.orientation() == Qt.Orientation.Vertical:
                for i in range(self._tick_count):
                    frac = i / (self._tick_count - 1)
                    y = int(r.bottom() - frac * r.height())
                    painter.drawLine(r.left(), y, r.right(), y)
            else:
                for i in range(self._tick_count):
                    frac = i / (self._tick_count - 1)
                    x = int(r.left() + frac * r.width())
                    painter.drawLine(x, r.top(), x, r.bottom())

        default_colors = next(iter(self.LEVEL_COLORS.values()))
        for key, fraction in self._levels.items():
            fill, outline = self.LEVEL_COLORS.get(key, default_colors)
            _draw_level_handle(
                painter, r, self._level_y(r, fraction), QColor(fill), QColor(outline),
                highlighted=key in (self._hover_level, self._dragging_level),
            )  # fmt: skip
        if self._dragging_level is not None:
            fraction = self._levels[self._dragging_level]
            value = (self.minimum() + fraction * span) / self.value_scale
            _draw_level_value(painter, r, self._level_y(r, fraction), f"{value:.0f}")

        if self._overlay_text:
            overlay_color = self.palette().color(QPalette.ColorRole.Text)
            overlay_color.setAlpha(230)
            painter.setPen(QPen(overlay_color, 1))
            font = painter.font()
            if font.pointSize() > 8:
                font.setPointSize(8)
            painter.setFont(font)
            fm = painter.fontMetrics()
            lines = self._overlay_text.splitlines() or [self._overlay_text]
            total_h = fm.height() * len(lines)
            y = r.top() + (r.height() - total_h) // 2 + fm.ascent()
            for line in lines:
                w = fm.horizontalAdvance(line)
                x = r.left() + (r.width() - w) // 2
                painter.drawText(x, y, line)
                y += fm.height()


def _qcolor_to_css(color: QColor | str) -> str:
    return QColor(color).name(QColor.NameFormat.HexRgb)


def _draw_level_handle(
    painter: QPainter,
    rect: QRect,
    y: int,
    fill: QColor,
    outline: QColor,
    *,
    highlighted: bool = False,
) -> None:
    """Draggable level: a line with a grip tab on the right (ridges = "drag me")."""
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    width = 3 if highlighted else 2
    tab_w, tab_h = 9, 12 if highlighted else 10
    right = rect.right()
    for pen_color, pen_width in ((outline, width + 3), (fill, width)):
        painter.setPen(QPen(pen_color, pen_width))
        painter.drawLine(rect.left(), y, right - tab_w, y)
    top = min(max(y - tab_h // 2, rect.top()), rect.bottom() - tab_h)
    tab = QPolygon(
        [
            QPoint(right - tab_w - 5, y),  # points into the bar
            QPoint(right - tab_w, top),
            QPoint(right, top),
            QPoint(right, top + tab_h),
            QPoint(right - tab_w, top + tab_h),
        ]
    )
    painter.setPen(QPen(outline, 1.5))
    painter.setBrush(fill)
    painter.drawPolygon(tab)
    painter.setPen(QPen(outline, 1))
    for offset in (-3, 0, 3):  # grip ridges
        ridge_y = top + tab_h // 2 + offset
        painter.drawLine(right - tab_w + 2, ridge_y, right - 2, ridge_y)
    painter.restore()


def _draw_level_value(painter: QPainter, rect: QRect, y: int, text: str) -> None:
    """``text`` on a dark box just above the level at ``y`` (below it near the top)."""
    painter.save()
    font = painter.font()
    font.setBold(True)
    font.setPointSize(9)
    painter.setFont(font)
    height = painter.fontMetrics().height()
    gap = 8  # clears the grip of the arrow
    top = y - gap - height
    if top < rect.top():
        top = y + gap
    box = QRect(rect.left(), top, rect.width(), height)
    painter.fillRect(box, QColor(0, 0, 0, 210))
    painter.setPen(QColor("white"))
    painter.drawText(box, Qt.AlignmentFlag.AlignCenter, text)
    painter.restore()


def _draw_labelled_marker(
    painter: QPainter, rect: QRect, y: int, color: QColor, label: str
) -> None:
    """Thick horizontal mark at ``y`` with inward edge triangles and a text tag.

    ``label`` may have several lines.
    """
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    for pen_color, width in ((QColor(0, 0, 0, 220), 6), (color, 3)):
        painter.setPen(QPen(pen_color, width))
        painter.drawLine(rect.left(), y, rect.right(), y)
    size = 5
    painter.setPen(QPen(QColor(0, 0, 0, 220), 1))
    painter.setBrush(color)
    for edge, step in ((rect.left(), 1), (rect.right(), -1)):
        painter.drawPolygon(
            QPolygon(
                [
                    QPoint(edge, y - size),
                    QPoint(edge + step * size, y),
                    QPoint(edge, y + size),
                ]
            )
        )
    font = painter.font()
    font.setBold(True)
    # largest font (9 pt down to 5 pt) that fits the bar; else a word's first letter
    lines = label.splitlines()
    for point_size in (9, 8, 7, 6, 5):
        font.setPointSize(point_size)
        painter.setFont(font)
        metrics = painter.fontMetrics()
        if max(map(metrics.horizontalAdvance, lines)) + 2 <= rect.width():
            break
    else:
        label = "\n".join(line if line.isdigit() else line[:1] for line in lines)
    height = painter.fontMetrics().height() * len(lines)
    # above the line, or below it when the line is near the top of the bar
    top = y - 4 - height if y - 4 - height >= rect.top() else y + 4
    tag = QRect(rect.left(), top, rect.width(), height)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(0, 0, 0, 190))
    painter.drawRoundedRect(tag, 3, 3)
    painter.setPen(color)
    painter.drawText(tag, Qt.AlignmentFlag.AlignCenter, label)
    painter.restore()
