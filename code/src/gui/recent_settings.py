"""The sidebar's "Recently used" section: live copies of the last changed settings."""

from collections.abc import Callable
from functools import partial
from typing import TypeVar

from PySide6.QtCore import QEvent, QObject, QTimer
from PySide6.QtWidgets import QLabel, QWidget
from src.gui.qt_helpers import (
    Checkbox,
    CollapsibleSection,
    Dropdown,
    FloatSelector,
    GuiStateStore,
    IntSelector,
    RadioButtons,
    ValueWidget,
)


class RecentSettings(QObject):
    """Copies of the last ``count`` sidebar settings the user changed.

    A setting counts as used when it is clicked or typed into. Changing a copy changes
    the setting itself; the copies follow changes made elsewhere. The names are saved
    in the GUI state (``sidebar/recent_settings``).

    Parameters
    ----------
    gui_state
        Where the names are saved between runs.
    count
        How many settings are copied.
    """

    _STATE_KEY = "sidebar/recent_settings"

    def __init__(self, gui_state: GuiStateStore, count: int) -> None:
        super().__init__()
        self._gui_state = gui_state
        self._count = count
        self.section = CollapsibleSection(
            "Recently used",
            tooltip=f"The last {count} settings you changed. Changing a copy here "
            "changes the setting itself.",
        )
        self.empty_label = QLabel("Settings you change appear here.")
        self.empty_label.setWordWrap(True)
        self.section.add(self.empty_label)
        self.names = gui_state.string_list(self._STATE_KEY)[:count]
        # (copy, function that brings it up to date with its original)
        self._copies: list[tuple[QWidget, Callable[[], None]]] = []
        self._settings: dict[str, _Copyable] = {}
        self._sync_timer = QTimer(self)
        self._sync_timer.setInterval(300)
        self._sync_timer.timeout.connect(self._sync)
        self._sync_timer.start()

    @property
    def copies(self) -> list[QWidget]:
        return [copy for copy, _sync in self._copies]

    def watch(self, content: QWidget) -> None:
        """Copy and track the settings inside ``content`` (the sidebar's column)."""
        self._settings = {
            widget.objectName(): widget
            for widget in content.findChildren(QWidget)
            if isinstance(widget, _COPYABLE) and widget.objectName()
        }
        for widget in content.findChildren(QWidget):
            if not self.section.isAncestorOf(widget):
                widget.installEventFilter(self)
        self._rebuild()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if event.type() in (
            QEvent.Type.MouseButtonRelease,
            QEvent.Type.KeyRelease,
        ) and isinstance(watched, QWidget):
            self._note_used(watched)
        return False

    def _note_used(self, widget: QWidget) -> None:
        setting: QWidget | None = widget
        while setting is not None and not (
            isinstance(setting, _COPYABLE) and setting.objectName()
        ):
            setting = setting.parentWidget()
        if setting is None or self.section.isAncestorOf(setting):
            return
        name = setting.objectName()
        if self.names[:1] == [name]:
            return
        self.names = [name, *(n for n in self.names if n != name)][: self._count]
        if not self._gui_state.do_not_save_on_next_close:
            self._gui_state.setValue(self._STATE_KEY, self.names)
        QTimer.singleShot(0, self._rebuild)  # after the change itself

    def _rebuild(self) -> None:
        for copy, _sync in self._copies:
            self.section.content_layout.removeWidget(copy)
            copy.deleteLater()
        self._copies = []
        for name in self.names:
            original = self._settings.get(name)
            if original is None:
                continue  # e.g. a setting of an older version
            copy, sync = _copy_setting(original)
            copy.setToolTip(original.toolTip())
            self.section.add(copy)
            self._copies.append((copy, sync))
        self.empty_label.setVisible(not self._copies)
        self._sync()

    def _sync(self) -> None:
        """Copies follow changes made elsewhere (other copies, menus, the camera)."""
        if not self.section.isVisible():
            return
        for _copy, sync in self._copies:
            sync()


# --- Private helpers ---

_Copyable = Checkbox | FloatSelector | IntSelector | Dropdown | RadioButtons
_COPYABLE = (Checkbox, FloatSelector, IntSelector, Dropdown, RadioButtons)
_V = TypeVar("_V")
_W = TypeVar("_W", bound=QWidget)


def _copy_setting(original: _Copyable) -> tuple[QWidget, Callable[[], None]]:
    """A second control for ``original`` and a function that keeps it up to date.

    Changing the copy changes ``original`` (with its usual effects).
    """
    name = original.objectName().replace("_", " ").capitalize()
    label = original.label.text() if original.label else name
    if isinstance(original, Checkbox):
        check = Checkbox(original.set_and_trigger, label, restore_closed_state=False)
        return check, partial(_follow, check, original)
    if isinstance(original, Dropdown):
        dropdown = Dropdown(
            _dropdown_entries(original),
            original.set_and_trigger,
            label,
            restore_closed_state=False,
        )

        def sync_dropdown() -> None:
            entries = _dropdown_entries(original)
            if _dropdown_entries(dropdown) != entries:
                dropdown.set_values(entries)
            _follow(dropdown, original)

        return dropdown, sync_dropdown
    if isinstance(original, RadioButtons):
        radio = RadioButtons(
            original.set_and_trigger,
            original.button_labels,
            original.rows,
            original.columns,
            original.get(),
            label,
            restore_closed_state=False,
        )
        return radio, partial(_follow, radio, original)
    if isinstance(original, IntSelector):
        integer = IntSelector(
            original.set_and_trigger,
            original.get(),
            original.get_minimum(),
            original.get_maximum(),
            original.widget.singleStep(),
            label,
            restore_closed_state=False,
        )
        integer.widget.setSpecialValueText(original.widget.specialValueText())
        integer.widget.setSuffix(original.widget.suffix())

        def sync_integer() -> None:
            integer.set_minimum(original.get_minimum())
            integer.set_maximum(original.get_maximum())
            _follow(integer, original)

        return integer, sync_integer
    number = FloatSelector(
        original.set_and_trigger,
        original.get(),
        original.get_minimum(),
        original.get_maximum(),
        original.widget.singleStep(),
        original.widget.decimals(),
        label,
        restore_closed_state=False,
    )
    number.widget.setSpecialValueText(original.widget.specialValueText())
    number.widget.setSuffix(original.widget.suffix())

    def sync_number() -> None:
        if number.get_minimum() != original.get_minimum():
            number.set_minimum(original.get_minimum())
        if number.get_maximum() != original.get_maximum():
            number.set_maximum(original.get_maximum())
        _follow(number, original)

    return number, sync_number


def _follow(copy: ValueWidget[_V, _W], original: ValueWidget[_V, _W]) -> None:
    copy.setEnabled(original.isEnabled())
    value = original.get()
    if copy.get() != value:
        copy.set(value)


def _dropdown_entries(dropdown: Dropdown) -> list[str]:
    combo = dropdown.widget
    return [combo.itemText(index) for index in range(combo.count())]
