"""Shared test setup: make the app importable and run Qt without a screen."""

import gc
import os
import sys
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    from PySide6.QtWidgets import QApplication

CODE_DIR = Path(__file__).resolve().parents[1]
if str(CODE_DIR) not in sys.path:
    sys.path.insert(0, str(CODE_DIR))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pyapp.DONT_CHANGE.toolkit.log import setup_logging

setup_logging()  # messages reach stdout, where tests read them with capsys


@pytest.fixture(autouse=True)
def _data_in_a_temporary_folder(
    tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Keep tests out of the user's Documents folder."""
    from src import config

    folder = tmp_path_factory.mktemp("data")
    monkeypatch.setattr(config, "CAPTURES_DIR", folder)
    monkeypatch.setattr(config, "DATA_DIR", folder)
    monkeypatch.setattr(config, "CAMERA_DATA_DIR", folder / "cameras")


@pytest.fixture(autouse=True)
def _no_connected_cameras(monkeypatch: pytest.MonkeyPatch) -> None:
    """This computer's USB drivers and network must not change the camera list."""
    monkeypatch.setattr("cameras.usb_driver.windows_usb_drivers", list)
    monkeypatch.setattr("src.gui.window.camera_search.list_network_sources", dict)


@pytest.fixture(scope="session")
def qapp() -> "QApplication":
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance()
    return app if isinstance(app, QApplication) else QApplication([])


@pytest.fixture
def window(qapp: "QApplication", tmp_path: Path):
    """The real window with an empty profile; no camera is chosen yet."""
    from PySide6.QtCore import QCoreApplication, QEvent
    from src.gui.main_window import MainWindow
    from src.gui.sidebar.display import RoiMode

    from tests.helpers import delete_plot_menus, saved_in

    win = MainWindow(open_profile=saved_in(tmp_path / "state"))
    win.show()
    assert win.display_controls.roi_mode_radio.get() == RoiMode.ZOOMED  # default
    win.display_controls.roi_mode_radio.set_and_trigger(RoiMode.ROI)  # most tests
    # most tests: all panels as tabs, with the image in front
    win.workspace.return_to_tabs(win.docks["metrics"], show=False)
    win.docks["full"].raise_()
    try:
        yield win
    finally:
        win.close()
        # Flush queued callbacks while the window still exists. Each closed window
        # otherwise keeps thousands of Qt widgets until the test process exits.
        qapp.processEvents()
        delete_plot_menus(win)
        win.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        # Qt's connections still refer to the Python object, which would keep about
        # 30 MB of images and plot data for each test
        vars(win).update(dict.fromkeys(vars(win)))
        gc.collect()  # not at random during the next test
