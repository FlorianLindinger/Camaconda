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
from PySide6.QtCore import QByteArray, QPoint, QSettings
from PySide6.QtWidgets import QApplication
from src import config
from src.gui import saved_state
from src.gui.widgets.windows import SidebarWindow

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


def test_data_of_earlier_versions_is_imported_once(
    qapp: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    old, new = tmp_path / "old", tmp_path / "new"
    ini = QSettings(str(old / "gui_state.ini"), QSettings.Format.IniFormat)
    for key, value in VALUES.items():
        ini.setValue(key, value)
    ini.sync()
    (old / "gui_state.diff.tiff").write_bytes(b"reference")
    pixels = Path("cameras/generic/unit/raw16/dead_pixels.json")
    (old / pixels).parent.mkdir(parents=True)
    (old / pixels).write_text("[[1, 2]]", encoding="utf-8")
    monkeypatch.setattr(config, "OLD_DATA_DIR", old)
    monkeypatch.setattr(pyapp_api, "data_folder", returns(new))
    monkeypatch.setattr(pyapp_api, "open_user_state", _opens(new))

    message = saved_state.prepare_saved_data()
    assert str(new) in message and str(old) in message
    assert "settings and window layout, calibration of 1 camera." in message
    assert config.CAMERA_DATA_DIR == new / "cameras"
    assert (new / pixels).read_text(encoding="utf-8") == "[[1, 2]]"
    assert (new / "gui-state.diff.tiff").read_bytes() == b"reference"
    state = SidebarWindow(open_profile=saved_in(new)).gui_state
    exposure = state.value("camera/A / B/units/1/exposure", type=float)
    assert exposure == 12.5
    assert state.value("window/geometry") == VALUES["window/geometry"]
    assert (old / "gui_state.ini").is_file()

    # Later changes stay: neither a reset nor a deleted file brings the old data back.
    state.reset()
    state.save_state()
    (new / pixels).unlink()
    assert saved_state.prepare_saved_data() == ""
    assert saved_in(new)().values == {}
    assert not (new / pixels).exists()


def test_the_first_start_says_where_the_data_folder_is(
    qapp: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    new = tmp_path / "new"
    monkeypatch.setattr(config, "OLD_DATA_DIR", tmp_path / "none")
    monkeypatch.setattr(pyapp_api, "data_folder", returns(new))
    monkeypatch.setattr(pyapp_api, "open_user_state", _opens(new))
    message = saved_state.prepare_saved_data()
    assert str(new) in message and "Imported" not in message
    saved_in(new)().save()
    assert saved_state.prepare_saved_data() == ""


def test_data_of_an_older_folder_is_imported_on_request(
    qapp: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    old, new = tmp_path / "Camaconda-1.1.1", tmp_path / "new"
    data = old / "code/src/local_data"
    ini = QSettings(str(data / "gui_state.ini"), QSettings.Format.IniFormat)
    for key, value in VALUES.items():
        ini.setValue(key, value)
    ini.setValue("window/state", QByteArray(b"\x01"))
    ini.sync()
    (data / "gui_state.diff.tiff").write_bytes(b"reference")
    for camera in ("known", "unknown"):
        (data / "cameras/generic" / camera).mkdir(parents=True)
        (data / "cameras/generic" / camera / "limits.json").write_text("{}")
    (new / "cameras/generic/known").mkdir(parents=True)
    monkeypatch.setattr(config, "CAMERA_DATA_DIR", new / "cameras")

    store = saved_state.CamacondaStateStore(
        saved_in(new), SidebarWindow(open_profile=saved_in(tmp_path / "unused"))
    )
    store.setValue("display/only_here", 1)
    with pytest.raises(FileNotFoundError, match=r"1\.1\.1"):
        saved_state.import_old_version(tmp_path, store)
    skipped = saved_state.import_old_version(old, store)
    assert skipped == [data / "cameras/generic/known"]
    assert not (new / "cameras/generic/known/limits.json").exists()
    assert (new / "cameras/generic/unknown/limits.json").is_file()
    assert (new / "gui-state.diff.tiff").read_bytes() == b"reference"

    window = SidebarWindow(open_profile=saved_in(tmp_path / "unused"))
    again = saved_state.CamacondaStateStore(saved_in(new), window)
    assert again.value("camera/A / B/units/1/exposure", type=float) == 12.5
    assert again.value("window/geometry") == VALUES["window/geometry"]
    assert not again.contains("display/only_here")


def test_an_unusual_old_setting_is_skipped(
    qapp: QApplication, tmp_path: Path, caplog: pytest.LogCaptureFixture
):
    path = tmp_path / "gui_state.ini"
    ini = QSettings(str(path), QSettings.Format.IniFormat)
    ini.setValue("good", 7)
    ini.setValue("unusual", QPoint(1, 2))  # has no JSON form
    ini.sync()
    saved_state.import_gui_state(path, saved_in(tmp_path)())
    assert {k: str(v) for k, v in saved_in(tmp_path)().values.items()} == {"good": "7"}
    assert "Skipped the setting unusual" in caplog.text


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
config.OLD_DATA_DIR = folder / "old"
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
