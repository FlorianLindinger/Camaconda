"""Tabs, docks and dividers."""

import time
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from pyapp.DONT_CHANGE.toolkit.testing import run_events_until
from PySide6.QtCore import QCoreApplication, QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QAction, QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QApplication,
    QDockWidget,
    QMainWindow,
    QMenu,
    QTabBar,
    QToolButton,
    QWidget,
)
from src import config

from tests.helpers import present, run_events_for, saved_in

if TYPE_CHECKING:
    from src.gui.main_window import MainWindow


def test_metrics_starts_beside_the_image_with_the_same_width(
    qapp: QApplication, tmp_path: Path
):
    from src.gui.main_window import MainWindow

    window = MainWindow(open_profile=saved_in(tmp_path / "state"))
    try:
        window.show()
        for width in (1400, 1100):
            window.resize(width, 900)
            run_events_for(0.3)
            full, metrics = window.docks["full"], window.docks["metrics"]
            assert window.state.visible_docks == {"full", "metrics"}
            assert full.geometry().right() < metrics.geometry().left()
            assert abs(full.width() - metrics.width()) <= 2
        tabs = window.workspace.tabifiedDockWidgets(full)
        # the ROI view is hidden in Zoomed mode, the default
        others = set(window.docks.values()) - {full, metrics, window.docks["roi"]}
        assert set(tabs) == others
    finally:
        window.close()


def test_docks_can_move_but_have_no_close_or_float_buttons(window: "MainWindow"):
    movable = QDockWidget.DockWidgetFeature.DockWidgetMovable
    assert all(dock.features() == movable for dock in window.docks.values())
    assert all(not dock.isFloating() for dock in window.docks.values())
    assert window.workspace.createPopupMenu() is None
    window.workspace.addDockWidget(
        Qt.DockWidgetArea.RightDockWidgetArea, window.docks["roi"]
    )
    run_events_for(0.1)
    assert {"full", "roi"} <= window.state.visible_docks
    button = (
        window.docks["roi"].titleBarWidget().findChild(QToolButton, "return_to_tabs")
    )
    deadline = time.monotonic() + 1
    assert button is not None
    while not button.isVisible() and time.monotonic() < deadline:
        run_events_for(0.05)
    assert button.isVisible()
    assert button.text() == "" and not button.icon().isNull()
    assert button.toolTip() == "Back to tabs"
    button.click()
    run_events_for(0.1)
    # the tab shown before stays in front
    assert (
        "full" in window.state.visible_docks and "roi" not in window.state.visible_docks
    )
    assert window.docks["roi"] in window.workspace.tabifiedDockWidgets(
        window.docks["full"]
    )
    assert button.isHidden()


@pytest.mark.parametrize("key", ["roi", "profile"])  # profile: title bar folded away
def test_drag_from_tab_strip_docks_inside_and_cancels_outside(
    window: "MainWindow", key: str
):
    workspace = window.workspace
    roi = window.docks[key]
    left = Qt.MouseButton.LeftButton
    none = Qt.MouseButton.NoButton
    nomod = Qt.KeyboardModifier.NoModifier
    run_events_for(0.1)

    def mouse(
        target: QWidget,
        kind: QEvent.Type,
        position: QPoint,
        button: Qt.MouseButton = none,
        buttons: Qt.MouseButton = left,
    ) -> None:
        event = QMouseEvent(
            kind,
            QPointF(target.mapFromGlobal(position)),
            QPointF(position),
            button,
            buttons,
            nomod,
        )
        QCoreApplication.sendEvent(target, event)

    def press_roi_tab():
        bar = next(
            bar
            for bar in workspace.findChildren(QTabBar)
            if bar.parent() is workspace and bar.isVisible()
        )
        index = next(
            i for i in range(bar.count()) if bar.tabText(i) == roi.windowTitle()
        )
        QTest.mousePress(bar, left, nomod, bar.tabRect(index).center())
        return bar, index

    bar, index = press_roi_tab()
    reorder = bar.mapToGlobal(bar.tabRect(index + 1).topRight() - QPoint(2, -8))
    mouse(bar, QEvent.Type.MouseMove, reorder)
    assert QWidget.mouseGrabber() is not roi
    mouse(bar, QEvent.Type.MouseButtonRelease, reorder, left, none)
    run_events_for(0.1)
    reordered_tabs = [bar.tabText(i) for i in range(bar.count())]
    assert reordered_tabs.index(roi.windowTitle()) > index

    def drag(drop: QPoint) -> QWidget | None:
        bar, _ = press_roi_tab()
        mouse(bar, QEvent.Type.MouseMove, drop)
        assert QWidget.mouseGrabber() is roi
        run_events_for(0.1)
        drop += QPoint(0, 1)
        mouse(roi, QEvent.Type.MouseMove, drop)
        run_events_for(0.1)
        mouse(roi, QEvent.Type.MouseButtonRelease, drop, left, none)
        run_events_for(0.1)

    drag(workspace.mapToGlobal(QPoint(-120, workspace.height() // 2)))
    assert not roi.isFloating() and not roi.isHidden()
    assert roi in workspace.tabifiedDockWidgets(window.docks["full"])
    drag(workspace.mapToGlobal(QPoint(workspace.width() // 2, workspace.height() - 2)))
    assert not roi.isFloating() and not roi.isHidden()
    assert not workspace.tabifiedDockWidgets(roi)
    assert key in window.state.visible_docks and len(window.state.visible_docks) == 2
    QTest.mouseRelease(roi, Qt.MouseButton.LeftButton)  # else pressed in later tests


@pytest.mark.parametrize("side", ["left", "bottom"])
def test_tab_dropped_beside_another_gets_half_of_its_space(
    window: "MainWindow", side: str
):
    workspace = window.workspace
    window.resize(1600, 1000)
    window.docks["full"].raise_()
    run_events_for(0.3)
    full, profile = window.docks["full"], window.docks["profile"]
    before = full.geometry()
    none = Qt.MouseButton.NoButton
    left = Qt.MouseButton.LeftButton
    nomod = Qt.KeyboardModifier.NoModifier

    def mouse(target: QWidget, position: QPoint) -> None:
        event = QMouseEvent(
            QEvent.Type.MouseMove,
            QPointF(target.mapFromGlobal(position)),
            QPointF(position),
            none,
            left,
            nomod,
        )
        QCoreApplication.sendEvent(target, event)

    bar = present(_tab_bar_of(workspace, profile))
    index = [bar.tabText(i) for i in range(bar.count())].index(profile.windowTitle())
    QTest.mousePress(bar, left, nomod, bar.tabRect(index).center())
    drop = {
        "left": QPoint(6, workspace.height() // 2),
        "bottom": QPoint(workspace.width() // 2, workspace.height() - 6),
    }[side]
    drop = workspace.mapToGlobal(drop)
    mouse(bar, drop)
    run_events_for(0.1)
    mouse(profile, drop + QPoint(0, 1))
    run_events_for(0.2)
    QTest.mouseRelease(profile, left, nomod, profile.mapFromGlobal(drop))
    run_events_for(0.8)
    assert not workspace.tabifiedDockWidgets(profile)
    if side == "left":
        assert profile.width() == pytest.approx(before.width() / 2, abs=20)
    else:
        assert profile.height() == pytest.approx(before.height() / 2, abs=20)


def test_saved_layout_does_not_bring_back_the_roi_view_outside_roi_mode(
    window: "MainWindow",
):
    roi_dock = window.docks["roi"]
    layout_with_roi_view = window.workspace.get_saved_state()
    window.display_controls.roi_mode_radio.set_and_trigger(2)  # Zoomed
    assert roi_dock.isHidden()
    window.workspace.restore_saved_state(layout_with_roi_view)  # as on start-up
    assert roi_dock.isHidden()
    window.display_controls.roi_mode_radio.set_and_trigger(0)
    assert not roi_dock.isHidden()
    roi_dock.hide()
    hidden_layout = window.workspace.get_saved_state()
    roi_dock.show()
    window.workspace.restore_saved_state(hidden_layout)
    assert roi_dock in window.workspace.hidden_docks()


def test_dividers_stay_when_the_window_gets_its_size_after_the_layout(
    window: "MainWindow",
):
    """A maximized window is still small when the saved layout is restored."""
    workspace, image, metrics = (
        window.workspace,
        window.docks["full"],
        window.docks["metrics"],
    )
    window.resize(2400, 900)
    workspace.addDockWidget(
        Qt.DockWidgetArea.RightDockWidgetArea, metrics, Qt.Orientation.Horizontal
    )
    image.raise_()
    run_events_for(0.1)
    workspace.resizeDocks([image, metrics], [5000, 1], Qt.Orientation.Horizontal)
    run_events_for(1)  # the contents of the tabs still change their smallest widths
    widths = image.width(), metrics.width()
    assert sum(widths) < workspace.width()  # side by side
    layout = workspace.get_saved_state()
    window.resize(1200, 900)
    run_events_for(0.1)
    workspace.restore_saved_state(layout)
    run_events_for(0.05)
    window.resize(2400, 900)
    # a busy computer needs longer than a fixed time
    run_events_until(lambda: (image.width(), metrics.width()) == widths)
    assert (image.width(), metrics.width()) == widths


def test_tab_right_click_hides_tabs_and_lists_them_to_show_again(window: "MainWindow"):
    workspace = window.workspace
    profile = window.docks["profile"]

    def menu_for(
        dock: QDockWidget | None,
    ) -> tuple[QMenu, dict[str, QAction], dict[str, QAction]]:
        workspace.show_dock_menu(dock, QPoint(0, 0))
        menu = workspace._tab_menu
        assert menu is not None
        actions = {action.text(): action for action in menu.actions()}
        hidden = next(a.menu() for a in menu.actions() if a.text() == "Hidden tabs")
        assert isinstance(hidden, QMenu)
        return menu, actions, {a.text(): a for a in hidden.actions()}

    button = workspace.hidden_tabs_button
    run_events_for(0.5)  # the new window finishes polishing its widgets first
    assert not button.isVisible()  # nothing hidden yet
    menu, actions, _hidden = menu_for(profile)
    actions["Hide Profile Mean"].trigger()
    menu.close()
    assert profile.isHidden()
    run_events_for(0.1)
    assert button.isVisible() and button.text() == "Hidden tabs (1)"
    assert button.geometry().right() <= workspace.width()
    window.display_controls.roi_mode_radio.set_and_trigger(
        1
    )  # the ROI View hides with the mode ...
    menu, actions, hidden = menu_for(None)
    assert set(hidden) == {"Show Profile Mean"}  # ... and is not a hidden tab
    hidden["Show Profile Mean"].trigger()
    menu.close()
    assert not profile.isHidden() and profile in workspace.tabifiedDockWidgets(
        window.docks["full"]
    )
    run_events_for(0.1)
    assert not button.isVisible()
    assert window.sidebar.column.maximumWidth() == config.SIDEBAR_MAX_WIDTH_PX


def test_dragging_a_tab_out_shows_the_tab_shown_before_it(window: "MainWindow"):
    workspace = window.workspace
    full, profile = window.docks["full"], window.docks["profile"]
    assert profile in workspace.tabifiedDockWidgets(full)
    full.raise_()
    run_events_for(0.1)
    # pressing the Profile tab (as a drag starts) remembers the Full Image tab shown
    workspace._shown_before_press = (full, [])
    workspace._start_dock_drag(present(_tab_bar_of(workspace, full)), profile, _move())
    workspace.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, profile)  # dropped
    run_events_for(0.2)
    assert profile not in workspace.tabifiedDockWidgets(full)
    bar = present(_tab_bar_of(workspace, full))
    assert bar.tabText(bar.currentIndex()) == full.windowTitle()


def test_moving_several_tabs_out_goes_back_through_the_chosen_tabs(
    window: "MainWindow",
):
    workspace, docks = window.workspace, window.docks
    # the tab bars are watched once they are laid out
    deadline = time.monotonic() + 5
    while not workspace._watched_bars and time.monotonic() < deadline:
        run_events_for(0.05)
    assert workspace._watched_bars
    chosen = [docks[key] for key in ("m2", "full", "stability", "profile")]
    for dock in chosen:
        dock.raise_()
        run_events_for(0.05)
    while len(chosen) > 2:
        dragged = chosen.pop()
        bar = present(_tab_bar_of(workspace, dragged))
        workspace._shown_before_press = (dragged, list(workspace._tab_history))
        workspace._start_dock_drag(bar, dragged, _move())
        workspace.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, dragged)
        run_events_for(0.2)
        bar = present(_tab_bar_of(workspace, chosen[-1]))
        assert bar.tabText(bar.currentIndex()) == chosen[-1].windowTitle()
    workspace._hide_dock(chosen.pop())
    run_events_for(0.2)
    bar = present(_tab_bar_of(workspace, docks["m2"]))
    assert bar.tabText(bar.currentIndex()) == docks["m2"].windowTitle()


# --- Private helpers ---


def _tab_bar_of(workspace: QMainWindow, dock: QDockWidget) -> QTabBar | None:
    """The tab bar that holds ``dock``'s tab."""
    for bar in workspace.findChildren(QTabBar):
        if dock.windowTitle() in (bar.tabText(i) for i in range(bar.count())):
            return bar
    return None


def _move() -> QMouseEvent:
    return QMouseEvent(
        QEvent.Type.MouseMove,
        QPointF(5, 5),
        QPointF(5, 5),
        Qt.MouseButton.NoButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
