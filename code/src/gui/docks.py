"""The dock area beside the sidebar: tabbed panels that can be hidden, shown and dragged."""

from PySide6.QtCore import (
    QByteArray,
    QCoreApplication,
    QEvent,
    QObject,
    QPoint,
    QPointF,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import QContextMenuEvent, QMouseEvent
from PySide6.QtWidgets import (
    QApplication,
    QDockWidget,
    QLabel,
    QMenu,
    QTabBar,
    QToolButton,
)
from src.gui.qt_helpers import DockArea


class DockWorkspace(DockArea):
    """Dock area embedded beside the sidebar."""

    #: the saved layout was restored (it also restores which panels are shown)
    layout_restored = Signal()

    def __init__(self) -> None:
        # made first: Qt sends layout requests from inside QMainWindow.__init__
        self._layout_timer = QTimer(singleShot=True, interval=0)
        super().__init__()
        self._layout_timer.setParent(self)
        self._tab_press: tuple[QTabBar, QDockWidget] | None = None
        self._return_buttons: dict[QDockWidget, QToolButton] = {}
        self._dock_titles: dict[QDockWidget, QLabel] = {}
        #: hidden by the app (e.g. ROI View outside ROI mode): not offered to show
        self.mode_hidden: set[QDockWidget] = set()
        self._tab_menu: QMenu | None = None
        self._layout_timer.timeout.connect(self._refresh_tab_controls)
        self._layout_timer.start()

    def watch_dock(self, dock: QDockWidget, button: QToolButton, title: QLabel) -> None:
        self._return_buttons[dock] = button
        self._dock_titles[dock] = title
        dock.visibilityChanged.connect(self._on_visibility_changed)

    def _on_visibility_changed(self, _visible: bool) -> None:
        self._layout_timer.start()

    def return_to_tabs(self, dock: QDockWidget) -> None:
        home = self._main_tab_group() - {dock}
        if home:
            anchor = next(panel for panel in self._return_buttons if panel in home)
            self.tabifyDockWidget(anchor, dock)
        dock.show()
        dock.raise_()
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
        for panel in self.hidden_docks():
            hidden.addAction(
                f"Show {panel.windowTitle()}",
                lambda panel=panel: self.return_to_tabs(panel),
            )
        hidden.setEnabled(bool(self.hidden_docks()))
        if self.hidden_docks():
            menu.addAction("Show all tabs", self._show_all_docks)
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self._tab_menu = menu  # kept alive while it is open
        menu.popup(position)

    def get_saved_state(self) -> QByteArray:
        return self.saveState()

    def restore_saved_state(self, state: QByteArray | bytes) -> None:
        self.restoreState(state)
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
        home = self._main_tab_group()
        for dock, button in self._return_buttons.items():
            button.setVisible(dock not in home)
            tabbed = bool(self.tabifiedDockWidgets(dock))
            title = self._dock_titles[dock]
            title.setVisible(not tabbed)
            bar = title.parentWidget()
            if bar is None:
                continue
            compact = tabbed and dock in home and dock.objectName() != "view_roi"
            maximum = 0 if compact else 16777215
            if bar.maximumHeight() != maximum:
                bar.setMaximumHeight(maximum)

    def event(self, event: QEvent) -> bool:
        if event.type() == QEvent.Type.LayoutRequest:
            self._layout_timer.start()
        return super().event(event)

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
        dock.hide()
        self._layout_timer.start()

    def _show_all_docks(self) -> None:
        for dock in self.hidden_docks():
            self.return_to_tabs(dock)

    def _start_dock_drag(
        self, bar: QTabBar, dock: QDockWidget, move: QMouseEvent
    ) -> None:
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
