"""Layouts that wrap, and an area with movable docks."""

from __future__ import annotations

from PySide6.QtCore import QRect, QSize, Qt
from PySide6.QtWidgets import (
    QDockWidget,
    QLayout,
    QLayoutItem,
    QMainWindow,
    QMenu,
    QTabWidget,
    QWidget,
)


class DockArea(QMainWindow):
    """Embedded dock layout that permits movement within the owning window.

    ``tabs=False``: panels can only be placed beside each other, never stacked as tabs.
    """

    def __init__(self, tabs: bool = True) -> None:
        super().__init__()
        self.setWindowFlags(Qt.WindowType.Widget)
        options = QMainWindow.DockOption.AllowNestedDocks
        if tabs:
            options |= QMainWindow.DockOption.AllowTabbedDocks
        self.setDockOptions(options)
        self.setTabPosition(
            Qt.DockWidgetArea.AllDockWidgetAreas, QTabWidget.TabPosition.North
        )
        # a thin line in the middle of the gap that the user drags; visible in both themes
        self.setStyleSheet(
            "QMainWindow::separator { width: 1px; height: 1px; margin: 2px; "
            "background: #808080; }"
        )

    def createPopupMenu(self) -> QMenu | None:
        return None  # The default menu can hide docks.

    def add_panel(
        self,
        name: str,
        title: str,
        widget: QWidget,
        area: Qt.DockWidgetArea = Qt.DockWidgetArea.LeftDockWidgetArea,
    ) -> QDockWidget:
        dock = QDockWidget(title, self)
        dock.setObjectName(name)
        dock.setFeatures(QDockWidget.DockWidgetFeature.DockWidgetMovable)
        dock.setWidget(widget)
        self.addDockWidget(area, dock)
        return dock


class FlowLayout(QLayout):
    """Row of widgets that wraps onto more rows when the space gets narrow.

    Parameters
    ----------
    parent
        Widget that gets the layout; None: set it later.
    spacing
        Gap between widgets and between rows [px].
    align_right
        Push each row to the right edge, like a row that starts with a stretch.
    """

    def __init__(
        self, parent: QWidget | None = None, spacing: int = 8, align_right: bool = False
    ) -> None:
        super().__init__(parent)
        self._items: list[QLayoutItem] = []
        self._gap = spacing
        self._align_right = align_right
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item: QLayoutItem) -> None:
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int) -> QLayoutItem | None:
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index: int) -> QLayoutItem | None:
        return self._items.pop(index) if 0 <= index < len(self._items) else None

    def expandingDirections(self) -> Qt.Orientation:
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        return self._arrange(QRect(0, 0, width, 0), apply=False)

    def setGeometry(self, rect: QRect) -> None:
        super().setGeometry(rect)
        self._arrange(rect, apply=True)

    def sizeHint(self) -> QSize:
        hints = [item.sizeHint() for item in self._shown()]
        margins = self.contentsMargins()
        width = sum(h.width() for h in hints) + self._gap * max(0, len(hints) - 1)
        height = max((h.height() for h in hints), default=0)
        return QSize(
            width + margins.left() + margins.right(),
            height + margins.top() + margins.bottom(),
        )

    def minimumSize(self) -> QSize:
        size = QSize()
        for item in self._shown():
            size = size.expandedTo(item.minimumSize())
        margins = self.contentsMargins()
        return size + QSize(
            margins.left() + margins.right(), margins.top() + margins.bottom()
        )

    def _shown(self) -> list[QLayoutItem]:
        return [item for item in self._items if not item.isEmpty()]

    def _arrange(self, rect: QRect, *, apply: bool) -> int:
        """Place the items (if ``apply``) and return the height they need."""
        margins = self.contentsMargins()
        area = rect.adjusted(
            margins.left(), margins.top(), -margins.right(), -margins.bottom()
        )
        rows: list[list[QLayoutItem]] = []
        row: list[QLayoutItem] = []
        used = 0
        for item in self._shown():
            width = item.sizeHint().width()
            if row and used + width > area.width():
                rows.append(row)
                row = []
                used = 0
            row.append(item)
            used += width + self._gap
        if row:
            rows.append(row)
        y = area.y()
        for row in rows:
            hints = [item.sizeHint() for item in row]
            height = max(h.height() for h in hints)
            widths = [min(h.width(), area.width()) for h in hints]
            free = area.width() - sum(widths) - self._gap * (len(row) - 1)
            x = area.x() + (max(0, free) if self._align_right else 0)
            for item, hint, width in zip(row, hints, widths):
                if apply:
                    top = y + (height - hint.height()) // 2
                    item.setGeometry(QRect(x, top, width, hint.height()))
                x += width + self._gap
            y += height + self._gap
        content = y - area.y() - (self._gap if rows else 0)
        return content + margins.top() + margins.bottom()
