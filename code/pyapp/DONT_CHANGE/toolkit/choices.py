"""Inputs with fixed choices: check boxes, radio buttons, drop-down lists and tables of them."""

from __future__ import annotations

import logging
import sys
from collections.abc import Callable, Iterable, Sequence
from typing import Optional

from PySide6.QtCore import QEasingCurve, QPropertyAnimation, QSignalBlocker, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtWidgets import (
    QApplication,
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

from .base import ValueWidget, block_widget_signals, place_label
from .layouts import FlowLayout
from .threads import run_once

log = logging.getLogger(__name__)


class Checkbox(ValueWidget[bool, QCheckBox]):
    """A setting that is on or off.

    Parameters
    ----------
    on_change
        Gets True or False after the user changed it.
    label
        Text next to the box.
    label_pos
        "left", "right", "top" or "bottom" of the control.
    align
        Side ("left"/"right") that box and label keep to; None spreads them out.
    start_value
        The state at first.
    restore_closed_state, trigger_on_restored_state
        See `ValueWidget`.
    """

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

    def make_copy(self, label: str) -> Checkbox:
        return Checkbox(self.set_and_trigger, label)


class PopupComboBox(QComboBox):
    """QComboBox whose open list fades in, and that ignores the mouse wheel.

    ``Dropdown`` and ``SourceDropdown`` use it. Use it instead of QComboBox in your own widgets.
    ``before_popup`` is called before the list opens, e.g. to refresh its entries.
    """

    FADE_MS = 120

    def __init__(self) -> None:
        super().__init__()
        self.before_popup: Callable[[], object] | None = None
        self._fade: QPropertyAnimation | None = None

    def showPopup(self) -> None:
        if self.before_popup is not None:
            self.before_popup()
        # Qt's own animation rolls down a picture of the list, then shows an empty frame
        # before the real list: it seems to open twice. Other systems may not support a
        # window's opacity.
        effect = Qt.UIEffect.UI_AnimateCombo
        if sys.platform != "win32" or not QApplication.isEffectEnabled(effect):
            super().showPopup()
            return
        popup = self.view().window()
        if self._fade is None:
            self._fade = QPropertyAnimation(popup, b"windowOpacity", self)
            self._fade.setDuration(self.FADE_MS)
            self._fade.setStartValue(0.0)
            self._fade.setEndValue(1.0)
            self._fade.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._fade.stop()
        popup.setWindowOpacity(0.0)
        QApplication.setEffectEnabled(effect, False)
        try:
            super().showPopup()
        finally:
            QApplication.setEffectEnabled(effect, True)
            self._fade.start()

    def wheelEvent(self, event: QWheelEvent) -> None:
        event.ignore()  # scrolling past it must never change the choice


class Dropdown(ValueWidget[str, PopupComboBox]):
    """One of several texts, chosen from a list that opens.

    Parameters
    ----------
    values
        The texts to choose from; the first is selected.
    on_change
        Gets the text that the user chose.
    label
        Text next to the list.
    label_pos
        "left", "right", "top" or "bottom" of the control.
    restore_closed_state, trigger_on_restored_state
        See `ValueWidget`.
    """

    def __init__(
        self,
        values: Iterable[str] = (),
        on_change: Callable[[str], object] | None = None,
        label: str = "",
        label_pos: str = "left",
        restore_closed_state: bool = True,
        trigger_on_restored_state: bool = True,
    ) -> None:
        super().__init__(
            restore_closed_state=restore_closed_state,
            trigger_on_restored_state=trigger_on_restored_state,
        )

        self.trigger_function = on_change

        self.widget = PopupComboBox()
        self.widget.setEditable(False)
        # as wide as the space allows, down to a few characters (long entries elide)
        self.widget.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.widget.setMinimumContentsLength(6)
        self.widget.addItems(list(values))
        self.widget.currentTextChanged.connect(self.trigger)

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

    def make_copy(self, label: str) -> Dropdown:
        copy = Dropdown(self._values(), self.set_and_trigger, label)

        def list_again() -> None:
            if self.widget.before_popup is not None:
                self.widget.before_popup()
            self.refresh_copy(copy)

        copy.widget.before_popup = list_again
        return copy

    def refresh_copy(self, copy: QWidget) -> None:
        if isinstance(copy, Dropdown) and copy._values() != self._values():
            copy.set_values(self._values())
        super().refresh_copy(copy)

    def _values(self) -> list[str]:
        return [self.widget.itemText(index) for index in range(self.widget.count())]


class SourceDropdown(ValueWidget[str, PopupComboBox]):
    """Dropdown whose entries are listed again each time it opens (e.g. connected devices).

    Each entry has a key, which is the value, and a description, which is shown.

    Parameters
    ----------
    list_function
        Returns the entries as (key, description) pairs.
    on_change
        Gets the key that the user chose, "" for none.
    empty_text
        Entry for no choice.
    label
        Text above the list.
    describe
        Gives the description of a key that ``set`` shows. None: ``set`` looks it up with
        ``list_function``, which can be slow.
    in_background
        True: ``list_function`` runs in its own thread, so it must not use widgets. The list
        opens at once with the entries read last and shows new ones when they are there.
    """

    def __init__(
        self,
        list_function: Callable[[], Iterable[tuple[str, str]]],
        on_change: Callable[[str], object] | None = None,
        empty_text: str = "Nothing selected",
        label: str = "",
        describe: Callable[[str], str] | None = None,
        in_background: bool = False,
    ) -> None:
        super().__init__()
        self.list_function = list_function
        self.in_background = in_background
        self._read_last: list[tuple[str, str]] | None = None  # in the background
        self._reading = False
        self._read_again = False
        self.describe = describe
        self.trigger_function = on_change
        self.empty_text = empty_text
        self._last_triggered: str | None = None
        self._just_read: list[tuple[str, str]] | None = None  # for the next opening
        #: called when the list opens, e.g. to start a slow search in the background
        self.on_open: Callable[[], object] | None = None
        self.widget = PopupComboBox()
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
            if self.in_background and self.describe is None and text is None:
                self._read_in_background()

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
        """Show new entries in the open list; without any, the list stays as it is."""
        if not self.widget.view().isVisible():
            return
        if self.in_background:
            self._read_in_background()
        else:
            self._show_if_new(self._current_entries())

    def _show_if_new(self, entries: list[tuple[str, str]]) -> None:
        shown = [
            (self.widget.itemData(index), self.widget.itemText(index))
            for index in range(1, self.widget.count())
        ]
        if entries == shown:
            return
        # opened again for its new size, but it must not fade in a second time
        effect = Qt.UIEffect.UI_AnimateCombo
        animated = QApplication.isEffectEnabled(effect)
        QApplication.setEffectEnabled(effect, False)
        self._just_read = entries  # list_function can be slow: not a second time
        try:
            self.widget.hidePopup()
            self.widget.showPopup()
        finally:
            self._just_read = None
            QApplication.setEffectEnabled(effect, animated)

    def make_copy(self, label: str) -> SourceDropdown:
        copy = SourceDropdown(
            self.list_function,
            self.set_and_trigger,
            self.empty_text,
            label,
            self.describe,
            self.in_background,
        )
        copy._read_last = self._read_last
        copy.on_open = self.on_open
        return copy

    def _before_opening(self) -> None:
        opened_again = self._just_read is not None
        self._list_entries()
        if self.in_background and not opened_again:
            self._read_in_background()
        if self.on_open is not None:
            self.on_open()

    def _describe(self, key: str) -> str:
        if self.describe is not None:
            return self.describe(key)
        if self.in_background and self._read_last is None:
            return key  # not known yet
        return f"{key} (not found)"

    def _read_in_background(self) -> None:
        if self._reading:
            self._read_again = True  # what is being read may be out of date already
            return
        self._reading = True
        self._read_again = False
        run_once(
            self, self._call_list_function, self._take_entries, on_end=self._end_reading
        )

    def _end_reading(self) -> None:
        """Also after an error, which is logged: the next opening tries again."""
        self._reading = False
        if self._read_again:
            self._read_in_background()

    def _take_entries(self, entries: list[tuple[str, str]]) -> None:
        self._read_last = entries
        if self.widget.view().isVisible():
            self._show_if_new(self._current_entries())
        elif self.describe is None and (current := self.get()):
            text = dict(entries).get(current)
            self.widget.setItemText(
                self.widget.currentIndex(),
                self._describe(current) if text is None else text,
            )

    def _entries(self) -> list[tuple[str, str]]:
        if self.in_background:
            return list(self._read_last or [])
        return self._call_list_function()

    def _call_list_function(self) -> list[tuple[str, str]]:
        try:
            return list(self.list_function())
        except Exception:
            log.exception("Could not list the entries")
            return []

    def _current_entries(self) -> list[tuple[str, str]]:
        """The entries now, with the selected one even if it is gone."""
        current = self.get()
        entries = self._entries()
        if current and current not in dict(entries):
            # dropping the selection would make the copies of this setting reset the
            # open list
            entries.append((current, self._describe(current)))
        return entries

    def _list_entries(self) -> None:
        """Fill the list with the current entries (when it opens)."""
        current = self.get()
        entries = self._just_read
        if entries is None:
            entries = self._current_entries()  # slow: the old entries stay meanwhile
        self.widget.blockSignals(True)
        self.widget.clear()
        self.widget.addItem(self.empty_text, "")
        for key, description in entries:
            self.widget.addItem(description, key)
            if key == current:
                self.widget.setCurrentIndex(self.widget.count() - 1)
        self.widget.blockSignals(False)


class RadioButtons(ValueWidget[Optional[int], QWidget]):
    """Exclusive choice; the value is the index of the checked button.

    Parameters
    ----------
    on_change
        Gets the index that the user chose.
    button_labels
        One text per button; required.
    rows
        1: the buttons wrap when the row is too narrow. More: a fixed table.
    columns
        Columns of the table; None: as many as the labels need.
    start_value
        Index checked at first; None: the first button.
    label
        Text next to the buttons.
    label_pos
        "left", "right", "top" or "bottom" of the control.
    restore_closed_state, trigger_on_restored_state
        See `ValueWidget`.
    """

    def __init__(
        self,
        on_change: Callable[[int | None], object] | None = None,
        button_labels: Sequence[object] | None = None,
        rows: int = 1,
        columns: int | None = None,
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

        self.button_labels = [str(elem) for elem in button_labels]
        self.rows = rows
        if columns is None:  # rounded up
            columns = max(1, -(-len(self.button_labels) // max(1, rows)))
        self.columns = columns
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

    def make_copy(self, label: str) -> RadioButtons:
        return RadioButtons(
            self.set_and_trigger,
            self.button_labels,
            self.rows,
            self.columns,
            self.get(),
            label,
        )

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

    def make_copy(self, label: str) -> RadioButtons:
        """Radio buttons with their names, as a copy has no `ChoiceHeader` above it."""
        return RadioButtons(
            lambda index: self.set_and_trigger(index or 0),
            self.choices,
            start_value=self.get(),
            label=label,
        )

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
