"""Rows of controls that move into menus when space is short."""

from __future__ import annotations

import functools
from collections.abc import Callable, Iterable

from PySide6.QtCore import QEvent, QObject, QSize, Qt, QTimer
from PySide6.QtGui import QAction, QResizeEvent
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QMenu,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QWidget,
)

from .base import literal_ampersands
from .buttons import Button
from .choices import Checkbox, Dropdown
from .number_fields import FloatSelector, IntSelector


class ButtonsOrMenu(QWidget):
    """Buttons side by side, or one button with them in its menu when space is short.

    In a ``ScrollingRow``, the row picks the form: buttons when all its controls fit.

    Parameters
    ----------
    title
        Text of the menu button.
    actions
        (label, callback, tooltip) per button, in order.
    """

    def __init__(
        self, title: str, actions: Iterable[tuple[str, Callable[[], object], str]]
    ) -> None:
        super().__init__()
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        # push buttons, like the other tab controls (tool buttons look different)
        self.menu_button = QPushButton(literal_ampersands(title))
        menu = QMenu(self.menu_button)
        menu.setToolTipsVisible(True)
        self.menu_button.setMenu(menu)
        layout.addWidget(self.menu_button)
        self.buttons: dict[str, QPushButton] = {}
        for label, callback, tooltip in actions:
            button = QPushButton()
            button.setText(label)
            button.setToolTip(tooltip)
            button.clicked.connect(lambda _checked=False, call=callback: call())
            layout.addWidget(button)
            button.hide()  # starts as a menu, see set_expanded
            self.buttons[label] = button
            action = menu.addAction(label, button.click)
            action.setToolTip(tooltip)

    def is_expanded(self) -> bool:
        return self.menu_button.isHidden()

    def set_expanded(self, expanded: bool) -> None:
        """Show the separate buttons (True) or the menu button (False)."""
        if expanded == self.is_expanded():
            return
        self.menu_button.setVisible(not expanded)
        for button in self.buttons.values():
            button.setVisible(expanded)

    def expanded_width(self) -> int:
        """Width with separate buttons (also while the menu button shows)."""
        layout = self.layout()
        spacing = layout.spacing() if layout is not None else 0
        widths = [button.sizeHint().width() for button in self.buttons.values()]
        return sum(widths) + spacing * max(0, len(widths) - 1)


class ScrollingRow(QScrollArea):
    """One compact row of controls that scrolls sideways when the space is too narrow.

    Parameters
    ----------
    align_right
        Push the controls to the right edge while they fit.
    spacing
        Gap between the controls [px].
    more_menu
        Offer hidden optional controls in a "More" menu at the end of the row.
    """

    def __init__(
        self, align_right: bool = False, spacing: int = 6, more_menu: bool = True
    ) -> None:
        super().__init__()
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setWidgetResizable(True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        content = self._content = QWidget()
        self.row = QHBoxLayout(content)
        self.row.setContentsMargins(0, 0, 0, 0)
        self.row.setSpacing(spacing)
        if align_right:
            self.row.addStretch()
        self.setWidget(content)
        content.installEventFilter(self)  # controls shown/hidden: fit the height again
        self._optional: list[QWidget] = []
        self._more_menu = more_menu
        self.more_button: QPushButton | None = None  # made for the first optional one

    def addWidget(self, widget: QWidget, *, optional: bool = False) -> None:
        """Add a control; an ``optional`` one hides while the row is too narrow.

        The last optional control hides first.
        """
        self.row.addWidget(widget)
        if optional:
            self._optional.append(widget)
            if self._more_menu and self.more_button is None:
                button = self.more_button = QPushButton("More")
                button.setToolTip("Controls without room in this row")
                menu = QMenu(button)
                menu.setToolTipsVisible(True)
                menu.aboutToShow.connect(lambda: self._fill_more_menu(menu))
                button.setMenu(menu)
                button.hide()
        if self.more_button is not None:  # stays behind the last control
            self.row.removeWidget(self.more_button)
            self.row.addWidget(self.more_button)

    def minimumSizeHint(self) -> QSize:
        return QSize(40, self._height())

    def sizeHint(self) -> QSize:
        return QSize(self._content.sizeHint().width(), self._height())

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if watched is self._content and event.type() == QEvent.Type.LayoutRequest:
            QTimer.singleShot(0, self._content, self._fit_height)  # if it still exists
        return super().eventFilter(watched, event)

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._fit_height()

    def _height(self) -> int:
        content = self._content
        height = content.sizeHint().height()
        if content.minimumWidth() > self.width():  # the scroll bar shows
            height += self.horizontalScrollBar().sizeHint().height()
        return height

    def _fit_height(self) -> None:
        content = self._content
        self._choose_button_forms()
        # scroll instead of squeezing the controls (labels would wrap and be cut)
        content.setMinimumWidth(self.row.sizeHint().width())
        height = self._height()
        if self.height() != height:
            self.setFixedHeight(height)

    def _choose_button_forms(self) -> None:
        """Separate buttons when the whole row fits with them, else menus.

        If the menus are not enough, optional controls hide.
        """
        groups = [
            group
            for group in self._content.findChildren(ButtonsOrMenu)
            if not group.isHidden()
        ]
        if not groups and not self._optional:
            return
        spacing = self.row.spacing()
        optional = [
            (widget, widget.sizeHint().width() + spacing) for widget in self._optional
        ]
        more = self.more_button
        more_width = 0 if more is None else more.sizeHint().width() + spacing
        # the row's width with every group expanded and every optional control,
        # whatever their current form
        needed = self.row.sizeHint().width() + sum(
            group.expanded_width() - group.sizeHint().width() for group in groups
        )
        needed += sum(width for widget, width in optional if widget.isHidden())
        if more is not None and not more.isHidden():
            needed -= more_width
        # Collapse the rightmost groups first, keeping earlier actions visible.
        for group in reversed(groups):
            expanded = needed <= self.width()
            if not expanded:
                needed -= group.expanded_width() - group.menu_button.sizeHint().width()
            group.set_expanded(expanded)
        if needed > self.width():
            needed += more_width
        for widget, width in reversed(optional):
            fits = needed <= self.width()
            widget.setVisible(fits)
            if not fits:
                needed -= width
        if more is not None:
            more.setVisible(any(widget.isHidden() for widget in self._optional))

    def _fill_more_menu(self, menu: QMenu) -> None:
        menu.clear()
        for widget in self._optional:
            if not widget.isHidden():
                continue
            if isinstance(widget, (Button, QPushButton)):
                button = widget.widget if isinstance(widget, Button) else widget
                action = menu.addAction(button.text(), button.click)
                action.setEnabled(button.isEnabled())
            elif isinstance(widget, (Checkbox, Dropdown, FloatSelector, IntSelector)):
                label = widget.label.text() if widget.label is not None else ""
                action = add_control_to_menu(menu, label or widget.toolTip(), widget)
                if isinstance(widget, (FloatSelector, IntSelector)):
                    action.setText(f"{label}: {widget.widget.text()}…")
            else:
                continue
            action.setToolTip(widget.toolTip())


def add_control_to_menu(
    menu: QMenu,
    label: str,
    control: Checkbox | Dropdown | IntSelector | FloatSelector,
) -> QAction:
    """Offer ``control`` in ``menu``: a check mark, a submenu or a dialog for numbers.

    Parameters
    ----------
    menu
        Gets the new entry.
    label
        Text of the entry.
    control
        The setting that the entry changes.
    """
    if isinstance(control, Checkbox):
        action = menu.addAction(label)
        action.setCheckable(True)
        action.setChecked(control.get())
        action.triggered.connect(control.set_and_trigger)
    elif isinstance(control, Dropdown):
        choices = menu.addMenu(label)
        action = choices.menuAction()
        box = control.widget
        for index in range(box.count()):
            choice = choices.addAction(box.itemText(index))
            choice.setCheckable(True)
            choice.setChecked(index == box.currentIndex())
            choice.triggered.connect(functools.partial(box.setCurrentIndex, index))
    else:
        action = menu.addAction(f"{label}…")
        action.triggered.connect(
            lambda: _edit_numeric_control(menu.parentWidget(), label, control)
        )
    action.setEnabled(control.isEnabled())
    return action


# --- Private helpers ---


def _edit_numeric_control(
    parent: QWidget | None, label: str, control: IntSelector | FloatSelector
) -> None:
    current, low, high = control.get(), control.get_minimum(), control.get_maximum()
    if isinstance(control, IntSelector) or control.widget.decimals() == 0:
        number, ok = QInputDialog.getInt(
            parent, label, label, int(current), int(low), int(high)
        )
        if ok:
            control.set_and_trigger(number)
        return
    value, ok = QInputDialog.getDouble(
        parent, label, label, current, low, high, control.widget.decimals()
    )
    if ok:
        control.set_and_trigger(value)
