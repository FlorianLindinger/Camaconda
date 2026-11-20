"""Runs the real window with the simulated test video (no camera needed)."""

import pytest
from PySide6.QtCore import QEventLoop, QTimer

from cameras.simulated import SIMULATED_KEY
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
    window.source_dropdown.set(SIMULATED_KEY)
    window.source_dropdown.trigger()
    window.fit_checkbox.set_and_trigger(True)
    window.plot_tabs.setCurrentWidget(window.intensity_plot_container)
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


def test_reference_and_fiber_coupling_in_title(window):
    window.source_dropdown.set(SIMULATED_KEY)
    window.source_dropdown.trigger()
    window.fit_checkbox.set_and_trigger(True)
    run_events_for(3.0)
    window._set_reference()  # noqa: SLF001
    window.mfd_selector.set_and_trigger(480.0)
    run_events_for(1.0)
    title = window._last_status.fit_texts[0]  # noqa: SLF001
    assert "Δref" in title and "Coupling" in title


def test_metrics_and_stability_tabs(window):
    window.source_dropdown.set(SIMULATED_KEY)
    window.source_dropdown.trigger()
    window.plot_tabs.setCurrentWidget(window.roi_metrics_plot_widget)
    assert window.settings.metrics_enabled
    window.plot_tabs.setCurrentWidget(window.stability_panel)
    assert not window.settings.metrics_enabled
    window.stability_panel.duration_selector.set(0.05)  # 3 s
    window.stability_panel._on_start_stop()  # noqa: SLF001
    run_events_for(4.5)
    assert not window.stability_panel.run.running
    assert "Max power" in window.stability_panel.stats_label.text()


def test_dead_pixel_ctrl_click_maps_to_raw(window, tmp_path, monkeypatch):
    import config

    monkeypatch.setattr(config, "DEAD_PIXELS_PATH", tmp_path / "dead.json")
    window.source_dropdown.set(SIMULATED_KEY)
    window.source_dropdown.trigger()
    run_events_for(1.0)
    window._toggle_dead_pixel(10, 20)  # noqa: SLF001  # x, y in the shown image
    assert (20, 10) in window.settings.dead_pixels
    window._toggle_dead_pixel(10, 20)  # noqa: SLF001
    assert (20, 10) not in window.settings.dead_pixels


def test_m2_scan_with_simulated_stage(window):
    from stages import SimulatedStage

    window.source_dropdown.set(SIMULATED_KEY)
    window.source_dropdown.trigger()
    window.use_roi_checkbox.set_and_trigger(
        False
    )  # the focus scan beam fills the frame
    panel = window.m2_panel
    panel.stage_dropdown.set(SimulatedStage.name)
    panel.start_mm.set(-150.0)
    panel.stop_mm.set(190.0)
    panel.steps.set(7)
    panel.settle.set(0.3)
    panel.fits_per_point.set(2)
    run_events_for(1.0)
    panel._on_start_stop()  # noqa: SLF001
    for _ in range(40):
        run_events_for(0.5)
        if panel._state == "idle":  # noqa: SLF001
            break
    assert len(panel.points) == 7
    assert "M² = 1." in panel.result_label.text()
