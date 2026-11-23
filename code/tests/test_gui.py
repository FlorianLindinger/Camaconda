"""Runs the real window with the simulated test video (no camera needed)."""

import time

import numpy as np
import pytest
from PySide6.QtCore import QEventLoop, QLocale, QPoint, QPointF, QSettings, Qt, QTimer
from PySide6.QtGui import QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QApplication,
    QDockWidget,
    QLabel,
    QMessageBox,
    QSplitter,
    QTabBar,
    QToolButton,
)

from analysis.processing import ColormapMode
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
    window.docks["profile"].raise_()
    deadline = time.monotonic() + 15.0
    while not window.status_fit.text() and time.monotonic() < deadline:
        run_events_for(0.1)
    assert window.acquisition.camera.connected
    assert "NOT A REAL CAMERA" in window.windowTitle()
    assert window.shared.fit_result.get() is not None
    assert "Fit error" in window.status_fit.toolTip()
    assert window.status_fit.text()


def test_power_warning_banner_and_label(window):
    window._on_status(Status(max_percent=120.0))
    assert window.get_banner_showing_state()
    window.centralWidget().layout().activate()
    assert (
        window.top_banner.geometry().bottom()
        <= window.workspace.mapTo(window.centralWidget(), QPoint()).y()
    )
    assert window.top_banner.width() == window.sidebar_main_splitter.width()
    assert window.top_banner.geometry().bottom() < window.sidebar_main_splitter.y()
    assert window.power_label.text() == "120.0%"  # real value, bar stops at 100 %
    assert window.power_bar.get_fill_percent() == 100.0
    window._on_status(Status(max_percent=50.0))
    assert not window.get_banner_showing_state()


@pytest.mark.parametrize("roi_width, roi_height", [(920, 600), (60, 36)])
def test_roi_grid_lines_survive_pixmap_scaling(window, roi_width, roi_height):
    window.roi_view_image.setFixedSize(297, 203)
    window.roi_same_cmap_checkbox.set(True)
    window._set_grid_lines(5)
    window.settings.roi_rect = (5, 9, roi_width, roi_height)
    for marker in window.image_view.markers:
        marker.hide()
    rgb = np.zeros((roi_height + 9, roi_width + 5, 3), dtype=np.uint8)
    window._update_roi_view(rgb)

    image = window.roi_view_image.pixmap().toImage()
    spacing = image.width() / 6
    for extent, sample in (
        (image.width(), lambda x: image.pixelColor(x, 0).red()),
        (image.height(), lambda y: image.pixelColor(0, y).red()),
    ):
        lines = [position for position in range(extent) if sample(position) > 0]
        expected = [i * spacing for i in range(1, 6) if i * spacing < extent]
        assert lines == pytest.approx(expected, abs=1)
    assert not rgb.any()


def test_gui_state_round_trip(qapp, tmp_path):
    from gui.main_window import MainWindow

    path = tmp_path / "state.ini"
    first = MainWindow(state_file_path=path)
    first.show()
    run_events_for(0.2)
    first.grid_lines_selector.set(3)
    first.marker_snap["x"].set("Snap to peak")
    first.fit_guides[0].set_and_trigger(True)
    first.normalize_d80.set_and_trigger(True)
    first.workspace.removeDockWidget(first.docks["profile_max"])
    first.symmetric_fit_checkbox.set_and_trigger(True)
    first.bottom_rate.set_and_trigger(2.5)
    first.bottom_readouts["fit_error"].set_and_trigger(False)
    first.height_map_panel.height_locks[0].setChecked(True)
    first.height_map_panel.height_fields[0].widget.setValue(-5)
    first.status_digital_gain_selector.slider.setValue(35)
    gain = first.status_digital_gain_selector.get()
    assert gain > 1
    assert first.digital_gain_selector.get() == first.settings.digital_gain == gain
    first.digital_gain_selector.widget.setValue(0.1)
    QTest.keyClick(first.digital_gain_selector.slider, Qt.Key.Key_Right)
    gain = first.digital_gain_selector.get()
    assert gain == 0.11
    assert (
        first.status_digital_gain_selector.get() == first.settings.digital_gain == gain
    )
    first.workspace.addDockWidget(
        Qt.DockWidgetArea.RightDockWidgetArea, first.docks["metrics"]
    )
    first.workspace.addDockWidget(
        Qt.DockWidgetArea.RightDockWidgetArea, first.docks["height_map"]
    )
    first.workspace.tabifyDockWidget(first.docks["metrics"], first.docks["height_map"])
    assert first.docks["height_map"] in first.workspace.tabifiedDockWidgets(
        first.docks["metrics"]
    )
    first.workspace.set_minimized(first.docks["profile"], True)
    first.docks["metrics"].raise_()
    first.metric_checkboxes["peak_y"].set_and_trigger(False)
    metrics = first.roi_metrics_plot_widget
    for key in ("peak_x", "peak_y"):
        metrics.plot_area.removeDockWidget(
            metrics.plot_docks[metrics.position_plots[key]]
        )
    first.show_circle_checkbox.set_and_trigger(True)
    first.image_view.circle_marker.set_center(114, 97, user_positioned=True)
    splitter = first.findChild(QSplitter, "sidebar_messages_splitter")
    splitter.setSizes([450, 280])
    output_height = splitter.sizes()[1]
    first.close()

    second = MainWindow(state_file_path=path)
    second.show()
    run_events_for(0.2)
    assert second.grid_lines_selector.get() == 3
    assert second.marker_snap["x"].get() == "Snap to peak"
    assert second.settings.show_fit_minor
    assert second.normalize_d80.get()
    assert (
        second.workspace.dockWidgetArea(second.docks["profile_max"])
        != Qt.DockWidgetArea.NoDockWidgetArea
    )
    assert second.settings.symmetric_fit
    assert second.bottom_rate.get() == 2.5
    assert not second.bottom_readouts["fit_error"].get()
    assert second.height_map_panel.get_saved_state() == [-5.0, None]
    assert second.height_map_panel.height_locks[0].isChecked()
    assert (
        second.status_digital_gain_selector.get()
        == second.digital_gain_selector.get()
        == second.settings.digital_gain
        == gain
    )
    assert (
        second.workspace.dockWidgetArea(second.docks["metrics"])
        == Qt.DockWidgetArea.RightDockWidgetArea
    )
    assert second.docks["height_map"] in second.workspace.tabifiedDockWidgets(
        second.docks["metrics"]
    )
    assert second.docks["profile"].isHidden()
    assert second.show_circle_checkbox.get()
    center = second.image_view.circle_marker.center_in_image()
    assert (center.x(), center.y()) == (114, 97)
    assert second.docks["profile"].objectName() in second.workspace.minimized
    metrics = second.roi_metrics_plot_widget
    peak_x = metrics.plot_docks[metrics.position_plots["peak_x"]]
    peak_y = metrics.plot_docks[metrics.position_plots["peak_y"]]
    assert (
        metrics.plot_area.dockWidgetArea(peak_x) != Qt.DockWidgetArea.NoDockWidgetArea
    )
    assert not peak_x.isHidden()
    assert peak_y.isHidden()
    assert second.findChild(QSplitter, "sidebar_messages_splitter").sizes()[
        1
    ] == pytest.approx(output_height, abs=15)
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


def test_tabs_messages_and_status_bar(window, tmp_path, monkeypatch):
    import config

    monkeypatch.setattr(config, "CAPTURES_DIR", tmp_path)
    assert window.image_view.isVisible()
    tab_bar = window.workspace.findChild(QTabBar)
    assert tab_bar.isMovable() and not tab_bar.tabsClosable()
    assert (
        tab_bar.mapTo(window, QPoint()).x() > window.sidebar.mapTo(window, QPoint()).x()
    )
    assert not window.menuBar().isVisible()
    window.simulated_beam_checkbox.set_and_trigger(True)
    window.docks["metrics"].raise_()
    run_events_for(1.5)
    assert window.settings.metrics_enabled
    assert window.acquisition.camera.connected
    labels = [label.text() for label in window.statusBar().findChildren(QLabel)]
    assert all(window._camera.description not in text for text in labels)
    assert not window.status_message.text().startswith("Connected to ")
    for key in ("peak_x", "peak_y"):
        plot = window.roi_metrics_plot_widget.position_plots[key]
        _, peaks = plot.curve.getData()
        assert len(peaks)
    assert window.status_fps.text().startswith("FPS")
    window.sidebar.verticalScrollBar().setValue(
        window.sidebar.verticalScrollBar().maximum()
    )
    assert window.output_terminal.isVisible()
    assert not window.sidebar.isAncestorOf(window.output_terminal)
    print("Latest camera message")
    run_events_for(0.1)
    assert window.status_message.text() == "Latest camer..."
    assert window.status_message.toolTip() == "Latest camera message"
    window.docks["stability"].raise_()
    run_events_for(0.3)
    assert not window.settings.metrics_enabled
    window.stability_panel.duration_selector.set(0.05)  # 3 s
    window.stability_panel._on_start_stop()
    run_events_for(4.5)
    assert not window.stability_panel.run.running
    assert "Max power" in window.stability_panel.stats_label.text()
    assert len(list((tmp_path / "stability").glob("*.csv"))) == 2


def test_peak_hold_and_reset(window):
    window.simulated_beam_checkbox.set_and_trigger(True)
    run_events_for(1.5)
    assert window._last_status.peak_hold_percent is not None
    message = window.status_message.text()
    window._reset_peak_hold()
    assert window.acquisition._peak_hold is None
    assert window.status_message.text() == message


def test_data_log_writes_csv(window, tmp_path, monkeypatch):
    import config

    monkeypatch.setattr(config, "CAPTURES_DIR", tmp_path)
    window.simulated_beam_checkbox.set_and_trigger(True)
    window.log_path_selector.set("log")
    window.log_interval_selector.set(0.2)
    run_events_for(1.0)
    window._on_log_click()
    run_events_for(1.5)
    window._on_log_click()
    lines = (tmp_path / "logs" / "log.csv").read_text(encoding="utf-8").splitlines()
    assert lines[0].startswith("time,elapsed [s],brightest pixel")
    assert len(lines) >= 5


def test_second_moments_and_height_map(window):
    window.simulated_beam_checkbox.set_and_trigger(True)
    window.second_moments_checkbox.set_and_trigger(True)
    window.d80_checkbox.set_and_trigger(True)
    window.docks["height_map"].raise_()
    run_events_for(2.0)
    assert "D4σ" in window.status_sizes.text()
    assert "D80" in window.status_sizes.text()
    assert not window.status_fit.text()


def test_tab_controls_and_profile_fit_legend(window):
    assert window.docks["profile"].windowTitle() == "Profile Mean"
    assert window.docks["profile_max"].windowTitle() == "Profile Max"
    for key, panel in window.profile_panels.items():
        assert panel.isAncestorOf(window.profile_fits[key])
    assert (
        window.use_roi_checkbox.parentWidget().parentWidget().objectName()
        == "section_ROI"
    )
    assert (
        window.docks["roi"].titleBarWidget().isAncestorOf(window.roi_same_cmap_checkbox)
    )
    assert window.roi_metrics_plot_widget.isAncestorOf(window.metrics_seconds_selector)

    frame = np.array([[1, 2], [5, 8]], dtype=np.float32)
    window.shared.analysis_frame.set(frame)
    window.settings.roi_rect = (0, 0, 2, 2)
    window._update_profile_plots(window.profile_plots.keys())
    assert list(window.profile_plots["profile"].curves[0].getData()[1]) == [300, 500]
    assert list(window.profile_plots["profile_max"].curves[0].getData()[1]) == [
        500,
        800,
    ]
    profile = window.profile_plots["profile"]
    profile.set_fit_curves([2, 3], [4, 5])
    assert [label.text for _, label in profile.legend.items] == [
        "horizontal",
        "vertical",
        "horizontal fit",
        "vertical fit",
    ]
    profile.reset_history()
    assert [label.text for _, label in profile.legend.items] == [
        "horizontal",
        "vertical",
    ]


def test_size_plots_are_independent_and_use_calibrated_units(window):
    from core.acquisition import METRIC_KEYS, POSITION_KEYS, SIZE_KEYS

    metrics = window.roi_metrics_plot_widget
    series = {
        key: np.array([1.0, 4.0]) for key in (*METRIC_KEYS, *POSITION_KEYS, *SIZE_KEYS)
    }
    window.docks["metrics"].raise_()
    for key, plot in metrics.size_plots.items():
        assert metrics.plot_docks[plot].isHidden()
        window.metric_checkboxes[key].set_and_trigger(True)
    metrics.update_plot(series)
    assert all(plot.get_current_value() == 4 for plot in metrics.size_plots.values())
    window.normalize_d80.set_and_trigger(True)
    metrics.update_plot(series, pixel_size_um=2.5)
    for key, plot in metrics.size_plots.items():
        expected = 10 * np.sqrt(2 / np.log(5)) if key == "d80" else 10
        assert plot.get_current_value() == pytest.approx(expected)
        assert metrics.plot_docks[plot].windowTitle().endswith("[µm]")
        window.metric_checkboxes[key].set_and_trigger(False)
        assert metrics.plot_docks[plot].isHidden()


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

    assert SIMULATED_KEY not in dict(window._source_entries())
    window.source_dropdown.set_and_trigger("video:7")
    window.simulated_beam_checkbox.set_and_trigger(True)
    assert window.settings.source == window.source_dropdown.get() == SIMULATED_KEY
    assert window.source_dropdown.widget.currentText() == "Debug: Simulated Beam"
    assert SIMULATED_KEY in dict(window._source_entries())
    assert window.source_dropdown.isEnabled()
    window.simulated_beam_checkbox.set_and_trigger(False)
    assert window.settings.source == window.source_dropdown.get() == "video:7"
    assert SIMULATED_KEY not in dict(window._source_entries())
    window.simulated_beam_checkbox.set_and_trigger(True)
    window.source_dropdown.set_and_trigger("video:7")
    assert not window.simulated_beam_checkbox.get()
    assert window.settings.source == "video:7"
    assert window.source_dropdown.widget.findData(SIMULATED_KEY) == -1


def test_camera_menu_usb_and_success_order(window, monkeypatch):
    from cameras import Camera, Source

    sources = [
        Source("video:0", "Integrated Camera", "internal", 300, integrated=True),
        Source("video:1", "Older USB camera", "usb-older", 100),
        Source("video:2", "Other camera", "other"),
        Source("video:3", "Last successful camera", "last-successful"),
        Source("video:4", "Newer USB camera", "usb-newer", 200),
    ]
    monkeypatch.setattr("gui.main_window.list_sources", lambda: sources.copy())
    window._source_entries()
    window.settings.source = window.acquisition.camera.source = "video:3"
    window._on_source_changed(Camera())
    assert window.gui_state.value("camera/recent_successes", type=list) == [
        "last-successful"
    ]
    assert list(dict(window._source_entries())) == [
        "video:4",
        "video:1",
        "video:3",
        "video:2",
        "video:0",
    ]
    window.settings.source = window.acquisition.camera.source = ""


def test_colormap_menu_reopens_in_recent_selection_order(window):
    menu = window.colormap_dropdown.widget
    assert menu.itemText(0) == "Jet + Gray"
    for name in ("Turbo", "Gray", "Turbo"):
        menu.setCurrentText(name)
        menu.textActivated.emit(name)
    menu.showPopup()
    assert [menu.itemText(i) for i in range(3)] == ["Turbo", "Gray", "Jet + Gray"]
    assert menu.currentText() == window.settings.colormap == "Turbo"
    assert window.gui_state.value("display/recent_colormaps", type=list) == [
        "Turbo",
        "Gray",
    ]
    menu.hidePopup()


@pytest.mark.parametrize("selector_name", ["gain_selector", "exposure_selector"])
def test_shift_arrows_move_camera_sliders_ten_steps(window, selector_name):
    selector = getattr(window, selector_name)
    selector.setEnabled(True)
    selector.set_slider_range((0.0, 100.0))
    slider = selector.slider
    slider.setValue(500)
    QTest.keyClick(slider, Qt.Key.Key_Right)
    assert slider.value() == 501
    QTest.keyClick(slider, Qt.Key.Key_Right, Qt.KeyboardModifier.ShiftModifier)
    assert slider.value() == 511
    QTest.keyClick(slider, Qt.Key.Key_Down, Qt.KeyboardModifier.ShiftModifier)
    assert slider.value() == 501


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
    assert gain.slider.isVisibleTo(window)
    gain.slider.setValue(gain.slider.maximum() // 2)
    assert window.settings.gain == pytest.approx(10.0)


def test_pixel_size_is_unset_until_configured_or_remembered(window):
    from cameras.generic.camera import GenericCamera
    from cameras.simulated import SimulatedBeamCamera

    assert window.settings.pixel_size_um is None
    generic = GenericCamera()
    window._on_source_changed(generic)
    assert window.pixel_size_selector.widget.text() == "Unset"
    window.pixel_size_selector.set_and_trigger(4.2)
    window._on_source_changed(SimulatedBeamCamera())
    assert window.settings.pixel_size_um == 12.0
    window._on_source_changed(generic)
    assert window.settings.pixel_size_um == 4.2
    window.pixel_size_selector.set_and_trigger(0.0)
    window._on_source_changed(generic)
    assert window.settings.pixel_size_um is None


def test_snapshot_and_screenshot_paths(window, tmp_path, monkeypatch):
    import config

    monkeypatch.setattr(config, "CAPTURES_DIR", tmp_path)
    window.snapshot_path_selector.set("test/beam.tif")
    assert window._snapshot_base_path() == tmp_path / "snapshots" / "test" / "beam"
    assert window._snapshot_base_path("screenshots") == (
        tmp_path / "screenshots" / "test" / "beam"
    )
    window.snapshot_path_selector.set(str(tmp_path / "beam.tif"))
    assert window._snapshot_base_path("screenshots") == tmp_path / "beam"


def test_status_background_button_shares_capture_state(window, monkeypatch):
    requests = []
    window.simulated_beam_checkbox.set_and_trigger(True)
    run_events_for(1.0)
    assert window.acquisition.camera.connected
    request = object()

    def start(seconds):
        requests.append(seconds)
        return request

    monkeypatch.setattr(window.acquisition, "request_background", start)
    window.bg_seconds_selector.set(2.5)
    window.status_bg_button.widget.click()
    assert requests == [2.5]
    assert not window.status_bg_button.widget.isEnabled()
    assert not window.take_bg_button.widget.isEnabled()
    window._on_take_background_click()
    assert requests == [2.5]
    window.signals.background_finished.emit(request, True)
    assert window.status_bg_button.widget.isEnabled()
    assert window.take_bg_button.widget.isEnabled()


def test_docks_can_move_but_have_no_close_or_float_buttons(window):
    movable = QDockWidget.DockWidgetFeature.DockWidgetMovable
    assert all(dock.features() == movable for dock in window.docks.values())
    assert all(not dock.isFloating() for dock in window.docks.values())
    assert window.workspace.createPopupMenu() is None
    window.workspace.addDockWidget(
        Qt.DockWidgetArea.RightDockWidgetArea, window.docks["roi"]
    )
    run_events_for(0.1)
    assert {"full", "roi"} <= window._visible_docks
    window.workspace.tabifyDockWidget(window.docks["full"], window.docks["roi"])
    window.docks["roi"].raise_()
    run_events_for(0.1)
    assert "roi" in window._visible_docks and "full" not in window._visible_docks

    window.docks["roi"].titleBarWidget().findChild(QToolButton).click()
    assert window.docks["roi"].isHidden()
    assert window.minimized_views_button.isVisible()
    window._populate_minimized_views()
    window.minimized_views_menu.actions()[0].trigger()
    assert "roi" in window._visible_docks
    assert not window.minimized_views_button.isVisible()


def test_sidebar_output_stops_at_one_line(window):
    splitter = window.findChild(QSplitter, "sidebar_messages_splitter")
    assert splitter.orientation() == Qt.Orientation.Vertical
    assert not splitter.childrenCollapsible()
    output = window.output_terminal
    output.log("Long message " * 120)
    run_events_for(0.1)
    splitter.setSizes([10000, 0])
    run_events_for(0.1)
    browser = output.widget
    assert browser.horizontalScrollBar().isVisible()
    text_height = browser.viewport().height() - 2 * browser.document().documentMargin()
    assert output.min_lines == 1
    assert text_height >= browser.fontMetrics().lineSpacing()


def test_metric_toggles_and_distinct_tracking_lines(window):
    metrics = window.roi_metrics_plot_widget
    window.docks["metrics"].raise_()
    window.metric_checkboxes["width"].set_and_trigger(False)
    assert metrics.plot_docks[metrics.avg_plot].isHidden()
    assert metrics._time_leader is metrics.max_plot
    fit_x = metrics.plot_docks[metrics.position_plots["fit_x"]]
    peak_x = metrics.plot_docks[metrics.position_plots["peak_x"]]
    peak_y = metrics.plot_docks[metrics.position_plots["peak_y"]]
    assert len({fit_x, peak_x, peak_y}) == 3
    window.metric_checkboxes["fit_x"].set_and_trigger(False)
    assert fit_x.isHidden() and not peak_x.isHidden()
    window.metric_checkboxes["peak_x"].set_and_trigger(False)
    assert peak_x.isHidden() and not peak_y.isHidden()
    window.metric_checkboxes["fit_x"].set_and_trigger(True)
    assert not fit_x.isHidden() and peak_x.isHidden()

    plot = metrics.max_plot
    plot.update_plot([0, 1], [2, 3])
    metrics.track_max_button.setChecked(True)
    metrics.track_min_button.setChecked(True)
    low = plot._extremes["min"]["line"]
    high = plot._extremes["max"]["line"]
    assert low.pen.style() == Qt.PenStyle.DotLine
    assert high.pen.style() == Qt.PenStyle.DashLine
    assert high.pen.widthF() > plot.curve.opts["pen"].widthF()
    assert low.label.toPlainText() == "MIN"
    assert high.label.toPlainText() == "MAX"


def test_camera_source_restores_after_debug_is_turned_off(qapp, tmp_path, monkeypatch):
    from gui.main_window import MainWindow

    # Preserve the prior selection even when the physical camera is unplugged.
    monkeypatch.setattr("gui.main_window.list_sources", list)
    monkeypatch.setattr("core.acquisition.CameraHandler.connect", lambda *_: False)
    path = tmp_path / "state.ini"
    legacy = QSettings(str(path), QSettings.Format.IniFormat)
    legacy.setValue("value/camera_source", "simulated")
    legacy.setValue("camera/last_source", "video:7")
    legacy.setValue("value/debug_simulated_beam", True)
    legacy.sync()

    first = MainWindow(state_file_path=path)
    assert first.simulated_beam_checkbox.get()
    first.simulated_beam_checkbox.set_and_trigger(False)
    assert first.source_dropdown.get() == "video:7"
    first.close()

    second = MainWindow(state_file_path=path)
    assert not second.simulated_beam_checkbox.get()
    assert second.settings.source == second.source_dropdown.get() == "video:7"
    second.close()


def test_decimal_point_used_under_german_locale(qapp, tmp_path):
    from gui.main_window import MainWindow

    QLocale.setDefault(QLocale(QLocale.Language.German))
    window = MainWindow(state_file_path=tmp_path / "state.ini")
    try:
        widget = window.gain_selector.widget
        widget.setValue(2.5)
        assert widget.text() == "2.50"
        widget.lineEdit().setText("3.75")
        widget.interpretText()
        assert widget.value() == 3.75
    finally:
        window.close()


def test_status_snapshot_button_uses_snapshot_settings(window, monkeypatch, tmp_path):
    import config

    requests = []
    monkeypatch.setattr(config, "CAPTURES_DIR", tmp_path)
    window.simulated_beam_checkbox.set_and_trigger(True)
    run_events_for(1.0)
    assert window.acquisition.camera.connected
    monkeypatch.setattr(
        window.acquisition, "request_snapshot", lambda *args: requests.append(args)
    )
    window.snapshot_path_selector.set("beam")
    window.snapshot_avg_selector.set(3)
    window.status_snapshot_button.widget.click()
    assert len(requests) == 1
    assert requests[0][0] == tmp_path / "snapshots" / "beam"
    assert requests[0][2] == 3
    assert not window.status_snapshot_button.widget.isEnabled()
    assert not window.snapshot_button.widget.isEnabled()
    window._on_action_finished("snapshot")
    assert window.status_snapshot_button.widget.isEnabled()
    assert window.snapshot_button.widget.isEnabled()


def test_help_button_replaces_f1_and_quit_shortcuts(window, monkeypatch):
    dialogs = []
    monkeypatch.setattr(QMessageBox, "information", lambda *args: dialogs.append(args))
    shortcuts = {action.shortcut().toString() for action in window.actions()}
    assert "F1" not in shortcuts and "Ctrl+Q" not in shortcuts
    assert window.status_help_button.x() < window.status_bg_button.x()
    window.status_help_button.widget.click()
    assert len(dialogs) == 1
    assert "Ctrl+S" in dialogs[0][2] and "Ctrl+P" in dialogs[0][2]
    assert "F1" not in dialogs[0][2] and "Ctrl+Q" not in dialogs[0][2]


def test_height_map_view_buttons_survive_surface_refresh(window):
    panel = window.height_map_panel
    frame = np.arange(16).reshape(4, 4)
    for name, expected, hidden_axis in (
        ("Front", (0, -90), panel.axes.yaxis),
        ("Back", (0, 90), panel.axes.yaxis),
        ("Left", (0, 180), panel.axes.xaxis),
        ("Right", (0, 0), panel.axes.xaxis),
        ("Top", (90, -90), panel.axes.zaxis),
    ):
        panel.view_buttons[name].click()
        assert (panel.axes.elev, panel.axes.azim) == expected
        panel.update_map(frame, (0, 15), "Jet", window._to_percent)
        assert (panel.axes.elev, panel.axes.azim) == expected
        assert not hidden_axis.label.get_visible()
        assert all(
            not tick.label1.get_visible() for tick in hidden_axis.get_major_ticks()
        )


def test_circle_and_x_markers_can_be_shown_independently(window):
    view = window.image_view
    window.show_x_checkbox.set_and_trigger(True)
    window.show_circle_checkbox.set_and_trigger(True)
    assert view.x_marker.isVisible() and view.circle_marker.isVisible()
    x_center = view.x_marker.center_in_image()
    view.circle_marker.set_center(150, 210, user_positioned=True)
    window.show_circle_checkbox.set_and_trigger(False)
    assert view.x_marker.isVisible() and not view.circle_marker.isVisible()
    window.show_circle_checkbox.set_and_trigger(True)
    assert view.circle_marker.center_in_image() == QPoint(150, 210)
    assert view.x_marker.center_in_image() == x_center


def test_use_current_range_in_absolute_mode(window):
    assert window.colormap_dropdown.widget.itemText(0) == "Jet + Gray"
    assert window.cmap_radio.button_labels == ["Image", "100%", "Custom"]
    window.cmap_radio.set_and_trigger(ColormapMode.ABSOLUTE)
    window._on_status(
        Status(image_range_percent=(12.0, 85.5), roi_range_percent=(20.5, 65.1))
    )
    assert window.cmap_range_label.text() == "Shown range 12.0 - 85.5 %"
    assert window.cmap_use_current_button.widget.isEnabled()
    window.cmap_use_current_button.widget.click()
    assert window.cmap_radio.get() == ColormapMode.CUSTOM
    assert window.settings.colormap_mode == ColormapMode.CUSTOM
    assert window.settings.colormap_custom_percent == (12.0, 85.5)
    window.cmap_radio.set_and_trigger(ColormapMode.ABSOLUTE)
    assert window.cmap_use_roi_range_button.widget.isEnabled()
    window.cmap_use_roi_range_button.widget.click()
    assert window.settings.colormap_mode == ColormapMode.CUSTOM
    assert window.settings.colormap_custom_percent == (20.5, 65.1)


def test_background_subtraction_toggle_stays_synced(window, monkeypatch):
    monkeypatch.setattr(window.acquisition, "background_exists", lambda: False)
    window.status_bg_checkbox.widget.click()
    assert not window.settings.subtract_background
    assert not window.bg_checkbox.get() and not window.status_bg_checkbox.get()

    monkeypatch.setattr(window.acquisition, "background_exists", lambda: True)
    window.status_bg_checkbox.widget.click()
    assert window.settings.subtract_background
    assert window.bg_checkbox.get() and window.status_bg_checkbox.get()
    window.bg_checkbox.widget.click()
    assert not window.settings.subtract_background
    assert not window.status_bg_checkbox.get()

    window.bg_checkbox.widget.click()
    assert window.status_bg_checkbox.get()
    window.signals.background_switched_off.emit()
    assert not window.settings.subtract_background
    assert not window.bg_checkbox.get() and not window.status_bg_checkbox.get()


def test_ini_restores_typed_controls_from_strings(qapp, tmp_path):
    from gui.main_window import MainWindow

    path = tmp_path / "state.ini"
    path.write_text(
        "[value]\ngrid_lines=7\nmetrics_history_s=42\nprofile_max=1\nprofile_show_fit=false\nmetric_visible_mean=false\n",
        encoding="utf-8",
    )
    window = MainWindow(state_file_path=path)
    try:
        run_events_for(0.2)
        assert window.grid_lines_selector.get() == 7
        assert window.metrics_seconds_selector.get() == 42
        assert not window.profile_fits["profile"].get()
        assert not window.profile_fits["profile_max"].get()
        assert not window.metric_checkboxes["mean"].get()
        assert "Could not restore" not in window.output_terminal.widget.toPlainText()
    finally:
        window.close()


def test_marker_follow_modes_use_full_image_coordinates(window):
    window.show_x_checkbox.set_and_trigger(True)
    window.show_circle_checkbox.set_and_trigger(True)
    window.marker_snap["x"].set_and_trigger("Snap to peak")
    window.marker_snap["circle"].set_and_trigger("Snap to fit")
    window._last_status = Status(peak_xy_px=(15, 22))
    window.shared.fit_result.set((1, 30.25, 40.75, 5, 6, 0, 0, 0))
    window._snap_markers()
    x, circle = window.image_view.markers
    assert (x.pos().x(), x.pos().y()) == (15.5, 22.5)
    assert (circle.pos().x(), circle.pos().y()) == (30.75, 41.25)
    window.marker_snap["x"].set_and_trigger("Manual")
    window._last_status = Status(peak_xy_px=(25, 32))
    window.shared.fit_result.set((1, 50.25, 60.75, 5, 6, 0, 0, 0))
    window._snap_markers()
    assert (x.pos().x(), x.pos().y()) == (15.5, 22.5)
    assert (circle.pos().x(), circle.pos().y()) == (50.75, 61.25)


def test_metrics_keep_navigation_inside_configured_history(window):
    metrics = window.roi_metrics_plot_widget
    window.metrics_seconds_selector.set_and_trigger(20)
    leader = metrics._time_leader
    leader.setXRange(-30, -24, padding=0)
    assert leader.viewRange()[0] == pytest.approx((-20, -14))
    leader.setXRange(2, 8, padding=0)
    assert leader.viewRange()[0] == pytest.approx((-6, 0))
    leader.setYRange(5, 8, padding=0)
    assert leader.viewRange()[1] == pytest.approx((5, 8))


def test_status_bar_keeps_summary_of_multiline_log(window):
    terminal = window.output_terminal
    terminal.log(
        "[Warning] Restore failed\nSupported signatures:\n  Qt.setValue(val: int)"
    )
    run_events_for(0.1)
    assert len(window.status_message.text()) == 15
    assert window.status_message.text().endswith("...")
    assert window.status_message.toolTip().endswith("[Warning] Restore failed")
    assert "Qt.setValue(val: int)" in terminal.widget.toPlainText()


def test_bottom_bar_selects_formats_and_throttles_values(window):
    from analysis.processing import FitSummary
    from gui.main_window import _format_bottom_value

    assert [
        _format_bottom_value(x) for x in (0.001234, 9.999, 12.345, 99.99, 1234.56)
    ] == [
        "0.00123",
        "10.0",
        "12.3",
        "100",
        "1235",
    ]
    window.bottom_rate.set_and_trigger(5)
    window.bottom_readouts["roi_mean"].set_and_trigger(True)
    window.bottom_readouts["fps"].set_and_trigger(False)
    window._last_bottom_update = float("-inf")
    window._on_status(Status(fps=30, mean_percent=1.234))
    assert window.status_power.text() == "ROI mean: 1.23 %"
    assert window.status_fps.isHidden()
    window._on_status(Status(max_percent=125, mean_percent=345.6))
    assert window.status_power.text() == "ROI mean: 1.23 %"
    assert window.get_banner_showing_state()
    run_events_for(0.3)
    assert window.status_power.text() == "ROI mean: 346 %"

    window.fit_checkbox.set_and_trigger(True)
    window._on_status(
        Status(fit_summary=FitSummary.from_fit((1, 2, 3, 4, 5, 0, 0, 0.004567), None))
    )
    run_events_for(0.3)
    assert "Fit err: 0.457 %" in window.status_fit.text()
    window.symmetric_fit_checkbox.set_and_trigger(True)
    assert window.settings.symmetric_fit and not window.status_fit.text()


def test_fit_error_has_its_own_metric_plot(window):
    from core.acquisition import METRIC_KEYS, POSITION_KEYS, SIZE_KEYS

    metrics = window.roi_metrics_plot_widget
    series = {
        key: np.array([1.0, 2.0]) for key in (*METRIC_KEYS, *POSITION_KEYS, *SIZE_KEYS)
    }
    series["fit_error_percent"] = np.array([0.51, 0.82])
    window.metric_checkboxes["fit_error"].set_and_trigger(True)
    metrics.update_plot(series)
    assert metrics.fit_error_plot.get_current_value() == 0.82


def test_metric_docks_can_move_resize_and_restore(window):
    window.docks["metrics"].raise_()
    run_events_for(0.1)
    metrics = window.roi_metrics_plot_widget
    docks = metrics.plot_docks
    area = metrics.plot_area
    avg, max_power, mean = (
        docks[plot] for plot in (metrics.avg_plot, metrics.max_plot, metrics.mean_plot)
    )
    assert avg.features() == QDockWidget.DockWidgetFeature.DockWidgetMovable
    assert area.createPopupMenu() is None
    area.resizeDocks([max_power, mean], [250, 95], Qt.Orientation.Vertical)
    run_events_for(0.1)
    assert max_power.height() > mean.height()
    area.addDockWidget(Qt.DockWidgetArea.TopDockWidgetArea, avg)
    area.addDockWidget(Qt.DockWidgetArea.TopDockWidgetArea, mean)
    area.tabifyDockWidget(avg, mean)
    state = metrics.get_saved_state()
    area.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, mean)
    metrics.restore_saved_state(state)
    assert mean in area.tabifiedDockWidgets(avg)
    assert area.dockWidgetArea(mean) == Qt.DockWidgetArea.TopDockWidgetArea


def test_marker_drag_uses_circle_interior_and_prefers_x_on_overlap(window):
    view = window.image_view
    viewport = view.viewport()
    window.show_circle_checkbox.set_and_trigger(True)
    run_events_for(0.1)
    original = view.circle_marker.center_in_image()
    press = view.mapFromScene(original)
    QTest.mousePress(viewport, Qt.MouseButton.LeftButton, pos=press)
    assert view.circle_marker.is_interacting()
    target = press + QPoint(20, 0)
    QTest.mouseMove(viewport, target)
    QTest.mouseRelease(viewport, Qt.MouseButton.LeftButton, pos=target)
    assert view.circle_marker.center_in_image().x() > original.x()

    window.show_x_checkbox.set_and_trigger(True)
    center = view.x_marker.center_in_image()
    view.circle_marker.set_center(center.x(), center.y())
    press = view.mapFromScene(center)
    QTest.mousePress(viewport, Qt.MouseButton.LeftButton, pos=press)
    assert view.x_marker.is_interacting()
    assert not view.circle_marker.is_interacting()
    QTest.mouseRelease(viewport, Qt.MouseButton.LeftButton, pos=press)


@pytest.mark.parametrize("checkbox", ["bg_checkbox", "status_bg_checkbox"])
def test_subtraction_captures_missing_background_once(
    window, tmp_path, monkeypatch, checkbox
):
    import config

    monkeypatch.setattr(config, "BACKGROUND_DIR", tmp_path)
    window.simulated_beam_checkbox.set_and_trigger(True)
    run_events_for(1.0)
    assert window.acquisition.camera.connected
    assert not window.acquisition.background_exists()
    assert window.colormap_dropdown.get() == "Jet + Gray"

    window.bg_seconds_selector.set(0.2)
    getattr(window, checkbox).widget.click()
    pending = window._background_request
    assert pending is not None
    assert not window.settings.subtract_background
    for button in (window.bg_checkbox, window.status_bg_checkbox):
        assert not button.isEnabled() and not button.get()
        button.widget.click()
    assert window._background_request is pending

    deadline = time.monotonic() + 5
    while not window.shared.background_subtracted.get() and time.monotonic() < deadline:
        run_events_for(0.1)
    assert window.acquisition.background_exists()
    assert window.shared.background_subtracted.get()
    assert window.bg_checkbox.isEnabled() and window.bg_checkbox.get()
    assert window.status_bg_checkbox.isEnabled() and window.status_bg_checkbox.get()


def test_failed_auto_background_capture_leaves_subtraction_off(
    window, tmp_path, monkeypatch
):
    import config

    def fail_save(*_args):
        raise OSError("simulated write failure")

    monkeypatch.setattr(config, "BACKGROUND_DIR", tmp_path)
    monkeypatch.setattr("core.acquisition.save_background", fail_save)
    window.simulated_beam_checkbox.set_and_trigger(True)
    run_events_for(1.0)
    window.bg_seconds_selector.set(0.0)
    window.status_bg_checkbox.widget.click()
    assert window._background_request is not None
    deadline = time.monotonic() + 5
    while window._background_request is not None and time.monotonic() < deadline:
        run_events_for(0.1)
    assert window._background_request is None
    assert not window.settings.subtract_background
    assert window.bg_checkbox.isEnabled() and not window.bg_checkbox.get()
    assert window.status_bg_checkbox.isEnabled() and not window.status_bg_checkbox.get()


def test_saved_subtraction_preference_does_not_capture_on_startup(
    qapp, tmp_path, monkeypatch
):
    import config
    from gui.main_window import MainWindow

    monkeypatch.setattr(config, "BACKGROUND_DIR", tmp_path / "backgrounds")
    path = tmp_path / "state.ini"
    path.write_text(
        "[value]\ncamera_source=simulated\ndebug_simulated_beam=true\nsubtract_background=true\n",
        encoding="utf-8",
    )
    window = MainWindow(state_file_path=path)
    try:
        window.show()
        run_events_for(1.0)
        assert window.acquisition.camera.connected
        assert window._background_request is None
        assert not window.acquisition.background_exists()
        assert not window.settings.subtract_background
    finally:
        window.close()


def test_sidebar_wheel_scrolls_without_changing_controls(window):
    window.gain_selector.setEnabled(True)
    window.gain_selector.set_slider_range((0, 20))
    controls = (
        (window.colormap_dropdown.widget, window.colormap_dropdown.get),
        (window.grid_lines_selector.widget, window.grid_lines_selector.get),
        (window.gain_selector.slider, window.gain_selector.get),
    )
    scrollbar = window.sidebar.verticalScrollBar()
    for widget, get in controls:
        scrollbar.setValue(0)
        original = get()
        event = QWheelEvent(
            QPointF(5, 5),
            QPointF(widget.mapToGlobal(QPoint(5, 5))),
            QPoint(),
            QPoint(0, -120),
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
            Qt.ScrollPhase.NoScrollPhase,
            False,
        )
        QApplication.sendEvent(widget, event)
        assert get() == original
        assert scrollbar.value() > 0


def test_messages_keep_latest_visible_when_shrinking(window):
    splitter = window.findChild(QSplitter, "sidebar_messages_splitter")
    terminal = window.output_terminal
    scrollbar = terminal.widget.verticalScrollBar()
    splitter.setSizes([100, 800])
    terminal.log("\n".join(f"Message {i}" for i in range(10)))
    run_events_for(0.1)
    assert scrollbar.maximum() == 0

    two_lines = (
        terminal.minimumSizeHint().height()
        + terminal.widget.fontMetrics().lineSpacing()
    )
    splitter.setSizes([splitter.height() - two_lines, two_lines])
    run_events_for(0.1)
    assert scrollbar.maximum() > 0
    assert scrollbar.value() == scrollbar.maximum()

    scrollbar.setValue(0)
    splitter.setSizes([splitter.height() - two_lines - 20, two_lines + 20])
    run_events_for(0.1)
    assert scrollbar.maximum() > 0 and scrollbar.value() == 0


def test_height_map_reuses_surface_and_preserves_zoom(window):
    panel = window.height_map_panel
    first = np.arange(16).reshape(4, 4)
    panel.update_map(first, (0, 15), "Jet + Gray", lambda values: values)
    surface = panel.axes.collections[0]
    panel.axes.set_xlim(1, 3)
    panel.update_map(first + 20, (20, 35), "Jet + Gray", lambda values: values)
    assert list(panel.axes.collections) == [surface]
    assert panel.axes.get_xlim() == pytest.approx((1, 3))
    assert panel.axes.yaxis_inverted()
    assert panel.axes.get_zlim()[1] > 35
    panel.canvas.draw()


def test_height_map_can_fix_either_limit_and_set_custom_range(window):
    panel = window.height_map_panel
    frame = np.arange(16).reshape(4, 4)

    def show(values):
        panel.update_map(values, (0, 50), "Gray", lambda data: data)

    show(frame)
    initial_low, initial_high = panel.axes.get_zlim()
    lock_min, lock_max = panel.height_locks
    min_field, max_field = panel.height_fields

    lock_min.click()
    show(frame + 20)
    assert panel.axes.get_zlim()[0] == initial_low
    assert panel.axes.get_zlim()[1] > 35

    lock_max.click()
    max_field.widget.setValue(29)
    min_field.widget.setValue(-7)
    show(frame + 20)
    assert panel.axes.get_zlim() == (-7, 29)
    panel.canvas.draw()  # the surface includes faces outside the fixed range
    max_field.widget.setValue(-10)
    assert max_field.get() == 29
    assert panel.axes.get_zlim() == (-7, 29)

    lock_min.click()
    show(frame + 100)
    low, high = panel.axes.get_zlim()
    assert low < high == 29
    panel.canvas.draw()  # the entire surface is outside the fixed range

    lock_max.click()
    show(frame)
    assert panel.axes.get_zlim() == (initial_low, initial_high)


def test_disconnect_warning_uses_top_banner_and_clears_on_reconnection(window):
    from cameras.simulated import SimulatedBeamCamera

    camera = SimulatedBeamCamera()
    window.settings.source = "test"
    window._on_source_changed(camera)
    window._on_status(Status(max_percent=125))
    red_style = window.top_banner.styleSheet()

    window._on_source_changed(None)
    assert not window.get_banner_showing_state()
    window.signals.connection_lost.emit("old-source")
    assert not window.get_banner_showing_state()
    window.signals.connection_lost.emit("test")
    assert window.get_banner_showing_state()
    assert window.get_banner_text() == "CAMERA DISCONNECTED"
    assert window.top_banner.styleSheet() != red_style

    window._on_source_changed(camera)
    assert not window.get_banner_showing_state()
    window._on_status(Status(max_percent=125))
    assert window.get_banner_text().startswith("TOO MUCH POWER")
    assert window.top_banner.styleSheet() == red_style
