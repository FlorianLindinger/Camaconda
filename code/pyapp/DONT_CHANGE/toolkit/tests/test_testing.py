"""The ready-made tests for apps find the mistakes that they are made for."""

from __future__ import annotations

from typing import Callable

import pytest
from PySide6.QtCore import QTimer
from PySide6.QtGui import QColor, QIcon, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QTabWidget,
    QWidget,
)

from .. import testing
from ..choices import Checkbox
from ..docks import DockWorkspace
from ..number_fields import FloatSelector
from ..saved_profile import SavedProfile
from ..testing import (
    WINDOW_CHECKS,
    MemoryProfile,
    check_lazy_imports,
    check_window,
    run_events_for,
    run_events_until,
)
from ..windows import SidebarWindow

pytestmark = pytest.mark.usefixtures("qapp")

OpenProfile = Callable[[], SavedProfile]


class GoodWindow(SidebarWindow):
    def __init__(self, open_profile: OpenProfile) -> None:
        super().__init__(
            title="Good",
            open_profile=open_profile,
            recent_settings=2,
            important_settings=["gain"],
        )
        self.gain = FloatSelector(None, 1, 0, 10, label="Gain")
        self.gain.setObjectName("gain")
        self.sidebar.add(self.gain)
        self.workspace = DockWorkspace()
        self.workspace.setObjectName("workspace")
        self.workspace.add_tab("signal", "Signal", QLabel("Signal"))
        self.workspace.add_tab("table", "Table", QPushButton("Save"))
        self.main_widget = self.workspace


def problems_of(change: Callable[[GoodWindow], object], check: str) -> str:
    """What the check says about a good window after ``change``; empty: nothing."""

    def make_window(open_profile: OpenProfile) -> SidebarWindow:
        window = GoodWindow(open_profile)
        change(window)
        return window

    try:
        check_window(make_window, checks=[check])
    except AssertionError as error:
        return str(error)
    return ""


def test_a_good_window_passes_every_check(qapp: QApplication):
    palette, font = qapp.palette(), qapp.font()
    check_window(GoodWindow)
    assert (qapp.palette(), qapp.font()) == (palette, font)


def test_start_finds_a_window_that_flashes_up():
    def change(window: GoodWindow) -> None:
        part = QLabel("Loading")
        part.show()  # still without a parent
        window.workspace.add_tab("late", "Late", part)

    assert 'QLabel "Loading" opened as a window' in problems_of(change, "start")


def test_contents_opens_every_tab_and_finds_errors_in_callbacks():
    def change(window: GoodWindow) -> None:
        def fail(_index: int) -> None:
            raise ValueError("no data for this tab")

        tabs = QTabWidget()
        tabs.addTab(QWidget(), "First")
        tabs.addTab(QWidget(), "Second")
        tabs.currentChanged.connect(fail)
        window.workspace.add_tab("tabs", "Tabs", tabs)

    assert "ValueError: no data for this tab" in problems_of(change, "contents")


def test_themes_finds_icons_and_texts_that_disappear():
    def change(window: GoodWindow) -> None:
        picture = QPixmap(16, 16)
        picture.fill(QColor("#3c3c3c"))
        button = QPushButton(QIcon(picture), "")
        button.setObjectName("record")
        button.setStyleSheet("background: palette(button)")
        text = QLabel("Ready")
        text.setStyleSheet("color: white")
        window.workspace.add_tab("dark", "Dark icon", button)
        window.workspace.add_tab("white", "White text", text)

    found = problems_of(change, "themes")
    assert 'QPushButton "record" in "Dark icon": its icon cannot be seen' in found
    assert 'QLabel "Ready" in "White text": its text cannot be seen' in found
    assert len(found.splitlines()) == 3, found


def test_small_screen_finds_what_is_too_large_and_cut_off():
    def change(window: GoodWindow) -> None:
        wide = QLabel("Wide")
        wide.setMinimumWidth(1500)
        narrow = QPushButton("Start the measurement")
        narrow.setFixedWidth(40)
        window.workspace.add_tab("wide", "Wide", wide)
        window.workspace.add_tab("narrow", "Narrow", narrow)

    found = problems_of(change, "small_screen")
    assert 'The widest part is QLabel "Wide" with 1500 px' in found
    assert 'QPushButton "Start the measurement"' in found
    assert "cut off (40 of" in found


def test_a_text_that_just_got_longer_is_not_cut_off():
    window = QWidget()
    label = QLabel("Level 33 %")
    row = QHBoxLayout(window)
    row.addWidget(label)
    row.addStretch()
    window.show()
    run_events_for(0.02)
    label.setText("Level 33.01 %")  # e.g. from a thread, right before the check
    assert list(testing._cut_off(window)) == []


def test_saved_finds_settings_that_do_not_come_back():
    def without_name(window: GoodWindow) -> None:
        window.sidebar.add(Checkbox(None, "Live"))

    def same_name(window: GoodWindow) -> None:
        window.sidebar.add(second := Checkbox(None, "Live"))
        second.setObjectName("gain")

    class Forgetful(FloatSelector):
        def get(self) -> float:
            return super().get() + 1

    def changes(window: GoodWindow) -> None:
        window.sidebar.add(offset := Forgetful(None, 1, 0, 10, label="Offset"))
        offset.setObjectName("offset")

    assert 'Checkbox "Live" is not saved' in problems_of(without_name, "saved")
    assert '2 settings have the object name "gain"' in problems_of(same_name, "saved")
    assert '"offset" was 2.0 and is 3.0' in problems_of(changes, "saved")


def test_memory_finds_widgets_that_stay():
    kept: list[QWidget] = []

    def change(_window: GoodWindow) -> None:
        kept.append(QWidget())

    assert "3 closed windows leave 3 widgets behind" in problems_of(change, "memory")


def test_problems_can_be_ignored_and_unknown_checks_are_refused():
    def make_window(open_profile: OpenProfile) -> SidebarWindow:
        window = GoodWindow(open_profile)
        window.sidebar.add(Checkbox(None, "Live"))
        return window

    check_window(make_window, checks=["saved"], ignore=['"Live"'])
    with pytest.raises(ValueError, match="tabs"):
        check_window(make_window, checks=["tabs"])
    assert len(set(WINDOW_CHECKS)) == len(WINDOW_CHECKS)


def test_a_profile_in_memory_gives_back_only_what_was_saved():
    profile = MemoryProfile(**{"value/gain": 2.5})
    profile.values["value/gain"] = 3
    assert profile.open().values == {"value/gain": 2.5}
    profile.values["value/gain"] = 4
    profile.save()
    assert profile.open().values == {"value/gain": 4}


def test_lazy_imports():
    check_lazy_imports("json", ["sqlite3"])
    with pytest.raises(AssertionError, match="Importing json loads json.decoder"):
        check_lazy_imports("json", ["json.decoder", "sqlite3"])
    with pytest.raises(AssertionError, match="no_such_module"):
        check_lazy_imports("no_such_module", [])


def test_waiting_for_events():
    calls: list[int] = []
    QTimer.singleShot(0, lambda: calls.append(1))
    run_events_until(lambda: bool(calls))
    run_events_for(0)
    with pytest.raises(AssertionError, match="Still waiting"):
        run_events_until(lambda: False, seconds=0.02)
