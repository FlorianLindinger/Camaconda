"""The high power and disconnected warning over the top of the panels."""

from collections.abc import Collection

from PySide6.QtCore import QEvent, QObject, QPoint, QRect, Qt
from PySide6.QtGui import QRegion, QWindow
from PySide6.QtWidgets import QDockWidget, QLabel, QMainWindow, QTabBar


class WarningBanner(QObject):
    """Draws the window's banner over all panels, just below their tabs.

    Nothing moves when it appears, and the mouse reaches the panels below it.

    Parameters
    ----------
    banner
        The label to show there; its visibility and text are set elsewhere.
    workspace
        The area with the panels.
    docks
        The panels in ``workspace``.
    """

    _PLACING_EVENTS = (
        QEvent.Type.Resize,
        QEvent.Type.Move,
        QEvent.Type.Show,
        QEvent.Type.Hide,
    )

    def __init__(
        self, banner: QLabel, workspace: QMainWindow, docks: Collection[QDockWidget]
    ) -> None:
        super().__init__(banner)
        self._banner = banner
        self._workspace = workspace
        self._docks = docks
        # beside the workspace, not in it: raising a panel there would cover the banner
        area = workspace.parentWidget()
        assert area is not None
        old_area = banner.parentWidget()
        old_layout = old_area.layout() if old_area is not None else None
        if old_layout is not None:
            old_layout.removeWidget(banner)
        banner.setParent(area)
        banner.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        banner.hide()
        self._window: QWindow | None = None
        for watched in (banner, workspace, *docks):
            watched.installEventFilter(self)

    def cut_out_of(self, window: QWindow) -> None:
        """Leave the banner's strip out of ``window``, a panel's own system window.

        The system draws such a window (the 3D view) over everything in the main window.
        """
        self._window = window
        window.installEventFilter(self)
        self._cut_window()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if event.type() in self._PLACING_EVENTS:
            if watched is self._window:
                self._cut_window()
            elif watched is not self._banner or event.type() == QEvent.Type.Show:
                self._place()
            elif event.type() == QEvent.Type.Hide:
                self._cut_window()
        return super().eventFilter(watched, event)

    def _place(self) -> None:
        if self._banner.isHidden():
            return
        area = self._workspace.geometry()
        height = self._banner.sizeHint().height()
        self._banner.setGeometry(
            area.x(), area.y() + self._panels_top(), area.width(), height
        )
        self._banner.raise_()
        self._cut_window()

    def _cut_window(self) -> None:
        window = self._window
        if window is None:
            return
        whole = QRect(QPoint(), window.size())
        strip = QRect(
            window.mapFromGlobal(self._banner.mapToGlobal(QPoint())),
            self._banner.size(),
        ).intersected(whole)
        covered = not self._banner.isHidden() and not strip.isEmpty()
        # an empty mask shows the whole window
        window.setMask(QRegion(whole).subtracted(strip) if covered else QRegion())

    def _panels_top(self) -> int:
        """Where the contents of the upper panels start, below tabs and titles."""
        tabs_bottom = max(
            (
                bar.geometry().bottom() + 1
                for bar in self._workspace.findChildren(
                    QTabBar, options=Qt.FindChildOption.FindDirectChildrenOnly
                )
                if bar.isVisible() and bar.y() <= 0
            ),
            default=0,
        )
        return max(
            (
                dock.y() + dock.widget().y()
                for dock in self._docks
                if dock.isVisible()
                and not dock.isFloating()
                and not dock.visibleRegion().isEmpty()
                and dock.y() <= tabs_bottom
            ),
            default=tabs_bottom,
        )
