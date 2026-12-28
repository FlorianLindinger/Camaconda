"""Main window with a settings sidebar; ``SidebarWindow`` is the usual start of an app."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from pathlib import Path
from typing import ClassVar

from PySide6.QtCore import QEvent, Qt, QTimer
from PySide6.QtGui import QCloseEvent, QFont, QIcon, QPalette
from PySide6.QtWidgets import (
    QAbstractButton,
    QApplication,
    QBoxLayout,
    QCheckBox,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QProxyStyle,
    QRadioButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from .base import refresh_widget_style
from .recent_settings import ImportantSettings, RecentSettings
from .saved_profile import SavedProfile
from .sidebar import Sidebar
from .splitters import horizontal_splitter, vertical_splitter
from .state_store import GuiStateStore
from .terminal import OutputTerminal
from .threads import LoopThread


class SidebarWindow(QMainWindow):
    """Main window with a collapsible settings sidebar, a title bar and a main area.

    Subclasses add settings with ``self.sidebar.add(widget, ...)`` and may replace
    ``self.title_widget`` and ``self.main_widget``, or add a ``self.bottom_widget``. Widget states are saved on close and
    restored on start (see ``GuiStateStore``). A subclass ``closeEvent`` must call
    ``super().closeEvent(event)``.

    Parameters
    ----------
    title
        Window title.
    icon_path
        Window icon file; None keeps Qt's default.
    default_width, default_height
        Size before a saved geometry is restored [px].
    default_sidebar_width
        Sidebar width before a saved one is restored [px].
    sidebar_max_width
        Widest the sidebar gets [px].
    default_sidebar_expanded_state
        Show the sidebar at the first start.
    open_profile
        Opens the profile with the saved widget states (see ``GuiStateStore``). None:
        nothing is saved.
    add_output_terminal
        Show printed messages below the sidebar.
    recent_settings
        Show copies of this many last changed settings on top of the sidebar; 0: none.
    important_settings
        Show copies of the settings with these object names on top of the sidebar, until the user
        chooses others; ``[]`` starts with none, None leaves out the section.
    """

    state_store_type: ClassVar[type[GuiStateStore]] = GuiStateStore

    def __init__(
        self,
        title: str = "",
        icon_path: str | Path | None = None,
        default_width: float = 1920 / 2,
        default_height: float = 1080 / 2,
        default_sidebar_width: int = 200,
        sidebar_max_width: int = 400,
        default_sidebar_expanded_state: bool = True,
        open_profile: Callable[[], SavedProfile | None] | None = None,
        add_output_terminal: bool = True,
        recent_settings: int = 0,
        important_settings: Iterable[str] | None = None,
    ) -> None:
        # Qt sends theme and layout events from inside __init__ already
        self._theme_event_types = {
            QEvent.Type.ThemeChange,
            QEvent.Type.ApplicationPaletteChange,
            QEvent.Type.PaletteChange,
        }
        self._theme_refresh_pending = False
        self._title_widget: QWidget | None = None
        self._bottom_widget: QWidget | None = None
        super().__init__()
        self._styled_palette = self.palette()  # the colors the widgets are made with
        self.resize(int(default_width), int(default_height))

        self.gui_state = self.state_store_type(open_profile or _no_profile, self)
        # restore after the subclass __init__, once its widgets exist
        QTimer.singleShot(0, self.gui_state.restore_state)
        QTimer.singleShot(0, self, self.watch_settings)

        self.setWindowTitle(title)
        if icon_path is not None:
            self.setWindowIcon(QIcon(str(icon_path)))
        self.threads: list[LoopThread] = []  # stopped on close
        self.output_terminal: OutputTerminal | None = None

        # --- banner (hidden by default) ---
        self.top_banner = QLabel()
        self.top_banner.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.top_banner.setContentsMargins(0, 0, 0, 0)
        self.top_banner.setWordWrap(False)
        self.top_banner.setMinimumWidth(0)
        self.top_banner.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )
        font = QFont(self.top_banner.font())
        font.setBold(True)
        font.setPointSize(28)
        self.top_banner.setFont(font)
        self.top_banner.setMinimumHeight(84)
        self.top_banner.hide()
        self.set_banner_colors("#ff0000", "#ffffff")

        # --- sidebar, title bar and main area ---
        self.sidebar = Sidebar(
            self,
            expanded_state=default_sidebar_expanded_state,
            start_width=default_sidebar_width,
            max_width=sidebar_max_width,
        )
        self.recent_settings: RecentSettings | None = None
        self.important_settings: ImportantSettings | None = None
        copies: list[QWidget] = []
        if important_settings is not None:
            self.important_settings = ImportantSettings(
                self.gui_state, important_settings
            )
            copies.append(self.important_settings.section)
        if recent_settings:
            self.recent_settings = RecentSettings(self.gui_state, recent_settings)
            copies.append(self.recent_settings.section)
        if copies:
            self.sidebar.add(*copies)
            self.sidebar.set_unsearched(*copies)

        # title bar: sidebar toggle button (no stretch) + title widget (stretch 1)
        self.title_bar_layout = QHBoxLayout()
        self.title_bar_layout.setSpacing(0)
        self.title_bar_layout.setContentsMargins(0, 0, 0, 0)
        self.title_bar_layout.addWidget(self.sidebar.toggle_button, 0)
        placeholder = QLabel("Change by setting self.title_widget (QWidget)")
        placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.title_widget = placeholder

        placeholder = QLabel("Change by setting self.main_widget (QWidget)")
        placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._main_widget: QWidget = placeholder
        main_area = QWidget()
        self.main_area_layout = QVBoxLayout(main_area)
        self.main_area_layout.setSpacing(0)
        self.main_area_layout.setContentsMargins(0, 0, 0, 0)
        # the banner sits above the main area only: showing it never moves the sidebar
        self.main_area_layout.addWidget(self.top_banner)
        self.main_area_layout.addWidget(self._main_widget, 1)

        # sidebar | everything else
        self.sidebar_main_splitter = horizontal_splitter()
        self.sidebar_main_splitter.setObjectName("sidebar_main_splitter")
        self.sidebar_main_splitter.addWidget(self.sidebar.column)
        self.sidebar_main_splitter.addWidget(main_area)
        self.sidebar_main_splitter.setStretchFactor(0, 0)
        self.sidebar_main_splitter.setStretchFactor(1, 1)
        self.sidebar_main_splitter.setChildrenCollapsible(False)
        self.sidebar.collapse_by_dragging()

        frame = QWidget()
        # title bar above sidebar | main area (subclasses may add full-width rows)
        frame_layout = self.frame_layout = QVBoxLayout(frame)
        frame_layout.setSpacing(0)
        frame_layout.addLayout(self.title_bar_layout)
        frame_layout.addWidget(self.sidebar_main_splitter, 1)
        self.setCentralWidget(frame)

        if add_output_terminal:
            self._add_output_terminal()

    @property
    def title_widget(self) -> QWidget:
        """The widget right of the sidebar button; assign to replace it."""
        assert self._title_widget is not None  # set in __init__
        return self._title_widget

    @title_widget.setter
    def title_widget(self, widget: QWidget) -> None:
        self._title_widget = _replace_widget(
            self.title_bar_layout, self._title_widget, widget
        )

    @property
    def main_widget(self) -> QWidget:
        """The area right of the sidebar; assign to replace it."""
        return self._main_widget

    @main_widget.setter
    def main_widget(self, widget: QWidget) -> None:
        self._main_widget = _replace_widget(
            self.main_area_layout, self._main_widget, widget
        )

    @property
    def bottom_widget(self) -> QWidget | None:
        """A bar over the whole width at the bottom, None at first; assign to set it."""
        return self._bottom_widget

    @bottom_widget.setter
    def bottom_widget(self, widget: QWidget | None) -> None:
        previous = self._bottom_widget
        if widget is previous:
            return
        if previous is not None:
            self.frame_layout.removeWidget(previous)
            previous.hide()
            previous.setParent(None)
        self._bottom_widget = widget
        if widget is not None:
            self.frame_layout.addWidget(widget)

    def watch_settings(self) -> None:
        """Let "Recently used" and "Important" find the settings in the sidebar.

        It runs once at the start. Call it again after adding settings later.
        """
        content = self.sidebar.widget()
        for copies in (self.important_settings, self.recent_settings):
            if copies is not None and content is not None:
                copies.watch(content)

    def set_banner_colors(self, background: str, foreground: str) -> None:
        style = (
            "QLabel { "
            f"background-color: {background}; color: {foreground}; "
            "border: none; border-radius: 0px; padding: 18px 24px; "
            "}"
        )
        if style != self.top_banner.styleSheet():
            self.top_banner.setStyleSheet(style)

    def set_banner_text(self, text: object) -> None:
        text = str(text)
        if text != self.get_banner_text():
            self.top_banner.setText(text)

    def get_banner_text(self) -> str:
        return self.top_banner.text()

    def set_banner_showing_state(self, state: bool) -> None:
        if self.get_banner_showing_state() != state:
            self.top_banner.setVisible(state)

    def get_banner_showing_state(self) -> bool:
        return not self.top_banner.isHidden()

    def event(self, event: QEvent) -> bool:
        result = super().event(event)
        if event.type() in self._theme_event_types:
            self._queue_theme_refresh()
        return result

    def closeEvent(self, event: QCloseEvent) -> None:
        try:
            self.sidebar.search.clear()  # save the sections as they are without search
            self.gui_state.save_state()
        finally:
            for thread in self.threads:
                thread.quit()
            if self.output_terminal is not None:
                self.output_terminal.close()
            event.accept()

    def _queue_theme_refresh(self) -> None:
        if self._theme_refresh_pending:
            return
        self._theme_refresh_pending = True
        QTimer.singleShot(0, self, self._apply_theme_refresh)

    def _apply_theme_refresh(self) -> None:
        self._theme_refresh_pending = False
        _repair_check_mark_colors(self)
        if self.palette() == self._styled_palette:
            return  # e.g. at the start: restyling every widget would only take time
        self._styled_palette = self.palette()
        for widget in (self, *self.findChildren(QWidget)):
            refresh_widget_style(widget)

    def _add_output_terminal(self) -> None:
        self.output_terminal = OutputTerminal(min_lines=1)
        splitter = vertical_splitter()
        splitter.setObjectName("sidebar_messages_splitter")
        splitter.setChildrenCollapsible(False)
        splitter.addWidget(self.sidebar)
        splitter.addWidget(self.output_terminal)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 0)
        self.sidebar.column_layout.addWidget(splitter, 1)
        splitter.setSizes([650, self.output_terminal.height_for_lines(3)])


# --- Private helpers ---


def _no_profile() -> None:
    return None


def _repair_check_mark_colors(window: QWidget) -> None:
    """Make checked boxes visible again after a change between light and dark.

    The "windows11" style of PySide6 6.12 then gives them the background color as accent
    color. Setting the style again gives them the right one.
    """
    style = QApplication.style()
    if style.name() != "windows11" or isinstance(style, QProxyStyle):
        return
    for box in window.findChildren(QAbstractButton):
        if isinstance(box, (QCheckBox, QRadioButton)) and _is_accent_lost(box):
            QApplication.setStyle(style.name())
            return


def _is_accent_lost(box: QWidget) -> bool:
    accent = box.palette().color(QPalette.ColorRole.Accent)
    background = box.palette().color(QPalette.ColorRole.Window)
    expected = QApplication.palette(box).color(QPalette.ColorRole.Accent)
    return accent == background != expected


def _replace_widget(
    layout: QBoxLayout, current: QWidget | None, widget: QWidget
) -> QWidget:
    """Put ``widget`` where ``current`` is in ``layout`` (stretch 1); returns ``widget``."""
    if widget is current:
        return widget
    if current is not None:
        index = layout.indexOf(current)
        if index != -1:
            layout.takeAt(index)
        current.hide()
        current.setParent(None)
        if index != -1:
            layout.insertWidget(index, widget, 1)
            return widget
    layout.addWidget(widget, 1)
    return widget
