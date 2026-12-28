"""A text field that remembers its value."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QSignalBlocker
from PySide6.QtWidgets import QLineEdit

from .base import ValueWidget, place_label


class TextField(ValueWidget[str, QLineEdit]):
    """One line of text that commits on Enter or focus change, as the number fields do.

    Parameters
    ----------
    on_change
        Gets the text after the user changed it.
    start_value
        The text at first.
    label
        Text next to the field.
    label_pos
        "left", "right", "top" or "bottom" of the field.
    placeholder_text
        Shown while the field is empty.
    restore_closed_state, trigger_on_restored_state
        See `ValueWidget`.
    """

    def __init__(
        self,
        on_change: Callable[[str], object] | None = None,
        start_value: str = "",
        label: str = "",
        label_pos: str = "left",
        placeholder_text: str = "",
        restore_closed_state: bool = True,
        trigger_on_restored_state: bool = True,
    ) -> None:
        super().__init__(
            restore_closed_state=restore_closed_state,
            trigger_on_restored_state=trigger_on_restored_state,
        )
        self.trigger_function = on_change
        self.widget = QLineEdit()
        self.widget.setPlaceholderText(placeholder_text)
        self._committed = ""
        self.set(start_value)
        self.widget.editingFinished.connect(self._commit)
        self.label = place_label(self, self.widget, label, label_pos)

    def set(self, value: str) -> None:
        blocker = QSignalBlocker(self.widget)
        self.widget.setText(value)
        del blocker
        self._committed = self.get()

    def get(self) -> str:
        return self.widget.text()

    def is_being_edited(self) -> bool:
        return self.get() != self._committed

    def make_copy(self, label: str) -> TextField:
        return TextField(
            self.set_and_trigger,
            self.get(),
            label,
            placeholder_text=self.widget.placeholderText(),
        )

    def _commit(self) -> None:
        # Qt also reports the end of editing if nothing was changed
        if self.get() != self._committed:
            self._committed = self.get()
            self.trigger()
