"""The sidebar window, its saved values, movable tabs and the report dialog."""

from __future__ import annotations

from functools import partial
from pathlib import Path

import pytest
from PySide6.QtCore import QByteArray, QEvent, QObject, Qt
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QStyle,
    QToolButton,
    QWidget,
)

from .. import windows as windows_module
from ..choices import Checkbox, Dropdown
from ..docks import DockWorkspace
from ..layouts import FlowLayout
from ..number_fields import FloatSelector
from ..report_dialog import ReportDialog
from ..sidebar import CollapsibleSection
from ..testing import run_events_for
from ..windows import SidebarWindow
from .helpers import returns


class Profile:
    """Saved values that stay in memory, instead of the launcher's profile."""

    def __init__(self) -> None:
        self.path = Path("profile.json")
        self.values: dict[str, object] = {}
        self.saves = 0

    def save(self) -> None:
        self.saves += 1


class Window(SidebarWindow):
    def __init__(self, profile: Profile | None) -> None:
        super().__init__(title="Test", open_profile=lambda: profile)
        self.limits: list[float] = []
        self.limit = FloatSelector(self.limits.append, 1, 0, 10, label="Limit")
        self.limit.setObjectName("limit")
        self.mode = Dropdown(["Slow", "Fast"], label="Mode")
        self.mode.setObjectName("mode")
        self.unnamed = Checkbox(label="Not saved")
        self.section = CollapsibleSection(
            "Settings", self.limit, self.mode, self.unnamed
        )
        self.sidebar.add(self.section)


def test_named_widgets_are_restored_and_passed_on(qapp: QApplication):
    profile = Profile()
    first = Window(profile)
    run_events_for(0.05)  # restores the (empty) saved state
    first.limit.set_and_trigger(2.5)
    first.mode.set_and_trigger("Fast")
    first.unnamed.set_and_trigger(True)
    first.section.set(False)
    first.close()
    assert profile.saves

    second = Window(profile)
    run_events_for(0.05)
    assert second.limit.get() == 2.5 and second.limits[-1] == 2.5
    assert second.mode.get() == "Fast" and not second.section.get()
    assert not second.unnamed.get()  # no object name
    second.close()


def test_a_window_without_a_profile_saves_nothing(qapp: QApplication):
    window = Window(None)
    run_events_for(0.05)
    window.limit.set_and_trigger(2.5)
    assert window.gui_state.path is None and not window.gui_state.sync()
    window.close()


def test_saved_values_keep_their_types(qapp: QApplication):
    values = {
        "layout": QByteArray(b"\x01\xd9\x00\xff"),
        "nested": {"state": QByteArray(b"\x00\x01"), "limits": [None, float("inf")]},
        "names": ["Gray", "Turbo"],
    }
    profile = Profile()
    first = SidebarWindow(open_profile=lambda: profile).gui_state
    for key, value in values.items():
        first.setValue(key, value)
    assert first.sync()
    again = SidebarWindow(open_profile=lambda: profile).gui_state
    assert {key: again.value(key) for key in values} == values
    again.setValue("names", None)
    assert not again.contains("names")


def test_tabs_can_be_hidden_and_keep_a_title_bar_if_asked(qapp: QApplication):
    workspace = DockWorkspace()
    docks = {}
    for name in ("Image", "Plot", "Table"):
        dock = workspace.add_panel(name.lower(), name, QLabel(name))
        bar = QWidget()
        layout = QHBoxLayout(bar)
        title, button = QLabel(name), QToolButton()
        layout.addWidget(title)
        layout.addWidget(button)
        dock.setTitleBarWidget(bar)
        workspace.watch_dock(dock, button, title)
        if docks:
            workspace.tabifyDockWidget(docks["Image"], dock)
        docks[name] = dock
    workspace.keeps_title_bar.add(docks["Plot"])
    workspace.resize(600, 400)
    workspace.show()
    run_events_for(0.1)
    bars = {name: dock.titleBarWidget() for name, dock in docks.items()}
    assert bars["Image"].maximumHeight() == bars["Table"].maximumHeight() == 0
    assert bars["Plot"].maximumHeight() > 0

    docks["Plot"].hide()
    docks["Table"].hide()
    workspace.mode_hidden.add(docks["Table"])  # hidden by the app: not offered
    run_events_for(0.1)
    assert workspace.hidden_docks() == [docks["Plot"]]
    assert not workspace.hidden_tabs_button.isHidden()
    workspace.return_to_tabs(docks["Plot"])
    run_events_for(0.1)
    assert not workspace.hidden_docks() and workspace.hidden_tabs_button.isHidden()
    workspace.close()


def test_closing_a_report_dialog_stops_its_test(qapp: QApplication):
    calls: list[str] = []

    class Dialog(ReportDialog):
        def start_test(self) -> None:
            calls.append("start")
            self.set_running(True)
            self.add_line("1 of 3 passed")

        def stop_test(self) -> None:
            calls.append("stop")
            self.set_running(False)

    parent = QWidget()
    dialog = Dialog(parent, "Test", "What it does")
    dialog.show()
    dialog.start_button.click()
    assert "1 of 3 passed" in dialog.report.toPlainText()
    assert not dialog.start_button.isEnabled() and not dialog.copy_button.isEnabled()
    dialog.close()
    assert calls == ["start", "stop"] and dialog.start_button.isEnabled()
    dialog.close()
    assert calls == ["start", "stop"]  # nothing runs any more


def test_flow_layout_wraps_when_the_row_gets_narrow(qapp: QApplication):
    box = QWidget()
    layout = FlowLayout(box, spacing=10)
    buttons = [QPushButton(str(number)) for number in range(3)]
    for button in buttons:
        button.setFixedSize(100, 20)
        layout.addWidget(button)
    heights = map(partial(QWidget.heightForWidth, box), (320, 319, 100))
    assert list(heights) == [20, 50, 80]
    box.resize(319, 50)
    box.show()
    run_events_for(0.05)
    assert [button.pos().toTuple() for button in buttons] == [(0, 0), (110, 0), (0, 30)]
    box.close()


def test_a_new_theme_restyles_the_sidebar(qapp: QApplication):
    before = qapp.palette()
    window = SidebarWindow()
    section = CollapsibleSection("Section", QLabel("setting"))
    window.sidebar.add(section)
    window.show()
    run_events_for(0.05)
    try:
        dark = QPalette(before)
        for role in (QPalette.ColorRole.Window, QPalette.ColorRole.Midlight):
            dark.setColor(role, QColor("#102030"))
        qapp.setPalette(dark)
        run_events_for(0.1)
        header = section.toggle.grab().toImage()
        assert header.pixelColor(header.width() // 2, 4).name() == "#102030"
    finally:
        qapp.setPalette(before)
        window.close()


def test_the_start_opens_no_other_window_and_styles_nothing_twice(
    qapp: QApplication, monkeypatch: pytest.MonkeyPatch
):
    class Shown(QObject):
        def eventFilter(self, watched: QObject, event: QEvent) -> bool:
            is_shown = event.type() == QEvent.Type.Show
            if is_shown and isinstance(watched, QWidget) and watched.isWindow():
                shown.append(watched)
            return False

    shown: list[QWidget] = []
    restyled: list[QWidget] = []
    monkeypatch.setattr(windows_module, "refresh_widget_style", restyled.append)
    watcher = Shown()
    qapp.installEventFilter(watcher)
    try:
        window = SidebarWindow()
        window._queue_theme_refresh()
        window.show()
        run_events_for(0.05)
    finally:
        qapp.removeEventFilter(watcher)
    assert shown == [window] and window not in restyled
    assert window.sidebar.is_expanded()
    button = window.sidebar.toggle_button
    assert not button.text() and not button.icon().isNull()
    window.close()


def test_the_bottom_bar_can_be_set_replaced_and_removed(qapp: QApplication):
    window = SidebarWindow()
    assert window.bottom_widget is None
    first, second = QLabel("first"), QLabel("second")
    window.bottom_widget = first
    window.bottom_widget = second
    window.show()
    run_events_for(0.05)
    assert first.parentWidget() is None
    assert second.width() == window.sidebar_main_splitter.width()
    assert second.height() < window.sidebar_main_splitter.height() / 4
    window.bottom_widget = None
    assert second.parentWidget() is None
    window.close()


def test_a_line_shows_where_the_panels_meet(qapp: QApplication):
    area = DockWorkspace()
    left = area.add_tab("left", "Left", QWidget())
    right = area.add_panel("right", "Right", QWidget())
    area.splitDockWidget(left, right, Qt.Orientation.Horizontal)
    area.resize(400, 300)
    area.show()
    run_events_for(0.1)
    image = area.grab().toImage()
    ratio = image.devicePixelRatio()
    gap = range(left.geometry().right() + 1, right.geometry().left())
    colors = [
        image.pixelColor(round(x * ratio), round(200 * ratio)).name() for x in gap
    ]
    assert len(set(colors)) == 2 and colors[0] == colors[-1]  # the line in the middle
    area.close()


def test_lost_colors_of_checked_boxes_are_repaired(
    qapp: QApplication, monkeypatch: pytest.MonkeyPatch
):
    # as PySide6 6.12 leaves them after a theme change with the "windows11" style
    set_styles: list[str] = []
    monkeypatch.setattr(QStyle, "name", returns("windows11"))
    monkeypatch.setattr(QApplication, "setStyle", set_styles.append)
    window = SidebarWindow()
    box = Checkbox(label="Grid")
    window.sidebar.add(box)
    accent, background = QPalette.ColorRole.Accent, QPalette.ColorRole.Window
    before = qapp.palette()
    palette = QPalette(before)
    palette.setColor(accent, QColor("#4cc2ff"))
    try:
        qapp.setPalette(palette)
        run_events_for(0.05)
        assert not set_styles
        palette.setColor(accent, palette.color(background))
        box.widget.setPalette(palette)
        QApplication.sendEvent(window, QEvent(QEvent.Type.ThemeChange))
        run_events_for(0.05)
        assert set_styles == ["windows11"]
    finally:
        qapp.setPalette(before)
        window.close()
