"""Saved settings that change elsewhere, cannot be saved, or come from a file."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

import pytest
from PySide6.QtWidgets import QApplication, QLabel, QSplitter

from ..base import ValueWidget
from ..number_fields import FloatSelector
from ..state_store import GuiStateStore
from ..testing import run_events_for
from ..threads import LoopThread
from ..windows import SidebarWindow


class Disk:
    """Stands for the file with the settings that several instances share."""

    def __init__(self) -> None:
        self.values: dict[str, object] = {}
        self.revision = 0
        self.error: Exception | None = None

    def open(self) -> Profile:
        return Profile(self)


class Profile:
    """Like the launcher's profile: refuses to save over the changes of another one."""

    def __init__(self, disk: Disk) -> None:
        self.path = Path("profile.json")
        self.disk = disk
        self.values: dict[str, object] = dict(disk.values)
        self.revision = disk.revision

    def save(self) -> None:
        if self.disk.error is not None:
            raise self.disk.error
        if self.revision != self.disk.revision:
            raise RuntimeError("changed in another instance")
        self.disk.values = dict(self.values)
        self.revision = self.disk.revision = self.disk.revision + 1


class Store(GuiStateStore):
    APP_NAME = "Test"
    PROFILE_FORMAT = "test-settings"

    @classmethod
    def check_values(cls, values: dict[str, object]) -> None:
        if values.get("value/limit") == 99:
            raise ValueError("The limit is too high.")


class SavesItself(QLabel):
    """A widget with its own saved state."""

    def get_saved_state(self) -> dict[str, str]:
        return {"text": self.text()}

    def restore_saved_state(self, state: dict[str, str]) -> None:
        self.setText(state["text"])


class Window(SidebarWindow):
    state_store_type = Store

    def __init__(self, open_profile: Callable[[], Profile]) -> None:
        super().__init__(title="Test", open_profile=open_profile)
        self.limit = FloatSelector(None, 1, 0, 100, label="Limit")
        self.limit.setObjectName("limit")
        self.note = SavesItself("empty")
        self.note.setObjectName("note")
        self.sidebar.add(self.limit, self.note)
        self.main_widget = QLabel("main")
        self.show()
        run_events_for(0.05)


def test_two_instances_keep_each_others_changes(qapp: QApplication):
    disk = Disk()
    disk.values = {"old": 1, "both": 1}
    first, second = Window(disk.open).gui_state, Window(disk.open).gui_state
    first.setValue("first", 1)
    first.setValue("both", 2)
    assert first.sync()
    second.setValue("second", 1)
    second.remove("old")
    assert second.sync() and second.value("first") == 1
    assert disk.values == {"both": 2, "first": 1, "second": 1}


def test_a_failed_save_is_reported_once_and_tried_again(
    qapp: QApplication, caplog: pytest.LogCaptureFixture
):
    disk = Disk()
    store = Window(disk.open).gui_state
    disk.error = OSError("disk full")
    store.setValue("key", 1)
    assert not store.sync() and not store.sync()
    assert caplog.text.count("disk full") == 1
    disk.error = None
    assert store.sync() and disk.values == {"key": 1}


def test_changes_are_saved_without_closing_the_window(
    qapp: QApplication, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(Store, "_SAVE_DELAY_MS", 10)
    disk = Disk()
    window = Window(disk.open)
    window.gui_state.setValue("key", [1, 2])
    run_events_for(0.1)
    assert disk.values == {"key": [1, 2]}


def test_settings_can_be_moved_to_another_computer(qapp: QApplication, tmp_path: Path):
    first = Window(Disk().open)
    first.limit.set(42)
    first.note.setText("hello")
    first.sidebar.set_width(350)
    file = tmp_path / "settings.json"
    first.gui_state.export_profile(file)

    disk = Disk()
    second = Window(disk.open)
    second.gui_state.setValue("only here", 1)
    second.gui_state.load_profile(file)
    assert second.limit.get() == 1  # used at the next start
    third = Window(disk.open)
    assert third.limit.get() == 42 and third.note.text() == "hello"
    assert third.sidebar.get_expanded_width() == 350
    assert not third.gui_state.contains("only here")
    assert "profile/pending" not in disk.values


def test_unusable_settings_files_are_refused(qapp: QApplication, tmp_path: Path):
    window = Window(Disk().open)
    file = tmp_path / "settings.json"
    window.gui_state.export_profile(file)
    good = json.loads(file.read_text(encoding="utf-8"))
    changes: list[tuple[dict[str, object], str]] = [
        ({"format": "other-app"}, "Choose a Test GUI settings"),
        ({"settings": {}}, "window layout"),
        ({"settings": {**good["settings"], "splitter/x": 1}}, "Invalid Test"),
        ({"settings": {**good["settings"], "value/limit": 99}}, "too high"),
    ]
    for change, message in changes:
        with pytest.raises(ValueError, match=message):
            window.gui_state.queue_profile(json.dumps({**good, **change}))
    assert not window.gui_state.contains("profile/pending")
    with pytest.raises(OSError, match="Could not save"):
        window.gui_state.export_profile(tmp_path / "missing" / "settings.json")


def test_a_damaged_pending_file_and_values_do_not_stop_the_start(
    qapp: QApplication, caplog: pytest.LogCaptureFixture
):
    disk = Disk()
    disk.values = {
        "profile/pending": "{",
        "value/limit": "text",
        "custom/note": {"other": 1},
    }
    window = Window(disk.open)
    assert window.limit.get() == 1 and window.note.text() == "empty"
    for message in ("load GUI settings", "restore limit", "restore note"):
        assert f"Could not {message}" in caplog.text
    assert not window.gui_state.contains("profile/pending")


def test_one_failing_setting_does_not_cost_the_others(
    qapp: QApplication, caplog: pytest.LogCaptureFixture
):
    disk = Disk()
    disk.values = {
        "value/device": 3,
        "value/path": "a",
        "value/limit": 7,
        "custom/note": {"text": "hello"},
    }

    def switch_on(_value: float) -> None:
        raise OSError("The device is off.")

    class PathField(ValueWidget[object, QLabel]):
        def __init__(self) -> None:
            super().__init__()
            self.widget = QLabel()

        def get(self) -> object:
            return Path("a")  # not a type that can be saved

        def set(self, value: object) -> None:
            pass

    class DeviceWindow(Window):
        def __init__(self) -> None:
            super().__init__(disk.open)

        def show(self) -> None:  # before the settings are restored
            self.device = FloatSelector(switch_on, 1, 0, 10, label="Device")
            self.device.setObjectName("device")
            self.path_field = PathField()
            self.path_field.setObjectName("path")
            self.sidebar.add(self.device, self.path_field)
            super().show()

    window = DeviceWindow()
    assert (window.device.get(), window.limit.get()) == (3, 7)
    assert window.note.text() == "hello"
    assert "Could not restore device: The device is off." in caplog.text
    window.threads.append(thread := LoopThread(lambda: None))
    window.close()
    assert not thread._thread.isRunning()
    assert "Could not save path" in caplog.text
    assert disk.values["value/device"] == 3 and disk.values["value/limit"] == 7
    assert disk.values["custom/note"] == {"text": "hello"}


def test_equal_object_names_are_reported_at_the_start(
    qapp: QApplication, caplog: pytest.LogCaptureFixture
):
    class TwiceWindow(Window):
        def show(self) -> None:  # before the settings are restored
            for saved in (True, False):  # an unsaved one, such as a copy, is no problem
                field = FloatSelector(
                    None, 1, 0, 100, label="Again", restore_closed_state=saved
                )
                field.setObjectName("limit")
                self.sidebar.add(field)
            note = SavesItself("second")
            note.setObjectName("note")
            splitter = QSplitter()
            splitter.setObjectName("sidebar_main_splitter")
            self.sidebar.add(note, splitter)
            super().show()

    Window(Disk().open)
    assert "object name" not in caplog.text
    TwiceWindow(Disk().open)
    assert '2 settings have the object name "limit"' in caplog.text
    assert (
        '2 widgets with their own saved state have the object name "note"'
        in caplog.text
    )
    assert '2 splitters have the object name "sidebar_main_splitter"' in caplog.text


def test_after_a_reset_the_next_start_uses_the_defaults(qapp: QApplication):
    disk = Disk()
    window = Window(disk.open)
    window.limit.set(42)
    window.close()
    assert disk.values["value/limit"] == 42
    window = Window(disk.open)
    window.gui_state.reset()
    window.close()
    assert disk.values == {}
    assert Window(disk.open).limit.get() == 1


def test_a_window_closed_at_once_keeps_the_saved_values(qapp: QApplication):
    disk = Disk()
    disk.values = {"value/limit": 42}
    window = SidebarWindow(title="Test", open_profile=disk.open)
    limit = FloatSelector(None, 1, 0, 100, label="Limit")
    limit.setObjectName("limit")
    window.sidebar.add(limit)
    window.close()  # before the first turn of the event loop, which restores
    assert disk.values["value/limit"] == 42


def test_values_are_converted_to_the_type_asked_for(qapp: QApplication):
    store = Window(Disk().open).gui_state
    store.setValue("flag", "true")
    store.setValue("number", "3")
    store.setValue("name", "Gray")
    store.setValue("names", ["Gray", 1])
    assert store.value("flag", type=bool) is True
    assert store.value("number", type=int) == 3
    assert store.value("name", type=list) == ["Gray"]
    assert store.value("missing", 5) == 5
    assert store.string_list("name") == ["Gray"]
    assert store.string_list("names") == ["Gray", "1"]
    assert store.string_list("number", ["x"]) == ["3"]
    assert store.string_list("missing", ["x"]) == ["x"]
    assert store.allKeys() == ["flag", "name", "names", "number"]
