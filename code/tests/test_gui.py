"""Runs the real window with the simulated test video (no camera needed)."""

import pytest
from PySide6.QtCore import QEventLoop, QTimer

from core.state import Status
from gui.qt_helpers import ColoredProgressBar, OutputTerminal, SourceDropdown


def run_events_for(seconds):
    loop = QEventLoop()
    QTimer.singleShot(int(seconds * 1000), loop.quit)
    loop.exec()


@pytest.fixture
def window(qapp, tmp_path):
    from gui.main_window import MainWindow

    win = MainWindow(state_file_path=tmp_path / "state.ini")
    win.show()
    yield win
    win.close()


def test_simulated_source_runs_with_fit(window):
    window.simulated_beam_checkbox.set_and_trigger(True)
    window.fit_checkbox.set_and_trigger(True)
    window.profile_dock.raise_()
    run_events_for(4.0)
    assert window.acquisition.camera.connected
    assert "NOT A REAL CAMERA" in window.windowTitle()
    assert window.shared.fit_result.get() is not None
    assert "Ellipticity" in window._last_status.fit_texts[0]


def test_power_warning_banner_and_label(window):
    window._on_status(Status(max_percent=120.0))
    assert window.get_banner_showing_state()
    assert window.power_label.text() == "120.0%"  # real value, bar stops at 100 %
    assert window.power_bar.get_fill_percent() == 100.0
    window._on_status(Status(max_percent=50.0))
    assert not window.get_banner_showing_state()


def test_gui_state_round_trip(qapp, tmp_path):
    from gui.main_window import MainWindow

    path = tmp_path / "state.ini"
    first = MainWindow(state_file_path=path)
    first.grid_lines_selector.set(3)
    first.close()
    second = MainWindow(state_file_path=path)
    run_events_for(0.2)  # the state is restored right after start
    assert second.grid_lines_selector.get() == 3
    second.close()


def test_progress_bar_clamps(qapp):
    bar = ColoredProgressBar(min_val=0.0, max_val=100.0)
    bar.set(130)
    assert bar.get_fill_percent() == 100.0 and bar.get() == 130.0


def test_source_dropdown(qapp):
    selected = []
    dropdown = SourceDropdown(lambda: [("a", "Camera A")], on_change=selected.append)
    dropdown.set("a")
    assert dropdown.widget.currentText() == "Camera A"
    dropdown.trigger()
    dropdown.trigger()
    assert selected == ["a"]


def test_terminal_colors_errors(qapp):
    terminal = OutputTerminal(copy_prints_to_log=False)
    assert terminal._auto_color("[Error] boom")
    assert terminal._auto_color('  File "x.py"')  # traceback continues
    assert terminal._auto_color("all good") is None
    assert terminal._auto_color("[Warning] hot")


def test_dead_pixel_ctrl_click_maps_to_raw(window, tmp_path, monkeypatch):
    import config

    monkeypatch.setattr(config, "DEAD_PIXELS_PATH", tmp_path / "dead.json")
    window.simulated_beam_checkbox.set_and_trigger(True)
    run_events_for(1.0)
    window._toggle_dead_pixel(10, 20)  # x, y in the shown image
    assert (20, 10) in window.settings.dead_pixels
    window._toggle_dead_pixel(10, 20)
    assert (20, 10) not in window.settings.dead_pixels


def test_docks_menus_and_status_bar(window):
    window.simulated_beam_checkbox.set_and_trigger(True)
    window.metrics_dock.raise_()
    run_events_for(1.5)
    assert window.settings.metrics_enabled  # visible dock: metrics are collected
    assert "Connected" in window.status_camera.text()
    assert window.status_fps.text().startswith("FPS")
    menus = [a.text() for a in window.menuBar().actions()]
    assert menus == ["&File", "&View", "&Help"]
    window.stability_dock.raise_()
    run_events_for(0.3)
    assert not window.settings.metrics_enabled
    window.stability_panel.duration_selector.set(0.05)  # 3 s
    window.stability_panel._on_start_stop()
    run_events_for(4.5)
    assert not window.stability_panel.run.running
    assert "Max power" in window.stability_panel.stats_label.text()


def test_peak_hold_and_reset(window):
    window.simulated_beam_checkbox.set_and_trigger(True)
    run_events_for(1.5)
    assert window._last_status.peak_hold_percent is not None
    window._reset_peak_hold()
    assert window.acquisition._peak_hold is None


def test_data_log_writes_csv(window, tmp_path):
    window.simulated_beam_checkbox.set_and_trigger(True)
    window.log_path_selector.set(str(tmp_path / "log"))
    window.log_interval_selector.set(0.2)
    run_events_for(1.0)
    window._on_log_click()
    run_events_for(1.5)
    window._on_log_click()
    lines = (tmp_path / "log.csv").read_text(encoding="utf-8").splitlines()
    assert lines[0].startswith("time,elapsed [s],brightest pixel")
    assert len(lines) >= 5


def test_second_moments_and_height_map(window):
    window.simulated_beam_checkbox.set_and_trigger(True)
    window.second_moments_checkbox.set_and_trigger(True)
    window.height_map_dock.raise_()
    run_events_for(2.0)
    assert "D4σ" in window._last_status.second_moment_texts[0]


def test_new_camera_type_starts_at_minimum_exposure(window, monkeypatch):
    from cameras.simulated import SimulatedBeamCamera

    monkeypatch.setattr(SimulatedBeamCamera, "exposure_unit", "µs", raising=False)
    monkeypatch.setattr(SimulatedBeamCamera, "set_exposure", lambda self, v: None)
    monkeypatch.setattr(
        SimulatedBeamCamera, "exposure_limits", lambda self: (4.0, 30000.0)
    )
    camera = SimulatedBeamCamera()
    window._camera = camera
    window._load_camera_settings(camera)
    assert window.settings.exposure == 4.0
    assert window.exposure_selector.get() == 4.0
    # remembered: the next time the stored value wins over the minimum
    window.exposure_selector.set_and_trigger(10.0)
    window._load_camera_settings(camera)
    assert window.settings.exposure == 10.0


def test_picking_a_camera_ends_the_simulation(window):
    from cameras.simulated import SIMULATED_KEY

    window.simulated_beam_checkbox.set_and_trigger(True)
    assert window.settings.source == SIMULATED_KEY
    assert window.source_dropdown.isEnabled()  # cameras stay selectable
    window._on_source_selected("video:7")
    assert not window.simulated_beam_checkbox.get()
    assert window.settings.source == "video:7"


def test_dropdown_triggers_again_after_forget(qapp):
    selected = []
    dropdown = SourceDropdown(lambda: [("a", "Camera A")], on_change=selected.append)
    dropdown.set("a")
    dropdown.trigger()
    dropdown.forget_last_trigger()
    dropdown.trigger()
    assert selected == ["a", "a"]


def test_exposure_and_gain_sliders(window):
    selector = window.exposure_selector
    selector.set_slider_range((10.0, 10000.0), logarithmic=True)
    assert selector.slider.isVisibleTo(window)
    selector.slider.setValue(selector.slider.maximum() // 3)  # 1/3 of 3 decades
    assert window.settings.exposure == pytest.approx(100.0, rel=0.01)
    selector.set_and_trigger(1000.0)
    assert selector.slider.value() == round(2 / 3 * selector.slider.maximum())
    selector.set_slider_range(None)
    assert not selector.slider.isVisibleTo(window)
    gain = window.gain_selector
    gain.set_slider_range((0.0, 20.0))
    gain.slider.setValue(gain.slider.maximum() // 2)
    assert window.settings.gain == pytest.approx(10.0)
