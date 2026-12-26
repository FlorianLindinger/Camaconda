"""Text field for the label of the next saved files, with the recent labels."""

from collections.abc import Callable, Iterable

from pyapp.DONT_CHANGE.toolkit.base import ValueWidget
from PySide6.QtCore import QSignalBlocker, QSize
from PySide6.QtGui import QWheelEvent
from PySide6.QtWidgets import QComboBox, QCompleter, QHBoxLayout, QLabel


class LabelField(ValueWidget[str, QComboBox]):
    """Editable list of recent labels; Enter calls ``on_enter``."""

    def __init__(
        self, on_change: Callable[[str], object], on_enter: Callable[[], object]
    ) -> None:
        super().__init__()
        self.trigger_function = on_change
        self._extra_width = 0
        self.widget = _LabelBox()
        self.widget.setEditable(True)
        self.widget.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        # completing would turn a typed "beam_1" into a recent "beam_10" on Enter
        self.widget.setCompleter(QCompleter([], self.widget))
        self.widget.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.widget.setMinimumContentsLength(14)
        self.widget.setMinimumWidth(50)  # it may shrink below that
        self.widget.editTextChanged.connect(self.trigger)
        editor = self.widget.lineEdit()
        assert editor is not None  # set by setEditable
        editor.setPlaceholderText("Label")
        editor.setMaxLength(80)
        editor.returnPressed.connect(editor.selectAll)  # ready for the next label
        editor.returnPressed.connect(on_enter)
        self.label = QLabel("Label")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.label)
        layout.addWidget(self.widget, 1)
        self.setToolTip(
            "Added to the names and details of files saved from now on, such as "
            "GaSe_45deg. Enter saves a snapshot. The list holds the recent labels."
        )

    @property
    def extra_width(self) -> int:
        """Pixels wanted beyond the usual width, for long labels."""
        return self._extra_width

    def offer_width(self, spare: int) -> None:
        """Use up to ``spare`` free pixels; small changes keep the width steady."""
        spare = max(0, spare)
        if self._extra_width <= spare < self._extra_width + 2 * _WIDTH_STEP:
            return
        self._extra_width = spare // _WIDTH_STEP * _WIDTH_STEP
        self.updateGeometry()

    def sizeHint(self) -> QSize:
        hint = super().sizeHint()
        return QSize(hint.width() + self._extra_width, hint.height())

    def set(self, value: str) -> None:
        with QSignalBlocker(self.widget):
            self.widget.setEditText(value)

    def get(self) -> str:
        return self.widget.currentText().strip()

    def set_recent(self, labels: Iterable[str]) -> None:
        text = self.widget.currentText()
        with QSignalBlocker(self.widget):
            self.widget.clear()
            self.widget.addItems(list(labels))
            self.widget.setEditText(text)


# --- Private helpers ---

_WIDTH_STEP = 40  # [px]


class _LabelBox(QComboBox):
    def wheelEvent(self, event: QWheelEvent) -> None:
        event.ignore()  # scrolling past it must never change the label
