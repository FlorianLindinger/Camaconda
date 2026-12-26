"""Check boxes, lists of choices, buttons, the file path field and the order dialog."""

from __future__ import annotations

from collections.abc import Callable
from functools import partial
from typing import Literal

import pytest
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QListWidget,
    QPushButton,
    QWidget,
)

from ..buttons import Button, FilePathSelector
from ..choices import (
    Checkbox,
    ChoiceHeader,
    ChoiceRow,
    Dropdown,
    RadioButtons,
    SourceDropdown,
)
from ..item_order import complete_order, edit_item_order
from ..text_field import TextField
from .helpers import returns


def test_checkbox_reads_saved_values_of_any_type(qapp: QApplication):
    calls: list[bool] = []
    box = Checkbox(calls.append, "Show")
    for value, expected in (
        (True, True),
        ("False", False),
        (" TRUE ", True),
        (0, False),
    ):
        box.set(value)
        assert box.get() is expected
    assert not calls  # only the user's changes are passed on
    box.widget.click()
    assert calls == [True]


def test_dropdown_refreshes_its_values_when_it_opens(qapp: QApplication):
    calls: list[str] = []
    values = ["Slow", "Fast"]
    dropdown = Dropdown(values, calls.append, label="Mode")
    dropdown.refresh_values_on_open(lambda: values)
    dropdown.set("Fast")
    values.insert(0, "Off")
    dropdown.widget.showPopup()
    dropdown.widget.hidePopup()
    assert [dropdown.widget.itemText(i) for i in range(3)] == ["Off", "Slow", "Fast"]
    assert dropdown.get() == "Fast" and not calls
    dropdown.widget.setCurrentIndex(0)
    assert calls == ["Off"]


def test_the_mouse_wheel_never_changes_a_dropdown(qapp: QApplication):
    dropdown = Dropdown(["Slow", "Fast"])
    wheel = QWheelEvent(
        QPointF(5, 5), QPointF(5, 5), QPoint(), QPoint(0, -120), Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False,
    )  # fmt: skip
    QApplication.sendEvent(dropdown.widget, wheel)
    assert dropdown.get() == "Slow"


def test_source_dropdown_keeps_a_choice_that_is_not_listed_any_more(
    qapp: QApplication, caplog: pytest.LogCaptureFixture
):
    entries = [("a", "Camera A"), ("b", "Camera B")]
    opened: list[str] = []
    dropdown = SourceDropdown(lambda: entries, empty_text="None")
    dropdown.on_open = partial(opened.append, "opened")
    dropdown.set("a")
    entries.pop(0)
    dropdown.widget.showPopup()
    dropdown.widget.hidePopup()
    texts = [dropdown.widget.itemText(i) for i in range(dropdown.widget.count())]
    assert texts == ["None", "Camera B", "a (not found)"]
    assert dropdown.get() == "a" and opened == ["opened"]

    def fail() -> list[tuple[str, str]]:
        raise OSError("no driver")

    dropdown.list_function = fail
    dropdown.widget.showPopup()
    dropdown.widget.hidePopup()
    assert dropdown.get() == "a" and "Could not list the entries" in caplog.text


def test_source_dropdown_describes_an_entry_without_listing(qapp: QApplication):
    state = {"a": "Camera A"}

    def listed() -> list[tuple[str, str]]:
        raise AssertionError("listing can be slow")

    dropdown = SourceDropdown(listed, describe=lambda key: state[key])
    dropdown.set("a")
    assert dropdown.widget.currentText() == "Camera A"
    state["a"] = "Camera A (in use)"
    dropdown.update_text()
    assert dropdown.widget.currentText() == "Camera A (in use)"


@pytest.mark.parametrize("rows", [1, 2])
def test_radio_buttons_pass_on_only_the_users_choice(qapp: QApplication, rows: int):
    calls: list[int | None] = []
    radio = RadioButtons(calls.append, ["A", "B", "C"], rows=rows, columns=3)
    assert radio.get() == 0
    radio.set("2")
    for unusable in (None, "text", 7):
        radio.set(unusable)
    assert radio.get() == 2 and radio.get_text() == "C" and not calls
    radio.buttons[1].click()
    assert calls == [1] and not radio.buttons[2].isChecked()


@pytest.mark.parametrize(
    ("labels", "columns"), [(None, 1), ([], 1), (["A", "B"], 1), (["A"], 0)]
)
def test_radio_buttons_refuse_labels_that_do_not_fit(
    qapp: QApplication, labels: list[str] | None, columns: int
):
    with pytest.raises(ValueError, match="button_labels|columns"):
        RadioButtons(button_labels=labels, columns=columns)


def test_choice_rows_line_up_under_their_header(qapp: QApplication):
    calls: list[int] = []
    choices = ["Left", "Right", "Off"]
    row = ChoiceRow(calls.append, choices, "Plot", start_value=1)
    header = ChoiceHeader(choices)
    for widget in (header, row):
        widget.resize(400, 30)
        widget.show()
    columns = [button.mapTo(row, button.rect().center()).x() for button in row.buttons]
    titles = [title.geometry().center().x() for title in header.findChildren(QWidget)]
    assert all(abs(a - b) <= 3 for a, b in zip(columns, titles))
    assert row.get() == 1 and row.buttons[2].accessibleName() == "Plot: Off"
    row.set(2)
    row.set(9)  # e.g. saved by a version with more columns
    assert row.get() == 2 and not calls
    row.buttons[0].click()
    assert calls == [0]
    header.close()
    row.close()


def test_a_button_shows_that_its_action_runs(qapp: QApplication):
    clicks: list[str] = []
    button = Button(partial(clicks.append, "click"), "Measure", tooltip="Starts it")
    button.widget.setStyleSheet("color: red;")
    button.widget.click()
    button.start_running_appearance()
    assert button.widget.text() == "Measure..." and not button.widget.isEnabled()
    button.set_running_appearance("1 of 2")  # already running: only the text changes
    button.widget.click()
    assert button.widget.text() == "1 of 2" and clicks == ["click"]
    button.stop_running_appearance()
    button.stop_running_appearance()
    assert button.widget.text() == "Measure" and button.widget.isEnabled()
    assert button.widget.styleSheet() == "color: red;"


def test_file_path_field_keeps_its_path_if_the_dialog_is_cancelled(
    qapp: QApplication, monkeypatch: pytest.MonkeyPatch
):
    paths: list[str] = []
    field = FilePathSelector(paths.append, "old.csv", "Open")
    monkeypatch.setattr(QFileDialog, "getOpenFileName", returns(("", "")))
    field.widget.click()
    assert field.get() == "old.csv" and not paths
    monkeypatch.setattr(QFileDialog, "getOpenFileName", returns(("new.csv", "")))
    field.widget.click()
    assert field.get() == "new.csv" and paths == ["new.csv"]


@pytest.mark.parametrize(
    ("mode", "dialog", "answer"),
    [
        ("open", "getOpenFileName", ("new", "")),
        ("save", "getSaveFileName", ("new", "")),
        ("folder", "getExistingDirectory", "new"),
    ],
)
def test_the_file_path_field_asks_for_what_it_needs(
    qapp: QApplication,
    monkeypatch: pytest.MonkeyPatch,
    mode: Literal["open", "save", "folder"],
    dialog: str,
    answer: object,
):
    asked: list[tuple[object, ...]] = []

    def ask(_parent: object, *args: object) -> object:
        asked.append(args)
        return answer

    monkeypatch.setattr(QFileDialog, dialog, ask)
    field = FilePathSelector(
        None, "old", "Choose", mode=mode, file_filter="Data (*.csv)"
    )
    field.widget.click()
    assert field.get() == "new" and asked[0][:2] == ("Choose", "old")
    assert ("Data (*.csv)" in asked[0]) == (mode != "folder")


def test_file_path_field_passes_on_a_finished_change_once(qapp: QApplication):
    calls: list[str] = []
    field = FilePathSelector(calls.append, "a.csv")
    field.path_box.selectAll()
    QTest.keyClicks(field.path_box, "b.csv")
    assert field.get() == "b.csv" and not calls  # still typing
    QTest.keyClick(field.path_box, Qt.Key.Key_Return)
    field.set("c.csv")
    QTest.keyClick(field.path_box, Qt.Key.Key_Return)
    assert calls == ["b.csv"]
    field.set_and_trigger("d.csv")
    assert calls == ["b.csv", "d.csv"]


def test_a_function_set_later_gets_the_users_changes(qapp: QApplication):
    calls: list[object] = []
    dropdown, path = Dropdown(["Slow", "Fast"]), FilePathSelector()
    dropdown.trigger_function = path.trigger_function = calls.append
    dropdown.widget.setCurrentIndex(1)
    QTest.keyClicks(path.path_box, "a")
    QTest.keyClick(path.path_box, Qt.Key.Key_Return)
    assert calls == ["Fast", "a"]


@pytest.mark.parametrize(("rows", "columns"), [(1, 5), (2, 3)])
def test_radio_buttons_find_the_columns_they_need(
    qapp: QApplication, rows: int, columns: int
):
    assert RadioButtons(None, "ABCDE", rows=rows).columns == columns


def test_text_field_passes_on_a_finished_change_once(qapp: QApplication):
    calls: list[str] = []
    field = TextField(calls.append, "Beam 1", label="Name", placeholder_text="None")
    field.widget.selectAll()
    QTest.keyClicks(field.widget, "Beam 2")
    assert field.get() == "Beam 2" and not calls  # still typing
    QTest.keyClick(field.widget, Qt.Key.Key_Return)
    QTest.keyClick(field.widget, Qt.Key.Key_Return)
    assert calls == ["Beam 2"]
    field.set("Beam 3")
    QTest.keyClick(field.widget, Qt.Key.Key_Return)
    assert field.get() == "Beam 3" and calls == ["Beam 2"]


def test_complete_order_drops_unknown_and_appends_new_items():
    assert complete_order(["c", "gone", "a", "c"], ["a", "b", "c"]) == ["c", "a", "b"]


def answer_dialog(
    monkeypatch: pytest.MonkeyPatch, act: Callable[[QDialog], None]
) -> None:
    """Let ``act`` use the next dialog instead of a user."""

    def answer(dialog: QDialog) -> int:
        act(dialog)
        return dialog.result()

    monkeypatch.setattr(QDialog, "exec", answer)


def click(dialog: QDialog, button: QDialogButtonBox.StandardButton) -> None:
    (box,) = dialog.findChildren(QDialogButtonBox)
    box.button(button).click()


def test_items_are_reordered_and_unchecked_ones_left_out(
    qapp: QApplication, monkeypatch: pytest.MonkeyPatch
):
    def act(dialog: QDialog) -> None:
        moves = {button.text(): button for button in dialog.findChildren(QPushButton)}
        (items,) = dialog.findChildren(QListWidget)
        moves["Move up"].click()  # the first item is at the top already
        moves["Move down"].click()
        items.item(2).setCheckState(Qt.CheckState.Unchecked)
        click(dialog, QDialogButtonBox.StandardButton.Ok)

    answer_dialog(monkeypatch, act)
    labels = {"a": "Item A", "b": "Item B", "c": "Item C"}
    parent = QWidget()
    assert edit_item_order(parent, "Order", labels, "abc", checked="abc") == ["b", "a"]
    answer_dialog(
        monkeypatch, partial(click, button=QDialogButtonBox.StandardButton.Cancel)
    )
    assert edit_item_order(parent, "Order", labels, "abc") is None
