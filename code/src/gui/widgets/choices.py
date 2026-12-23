"""Inputs with fixed choices: check boxes, radio buttons, drop-down lists and tables of them."""

import logging
from collections.abc import Callable, Iterable, Sequence

from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QRadioButton,
    QSizePolicy,
    QWidget,
)
from src.gui.widgets.base import ValueWidget, block_widget_signals, place_label
from src.gui.widgets.layouts import FlowLayout

log = logging.getLogger(__name__)


class Checkbox(ValueWidget[bool, QCheckBox]):
    def __init__(
        self,
        on_change: Callable[[bool], object] | None = None,
        label: str = "",
        label_pos: str = "right",
        align: str | None = "left",
        start_value: bool = False,
        restore_closed_state: bool = True,
        trigger_on_restored_state: bool = True,
    ) -> None:
        super().__init__(
            restore_closed_state=restore_closed_state,
            trigger_on_restored_state=trigger_on_restored_state,
        )
        self.widget = QCheckBox()
        self.widget.stateChanged.connect(self.trigger)
        self.set(start_value)

        self.trigger_function = on_change

        self.label = place_label(self, self.widget, label, label_pos, align=align)

    @block_widget_signals
    def set(self, value: bool | int | str) -> None:
        # saved values can also be numbers or text
        checked = (
            value.strip().lower() in ("true", "1")
            if isinstance(value, str)
            else bool(value)
        )
        self.widget.setChecked(checked)

    def get(self) -> bool:
        return self.widget.isChecked()


class Dropdown(ValueWidget[str, "_PopupComboBox"]):
    def __init__(
        self,
        values: Iterable[str] = (),
        on_select_function: Callable[[str], object] | None = None,
        label: str = "",
        label_pos: str = "left",
        restore_closed_state: bool = True,
        trigger_on_restored_state: bool = True,
    ) -> None:
        super().__init__(
            restore_closed_state=restore_closed_state,
            trigger_on_restored_state=trigger_on_restored_state,
        )

        self.trigger_function = on_select_function

        self.widget = _PopupComboBox()
        self.widget.setEditable(False)
        # as wide as the space allows, down to a few characters (long entries elide)
        self.widget.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.widget.setMinimumContentsLength(6)
        self.widget.addItems(list(values))
        if on_select_function is not None:
            self.widget.currentTextChanged.connect(on_select_function)

        self.label = place_label(self, self.widget, label, label_pos)

    def refresh_values_on_open(self, get_values: Callable[[], Iterable[str]]) -> None:
        self.widget.before_popup = lambda: self.set_values(get_values())

    def preview_on_highlight(self, callback: Callable[[str], object]) -> None:
        self.widget.textHighlighted.connect(callback)

    @block_widget_signals
    def set(self, value: str) -> None:
        self.widget.setCurrentText(value)

    def get(self) -> str:
        return self.widget.currentText()

    @block_widget_signals
    def set_values(self, values: Iterable[str]) -> None:
        current = self.get()
        self.widget.clear()
        self.widget.addItems(list(values))
        self.widget.setCurrentText(current)


class SourceDropdown(ValueWidget[str, "_PopupComboBox"]):
    """Dropdown whose entries come from ``list_function() -> [(key, description), ...]``,
    refreshed each time it opens (e.g. connected cameras). ``get()`` returns the key.

    ``describe`` gives the text of a key that ``set`` shows; None: ``set`` looks it up
    with ``list_function``, which can be slow.
    """

    def __init__(
        self,
        list_function: Callable[[], Iterable[tuple[str, str]]],
        on_change: Callable[[str], object] | None = None,
        empty_text: str = "Nothing selected",
        label: str = "",
        describe: Callable[[str], str] | None = None,
    ) -> None:
        super().__init__()
        self.list_function = list_function
        self.describe = describe
        self.trigger_function = on_change
        self.empty_text = empty_text
        self._last_triggered: str | None = None
        #: called when the list opens, e.g. to start a slow search in the background
        self.on_open: Callable[[], object] | None = None
        self.widget = _PopupComboBox()
        self.widget.setMaxVisibleItems(20)
        self.widget.activated.connect(self.trigger)
        self.widget.before_popup = self._before_opening
        self.set("")
        self.label = place_label(self, self.widget, label, "top")

    @block_widget_signals
    def set(self, value: str | None) -> None:
        value = value or ""
        self.widget.clear()
        self.widget.addItem(self.empty_text, "")
        if value:
            entries = self._entries() if self.describe is None else []
            text = dict(entries).get(value)
            self.widget.addItem(self._describe(value) if text is None else text, value)
            self.widget.setCurrentIndex(1)

    def get(self) -> str:
        return str(self.widget.currentData() or "")

    def forget_last_trigger(self) -> None:
        """The next pick triggers even if it is the same entry as last time."""
        self._last_triggered = None

    def trigger(self, *_signal_args: object) -> None:
        value = self.get()
        if value != self._last_triggered:
            self._last_triggered = value
            if self.trigger_function is not None:
                self.trigger_function(value)

    def update_text(self) -> None:
        """Show what ``describe`` says about the selected entry now."""
        value = self.get()
        if value and self.describe is not None:
            self.widget.setItemText(self.widget.currentIndex(), self.describe(value))

    def refresh_if_open(self) -> None:
        """Show new entries in the open list."""
        if self.widget.view().isVisible():
            self.widget.hidePopup()
            self.widget.showPopup()

    def _before_opening(self) -> None:
        self._list_entries()
        if self.on_open is not None:
            self.on_open()

    def _describe(self, key: str) -> str:
        return f"{key} (not found)" if self.describe is None else self.describe(key)

    def _entries(self) -> list[tuple[str, str]]:
        try:
            return list(self.list_function())
        except Exception:
            log.exception("Could not list the entries")
            return []

    def _list_entries(self) -> None:
        """Fill the list with the current entries (when it opens)."""
        current = self.get()
        entries = self._entries()  # slow: the old entries stay meanwhile
        if current and current not in dict(entries):
            # dropping the selection would make the copies of this setting reset the
            # open list
            entries.append((current, self._describe(current)))
        self.widget.blockSignals(True)
        self.widget.clear()
        self.widget.addItem(self.empty_text, "")
        for key, description in entries:
            self.widget.addItem(description, key)
            if key == current:
                self.widget.setCurrentIndex(self.widget.count() - 1)
        self.widget.blockSignals(False)


class RadioButtons(ValueWidget[int | None, QWidget]):
    """Exclusive choice; the value is the index of the checked button."""

    def __init__(
        self,
        on_change: Callable[[int | None], object] | None = None,
        button_labels: Sequence[object] | None = None,
        rows: int = 1,
        columns: int = 1,
        start_value: int | None = None,
        label: str = "",
        label_pos: str = "left",
        restore_closed_state: bool = True,
        trigger_on_restored_state: bool = True,
    ) -> None:
        super().__init__(
            restore_closed_state=restore_closed_state,
            trigger_on_restored_state=trigger_on_restored_state,
        )
        if button_labels is None:
            raise ValueError("button_labels is required")

        self.rows = rows
        self.columns = columns
        self.button_labels = [str(elem) for elem in button_labels]
        if self.rows <= 0 or self.columns <= 0:
            raise ValueError("rows and columns must be positive integers")
        if len(self.button_labels) == 0:
            raise ValueError("button_labels must contain at least one label")
        if len(self.button_labels) > self.rows * self.columns:
            raise ValueError("button_labels contains more entries than rows * columns")

        self.trigger_function = on_change

        self.widget = QWidget()
        self.widget.setSizePolicy(
            QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed
        )
        layout: FlowLayout | QGridLayout
        if self.rows == 1:
            layout = FlowLayout(self.widget, spacing=10)  # wraps in a narrow sidebar
            preferred = QSizePolicy.Policy.Preferred
            policy = QSizePolicy(preferred, preferred)
            policy.setHeightForWidth(True)  # Fixed would keep the height of one row
            self.widget.setSizePolicy(policy)
        else:
            layout = QGridLayout(self.widget)
            layout.setContentsMargins(0, 0, 0, 0)
            layout.setHorizontalSpacing(12)
            layout.setVerticalSpacing(4)

        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.buttons: list[QRadioButton] = []
        self.buttons_by_id: dict[int, QRadioButton] = {}
        for flat_idx, button_label in enumerate(self.button_labels):
            button_id = flat_idx
            button = QRadioButton(button_label)
            button.toggled.connect(self._on_button_toggled)
            if isinstance(layout, QGridLayout):
                row, column = divmod(flat_idx, self.columns)
                layout.addWidget(button, row, column)
            else:
                layout.addWidget(button)
            self.group.addButton(button, button_id)
            self.buttons.append(button)
            self.buttons_by_id[button_id] = button

        if start_value is None:
            start_value = 0
        self.set(start_value)

        self.label = place_label(self, self.widget, label, label_pos)

    def _on_button_toggled(self, checked: bool) -> None:
        if checked:
            self.trigger()

    def get(self) -> int | None:
        checked_id = self.group.checkedId()
        return None if checked_id == -1 else checked_id

    def get_text(self) -> str:
        button = self.group.checkedButton()
        return button.text() if button is not None else ""

    def set(self, value: int | str | None) -> None:
        if value is None:
            return
        try:
            button = self.buttons_by_id.get(int(value))
        except (TypeError, ValueError):
            return
        if button is None:
            return
        blockers = [QSignalBlocker(elem) for elem in self.buttons]
        try:
            button.setChecked(True)
        finally:
            del blockers


class ChoiceRow(ValueWidget[int, QWidget]):
    """A label and one untitled radio button per column; the value is the column.

    Rows stacked under a ``ChoiceHeader`` with the same ``choices`` form a table, e.g.
    where each of several items is shown.

    Parameters
    ----------
    on_change
        Gets the chosen column index.
    choices
        Column titles: the buttons' tooltips and accessible names.
    label
        Text left of the buttons.
    start_value
        Column chosen at first.
    """

    CELL_WIDTH = 48  # px per column, shared with ChoiceHeader so the columns line up

    def __init__(
        self,
        on_change: Callable[[int], object] | None,
        choices: Sequence[str],
        label: str,
        start_value: int = 0,
    ) -> None:
        super().__init__()
        self.choices = list(choices)
        self.widget = QWidget()
        cells = QHBoxLayout(self.widget)
        cells.setContentsMargins(0, 0, 0, 0)
        cells.setSpacing(0)
        self.group = QButtonGroup(self)
        self.buttons: list[QRadioButton] = []
        for index, choice in enumerate(self.choices):
            button = QRadioButton()
            button.setToolTip(choice)
            button.setAccessibleName(f"{label}: {choice}")
            button.toggled.connect(self._on_button_toggled)
            cell = QWidget()
            cell.setFixedWidth(self.CELL_WIDTH)
            cell_layout = QHBoxLayout(cell)
            cell_layout.setContentsMargins(0, 0, 0, 0)
            cell_layout.addWidget(button, 0, Qt.AlignmentFlag.AlignHCenter)
            cells.addWidget(cell)
            self.group.addButton(button, index)
            self.buttons.append(button)
        self.set(start_value)
        self.trigger_function = on_change
        self.label = QLabel(label)
        self.label.setWordWrap(True)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)
        row.addWidget(self.label, 1)
        row.addWidget(self.widget)

    def _on_button_toggled(self, checked: bool) -> None:
        if checked:
            self.trigger()

    def get(self) -> int:
        return max(0, self.group.checkedId())

    def set(self, value: int | str) -> None:
        try:
            button = self.buttons[int(value)]
        except (IndexError, TypeError, ValueError):
            return
        blockers = [QSignalBlocker(button) for button in self.buttons]
        try:
            button.setChecked(True)
        finally:
            del blockers


class ChoiceHeader(QWidget):
    """Column titles above ``ChoiceRow`` rows with the same choices."""

    def __init__(self, choices: Sequence[str]) -> None:
        super().__init__()
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        row.addStretch(1)
        for choice in choices:
            title = QLabel(choice)
            title.setAlignment(Qt.AlignmentFlag.AlignCenter)
            title.setFixedWidth(ChoiceRow.CELL_WIDTH)
            row.addWidget(title)


# --- Private helpers ---


class _PopupComboBox(QComboBox):
    """QComboBox that calls ``before_popup`` (e.g. to refresh its entries) when opened."""

    def __init__(self) -> None:
        super().__init__()
        self.before_popup: Callable[[], object] | None = None

    def showPopup(self) -> None:
        if self.before_popup is not None:
            self.before_popup()
        super().showPopup()

    def wheelEvent(self, event: QWheelEvent) -> None:
        event.ignore()  # scrolling past it must never change the choice
