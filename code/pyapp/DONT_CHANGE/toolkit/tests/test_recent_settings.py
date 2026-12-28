"""The copies on top of the sidebar: "Recently used" and "Important"."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFileDialog, QLabel, QWidget

from .. import recent_settings
from ..base import ValueWidget
from ..buttons import Button, FilePathSelector
from ..choices import (
    Checkbox,
    ChoiceRow,
    Dropdown,
    RadioButtons,
    SourceDropdown,
)
from ..number_fields import FloatSelector, IntSelector
from ..recent_settings import ImportantSettings, RecentSettings
from ..sidebar import CollapsibleSection
from ..testing import run_events_for
from ..text_field import TextField
from ..windows import SidebarWindow
from .helpers import present, returns
from .test_windows import Profile


class Window(SidebarWindow):
    def __init__(self, profile: Profile | None = None) -> None:
        super().__init__(
            open_profile=lambda: profile,
            recent_settings=2,
            important_settings=["gain", "save", "missing"],
        )
        self.gains: list[float] = []
        self.gain = FloatSelector(self.gains.append, 1, 0, 10, label="Gain")
        self.count = IntSelector(None, 3, 0, 10, label="Count")
        self.grid = Checkbox(label="Grid")
        self.sample = TextField(label="Sample")
        self.data = FilePathSelector(label="Open Data")
        self.unnamed = Checkbox(label="Unnamed")
        self.saved: list[str] = []
        self.save_button = Button(lambda: self.saved.append("yes"), "Save")
        for name, widget in {
            "gain": self.gain,
            "count": self.count,
            "grid": self.grid,
            "sample": self.sample,
            "data": self.data,
            "save": self.save_button,
        }.items():
            widget.setObjectName(name)
        axes = CollapsibleSection("Axes", self.grid, self.unnamed)
        self.sidebar.add(
            CollapsibleSection("Signal", self.gain, self.count),
            CollapsibleSection("View", axes, self.sample, self.data, self.save_button),
        )
        self.resize(700, 700)
        self.show()
        run_events_for(0.05)

    @property
    def recent(self) -> RecentSettings:
        return present(self.recent_settings)

    @property
    def important(self) -> ImportantSettings:
        return present(self.important_settings)


@pytest.fixture
def window(qapp: QApplication) -> Iterator[Window]:
    window = Window()
    yield window
    window.close()


def test_the_settings_the_user_changed_last_are_copied(window: Window):
    assert window.recent.copies == []
    assert window.recent.empty_label.isVisible()
    window.gain.set_and_trigger(4)  # not by the user
    window.unnamed.widget.click()
    run_events_for(0.4)
    assert window.recent.names == []

    for setting in (window.grid, window.count, window.unnamed, window.gain):
        key = Qt.Key.Key_Space if isinstance(setting, Checkbox) else Qt.Key.Key_Up
        QTest.keyClick(setting.widget, key)
        run_events_for(0.02)
    assert window.recent.names == ["gain", "count", "grid"]
    gain, count = window.recent.copies
    assert isinstance(gain, FloatSelector) and gain.get() == window.gain.get()
    assert isinstance(count, IntSelector) and count.get() == 4
    assert not window.recent.empty_label.isVisible()

    window.recent.set_count(3)  # the older ones come back, with their section
    captions = present(window.recent.copies[2].parentWidget()).findChildren(QLabel)
    assert "View › Axes" in [label.text() for label in captions]


def test_a_copy_and_its_setting_follow_each_other(window: Window):
    (gain, save) = window.important.copies
    assert isinstance(gain, FloatSelector) and isinstance(save, Button)
    gain.set_and_trigger(7)
    assert window.gain.get() == 7 and window.gains == [7]
    assert window.recent.names == []  # using a copy does not reorder the list
    window.gain.set(2)
    window.gain.set_maximum(5)
    window.gain.widget.setEnabled(False)
    window.gain.setToolTip("Amplifies")
    window.save_button.set_running_appearance("Saving")
    run_events_for(0.4)
    assert gain.get() == 2 and gain.get_maximum() == 5 and not gain.isEnabled()
    assert gain.toolTip() == "Amplifies"
    assert save.widget.text() == "Saving" and not save.isEnabled()
    assert window.gains == [7]  # following is not a change by the user
    window.save_button.stop_running_appearance()
    run_events_for(0.4)
    save.widget.click()
    assert window.saved == ["yes"]


def test_typed_text_counts_and_is_copied_when_it_is_finished(window: Window):
    editor = window.sample.widget
    QTest.mouseClick(editor, Qt.MouseButton.LeftButton)
    QTest.keyClicks(editor, "Ga")
    run_events_for(0.4)
    assert window.recent.names == []
    QTest.keyClick(editor, Qt.Key.Key_Return)
    run_events_for(0.02)
    assert window.recent.names == ["sample"]

    (copy,) = window.recent.copies
    assert isinstance(copy, TextField)
    QTest.keyClicks(copy.widget, "As")
    run_events_for(0.4)
    assert copy.get() == "GaAs" and window.sample.get() == "Ga"  # still typing
    QTest.keyClick(copy.widget, Qt.Key.Key_Return)
    assert window.sample.get() == "GaAs"


def test_a_file_from_a_dialog_counts(window: Window, monkeypatch: pytest.MonkeyPatch):
    def choose(parent: QWidget, *_args: object) -> tuple[str, str]:
        dialog = QFileDialog(parent)
        dialog.setOption(QFileDialog.Option.DontUseNativeDialog)
        dialog.setModal(True)
        dialog.show()
        run_events_for(0.7)  # longer than the copies wait between two looks
        dialog.close()
        return "data.csv", ""

    monkeypatch.setattr(QFileDialog, "getOpenFileName", choose)
    QTest.mouseClick(window.data.widget, Qt.MouseButton.LeftButton)
    run_events_for(0.4)
    assert window.data.get() == "data.csv" and window.recent.names == ["data"]


def test_the_chosen_settings_are_saved(
    qapp: QApplication, monkeypatch: pytest.MonkeyPatch
):
    profile = Profile()
    first = Window(profile)
    assert first.important.labels()["grid"] == "View › Axes › Grid"
    assert "unnamed" not in first.important.labels()
    monkeypatch.setattr(recent_settings, "edit_item_order", returns(None))
    first.important.choose_button.widget.click()  # cancelled
    assert first.important.names == ["gain", "save", "missing"]
    monkeypatch.setattr(recent_settings, "edit_item_order", returns(["grid", "gain"]))
    first.important.choose_button.widget.click()
    QTest.keyClick(first.count.widget, Qt.Key.Key_Up)
    run_events_for(0.02)
    first.close()

    second = Window(profile)
    grid, gain = second.important.copies
    assert isinstance(grid, Checkbox) and isinstance(gain, FloatSelector)
    assert second.recent.names == ["count"] and len(second.recent.copies) == 1
    second.close()


def test_settings_shown_elsewhere_are_left_out_but_stay_chosen(window: Window):
    important = window.important
    important.leave_out(["gain"])
    assert [type(copy) for copy in important.copies] == [Button]
    assert important.names[0] == "gain"
    important.leave_out(["gain", "save"])
    assert not important.copies and important.section.isVisible()  # has its button
    important.choose_button.hide()
    important.set_names(["gain"])
    assert not important.section.isVisible()
    important.leave_out([])
    assert len(important.copies) == 1 and important.section.isVisible()


def test_an_app_can_mark_the_copies(window: Window):
    marked: list[tuple[QWidget, QWidget]] = []
    window.important.on_copy = lambda setting, copy: marked.append((setting, copy))
    window.important.set_names(["grid"])
    assert marked == [(window.grid, window.important.copies[0])]


def test_the_search_leaves_the_copies_out(window: Window):
    window.sidebar.search.setText("gain")
    window.sidebar._search_timer.timeout.emit()
    assert window.gain.isVisible()
    assert not window.important.section.isVisible()
    assert not window.recent.section.isVisible()
    window.sidebar.search.clear()
    assert window.important.section.isVisible()


def test_settings_can_be_added_and_deleted_later(window: Window):
    late = Checkbox(label="Late")
    late.setObjectName("late")
    window.sidebar.add(late)
    window.watch_settings()
    window.important.set_names(["late", "gain"])
    copy, _gain = window.important.copies
    late.deleteLater()
    QApplication.sendPostedEvents(None, 52)  # DeferredDelete
    run_events_for(0.4)
    assert not copy.isEnabled()
    window.watch_settings()
    assert len(window.important.copies) == 1


def test_a_window_has_the_sections_only_if_asked(qapp: QApplication):
    window = SidebarWindow()
    assert window.recent_settings is None and window.important_settings is None
    window.watch_settings()
    window.close()


def ports() -> list[tuple[str, str]]:
    return [("com3", "Laser"), ("com5", "Stage")]


def test_every_input_can_be_copied(qapp: QApplication):
    changes: list[object] = []
    seen = changes.append
    inputs: list[tuple[ValueWidget[Any, Any], object]] = [
        (Checkbox(seen), True),
        (Dropdown(["A", "B"], seen), "B"),
        (SourceDropdown(ports, seen), "com5"),
        (RadioButtons(seen, ["A", "B"]), 1),
        (ChoiceRow(seen, ["A", "B"], "Row"), 1),
        (IntSelector(seen), 4),
        (FloatSelector(seen), 0.5),
        (TextField(seen), "text"),
        (FilePathSelector(seen), "file.csv"),
    ]
    for setting, value in inputs:
        changes.clear()
        copy = present(setting.make_copy("Label"))
        assert copy.get() == setting.get() != value
        copy.set_and_trigger(value)
        assert setting.get() == value and changes == [value]
        other = present(setting.make_copy("Label"))
        setting.set(copy.get())
        setting.refresh_copy(other)
        assert other.get() == value and changes == [value]


def test_a_copied_list_shows_the_new_entries(qapp: QApplication):
    names = ["A"]
    setting = Dropdown(names)
    setting.refresh_values_on_open(lambda: names)
    copy = setting.make_copy("Names")
    names.append("B")
    copy.widget.showPopup()
    copy.widget.hidePopup()
    assert copy.widget.count() == 2 == setting.widget.count()


def test_a_copied_number_steps_like_its_setting(qapp: QApplication):
    setting = FloatSelector(None, 100, 1, 10000, step=1, decimals=1)
    setting.add_slider()
    setting.set_slider_range((1, 10000), logarithmic=True)
    setting.add_step_buttons()
    copy = setting.make_copy("Exposure")
    assert copy.has_step_buttons and copy.slider is None
    copy.widget.stepUp()
    assert copy.get() == setting.get() == 101
    copy.widget.lineEdit().setText("200")
    copy.widget.stepUp()  # a typed number counts first
    assert copy.get() == setting.get() == 201
