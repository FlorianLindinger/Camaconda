"""A label for text that changes often."""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QContextMenuEvent, QFocusEvent, QMouseEvent
from PySide6.QtWidgets import QLabel

HOLD_SELECTION_S = 10.0  # selected numbers stand still for at most this long


class LiveLabel(QLabel):
    """Label with selectable text that may change often.

    A new text waits while something is selected, at most `HOLD_SELECTION_S`.
    """

    def __init__(self, text: str = "") -> None:
        super().__init__(text)
        self._waiting: str | None = None
        self._pressed = False
        self._release_timer = QTimer(self)
        self._release_timer.setSingleShot(True)
        self._release_timer.timeout.connect(self._release)
        self.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)

    def setText(self, text: str) -> None:
        if self._pressed or self.hasSelectedText():
            self._waiting = text
            return
        self._waiting = None
        super().setText(text)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        self._pressed = event.button() == Qt.MouseButton.LeftButton
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        super().mouseReleaseEvent(event)
        self._pressed = False
        if self.hasSelectedText():
            self._release_timer.start(round(HOLD_SELECTION_S * 1000))
        else:
            self._release()

    def focusOutEvent(self, event: QFocusEvent) -> None:
        super().focusOutEvent(event)
        if event.reason() != Qt.FocusReason.PopupFocusReason:  # its own menu
            self._release()

    def contextMenuEvent(self, event: QContextMenuEvent) -> None:
        if self.hasSelectedText():
            super().contextMenuEvent(event)
        else:
            event.ignore()  # the menu of the panel it is in

    def _release(self) -> None:
        """Deselect and show the latest text."""
        self._release_timer.stop()
        self._pressed = False
        if self.hasSelectedText():
            self.setSelection(0, 0)
        if self._waiting is not None:
            self.setText(self._waiting)
