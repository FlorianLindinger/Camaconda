"""The dock area beside the sidebar: tabbed panels that can be hidden, shown and dragged."""

from __future__ import annotations

from functools import partial

from PySide6.QtCore import (
    QByteArray,
    QCoreApplication,
    QEvent,
    QObject,
    QPoint,
    QPointF,
    QRect,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import QContextMenuEvent, QMouseEvent
from PySide6.QtWidgets import (
    QApplication,
    QDockWidget,
    QHBoxLayout,
    QLabel,
    QMenu,
    QStyle,
    QTabBar,
    QToolButton,
    QWidget,
)

from .layouts import DockArea


class DockWorkspace(DockArea):
    """Dock area embedded beside the sidebar."""

    #: the saved layout was restored (it also restores which panels are shown)
    layout_restored = Signal()

    def __init__(self) -> None:
        # made first: Qt sends layout requests from inside QMainWindow.__init__
        self._layout_timer = QTimer(singleShot=True, interval=0)
        self._saved_layout: QByteArray | bytes | None = None  # see restore_saved_state
        super().__init__()
        self._layout_timer.setParent(self)
        self._restore_timer = QTimer(self, singleShot=True, interval=0)
        self._restore_timer.timeout.connect(self._restore_layout)
        self._forget_layout_timer = QTimer(self, singleShot=True, interval=1000)
        self._forget_layout_timer.timeout.connect(self._forget_saved_layout)
        self._tab_press: tuple[QTabBar, QDockWidget] | None = None
        self._return_buttons: dict[QDockWidget, QToolButton] = {}
        self._dock_titles: dict[QDockWidget, QLabel] = {}
        #: hover text of each panel's tab
        self.tab_tooltips: dict[QDockWidget, str] = {}
        #: hidden by the app (e.g. a view that needs another mode): not offered to show
        self.mode_hidden: set[QDockWidget] = set()
        #: these keep their title bar as tabs, e.g. because it holds a control
        self.keeps_title_bar: set[QDockWidget] = set()
        self._tab_menu: QMenu | None = None
        # tabs shown before a press, newest last: a dragged-out tab leaves the one that
        # was shown before it, not Qt's right-hand neighbor
        self._tab_history: list[QDockWidget] = []
        self._watched_bars: set[QTabBar] = set()
        self._shown_before_press: tuple[QDockWidget | None, list[QDockWidget]] = (
            None,
            [],
        )
        # (dragged tab, tab to show once it is dropped, tabs shown before the drag)
        self._raise_after_drag: (
            tuple[QDockWidget, QDockWidget, list[QDockWidget]] | None
        ) = None
        # where the shown panels were before a drag: a dropped one splits their space
        self._settled_rects: dict[QDockWidget, QRect] = {}
        self._dropped: QDockWidget | None = None
        self.hidden_tabs_button = QToolButton(self)
        self.hidden_tabs_button.setObjectName("hidden_tabs_button")
        self.hidden_tabs_button.setAutoRaise(True)
        self.hidden_tabs_button.setPopupMode(
            QToolButton.ToolButtonPopupMode.InstantPopup
        )
        self.hidden_tabs_button.setToolTip("Show hidden tabs again")
        self._hidden_tabs_menu = QMenu(self.hidden_tabs_button)
        self._hidden_tabs_menu.aboutToShow.connect(self._fill_hidden_tabs_menu)
        self.hidden_tabs_button.setMenu(self._hidden_tabs_menu)
        self.hidden_tabs_button.hide()
        self._layout_timer.timeout.connect(self._refresh_tab_controls)
        self._layout_timer.start()

    def add_tab(
        self,
        name: str,
        title: str,
        widget: QWidget,
        *,
        tooltip: str = "",
        title_control: QWidget | None = None,
        area: Qt.DockWidgetArea | None = None,
    ) -> QDockWidget:
        """Add ``widget`` as a tab that can be moved, hidden and shown again.

        The tab that is shown stays in front; at the start this is the first one.

        Parameters
        ----------
        name
            Unique and fixed: the saved layout finds the tab by it.
        title
            Text of the tab, different from the other tabs.
        widget
            Its content.
        tooltip
            Hover text of the tab.
        title_control
            A control for the title bar, which then stays visible above the content.
        area
            Side to start at, e.g. ``Qt.DockWidgetArea.RightDockWidgetArea``: tabs with the
            same side are together. None: with the largest group of tabs.
        """
        if area is None:
            home = self._main_tab_group()
            dock = self.add_panel(name, title, widget)
        else:
            home = {
                panel
                for panel in self._return_buttons
                if self.dockWidgetArea(panel) == area
                and not _is_hidden_on_purpose(panel)
                and not panel.isFloating()
            }
            dock = self.add_panel(name, title, widget, area)
        first = next((panel for panel in self._return_buttons if panel in home), None)
        shown = next((d for d in home if not d.visibleRegion().isEmpty()), first)
        dock.setTitleBarWidget(self._make_title_bar(dock, title_control))
        if tooltip:
            self.tab_tooltips[dock] = tooltip
        if first is not None and shown is not None:
            self.tabifyDockWidget(first, dock)
            shown.raise_()
        return dock

    def watch_dock(self, dock: QDockWidget, button: QToolButton, title: QLabel) -> None:
        self._return_buttons[dock] = button
        self._dock_titles[dock] = title
        dock.visibilityChanged.connect(self._on_visibility_changed)
        dock.topLevelChanged.connect(partial(self._on_floating_changed, dock))

    def _make_title_bar(self, dock: QDockWidget, control: QWidget | None) -> QWidget:
        bar = QWidget(dock)
        layout = QHBoxLayout(bar)
        layout.setContentsMargins(4, 0, 4, 0)
        title = QLabel(dock.windowTitle())
        # the bar gets the mouse: Qt drags the panel by it
        title.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        dock.windowTitleChanged.connect(title.setText)
        layout.addWidget(title, 1)
        if control is not None:
            layout.addWidget(control)
            self.keeps_title_bar.add(dock)
        button = _ReturnButton(bar)
        button.setToolTip("Back to tabs")
        button.setAccessibleName("Back to tabs")
        button.setAutoRaise(True)
        button.clicked.connect(lambda: self.return_to_tabs(dock, show=False))
        button.hide()
        layout.addWidget(button)
        bar.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)

        def show_menu(position: QPoint) -> None:
            self.show_dock_menu(dock, bar.mapToGlobal(position))

        bar.customContextMenuRequested.connect(show_menu)
        self.watch_dock(dock, button, title)
        return bar

    def _on_floating_changed(self, dock: QDockWidget, floating: bool) -> None:
        self._dropped = None if floating else dock
        self._layout_timer.start()

    def _on_visibility_changed(self, _visible: bool) -> None:
        self._layout_timer.start()

    def return_to_tabs(self, dock: QDockWidget, *, show: bool = True) -> None:
        """Put ``dock`` into the main tabs; without ``show`` the shown tab stays."""
        home = self._main_tab_group() - {dock}
        shown = next((d for d in home if not d.visibleRegion().isEmpty()), None)
        if home:
            anchor = next(panel for panel in self._return_buttons if panel in home)
            self.tabifyDockWidget(anchor, dock)
        dock.setFloating(False)  # Qt leaves a floating panel in its own window
        dock.show()
        (dock if show or shown is None else shown).raise_()
        self._layout_timer.start()

    def hidden_docks(self) -> list[QDockWidget]:
        """Panels the user hid (their tab is gone until shown again)."""
        return [
            dock
            for dock in self._return_buttons
            if dock.isHidden() and dock not in self.mode_hidden
        ]

    def show_dock_menu(self, dock: QDockWidget | None, position: QPoint) -> None:
        """Right-click menu of a tab or title bar: hide it, show hidden panels."""
        menu = QMenu(self)
        if dock is not None:
            shown = [d for d in self._return_buttons if not d.isHidden()]
            hide = menu.addAction(
                f"Hide {dock.windowTitle()}", lambda: self._hide_dock(dock)
            )
            hide.setEnabled(len(shown) > 1)  # keep at least one panel
        hidden = menu.addMenu("Hidden tabs")
        self._add_show_actions(hidden)
        hidden.setEnabled(bool(self.hidden_docks()))
        if self.hidden_docks():
            menu.addAction("Show all tabs", self._show_all_docks)
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self._tab_menu = menu  # kept alive while it is open
        menu.popup(position)

    def get_saved_state(self) -> QByteArray:
        return self.saveState()

    def restore_saved_state(self, state: QByteArray | bytes) -> None:
        # At the start, a maximized window gets its full size only after this. Stretching
        # the panels would move their dividers, so resizes soon after restore them again.
        self._saved_layout = state
        self._restore_layout()
        self._forget_layout_timer.start()  # after the restore, which can take a second

    def _forget_saved_layout(self) -> None:
        self._saved_layout = None

    def _restore_layout(self) -> None:
        if self._saved_layout is None:
            return
        self.restoreState(self._saved_layout)
        self._dropped = None  # the restored sizes stay
        self._layout_timer.start()
        self.layout_restored.emit()

    def _main_tab_group(self) -> set[QDockWidget]:
        groups = (
            {dock, *self.tabifiedDockWidgets(dock)}
            for dock in self._return_buttons
            if not dock.isHidden()
        )
        return max(groups, key=len, default=set())

    def _refresh_tab_controls(self) -> None:
        for tab_bar in self.findChildren(
            QTabBar, options=Qt.FindChildOption.FindDirectChildrenOnly
        ):
            tab_bar.installEventFilter(self)
            for index in range(tab_bar.count()):
                dock = self._dock_titled(tab_bar.tabText(index))
                tip = self.tab_tooltips.get(dock, "") if dock is not None else ""
                if tab_bar.tabToolTip(index) != tip:
                    tab_bar.setTabToolTip(index, tip)
            if tab_bar not in self._watched_bars:
                self._watched_bars.add(tab_bar)
                tab_bar.currentChanged.connect(partial(self._note_shown_tab, tab_bar))
        if self._raise_after_drag is not None:
            self._show_tab_left_behind()
        self._settle_panels()
        self._update_hidden_tabs_button()
        home = self._main_tab_group()
        for dock, button in self._return_buttons.items():
            button.setVisible(dock not in home)
            tabbed = bool(self.tabifiedDockWidgets(dock))
            title = self._dock_titles[dock]
            title.setVisible(not tabbed)
            bar = title.parentWidget()
            if bar is None:
                continue
            compact = tabbed and dock in home and dock not in self.keeps_title_bar
            maximum = 0 if compact else 16777215
            if bar.maximumHeight() != maximum:
                bar.setMaximumHeight(maximum)

    def event(self, event: QEvent) -> bool:
        if event.type() in (QEvent.Type.LayoutRequest, QEvent.Type.Resize):
            self._layout_timer.start()
        if event.type() == QEvent.Type.Resize and self._saved_layout is not None:
            self._restore_timer.start()
            self._forget_layout_timer.start()
        return super().event(event)

    def _update_hidden_tabs_button(self) -> None:
        """ "Hidden tabs (N)" right after the main tabs while any tab is hidden."""
        button = self.hidden_tabs_button
        count = len(self.hidden_docks())
        button.setVisible(count > 0)
        if not count:
            return
        button.setText(f"Hidden tabs ({count})")
        button.adjustSize()
        x, y = self.width() - button.width() - 4, 2  # without tabs: top right
        bar = self._main_tab_bar()
        if bar is not None and bar.count():
            last = bar.tabRect(bar.count() - 1)
            corner = bar.mapTo(self, last.topRight())
            y = bar.mapTo(self, last.center()).y() - button.height() // 2
            x = min(x, corner.x() + 6)
        button.move(max(0, x), max(0, y))
        button.raise_()

    def _main_tab_bar(self) -> QTabBar | None:
        """The tab strip of the main tab group (most tabs), if it is shown."""
        home = self._main_tab_group()
        for bar in self.findChildren(
            QTabBar, options=Qt.FindChildOption.FindDirectChildrenOnly
        ):
            if bar.isVisible() and any(
                self._dock_titled(bar.tabText(index)) in home
                for index in range(bar.count())
            ):
                return bar
        return None

    def _fill_hidden_tabs_menu(self) -> None:
        menu = self._hidden_tabs_menu
        menu.clear()
        self._add_show_actions(menu)
        if len(self.hidden_docks()) > 1:
            menu.addSeparator()
            menu.addAction("Show all tabs", self._show_all_docks)

    def _add_show_actions(self, menu: QMenu) -> None:
        for panel in self.hidden_docks():
            menu.addAction(
                f"Show {panel.windowTitle()}", partial(self.return_to_tabs, panel)
            )

    def _dock_titled(self, title: str) -> QDockWidget | None:
        return next((d for d in self._return_buttons if d.windowTitle() == title), None)

    def _note_shown_tab(self, tab_bar: QTabBar, index: int) -> None:
        dock = self._dock_titled(tab_bar.tabText(index)) if index >= 0 else None
        if dock is None:
            return
        if dock in self._tab_history:
            self._tab_history.remove(dock)
        self._tab_history.append(dock)
        del self._tab_history[:-30]

    def _show_tab_left_behind(self) -> None:
        """After a tab was dragged out, show the tab that was shown before it."""
        assert self._raise_after_drag is not None
        dragged, before, history = self._raise_after_drag
        if dragged in self.tabifiedDockWidgets(before):
            # not out yet, or dropped back into the same tabs (then it stays in front)
            if QApplication.mouseButtons() == Qt.MouseButton.NoButton:
                self._raise_after_drag = None
            return
        self._raise_after_drag = None
        self._show_previous_tab(dragged, before, history)

    def _settle_panels(self) -> None:
        """Halve the space a dropped panel took a part of, then note all places."""
        if QApplication.mouseButtons() != Qt.MouseButton.NoButton:
            return  # during a drag the panels make room for the drop preview
        dropped, self._dropped = self._dropped, None
        if dropped is not None and not dropped.isFloating() and not dropped.isHidden():
            self._halve_space(dropped)
        self._settled_rects = {
            dock: dock.geometry()
            for dock in self._return_buttons
            if not dock.isFloating() and not dock.visibleRegion().isEmpty()
        }

    def _halve_space(self, dropped: QDockWidget) -> None:
        """Give ``dropped`` half of the panel it was dropped on, or of the whole area."""
        if self.tabifiedDockWidgets(dropped):
            return
        new = dropped.geometry()
        tolerance = 40  # [px] a tab strip and splitter handles
        # how much of each panel's former place it covers now
        covered = {
            dock: (shared := old.intersected(new)).width() * shared.height()
            for dock, old in self._settled_rects.items()
            if dock is not dropped and not dock.isHidden()
        }
        if not any(covered.values()):
            return
        for other in sorted(covered, key=covered.__getitem__, reverse=True):
            old = self._settled_rects[other]
            if not covered[other]:
                break
            if abs(old.height() - new.height()) <= tolerance:
                size, orientation = old.width(), Qt.Orientation.Horizontal
            elif abs(old.width() - new.width()) <= tolerance:
                size, orientation = old.height(), Qt.Orientation.Vertical
            else:
                continue
            self.resizeDocks([dropped, other], [size // 2] * 2, orientation)
            return
        # beside several panels: half of the whole area
        other = max(covered, key=covered.__getitem__)
        if new.height() > new.width():
            size, orientation = self.width(), Qt.Orientation.Horizontal
        else:
            size, orientation = self.height(), Qt.Orientation.Vertical
        self.resizeDocks([dropped, other], [size // 2] * 2, orientation)

    def _show_previous_tab(
        self, gone: QDockWidget, before: QDockWidget, history: list[QDockWidget]
    ) -> None:
        """Show ``before`` in place of ``gone``, with ``history`` as it was then."""
        if not before.isHidden() and self.tabifiedDockWidgets(before):
            before.raise_()
        # Qt may have shown a neighbor of the tab that went: the user didn't choose it
        self._tab_history = [d for d in history if d not in (gone, before)] + [before]

    def eventFilter(self, tab_bar: QObject, event: QEvent) -> bool:
        if isinstance(tab_bar, QTabBar):
            kind = event.type()
            if isinstance(event, QContextMenuEvent):
                index = tab_bar.tabAt(event.pos())
                title = tab_bar.tabText(index) if index >= 0 else ""
                dock = next(
                    (d for d in self._return_buttons if d.windowTitle() == title), None
                )
                self.show_dock_menu(dock, event.globalPos())
                return True
            if not isinstance(event, QMouseEvent):
                return super().eventFilter(tab_bar, event)
            if (
                kind == QEvent.Type.MouseButtonPress
                and event.button() == Qt.MouseButton.LeftButton
            ):
                index = tab_bar.tabAt(event.position().toPoint())
                title = tab_bar.tabText(index) if index >= 0 else ""
                dock = next(
                    (
                        dock
                        for dock in self._return_buttons
                        if dock.windowTitle() == title
                        and self.tabifiedDockWidgets(dock)
                    ),
                    None,
                )
                self._tab_press = (tab_bar, dock) if dock is not None else None
                # before Qt makes the pressed tab current
                shown = self._dock_titled(tab_bar.tabText(tab_bar.currentIndex()))
                self._shown_before_press = (shown, list(self._tab_history))
            elif kind == QEvent.Type.MouseButtonRelease:
                self._tab_press = None
            elif (
                kind == QEvent.Type.MouseMove
                and self._tab_press
                and event.buttons() & Qt.MouseButton.LeftButton
            ):
                bar, dock = self._tab_press
                margin = QApplication.startDragDistance()
                if bar is tab_bar and not bar.rect().adjusted(
                    -margin, -margin, margin, margin
                ).contains(event.position().toPoint()):
                    self._tab_press = None
                    self._start_dock_drag(bar, dock, event)
                    return True
        return super().eventFilter(tab_bar, event)

    def _hide_dock(self, dock: QDockWidget) -> None:
        group, history = self.tabifiedDockWidgets(dock), list(self._tab_history)
        before = next((d for d in reversed(history) if d in group), None)
        if before is not None:  # first: Qt would show a neighbor of a hidden tab
            self._show_previous_tab(dock, before, history)
        dock.hide()
        self._layout_timer.start()

    def _show_all_docks(self) -> None:
        for dock in self.hidden_docks():
            self.return_to_tabs(dock)

    def _start_dock_drag(
        self, bar: QTabBar, dock: QDockWidget, move: QMouseEvent
    ) -> None:
        group = set(self.tabifiedDockWidgets(dock))
        shown, history = self._shown_before_press
        candidates = [shown, *reversed(history)] if shown is not dock else []
        candidates += [d for d in reversed(history) if d is not dock]
        before = next((d for d in candidates if d is not None and d in group), None)
        if before is not None:
            self._raise_after_drag = (dock, before, history)
        release = QMouseEvent(
            QEvent.Type.MouseButtonRelease,
            move.position(),
            move.globalPosition(),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.NoButton,
            move.modifiers(),
        )
        QCoreApplication.sendEvent(bar, release)
        dock.raise_()
        # Qt only starts a dock drag on the title bar, sized by its size hint: unfold a
        # folded (tabbed) one with its label; _refresh_tab_controls folds it again.
        title_bar = dock.titleBarWidget()
        if title_bar is None:
            return
        if title_bar.maximumHeight() == 0:
            title_bar.setMaximumHeight(16777215)
            self._dock_titles[dock].show()
            layout = dock.layout()
            if layout is not None:
                layout.setGeometry(dock.rect())
        # Hand the gesture to Qt's native title-bar drag, including its docking preview.
        local = QPointF(title_bar.geometry().topLeft()) + QPointF(8, 6)
        press = QMouseEvent(
            QEvent.Type.MouseButtonPress,
            local,
            dock.mapToGlobal(local),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            move.modifiers(),
        )
        QCoreApplication.sendEvent(dock, press)
        motion = QMouseEvent(
            QEvent.Type.MouseMove,
            dock.mapFromGlobal(move.globalPosition()),
            move.globalPosition(),
            Qt.MouseButton.NoButton,
            Qt.MouseButton.LeftButton,
            move.modifiers(),
        )
        QCoreApplication.sendEvent(dock, motion)


# --- Private helpers ---


def _is_hidden_on_purpose(panel: QDockWidget) -> bool:
    """False for a new panel, which Qt shows a moment later."""
    explicit = Qt.WidgetAttribute.WA_WState_ExplicitShowHide
    return panel.isHidden() and panel.testAttribute(explicit)


class _ReturnButton(QToolButton):
    """Puts a panel back to the tabs; its icon fits the light or dark theme."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self._update_icon()

    def changeEvent(self, event: QEvent) -> None:
        super().changeEvent(event)
        if event.type() in (QEvent.Type.PaletteChange, QEvent.Type.StyleChange):
            self._update_icon()

    def _update_icon(self) -> None:
        icon = QStyle.StandardPixmap.SP_TitleBarMinButton
        self.setIcon(self.style().standardIcon(icon))
