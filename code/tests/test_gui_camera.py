"""Choosing, setting up and controlling cameras."""

import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np
import pytest
from pyapp.DONT_CHANGE.toolkit.choices import SourceDropdown
from pyapp.DONT_CHANGE.toolkit.sidebar import CollapsibleSection
from PySide6.QtCore import QCoreApplication, QEvent, QPoint, QRect, QSize, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QMessageBox, QPushButton, QWidget
from src import config
from src.analysis.processing import ColormapMode
from src.core.state import Status
from src.gui.bottom_bar import BarPlacement
from src.gui.sidebar.display import RoiMode

from tests.helpers import (
    present,
    records,
    returns,
    run_events_for,
    save_values,
    saved_in,
    show_camera_image,
)

if TYPE_CHECKING:
    from src.gui.main_window import MainWindow


def test_simulated_source_runs_with_fit(window: "MainWindow"):
    window.resize(3200, window.height())  # room for every readout
    window.advanced_controls.simulated_beam_checkbox.set_and_trigger(True)
    window.bar_controls.readout_places["fit_minor"].set_and_trigger(BarPlacement.BOTTOM)
    window.docks["profile"].raise_()
    label = window.bars.status_readouts
    hover = ""
    deadline = time.monotonic() + 15.0
    while "Beam in the fitted image" not in hover and time.monotonic() < deadline:
        run_events_for(0.1)  # the bar shows a new fit a little later
        hover = "\n".join(s[3] for s in label.fit_segments + label.general_segments)
    assert window.acquisition.camera.connected
    assert window.windowTitle() == f"{config.APP_NAME}   [NOT A REAL CAMERA]"
    assert window.shared.fit_result.get() is not None
    assert "Fit error" in hover
    assert "Beam in the fitted image: about" in hover
    assert "Limited by camera" in hover  # paced
    assert window.bars.status_readouts.text()


def test_power_warning_banner_and_label(window: "MainWindow"):
    run_events_for(0.2)
    image_before = window.image_view.mapTo(window, QPoint())
    size_before = window.image_view.size()
    sidebar_before = window.sidebar.column.mapTo(window, QPoint())
    window.status_reports.on_status(Status(max_percent=100.0))
    assert window.get_banner_showing_state()
    assert present(window.centralWidget()).autoFillBackground()
    window.status_reports.on_status(Status(max_percent=120.0))
    assert window.get_banner_showing_state()
    present(present(window.centralWidget()).layout()).activate()
    run_events_for(0.1)
    # drawn over the top of all panels, below their tabs: nothing moves
    assert window.image_view.mapTo(window, QPoint()) == image_before
    assert window.image_view.size() == size_before
    banner = window.top_banner
    assert banner.mapTo(window, QPoint()).y() == image_before.y()
    assert banner.width() == window.workspace.width()
    # the mouse reaches the image below it
    center = banner.mapTo(window, banner.rect().center())
    assert window.childAt(center) is window.image_view.viewport()
    # over the panels only: the sidebar stays where it was and stays clickable
    assert window.sidebar.column.mapTo(window, QPoint()) == sidebar_before
    banner_left = window.top_banner.mapTo(window, QPoint()).x()
    assert banner_left >= sidebar_before.x() + window.sidebar.column.width()
    assert window.power_label.text() == "120"  # real value, bar stops at 100 %
    assert window.power_bar.get_fill_percent() == 100.0
    window.status_reports.on_status(Status(max_percent=50.0))
    assert not present(window.centralWidget()).autoFillBackground()
    assert window.get_banner_showing_state()  # kept: the signal may come back
    window.status_reports.on_status(Status(max_percent=120.0))
    window.status_reports.on_status(Status(max_percent=50.0))
    run_events_for(config.BANNER_HOLD_S * 0.6)
    assert window.get_banner_showing_state()  # the dip restarted the wait
    run_events_for(config.BANNER_HOLD_S * 0.6)
    assert not window.get_banner_showing_state()


def test_warning_covers_every_tab_and_is_cut_out_of_the_3d_window(
    window: "MainWindow",
):
    from PySide6.QtGui import QWindow

    window.status_reports.on_status(Status(max_percent=120.0))
    banner = window.top_banner
    area = present(banner.parentWidget())
    for key in ("profile", "alignment", "full"):
        window.docks[key].raise_()
        run_events_for(0.1)
        assert banner.isVisible()
        # in front of the workspace, also after a panel in it was raised
        order = area.children()
        assert order.index(banner) > order.index(window.workspace)
    # the 3D view is a window of its own, which the system draws over the banner
    native = QWindow()
    native.setGeometry(QRect(banner.mapToGlobal(QPoint(0, 30)), QSize(200, 300)))
    window.warning_banner.cut_out_of(native)
    left = banner.height() - 30
    assert native.mask().boundingRect() == QRect(0, left, 200, 300 - left)
    window.set_banner_showing_state(False)
    assert native.mask().isEmpty()


def test_power_warning_toggle_confirms_and_restores_per_camera(
    window: "MainWindow", tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    from cameras import Camera
    from src.core.saving import load_camera_limits

    monkeypatch.setattr(config, "CAMERA_DATA_DIR", tmp_path)
    camera, other, reconnected = Camera(), Camera(), Camera()
    camera.serial_number = reconnected.serial_number = "first"
    other.serial_number = "second"
    window.camera_manager.on_source_changed(camera)
    checkbox = window.advanced_controls.disable_power_warning_checkbox
    window.status_reports.on_status(Status(max_percent=110.0))
    assert window.get_banner_showing_state()

    monkeypatch.setattr(QMessageBox, "question", returns(QMessageBox.StandardButton.No))
    checkbox.widget.click()
    assert not checkbox.get() and window.get_banner_showing_state()
    assert not list(tmp_path.rglob("limits.json"))

    monkeypatch.setattr(
        QMessageBox, "question", returns(QMessageBox.StandardButton.Yes)
    )
    checkbox.widget.click()
    assert checkbox.get() and not window.get_banner_showing_state()
    assert not present(window.centralWidget()).autoFillBackground()
    assert window.mode_banner.isVisible()
    assert "HIGH POWER BANNER DISABLED" in window.mode_banner.text()
    assert window.power_label.text() == "110"
    window.settings.source = "first"
    window.camera_manager.on_connection_lost("first")
    assert window.get_banner_showing_state()
    assert "CAMERA DISCONNECTED" in window.top_banner.text()

    load_camera_limits(other)
    window.camera_manager.on_source_changed(other)
    assert not checkbox.get() and window.mode_banner.isHidden()
    load_camera_limits(reconnected)
    window.camera_manager.on_source_changed(reconnected)
    assert checkbox.get() and window.mode_banner.isVisible()
    window.status_reports.on_status(Status(max_percent=110.0))
    assert not window.get_banner_showing_state()
    checkbox.widget.click()
    assert not checkbox.get() and window.mode_banner.isHidden()
    assert window.get_banner_showing_state()
    restored = Camera()
    restored.serial_number = camera.serial_number
    load_camera_limits(restored)
    assert restored.power_warning_enabled


def test_power_saturation_requests_windows_attention_and_tray_message(
    window: "MainWindow", monkeypatch: pytest.MonkeyPatch
):
    alerts: list[tuple[object, ...]] = []
    notices: list[tuple[object, ...]] = []
    monkeypatch.setattr(QApplication, "platformName", lambda: "windows")
    monkeypatch.setattr(QApplication, "alert", records(alerts))
    monkeypatch.setattr(window.status_reports, "_show_tray_message", records(notices))
    window.signals.power_saturated.emit(100)
    assert alerts == [(window, 6000)] and not notices  # off by default
    window.advanced_controls.power_notification_checkbox.set_and_trigger(True)
    window.signals.power_saturated.emit(100)
    assert "100.0 %" in str(notices[0][1])


def test_open_source_list_keeps_all_entries_without_the_selected_camera(
    window: "MainWindow", monkeypatch: pytest.MonkeyPatch
):
    from cameras import Source

    monkeypatch.setattr(
        "src.gui.window.camera_search.list_sources",
        lambda all_installs=False, network=None: [
            Source("video:0", "Webcam", "0"),
            Source("video:1", "Integrated Camera", "1", integrated=True),
        ],
    )
    run_events_for(0.5)  # the copies are rebuilt once after the start
    original = window.camera_controls.source_dropdown
    copy = next(
        dropdown
        for dropdown in window.sidebar.findChildren(SourceDropdown)
        if dropdown is not original and dropdown.isVisible()
    )
    original.set("gone")  # selected, but unplugged
    for dropdown in (original, copy):
        dropdown.widget.showPopup()
        run_events_for(0.5)  # longer than the copies need to follow
        keys = [dropdown.widget.itemData(i) for i in range(dropdown.widget.count())]
        assert keys == ["", "video:0", "video:1", "gone"]
        assert dropdown.get() == "gone"
        dropdown.widget.hidePopup()


def test_dead_pixel_ctrl_click_maps_to_raw(
    window: "MainWindow", tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    from src import config

    monkeypatch.setattr(config, "CAMERA_DATA_DIR", tmp_path)
    window.advanced_controls.simulated_beam_checkbox.set_and_trigger(True)
    deadline = time.monotonic() + 15  # looking for real cameras can take seconds
    # a frame too: its size tells which camera pixel a click means
    while (
        window.state.camera is None or window.shared.display_frame.get() is None
    ) and time.monotonic() < deadline:
        run_events_for(0.1)
    window.dead_pixel_controls.toggle_pixel(10, 20)  # x, y in the shown image
    assert (20, 10) in present(window.state.camera).dead_pixels
    window.dead_pixel_controls.toggle_pixel(10, 20)
    assert (20, 10) not in present(window.state.camera).dead_pixels


def test_detected_dead_pixels_are_previewed_confirmed_and_undoable(
    window: "MainWindow", tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    from src import config
    from src.core.saving import save_background_image

    monkeypatch.setattr(config, "CAMERA_DATA_DIR", tmp_path)
    window.advanced_controls.simulated_beam_checkbox.set_and_trigger(True)
    run_events_for(1.0)
    frame = window.shared.analysis_frame.get()
    assert frame is not None
    background = np.random.default_rng(0).normal(1000, 5, frame.shape)
    background[20, 10] = 5000
    save_background_image(background, present(window.state.camera))
    window.settings.rotation_deg = 0
    window.settings.mirror = False
    window.dead_pixel_controls.toggle_pixel(
        3, 4
    )  # marked by hand first: (row 4, column 3)
    shown = []

    def answer(button: QMessageBox.StandardButton) -> Callable[..., object]:
        def question(*_args):
            shown.append(list(window.image_view._highlighted_pixels))
            return button

        return question

    monkeypatch.setattr(QMessageBox, "question", answer(QMessageBox.StandardButton.No))
    window.dead_pixel_controls.detect()
    assert shown == [[(10, 20)]]  # circled at (x, y) while asking
    assert window.image_view._highlighted_pixels == []
    assert present(window.state.camera).dead_pixels == ((4, 3),)

    monkeypatch.setattr(QMessageBox, "question", answer(QMessageBox.StandardButton.Yes))
    window.dead_pixel_controls.detect()
    assert present(window.state.camera).dead_pixels == ((4, 3), (20, 10))
    window.dead_pixel_controls.clear()
    assert present(window.state.camera).dead_pixels == ()
    window.dead_pixel_controls.undo_dead_button.widget.click()
    assert present(window.state.camera).dead_pixels == ((4, 3), (20, 10))
    window.dead_pixel_controls.undo_dead_button.widget.click()
    assert present(window.state.camera).dead_pixels == ((4, 3),)
    window.dead_pixel_controls.undo_dead_button.widget.click()
    assert present(window.state.camera).dead_pixels == ()
    assert not window.dead_pixel_controls.undo_dead_button.isEnabled()


def test_new_camera_type_starts_at_minimum_exposure(
    window: "MainWindow", monkeypatch: pytest.MonkeyPatch
):
    from cameras.simulated import SimulatedBeamCamera

    monkeypatch.setattr(SimulatedBeamCamera, "exposure_unit", "µs", raising=False)
    monkeypatch.setattr(SimulatedBeamCamera, "set_exposure", returns(None))
    monkeypatch.setattr(SimulatedBeamCamera, "exposure_limits", returns((4.0, 30000.0)))
    camera = SimulatedBeamCamera()
    window.state.camera = camera
    window.camera_manager._load_camera_settings(camera)
    assert window.settings.exposure == 4.0
    assert window.camera_controls.exposure_selector.get() == 0.004
    # remembered: the next time the stored value wins over the minimum
    window.camera_controls.exposure_selector.set_and_trigger(0.010)
    window.camera_manager._load_camera_settings(camera)
    assert window.settings.exposure == 10.0


def test_picking_a_camera_ends_the_simulation(window: "MainWindow"):
    from cameras.simulated import SIMULATED_KEY

    assert SIMULATED_KEY not in dict(window.camera_search.source_entries())
    window.camera_controls.source_dropdown.set_and_trigger("video:7")
    window.advanced_controls.simulated_beam_checkbox.set_and_trigger(True)
    assert (
        window.settings.source
        == window.camera_controls.source_dropdown.get()
        == SIMULATED_KEY
    )
    assert (
        window.camera_controls.source_dropdown.widget.currentText()
        == "Debug: Simulated beam"
    )
    assert SIMULATED_KEY in dict(window.camera_search.source_entries())
    assert window.camera_controls.source_dropdown.isEnabled()
    window.advanced_controls.simulated_beam_checkbox.set_and_trigger(False)
    assert (
        window.settings.source
        == window.camera_controls.source_dropdown.get()
        == "video:7"
    )
    assert SIMULATED_KEY not in dict(window.camera_search.source_entries())
    window.advanced_controls.simulated_beam_checkbox.set_and_trigger(True)
    window.camera_controls.source_dropdown.set_and_trigger("video:7")
    assert not window.advanced_controls.simulated_beam_checkbox.get()
    assert window.settings.source == "video:7"
    assert window.camera_controls.source_dropdown.widget.findData(SIMULATED_KEY) == -1


def test_camera_menu_usb_and_success_order(
    window: "MainWindow", monkeypatch: pytest.MonkeyPatch
):
    from cameras import Camera, Source

    sources = [
        Source("video:0", "Integrated Camera", "internal", 300, integrated=True),
        Source("video:1", "Older USB camera", "usb-older", 100),
        Source("video:2", "Other camera", "other"),
        Source("video:3", "Last successful camera", "last-successful"),
        Source("video:4", "Newer USB camera", "usb-newer", 200),
    ]
    monkeypatch.setattr(
        "src.gui.window.camera_search.list_sources",
        lambda all_installs=False, network=None: sources.copy(),
    )
    assert not window.advanced_controls.hide_integrated_camera.get()  # shown by default
    window.advanced_controls.hide_integrated_camera.set_and_trigger(True)
    window.camera_search.source_entries()
    window.settings.source = window.acquisition.camera.source = "video:3"
    window.camera_manager.on_source_changed(Camera())
    assert window.gui_state.value("camera/recent_successes", type=list) == [
        "last-successful"
    ]
    assert list(dict(window.camera_search.source_entries())) == [
        "video:4",
        "video:1",
        "video:3",
        "video:2",
    ]
    window.advanced_controls.hide_integrated_camera.set_and_trigger(False)
    assert window.camera_search.source_entries()[-1][0] == "video:0"
    window.settings.source = window.acquisition.camera.source = ""


def test_new_pointgrey_starts_at_minimum_exposure_and_zero_gain(
    window: "MainWindow",
    monkeypatch: pytest.MonkeyPatch,
):
    from cameras.flir_pointgrey.camera import PointGreyCamera

    camera = PointGreyCamera()
    monkeypatch.setattr(camera, "exposure_limits", returns((20.0, 30_000.0)))
    monkeypatch.setattr(camera, "gain_limits", returns((0.0, 20.0)))
    monkeypatch.setattr(window.state, "camera", camera)

    window.camera_manager._load_camera_settings(camera)

    assert window.settings.exposure == 20.0
    assert window.settings.gain == 0.0


def test_exposure_and_gain_sliders(window: "MainWindow"):
    window._sidebar_sections["Camera"].set(True)  # starts folded
    selector = window.camera_controls.exposure_selector
    selector.set_slider_range((10.0, 10000.0), logarithmic=True)
    assert present(selector.slider).isVisibleTo(window)
    present(selector.slider).setValue(
        present(selector.slider).maximum() // 3
    )  # 1/3 of 3 decades
    assert window.settings.exposure == pytest.approx(100.0, rel=0.01)
    selector.set_and_trigger(1000.0)
    assert present(selector.slider).value() == round(
        2 / 3 * present(selector.slider).maximum()
    )
    selector.set_slider_range(None)
    assert not present(selector.slider).isVisibleTo(window)
    gain = window.camera_controls.gain_selector
    gain.set_slider_range((0.0, 20.0))
    assert present(gain.slider).isVisibleTo(window)
    present(gain.slider).setValue(present(gain.slider).maximum() // 2)
    assert window.settings.gain == pytest.approx(10.0)


def test_pixel_size_is_unset_until_configured_or_remembered(window: "MainWindow"):
    from cameras.generic.camera import GenericCamera
    from cameras.simulated import SimulatedBeamCamera

    assert window.settings.pixel_size_um is None
    generic = GenericCamera()
    window.camera_manager.on_source_changed(generic)
    assert window.camera_controls.pixel_size_selector.widget.text() == "Unset"
    window.camera_controls.pixel_size_selector.set_and_trigger(4.2)
    window.camera_manager.on_source_changed(SimulatedBeamCamera())
    assert window.settings.pixel_size_um == 12.0
    window.camera_manager.on_source_changed(generic)
    assert window.settings.pixel_size_um == 4.2
    window.camera_controls.pixel_size_selector.set_and_trigger(0.0)
    window.camera_manager.on_source_changed(generic)
    assert window.settings.pixel_size_um is None


def test_check_conditions_follows_the_camera(window: "MainWindow"):
    from src.gui.readiness import readiness_checks

    window.status_reports.check_conditions()
    dialog = present(window.status_reports._readiness_dialog)
    assert "1 to look at" in dialog.summary.text()  # no camera
    window.advanced_controls.simulated_beam_checkbox.set_and_trigger(True)
    deadline = time.monotonic() + 10
    while window.state.camera is None and time.monotonic() < deadline:
        run_events_for(0.1)
    window.camera_manager._set_pixel_size(None)
    window.settings.gain = 1.0
    run_events_for(1)
    problems = {c.key: c.problems for c in window.status_reports._readiness()}
    assert (
        problems["camera"] == () and problems["background"] and problems["pixel_size"]
    )

    def click(title: str) -> None:
        buttons = {b.text(): b for b in dialog.findChildren(QPushButton)}
        buttons[title].click()

    click("Show Setting")
    run_events_for(0.3)
    assert window.camera_controls.pixel_size_selector.isVisible()
    window.camera_manager._set_pixel_size(3.0)
    # Exercise the timer-driven row replacement even on a fast test run.
    dialog.refresh()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    click("Take Background")
    deadline = time.monotonic() + 10
    while not window.settings.subtract_background and time.monotonic() < deadline:
        run_events_for(0.1)
    run_events_for(0.6)
    problems = {
        check.key: check.problems for check in window.status_reports._readiness()
    }
    assert problems["background"] == () == problems["pixel_size"]
    titles = {check.key: check.title for check in window.status_reports._readiness()}
    assert "3 µm" in titles["pixel_size"] and "12 µm" in titles["pixel_size"]
    assert "subtracted" in titles["background"] and "gain" in titles["background"]
    # every quality problem shows up somewhere
    flags = {
        "General": ["Camera average still filling", "ROI outside image", "New problem"],
        "Gaussian": ["Fit error 50% — review fit", "Fit average still filling"],
        "D80": ["D80 circle reaches ROI edge — enlarge ROI"],
    }
    window.settings.fit_enabled = True
    checks = readiness_checks(flags, window.state.camera, window.settings, ["d80_px"])
    listed = sorted(problem for check in checks for problem in check.problems)
    assert listed == sorted(problem for found in flags.values() for problem in found)


def test_camera_source_restores_after_debug_is_turned_off(
    qapp: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    from src.gui.main_window import MainWindow

    # Preserve the prior selection even when the physical camera is unplugged.
    monkeypatch.setattr(
        "src.gui.window.camera_search.list_sources",
        lambda all_installs=False, network=None: [],
    )
    monkeypatch.setattr("src.core.camera_handler.CameraHandler.connect", returns(False))
    path = tmp_path / "state"
    selection = {"active": "simulated", "last_camera": "video:7"}
    save_values(path, {"camera/source_selection": selection})

    first = MainWindow(open_profile=saved_in(path))
    assert first.advanced_controls.simulated_beam_checkbox.get()
    first.advanced_controls.simulated_beam_checkbox.set_and_trigger(False)
    assert first.camera_controls.source_dropdown.get() == "video:7"
    first.close()

    second = MainWindow(open_profile=saved_in(path))
    assert not second.advanced_controls.simulated_beam_checkbox.get()
    assert (
        second.settings.source
        == second.camera_controls.source_dropdown.get()
        == "video:7"
    )
    second.close()


@pytest.mark.parametrize("fails", [False, True])
def test_start_looks_for_the_camera_in_the_background(
    qapp: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fails: bool
):
    from cameras import Source
    from src.gui.main_window import MainWindow

    search_may_end = threading.Event()
    threads: list[str] = []
    connected: list[bool] = []

    def slow_search(all_installs: bool = False, network: object = None) -> list[Source]:
        threads.append(threading.current_thread().name)
        assert search_may_end.wait(10)
        if fails:
            raise OSError("broken driver")
        return [Source("video:7", "7: Lab camera", "7")]

    def connect(*_args: object, **_kwargs: object) -> bool:
        connected.append(search_may_end.is_set())
        return False

    monkeypatch.setattr("src.gui.window.camera_search.list_sources", slow_search)
    monkeypatch.setattr("src.core.camera_handler.CameraHandler.connect", connect)
    selection = {"active": "video:7", "last_camera": "video:7"}
    save_values(tmp_path, {"camera/source_selection": selection})
    window = MainWindow(open_profile=saved_in(tmp_path))
    try:
        dropdown = window.camera_controls.source_dropdown
        assert window.settings.source == dropdown.get() == "video:7"
        window.show()
        run_events_for(0.6)  # the copies of the dropdown appear meanwhile
        assert dropdown.widget.currentText() == "Looking for the camera…"
        assert dict(window.camera_search.source_entries()) == {}  # no second search
        assert threads == ["camera-search"] and not connected
        search_may_end.set()
        run_events_for(0.6)
        name = "video:7 (not found)" if fails else "7: Lab camera"
        shown = {
            each.widget.currentText()
            for each in window.findChildren(SourceDropdown)
            if each.get() == "video:7"
        }
        assert shown == {name}
        assert connected and all(connected) and len(threads) == 1
    finally:
        search_may_end.set()
        window.close()


def test_camera_connects_although_the_search_hangs(
    qapp: QApplication,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
):
    from src import config
    from src.gui.main_window import MainWindow

    search_may_end = threading.Event()
    connected = threading.Event()

    def hang(all_installs: bool = False, network: object = None) -> list[object]:
        search_may_end.wait(10)
        return []

    def connect(*_args: object, **_kwargs: object) -> bool:
        connected.set()
        return False

    monkeypatch.setattr(config, "CAMERA_SEARCH_WAIT_MS", 200)
    monkeypatch.setattr("src.gui.window.camera_search.list_sources", hang)
    monkeypatch.setattr("src.core.camera_handler.CameraHandler.connect", connect)
    selection = {"active": "video:7", "last_camera": "video:7"}
    save_values(tmp_path, {"camera/source_selection": selection})
    window = MainWindow(open_profile=saved_in(tmp_path))
    try:
        run_events_for(0.6)
        assert connected.is_set()
        assert "takes longer than usual" in capsys.readouterr().out
    finally:
        search_may_end.set()
        window.close()


def test_bit_depth_choice_is_offered_only_by_cameras_with_several(
    window: "MainWindow", monkeypatch: pytest.MonkeyPatch
):
    from unittest.mock import Mock

    from cameras import Camera

    reconnect = Mock()
    monkeypatch.setattr(window.acquisition, "request_reconnect", reconnect)
    window.threads[0].pause()  # no connection to these cameras
    window.camera_manager._apply_camera_selection("basler:1")
    reconnect.reset_mock()
    dropdown = window.camera_controls.bit_depth_dropdown
    window.camera_manager.on_source_changed(Camera())
    assert dropdown.isHidden()
    camera = Camera()
    camera.choose_bit_depth((12, 8))
    window.camera_manager.on_source_changed(camera)
    assert not dropdown.isHidden() and dropdown.get() == "8 bit"
    reconnect.assert_not_called()
    dropdown.widget.setCurrentText("12 bit")
    assert window.settings.bit_depth == 12
    reconnect.assert_called_once()
    window.camera_manager._apply_camera_selection("basler:2")
    assert window.settings.bit_depth == 8  # its own choice
    window.camera_manager._apply_camera_selection("basler:1")
    assert window.settings.bit_depth == 12


def test_dead_pixel_preview_shows_original_corrected_and_difference(
    qapp: QApplication,
):
    from src.gui.dead_pixel_preview import DeadPixelPreview

    raw = np.zeros((20, 30), np.uint16)
    raw[4, 5] = 4000
    corrected = raw.copy()
    corrected[4, 5] = 0
    dialog = DeadPixelPreview(raw, corrected, ((5, 4),), 0, False, "Gray", None)
    pixmaps = [label.pixmap() for label in dialog.findChildren(QLabel)]
    assert sum(not pixmap.isNull() for pixmap in pixmaps) == 3
    dialog.close()


def test_disconnect_warning_uses_top_banner_and_clears_on_reconnection(
    window: "MainWindow",
):
    from cameras.simulated import SimulatedBeamCamera

    camera = SimulatedBeamCamera()
    window.settings.source = "test"
    window.camera_manager.on_source_changed(camera)
    window.status_reports.on_status(Status(max_percent=125))
    red_style = window.top_banner.styleSheet()

    window.camera_manager.on_source_changed(None)
    assert not window.get_banner_showing_state()
    window.signals.connection_lost.emit("old-source")
    assert not window.get_banner_showing_state()
    window.signals.connection_lost.emit("test")
    assert window.get_banner_showing_state()
    assert window.get_banner_text() == "CAMERA DISCONNECTED"
    assert window.top_banner.styleSheet() != red_style

    window.camera_manager.on_source_changed(camera)
    assert not window.get_banner_showing_state()
    window.status_reports.on_status(Status(max_percent=125))
    assert window.get_banner_text().startswith("HIGH POWER")
    assert window.top_banner.styleSheet() == red_style


def test_start_zoom_is_kept_or_undone_per_camera(window: "MainWindow"):
    from cameras import Camera

    window.display_controls.roi_mode_radio.set_and_trigger(RoiMode.ZOOMED)
    view = window.image_view
    show_camera_image(window)
    title = window.docks["full"].windowTitle

    def start() -> None:  # like the first frames of a camera after a start of the app
        camera = Camera()
        window.state.camera = camera
        view.zoom_by(4)
        window.camera_views._start_zoom_checked.clear()
        window.camera_views.load_start_zoom(camera)
        window.state.last_status = Status(max_percent=50)
        window.status_reports.refresh_health()

    start()
    assert window.camera_views.zoomed_in() and title() == "Zoomed Image"
    dropdown = window.display_controls.start_zoom_dropdown
    assert dropdown.get() == "Keep the zoom"
    dropdown.set_and_trigger("Zoom out")
    start()
    assert not window.camera_views.zoomed_in()
    assert title() == "Full Image"  # in Zoomed mode with the whole image shown
    dropdown.set_and_trigger("Keep the zoom")
    start()
    assert window.camera_views.zoomed_in()


def test_zoom_without_a_camera_and_at_the_start_of_each_camera(window: "MainWindow"):
    from cameras import Camera

    window.threads[0].pause()  # the frames come from this test
    run_events_for(0.3)
    window.resize(1400, 900)
    view, acquisition = window.image_view, window.acquisition
    window.display_controls.roi_mode_radio.set_and_trigger(RoiMode.ZOOMED)

    def connect(serial: str) -> None:
        camera = Camera()
        camera.serial_number = serial
        window.camera_manager.on_source_changed(None)
        window.camera_manager.on_source_changed(camera)
        window.state.last_status = Status(max_percent=50)

    def show_message() -> None:
        acquisition.reset_display("Camera Disconnected")
        run_events_for(0.2)
        view.zoom_by(4)
        assert view.visible_fraction() > 0.99 and view.zoom_enabled
        assert window.docks["full"].windowTitle() == "Full Image"

    show_message()  # no camera yet: whole message, not the default ROI
    connect("A")
    show_camera_image(window)  # as large as the message
    assert not view.zoomed_in  # new camera
    view.zoom_by(4)
    zoomed = view.get_zoom_state()

    show_message()  # an interruption, the camera object stays
    show_camera_image(window)
    assert view.get_zoom_state() == zoomed

    show_message()  # the message comes before the camera is reported as gone
    connect("A")
    show_camera_image(window)
    assert view.get_zoom_state() == zoomed

    connect("B")  # without a message in between
    show_camera_image(window)
    assert not view.zoomed_in
    connect("A")
    show_camera_image(window)
    assert view.get_zoom_state() == zoomed  # known camera

    show_message()  # also with an image of another size than the message
    connect("C")
    show_camera_image(window, (300, 400))
    assert not view.zoomed_in
    view.zoom_by(3)
    zoomed = view.get_zoom_state()
    show_message()
    show_camera_image(window, (300, 400))
    assert view.get_zoom_state() == zoomed


def test_orientation_and_color_range_are_remembered_per_camera(window: "MainWindow"):
    from cameras import Camera
    from src.analysis.processing import PowerScale
    from src.core.capture_requests import FrameConditions, FrameInfo

    window.threads[0].pause()  # the frames come from this test
    run_events_for(0.3)
    controls, colors = window.camera_controls, window.display_controls
    settings, view = window.settings, window.image_view

    def connect(serial: str) -> None:
        camera = Camera()
        camera.serial_number = serial
        window.camera_manager.on_source_changed(None)
        window.camera_manager.on_source_changed(camera)
        window.state.last_status = Status(max_percent=50)

    def show(rotation: int) -> None:
        shape = (300, 200) if rotation % 180 else (200, 300)
        window.acquisition.frame_info = FrameInfo(
            captured=0, sequence=1, shape=(200, 300), dtype="uint8", minimum=0,
            maximum=1, clipped=0, rotation=rotation, mirror=False, averaged=1,
            image_shape=shape, clipped_window=False,
            conditions=FrameConditions(PowerScale(0, 1), {}, {}, frozenset(), ()),
        )  # fmt: skip
        window.shared.display_frame.set(np.zeros(shape, np.float32))
        window.shared.display_rgb.set(np.zeros((*shape, 3), np.uint8))
        run_events_for(0.2)

    def image_settings() -> tuple[object, ...]:
        limits = settings.colormap_custom_percent
        return settings.rotation_deg, settings.mirror, settings.colormap_mode, limits

    # the settings of an older version, shared by all cameras, go to the first one
    controls.rotation_radio.set_and_trigger(1)
    controls.mirror_checkbox.set_and_trigger(True)
    colors.cmap_max_selector.set_and_trigger(40)
    colors.cmap_radio.set_and_trigger(ColormapMode.CUSTOM)
    first = image_settings()
    assert first == (90, True, ColormapMode.CUSTOM, (0, 40))
    connect("A")
    assert image_settings() == first
    show(90)
    view.set_roi_rect((20, 220, 60, 70))
    connect("B")
    assert image_settings() == (0, False, ColormapMode.ABSOLUTE, (0, 100))
    show(0)
    controls.mirror_checkbox.set_and_trigger(True)
    connect("A")
    assert image_settings() == first
    show(0)  # read before the rotation applied: no place for the ROI yet
    assert window.state.camera_view_pending
    show(90)
    assert not window.state.camera_view_pending
    assert view.get_roi_rect() == (20, 220, 60, 70)
    connect("B")
    assert image_settings() == (0, True, ColormapMode.ABSOLUTE, (0, 100))


def test_fit_intensity_limits_are_remembered_per_camera(window: "MainWindow"):
    from cameras import Camera

    window.threads[0].pause()
    run_events_for(0.3)
    controls, settings = window.fit_controls, window.settings
    lowest, highest = controls.fit_intensity_fields["offset"]
    blank = ((None, None), (None, None), (None, None))

    def connect(serial: str) -> None:
        camera = Camera()
        camera.serial_number = serial
        window.camera_manager.on_source_changed(None)
        window.camera_manager.on_source_changed(camera)

    # limits of an older version, shared by all cameras, go to the first one
    controls.fit_intensity_unit.set_and_trigger("counts")
    lowest.set_and_trigger(-5)
    highest.set_and_trigger(300)
    limits = ((None, None), (-5, 300), (None, None))
    connect("A")
    assert (settings.fit_intensity_unit, settings.fit_intensity_bounds) == (
        "counts",
        limits,
    )
    connect("B")
    assert (settings.fit_intensity_unit, settings.fit_intensity_bounds) == ("%", blank)
    highest.set_and_trigger(2)
    connect("A")
    assert (settings.fit_intensity_unit, settings.fit_intensity_bounds) == (
        "counts",
        limits,
    )
    assert "[counts]" in present(highest.label).text()
    connect("B")
    assert settings.fit_intensity_bounds == ((None, None), (None, 2), (None, None))


def test_sensor_and_exposure_settings_are_remembered_per_camera(window: "MainWindow"):
    from cameras import Camera

    window.threads[0].pause()
    run_events_for(0.3)
    camera_controls, fit = window.camera_controls, window.fit_controls
    settings = window.settings

    def connect(serial: str) -> None:
        camera = Camera()
        camera.serial_number = serial
        window.camera_manager.on_source_changed(None)
        window.camera_manager.on_source_changed(camera)

    def state() -> tuple[object, ...]:
        return (
            settings.two_photon_correction,
            settings.camera_average_frames,
            settings.fit_width_limits_px,
            camera_controls.camera_avg_selector.get(),
            camera_controls.auto_exposure_checkbox.get(),
            camera_controls.auto_exposure_level.get(),
            camera_controls.auto_exposure_target.get(),
        )

    connect("A")
    defaults = (False, 1, (None, None), 1, False, 90, 70)
    assert state() == defaults
    camera_controls.two_photon_checkbox.set_and_trigger(True)
    camera_controls.camera_avg_selector.set_and_trigger(4)
    camera_controls.auto_exposure_checkbox.set_and_trigger(True)
    camera_controls.auto_exposure_level.set_and_trigger(50)
    camera_controls.auto_exposure_target.set_and_trigger(30)
    fit.fit_width_fields[1].set_and_trigger(80)
    first = (True, 4, (None, 80), 4, True, 50, 30)
    assert state() == first
    connect("B")
    assert state() == defaults
    connect("A")
    assert state() == first


def test_settings_saved_per_camera_say_so(window: "MainWindow"):
    from src.gui.per_camera import PER_CAMERA_NOTE

    camera, fit = window.camera_controls, window.fit_controls
    for setting in (
        camera.exposure_selector,
        camera.two_photon_checkbox,
        camera.rotation_radio,
        window.display_controls.cmap_min_selector,
        *fit.fit_width_fields,
        *fit.fit_intensity_fields["offset"],
    ):
        assert setting.toolTip().endswith(PER_CAMERA_NOTE)
        assert len(setting.findChildren(QLabel, "per_camera_symbol")) == 1
    assert PER_CAMERA_NOTE in window.bars.status_auto_exposure_checkbox.toolTip()
    assert PER_CAMERA_NOTE not in fit.fit_rate_selector.toolTip()
    window.important.set_names(["fit_max_width_px", "fit_max_rate_hz"])
    marked, other = window.important.copies
    assert marked.findChildren(QLabel, "per_camera_symbol")
    assert not other.findChildren(QLabel, "per_camera_symbol")


def test_pixel_size_click_selects_the_existing_value(window: "MainWindow"):
    widget = window.camera_controls.pixel_size_selector
    widget.setEnabled(True)
    widget.set(24.5)
    editor = widget.widget.lineEdit()
    QTest.mouseClick(editor, Qt.MouseButton.LeftButton)
    run_events_for(0.03)
    assert editor.selectedText() == editor.text()


def test_webcam_exposure_moves_in_factors_of_two(window: "MainWindow"):
    import cv2
    from cameras.generic.camera import GenericCamera

    camera = GenericCamera(backend=cv2.CAP_DSHOW)
    window.camera_preferences.set(camera, "exposure", -7.62)  # DirectShow's own value
    window.camera_manager.on_source_changed(camera)
    sidebar = window.camera_controls.exposure_selector
    bottom = window.bars.status_exposure_selector
    assert present(sidebar.label).text() == "Camera exposure [ms]"
    assert window.settings.exposure == 1000 / 256
    for selector in (sidebar, bottom):
        slider = present(selector.slider)
        assert (slider.maximum(), slider.value()) == (13, 5)
        slider.setValue(0)
        assert window.settings.exposure == 1000 / 8192
        for position in range(1, 14):
            selector.step_by(1)
            assert slider.value() == position
            assert window.settings.exposure == pytest.approx(
                1000 / 2 ** (13 - position)
            )
        selector.widget.stepBy(-1)  # arrow key
        assert window.settings.exposure == 500
        selector.set_and_trigger(3.5)  # shows what the camera really uses
        assert sidebar.get() == bottom.get() == pytest.approx(1000 / 256, abs=1e-5)


def test_camera_exposure_and_gain_accept_three_significant_digits(window: "MainWindow"):
    from cameras import Camera

    class ExposureCamera(Camera):
        exposure_unit = "µs"
        gain_unit = "dB"

        def exposure_limits(self):
            return (1, 50_000)

        def gain_limits(self):
            return (0, 120)

    window.camera_manager.on_source_changed(ExposureCamera())
    bottom = window.bars.status_exposure_selector
    sidebar = window.camera_controls.exposure_selector
    gain = window.camera_controls.gain_selector
    for selector, typed, result in (
        (bottom, "21.23744", 21.2),
        (sidebar, "0.01234", 0.0123),
        (gain, "1.2345", 1.23),
    ):
        editor = selector.widget.lineEdit()
        editor.setFocus()
        editor.selectAll()
        QTest.keyClicks(editor, typed)
        QTest.keyClick(editor, Qt.Key.Key_Return)
        assert selector.get() == pytest.approx(result)
        assert editor.text() == str(result) + selector.widget.suffix()

    assert bottom.get() == sidebar.get() == pytest.approx(0.0123)
    assert window.settings.exposure == pytest.approx(12.3)
    assert window.settings.gain == pytest.approx(1.23)
    gain.set_and_trigger(105)
    gain.step_by(1)
    assert window.settings.gain == 106
    QTest.keyClick(gain.widget, Qt.Key.Key_Up)
    assert window.settings.gain == 107


def test_auto_exposure_lowers_bright_frames_once_and_uses_the_black_arrow(
    window: "MainWindow", capsys: pytest.CaptureFixture[str]
):
    from cameras import Camera

    class ExposureCamera(Camera):
        exposure_unit = "µs"

        def exposure_limits(self):
            return (10, 10000)

    window.camera_manager.on_source_changed(ExposureCamera())
    window.camera_controls.exposure_selector.set_and_trigger(1.0)
    progress = window.power_bar.progress
    assert not window.camera_controls.auto_exposure_checkbox.get()  # off by default
    assert progress.draggable_level("exposure") is None
    window.camera_controls.auto_exposure_checkbox.set_and_trigger(True)
    assert progress.draggable_level("exposure") == pytest.approx(0.9)
    window.status_reports.on_power_arrow_moved("exposure", 0.8)
    assert window.camera_controls.auto_exposure_level.get() == 80.0
    window.status_reports.on_power_arrow_moved("exposure", 0.5)
    assert window.camera_controls.auto_exposure_target.get() < 50
    window.status_reports.on_power_arrow_moved("exposure", 0.8)
    window.camera_controls.auto_exposure_target.set_and_trigger(70)
    window.acquisition.request_frame_capture(3)
    window.status_reports.on_status(Status(max_percent=95.0))
    assert window.settings.exposure == 1000
    window.acquisition.cancel_frame_capture()
    capsys.readouterr()
    window.status_reports.on_status(Status(max_percent=95.0))
    assert window.settings.exposure == pytest.approx(1000 * 70 / 95, abs=0.01)
    assert "exposure lowered from 1 to 0.7368 ms" in capsys.readouterr().out
    window.status_reports.on_status(
        Status(max_percent=95.0)
    )  # waits for frames with the new value
    assert window.settings.exposure == pytest.approx(736.84)
    window.camera_manager._auto_exposure_hold_until = 0.0
    window.status_reports.on_status(Status(max_percent=100.0))  # clipped: halve
    assert window.settings.exposure == pytest.approx(368.42)
    window.camera_controls.auto_exposure_checkbox.set_and_trigger(False)
    assert progress.draggable_level("exposure") is None
    window.camera_manager._auto_exposure_hold_until = 0.0
    window.status_reports.on_status(Status(max_percent=100.0))
    assert window.settings.exposure == pytest.approx(368.42)


def test_power_scale_override_is_saved_and_resets(
    window: "MainWindow", tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    import json

    from cameras import Camera
    from src.core import saving

    monkeypatch.setattr(saving.config, "CAMERA_DATA_DIR", tmp_path)
    camera = Camera()
    saving.load_camera_limits(camera)
    window.state.camera = camera
    window.camera_manager.load_camera_limits(camera)
    window.camera_controls.full_scale_selector.set_and_trigger(4095.0)
    assert camera.full_scale == 4095.0
    (limits,) = tmp_path.rglob("limits.json")
    assert json.loads(limits.read_text())["full_scale"] == 4095.0
    reloaded = Camera()
    saving.load_camera_limits(reloaded)
    assert reloaded.full_scale == 4095.0 and reloaded.default_power_scale == (0, 255)
    window.camera_controls.zero_level_selector.set_and_trigger(
        5000.0
    )  # above 100 %: refused
    assert camera.zero_level == 0.0
    window.camera_manager.reset_power_scale()
    assert camera.full_scale == 255.0
    assert "full_scale" not in json.loads(limits.read_text())


def test_install_entries_ask_and_install_instead_of_connecting(
    window: "MainWindow", monkeypatch: pytest.MonkeyPatch
):
    from cameras.base import Source
    from src.core.packages import install_description

    source = Source(
        "install:pypylon",
        "Install support: Basler",
        install_packages=("pypylon==26.11",),
    )
    window.state.camera_sources = {source.key: source}
    previous = window.settings.source
    started: list[tuple[str, ...]] = []
    questions: list[str] = []
    monkeypatch.setattr(window.package_installer, "install", started.append)

    def answer(_parent: QWidget, _title: str, text: str) -> QMessageBox.StandardButton:
        questions.append(text)
        return QMessageBox.StandardButton.No

    monkeypatch.setattr(QMessageBox, "question", answer)
    window.camera_manager.on_source_selected(source.key)
    assert window.settings.source == previous and not started
    # the command depends on the environment (pip, uv or the PyApp launcher)
    assert install_description(("pypylon==26.11",)) in questions[0]
    assert "Basler" in questions[0]
    monkeypatch.setattr(
        QMessageBox, "question", returns(QMessageBox.StandardButton.Yes)
    )
    window.camera_manager.on_source_selected(source.key)
    assert started == [("pypylon==26.11",)] and window.settings.source == previous


def test_setup_entries_explain_vendor_software_instead_of_connecting(
    window: "MainWindow", monkeypatch: pytest.MonkeyPatch
):
    from cameras.base import Source

    source = Source(
        "setup:Thorlabs scientific", "Set up", setup_for="Thorlabs scientific"
    )
    window.state.camera_sources = {source.key: source}
    previous = window.settings.source
    shown = []

    def record(box: QMessageBox) -> int:
        shown.append((box.text(), box.informativeText()))
        return 0

    monkeypatch.setattr(QMessageBox, "exec", record)
    window.camera_manager.on_source_selected(source.key)
    assert window.settings.source == previous
    text, steps = shown[0]
    assert "Thorlabs scientific" in text and "DLL_DIR" in steps


def test_install_note_explains_the_drivers_with_links():
    from cameras.base import Source
    from cameras.pylablib_scientific import PcoCamera
    from src.gui.window.camera_install import _camera_install_note, _with_links

    note = _camera_install_note(Source("x", "x", install_packages=("pyusb==1.3.1",)))
    assert "Zadig" in note and "289D:0011" in note
    pylablib = PcoCamera.pip_requirements[0][1]
    note = _camera_install_note(Source("x", "x", install_packages=(pylablib,)))
    for expected in ("ThorCam", "IDS Software Suite", "pco.sdk", "Andor SDK3"):
        assert expected in note
    link = "https://zadig.akeo.ie/"
    assert _with_links(f"a < b\n{link} (x)") == (
        f'a &lt; b<br><a href="{link}">{link}</a> (x)'
    )


@pytest.mark.parametrize(
    ("button", "opened"),
    [("Open Download Page", "teledyne"), ("Open SDK Folder", "not_synced_sdk")],
)
def test_setup_dialog_buttons_open_the_download_page_and_the_sdk_folder(
    window: "MainWindow",
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    button: str,
    opened: str,
):
    from cameras.flir_pointgrey import PointGreyCamera
    from PySide6.QtCore import QUrl
    from PySide6.QtGui import QDesktopServices

    sdk_folder = tmp_path / "not_synced_sdk"
    monkeypatch.setattr(
        PointGreyCamera, "not_synced_sdk_folder", classmethod(returns(sdk_folder))
    )
    urls: list[QUrl] = []
    monkeypatch.setattr(QDesktopServices, "openUrl", urls.append)
    texts = []

    def click(box: QMessageBox) -> int:
        texts.append(box.informativeText())
        next(b for b in box.buttons() if b.text() == button).click()
        return 0

    monkeypatch.setattr(QMessageBox, "exec", click)
    window.camera_installer._show_camera_setup(PointGreyCamera.type_name)
    assert len(urls) == 1 and opened in urls[0].toString().lower()
    assert sdk_folder.is_dir() == (button == "Open SDK Folder")
    assert f"Python {sys.version_info.major}.{sys.version_info.minor}" in texts[0]


def test_package_installer_reports_a_python_that_cannot_start(
    qapp: QApplication, monkeypatch: pytest.MonkeyPatch
):
    from src.core.packages import PackageInstaller

    monkeypatch.setattr("sys.executable", "Z:/missing/python.exe")
    installer = PackageInstaller()
    results = []
    installer.finished.connect(records(results))
    assert installer.install(("nothing",))
    deadline = time.monotonic() + 5
    while not results and time.monotonic() < deadline:
        run_events_for(0.05)
    assert results and results[0][:2] == (("nothing",), False)
    assert not installer.running


def test_package_installer_uses_the_launchers_add_packages_when_launched(
    qapp: QApplication, monkeypatch: pytest.MonkeyPatch
):
    # Under the PyApp launcher its API installs (its uv, its environment lock); a
    # failure points to the launcher's log, where uv's messages went.
    import pyapp_api
    from src.core.packages import PackageInstaller, install_description

    calls = []

    def add_packages(*names: str, permanent: bool = True) -> bool:
        calls.append((names, permanent))
        return False

    monkeypatch.setattr(pyapp_api, "launched", lambda: True)
    monkeypatch.setattr(pyapp_api, "add_packages", add_packages)
    monkeypatch.setenv("LOG_PATH", "C:/logs/run.txt")
    assert "launcher's uv" in install_description(("pypylon",))
    installer = PackageInstaller()
    results = []
    installer.finished.connect(records(results))
    assert installer.install(("pypylon",))
    assert not installer.install(("other",)), "one install at a time"
    deadline = time.monotonic() + 5
    while not results and time.monotonic() < deadline:
        run_events_for(0.05)
    assert calls == [(("pypylon",), False)]
    assert results == [
        (("pypylon",), False, "uv's messages are in the log: C:/logs/run.txt")
    ]
    assert not installer.running


def test_max_framerate_is_saved_per_camera(qapp: QApplication, tmp_path: Path):
    from cameras.generic.camera import GenericCamera
    from src.gui.main_window import MainWindow

    path = tmp_path / "state"
    first, second = GenericCamera(), GenericCamera()
    first.serial_number, second.serial_number = "A", "B"
    window = MainWindow(open_profile=saved_in(path))
    try:
        limit = window.camera_controls.max_fps_selector
        window.camera_manager.on_source_changed(first)
        limit.widget.setValue(20)
        assert window.settings.camera_max_fps == 20
        window.camera_manager.on_source_changed(second)
        assert limit.widget.text() == "Unlimited"
        assert window.settings.camera_max_fps == 0
        limit.widget.setValue(5)
    finally:
        window.close()

    restored = MainWindow(open_profile=saved_in(path))
    try:
        limit = restored.camera_controls.max_fps_selector
        restored.camera_manager.on_source_changed(first)
        assert limit.get() == restored.settings.camera_max_fps == 20
        limit.widget.setValue(0)
        restored.camera_manager.on_source_changed(None)
        assert not limit.isEnabled()
        restored.camera_manager.on_source_changed(second)
        assert limit.get() == restored.settings.camera_max_fps == 5
        restored.camera_manager.on_source_changed(first)
        assert limit.get() == restored.settings.camera_max_fps == 0
    finally:
        restored.close()


def test_camera_preferences_isolate_units_and_prioritize_hardware(window: "MainWindow"):
    from cameras.generic.camera import GenericCamera

    first, second = GenericCamera(), GenericCamera()
    first.serial_number, second.serial_number = "A", "B"
    prefs = window.camera_preferences
    window.gui_state.setValue(f"camera/{first.type_name}/pixel_size_um", 7.5)
    assert prefs.get(first, "pixel_size_um", 3.45) == 3.45
    assert prefs.get(second, "pixel_size_um") == 7.5
    for name in ("pixel_size_um", "exposure", "gain"):
        prefs.set(first, name, 4.0)
        assert prefs.get(first, name, 3.45) == 4.0
        assert prefs.get(second, name, 5.86) == 5.86


def test_camera_pairing_requires_confirmation_and_remembers_serial(
    window: "MainWindow", monkeypatch: pytest.MonkeyPatch
):
    from unittest.mock import Mock

    from cameras import Source
    from PySide6.QtWidgets import QMessageBox

    key = "boson:COM5:serial:path"
    window.state.camera_sources[key] = Source(
        key, "COM5 and video 2", confirm_pairing=True
    )
    question = Mock(
        side_effect=[QMessageBox.StandardButton.No, QMessageBox.StandardButton.Yes]
    )
    select = Mock()
    monkeypatch.setattr(QMessageBox, "question", question)
    monkeypatch.setattr(window.camera_manager, "_apply_camera_selection", select)
    window.camera_manager.on_source_selected(key)
    select.assert_not_called()
    window.camera_manager.on_source_selected(key)
    window.camera_manager.on_source_selected(key)
    assert question.call_count == 2 and select.call_count == 2


@pytest.mark.skipif(sys.platform != "win32", reason="Windows USB driver check")
def test_driver_diagnostics_work_without_an_open_camera(
    qapp: QApplication, monkeypatch: pytest.MonkeyPatch
):
    from unittest.mock import Mock

    from src.core import acquisition, camera_handler
    from src.core.state import AppSignals, Settings, SharedData
    from src.gui.sidebar import diagnostics

    source = "pointgrey:sn:123"
    loop = acquisition.AcquisitionLoop(
        Settings(source=source), SharedData(), AppSignals()
    )
    panel = diagnostics.Diagnostics(loop)
    probe = Mock(side_effect=["SDK detected 123", "USB unplugged"])
    monkeypatch.setattr(diagnostics, "flycapture_diagnostics", probe)
    monkeypatch.setattr(
        camera_handler,
        "create_camera",
        Mock(side_effect=ConnectionError("Camera busy")),
    )
    try:
        assert not loop.camera.connect(source)
        panel.show()
        panel.set(True)
        panel.refresh()
        assert panel._pool.waitForDone(3000)
        qapp.processEvents()
        panel.refresh()
        text = panel.report.toPlainText()
        assert "Camera busy" in text and "SDK detected 123" in text
        probe.assert_called_once()
        loop.settings.source = "pointgrey:sn:456"
        panel.check_button.widget.click()
        assert panel._pool.waitForDone(3000)
        qapp.processEvents()
        text = panel.report.toPlainText()
        assert "USB unplugged" in text and "Camera busy" not in text
        monkeypatch.setattr(
            diagnostics, "discovery_errors", returns({"PCO": "OSError: no DLL"})
        )
        panel.refresh()
        assert "PCO: OSError: no DLL" in panel.report.toPlainText()
    finally:
        panel.close()
        loop.shutdown()


def test_camera_diagnostics(window: "MainWindow", monkeypatch: pytest.MonkeyPatch):
    from src.gui.sidebar import diagnostics

    monkeypatch.setattr(diagnostics, "flycapture_diagnostics", returns("USB checked"))
    window.advanced_controls.simulated_beam_checkbox.set_and_trigger(True)
    panel = window.advanced_controls.diagnostics
    window._sidebar_sections["Advanced"].set(True)
    debug = window.findChild(CollapsibleSection, "section_Debug")
    assert debug is not None
    debug.set(True)
    assert not panel.get()
    panel.set(True)
    deadline = time.monotonic() + 10
    while (
        "Received:" not in panel.report.toPlainText()
        # the first frames also wait for the window to settle
        or "Limited by: camera" not in panel.report.toPlainText()
    ):
        assert time.monotonic() < deadline
        run_events_for(0.1)
    assert "Serial:" in panel.report.toPlainText()  # always included
    assert panel.timer.interval() >= 200  # at most 5 updates per second
    panel.report.selectAll()  # while the user copies, the text stays
    text = panel.report.toPlainText()
    run_events_for(0.5)
    assert panel.report.toPlainText() == text
    panel.set(False)
    panel.refresh()
    assert not window.settings.diagnostics_visible


def test_disabled_camera_controls_explain_how_to_enable_them(window: "MainWindow"):
    window.camera_manager._load_camera_settings(None)
    controls = window.camera_controls
    for control, requirement in (
        (controls.pixel_size_selector, "open a TIFF in Offline"),
        (controls.exposure_selector, "driver supports exposure control"),
        (controls.gain_selector, "driver supports gain control"),
        (controls.max_fps_selector, "Connect a live camera"),
    ):
        assert not control.isEnabled()
        assert requirement in control.toolTip()


def test_driver_entry_asks_first_and_keeps_the_current_camera(
    window: "MainWindow", monkeypatch: pytest.MonkeyPatch
):
    from cameras import usb_driver
    from cameras.base import Source

    source = Source("driver:X", "Install USB driver: FLIR / Point Grey", driver_for="X")
    window.state.camera_sources = {source.key: source}
    previous = window.settings.source
    changes: list[tuple[str, str]] = []
    warnings: list[str] = []

    def change(action: str, instance: str) -> str:
        changes.append((action, instance))
        return usb_driver.NO_PERMISSION_TEXT

    def warn(_parent: QWidget, _title: str, text: str) -> None:
        warnings.append(text)

    monkeypatch.setattr(usb_driver, "change_driver", change)
    monkeypatch.setattr(QMessageBox, "warning", warn)
    monkeypatch.setattr(QMessageBox, "question", returns(QMessageBox.StandardButton.No))
    window.camera_manager.on_source_selected(source.key)
    run_events_for(0.05)
    assert not changes
    monkeypatch.setattr(
        QMessageBox, "question", returns(QMessageBox.StandardButton.Yes)
    )
    window.camera_manager.on_source_selected(source.key)
    deadline = time.monotonic() + 5
    while not warnings and time.monotonic() < deadline:
        run_events_for(0.05)
    assert changes == [(usb_driver.INSTALL, "X")]
    assert warnings == [usb_driver.NO_PERMISSION_TEXT]
    assert window.settings.source == previous


def test_opening_the_list_adds_network_cameras_when_they_are_found(
    window: "MainWindow", monkeypatch: pytest.MonkeyPatch
):
    from cameras import AravisCamera
    from cameras.base import Source

    found = {AravisCamera: [Source("aravis:net", "GigE camera")]}
    searches: list[None] = []

    def search() -> dict[type[AravisCamera], list[Source]]:
        searches.append(None)
        return found

    monkeypatch.setattr("src.gui.window.camera_search.list_network_sources", search)
    monkeypatch.setattr(
        "src.gui.window.camera_search._has_wired_network", returns(False)
    )
    dropdown = window.camera_controls.source_dropdown
    dropdown.widget.showPopup()
    dropdown.widget.hidePopup()
    assert not searches
    monkeypatch.setattr(
        "src.gui.window.camera_search._has_wired_network", returns(True)
    )
    dropdown.widget.showPopup()
    deadline = time.monotonic() + 5
    while dropdown.widget.findData("aravis:net") < 0 and time.monotonic() < deadline:
        run_events_for(0.05)
    assert dropdown.widget.findData("aravis:net") > 0
    assert dropdown.widget.view().isVisible()
    dropdown.widget.hidePopup()
    assert len(searches) == 1  # adding the camera to the list didn't search again


def test_an_open_list_does_not_drop_down_again_if_no_network_camera_is_found(
    window: "MainWindow", monkeypatch: pytest.MonkeyPatch
):
    from cameras import AravisCamera

    monkeypatch.setattr(
        "src.gui.window.camera_search.list_network_sources", returns({AravisCamera: []})
    )
    monkeypatch.setattr(
        "src.gui.window.camera_search._has_wired_network", returns(True)
    )
    dropdown = window.camera_controls.source_dropdown
    refreshed: list[tuple[object, ...]] = []
    monkeypatch.setattr(type(dropdown), "refresh_if_open", records(refreshed))
    dropdown.widget.showPopup()
    manager = window.camera_search
    deadline = time.monotonic() + 5
    while manager._network_search_running and time.monotonic() < deadline:
        run_events_for(0.05)
    dropdown.widget.hidePopup()
    assert not manager._network_search_running
    assert not refreshed


def test_lists_open_without_the_animation_that_shows_them_twice(
    qapp: QApplication, tmp_path: Path
):
    from src.gui.main_window import MainWindow

    effect, general = Qt.UIEffect.UI_AnimateCombo, Qt.UIEffect.UI_General
    general_before = QApplication.isEffectEnabled(general)
    for each in (effect, general):  # as on most Windows computers
        QApplication.setEffectEnabled(each, True)
    assert QApplication.isEffectEnabled(effect)
    MainWindow(open_profile=saved_in(tmp_path)).close()
    assert not QApplication.isEffectEnabled(effect)
    QApplication.setEffectEnabled(general, general_before)


def test_choose_camera_on_the_image_while_none_is_selected(
    window: "MainWindow", monkeypatch: pytest.MonkeyPatch
):
    from cameras.base import Source

    sources = [
        Source("install:x", "Install support", install_packages=("x",)),
        Source("video:7", "7: Lab camera", "7"),
    ]
    installs: list[tuple[object, ...]] = []
    monkeypatch.setattr("src.gui.window.camera_search.list_sources", returns(sources))
    monkeypatch.setattr(window.camera_installer, "install_packages", records(installs))
    window.resize(1200, 800)
    run_events_for(0.1)
    dropdown, view = window.camera_chooser.dropdown, window.image_view
    assert dropdown.isVisible() and view.rect().contains(dropdown.geometry())
    assert abs(dropdown.geometry().center().x() - view.rect().center().x()) <= 1

    def choose(key: str) -> None:
        dropdown.widget.showPopup()
        index = dropdown.widget.findData(key)
        dropdown.widget.hidePopup()
        dropdown.widget.setCurrentIndex(index)
        dropdown.widget.activated.emit(index)

    for count in (1, 2):  # selects no camera, and can be chosen again
        choose("install:x")
        assert len(installs) == count
        assert dropdown.isVisible() and dropdown.get() == window.settings.source == ""
    choose("video:7")
    assert window.settings.source == "video:7"
    assert window.camera_controls.source_dropdown.get() == "video:7"
    assert not dropdown.isVisible()
    window.camera_manager.toggle_connection()  # Disconnect
    assert dropdown.isVisible()


def test_switching_the_driver_warns_and_disconnects_the_camera(
    window: "MainWindow", monkeypatch: pytest.MonkeyPatch
):
    from cameras import usb_driver
    from cameras.base import Source
    from cameras.discovery import UsbDriver

    device = UsbDriver("X", "PGRUSBCam", 0, 0x1E10)
    entry = Source("driver:X", "Use without", driver_for="X", replaces_driver=True)
    window.state.camera_sources = {entry.key: entry}
    changes: list[tuple[str, str]] = []
    texts: list[str] = []

    def change(action: str, instance: str) -> str:
        changes.append((action, instance))
        return ""

    def answer(*args: object) -> QMessageBox.StandardButton:
        texts.append(str(args[2]))
        return QMessageBox.StandardButton.Yes

    monkeypatch.setattr(usb_driver, "change_driver", change)
    monkeypatch.setattr(usb_driver, "cameras_to_switch", returns([device]))
    monkeypatch.setattr(QMessageBox, "warning", answer)
    monkeypatch.setattr(QMessageBox, "information", answer)
    window.camera_installer.switch_usb_driver((0x2676,))  # another manufacturer
    assert "No connected" in texts.pop()
    window.settings.source = "pointgrey:sn:1"
    window.camera_manager.on_source_selected(entry.key)
    assert window.settings.source == ""
    assert "FLIR / Point Grey" in texts[0] and "no longer find" in texts[0]
    deadline = time.monotonic() + 8
    while (
        window.camera_installer._driver_change_running and time.monotonic() < deadline
    ):
        run_events_for(0.05)
    assert changes == [(usb_driver.SWITCH, "X")]


def test_averages_stay_within_the_memory_budget(
    window: "MainWindow",
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
):
    manager = window.camera_manager
    controls = manager._average_controls()
    frame = np.zeros((1000, 1000), dtype=np.uint16)
    monkeypatch.setattr(window.acquisition, "frame_info", frame)
    monkeypatch.setattr(config, "RECORDING_AVERAGE_BYTES", 200_000_000)
    manager.set_average("camera_average_frames", 5)
    assert window.settings.camera_average_frames == 5
    controls["camera_average_frames"].set(5000)
    manager.set_average("camera_average_frames", 5000)
    assert window.settings.camera_average_frames == 5  # refused, and shown so
    assert controls["camera_average_frames"].get() == 5
    assert "Limit is" in capsys.readouterr().out
    # a larger image arrived: only the averages it was computed for are reset
    manager.reset_large_averages((7, 1, 1))
    assert window.settings.camera_average_frames == 5
    manager.reset_large_averages((5, 1, 1))
    assert window.settings.camera_average_frames == 1
    assert controls["camera_average_frames"].get() == 1


def test_camera_limits_that_cannot_be_saved_are_taken_back(
    window: "MainWindow",
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
):
    from cameras import Camera

    def full_disk(_camera: Camera) -> None:
        raise OSError("disk full")

    camera = Camera()
    window.camera_manager.on_source_changed(camera)
    limit = camera.max_power_allowed_percent
    monkeypatch.setattr("src.gui.window.camera.save_camera_limits", full_disk)
    monkeypatch.setattr("src.gui.window.status.save_camera_limits", full_disk)
    window.camera_manager.set_camera_limit("max_power_allowed_percent", limit / 2)
    assert camera.max_power_allowed_percent == limit
    assert window.advanced_controls.max_power_selector.get() == limit
    window.status_reports.set_power_messages_disabled(True)
    assert camera.power_messages_enabled
    assert not window.advanced_controls.disable_power_messages_checkbox.get()
    assert capsys.readouterr().out.count("disk full") == 2


def test_a_dead_pixel_step_is_kept_when_undoing_cannot_be_saved(
    window: "MainWindow",
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    from cameras import Camera

    def full_disk(*_args: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(config, "CAMERA_DATA_DIR", tmp_path)
    camera = Camera()
    window.camera_manager.on_source_changed(camera)
    controls = window.dead_pixel_controls
    controls._store([(3, 4)])
    with monkeypatch.context() as patch:
        patch.setattr("src.gui.sidebar.dead_pixels.save_dead_pixels", full_disk)
        controls.undo()
    assert tuple(camera.dead_pixels) == ((3, 4),)
    assert controls.undo_dead_button.isEnabled()
    controls.undo()
    assert tuple(camera.dead_pixels) == ()
