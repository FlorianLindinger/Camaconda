"""Saving the GUI state and calibrations in PyApp's profile, and what a start prints."""

import json
import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pyapp_api
import pytest
from pyapp.DONT_CHANGE.scripts.standalone.user_state import UserState
from pyapp.DONT_CHANGE.toolkit.windows import SidebarWindow
from PySide6.QtCore import QByteArray
from PySide6.QtWidgets import QApplication
from src import config
from src.gui import saved_state

from tests.helpers import returns, saved_in

VALUES = {
    "camera/A / B/units/1/exposure": 12.5,
    "camera/A / B/units/1/image_settings": {"rotation": 90, "mirror": True},
    "window/geometry": QByteArray(b"\x01\xd9\x00\xff"),
    "display/recent_colormaps": ["Gray", "Turbo"],
    "custom/layout": {"state": QByteArray(b"\x00\x01"), "limits": [None, float("inf")]},
}


def test_values_are_the_same_after_saving(qapp: QApplication, tmp_path: Path):
    first = SidebarWindow(open_profile=saved_in(tmp_path))
    for key, value in VALUES.items():
        first.gui_state.setValue(key, value)
    assert first.gui_state.sync()
    again = SidebarWindow(open_profile=saved_in(tmp_path))
    assert {key: again.gui_state.value(key) for key in VALUES} == VALUES


def test_two_running_instances_keep_each_others_changes(
    qapp: QApplication, tmp_path: Path
):
    first = SidebarWindow(open_profile=saved_in(tmp_path)).gui_state
    second = SidebarWindow(open_profile=saved_in(tmp_path)).gui_state
    first.setValue("camera/A/gain", 1.0)
    assert first.sync()
    second.setValue("camera/B/gain", 2.0)
    assert second.sync()
    values = saved_in(tmp_path)().values
    assert (values["camera/A/gain"], values["camera/B/gain"]) == (1.0, 2.0)


def test_the_first_start_says_where_the_data_folder_is(
    qapp: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    new = tmp_path / "new"
    monkeypatch.setattr(pyapp_api, "data_folder", returns(new))
    monkeypatch.setattr(pyapp_api, "open_user_state", _opens(new))
    message = saved_state.prepare_saved_data()
    assert str(new) in message and config.CAMERA_DATA_DIR == new / "cameras"
    saved_in(new)().save()
    assert saved_state.prepare_saved_data() == ""


def test_an_unreadable_profile_is_kept_and_does_not_stop_the_start(
    qapp: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    file = tmp_path / "gui-state.json"
    file.write_text("{broken", encoding="utf-8")
    monkeypatch.setattr(pyapp_api, "open_user_state", _opens(tmp_path))
    state = SidebarWindow(open_profile=saved_state.open_saved_profile).gui_state
    state.setValue("reminder", 50)
    assert state.value("reminder") == 50
    assert not state.sync()
    assert file.read_text(encoding="utf-8") == "{broken"


@pytest.mark.smoke
def test_start_prints_nothing_unexpected(tmp_path: Path):
    """Runs the real main(); a new print or Qt warning at the start fails here."""
    script = f"""
import sys
from pathlib import Path
sys.path.insert(0, {str(config.CODE_DIR)!r})
import pyapp_api
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication
from src import config
from pyapp.DONT_CHANGE.scripts.standalone.user_state import UserState
from tests.helpers import returns, saved_in
folder = Path({str(tmp_path)!r})
config.CAPTURES_DIR = folder
pyapp_api.data_folder = returns(folder)
pyapp_api.open_user_state = lambda _version: saved_in(folder)()
import main
run = QApplication.exec
def run_briefly():
    QTimer.singleShot(3000, QApplication.closeAllWindows)
    return run()
QApplication.exec = staticmethod(run_briefly)
sys.exit(main.main())
"""
    done = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
        env={
            **os.environ,
            "QT_QPA_PLATFORM": "offscreen",
            "QT_FORCE_STDERR_LOGGING": "1",  # else Qt messages skip a pipe
            "PYTHONUTF8": "1",
        },
        check=False,
    )
    # only of the invisible test platform
    offscreen = (
        "This plugin does not support",
        "QFontDatabase:",
        "Note that Qt no longer",
    )
    lines = [
        line
        for line in (done.stdout + done.stderr).splitlines()
        if line.strip() and not line.startswith(offscreen)
    ]
    assert lines == []
    assert done.returncode == 0
    saved = json.loads((tmp_path / "gui-state.json").read_text(encoding="utf-8"))
    assert "window/geometry" in saved["values"]


# --- Private helpers ---


def _opens(folder: Path) -> Callable[[int], UserState]:
    """A stand-in for ``pyapp_api.open_user_state`` with the profile in ``folder``."""

    def open_user_state(_version: int) -> UserState:
        return saved_in(folder)()

    return open_user_state
