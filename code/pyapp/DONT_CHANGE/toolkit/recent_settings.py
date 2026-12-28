"""Copies of settings on top of the sidebar: the last used ones, and those the user chose."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from typing import TYPE_CHECKING, Any, Union

from PySide6.QtCore import QEvent, QObject, Qt, QTimer
from PySide6.QtWidgets import (
    QAbstractButton,
    QApplication,
    QLabel,
    QVBoxLayout,
    QWidget,
)
from shiboken6 import isValid

from .base import ValueWidget
from .buttons import Button
from .item_order import edit_item_order
from .sidebar import CollapsibleSection

if TYPE_CHECKING:
    from .state_store import GuiStateStore


class RecentSettings(QObject):
    """Sidebar section "Recently used": copies of the settings the user changed last.

    ``SidebarWindow(recent_settings=5)`` makes one. Changing a copy changes the setting itself, and
    the copies follow it. Only settings with an ``objectName`` can be listed.

    Parameters
    ----------
    gui_state
        Where the names of the settings are saved.
    count
        How many are shown; ``set_count`` changes it.
    """

    KEPT_NAMES = 20  # at least: a larger count shows older ones again
    _STATE_KEY = "sidebar/recent_settings"

    def __init__(self, gui_state: GuiStateStore, count: int = 5) -> None:
        super().__init__()
        self._gui_state = gui_state
        self._count = count
        self.names = gui_state.string_list(self._STATE_KEY)
        self.section = CollapsibleSection("Recently used")
        self._set_tooltip()
        self.empty_label = QLabel("Settings you change appear here.")
        self.empty_label.setWordWrap(True)
        self.section.add(self.empty_label)
        #: Called with each setting and its new copy, e.g. to add a symbol.
        self.on_copy: Callable[[QWidget, QWidget], object] | None = None
        self._copies = _Copies(self.section, self._copied)
        self._copies.timer.timeout.connect(self._note_changes)
        self._settings: dict[str, _Setting] = {}
        # settings being clicked or typed into -> their value before that
        self._touched: dict[str, object] = {}

    @property
    def copies(self) -> list[QWidget]:
        return self._copies.widgets()

    def set_count(self, count: int) -> None:
        self._count = count
        self._set_tooltip()
        self._rebuild()

    def watch(self, content: QWidget) -> None:
        """Find the settings in ``content``; call it again after adding some while the app runs."""
        self._settings = {
            name: setting
            for name, setting in _settings_in(content).items()
            if isinstance(setting, ValueWidget)
        }
        for setting in self._settings.values():
            for widget in (setting, *setting.findChildren(QWidget)):
                widget.installEventFilter(self)  # does nothing if it has it already
        self._rebuild()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        kind = event.type()
        if kind in (QEvent.Type.MouseButtonPress, QEvent.Type.KeyPress):
            self._note_touched(watched)
        elif kind in (QEvent.Type.MouseButtonRelease, QEvent.Type.KeyRelease):
            QTimer.singleShot(0, self, self._note_changes)  # after the change itself
        return False

    def _note_touched(self, touched: QObject) -> None:
        item: QObject | None = touched
        while item is not None:
            name = item.objectName()
            if isinstance(item, ValueWidget) and self._settings.get(name) is item:
                self._touched.setdefault(name, item.get())
                return
            item = item.parent()

    def _note_changes(self) -> None:
        """List the touched settings whose value changed, e.g. on leaving a field."""
        focused = QApplication.focusWidget()
        busy = (
            QApplication.mouseButtons() != Qt.MouseButton.NoButton
            or QApplication.activePopupWidget() is not None  # an open list
            or QApplication.activeModalWidget() is not None  # e.g. to choose a file
        )
        for name, before in list(self._touched.items()):
            setting = self._settings.get(name)
            if isinstance(setting, ValueWidget) and isValid(setting):
                if setting.is_being_edited():
                    continue
                if setting.get() != before:
                    self._note_used(name)
                elif busy or (focused is not None and setting.isAncestorOf(focused)):
                    continue  # may still change
            del self._touched[name]

    def _note_used(self, name: str) -> None:
        if self.names[:1] == [name]:
            return
        names = [name, *(other for other in self.names if other != name)]
        self.names = names[: max(self.KEPT_NAMES, self._count)]
        _save_names(self._gui_state, self._STATE_KEY, self.names)
        self._rebuild()

    def _rebuild(self) -> None:
        # a name without a setting is e.g. from an older version of the app
        found = [self._settings[name] for name in self.names if name in self._settings]
        self._copies.show(found[: self._count], captions=True)
        self.empty_label.setVisible(not self._copies.widgets())

    def _copied(self, setting: QWidget, copy: QWidget) -> None:
        if self.on_copy is not None:
            self.on_copy(setting, copy)

    def _set_tooltip(self) -> None:
        self.section.toggle.setToolTip(
            f"The last {self._count} settings you changed. "
            "Changing a copy here changes the setting itself."
        )


class ImportantSettings(QObject):
    """Sidebar section "Important": copies of the settings and buttons the user chose.

    ``SidebarWindow(important_settings=["gain"])`` makes one. Changing a copy changes the setting
    itself, and the copies follow it. Only settings with an ``objectName`` can be chosen.

    Parameters
    ----------
    gui_state
        Where the choice is saved.
    defaults
        Object names of the settings shown until the user chooses others.
    """

    _STATE_KEY = "sidebar/important"

    def __init__(self, gui_state: GuiStateStore, defaults: Iterable[str] = ()) -> None:
        super().__init__()
        self._gui_state = gui_state
        self.names = gui_state.string_list(self._STATE_KEY, list(defaults))
        #: Opens `choose`. Hide it if your app calls that elsewhere, e.g. from a menu: the
        #: section is then hidden too while it has no copies.
        self.choose_button = Button(
            self.choose,
            "Choose settings…",
            tooltip="Choose which settings are copied here, and their order",
        )
        self.section = CollapsibleSection(
            "Important",
            tooltip="Copies of the settings you need often. "
            "Changing a copy here changes the setting itself.",
        )
        #: Called with each setting and its new copy, e.g. to add a symbol.
        self.on_copy: Callable[[QWidget, QWidget], object] | None = None
        self._copies = _Copies(self.section, self._copied)
        self.section.add(self.choose_button)
        self._settings: dict[str, _Setting] = {}
        self._left_out: frozenset[str] = frozenset()

    @property
    def copies(self) -> list[QWidget]:
        return self._copies.widgets()

    def watch(self, content: QWidget) -> None:
        """Find the settings in ``content``; call it again after adding some while the app runs."""
        self._settings = _settings_in(content)
        self._rebuild()

    def set_names(self, names: Iterable[str]) -> None:
        """Show copies of the settings with these object names, in this order."""
        self.names = list(names)
        _save_names(self._gui_state, self._STATE_KEY, self.names)
        self._rebuild()

    def leave_out(self, names: Iterable[str]) -> None:
        """Show no copies of these settings, e.g. because a bar shows them. They stay chosen."""
        left_out = frozenset(names)
        if left_out != self._left_out:
            self._left_out = left_out
            self._rebuild()

    def labels(self) -> dict[str, str]:
        """Object name -> "Section › Setting" of every setting that can be chosen."""
        return {
            name: " › ".join(filter(None, (_group_path(setting), _label(setting))))
            for name, setting in self._settings.items()
            if isValid(setting)
        }

    def choose(self) -> None:
        """Let the user choose and order the settings in a dialog."""
        labels = self.labels()
        chosen = [name for name in self.names if name in labels]
        order = [*chosen, *(name for name in labels if name not in chosen)]
        names = edit_item_order(
            self.section, "Important settings", labels, order, checked=chosen
        )
        if names is not None:
            self.set_names(names)

    def _copied(self, setting: QWidget, copy: QWidget) -> None:
        if self.on_copy is not None:
            self.on_copy(setting, copy)

    def _rebuild(self) -> None:
        self._copies.show(
            [
                self._settings[name]
                for name in self.names
                if name in self._settings and name not in self._left_out
            ]
        )
        self.section.setVisible(
            bool(self._copies.widgets()) or not self.choose_button.isHidden()
        )


# --- Private helpers ---

_Setting = Union[ValueWidget[Any, Any], Button]


class _Copies:
    """The copies of some settings in ``section``, kept up to date while they are visible."""

    INTERVAL_MS = (
        300  # `set` of a setting sends no signal, so the copies look for changes
    )

    def __init__(
        self,
        section: CollapsibleSection,
        on_copy: Callable[[QWidget, QWidget], object],
    ) -> None:
        self._section = section
        self._on_copy = on_copy
        self._pairs: list[tuple[_Setting, _Setting]] = []  # (setting, copy)
        self._rows: list[QWidget] = []
        self.timer = QTimer(section, interval=self.INTERVAL_MS)  # ends with the section
        self.timer.timeout.connect(self._refresh)
        self.timer.start()

    def widgets(self) -> list[QWidget]:
        return [copy for _setting, copy in self._pairs]

    def show(self, settings: Sequence[_Setting], *, captions: bool = False) -> None:
        """Replace the copies. ``captions``: name the group that each comes from."""
        layout = self._section.content_layout
        for row in self._rows:
            layout.removeWidget(row)
            row.hide()
            row.deleteLater()
        self._rows.clear()
        self._pairs.clear()
        for setting in settings:
            copy = setting.make_copy(_label(setting)) if isValid(setting) else None
            if copy is None:
                continue
            if isinstance(copy, ValueWidget):
                copy.restore_closed_state = False  # the setting itself is saved
            self._on_copy(setting, copy)
            self._pairs.append((setting, copy))
            row = _with_caption(copy, _group_path(setting)) if captions else copy
            layout.insertWidget(len(self._rows), row)
            self._rows.append(row)
        self._refresh(force=True)

    def _refresh(self, *, force: bool = False) -> None:
        if force or self._section.content.isVisible():
            for setting, copy in self._pairs:
                if isValid(setting):
                    setting.refresh_copy(copy)
                else:
                    copy.setEnabled(False)  # the app deleted the setting


def _settings_in(content: QWidget) -> dict[str, _Setting]:
    """The settings with a name that can be copied, by name."""
    return {
        widget.objectName(): widget
        for widget in content.findChildren(QWidget)
        if widget.objectName()
        and (
            isinstance(widget, Button)
            or (
                isinstance(widget, ValueWidget)
                and type(widget).make_copy is not ValueWidget.make_copy
            )
        )
    }


def _save_names(gui_state: GuiStateStore, key: str, names: list[str]) -> None:
    if not gui_state.do_not_save_on_next_close:  # set by a reset
        gui_state.setValue(key, names)


def _label(setting: _Setting) -> str:
    """The text a setting shows, else its object name in words."""
    if setting.label is not None and setting.label.text():
        return setting.label.text()
    control = setting.widget
    if isinstance(control, QAbstractButton) and control.text():
        return control.text()
    return setting.objectName().replace("_", " ").capitalize()


def _group_path(widget: QWidget) -> str:
    """Titles of the sidebar sections around ``widget``, outermost first."""
    titles: list[str] = []
    parent = widget.parentWidget()
    while parent is not None:
        if isinstance(parent, CollapsibleSection):
            titles.append(parent.title)
        parent = parent.parentWidget()
    return " › ".join(reversed(titles))


def _with_caption(copy: QWidget, group: str) -> QWidget:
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
