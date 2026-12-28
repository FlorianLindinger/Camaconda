"""Buttons, fields, lists and rows of controls."""

from __future__ import annotations

from functools import partial

import pytest
from PySide6.QtCore import QLocale
from PySide6.QtWidgets import (
    QApplication,
    QInputDialog,
    QLabel,
    QMenu,
    QToolButton,
)
from shiboken6 import delete

from ..buttons import Button
from ..choices import Checkbox, Dropdown, SourceDropdown
from ..level_bar import ColoredProgressBar
from ..live_label import LiveLabel
from ..number_fields import FloatSelector, IntSelector
from ..testing import run_events_for
from ..toolbar import ButtonsOrMenu, ScrollingRow
from .helpers import present, returns


def test_progress_bar_clamps(qapp: QApplication):
    bar = ColoredProgressBar(min_val=0.0, max_val=100.0)
    bar.set(130)
    assert bar.get_fill_percent() == 100.0 and bar.get() == 130.0


def test_live_label_waits_while_its_text_is_selected(qapp: QApplication):
    label = LiveLabel("12.5 %")
    label.setSelection(0, 4)
    label.setText("13 %")
    assert label.selectedText() == "12.5" and label.text() == "12.5 %"
    label._release_timer.timeout.emit()
    assert label.text() == "13 %" and not label.hasSelectedText()


def test_source_dropdown(qapp: QApplication):
    selected = []
    dropdown = SourceDropdown(lambda: [("a", "Camera A")], on_change=selected.append)
    dropdown.set("a")
    assert dropdown.widget.currentText() == "Camera A"
    dropdown.trigger()
    dropdown.trigger()
    assert selected == ["a"]


def test_dropdown_triggers_again_after_forget(qapp: QApplication):
    selected = []
    dropdown = SourceDropdown(lambda: [("a", "Camera A")], on_change=selected.append)
    dropdown.set("a")
    dropdown.trigger()
    dropdown.forget_last_trigger()
    dropdown.trigger()
    assert selected == ["a", "a"]


def test_number_selectors_do_not_trigger_while_constructed(qapp: QApplication):
    # Limits that clamp the spin box's initial 0 used to call on_change before the
    # owner (e.g. MainWindow.profile_panels) existed.
    calls: list[float] = []
    IntSelector(calls.append, start_value=1, min_int=1, max_int=10)
    FloatSelector(calls.append, start_value=2.0, min_float=1.0, max_float=10.0)
    assert calls == []

    selector = IntSelector(calls.append, start_value=1, min_int=1, max_int=10)
    selector.widget.setValue(3)
    assert calls == [3]


@pytest.mark.parametrize(
    ("language", "point"),
    [(QLocale.Language.English, "."), (QLocale.Language.German, ",")],
)
def test_a_compact_field_shows_no_trailing_zeros(
    qapp: QApplication, language: QLocale.Language, point: str
):
    previous = QLocale()
    QLocale.setDefault(QLocale(language))
    try:
        field = FloatSelector(None, 2.5, 0, 100, decimals=3, compact=True)
        assert field.widget.lineEdit().text() == f"2{point}5"
        field.set(20)
        assert field.widget.lineEdit().text() == "20"
    finally:
        QLocale.setDefault(previous)


def test_steps_change_the_last_significant_digit(qapp: QApplication):
    field = FloatSelector(None, 100, 0, 1000, 0.001, 3, significant_digits=2)
    field.widget.stepBy(1)
    assert field.get() == 110
    field.widget.stepBy(-1)
    field.widget.stepBy(-1)  # below 100, the last digit is worth less
    assert field.get() == 99


def test_a_field_can_be_deleted_right_after_a_change(
    qapp: QApplication, capsys: pytest.CaptureFixture[str]
):
    for field in (FloatSelector(None, 1, 0, 10), IntSelector(None, 1, 0, 10)):
        field.widget.setValue(5)
        field.widget.stepBy(1)
        delete(field)
    run_events_for(0.05)
    assert "deleted" not in capsys.readouterr().err


def test_step_buttons_change_fields_and_stay_in_the_range(qapp: QApplication):
    values: list[float] = []
    field = FloatSelector(values.append, 100.0, -1e6, 1e7, 1, label="Exp.")
    field.add_slider(inline=True)
    field.add_step_buttons()
    minus, plus = field.findChildren(QToolButton)
    field.set_slider_range((10, 130), logarithmic=True)
    plus.click()
    assert field.get() == pytest.approx(120)
    minus.click()
    assert field.get() == pytest.approx(100)
    plus.click()
    plus.click()
    assert field.get() == 130 and values[-1] == 130
    field.set(500)  # typed beyond the slider: a step up must not jump down
    plus.click()
    assert field.get() == 500
    field.set_slider_range(None)
    plus.click()
    assert field.get() == 501


def test_buttons_or_menu_show_separate_buttons_only_when_the_row_fits(
    qapp: QApplication,
):
    clicks = []
    tooltips = {"A": "Show the first view", "B": "Show the second view"}
    group = ButtonsOrMenu(
        "View",
        ((name, partial(clicks.append, name), text) for name, text in tooltips.items()),
    )
    # starts as a menu, also where it never had room for the buttons
    assert not group.is_expanded()
    assert all(button.isHidden() for button in group.buttons.values())
    row = ScrollingRow()
    row.addWidget(group)
    row.resize(400, 40)
    row.show()
    run_events_for(0.05)
    assert group.is_expanded() and not group.buttons["A"].isHidden()
    assert {
        name: button.toolTip() for name, button in group.buttons.items()
    } == tooltips
    row.resize(present(group.menu_button.sizeHint()).width() + 2, 40)
    run_events_for(0.05)
    assert not group.is_expanded() and not group.menu_button.isHidden()
    assert present(group.menu_button.menu()).toolTipsVisible()
    for action in present(group.menu_button.menu()).actions():
        assert action.toolTip() == tooltips[action.text()]
        action.trigger()
    assert clicks == ["A", "B"]
    row.close()


def test_narrow_row_offers_its_hidden_controls_in_a_menu(
    qapp: QApplication, monkeypatch: pytest.MonkeyPatch
):
    clicks = []
    shown = Checkbox(label="Show")
    frames = IntSelector(start_value=3, max_int=50, label="Frames")
    frames.setToolTip("Enable averaging to choose how many frames to combine.")
    mode = Dropdown(["Signed", "Absolute"], label="Mode")
    button = Button(partial(clicks.append, "open"), "Open")
    row = ScrollingRow()
    row.addWidget(QLabel("always here"))
    optional = (shown, frames, mode, button)
    for control in optional:
        row.addWidget(control, optional=True)
    row.row.addStretch()
    row.resize(900, 40)
    row.show()
    run_events_for(0.05)
    more = present(row.more_button)
    assert more.isHidden() and not any(control.isHidden() for control in optional)

    hidden_counts = []
    for width in range(900, 100, -20):  # the last control hides first
        row.resize(width, 40)
        run_events_for(0.01)
        hidden = [control.isHidden() for control in optional]
        assert hidden == sorted(hidden) and more.isHidden() != any(hidden)
        hidden_counts.append(sum(hidden))
    assert hidden_counts == sorted(hidden_counts) and hidden_counts[-1] == 4

    menu = present(more.menu())
    frames.setEnabled(False)
    menu.aboutToShow.emit()
    disabled_frames = next(
        action for action in menu.actions() if action.text().startswith("Frames:")
    )
    assert menu.toolTipsVisible() and not disabled_frames.isEnabled()
    assert disabled_frames.toolTip() == frames.toolTip()
    frames.setEnabled(True)
    menu.aboutToShow.emit()
    actions = {action.text(): action for action in menu.actions()}
    assert list(actions) == ["Show", "Frames: 3…", "Mode", "Open"]
    actions["Show"].trigger()
    actions["Open"].trigger()
    assert shown.get() and clicks == ["open"]
    monkeypatch.setattr(QInputDialog, "getInt", returns((7, True)))
    assert actions["Frames: 3…"].isEnabled()
    actions["Frames: 3…"].trigger()
    assert frames.get() == 7
    choices = actions["Mode"].menu()
    assert isinstance(choices, QMenu)
    choices.actions()[1].trigger()
    assert mode.get() == "Absolute"
    row.resize(900, 40)
    run_events_for(0.05)
    assert more.isHidden() and not button.isHidden()
    row.close()
