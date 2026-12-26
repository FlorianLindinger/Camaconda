"""How the interface shows which settings are saved for each camera."""

from pyapp.DONT_CHANGE.toolkit.base import ValueWidget
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget

PER_CAMERA_NOTE = "Saved for each camera."


def mark_per_camera(*settings: QWidget) -> None:
    """Add a small camera symbol beside the label and a line to the hover text."""
    for setting in settings:
        setting.setProperty(_PROPERTY, True)
        setting.setToolTip(with_note(setting.toolTip()))
        if isinstance(setting, ValueWidget) and setting.label is not None:
            _add_symbol(setting, setting.label)


def copy_hover_text(original: QWidget, copy: QWidget) -> None:
    """Give a second control for a setting its hover text and camera symbol."""
    copy.setToolTip(original.toolTip())
    if original.property(_PROPERTY):
        mark_per_camera(copy)


def with_note(tooltip: str) -> str:
    """``tooltip`` with the line that says the setting is saved for each camera."""
    if tooltip.endswith(PER_CAMERA_NOTE):
        return tooltip
    return f"{tooltip}\n{PER_CAMERA_NOTE}".strip()


def camera_icon(color: QColor) -> QIcon:
    # drawn on a 16 px grid at 4x: stays sharp when the font is larger
    pixmap = QPixmap(64, 64)
    pixmap.fill(Qt.GlobalColor.transparent)
    with QPainter(pixmap) as painter:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.scale(4, 4)
        painter.setPen(QPen(color, 1.3))
        painter.drawRoundedRect(QRectF(1.5, 5, 13, 9), 1.5, 1.5)
        painter.drawEllipse(QRectF(5.5, 7, 5, 5))
        painter.drawLine(5, 3, 10, 3)
    return QIcon(pixmap)


# --- Private helpers ---

_PROPERTY = "saved_per_camera"
_SYMBOL_SIZE = 12
_SYMBOL_COLOR = "#8a9099"  # quieter than the label


def _add_symbol(setting: QWidget, label: QLabel) -> None:
    layout = setting.layout()
    if not isinstance(layout, QVBoxLayout):  # see place_label
        return
    symbol = QLabel()
    symbol.setObjectName("per_camera_symbol")
    symbol.setPixmap(camera_icon(QColor(_SYMBOL_COLOR)).pixmap(_SYMBOL_SIZE))
    index = layout.indexOf(label)
    if index >= 0:  # alone in its line
        layout.removeWidget(label)
        row = QHBoxLayout()
        row.addWidget(label)
        row.addWidget(symbol)
        row.addStretch()
        layout.insertLayout(index, row)
        return
    for i in range(layout.count()):
        item = layout.itemAt(i)
        row = item.layout() if item is not None else None
        if isinstance(row, QHBoxLayout) and (place := row.indexOf(label)) >= 0:
            row.insertWidget(place + 1, symbol)
            return
