"""The settings column: folding, searching, scrolling and hiding it."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QVBoxLayout, QWidget

from .. import sidebar
from ..choices import Checkbox, ChoiceHeader, ChoiceRow
from ..number_fields import FloatSelector
from ..sidebar import CollapsibleSection
from ..testing import run_events_for, run_events_until
from ..windows import SidebarWindow
from .helpers import returns


class Window(SidebarWindow):
    def __init__(self) -> None:
        super().__init__(title="Test", default_sidebar_width=250)
        self.gain = FloatSelector(None, 1, 0, 10, label="Gain")
        self.gain.setToolTip("Amplifies the signal")
        self.flip = Checkbox(label="Flip")
        self.camera = CollapsibleSection("Camera", self.gain, self.flip)
        self.header = ChoiceHeader(["Left", "Right"])
        self.power = ChoiceRow(None, ["Left", "Right"], "Power")
        self.width_row = ChoiceRow(None, ["Left", "Right"], "Width")
        self.table = CollapsibleSection(
            "Values", self.header, self.power, self.width_row, expanded=False
        )
        self.plots = CollapsibleSection("Plots & more", self.table, foldable=True)
        self.long = CollapsibleSection("Long", *map(QLabel, "A" * 60))
        self.sidebar.add(self.camera, self.plots, self.long)
        self.main_widget = QLabel("main")
        self.resize(800, 400)
        self.show()
        run_events_for(0.05)

    def search(self, text: str) -> None:
        self.sidebar.search.setText(text)
        self.sidebar._search_timer.timeout.emit()

    def visible(self) -> set[str]:
        """The names of the settings and sections that are in the column now."""
        names = (
            "gain",
            "flip",
            "camera",
            "header",
            "power",
            "width_row",
            "plots",
            "long",
        )
        return {name for name in names if getattr(self, name).isVisible()}


@pytest.fixture
def window(qapp: QApplication) -> Iterator[Window]:
    window = Window()
    yield window
    window.close()


def test_a_small_nested_section_stays_open(qapp: QApplication):
    few = CollapsibleSection("Few", QLabel("1"), expanded=False)
    many = CollapsibleSection("Many", *map(QLabel, "1234"), expanded=False)
    layout = QVBoxLayout()
    layout.addWidget(QLabel("in a layout"))
    outer = CollapsibleSection("Outer", few, many, layout)
    assert few.fixed and few.get() and not many.get()
    few.set(False)
    outer.set("False")
    assert few.get() and not outer.get() and outer.content.isHidden()
    outer.toggle.click()
    many.set("true")
    assert outer.get() and many.get()


def test_the_search_shows_only_matching_settings(window: Window):
    everything = window.visible()
    window.search("amplif")  # in the tooltip
    assert window.visible() == {"camera", "gain"}
    window.search("camera")  # a section's title shows all of it
    assert window.visible() == {"camera", "gain", "flip"}
    window.search("WIDTH")  # a row keeps its column titles
    assert window.visible() == {"plots", "header", "width_row"}
    window.search("nothing like this")
    assert not window.visible()
    window.sidebar.search.clear()
    assert window.visible() == everything and window.table.get() is window.table.fixed


def test_the_search_leaves_hidden_settings_and_copies_out(window: Window):
    window.flip.hide()  # by the app
    window.sidebar.set_unsearched(window.plots)
    window.search("flip")
    assert not window.visible()
    window.search("width")
    assert not window.visible()
    window.sidebar.search.clear()
    assert "flip" not in window.visible() and "plots" in window.visible()


def wheel(notches: float, pixels: int = 0) -> QWheelEvent:
    return QWheelEvent(
        QPointF(5, 5), QPointF(5, 5), QPoint(0, pixels), QPoint(0, round(notches * 120)),
        Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
        Qt.ScrollPhase.NoScrollPhase, False,
    )  # fmt: skip


def test_the_wheel_scrolls_the_column_and_never_changes_a_field(window: Window):
    bar = window.sidebar.verticalScrollBar()
    QApplication.sendEvent(window.gain.widget, wheel(-1))
    QApplication.sendEvent(window.gain.widget, wheel(-1))  # adds to the first
    step = bar.singleStep() * QApplication.wheelScrollLines()
    run_events_until(lambda: bar.value() == 2 * step)
    assert window.gain.get() == 1
    window.sidebar.wheelEvent(wheel(20))
    run_events_until(lambda: bar.value() == 0)
    window.sidebar.wheelEvent(wheel(-0.25, -30))  # a touchpad: at once
    assert bar.value() > 0


def test_a_clicked_section_slides_open_and_closed(
    window: Window, monkeypatch: pytest.MonkeyPatch
):
    section = CollapsibleSection("Slides", *map(QLabel, "ABCDEFGHIJ"), expanded=True)
    window.sidebar.add(section)
    window.show()
    run_events_for(0.05)
    full = section.content.height()
    monkeypatch.setattr(sidebar, "animations_enabled", returns(True))
    section.toggle.click()
    assert not section.get() and section.content.height() == full
    run_events_until(section.content.isHidden)
    section.toggle.click()
    assert section.get() and section.content.isVisible()
    assert section.content.height() < full
    section.toggle.click()  # again while it still opens
    section.toggle.click()
    run_events_for(0.3)
    assert section.content.height() == full
    section.toggle.click()
    section.set(True)  # by the app: at once
    run_events_for(0.05)
    assert section.content.height() == full
    section.add(QLabel("K"))
    run_events_for(0.05)
    assert section.content.height() > full  # can still grow


def test_an_opened_section_scrolls_into_sight(window: Window):
    section = CollapsibleSection("Last", *map(QLabel, "ABCDEFGHIJ"), expanded=False)
    window.sidebar.add(section)
    run_events_for(0.05)
    bar = window.sidebar.verticalScrollBar()
    bar.setValue(bar.maximum())
    before = bar.value()
    section.toggle.click()
    run_events_until(lambda: bar.value() > before)


def test_the_sidebar_keeps_its_width_while_hidden(window: Window):
    sidebar = window.sidebar
    sidebar.set_width(300)
    sidebar.toggle_button.click()
    assert not sidebar.is_expanded() and sidebar.get_expanded_width() == 300
    sidebar.toggle_button.click()
    run_events_for(0.05)
    assert sidebar.is_expanded() and sidebar.column.width() == 300


def test_dragging_the_edge_to_the_left_hides_the_sidebar(window: Window):
    splitter = window.sidebar_main_splitter
    handle, left = splitter.handle(1), Qt.MouseButton.LeftButton
    width = window.sidebar.get_expanded_width()
    QTest.mousePress(handle, left, pos=QPoint(1, 50))
    splitter.setSizes([0, 800])
    QTest.mouseRelease(handle, left, pos=QPoint(1, 50))
    run_events_until(lambda: not window.sidebar.is_expanded())
    window.sidebar.toggle_expanded()
    run_events_for(0.05)
    assert window.sidebar.column.width() == width


def test_sections_can_be_put_in_another_order(window: Window):
    window.sidebar.set_section_order([window.long, window.plots, window.camera])
    run_events_for(0.05)
    tops = [section.y() for section in (window.long, window.plots, window.camera)]
    assert tops == sorted(tops) and len(set(tops)) == 3


def test_the_banner_and_the_areas_can_be_changed(window: Window):
    window.set_banner_text("Overload")
    window.set_banner_colors("#112233", "#ffffff")
    window.set_banner_showing_state(True)
    main, title = QLabel("main"), QWidget()
    window.main_widget = main
    window.title_widget = title
    run_events_for(0.05)
    assert window.get_banner_text() == "Overload" and window.top_banner.isVisible()
    assert window.main_widget is main and main.isVisible()
    assert window.title_widget is title and title.isVisible()
    assert main.mapTo(window, QPoint()).y() >= window.top_banner.height()
    QApplication.sendEvent(window, QEvent(QEvent.Type.ThemeChange))
