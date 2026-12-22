"""The sidebar's "Important" and "Recently used" sections: live copies of settings."""

from collections.abc import Callable
from functools import partial
from typing import TypeVar

from PySide6.QtCore import QEvent, QObject, QSignalBlocker, Qt, QTimer
from PySide6.QtWidgets import QApplication, QLabel, QVBoxLayout, QWidget
from src.gui.per_camera import copy_hover_text
from src.gui.widgets.base import ValueWidget
from src.gui.widgets.buttons import Button
from src.gui.widgets.choices import Checkbox, Dropdown, RadioButtons, SourceDropdown
from src.gui.widgets.number_fields import FloatSelector, IntSelector
from src.gui.widgets.sidebar import CollapsibleSection
from src.gui.widgets.state_store import GuiStateStore


class RecentSettings(QObject):
    """Copies of the last ``count`` sidebar settings the user changed.

    A setting counts as used once the user changed its value. Changing a copy changes
    the setting itself; the copies follow changes made elsewhere. The names are saved
    in the GUI state (``sidebar/recent_settings``).

    Parameters
    ----------
    gui_state
        Where the names are saved between runs.
    count
        How many settings are copied; ``set_count`` changes it.
    keep
        How many names are remembered, so a larger count shows older ones again.
    """

    _STATE_KEY = "sidebar/recent_settings"

    def __init__(self, gui_state: GuiStateStore, count: int, keep: int) -> None:
        super().__init__()
        self._gui_state = gui_state
        self._count = count
        self._keep = max(keep, count)
        self.section = CollapsibleSection("Recently used")
        self._set_tooltip()
        self.empty_label = QLabel("Settings you change appear here.")
        self.empty_label.setWordWrap(True)
        self.section.add(self.empty_label)
        self.names = gui_state.string_list(self._STATE_KEY)[: self._keep]
        # (copy, function that brings it up to date with its original)
        self._copies: list[tuple[QWidget, Callable[[], None]]] = []
        self._rows: list[QWidget] = []  # each copy below the name of its group
        self._settings: dict[str, _Copyable] = {}
        # settings being clicked or typed into -> their value before that
        self._touched: dict[str, object] = {}
        self._sync_timer = QTimer(self.section)  # stops when the section is deleted
        self._sync_timer.setInterval(300)
        self._sync_timer.timeout.connect(self._note_changes)
        self._sync_timer.timeout.connect(self._sync)
        self._sync_timer.start()

    @property
    def copies(self) -> list[QWidget]:
        return [copy for copy, _sync in self._copies]

    def set_count(self, count: int) -> None:
        """Show copies of the last ``count`` changed settings."""
        if count == self._count:
            return
        self._count = count
        self._keep = max(self._keep, count)
        self._set_tooltip()
        self._rebuild()

    def watch(self, content: QWidget) -> None:
        """Copy and track the settings inside ``content`` (the sidebar's column)."""
        self._settings = {
            widget.objectName(): widget
            for widget in content.findChildren(QWidget)
            if isinstance(widget, _COPYABLE) and widget.objectName()
        }
        # Only editable settings can enter the list. Skip layout and paint events
        # from unrelated widgets, especially when expanding or filtering sections.
        for setting in self._settings.values():
            setting.installEventFilter(self)
            for child in setting.findChildren(QWidget):
                child.installEventFilter(self)
        self._rebuild()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        kind = event.type()
        if isinstance(watched, QWidget):
            if kind in (QEvent.Type.MouseButtonPress, QEvent.Type.KeyPress):
                self._note_touched(watched)
            elif kind in (QEvent.Type.MouseButtonRelease, QEvent.Type.KeyRelease):
                QTimer.singleShot(0, self._note_changes)  # after the change itself
        return False

    def _note_touched(self, widget: QWidget) -> None:
        setting: QWidget | None = widget
        while setting is not None and not (
            isinstance(setting, _COPYABLE) and setting.objectName()
        ):
            setting = setting.parentWidget()
        if isinstance(setting, _COPYABLE) and not self.section.isAncestorOf(setting):
            self._touched.setdefault(setting.objectName(), setting.get())

    def _note_changes(self) -> None:
        """List the touched settings whose value changed, e.g. on leaving a field."""
        focused = QApplication.focusWidget()
        busy = (
            QApplication.mouseButtons() != Qt.MouseButton.NoButton
            or QApplication.activePopupWidget() is not None  # an open dropdown
        )
        for name, before in list(self._touched.items()):
            setting = self._settings.get(name)
            if setting is not None and setting.get() != before:
                self._note_used(name)
            elif setting is not None and (
                busy or (focused is not None and setting.isAncestorOf(focused))
            ):
                continue  # may still change
            del self._touched[name]

    def _note_used(self, name: str) -> None:
        if self.names[:1] == [name]:
            return
        self.names = [name, *(n for n in self.names if n != name)][: self._keep]
        if not self._gui_state.do_not_save_on_next_close:
            self._gui_state.setValue(self._STATE_KEY, self.names)
        self._rebuild()

    def _rebuild(self) -> None:
        for row in self._rows:
            self.section.content_layout.removeWidget(row)
            row.deleteLater()
        self._rows = []
        self._copies = []
        for name in self.names:
            if len(self._copies) >= self._count:
                break
            original = self._settings.get(name)
            if original is None:
                continue  # e.g. a setting of an older version
            copy, sync = _copy_setting(original)
            copy_hover_text(original, copy)
            row = _with_group_caption(copy, _group_path(original))
            self.section.add(row)
            self._rows.append(row)
            self._copies.append((copy, sync))
        self.empty_label.setVisible(not self._copies)
        self._sync()

    def _set_tooltip(self) -> None:
        self.section.toggle.setToolTip(
            f"The last {self._count} settings you changed (count: Advanced). "
            "Changing a copy here changes the setting itself."
        )

    def _sync(self) -> None:
        """Copies follow changes made elsewhere (other copies, menus, the camera)."""
        if not self.section.isVisible():
            return
        for _copy, sync in self._copies:
            sync()


class ImportantSettings(QObject):
    """Copies of chosen sidebar settings, on top of the sidebar.

    Changing a copy changes the setting itself; the copies follow changes made
    elsewhere. The chosen names are saved in the GUI state (``sidebar/important``).

    Parameters
    ----------
    gui_state
        Where the choice is saved between runs.
    defaults
        Object names of the settings shown until the user chooses others.
    """

    _STATE_KEY = "sidebar/important"

    def __init__(self, gui_state: GuiStateStore, defaults: list[str]) -> None:
        super().__init__()
        self._gui_state = gui_state
        self.section = CollapsibleSection(
            "Important",
            tooltip="Settings you need often, copied from the sections below. "
            "Choose them under Advanced → Interface → Important settings.",
        )
        saved = gui_state.value(self._STATE_KEY)
        self.names = (
            gui_state.string_list(self._STATE_KEY) if saved is not None else defaults
        )
        self._copies: list[tuple[QWidget, Callable[[], None]]] = []
        self._rows: list[QWidget] = []
        self._settings: dict[str, _Important] = {}
        self._hidden: frozenset[str] = frozenset()
        self._sync_timer = QTimer(self.section)  # stops when the section is deleted
        self._sync_timer.setInterval(300)
        self._sync_timer.timeout.connect(self._sync)
        self._sync_timer.start()

    @property
    def copies(self) -> list[QWidget]:
        return [copy for copy, _sync in self._copies]

    def set_hidden(self, names: frozenset[str]) -> None:
        """Leave out these chosen settings (e.g. those the bars show already)."""
        if names != self._hidden:
            self._hidden = names
            self._rebuild()

    def watch(self, content: QWidget) -> None:
        """Find the settings inside ``content`` (the sidebar's column) by name."""
        self._settings = {
            widget.objectName(): widget
            for widget in content.findChildren(QWidget)
            if isinstance(widget, _IMPORTANT)
            and widget.objectName()
            and not self.section.isAncestorOf(widget)
        }
        self._rebuild()

    def labels(self) -> dict[str, str]:
        """Object name -> "Section › Setting" of every setting that can be chosen."""
        return {
            name: " › ".join(
                filter(None, (_group_path(widget), _setting_label(widget)))
            )
            for name, widget in self._settings.items()
        }

    def set_names(self, names: list[str]) -> None:
        """Show copies of these settings, in this order."""
        self.names = list(names)
        if not self._gui_state.do_not_save_on_next_close:
            self._gui_state.setValue(self._STATE_KEY, self.names)
        self._rebuild()

    def _rebuild(self) -> None:
        for row in self._rows:
            self.section.content_layout.removeWidget(row)
            row.deleteLater()
        self._rows = []
        self._copies = []
        for name in self.names:
            original = self._settings.get(name)
            if original is None or name in self._hidden:
                continue  # e.g. a setting of an older version, or one on a bar
            copy, sync = _copy_important(original)
            copy_hover_text(original, copy)
            self.section.add(copy)
            self._rows.append(copy)
            self._copies.append((copy, sync))
        self.section.setVisible(bool(self._copies))
        self._sync()

    def _sync(self) -> None:
        if not self.section.isVisible():
            return
        for _copy, sync in self._copies:
            sync()


# --- Private helpers ---

_Copyable = Checkbox | FloatSelector | IntSelector | Dropdown | RadioButtons
_COPYABLE = (Checkbox, FloatSelector, IntSelector, Dropdown, RadioButtons)
#: the Important section also copies the camera choice and buttons
_Important = _Copyable | SourceDropdown | Button
_IMPORTANT = (*_COPYABLE, SourceDropdown, Button)
_V = TypeVar("_V")
_W = TypeVar("_W", bound=QWidget)


def _copy_setting(original: _Copyable) -> tuple[QWidget, Callable[[], None]]:
    """A second control for ``original`` and a function that keeps it up to date.

    Changing the copy changes ``original`` (with its usual effects).
    """
    label = _setting_label(original)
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
        significant_digits=original.significant_digits,
    )
    number.widget.setSpecialValueText(original.widget.specialValueText())
    number.widget.setSuffix(original.widget.suffix())
    if original.has_step_buttons:
        number.add_step_buttons(original.step_by)

    def sync_number() -> None:
        with QSignalBlocker(number.widget):
            if number.widget.decimals() != original.widget.decimals():
                number.widget.setDecimals(original.widget.decimals())
                number.widget.setSingleStep(original.widget.singleStep())
            if number.get_minimum() != original.get_minimum():
                number.set_minimum(original.get_minimum())
            if number.get_maximum() != original.get_maximum():
                number.set_maximum(original.get_maximum())
        if number.label is not None and number.label.text() != _setting_label(original):
            number.label.setText(_setting_label(original))
        _follow(number, original)

    return number, sync_number


def _copy_important(original: _Important) -> tuple[QWidget, Callable[[], None]]:
    """Like `_copy_setting`, also for the camera choice and buttons."""
    if isinstance(original, Button):
        button = Button(original.widget.click, original.widget.text())

        def sync_button() -> None:
            source, target = original.widget, button.widget
            target.setEnabled(source.isEnabled())
            if target.text() != source.text():
                target.setText(source.text())
            if target.styleSheet() != source.styleSheet():
                target.setStyleSheet(source.styleSheet())

        return button, sync_button
    if isinstance(original, SourceDropdown):
        source = SourceDropdown(
            original.list_function,
            original.set_and_trigger,
            original.empty_text,
            describe=original.describe,
        )
        source.on_open = original.on_open
        return source, partial(_follow, source, original)
    return _copy_setting(original)


def _setting_label(setting: _Important) -> str:
    """The label a setting shows, else its object name in words."""
    if setting.label is not None and setting.label.text():
        return setting.label.text()
    return setting.objectName().replace("_", " ").capitalize()


def _group_path(widget: QWidget) -> str:
    """Titles of the sidebar sections around ``widget``, outermost first."""
    titles = []
    parent = widget.parentWidget()
    while parent is not None:
        if isinstance(parent, CollapsibleSection):
            titles.append(parent.title)
        parent = parent.parentWidget()
    return " › ".join(reversed(titles))


def _with_group_caption(copy: QWidget, group: str) -> QWidget:
    """``copy`` below a small grey line naming the section it comes from."""
    row = QWidget()
    layout = QVBoxLayout(row)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(0)
    if group:
        caption = QLabel(group)
        caption.setEnabled(False)  # grey: a hint, not a control
        font = caption.font()
        font.setPointSizeF(font.pointSizeF() * 0.85)
        caption.setFont(font)
        layout.addWidget(caption)
    layout.addWidget(copy)
    return row


def _follow(copy: ValueWidget[_V, _W], original: ValueWidget[_V, _W]) -> None:
    copy.setEnabled(original.isEnabled())
    value = original.get()
    if copy.get() != value:
        copy.set(value)


def _dropdown_entries(dropdown: Dropdown) -> list[str]:
    combo = dropdown.widget
    return [combo.itemText(index) for index in range(combo.count())]
