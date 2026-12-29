"""The Metrics, Long-term and profile plots."""

import time
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np
import pyqtgraph as pg
import pytest
from pyapp.DONT_CHANGE.toolkit.number_fields import FloatSelector
from PySide6.QtCore import QPoint, QPointF, Qt, QTimer
from PySide6.QtGui import QAction, QColor, QImage, QPalette, QPen, QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QDialogButtonBox, QDockWidget
from src import config
from src.core.state import Status
from src.gui.panels.live_plot import DASHED, DOTTED
from src.gui.sidebar.display import RoiMode

from tests.helpers import (
    delete_plot_menus,
    present,
    records,
    returns,
    run_events_for,
    saved_in,
    without_fit_consumers,
)

if TYPE_CHECKING:
    from src.gui.main_window import MainWindow
    from src.gui.panels.metrics import MetricsTimePlots


def test_completed_long_term_run_links_to_saved_data(
    window: "MainWindow", tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    notices: list[tuple[object, ...]] = []
    monkeypatch.setattr(config, "CAPTURES_DIR", tmp_path)
    monkeypatch.setattr("src.gui.panels.stability.notify_saved", records(notices))
    panel = window.stability_panel
    panel.toggle()  # stopped by hand: saved, but no notification
    panel.run.add(panel.run.start_time, {"max": 10.0})
    panel.toggle()
    panel.wait_until_saved()
    assert notices == [] and list((tmp_path / "long-term").glob("long_term_*.csv"))
    panel.toggle()
    panel.run.add(panel.run.start_time, {"max": 10.0})
    panel.run.add(panel.run.start_time + panel.run.duration_s, {"max": 11.0})
    panel.refresh()
    panel.wait_until_saved()
    assert len(notices) == 1
    title, message, path = notices[0]
    assert (title, message) == ("Long-term run finished", "2 samples saved")
    assert isinstance(path, Path) and path.is_file()
    assert path.read_text(encoding="utf-8").startswith("date and time,t [s],")


def test_keep_awake_for_stability_without_camera_frames(
    window: "MainWindow", monkeypatch: pytest.MonkeyPatch
):
    without_fit_consumers(window)  # only the run needs the fit
    calls: list[bool] = []
    monkeypatch.setattr("src.gui.window.status.set_windows_awake", calls.append)
    panel = window.stability_panel
    monkeypatch.setattr(panel.duration_selector, "get", lambda: 0.001)
    panel.toggle()
    assert (
        calls == [True]
        and window.settings.capture_active
        and window.settings.fit_enabled
    )
    run_events_for(0.75)
    assert calls == [True, False]
    assert not panel.run.running and not window.settings.capture_active
    assert not window.settings.fit_enabled


def test_plots_are_made_when_their_tab_is_first_shown(
    qapp: QApplication, tmp_path: Path
):
    from src.gui.main_window import MainWindow
    from src.gui.panels.live_plot import LazyPlotPanel

    def made(win: "MainWindow") -> set[str]:
        panels = {key: dock.widget() for key, dock in win.docks.items()}
        return {
            key
            for key, panel in panels.items()
            if isinstance(panel, LazyPlotPanel) and panel._plots_built
        }

    def start() -> "MainWindow":
        win = MainWindow(open_profile=saved_in(tmp_path / "state"))
        win.workspace.return_to_tabs(win.docks["metrics"], show=False)
        win.docks["full"].raise_()
        win.show()
        run_events_for(0.3)
        return win

    window = start()
    try:
        assert not made(window)
        window.docks["metrics"].raise_()
        run_events_for(0.3)
        assert made(window) == {"metrics"}
        metrics = window.roi_metrics_plot_widget
        metrics.set_line(metrics.max_plot, "max")
        assert metrics.set_custom_x_range(-30, 0)
        window.metrics_controls.metric_checkboxes["d80"].set_and_trigger(True)
        window.docks["full"].raise_()
        run_events_for(0.1)
        saved = metrics.get_saved_state()
    finally:
        window.close()

    window = start()  # never opened in this session: its settings must survive
    try:
        assert not made(window)
        assert window.roi_metrics_plot_widget.get_saved_state() == saved
    finally:
        window.close()

    window = start()
    try:
        window.docks["metrics"].raise_()
        run_events_for(0.3)
        metrics = window.roi_metrics_plot_widget
        assert metrics.max_plot.tracks_extreme("max")
        assert not metrics.mean_plot.tracks_extreme("max")
        assert metrics.max_plot.viewRange()[0] == pytest.approx([-30, 0])
        assert not metrics.plot_docks[metrics.size_plots["d80"]].isHidden()
    finally:
        window.close()


def test_long_term_tab_opened_during_a_run_shows_its_samples(window: "MainWindow"):
    panel = window.stability_panel
    assert not panel._plots_built
    assert not panel.hint.isHidden() and panel.plot_scroll.isHidden()
    panel.run.start(60)
    for i in range(3):
        panel.run.add(panel.run.start_time + i, {"max": 50.0 + i})
    panel.refresh()
    assert "Peak power" in panel.stats_label.text()  # needs no plots
    assert not panel._plots_built
    window.docks["stability"].raise_()
    run_events_for(0.1)
    assert panel._plots_built
    assert panel.plot_scroll.isVisible() and panel.hint.isHidden()
    assert panel.plots["max"].get_current_value() == 52
    panel.run.stop()


def test_long_term_quantities_to_record_and_to_plot(window: "MainWindow"):
    from src.analysis import stability

    panel, controls = window.stability_panel, window.metrics_controls

    def shown() -> set[str]:
        return {key for key, plot in panel.plots.items() if not plot.isHidden()}

    assert panel.quantities == tuple(stability.LABELS)  # everything by default
    assert shown() == {"max", "fit_x", "fit_y", "fit_d"}
    controls.run_plot_checkboxes["fit_d"].set_and_trigger(False)
    controls.run_plot_checkboxes["centroid_x"].set_and_trigger(True)
    assert shown() == {"max", "fit_x", "fit_y", "centroid_x"}
    controls.record_checkboxes["centroid_x"].set_and_trigger(False)
    assert shown() == {"max", "fit_x", "fit_y"}  # plots need the recorded values
    assert not controls.run_plot_checkboxes["centroid_x"].isEnabled()
    assert set(panel.quantities) == set(stability.LABELS) - {"centroid_x"}
    assert window.settings.stability_quantities == set(panel.quantities)
    window.camera_manager._set_pixel_size(None)
    panel.run.start(60)
    for i in range(3):  # fit centers in pixels: shown although no pixel size is set
        panel.run.add(panel.run.start_time + i, {"max": 50.0, "fit_x_px": 10.0 + i})
    panel.refresh()
    assert "Fit center x [px]" in panel.stats_label.text()
    assert "Fit center y" not in panel.stats_label.text()  # no values
    for i in range(3, 6):  # only the new samples are added to the statistics
        panel.run.add(panel.run.start_time + i, {"max": 50.0, "fit_x_px": 10.0 + i})
    panel._next_update = 0.0
    panel.refresh()
    row = next(
        line for line in panel.stats_label.text().splitlines() if "center x" in line
    )
    assert row.split()[4:] == ["12.5", "1.87", "15", "5", "60"]
    title = present(panel.plots["fit_x"].plotItem).titleLabel.text
    assert "[px]" in title
    panel.run.stop()


def test_tab_controls_and_profile_fit_legend(window: "MainWindow"):
    assert window.docks["profile"].windowTitle() == "Profile Mean"
    assert window.docks["profile_max"].windowTitle() == "Profile Max"
    for panel in window.profile_panels.values():
        assert panel.isAncestorOf(panel.show_fit)
    assert (
        present(
            present(
                window.display_controls.roi_mode_radio.parentWidget()
            ).parentWidget()
        ).objectName()
        == "section_Display"
    )
    assert (
        window.docks["roi"]
        .titleBarWidget()
        .isAncestorOf(window.display_controls.roi_same_cmap_checkbox)
    )
    assert window.roi_metrics_plot_widget.isAncestorOf(
        window.metrics_controls.metrics_seconds_selector
    )

    frame = np.array([[1, 2], [5, 8]], dtype=np.float32)
    window.settings.roi_rect = (0, 0, 2, 2)
    window.settings.profile_averages = dict.fromkeys(window.profile_panels, 1)
    window.acquisition._collect_profiles(frame, None)
    window.drawing._update_profile_plots(window.profile_panels.keys())
    assert list(window.profile_panels["profile"].plot.curves[0].getData()[1]) == [
        300,
        500,
    ]
    assert list(window.profile_panels["profile_max"].plot.curves[0].getData()[1]) == [
        500,
        800,
    ]
    profile = window.profile_panels["profile"].plot
    profile.set_fit_curves([2, 3], [4, 5])
    assert [label.text for _, label in profile.legend.items] == [
        "horizontal",
        "vertical",
        "horizontal fit",
        "vertical fit",
    ]
    # Gaussian with 1/e² radius 4 px around center 0, on an offset of 10
    x = np.arange(-10, 11)
    profile.set_fit_curves(10 + 50 * np.exp(-2 * (x / 4) ** 2), None, baseline=10)
    xs, ys = profile.fit_e2_points[0].getData()
    assert np.allclose(np.abs(xs), 4, atol=0.1)
    assert np.allclose(ys, 10 + 50 * np.exp(-2))
    assert len(profile.legend.items) == 4  # no legend entry for the points
    profile.reset_history()
    assert [label.text for _, label in profile.legend.items] == [
        "horizontal",
        "vertical",
    ]
    assert not len(profile.fit_e2_points[0].getData()[0])


def test_size_plots_are_independent_and_use_calibrated_units(window: "MainWindow"):
    from src.core.stability_run import METRIC_KEYS, POSITION_KEYS, SIZE_KEYS

    metrics = window.roi_metrics_plot_widget
    series = {
        key: np.array([1.0, 4.0]) for key in (*METRIC_KEYS, *POSITION_KEYS, *SIZE_KEYS)
    }
    window.docks["metrics"].raise_()
    for key, plot in metrics.size_plots.items():
        assert metrics.plot_docks[plot].isHidden()
        window.metrics_controls.metric_checkboxes[key].set_and_trigger(True)
    metrics.update_plot(series)
    assert all(plot.get_current_value() == 4 for plot in metrics.size_plots.values())
    window.metrics_controls.normalize_d80.set_and_trigger(True)
    metrics.update_plot(series, pixel_size_um=2.5)
    for key, plot in metrics.size_plots.items():
        expected = 10 * np.sqrt(2 / np.log(5)) if key == "d80" else 10
        assert plot.get_current_value() == pytest.approx(expected)
        assert metrics.plot_docks[plot].windowTitle().endswith("[µm]")
        window.metrics_controls.metric_checkboxes[key].set_and_trigger(False)
        assert metrics.plot_docks[plot].isHidden()

    series["fit_angle_deg"] = np.array([10.0, 20.0])
    series["d4s_angle_deg"] = np.array([30.0, 40.0])
    for key, plot in metrics.angle_plots.items():
        assert metrics.plot_docks[plot].isHidden()
        window.metrics_controls.metric_checkboxes[key].set_and_trigger(True)
    assert "d4s_angle" in window.settings.size_plots  # computes the moments
    metrics.update_plot(series)
    assert metrics.angle_plots["fit_angle"].get_current_value() == 20
    assert metrics.angle_plots["d4s_angle"].get_current_value() == 40
    fit_dock = metrics.plot_docks[metrics.angle_plots["fit_angle"]]
    metrics.set_fit_angle_dimmed(True)
    assert "symmetric fit" in fit_dock.windowTitle()
    metrics.set_fit_angle_dimmed(False)
    assert fit_dock.windowTitle() == "Fit angle [°]"


def test_metric_toggles_and_distinct_tracking_lines(window: "MainWindow"):
    metrics = window.roi_metrics_plot_widget
    window.docks["metrics"].raise_()
    window.metrics_controls.metric_checkboxes["width"].set_and_trigger(False)
    assert metrics.plot_docks[metrics.avg_plot].isHidden()
    assert metrics._time_leader is metrics.max_plot
    for key in ("peak_x", "peak_y"):  # off at the start, like their checkboxes
        assert metrics.plot_docks[metrics.position_plots[key]].isHidden()
        window.metrics_controls.metric_checkboxes[key].set_and_trigger(True)
    fit_x = metrics.plot_docks[metrics.position_plots["fit_x"]]
    peak_x = metrics.plot_docks[metrics.position_plots["peak_x"]]
    peak_y = metrics.plot_docks[metrics.position_plots["peak_y"]]
    assert len({fit_x, peak_x, peak_y}) == 3
    window.metrics_controls.metric_checkboxes["fit_x"].set_and_trigger(False)
    assert fit_x.isHidden() and not peak_x.isHidden()
    window.metrics_controls.metric_checkboxes["peak_x"].set_and_trigger(False)
    assert peak_x.isHidden() and not peak_y.isHidden()
    window.metrics_controls.metric_checkboxes["fit_x"].set_and_trigger(True)
    assert not fit_x.isHidden() and peak_x.isHidden()

    plot = metrics.max_plot
    plot.update_plot([0, 1], [2, 3])
    metrics.track_max_button.setChecked(True)
    metrics.track_min_button.setChecked(True)
    low = plot._extremes["min"].line
    high = plot._extremes["max"].line
    assert low.pen.dashPattern() == list(DOTTED)
    assert high.pen.dashPattern() == list(DASHED)
    # bold and opaque: easy to see over the data
    assert high.pen.widthF() == low.pen.widthF() == 2
    assert high.pen.color() != low.pen.color()
    assert low.label.toPlainText() == "MIN"
    assert high.label.toPlainText() == "MAX"


def test_metrics_keep_navigation_inside_configured_history(window: "MainWindow"):
    metrics = window.roi_metrics_plot_widget
    window.metrics_controls.metrics_seconds_selector.set_and_trigger(20)
    metrics.build_plots()  # with the history chosen before
    leader = metrics._time_leader
    assert leader is not None
    leader.getViewBox().setXRange(-30, -24, padding=0)
    assert leader.viewRange()[0] == pytest.approx((-20, -14))
    leader.getViewBox().setXRange(2, 8, padding=0)
    assert leader.viewRange()[0] == pytest.approx((-5.4, 0.6))  # a gap of 3 % of 20 s
    leader.getViewBox().setYRange(5, 8, padding=0)
    assert leader.viewRange()[1] == pytest.approx((5, 8))

    from src.core.stability_run import METRIC_KEYS, POSITION_KEYS, SIZE_KEYS

    series = {
        key: np.array([10.0, 20.0])
        for key in (*METRIC_KEYS, *POSITION_KEYS, *SIZE_KEYS)
    }
    series["t"] = np.array([0.0, 2.0])
    metrics.update_plot(series)
    for plot in (metrics.avg_plot, metrics.max_plot):
        plot.getViewBox().setXRange(-100, 100, padding=0)
        plot.getViewBox().setYRange(-100, 100, padding=0)
        assert plot.viewRange()[0] == pytest.approx((-2, 0.06))
        low, high = plot.viewRange()[1]  # the data range, up to a 10 % margin
        assert 8.4 - 1e-9 <= low <= 9.5 and 20.5 <= high <= 21.6 + 1e-9


def test_profile_navigation_stays_inside_data_and_y_padding(window: "MainWindow"):
    profile = window.profile_panels["profile"].plot
    profile.update_plot([2, 3, 7, 4], [4, 6])
    profile.getViewBox().setXRange(-100, 100, padding=0)
    profile.getViewBox().setYRange(-100, 100, padding=0)
    assert profile.viewRange()[0] == pytest.approx((-2, 1))
    low, high = profile.viewRange()[1]  # the data range, up to a 10 % margin
    assert 1.2 - 1e-9 <= low <= 1.75 and 7.25 <= high <= 7.8 + 1e-9


def test_metrics_history_allows_one_hour(window: "MainWindow"):
    history = window.metrics_controls.metrics_seconds_selector
    history.set_and_trigger(3600)
    assert history.get() == 3600
    metrics = window.roi_metrics_plot_widget
    assert metrics.set_custom_x_range(-3500, -15)
    metrics.build_plots()
    assert present(metrics._time_leader).viewRange()[0] == pytest.approx((-3500, -15))


def test_metrics_axis_controls_apply_to_all_plots(window: "MainWindow"):
    metrics = window.roi_metrics_plot_widget
    window.metrics_controls.metrics_seconds_selector.set_and_trigger(20)
    assert not metrics.set_custom_x_range(-22, -1)
    assert metrics.set_custom_x_range(-18, -3)
    for plot in metrics.tracked_plots:
        assert plot.viewRange()[0] == pytest.approx((-18, -3))
        plot.getViewBox().setYRange(10, 20, padding=0)
    metrics.auto_y()
    assert all(
        plot.getViewBox().autoRangeEnabled()[1] for plot in metrics.tracked_plots
    )
    assert metrics.get_saved_state()["x_range"] == (-18, -3)
    metrics.auto_x()
    assert metrics.get_saved_state()["x_range"] is None
    assert present(metrics._time_leader).getViewBox().autoRangeEnabled()[0]


def test_metrics_x_axes_align_with_different_y_tick_widths(window: "MainWindow"):
    metrics = window.roi_metrics_plot_widget
    window.docks["metrics"].raise_()
    narrow, wide = metrics.int_plot, metrics.max_plot  # in the same column
    run_events_for(0.2)
    assert not narrow.getAxis("left").isVisible()  # values always on the right
    # Reserve extra tick-label space without depending on when offscreen Qt paints.
    wide.getAxis("right").setWidth(120)
    run_events_for(0.2)
    assert narrow.getAxis("right").minimumWidth() < wide.getAxis("right").minimumWidth()
    narrow_view = narrow.getViewBox().sceneBoundingRect()
    wide_view = wide.getViewBox().sceneBoundingRect()
    assert narrow_view.left() == pytest.approx(wide_view.left())
    assert narrow_view.width() == pytest.approx(wide_view.width())
    for plot in (narrow, wide):
        axis = plot.getAxis("right")
        assert axis.geometry().left() == pytest.approx(
            plot.getViewBox().geometry().right()
        )
    assert metrics.set_custom_x_range(-15, -3)
    assert wide.viewRange()[0] == pytest.approx(narrow.viewRange()[0])


def test_metrics_default_layout_has_a_tall_peak_plot_over_two_others(
    window: "MainWindow",
):
    metrics = window.roi_metrics_plot_widget
    window.resize(1150, 980)
    window.docks["metrics"].raise_()
    _wait_for_metrics_layout(metrics)

    controls = window.metrics_controls
    assert (
        controls.metrics_seconds_selector.get()
        == window.settings.metrics_history_s
        == 60
    )
    assert not metrics.show_x_axis.get()
    assert not metrics.background_history.get()
    assert not metrics.track_max_button.isChecked()
    assert metrics.get_saved_state()["max"] == []

    plots = (metrics.max_plot, metrics.int_plot, metrics.avg_plot)
    assert metrics._shown_plots == set(plots)
    docks = [metrics.plot_docks[plot] for plot in plots]
    assert len({dock.x() for dock in docks}) == 1
    assert docks[0].y() < docks[1].y() < docks[2].y()
    total = sum(dock.height() for dock in docks)
    shares = [dock.height() / total for dock in docks]
    assert shares == pytest.approx([0.5, 0.25, 0.25], abs=0.04)


def test_metrics_layout_survives_restarts_with_another_tab_in_front(
    qapp: QApplication, tmp_path: Path
):
    from src.gui.main_window import MainWindow

    heights = []
    for _start in range(3):
        window = MainWindow(open_profile=saved_in(tmp_path / "state"))
        window.resize(960, 770)
        window.show()
        run_events_for(0.3)  # the Metrics tab is in the background
        window.docks["metrics"].raise_()
        metrics = window.roi_metrics_plot_widget
        _wait_for_metrics_layout(metrics)
        run_events_for(0.3)
        plots = (metrics.max_plot, metrics.int_plot, metrics.avg_plot)
        docks = [metrics.plot_docks[plot] for plot in plots]
        assert metrics._shown_plots == set(plots)
        assert docks[0].y() < docks[1].y() < docks[2].y()  # one column, width last
        heights.append([metrics.plot_docks[plot].height() for plot in plots])
        window.docks["full"].raise_()
        run_events_for(0.1)
        window.close()
    for top, *rest in heights:  # the tall top plot of the default layout
        assert top == pytest.approx(heights[0][0], rel=0.05)
        assert top > 1.8 * max(rest)


def test_metrics_arrange_groups_related_plots_in_equal_sizes(window: "MainWindow"):
    metrics = window.roi_metrics_plot_widget
    window.metrics_controls.metric_checkboxes["peak_x"].set_and_trigger(True)
    window.resize(1400, 900)
    window.docks["metrics"].raise_()
    run_events_for(0.2)
    area = metrics.plot_area
    metrics.arrange_plots()
    run_events_for(0.2)
    docks = [d for p, d in metrics.plot_docks.items() if p in metrics._shown_plots]
    assert not any(area.tabifiedDockWidgets(dock) for dock in docks)
    columns = {}
    for dock in docks:
        columns.setdefault(dock.x() // 40, []).append(dock.height())
    for heights in columns.values():
        assert max(heights) - min(heights) <= 12  # equal, up to splitters/rounding
    # the same result every time, related plots below each other
    layout = {dock: dock.geometry() for dock in docks}
    metrics.arrange_plots()
    run_events_for(0.2)
    assert {dock: dock.geometry() for dock in docks} == layout
    power = [metrics.plot_docks[p] for p in metrics.plots[1:]]
    center = [metrics.plot_docks[metrics.position_plots[k]] for k in ("fit_x", "fit_y")]
    for group in (power, center):
        assert len({dock.x() for dock in group}) == 1
    order = metrics.get_saved_state()["order"]
    assert isinstance(order, list)
    metrics.restore_saved_state({**metrics.get_saved_state(), "order": ["x", *order]})
    assert metrics.get_saved_state()["order"] == order


def test_profile_y_range_keeps_still_for_small_changes(qapp: QApplication):
    from src.gui.panels.profile_plot import ProfilePlot

    plot = ProfilePlot()
    plot.resize(400, 300)
    plot.show()

    def y_range(peak: float) -> list[float]:
        profile = peak * np.exp(-(np.linspace(-3, 3, 101) ** 2))
        plot.update_plot(profile, profile)
        plot.grab()
        return plot.getViewBox().viewRange()[1]

    first = y_range(70.0)
    assert first[0] <= 0 and 70 <= first[1] < 100
    assert all(y_range(peak) == first for peak in (68.0, 72.0, 66.0, 71.0))
    assert y_range(120.0)[1] >= 120
    assert 20 <= y_range(20.0)[1] < 40


def test_metrics_max_lines_scale_with_the_exposure(window: "MainWindow"):
    from src.gui.panels.metrics import MaxOnExposure

    metrics = window.roi_metrics_plot_widget
    assert window.metrics_controls.max_on_exposure.get() == MaxOnExposure.SCALE
    metrics.track_max_button.setChecked(True)
    samples: list[dict[str, float]] = []

    def add(power: float, time_ms: float, changes: int, clipped: bool = False) -> None:
        sample = {f"{key}_px": 50.0 for key in metrics.position_plots}
        sample |= {"fit_d_short_px": 50, "fit_d_long_px": 50, "pixels": 1000}
        sample |= {"t": len(samples), "max": power, "mean": power / 2}
        sample |= {"exposure_time": time_ms, "exposure_changes": changes}
        samples.append(sample | {"clipped": clipped})
        metrics.update_plot(
            {key: np.array([s[key] for s in samples], float) for key in samples[0]}
        )

    def line() -> tuple[float | None, str]:
        plot = metrics.max_plot
        label = plot._extremes["max"].line.label
        return plot.extreme_value("max"), label.toPlainText()

    add(80, 10, 0)
    add(60, 10, 0)
    add(20, 5, 1)  # half the exposure: 80 % would be 40 % now
    assert line() == (40, "≈ MAX")
    assert metrics.mean_plot.extreme_value("max") == 20
    assert metrics.avg_plot.extreme_value("max") == 50  # started again
    add(45, 5, 1)
    assert line() == (45, "MAX")  # measured
    add(100, 5, 1, clipped=True)
    add(50, 2.5, 2)
    assert line() == (50, "MAX")  # unknown how high the clipped one was
    add(30, np.nan, 3)
    assert line() == (30, "MAX")


def test_metrics_lines_take_the_samples_between_two_redraws(window: "MainWindow"):
    metrics = window.roi_metrics_plot_widget
    metrics.track_max_button.setChecked(True)
    metrics.track_min_button.setChecked(True)
    powers = np.array([99.0, 50.0, 90.0, 10.0, 40.0, 95.0, 30.0])
    changes = np.array([0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 1.0])

    def lines(count: int) -> tuple[float | None, float | None]:
        keys = ("mean", "pixels", "fit_d_short_px", "fit_d_long_px")
        keys += tuple(f"{key}_px" for key in metrics.position_plots)
        series = {key: np.ones(count) for key in keys}
        series |= {"t": np.arange(float(count)), "max": powers[:count]}
        metrics.update_plot(series | {"exposure_changes": changes[:count]})
        plot = metrics.max_plot
        return plot.extreme_value("max"), plot.extreme_value("min")

    assert lines(2) == (50, 50)  # the lines start with the newest sample
    assert lines(5) == (90, 10)
    assert lines(7) == (30, 10)  # 95 % was measured with another exposure
    metrics.reset_history()
    assert lines(7) == (30, 30)


def test_exposure_change_restarts_the_metrics_max_lines(window: "MainWindow"):
    from src.gui.panels.metrics import MaxOnExposure

    metrics = window.roi_metrics_plot_widget
    metrics.track_max_button.setChecked(True)
    metrics.track_min_button.setChecked(True)
    choice = window.metrics_controls.max_on_exposure
    choice.set_and_trigger(MaxOnExposure.RESET)
    assert window.settings.reset_peak_on_exposure

    def update(peaks: list[float], widths: list[float], changes: list[float]) -> None:
        count = len(peaks)
        keys = ("mean", "pixels", *(f"{key}_px" for key in metrics.position_plots))
        series = {key: np.ones(count) for key in keys}
        series |= {"t": np.arange(float(count)), "max": np.array(peaks)}
        series |= {f"fit_d_{side}_px": np.array(widths) for side in ("short", "long")}
        metrics.update_plot(series | {"exposure_changes": np.array(changes)})

    def maxima() -> tuple[float | None, float | None]:
        return (
            metrics.max_plot.extreme_value("max"),
            metrics.avg_plot.extreme_value("max"),
        )

    update([80], [50], [3])
    update([80, 60], [50, 40], [3, 3])
    assert maxima() == (80, 50)
    # no fit at the new exposure yet: the old width does not count
    update([80, 60, 20], [50, 40, np.nan], [3, 3, 4])
    assert maxima() == (20, None)
    assert metrics.max_plot.extreme_value("min") == 20
    update([80, 60, 20, 30], [50, 40, np.nan, 45], [3, 3, 4, 4])
    assert maxima() == (30, 45)
    marks = metrics.max_plot.exposure_marks
    assert list(marks.xvals) == [-1.5]  # between the samples; the newest is at 0
    choice.set_and_trigger(MaxOnExposure.KEEP)
    update([80, 60, 20, 30, 10], [50, 40, np.nan, 45, 41], [3, 3, 4, 4, 5])
    assert maxima() == (30, 45)
    assert list(marks.xvals) == [-2.5, -0.5]
    metrics.reset_history()
    assert len(marks.xvals) == 0


def test_new_roi_size_restarts_only_the_mean_and_sum_max_lines(window: "MainWindow"):
    metrics = window.roi_metrics_plot_widget
    metrics.track_max_button.setChecked(True)
    t = np.array([0.0, 0.1, 5.0, 10.0, 10.1, 10.2, 15.0])
    # the remembered ROI of a new camera, and one drag in two steps
    pixels = np.array([500.0, 1000.0, 1000.0, 1000.0, 2000.0, 4000.0, 4000.0])
    values = np.array([90.0, 80.0, 70.0, 60.0, 50.0, 40.0, 30.0])
    keys = ("mean", "max", "fit_d_short_px", "fit_d_long_px")
    keys += tuple(f"{key}_px" for key in metrics.position_plots)
    for count in range(1, len(t) + 1):
        series = {key: values[:count] for key in keys}
        metrics.update_plot(series | {"t": t[:count], "pixels": pixels[:count]})
    assert metrics.mean_plot.extreme_value("max") == 40
    assert metrics.int_plot.extreme_value("max") == pytest.approx(160)
    assert metrics.max_plot.extreme_value("max") == 90
    assert list(metrics.mean_plot.region_marks.xvals) == pytest.approx([-4.85])
    assert len(metrics.max_plot.region_marks.xvals) == 0
    assert len(metrics.mean_plot.exposure_marks.xvals) == 0


@pytest.mark.parametrize("subtracted", [True, False])
def test_sum_max_line_at_a_smaller_roi(window: "MainWindow", subtracted: bool):
    metrics = window.roi_metrics_plot_widget
    metrics.track_max_button.setChecked(True)
    metrics.set_processing(subtracted, "")
    t = np.array([0.0, 5.0, 10.0])
    pixels = np.array([4000.0, 4000.0, 1000.0])
    keys = ("max", "fit_d_short_px", "fit_d_long_px")
    keys += tuple(f"{key}_px" for key in metrics.position_plots)
    series = {key: np.ones(3) for key in keys}
    series |= {"t": t, "pixels": pixels, "mean": np.array([20.0, 25.0, 90.0])}
    for count in range(1, len(t) + 1):
        metrics.update_plot({key: data[:count] for key, data in series.items()})
    assert metrics.mean_plot.extreme_value("max") == 90
    expected = 100 if subtracted else 90  # the beam's power, or mostly background
    assert metrics.int_plot.extreme_value("max") == pytest.approx(expected)
    assert len(metrics.int_plot.region_marks.xvals) == 1  # marked in any case


def test_metrics_lines_are_remembered(window: "MainWindow"):
    from src.gui.panels.metrics import MetricsTimePlots

    def update(metrics: MetricsTimePlots, peak: float) -> None:
        series = {"t": np.arange(3.0), "pixels": np.ones(3), "max": np.full(3, peak)}
        keys = ("mean", "fit_d_short_px", "fit_d_long_px")
        positions = (f"{key}_px" for key in metrics.position_plots)
        series |= {key: np.full(3, peak) for key in (*keys, *positions)}
        metrics.update_plot(series, pixel_size_um=2.0)

    first = window.roi_metrics_plot_widget
    first.pin_button.setChecked(True)
    first.track_max_button.setChecked(True)
    update(first, 40.0)
    assert first.max_plot.pin_value == 40
    second = MetricsTimePlots()
    second.restore_saved_state(first.get_saved_state())
    assert second.pin_button.isChecked() and second.track_max_button.isChecked()
    assert not second.track_min_button.isChecked()
    second.reset_history()  # the camera connects
    pins = second.get_saved_state()["pins"]
    assert isinstance(pins, dict) and pins["max"] == 40  # also without any values
    update(second, 60.0)
    assert second.max_plot.pin_value == 40
    second.reset_history()  # another camera: pinned to its own values
    update(second, 60.0)
    assert second.max_plot.pin_value == 60


def test_metrics_lines_of_one_plot(window: "MainWindow"):
    metrics = window.roi_metrics_plot_widget
    peak, mean = metrics.max_plot, metrics.mean_plot
    for plot in metrics.tracked_plots:
        plot.update_plot(np.arange(3.0), np.array([5.0, 9.0, 7.0]))

    def entries() -> dict[str, QAction]:
        menu = peak.getViewBox().getMenu(None)
        menu.aboutToShow.emit()
        return {action.text(): action for action in menu.actions()}

    assert not entries()["Reset max"].isEnabled()
    entries()["Max line"].trigger()
    entries()["Pin line"].trigger()
    assert peak.tracks_extreme("max") and not mean.tracks_extreme("max")
    assert peak.pin_value == 7 and mean.pin_value is None
    assert metrics.track_max_button.isChecked() and metrics.pin_button.isChecked()
    assert not metrics.track_min_button.isChecked()
    peak.update_plot(np.arange(2.0), np.array([8.0, 6.0]))
    assert peak._extremes["max"].value == 7
    entries()["Reset max"].trigger()
    entries()["Pin to current value"].trigger()
    assert peak._extremes["max"].value == 6 and peak.pin_value == 6
    state = metrics.get_saved_state()
    assert state["max"] == ["max"] and state["pin"] == ["max"] and state["min"] == []

    # the button for every plot: off while any plot has the line, then on for all
    metrics.track_max_button.click()
    assert not any(plot.tracks_extreme("max") for plot in metrics.tracked_plots)
    metrics.track_max_button.click()
    assert all(plot.tracks_extreme("max") for plot in metrics.tracked_plots)
    metrics.restore_saved_state(state)
    assert peak.tracks_extreme("max") and not mean.tracks_extreme("max")


def test_metrics_titles_tell_the_background_subtraction(window: "MainWindow"):
    metrics = window.roi_metrics_plot_widget
    dock = metrics.plot_docks[metrics.max_plot]
    title_bar = present(dock.titleBarWidget())
    assert dock.windowTitle() == "Peak power [%]"
    assert "without background subtraction" in title_bar.toolTip()
    assert not dock.toolTip() and not metrics.max_plot.toolTip()  # not over the plot
    metrics.set_processing(True, "Analyzed region: the full image.")
    assert dock.windowTitle() == "Peak power [%] (sub BG)"
    metrics.set_processing(True, "Analyzed region: the ROI.", part_of_image=True)
    assert dock.windowTitle() == "Peak power [%] (ROI, sub BG)"
    assert present(dock.titleBarWidget()).sizeHint().width() == 0  # cut, not widened
    metrics.set_processing(True, "Analyzed region: the full image.")
    assert "after background subtraction" in title_bar.toolTip()
    assert "Analyzed region" in title_bar.toolTip()


def test_metrics_leave_a_gap_right_of_the_newest_value(window: "MainWindow"):
    metrics = window.roi_metrics_plot_widget
    metrics.set_history_window(100)
    metrics.auto_x()
    metrics._apply_x_range()
    low, high = metrics.max_plot.viewRange()[0]
    assert low == pytest.approx(-100) and high == pytest.approx(3)


def test_metrics_x_axis_hides_text_and_keeps_ticks_by_default(window: "MainWindow"):
    window.docks["metrics"].raise_()
    run_events_for(0.1)
    metrics = window.roi_metrics_plot_widget
    axis = metrics.max_plot.getAxis("bottom")
    compact_height = axis.height()
    original_tick_length = axis.style["tickLength"]
    assert axis.isVisible() and not axis.label.isVisible()
    assert not axis.style["showValues"] and original_tick_length != 0
    metrics.show_x_axis.set_and_trigger(True)
    run_events_for(0.1)
    assert axis.label.isVisible() and axis.style["showValues"]
    assert axis.height() > compact_height
    assert axis.style["tickLength"] == original_tick_length


def test_metrics_background_history_continues_while_hidden_and_minimized(
    window: "MainWindow",
):
    window.advanced_controls.simulated_beam_checkbox.set_and_trigger(True)
    window.docks["full"].raise_()
    run_events_for(0.3)
    assert (
        "metrics" not in window.state.visible_docks
        and not window.settings.metrics_enabled
    )
    record = window.roi_metrics_plot_widget.background_history
    assert not record.get()
    assert present(record.label).text() == "Record while not shown"
    record.set_and_trigger(True)
    window.settings.window_minimized = True
    deadline = time.monotonic() + 5
    series = None
    while time.monotonic() < deadline:
        run_events_for(0.1)
        series = window.shared.metrics_series.get()
        if series is not None and len(series["t"]) >= 3:
            break
    assert series is not None and len(series["t"]) >= 3
    assert not window.settings.capture_active
    window.settings.window_minimized = False
    first_sample = series["t"][0]
    window.docks["metrics"].raise_()
    run_events_for(0.3)
    retained = present(window.shared.metrics_series.get())["t"]
    assert retained[0] == first_sample and len(retained) >= len(series["t"])
    window.docks["full"].raise_()
    record.set_and_trigger(False)
    assert not window.settings.metrics_enabled
    run_events_for(0.3)
    paused_at = present(window.shared.metrics_series.get())["t"][-1]
    window.docks["metrics"].raise_()
    deadline = time.monotonic() + 5
    resumed = None
    while time.monotonic() < deadline:
        run_events_for(0.1)
        resumed = window.shared.metrics_series.get()
        if resumed is not None and resumed["t"][-1] > paused_at:
            break
    assert resumed is not None and resumed["t"][-1] > paused_at
    assert resumed["t"][0] == first_sample
    assert np.isnan(resumed["max"]).any()


def test_metrics_defers_painting_until_dock_resize_settles(window: "MainWindow"):
    window.docks["metrics"].raise_()
    metrics = window.roi_metrics_plot_widget
    first, second = metrics.max_plot, metrics.avg_plot

    _wait_for_metrics_layout(metrics)
    assert first.viewport().updatesEnabled()
    area = metrics.plot_area
    area.resizeDocks(
        [metrics.plot_docks[first], metrics.plot_docks[second]],
        [200, 700],
        Qt.Orientation.Vertical,
    )
    run_events_for(0.02)
    assert metrics.is_resizing()
    assert not first.viewport().updatesEnabled()
    assert not second.viewport().updatesEnabled()
    _wait_for_metrics_layout(metrics)
    assert first.viewport().updatesEnabled()
    assert second.viewport().updatesEnabled()


def test_metrics_double_click_opens_native_menu_on_plot_and_axes(window: "MainWindow"):
    window.docks["metrics"].raise_()
    run_events_for(0.1)
    metrics = window.roi_metrics_plot_widget
    for plot in (metrics.max_plot, metrics.position_plots["peak_x"]):
        view = plot.getViewBox()
        menu = view.getMenu(None)
        plot.getViewBox().setYRange(5, 8, padding=0)
        for item in (view, plot.getAxis("left"), plot.getAxis("bottom")):
            point = plot.mapFromScene(item.sceneBoundingRect().center())
            QTest.mouseDClick(plot.viewport(), Qt.MouseButton.LeftButton, pos=point)
            QTest.mouseRelease(plot.viewport(), Qt.MouseButton.LeftButton, pos=point)
            run_events_for(0.05)
            assert menu.isVisible()
            assert "Y axis" in [action.text() for action in menu.actions()]
            assert plot.viewRange()[1] == pytest.approx((5, 8))
            menu.close()


def test_metrics_wheel_does_not_zoom_plot_or_axes(window: "MainWindow"):
    window.docks["metrics"].raise_()
    window.roi_metrics_plot_widget.show_x_axis.set_and_trigger(True)
    run_events_for(0.1)
    plot = window.roi_metrics_plot_widget.max_plot
    plot.getViewBox().setXRange(-18, -8, padding=0)
    plot.getViewBox().setYRange(5, 8, padding=0)
    for item in (plot.getViewBox(), plot.getAxis("left"), plot.getAxis("bottom")):
        point = plot.mapFromScene(item.sceneBoundingRect().center())
        for delta in (QPoint(0, 120), QPoint(120, 0)):
            wheel = QWheelEvent(
                QPointF(point),
                QPointF(plot.viewport().mapToGlobal(point)),
                QPoint(),
                delta,
                Qt.MouseButton.NoButton,
                Qt.KeyboardModifier.NoModifier,
                Qt.ScrollPhase.NoScrollPhase,
                False,
            )
            QApplication.sendEvent(plot.viewport(), wheel)
            x_range, y_range = plot.viewRange()
            assert x_range == pytest.approx((-18, -8))
            assert y_range == pytest.approx((5, 8))


@pytest.mark.parametrize("key", ["profile", "profile_max", "metrics", "stability"])
def test_plot_popup_uses_live_sidebar_controls(
    window: "MainWindow", key: str, monkeypatch: pytest.MonkeyPatch
):
    from PySide6.QtWidgets import QInputDialog

    monkeypatch.setattr(QInputDialog, "getInt", returns((23, True)))
    window.docks[key].raise_()
    run_events_for(0.1)
    if key in window.profile_panels:
        plot = window.profile_panels[key].plot
        expected = "Show fit in profile"
    elif key == "metrics":
        plot = window.roi_metrics_plot_widget.max_plot
        expected = "Show plots"
    else:
        plot = window.stability_panel.plots["max"]
        expected = "Duration [min]…"
    viewport = plot.viewport()
    point = viewport.rect().center()
    native = plot.getViewBox().getMenu(None)
    for button in (Qt.MouseButton.RightButton, Qt.MouseButton.LeftButton):
        if button == Qt.MouseButton.LeftButton:
            QTest.mouseDClick(viewport, button, pos=point)
            QTest.mouseRelease(viewport, button, pos=point)
        else:
            QTest.mouseClick(viewport, button, pos=point)
        assert native.isVisible()
        settings = next(
            action.menu()
            for action in native.actions()
            if action.text() == "Plot settings"
        )
        settings.popup(native.pos())
        actions = {action.text(): action for action in settings.actions()}
        assert expected in actions
        assert {"Fit", "Analyzed region", "Record while not shown"}.isdisjoint(actions)
        assert "Plot Options" not in [action.text() for action in native.actions()]
        if key == "metrics":
            original = window.settings.analysis_average_frames
            actions["Metrics average frames…"].trigger()
            assert window.settings.metrics_average_frames == 23
            assert window.settings.analysis_average_frames == original
        elif key in window.profile_panels:
            assert "Max redraw FPS (0 = unlimited)…" in actions
            actions["Average profile frames…"].trigger()
            assert window.profile_panels[key].average_frames.get() == 23
        settings.close()
        native.close()


def test_metrics_line_colors_follow_theme_and_keep_axes_distinct(window: "MainWindow"):
    metrics = window.roi_metrics_plot_widget
    original = QApplication.palette()
    try:
        colors_by_theme = []
        for background in ("#ffffff", "#181818"):
            palette = QPalette(original)
            palette.setColor(QPalette.ColorRole.Base, QColor(background))
            QApplication.setPalette(palette)
            plots = (
                *metrics.plots,
                *metrics.position_plots.values(),
                *metrics.size_plots.values(),
            )
            for plot in plots:
                plot.apply_theme()
            colors = [_pen(plot.curve).color().name() for plot in plots]
            assert len(set(colors)) == len(plots)
            colors_by_theme.append(colors)
            assert metrics.max_plot._extremes["max"].line.pen.widthF() == 2
        assert all(light != dark for light, dark in zip(*colors_by_theme))
    finally:
        QApplication.setPalette(original)


def test_steady_metric_y_range_and_symmetric_plot_columns():
    from src.core.utils import flip_y
    from src.gui.panels.live_plot import _steady_range
    from src.gui.panels.metric_layout import plot_columns

    assert _steady_range((0, 10), (2, 8)) == (0, 10)  # small change: kept
    assert _steady_range((0, 100), (2, 8)) == pytest.approx((1.4, 8.6))
    assert _steady_range((3, 10), (2, 8)) == pytest.approx((1.4, 8.6))
    assert plot_columns(3, 2.0) == 1  # three stacked, not two plus one
    assert plot_columns(4, 2.0) == 2
    assert flip_y(0, 10) == 9 and flip_y(None, 10) is None


def test_peak_coordinate_plots_track_extremes_and_pin_first_value(window: "MainWindow"):
    from src.core.stability_run import METRIC_KEYS, POSITION_KEYS, SIZE_KEYS

    metrics = window.roi_metrics_plot_widget
    metrics.track_min_button.setChecked(True)
    metrics.track_max_button.setChecked(True)
    metrics.pin_button.setChecked(True)
    keys = (*METRIC_KEYS, *POSITION_KEYS, *SIZE_KEYS)
    series = {key: np.array([0.0]) for key in keys}
    series["peak_x_px"], series["peak_y_px"] = np.array([70.0]), np.array([30.0])
    metrics.update_plot(series, pixel_size_um=2.0)

    series = {key: np.array([0.0, 1.0, 2.0]) for key in keys}
    series["peak_x_px"] = np.array([70.0, np.nan, 82.0])
    series["peak_y_px"] = np.array([30.0, np.nan, 22.0])
    series["max"] = np.array([75.0, np.nan, 82.0])
    series["d4s_average_px"] = np.array([10.0, np.nan, 12.0])
    window.metrics_controls.metric_checkboxes["d4s_average"].set_and_trigger(True)
    metrics.update_plot(series, pixel_size_um=2.0)
    for plot, expected in (
        (metrics.max_plot, [75, np.nan, 82]),
        (metrics.size_plots["d4s_average"], [20, np.nan, 24]),
    ):
        np.testing.assert_allclose(present(plot.curve.getData()[1]), expected)
        assert plot.curve.opts["connect"] == "finite"

    # positions in µm with the pixel size
    for key, pin, low, high in (("peak_x", 140, 140, 164), ("peak_y", 60, 44, 60)):
        plot = metrics.position_plots[key]
        assert plot.has_pin() and plot._pin.value() == pin
        assert plot._extremes["min"].line.value() == low
        assert plot._extremes["max"].line.value() == high
        assert np.isnan(present(plot.curve.getData()[1])[1])

    metrics.reset_history()
    for plot in metrics.position_plots.values():
        assert not plot.has_pin()
        assert all(extreme.line.scene() is None for extreme in plot._extremes.values())


def test_metrics_width_in_px_reset_and_markers_in_y_range(window: "MainWindow"):
    from src.core.stability_run import METRIC_KEYS, POSITION_KEYS, SIZE_KEYS

    metrics = window.roi_metrics_plot_widget
    keys = (*METRIC_KEYS, *POSITION_KEYS, *SIZE_KEYS)
    series = {key: np.array([0.0, 1.0]) for key in keys}
    series["width_um"] = np.full(2, np.nan)  # no pixel size
    series["fit_d_short_px"] = np.array([10.0, 12.0])
    series["fit_d_long_px"] = np.array([20.0, 22.0])
    series["max"] = np.array([50.0, 60.0])
    series["mean"] = np.array([25.0, 45.0])
    series["pixels"] = np.array([10_000.0, 20_000.0])
    metrics.update_plot(series)
    np.testing.assert_allclose(present(metrics.avg_plot.curve.getData()[1]), [15, 17])
    np.testing.assert_allclose(present(metrics.int_plot.curve.getData()[1]), [250, 900])
    sum_dock = metrics.plot_docks[metrics.int_plot]
    assert (
        sum_dock.windowTitle() == "ROI sum [k%]"
        and "1,000 percentage points" in present(sum_dock.titleBarWidget()).toolTip()
    )
    assert metrics.plot_docks[metrics.avg_plot].windowTitle() == "Avg width [px]"

    metrics.track_max_button.setChecked(True)
    metrics.update_plot(series)
    series["max"] = np.array([50.0, 20.0])  # the max line stays at 60
    metrics.max_plot.enableAutoRange(axis="y")
    metrics.update_plot(series)
    marker_y = present(metrics.max_plot._marker_bounds.getData()[1])
    assert 60.0 in marker_y
    metrics.max_plot.fix_y_to_data()
    low, high = metrics.max_plot.viewRange()[1]
    assert low < 20 and high > 60
    assert not metrics.max_plot.getViewBox().autoRangeEnabled()[1]

    metrics.reset_plot(metrics.max_plot)  # only data after the reset
    assert metrics.max_plot._y.size == 0
    series = {key: np.array([0.0, 1.0, 2.0]) for key in keys}
    metrics.update_plot(series)
    assert metrics.max_plot._y.size == 1
    assert metrics.mean_plot._y.size == 3
    metrics.reset_all()
    metrics.update_plot(series)
    assert metrics.mean_plot._y.size == 0


def test_metrics_average_line_is_centered(window: "MainWindow"):
    window.threads[0].pause()  # the values come from this test
    run_events_for(0.3)
    metrics = window.roi_metrics_plot_widget
    t = np.arange(81) / 8
    plot = metrics.max_plot

    def line(y: np.ndarray, breaks: np.ndarray | None = None) -> np.ndarray:
        plot.update_plot(t - t[-1], y, breaks=breaks)
        return present(plot.average_curve.getData()[1])

    assert plot.average_window == config.METRICS_AVERAGE_LINE_S > 0  # on by default
    window.metrics_controls.average_line_selector.set_and_trigger(2)
    ramp = line(1000 + t)
    np.testing.assert_allclose(ramp[8:-8], 1000 + t[8:-8])  # no delay
    assert ramp[-1] == pytest.approx(1010 - 0.5)  # only the earlier half
    assert ramp[0] == pytest.approx(1000.5)
    # a step after an exposure change stays sharp; missing values don't count
    step = np.where(t < 5, 20.0, 80.0)
    step[10:14] = np.nan
    np.testing.assert_allclose(
        line(step, breaks=np.array([40])), np.where(t < 5, 20.0, 80.0)
    )
    # an axis turning past 90° is not averaged to 0°
    plot = metrics.angle_plots["fit_angle"]
    angles = line(np.where(np.arange(t.size) % 2, 89.0, -89.0))
    assert (np.abs(angles) > 88.9).all()

    plot = metrics.max_plot
    window.metrics_controls.average_line_checkbox.set_and_trigger(False)
    assert plot.average_curve.getData()[0] is None
    window.metrics_controls.average_line_selector.set_and_trigger(0.1)
    assert plot.average_window == 0
    window.metrics_controls.average_line_checkbox.set_and_trigger(True)
    np.testing.assert_allclose(line(step), step)  # shorter than one sample


@pytest.mark.parametrize("preserve_gaps", [True, False])
def test_long_time_plots_draw_what_the_screen_can_show(
    qapp: QApplication, preserve_gaps: bool
):
    from src.gui.panels.time_plots import MetricTimePlot

    count = 50_000
    t = np.arange(count) / 10.0
    y = np.sin(t / 300)
    y[12_345], y[30_001] = 9.0, -7.0  # single-sample spikes
    y[20_000:22_000] = np.nan
    y[100::50] = np.nan  # scattered missing fits leave no visible gap
    y[-1] = 0.5
    plot = MetricTimePlot("", "#808080", preserve_gaps=preserve_gaps)
    plot.resize(500, 200)
    plot.show()
    run_events_for(0.05)
    normal_width = _pen(plot.curve).widthF()
    plot.update_plot(t, y)
    run_events_for(0.05)
    drawn_t, drawn_y = (present(values) for values in plot.curve.getData())
    assert len(drawn_t) < 3000
    assert _pen(plot.curve).widthF() == 1
    plot.apply_theme()
    assert _pen(plot.curve).widthF() == 1
    assert np.nanmax(drawn_y) == 9.0 and np.nanmin(drawn_y) == -7.0
    assert (drawn_t[0], drawn_t[-1], drawn_y[-1]) == (t[0], t[-1], 0.5)
    gaps = drawn_t[np.isnan(drawn_y)]
    if preserve_gaps:
        assert gaps.size and gaps.min() >= 1990 and gaps.max() <= 2200
    else:
        assert not gaps.size
    assert plot.get_current_value() == 0.5 and plot._y.size == count

    # zooming in draws every sample there, without a new sample arriving
    plot.getViewBox().setXRange(1230.0, 1240.0, padding=0)
    run_events_for(0.1)
    drawn_t, drawn_y = (present(values) for values in plot.curve.getData())
    shown = (t >= 1230) & (t <= 1240) & (preserve_gaps | np.isfinite(y))
    assert _pen(plot.curve).widthF() == normal_width > 1
    inside = (drawn_t >= 1230) & (drawn_t <= 1240)
    np.testing.assert_array_equal(drawn_t[inside], t[shown])
    np.testing.assert_array_equal(drawn_y[inside], y[shown])
    plot.close()


def test_metrics_time_axis_stays_put_while_samples_arrive(window: "MainWindow"):
    from src.core.stability_run import METRIC_KEYS, POSITION_KEYS, SIZE_KEYS

    metrics = window.roi_metrics_plot_widget
    t = np.cumsum(np.random.default_rng(0).uniform(0.03, 0.04, 3000))
    ranges: list[tuple[object, ...]] = []

    def update(count: int) -> None:
        series = {key: t[:count] for key in (*METRIC_KEYS, *POSITION_KEYS, *SIZE_KEYS)}
        metrics.update_plot(series, seconds_back=60)

    update(2500)
    run_events_for(0.1)
    metrics.max_plot.getViewBox().sigXRangeChanged.connect(records(ranges))
    for count in range(2501, 2551):
        update(count)
    run_events_for(0.1)
    assert not ranges  # each change paints every plot once more
    update(500)  # a much shorter history is still followed
    assert metrics._data_x_min == pytest.approx(t[0] - t[499])


@pytest.mark.parametrize("tab", ["metrics", "stability"])
def test_window_responds_with_a_full_history(window: "MainWindow", tab: str):
    """Long sessions must not slow the window down (it froze for seconds once)."""
    count = config.METRICS_HISTORY_POINTS
    window.advanced_controls.simulated_beam_checkbox.set_and_trigger(True)
    window.metrics_controls.metrics_seconds_selector.set_and_trigger(1200)
    window.docks[tab].raise_()
    run_events_for(1)
    rng = np.random.default_rng(0)
    if tab == "metrics":
        loop = window.metrics_loop
        history = loop._history
        values = rng.random((len(history._keys), 2 * count))
        values[history._keys.index("t")] = np.arange(-2 * count, 0) / 30
        history._values, history._end = values, count
        history._values[history._keys.index("t"), :count] = np.arange(-count, 0) / 30
    else:
        panel = window.stability_panel
        panel.run.start(0)
        panel.run.start_time -= 4 * count / 30
        for i, value in enumerate(rng.random(4 * count)):
            sample = dict.fromkeys(("max", "fit_x_px", "fit_y_px", "fit_d_px"), value)
            panel.run.add(panel.run.start_time + i / 30, sample)
        panel._refresh_timer.start()
    run_events_for(0.5)
    ticks: list[float] = []
    timer = QTimer(interval=10)
    timer.timeout.connect(lambda: ticks.append(time.perf_counter()))
    timer.start()
    run_events_for(3)
    timer.stop()
    if tab == "metrics":
        assert len(present(window.shared.metrics_series.get())["t"]) == count
        plot = window.roi_metrics_plot_widget.max_plot
        assert plot._y.size > 0.9 * count
        assert len(present(plot.curve.getData()[0])) < 0.2 * count
    else:
        window.stability_panel.run.stop()
        window.stability_panel._refresh_timer.stop()
    # normally well below 0.1 s; drawing every sample took about a second
    assert len(ticks) > 1 and max(np.diff(ticks)) < 0.5


def test_fit_error_has_its_own_metric_plot(window: "MainWindow"):
    from src.core.stability_run import METRIC_KEYS, POSITION_KEYS, SIZE_KEYS

    metrics = window.roi_metrics_plot_widget
    series = {key: np.arange(4.0) for key in (*METRIC_KEYS, *POSITION_KEYS, *SIZE_KEYS)}
    series["fit_error_percent"] = np.array([1.0, 5.0, 10.0, 15.0])
    fit_error = window.metrics_controls.metric_checkboxes["fit_error"]
    fit_error.set_and_trigger(False)  # fit plots alone don't show it
    assert window.metrics_controls.metric_checkboxes["width"].get()
    assert metrics.plot_docks[metrics.fit_error_plot].isHidden()
    fit_error.set_and_trigger(True)
    assert not metrics.plot_docks[metrics.fit_error_plot].isHidden()
    metrics.update_plot(series)
    assert metrics.fit_error_plot.get_current_value() == 15.0
    brushes = metrics.fit_error_plot.samples.scatter.data["brush"]
    assert [brush.color().name() for brush in brushes] == [
        "#ffffff",
        *config.FIT_ERROR_COLORS[1:],
    ]
    window.fit_controls.fit_error_fields[0].set_and_trigger(8)
    assert (
        metrics.fit_error_plot.samples.scatter.data["brush"][1].color().name()
        == "#ffffff"
    )
    fit_error.set_and_trigger(False)
    assert metrics.plot_docks[metrics.fit_error_plot].isHidden()


def test_metric_docks_can_move_resize_and_restore(window: "MainWindow"):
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
    state = metrics.get_saved_state()
    area.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, mean)
    metrics.restore_saved_state(state)
    assert area.dockWidgetArea(mean) == Qt.DockWidgetArea.TopDockWidgetArea
    assert not area.tabifiedDockWidgets(avg)  # plots never stack as tabs


def test_profile_plots_ignore_wheel_and_touchpad_zoom(window: "MainWindow"):
    window.docks["profile"].raise_()
    run_events_for(0.1)
    plot = window.profile_panels["profile"].plot
    plot.update_plot(np.arange(50.0), np.arange(50.0))
    plot.getViewBox().setXRange(0, 50, padding=0)
    viewport = plot.viewport()
    center = QPointF(viewport.rect().center())

    def wheel(
        pixels: QPoint,
        angle: QPoint,
        modifiers: Qt.KeyboardModifier = Qt.KeyboardModifier.NoModifier,
    ) -> QWheelEvent:
        event = QWheelEvent(
            center, QPointF(viewport.mapToGlobal(center.toPoint())),
            pixels, angle, Qt.MouseButton.NoButton, modifiers,
            Qt.ScrollPhase.NoScrollPhase, False,
        )  # fmt: skip
        QApplication.sendEvent(viewport, event)
        return plot.getViewBox().viewRange()[0]

    start = plot.getViewBox().viewRange()[0]
    assert wheel(QPoint(0, 30), QPoint(0, 30)) == start  # two-finger scroll
    pinch = wheel(QPoint(), QPoint(0, 40), Qt.KeyboardModifier.ControlModifier)
    assert pinch == start
    assert wheel(QPoint(), QPoint(0, 120)) == start  # a 120-unit notch (also touchpads)


def test_profile_keeps_a_manual_y_range_when_the_signal_changes(window: "MainWindow"):
    plot = window.profile_panels["profile"].plot
    view_box = plot.getViewBox()
    plot.update_plot(np.linspace(0, 50, 40), np.linspace(0, 50, 40))
    y_fields = view_box.menu.ctrl[1]
    y_fields.minText.setText("0")
    y_fields.maxText.setText("200")
    y_fields.maxText.editingFinished.emit()  # typed into Y axis → Manual
    for peak in (50, 30, 80):
        plot.update_plot(np.linspace(0, peak, 40), np.linspace(0, peak, 40))
        assert view_box.viewRange()[1] == pytest.approx([0, 200])
    view_box.enableAutoRange(axis="y")
    plot.update_plot(np.linspace(0, 50, 40), np.linspace(0, 50, 40))
    # e.g. a right drag or Y axis → Manual
    plot.getViewBox().setYRange(10, 30, padding=0)
    for peak in (50, 20, 45):
        plot.update_plot(np.linspace(0, peak, 40), np.linspace(0, peak, 40))
        assert view_box.viewRange()[1] == pytest.approx([10, 30])


def test_metrics_scroll_and_tab_title_fit_a_short_window(window: "MainWindow"):
    metrics = window.roi_metrics_plot_widget
    window.resize(1920, 700)
    window.docks["metrics"].raise_()
    run_events_for(0.1)  # arranged for the plots shown at the start
    for control in window.metrics_controls.metric_checkboxes.values():
        control.set_and_trigger(True)
    run_events_for(0.1)
    assert window.height() == 700
    assert window.docks["metrics"].titleBarWidget().height() == 0
    assert metrics.plot_scroll.verticalScrollBar().maximum() > 0


def test_view_and_metrics_lines_are_remembered_per_camera(window: "MainWindow"):
    from cameras import Camera

    window.threads[0].pause()  # the frames come from this test
    run_events_for(0.3)
    window.display_controls.roi_mode_radio.set_and_trigger(RoiMode.ZOOMED)
    view, metrics = window.image_view, window.roi_metrics_plot_widget

    def connect(serial: str, rows: int, columns: int) -> None:
        camera = Camera()
        camera.serial_number = serial
        window.camera_manager.on_source_changed(None)
        window.shared.display_frame.set(None)
        window.shared.display_rgb.set(np.zeros((300, 400, 3), np.uint8))
        run_events_for(0.1)
        window.camera_manager.on_source_changed(camera)
        window.shared.display_frame.set(np.zeros((rows, columns), np.float32))
        window.shared.display_rgb.set(np.zeros((rows, columns, 3), np.uint8))
        window.state.last_status = Status(max_percent=50)
        run_events_for(0.2)
        for plot in metrics.tracked_plots:
            plot.update_plot(np.arange(2.0), np.array([20.0, 20.0]))
        metrics._lines.on_new_values("px", list(metrics.tracked_plots))

    def state() -> tuple[object, ...]:
        zoom = view.visible_image_rect()
        return (
            view.get_roi_rect(),
            view.x_marker.center_in_image().toTuple(),
            view.circle_marker.center_in_image().toTuple(),
            view.circle_marker.user_diameter,
            [round(v) for v in (zoom.x(), zoom.y(), zoom.width(), zoom.height())],
        )

    connect("A", 1000, 1200)
    view.set_roi_rect((700, 600, 200, 100))
    view.x_marker.set_center(900, 800, user_positioned=True)
    view.circle_marker.set_center(300, 850, user_positioned=True)
    view.circle_marker.set_diameter(150)
    view.zoom_by(4)
    view.centerOn(800, 700)
    metrics.set_line(metrics.max_plot, "max")
    metrics.set_line(metrics.max_plot, "pin")
    metrics.max_plot.include_in_extreme("max", 77.0)
    metrics.max_plot.set_pin_value(33.0)
    first = state()

    connect("B", 500, 600)
    metrics.set_line(metrics.max_plot, "max", False)
    metrics.set_line(metrics.max_plot, "pin", False)
    view.reset_zoom()
    view.circle_marker.set_center(100, 100, user_positioned=True)
    view.circle_marker.set_diameter(50)
    second = state()

    for _ in range(2):  # also nothing drifts
        connect("A", 1000, 1200)
        assert state() == first
        assert metrics.max_plot.extreme_value("max") == 77
        assert metrics.max_plot.pin_value == 33
        connect("B", 500, 600)
        assert state() == second
        assert not metrics.max_plot.tracks_extreme("max")
        assert metrics.max_plot.pin_value is None


def test_long_term_run_is_saved_without_blocking_the_window(
    window: "MainWindow", tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    from threading import Event

    monkeypatch.setattr(config, "CAPTURES_DIR", tmp_path)
    written = Event()

    def slow_path(
        base: Path, ending: str, _overwrite: bool, _also: tuple[str, ...]
    ) -> Path:
        written.wait(10)
        return base.with_name(base.name + ending)

    monkeypatch.setattr("src.gui.panels.stability.unique_path", slow_path)
    panel = window.stability_panel
    panel.toggle()
    panel.run.add(panel.run.start_time, {"max": 10.0})
    panel.toggle()  # returns while the file is still being written
    assert not list(tmp_path.rglob("long_term_*.csv"))
    written.set()
    panel.wait_until_saved()
    assert len(list(tmp_path.rglob("long_term_*.csv"))) == 1


def test_long_term_run_keeps_only_its_quantities_and_tells_its_memory(
    window: "MainWindow",
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
):
    monkeypatch.setattr(config, "CAPTURES_DIR", tmp_path)
    panel = window.stability_panel
    with caplog.at_level("INFO", logger="src.gui.panels.stability"):
        for minutes, shown in ((1.0, False), (7 * 24 * 60.0, True)):
            caplog.clear()
            panel.set_quantities(("max", "mean"))  # a finished run resets them
            panel.duration_selector.set(minutes)
            panel.toggle()
            assert ("of memory" in caplog.text) is shown
            panel.run.add(panel.run.start_time, {"max": 10.0, "mean": 5.0, "fps": 9.0})
            assert set(panel.run._samples.series()) == {"t", "max", "mean"}
            panel.toggle()
            panel.wait_until_saved()


def test_unfinished_long_term_run_is_on_disk_until_it_is_saved(
    window: "MainWindow", tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(config, "CAPTURES_DIR", tmp_path)
    monkeypatch.setattr("src.gui.panels.stability.BACKUP_PERIOD_S", 0.0)
    window.metrics_controls.run_every_selector.set(0)  # every sample
    panel = window.stability_panel
    folder = tmp_path / "long-term"

    def record(*values: float) -> list[str]:
        for value in values:
            panel.run.add(panel.run.start_time, {"max": value})
        panel.refresh()
        panel._save_executor.submit(int).result()  # waits for the writing
        (path,) = folder.glob("*_unfinished.csv")
        return path.read_text(encoding="utf-8").splitlines()

    panel.toggle()
    assert len(record(10.0, 11.0)) == 3  # with the titles
    lines = record(12.0)
    assert lines[0].startswith("date and time,t [s],max [%]")
    assert [float(line.split(",")[2]) for line in lines[1:]] == [10, 11, 12]
    panel.toggle()
    panel.wait_until_saved()
    assert not list(folder.glob("*_unfinished.csv"))
    assert len(list(folder.glob("long_term_*.csv"))) == 2  # samples and statistics

    def disk_full(*_args: object) -> Path:
        raise OSError("disk full")

    panel.toggle()
    record(20.0)
    panel._save_executor.submit(int).result()
    monkeypatch.setattr("src.gui.panels.stability.stability.save_csv", disk_full)
    panel.run.add(panel.run.start_time, {"max": 21.0})
    panel.toggle()
    panel.wait_until_saved()
    (path,) = folder.glob("*_unfinished.csv")  # keeps all samples
    assert len(path.read_text(encoding="utf-8").splitlines()) == 3


def test_calibration_change_saves_run_without_overwriting_stats(
    window: "MainWindow", tmp_path: Path
):
    old = tmp_path / "run_stats.csv"
    old.write_text("original")
    panel = window.stability_panel
    panel.output_target = lambda: (tmp_path / "run", False)
    window.camera_manager._set_pixel_size(2.0)
    panel.toggle()
    panel.run.add(panel.run.start_time, {"fit_x_px": 90.0})
    panel.run.add(panel.run.start_time + 1, {"fit_x_px": 91.0})
    window.camera_manager._set_pixel_size(5.0)
    assert not panel.run.running
    panel.wait_until_saved()
    assert old.read_text() == "original"
    assert (tmp_path / "run_0_stats.csv").is_file()
    assert "180.0" in (tmp_path / "run_0.csv").read_text(encoding="utf-8")


@pytest.mark.parametrize("image_hidden", [False, True])
def test_metrics_of_a_new_camera_start_in_its_whole_image(
    window: "MainWindow", image_hidden: bool
):
    window.display_controls.roi_mode_radio.set_and_trigger(RoiMode.ZOOMED)
    window.image_view.zoom_by(4)  # of the message image: must not count
    if image_hidden:
        window.docks["metrics"].raise_()
        run_events_for(0.1)
        assert not window.settings.image_shown
    window.settings.metrics_enabled = True
    window.camera_manager._apply_camera_selection("benchmark:900x700:8")
    deadline = time.monotonic() + 15
    series = None
    while series is None or series["max"].size < 5:
        assert time.monotonic() < deadline
        run_events_for(0.05)
        series = window.shared.metrics_series.get()
    assert window.settings.roi_rect == (0, 0, 900, 700)
    # the beam in the middle, not only a dark corner of the image
    assert series["max"][np.isfinite(series["max"])].min() > 60


def test_peak_only_run_and_independent_video(
    window: "MainWindow", monkeypatch: pytest.MonkeyPatch
):
    from unittest.mock import Mock

    window.settings.window_minimized = True
    window.settings.metrics_in_background = False
    window.settings.stability_quantities = frozenset({"max"})
    window.status_reports.set_operation_active("stability", True)
    assert not window.settings.fit_enabled
    recorder = window.acquisition.recorder
    window.captures._recording_for_run = recorder.recording_id
    recorder.recording_id += 1
    monkeypatch.setattr(type(recorder), "is_recording", True)
    toggle = Mock()
    monkeypatch.setattr(window.captures, "_toggle_recording", toggle)
    window.captures.on_stability_activity(False)
    toggle.assert_not_called()
    window.status_reports.set_operation_active("stability", False)


# --- Private helpers ---


def _wait_for_metrics_layout(metrics: "MetricsTimePlots") -> None:
    # First show queues arrangement, then sizing, then Qt applies the dock geometry.
    deadline = time.monotonic() + 2
    run_events_for(0.02)
    while (
        not metrics._arranged or metrics.is_resizing()
    ) and time.monotonic() < deadline:
        run_events_for(0.02)
    assert metrics._arranged and not metrics.is_resizing()


def _pen(curve: pg.PlotDataItem) -> QPen:
    """The pen a pyqtgraph curve draws with (its options are untyped)."""
    pen = curve.opts["pen"]
    assert isinstance(pen, QPen)
    return pen


def test_metric_curve_is_as_wide_as_a_two_pixel_line(qapp: QApplication):
    from src.gui.panels.live_plot import LivePlot

    def painted(plot: LivePlot) -> np.ndarray:
        plot.resize(300, 200)
        plot.hideAxis("left")
        plot.hideAxis("bottom")
        plot.showGrid(x=False, y=False)
        plot.show()
        qapp.processEvents()
        image = plot.grab().toImage().convertToFormat(QImage.Format.Format_RGB32)
        pixels = np.frombuffer(image.constBits(), np.uint8)
        pixels = pixels.reshape(image.height(), image.width(), 4)
        plot.close()
        return (pixels[..., 2] > 150) & (pixels[..., 1] < 100)  # red

    pen = pg.mkPen("#ff0000", width=2)
    # up and down along both diagonals, and level
    x, y = [0, 1, 2, 3], [0, 1, 0, 0]
    fast, plain = LivePlot(), LivePlot()
    fast._add_line(pen=pen).setData(x, y)
    plain.plot(x, y, pen=pen)
    fast_pixels, plain_pixels = painted(fast), painted(plain)
    assert plain_pixels.sum() > 400
    for part in range(3):
        columns = slice(110 * part, 110 * part + 80)
        assert fast_pixels[:, columns].sum() == pytest.approx(
            plain_pixels[:, columns].sum(), rel=0.3
        )


def test_metrics_x_range_dialog_accepts_only_a_valid_range(
    window: "MainWindow", monkeypatch: pytest.MonkeyPatch
):
    window.docks["metrics"].raise_()
    run_events_for(0.1)
    plots = window.roi_metrics_plot_widget

    def enter(low: float, high: float) -> bool:
        """Whether the dialog closes with OK after these values."""
        closed: list[bool] = []

        def run(dialog: QDialog) -> int:
            dialog.accepted.connect(lambda: closed.append(True))
            for field, value in zip(dialog.findChildren(FloatSelector), (low, high)):
                field.set(value)
            box = dialog.findChildren(QDialogButtonBox)[0]
            box.button(QDialogButtonBox.StandardButton.Ok).click()
            return 0

        monkeypatch.setattr(QDialog, "exec", run)
        plots.edit_x_range()
        return bool(closed)

    assert enter(-4, -1) and plots._custom_x_range == (-4, -1)
    assert not enter(-1, -4) and plots._custom_x_range == (-4, -1)


def test_reference_profiles_are_named_only_while_shown(qapp: QApplication):
    from src.gui.panels.profile_plot import ProfilePlot

    plot = ProfilePlot()
    plot.update_plot([1, 5, 1], [2, 4, 2])
    names = len(plot.legend.items)
    plot.set_reference([0, 9, 0], [0, 8, 0])
    plot.set_reference([0, 20, 0])  # again, without a vertical one
    assert len(plot.legend.items) == names + 2
    assert present(plot.reference_curves[0].getData()[1]).tolist() == [0, 20, 0]
    plot.update_plot([1, 5, 1], [2, 4, 2])  # the next frame
    plot.fix_y()
    low, high = plot.getViewBox().viewRange()[1]
    assert low == pytest.approx(-1) and high == pytest.approx(21)  # 5 % margin
    plot.set_reference()
    assert len(plot.legend.items) == names
    plot.update_plot([1, 5, 1], [2, 4, 2])
    plot.fix_y()
    assert plot.getViewBox().viewRange()[1][1] < 6  # without the hidden reference
    delete_plot_menus(plot)
