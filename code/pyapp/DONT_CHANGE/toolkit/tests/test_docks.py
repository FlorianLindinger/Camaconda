"""Hiding, showing, dragging and restoring the movable tabs."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QContextMenuEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QDockWidget,
    QLabel,
    QMenu,
    QTabBar,
)

from ..docks import DockWorkspace
from ..testing import run_events_for, run_events_until
from .helpers import present


class Workspace(DockWorkspace):
    """Three panels as tabs: Image (shown), Plot and Table."""

    def __init__(self) -> None:
        super().__init__()
        self.docks: dict[str, QDockWidget] = {}
        for name in ("Image", "Plot", "Table"):
            tooltip = "Values over time" if name == "Plot" else ""
            self.docks[name] = self.add_tab(
                name.lower(), name, QLabel(name), tooltip=tooltip
            )
        self.resize(800, 400)
        self.show()
        run_events_for(0.1)

    def tab_bar(self) -> QTabBar:
        return present(self._main_tab_bar())

    def tab_center(self, name: str) -> QPoint:
        bar = self.tab_bar()
        names = [bar.tabText(index) for index in range(bar.count())]
        return bar.tabRect(names.index(name)).center()

    def shown(self) -> set[str]:
        """The panels that are in sight, not behind another tab."""
        return {
            name
            for name, dock in self.docks.items()
            if not dock.isHidden() and not dock.visibleRegion().isEmpty()
        }


@pytest.fixture
def workspace(qapp: QApplication) -> Iterator[Workspace]:
    workspace = Workspace()
    yield workspace
    workspace.close()


def actions(menu: QMenu) -> dict[str, bool]:
    return {action.text(): action.isEnabled() for action in menu.actions()}


def choose(menu: QMenu, text: str) -> None:
    next(action for action in menu.actions() if action.text() == text).trigger()
    run_events_for(0.05)


def test_a_right_click_on_a_tab_offers_to_hide_it(workspace: Workspace):
    bar = workspace.tab_bar()
    point = workspace.tab_center("Plot")
    assert bar.tabToolTip(bar.tabAt(point)) == "Values over time"
    QApplication.sendEvent(
        bar,
        QContextMenuEvent(
            QContextMenuEvent.Reason.Mouse, point, bar.mapToGlobal(point)
        ),
    )
    menu = present(workspace._tab_menu)
    assert actions(menu) == {"Hide Plot": True, "Hidden tabs": False}
    choose(menu, "Hide Plot")
    menu.close()
    assert workspace.hidden_docks() == [workspace.docks["Plot"]]
    assert workspace.hidden_tabs_button.text() == "Hidden tabs (1)"


def test_hiding_the_shown_tab_shows_the_one_before_it(workspace: Workspace):
    left = Qt.MouseButton.LeftButton
    for name in ("Table", "Image"):
        QTest.mouseClick(workspace.tab_bar(), left, pos=workspace.tab_center(name))
        run_events_for(0.05)
    workspace.show_dock_menu(workspace.docks["Image"], QPoint(0, 0))
    menu = present(workspace._tab_menu)
    choose(menu, "Hide Image")
    menu.close()
    assert workspace.shown() == {"Table"}  # Plot is Qt's choice


def test_a_new_tab_stays_behind_the_shown_one(workspace: Workspace):
    workspace.docks["Table"].raise_()
    run_events_for(0.05)
    control = QCheckBox("Same colors")
    dock = workspace.add_tab("zoom", "Zoom", QLabel("Zoom"), title_control=control)
    run_events_for(0.05)
    assert workspace.shown() == {"Table"} and workspace.tab_bar().count() == 4
    dock.raise_()
    run_events_for(0.05)
    assert control.isVisible()  # its title bar stays, unlike those of the others


def test_a_tab_can_start_beside_the_others(workspace: Workspace):
    right = Qt.DockWidgetArea.RightDockWidgetArea
    fit = workspace.add_tab("fit", "Fit", QLabel("Fit"), area=right)
    notes = workspace.add_tab("notes", "Notes", QLabel("Notes"), area=right)
    run_events_for(0.1)
    assert workspace.tabifiedDockWidgets(fit) == [notes]
    assert workspace.shown() == {"Image"} and not fit.visibleRegion().isEmpty()
    assert fit.geometry().left() > workspace.docks["Image"].geometry().right()


def test_the_back_to_tabs_button_shows_only_beside_the_tabs(workspace: Workspace):
    plot = workspace.docks["Plot"]
    button = workspace._return_buttons[plot]
    assert button.isHidden()
    workspace.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, plot)
    run_events_for(0.1)
    assert button.isVisible() and workspace.shown() == {"Image", "Plot"}
    button.click()
    run_events_for(0.1)
    assert button.isHidden() and workspace.shown() == {"Image"}


def test_the_last_panel_cannot_be_hidden_and_all_come_back(workspace: Workspace):
    for name in ("Image", "Plot"):
        workspace._hide_dock(workspace.docks[name])
    run_events_for(0.05)
    workspace.show_dock_menu(workspace.docks["Table"], QPoint(0, 0))
    menu = present(workspace._tab_menu)
    assert actions(menu) == {
        "Hide Table": False, "Hidden tabs": True, "Show all tabs": True
    }  # fmt: skip
    menu.close()
    menu = present(workspace.hidden_tabs_button.menu())
    menu.aboutToShow.emit()
    assert list(actions(menu)) == ["Show Image", "Show Plot", "", "Show all tabs"]
    choose(menu, "Show all tabs")
    assert not workspace.hidden_docks() and workspace.tab_bar().count() == 3


def test_a_tab_can_be_dragged_out_and_put_back(workspace: Workspace):
    bar, left = workspace.tab_bar(), Qt.MouseButton.LeftButton
    plot = workspace.docks["Plot"]
    QTest.mousePress(bar, left, pos=workspace.tab_center("Plot"))
    QTest.mouseMove(bar, bar.rect().center() + QPoint(0, 150))
    run_events_until(plot.isFloating)
    title_bar = present(plot.titleBarWidget())
    assert title_bar.maximumHeight() > 0  # unfolded: Qt drags the panel by it
    # the tab that was shown before the drag, not the neighbor that Qt shows
    run_events_until(lambda: workspace.shown() == {"Image", "Plot"})
    QTest.mouseRelease(plot, left, pos=QPoint(10, 10))  # over the tabs again
    run_events_until(lambda: not plot.isFloating())
    run_events_until(lambda: title_bar.maximumHeight() == 0)
    assert workspace.shown() == {"Plot"}


def test_a_window_returns_to_the_tabs_behind_the_shown_one(workspace: Workspace):
    plot = workspace.docks["Plot"]
    plot.setFloating(True)
    run_events_for(0.1)
    title_bar = present(plot.titleBarWidget())
    assert title_bar.maximumHeight() > 0 and workspace.tab_bar().count() == 2
    workspace.return_to_tabs(plot, show=False)
    run_events_for(0.1)
    assert not plot.isFloating() and workspace.shown() == {"Image"}
    assert title_bar.maximumHeight() == 0


def test_a_dropped_panel_gets_half_of_the_place(workspace: Workspace):
    plot, image = workspace.docks["Plot"], workspace.docks["Image"]
    plot.setFloating(True)
    run_events_for(0.05)
    workspace.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, plot)
    workspace.resizeDocks([image, plot], [650, 150], Qt.Orientation.Horizontal)
    plot.setFloating(False)
    run_events_for(0.1)
    assert abs(plot.width() - image.width()) <= 20


def test_a_saved_layout_survives_the_first_resizes(workspace: Workspace):
    image, plot = workspace.docks["Image"], workspace.docks["Plot"]
    workspace.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, plot)
    run_events_for(0.05)
    workspace.resizeDocks([image, plot], [200, 600], Qt.Orientation.Horizontal)
    run_events_for(0.05)
    width = image.width()
    saved = workspace.get_saved_state()

    again = Workspace()
    restored: list[bool] = []
    again.layout_restored.connect(lambda: restored.append(True))
    again.resize(500, 400)
    again.restore_saved_state(saved)
    again.resize(800, 400)  # e.g. the window is maximized only now
    run_events_for(0.1)
    assert len(restored) >= 2 and abs(again.docks["Image"].width() - width) <= 5
    again.close()
