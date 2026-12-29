"""What to do first, in the middle of a tab that has nothing to show yet."""

from pyapp.DONT_CHANGE.toolkit.buttons import Button
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel, QSizePolicy, QVBoxLayout, QWidget


class EmptyHint(QWidget):
    """A centered text with the buttons for the first step.

    Parameters
    ----------
    text
        One or two short sentences.
    *buttons
        Shown below the text, one below the other: a row would need a wider tab.
    """

    def __init__(self, text: str, *buttons: Button) -> None:
        super().__init__()
        self.label = QLabel(text)
        self.label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.label.setWordWrap(True)
        font = self.label.font()
        font.setPointSizeF(1.2 * font.pointSizeF())
        self.label.setFont(font)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 8, 4, 8)
        layout.setSpacing(12)
        layout.addStretch()
        layout.addWidget(self.label)
        for button in buttons:
            layout.addWidget(button, 0, Qt.AlignmentFlag.AlignHCenter)
        layout.addStretch()
