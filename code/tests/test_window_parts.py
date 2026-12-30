"""Parts of the main window, each without the window."""

import threading
import time
import weakref
from types import SimpleNamespace
from typing import TYPE_CHECKING, cast

import pytest
from cameras.base import Source
from cameras.simulated import SimulatedBeamCamera
from pyapp.DONT_CHANGE.toolkit.threads import collect_garbage_in_gui_thread
from PySide6.QtCore import QObject, Signal
from src.core.state import Settings
from src.gui.window.camera import CameraManager
from src.gui.window.camera_install import CameraInstaller
from src.gui.window.camera_search import CameraSearch
from src.gui.window.state import WindowState

from tests.helpers import records, run_events_for

if TYPE_CHECKING:
    from src.gui.main_window import MainWindow


def _window(**parts: object) -> "MainWindow":
    """What a part uses of the window: the shared state, the settings and ``parts``."""
    stand_in = SimpleNamespace(state=WindowState(), settings=Settings(), **parts)
    return cast("MainWindow", stand_in)


def test_exposure_text_has_the_unit_of_the_camera():
    window = _window()
    manager = CameraManager(window)
    window.settings.exposure = 1500.0
    assert manager.exposure_text() == ""  # no camera
    window.state.camera = camera = SimulatedBeamCamera()
    camera.exposure_unit = "µs"
    assert manager.exposure_text(" ") == "1.5 ms"
    window.settings.exposure = None
    assert manager.exposure_text() == ""


def test_source_text_tells_whether_a_search_still_runs():
    window = _window()
    search = CameraSearch(window)
    window.state.camera_sources = {"video:1": Source("video:1", "1: Lab camera")}
    assert search.source_text("video:1") == "1: Lab camera"
    assert search.source_text("COM9") == "COM9 (not found)"
    search.searching = True
    assert search.source_text("COM9") == "Looking for the camera…"


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        (Source("x", "", driver_for="usb", install_packages=("a",)), "driver"),
        (Source("x", "", driver_for="usb", replaces_driver=True), "switch"),
        (Source("x", "", install_packages=("a",)), "packages"),
        (Source("x", "", setup_for="IDS peak"), "setup"),
    ],
)
def test_each_install_entry_opens_its_own_question(
    monkeypatch: pytest.MonkeyPatch, source: Source, expected: str
):
    installer = CameraInstaller(_window())
    opened: dict[str, list[tuple[object, ...]]] = {}
    for name, method in (
        ("driver", "_install_usb_driver"),
        ("switch", "switch_usb_driver"),
        ("packages", "install_packages"),
        ("setup", "_show_camera_setup"),
    ):
        monkeypatch.setattr(installer, method, records(opened.setdefault(name, [])))
    installer.open_entry(source)
    assert [name for name, calls in opened.items() if calls] == [expected]


@pytest.mark.usefixtures("qapp")
def test_garbage_of_qt_objects_is_never_collected_in_a_worker_thread():
    # there it can freeze the app: see collect_garbage_in_gui_thread
    class Part(QObject):
        changed = Signal()

        def react(self) -> None: ...

    collect_garbage_in_gui_thread()
    collected_in: list[threading.Thread] = []
    for _ in range(20):
        part = Part()
        part.changed.connect(part.react)
        vars(part)["itself"] = part  # a cycle: only the collector frees it
        weakref.finalize(part, lambda: collected_in.append(threading.current_thread()))
        del part

    kept: list[list[int]] = []

    def work() -> None:
        kept.extend([number] for number in range(200_000))  # Python would collect now

    worker = threading.Thread(target=work)
    worker.start()
    worker.join()
    assert not collected_in
    deadline = time.monotonic() + 10
    while len(collected_in) < 20 and time.monotonic() < deadline:
        run_events_for(0.05)
    assert collected_in == [threading.main_thread()] * 20
