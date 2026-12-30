"""The settings column: foldable sections and a search."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import TYPE_CHECKING

from PySide6.QtCore import (
    QEasingCurve,
    QEvent,
    QObject,
    QPoint,
    QPropertyAnimation,
    Qt,
    QTimer,
    QVariantAnimation,
)
from PySide6.QtGui import QIcon, QPainter, QPixmap, QWheelEvent
from PySide6.QtWidgets import (
    QAbstractButton,
    QAbstractSpinBox,
    QApplication,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLayout,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QSplitter,
    QToolButton,
    QVBoxLayout,
    QWidget,
)
from shiboken6 import isValid

from .base import ValueWidget, animations_enabled, literal_ampersands
from .choices import ChoiceHeader, ChoiceRow
from .terminal import OutputTerminal

if TYPE_CHECKING:
    from .windows import SidebarWindow

_NO_MAXIMUM = 16777215  # Qt's QWIDGETSIZE_MAX


class CollapsibleSection(ValueWidget[bool, QToolButton]):
    """Titled group of widgets that folds away with a click. ``get()`` = expanded.

    Parameters
    ----------
    title
        Text of the header; the search finds the group by it.
    *widgets
        The settings in the group, also other groups.
    expanded
        Open at first.
    tooltip
        Hover text of the header.
    foldable
        Let also a small group in another group fold. By default, one of at most
        `FIXED_MAX_ENTRIES` entries stays open: folding it saves no room.
    """

    FIXED_MAX_ENTRIES = 3
    SLIDE_MS = 120

    def __init__(
        self,
        title: str,
        *widgets: QWidget | QLayout,
        expanded: bool = True,
        tooltip: str | None = None,
        foldable: bool = False,
    ) -> None:
        super().__init__(trigger_on_restored_state=False)
        self.setObjectName(f"section_{title}")
        self._foldable = foldable  # stays foldable however few entries it has
        self.title = title
        self.toggle = QToolButton()
        self.toggle.setText(literal_ampersands(title))
        self.toggle.setCheckable(True)
        self.toggle.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self._style_header(nested=False)
        self.toggle.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )
        if tooltip:
            self.toggle.setToolTip(tooltip)
        self.toggle.toggled.connect(self._apply_expanded)
        self.toggle.clicked.connect(self._on_clicked)
        self._slide: QVariantAnimation | None = None  # made when first needed
        self.widget = self.toggle
        self.fixed = False  # always open, see the class docstring
        self.content = QWidget()
        self.content.setObjectName("section_content")
        self.content_layout = QVBoxLayout(self.content)
        self.content_layout.setContentsMargins(6, 0, 0, 2)
        self.content_layout.setSpacing(2)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        layout.addWidget(self.toggle)
        layout.addWidget(self.content)
        self.add(*widgets)
        self.set(expanded)

    def add(self, *widgets: QWidget | QLayout) -> None:
        for widget in widgets:
            if isinstance(widget, CollapsibleSection):
                widget._nest()
            if isinstance(widget, QWidget):
                self.content_layout.addWidget(widget)
            else:
                self.content_layout.addLayout(widget)

    def set(self, value: bool | int | str) -> None:
        # saved values can also be numbers or text
        expanded = (
            value.lower() in ("true", "1") if isinstance(value, str) else bool(value)
        )
        if self.fixed:
            expanded = True
        self.toggle.setChecked(expanded)
        self._apply_expanded(expanded)

    def get(self) -> bool:
        return self.fixed or self.toggle.isChecked()

    def _nest(self) -> None:
        """Style as a group inside another section; few entries stay open."""
        self._style_header(nested=True)
        # a line along the left edge shows which settings belong to the group
        self.content.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.content.setStyleSheet(
            "QWidget#section_content { border-left: 2px solid palette(mid); }"
        )
        self.content_layout.setContentsMargins(8, 2, 0, 4)
        if self._foldable or self.content_layout.count() > self.FIXED_MAX_ENTRIES:
            return
        self.fixed = True
        self.set(True)
        self.toggle.setCheckable(False)
        self.toggle.setArrowType(Qt.ArrowType.NoArrow)
        self.toggle.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        self.toggle.setStyleSheet(
            "QToolButton { background: transparent; color: palette(window-text); "
            "border: none; font-weight: 600; padding: 4px 0 0 0; text-align: left; }"
        )

    def _style_header(self, *, nested: bool) -> None:
        background = "window" if nested else "midlight"
        weight = 500 if nested else 700
        self.toggle.setStyleSheet(
            f"QToolButton {{ background: palette({background}); color: palette(window-text); "
            f"border: 1px solid palette(mid); border-radius: 3px; font-weight: {weight}; "
            "padding: 2px 5px; text-align: left; }"
            "QToolButton:hover { background: palette(highlight); "
            "color: palette(highlighted-text); }"
        )

    def _apply_expanded(self, expanded: bool) -> None:
        self._end_slide()
        if not self.fixed:
            self.toggle.setArrowType(
                Qt.ArrowType.DownArrow if expanded else Qt.ArrowType.RightArrow
            )
        self.content.setVisible(expanded)

    def _on_clicked(self) -> None:
        if self.fixed:
            return
        expanded = self.toggle.isChecked()
        if animations_enabled() and self.isVisible():
            self._start_slide(expanded)
        elif expanded:
            # once the opened content has its size
            QTimer.singleShot(0, self, self._scroll_into_view)

    def _start_slide(self, expanded: bool) -> None:
        """Uncover the content from the top, or cover it again."""
        self.content.show()
        width = self.width()
        height = self.content_layout.totalHeightForWidth(width)
        if height < 0:  # nothing in it wraps
            height = self.content_layout.totalSizeHint().height()
        # the entries keep their places meanwhile instead of being squeezed
        self.content.resize(width, height)
        self.content_layout.activate()
        self.content_layout.setEnabled(False)
        if self._slide is None:
            self._slide = QVariantAnimation(self)
            self._slide.setDuration(self.SLIDE_MS)
            self._slide.setEasingCurve(QEasingCurve.Type.OutCubic)
            self._slide.valueChanged.connect(self._show_slide)
            self._slide.finished.connect(self._end_slide)
        self._slide.setStartValue(0 if expanded else height)
        self._slide.setEndValue(height if expanded else 0)
        self._show_slide(self._slide.startValue())
        self._slide.start()

    def _show_slide(self, height: int) -> None:
        if self.content_layout.isEnabled():
            return  # ended meanwhile
        self.content.setFixedHeight(height)
        if self.toggle.isChecked():
            self._scroll_into_view()

    def _end_slide(self) -> None:
        if self.content_layout.isEnabled():
            return
        self.content_layout.setEnabled(True)
        if self._slide is not None:
            self._slide.stop()
        self.content.setMinimumHeight(0)
        self.content.setMaximumHeight(_NO_MAXIMUM)
        self.content.setVisible(self.get())
        self.content_layout.activate()

    def _scroll_into_view(self) -> None:
        """Scroll down to show the start of the opened content if it is out of sight."""
        area = self.parentWidget()
        while area is not None and not isinstance(area, QScrollArea):
            area = area.parentWidget()
        if area is None or not self.content.isVisible():
            return
        viewport = area.viewport()
        top = self.content.mapTo(viewport, QPoint(0, 0)).y()
        # a little is enough to see that it opened: the header stays near the mouse
        shown = min(self.content.height(), round(0.4 * viewport.height()))
        bar = area.verticalScrollBar()
        bar.setValue(bar.value() + max(0, top + shown - viewport.height()))


class Sidebar(QScrollArea):
    """Scrollable settings column with a search box above it (``search``).

    ``SidebarWindow`` makes one; add settings with ``add``.

    Parameters
    ----------
    window
        The window it belongs to.
    expanded_state
        Shown at first.
    start_width, max_width, minimum_width
        Widths [px].
    button_label
        Text of the button that hides and shows it; None: a drawn menu symbol.
    spacing
        Gap between the settings [px].
    """

    _wheel_controls = (QComboBox, QAbstractSpinBox, QSlider)
    WHEEL_SPEED = 0.8  # of Qt's default scroll step per wheel notch
    SCROLL_TIME_MS = 130  # to glide to the place a wheel notch scrolls to

    def __init__(
        self,
        window: SidebarWindow,
        expanded_state: bool = True,
        start_width: int = 200,
        max_width: int = 400,
        button_label: str | None = None,
        spacing: int = 4,
        minimum_width: int = 50,
    ) -> None:
        super().__init__()

        self._add_line_before_next_add = False
        self._drag_edge: QWidget | None = None  # see collapse_by_dragging

        self.setMinimumWidth(minimum_width)

        self._window = window

        self._widget = QWidget()

        self._layout = QVBoxLayout()
        self._layout.setSpacing(spacing)
        self._layout.setContentsMargins(4, 4, 4, 4)
        self._layout.addStretch(10)
        self._stretch_at_end = True

        self._widget.setLayout(self._layout)
        self.setWidget(self._widget)
        self.setWidgetResizable(True)
        bar = self.verticalScrollBar()
        bar.setSingleStep(max(1, round(bar.singleStep() * self.WHEEL_SPEED)))
        self._scrolling = QPropertyAnimation(bar, b"value", self)
        self._scrolling.setDuration(self.SCROLL_TIME_MS)
        self._scrolling.setEasingCurve(QEasingCurve.Type.OutCubic)

        # search box: stays above the scrolling settings
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search settings")
        self.search.setClearButtonEnabled(True)
        self.search.setToolTip(
            "Shows only the settings whose name or tooltip contains all typed words"
        )
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(150)
        self._search_timer.timeout.connect(
            lambda: self._filter_settings(self.search.text())
        )
        self.search.textChanged.connect(self._schedule_search)
        self._search_hidden: set[QWidget] = set()
        self._search_expanded: dict[CollapsibleSection, bool] = {}
        self._unsearched: tuple[QWidget, ...] = ()

        # Toggle button
        self.toggle_button = (
            _MenuButton() if button_label is None else QPushButton(button_label)
        )
        self.toggle_button.setFixedSize(30, 30)
        self.toggle_button.clicked.connect(self.toggle_expanded)

        self.column = QWidget()
        self.column_layout = QVBoxLayout(self.column)
        self.column_layout.setContentsMargins(0, 0, 0, 0)
        self.column_layout.addWidget(self.search)
        self.column_layout.addWidget(self, 1)
        self.column.setMaximumWidth(max_width)  # wider only spreads the settings out
        if not expanded_state:  # showing it before it has a parent would open a window
            self.column.hide()
        self._expanded_width = start_width  # also remembered while hidden
        QTimer.singleShot(0, self, self._set_start_width)

    @property
    def parent_splitter(self) -> QSplitter:
        return self._window.sidebar_main_splitter

    def set_expanded_state(self, expanded_state: bool) -> None:
        if expanded_state == self.is_expanded():
            return
        if not expanded_state:
            self._expanded_width = self.get_expanded_width()
        self.column.setVisible(expanded_state)
        if expanded_state:
            self.set_width(self._expanded_width)

    def collapse_by_dragging(self) -> None:
        """Hide the sidebar when its edge is dragged below half its minimum width."""
        splitter = self.parent_splitter
        splitter.setCollapsible(0, True)  # Qt snaps it to zero width there
        self._drag_edge = splitter.handle(1)
        self._drag_edge.installEventFilter(self)

    def toggle_expanded(self, *_signal_args: object) -> None:
        self.set_expanded_state(not self.is_expanded())

    def is_expanded(self) -> bool:
        return not self.column.isHidden()

    def set_width(self, width: int) -> None:
        # a width of 0 was saved while the sidebar was hidden
        width = self._expanded_width = width or self._expanded_width
        total_frame_width = sum(self.parent_splitter.sizes())
        self.parent_splitter.setSizes([width, max(1, total_frame_width - width)])

    def set_expanded_width(self, width: int) -> None:
        self.set_width(width)

    def get_expanded_width(self) -> int:
        return self.parent_splitter.sizes()[0] or self._expanded_width

    def add_line(self, height: int = 2) -> None:
        divider = QFrame()
        divider.setFixedHeight(height)
        divider.setStyleSheet("background-color: palette(mid); border: none;")
        self._layout.insertWidget(self._layout.count() - self._stretch_at_end, divider)

    def wheelEvent(self, event: QWheelEvent) -> None:
        notches = event.angleDelta().y() / 120
        if not notches.is_integer() or not notches or not event.pixelDelta().isNull():
            super().wheelEvent(event)  # touchpads already scroll in small steps
            return
        bar = self.verticalScrollBar()
        gliding = self._scrolling.state() == QPropertyAnimation.State.Running
        start = self._scrolling.endValue() if gliding else bar.value()
        step = bar.singleStep() * QApplication.wheelScrollLines()
        target = min(bar.maximum(), max(bar.minimum(), start - round(notches * step)))
        self._scrolling.stop()
        self._scrolling.setStartValue(bar.value())
        self._scrolling.setEndValue(target)
        self._scrolling.start()
        event.accept()

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        if isinstance(event, QWheelEvent) and isinstance(obj, self._wheel_controls):
            self.wheelEvent(event)
            return True
        if obj is self._drag_edge:
            if event.type() == QEvent.Type.MouseButtonPress:
                self._expanded_width = self.get_expanded_width()
            elif (
                event.type() == QEvent.Type.MouseButtonRelease
                and not self.parent_splitter.sizes()[0]
            ):
                # after the handle's own release: hiding the sidebar hides the handle
                QTimer.singleShot(0, self, lambda: self.set_expanded_state(False))
        return super().eventFilter(obj, event)

    def add(
        self, *widgets_or_layouts: QWidget | QLayout, line_after: bool = True
    ) -> None:
        """Add settings to the end of the column; ``line_after`` puts a divider after."""
        if self._add_line_before_next_add:
            self.add_line()
        # add elements
        for elem in widgets_or_layouts:
            if isinstance(elem, QWidget):
                if isinstance(elem, OutputTerminal):
                    stretch = self._layout.takeAt(self._layout.count() - 1)
                    del stretch
                    self._stretch_at_end = False
                elif not isinstance(elem, CollapsibleSection):
                    elem.setMaximumHeight(elem.sizeHint().height())
                self._layout.insertWidget(
                    self._layout.count() - self._stretch_at_end, elem
                )
            elif isinstance(elem, (QHBoxLayout, QVBoxLayout)):
                self._layout.insertLayout(
                    self._layout.count() - self._stretch_at_end, elem
                )
        for control in self._widget.findChildren(QWidget):
            if isinstance(control, self._wheel_controls):
                control.installEventFilter(self)
        # add line on next add
        self._add_line_before_next_add = line_after

    def set_section_order(self, sections: Sequence[QWidget]) -> None:
        for section in sections:
            self._layout.removeWidget(section)
        for index, section in enumerate(sections):
            self._layout.insertWidget(index, section)

    def _set_start_width(self) -> None:
        self.set_width(self._expanded_width)

    def set_unsearched(self, *sections: QWidget) -> None:
        """Leave out ``sections`` while searching, e.g. copies of other settings."""
        self._unsearched = sections

    def _schedule_search(self, text: str) -> None:
        if text.strip():
            self._search_timer.start()
        else:
            # Closing the window clears the search just before saving the layout.
            self._search_timer.stop()
            self._filter_settings("")

    def _filter_settings(self, text: str) -> None:
        words = text.casefold().split()
        hidden: set[QWidget] = set()
        expanded: set[CollapsibleSection] = set()
        if words:
            for index in range(self._layout.count()):
                item = self._layout.itemAt(index)
                section = item.widget() if item is not None else None
                if not isinstance(section, CollapsibleSection):
                    continue
                if section.isHidden() and section not in self._search_hidden:
                    continue
                if section in self._unsearched or not self._filter_section(
                    section, words, False, hidden, expanded
                ):
                    hidden.add(section)

        # Revealing the entire sidebar between queries lays out hundreds of widgets.
        # Collapse groups before restoring their rows, and open only matching groups.
        for widget in hidden - self._search_hidden:
            widget.hide()
        for section in self._search_expanded.keys() - expanded:
            original = self._search_expanded.pop(section)
            if isValid(section):
                section.set(original)
        for widget in self._search_hidden - hidden:
            if isValid(widget):  # copies of settings may have been replaced
                widget.show()
        self._search_hidden = hidden
        for section in expanded:
            self._search_expanded.setdefault(section, section.get())
            if not section.get():
                section.set(True)
        if words:
            self._scrolling.stop()
            self.verticalScrollBar().setValue(0)

    def _filter_section(
        self,
        section: CollapsibleSection,
        words: list[str],
        title_matched: bool,
        hidden: set[QWidget],
        expanded: set[CollapsibleSection],
    ) -> bool:
        """Collect the rows to hide and groups to expand. Return whether any matched."""
        title_matched = title_matched or _matches_words(section.title, words)
        found = False
        header: ChoiceHeader | None = None  # the column titles of the rows below it
        layout = section.content_layout
        for index in range(layout.count()):
            item = layout.itemAt(index)
            child = item.widget() if item is not None else None
            if child is None or (child.isHidden() and child not in self._search_hidden):
                continue  # hidden by the app (e.g. the other unit): leave it
            if isinstance(child, ChoiceHeader):
                header = child
            if isinstance(child, CollapsibleSection):
                matched = self._filter_section(
                    child, words, title_matched, hidden, expanded
                )
            else:
                matched = title_matched or _matches_words(_search_text(child), words)
            if not matched:
                hidden.add(child)
            elif isinstance(child, ChoiceRow) and header is not None:
                hidden.discard(header)  # a matching row keeps its column titles
            found = found or matched
        if found:
            expanded.add(section)
        return found


# --- Private helpers ---


class _MenuButton(QPushButton):
    """Three lines in the text color of the theme.

    Drawn, as the first character that is missing in the Windows font makes Windows load its
    replacement fonts, which delays the start by about 0.3 s.
    """

    def __init__(self) -> None:
        super().__init__()
        self._update_icon()

    def changeEvent(self, event: QEvent) -> None:
        super().changeEvent(event)
        if event.type() in (QEvent.Type.PaletteChange, QEvent.Type.StyleChange):
            self._update_icon()

    def _update_icon(self) -> None:
        pixmap = QPixmap(64, 64)  # 4 times the shown size: sharp on every screen
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        for y in (16, 32, 48):  # multiples of 4: whole pixels at the shown size
            painter.fillRect(12, y, 40, 4, self.palette().buttonText())
        painter.end()
        self.setIcon(QIcon(pixmap))


def _search_text(widget: QWidget) -> str:
    """Label, button, tooltip texts and the setting name of ``widget`` (for search)."""
    parts = [widget.toolTip(), widget.objectName().replace("_", " ")]
    for item in (widget, *widget.findChildren(QWidget)):
        if isinstance(item, (QLabel, QAbstractButton)):
            parts.append(item.text())
        if item is not widget:
            parts.append(item.toolTip())
    return " ".join(parts)


def _matches_words(text: str, words: Iterable[str]) -> bool:
    folded = text.replace("&", "").casefold()
    return all(word in folded for word in words)
