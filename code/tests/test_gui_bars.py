"""The top, bottom and power bars, readouts and messages."""

import time
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np
import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QColor, QImage, QPalette
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QSplitter, QTabBar, QWidget
from src import config
from src.core.state import Status
from src.gui.bottom_bar import BOTTOM_BUTTONS, BOTTOM_READOUTS, BarPlacement
from src.gui.sidebar.display import POWER_BAR_FILLS

from tests.helpers import (
    present,
    returns,
    run_events_for,
    show_camera_image,
    without_fit_consumers,
)

if TYPE_CHECKING:
    from src.gui.main_window import MainWindow


def test_the_bar_icons_follow_the_text_color(window: "MainWindow"):
    bars = window.bars
    buttons = (
        bars.status_snapshot_button,
        bars.status_record_button,
        bars.status_captures_button,
    )
    for color in ("#ff0000", "#0000ff"):
        palette = QPalette(window.palette())
        palette.setColor(QPalette.ColorRole.ButtonText, QColor(color))
        window.setPalette(palette)
        for button in buttons:
            image = button.widget.icon().pixmap(64).toImage()
            pixels = [image.pixelColor(x, y) for x in range(64) for y in range(64)]
            assert {p.name() for p in pixels if p.alpha() == 255} == {color}


def test_fit_tracks_visible_and_background_consumers_but_not_fit_fps(
    window: "MainWindow",
):
    without_fit_consumers(window)  # on by default
    window.docks["full"].raise_()
    run_events_for(0.1)
    fit_fps = window.bar_controls.readout_places["fit_fps"]
    assert fit_fps.get() == BarPlacement.OFF  # by default
    fit_fps.set_and_trigger(BarPlacement.BOTTOM)
    assert not window.settings.fit_enabled

    window.fit_controls.show_fit_checkbox.set_and_trigger(True)
    assert window.settings.fit_enabled
    window.docks["stability"].raise_()
    run_events_for(0.1)
    assert not window.settings.fit_enabled
    window.fit_controls.show_fit_checkbox.set_and_trigger(False)

    window.docks["metrics"].raise_()
    run_events_for(0.1)
    assert window.settings.fit_enabled
    window.showMinimized()
    run_events_for(0.1)
    assert window.settings.window_minimized
    assert not window.settings.fit_enabled
    window.showNormal()
    run_events_for(0.1)
    assert window.settings.fit_enabled

    window.docks["profile"].raise_()
    run_events_for(0.1)
    assert window.settings.fit_enabled
    window.profile_panels["profile"].show_fit.set_and_trigger(False)
    assert not window.settings.fit_enabled

    window.roi_metrics_plot_widget.background_history.set_and_trigger(True)
    assert window.settings.fit_enabled
    for key in ("width", "fit_x", "fit_y", "fit_d_short", "fit_d_long"):
        window.metrics_controls.metric_checkboxes[key].set_and_trigger(False)
    assert not window.settings.fit_enabled
    window.metrics_controls.metric_checkboxes["fit_error"].set_and_trigger(True)
    assert window.settings.fit_enabled
    window.roi_metrics_plot_widget.background_history.set_and_trigger(False)
    assert not window.settings.fit_enabled

    window.bar_controls.readout_places["fit_minor"].set_and_trigger(BarPlacement.BOTTOM)
    assert window.settings.fit_enabled
    window.bar_controls.readout_places["fit_minor"].set_and_trigger(BarPlacement.OFF)
    assert not window.settings.fit_enabled


def test_gold_power_arrow_is_only_a_reminder_and_palette_keeps_raw_fill(
    window: "MainWindow", monkeypatch: pytest.MonkeyPatch
):
    from cameras import Camera

    camera = Camera()
    window.state.camera = camera
    monkeypatch.setattr("src.gui.window.camera.save_camera_limits", returns(None))
    window.camera_manager.load_camera_limits(camera)
    progress = window.power_bar.progress
    rect = progress.rect().adjusted(1, 1, -1, -1)
    assert progress.draggable_level() == 0.5  # at the start
    target = QPoint(rect.center().x(), rect.top() + round(0.2 * rect.height()))
    QTest.mousePress(progress, Qt.MouseButton.LeftButton, pos=rect.center())
    QTest.mouseMove(progress, target)
    QTest.mouseRelease(progress, Qt.MouseButton.LeftButton, pos=target)
    assert progress.draggable_level() == pytest.approx(0.8, abs=0.01)
    assert camera.max_power_allowed_percent == Camera.max_power_allowed_percent
    saved = float(window.gui_state.value("power_bar/reminder_percent"))
    assert saved == pytest.approx(80, abs=1)
    window.status_reports.on_status(Status(max_percent=75))
    assert not window.get_banner_showing_state()

    window.display_controls.power_bar_colormap.set_and_trigger(POWER_BAR_FILLS[0])
    window.status_reports.on_status(
        Status(
            max_percent=75,
            colormap_name="Gray",
            colormap_limits_percent=(25, 75),
        )
    )
    image = progress._fill_image
    assert image is not None
    assert _rgb(image.pixelColor(0, 0)) == (255, 255, 255)
    assert _rgb(image.pixelColor(0, image.height() - 1)) == (0, 0, 0)
    assert window.power_bar.get_fill_percent() == 75
    window.display_controls.power_bar_colormap.set_and_trigger(POWER_BAR_FILLS[1])
    assert progress._fill_image is None


def test_power_bar_histogram_is_optional_and_aligned(window: "MainWindow"):
    column = window.power_column
    width = column.width()
    assert not column.histogram.isVisible() and not window.settings.power_histogram
    checkbox = window.display_controls.power_histogram_checkbox
    checkbox.set_and_trigger(True)
    run_events_for(0.05)
    assert window.settings.power_histogram
    bar, histogram = window.power_bar.progress, column.histogram
    assert histogram.width() <= 2 * bar.width()
    assert (histogram.y(), histogram.height()) == (bar.y(), bar.height())

    window.display_controls.power_bar_colormap.set_and_trigger(POWER_BAR_FILLS[0])
    status = Status(
        max_percent=40.0,
        histogram=(0, 1000, 10, 0),
        colormap_name="Gray",
        colormap_limits_percent=(0, 100),
    )
    window.status_reports.on_status(status)
    image = QImage(histogram.size(), QImage.Format.Format_ARGB32)
    image.fill(0)
    histogram.render(image, renderFlags=QWidget.RenderFlag(0))
    quarter = image.height() // 4
    lengths = [
        sum(
            image.pixelColor(x, level * quarter + quarter // 2).alpha() > 0
            for x in range(image.width())
        )
        for level in range(4)
    ]
    assert lengths[0] == lengths[3] == 0
    assert 0 < lengths[1] < lengths[2] == image.width()  # 0 % is at the bottom

    # the bar's color at the same level
    right = image.width() - 1
    for gray in (0.375, 0.625):
        shown = image.pixelColor(right, image.height() - round(gray * image.height()))
        assert _rgb(shown) == pytest.approx((255 * gray,) * 3, abs=8)

    checkbox.set_and_trigger(False)
    run_events_for(0.05)
    assert column.width() == width


@pytest.mark.parametrize("peak", [60.0, 100.0])  # 100: the tag moves below the line
def test_power_bar_peak_line_is_labelled(window: "MainWindow", peak: float):
    window.status_reports.on_status(
        Status(max_percent=40.0, median_percent=20.0, peak_hold_percent=peak)
    )
    progress = window.power_bar.progress
    labelled = [marker for marker in progress._markers if len(marker) == 3]
    assert [marker[2] for marker in labelled] == [f"MAX\n{peak:.0f}"]
    assert all(
        len(marker) == 2 for marker in progress._markers if marker not in labelled
    )
    assert "MAX" in window.power_column.toolTip()
    progress.resize(60, 400)
    assert not progress.grab().isNull()


def test_top_bar_shows_what_is_placed_there_and_hides_when_empty(
    window: "MainWindow",
):
    controls = window.bar_controls
    for key in BOTTOM_READOUTS:
        controls.readout_places[key].set_and_trigger(BarPlacement.OFF)
    for key in BOTTOM_BUTTONS:
        controls.button_places[key].set_and_trigger(BarPlacement.BOTTOM)
    run_events_for(0.05)
    assert window.bars.top_bar.isHidden()

    controls.readout_places["fps"].set_and_trigger(BarPlacement.TOP)
    run_events_for(0.05)
    assert window.bars.top_bar.isVisible() and "FPS" in window.bars.top_readouts.text()
    # full width, above the sidebar
    top_bottom = window.bars.top_bar.mapTo(
        window, QPoint(0, window.bars.top_bar.height())
    ).y()
    assert top_bottom <= window.sidebar.column.mapTo(window, QPoint()).y()
    assert window.bars.top_bar.width() > window.workspace.width()
    assert "FPS" not in window.bars.status_readouts.text()

    controls.button_places["snapshot"].set_and_trigger(BarPlacement.TOP)
    snapshot = window.bars.status_snapshot_button
    assert window.bars.top_bar.isAncestorOf(snapshot) and snapshot.isVisible()
    width = snapshot.widget.width()
    controls.top_font_size.set_and_trigger(2 * window.bars._bar_base_point_size)
    assert (
        window.bars.top_readouts.font().pointSize()
        == 2 * window.bars._bar_base_point_size
    )
    assert snapshot.widget.width() > width  # the button grows with its bar's font
    assert (
        window.bars.status_readouts.font().pointSize()
        != window.bars.top_readouts.font().pointSize()
    )

    controls.button_places["snapshot"].set_and_trigger(BarPlacement.BOTTOM)
    assert window.statusBar().isAncestorOf(snapshot)
    controls.readout_places["fps"].set_and_trigger(BarPlacement.OFF)
    run_events_for(0.05)
    assert window.bars.top_bar.isHidden()


def test_tabs_messages_and_status_bar(
    window: "MainWindow", tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    from src import config

    monkeypatch.setattr(config, "CAPTURES_DIR", tmp_path)
    assert window.image_view.isVisible()
    tab_bar = window.workspace.findChild(QTabBar)
    assert tab_bar is not None
    assert tab_bar.isMovable() and not tab_bar.tabsClosable()
    assert (
        tab_bar.mapTo(window, QPoint()).x() > window.sidebar.mapTo(window, QPoint()).x()
    )
    assert not window.menuBar().isVisible()
    window.resize(3600, window.height())  # room for every readout, also a quality note
    # the simulated beam may exceed the power limit: no message in between
    from cameras.simulated.camera import SimulatedBeamCamera

    monkeypatch.setattr(SimulatedBeamCamera, "power_messages_enabled", False)
    window.advanced_controls.simulated_beam_checkbox.set_and_trigger(True)
    window.docks["metrics"].raise_()
    run_events_for(1.5)
    peak_curve = window.roi_metrics_plot_widget.position_plots["peak_x"].curve
    deadline = time.monotonic() + 15  # CI runners need longer for the first points
    while peak_curve.getData()[1] is None and time.monotonic() < deadline:
        run_events_for(0.1)
    assert window.settings.metrics_enabled
    assert window.acquisition.camera.connected
    labels = [label.text() for label in window.statusBar().findChildren(QLabel)]
    assert all(present(window.state.camera).description not in text for text in labels)
    assert not window.bars.status_message.text().startswith("Connected to ")
    for key in ("peak_x", "peak_y"):
        plot = window.roi_metrics_plot_widget.position_plots[key]
        _, peaks = plot.curve.getData()
        assert len(present(peaks))
    assert not window.settings.image_shown  # Metrics in front: no coloring
    assert "FPS:" in window.bars.status_readouts.text()
    window.sidebar.verticalScrollBar().setValue(
        window.sidebar.verticalScrollBar().maximum()
    )
    assert present(window.output_terminal).isVisible()
    assert not window.sidebar.isAncestorOf(present(window.output_terminal))
    print("Latest camera message")
    run_events_for(0.1)
    assert window.bars.status_message.text() == "Latest camera message"
    assert window.bars.status_message.toolTip() == "Latest camera message"
    window.docks["stability"].raise_()
    run_events_for(0.3)
    assert not window.settings.metrics_enabled
    window.stability_panel.duration_selector.set(0.05)  # 3 s
    window.stability_panel.toggle()
    run_events_for(4.5)
    assert not window.stability_panel.run.running
    assert "Peak power" in window.stability_panel.stats_label.text()
    assert len(list((tmp_path / "long-term").glob("*.csv"))) == 2


def test_peak_hold_and_reset(window: "MainWindow"):
    window.advanced_controls.simulated_beam_checkbox.set_and_trigger(True)
    run_events_for(1.5)
    assert window.state.last_status.peak_hold_percent is not None
    message = window.bars.status_message.text()
    window.status_reports.reset_peak_hold()
    assert window.acquisition.power.peak is None
    assert window.bars.status_message.text() == message


def test_status_background_button_shares_capture_state(
    window: "MainWindow", monkeypatch: pytest.MonkeyPatch
):
    requests = []
    window.advanced_controls.simulated_beam_checkbox.set_and_trigger(True)
    run_events_for(1.0)
    assert window.acquisition.camera.connected
    request = object()

    def start(seconds: float) -> object:
        requests.append(seconds)
        return request

    monkeypatch.setattr(window.acquisition, "request_background", start)
    window.camera_controls.bg_seconds_selector.set(2.5)
    button = window.bars.status_bg_button.widget
    assert button.text() == "Take BG"
    button.click()
    assert requests == [2.5]
    assert not window.bars.status_bg_button.widget.isEnabled()
    assert not window.camera_controls.take_bg_button.widget.isEnabled()
    window.captures.on_take_background_click()
    assert requests == [2.5]
    window.signals.background_finished.emit(request, True)
    assert window.bars.status_bg_button.widget.isEnabled()
    assert window.camera_controls.take_bg_button.widget.isEnabled()


@pytest.mark.parametrize("also_screenshot", [False, True])
def test_status_snapshot_button_uses_snapshot_settings(
    window: "MainWindow",
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    also_screenshot: bool,
):
    from src import config

    requests = []
    monkeypatch.setattr(config, "CAPTURES_DIR", tmp_path)
    window.advanced_controls.simulated_beam_checkbox.set_and_trigger(True)
    run_events_for(1.0)
    assert window.acquisition.camera.connected

    def request(*args: object, **kwargs: object) -> None:
        requests.append((*args, kwargs))

    monkeypatch.setattr(window.acquisition, "request_snapshot", request)
    window.save_controls.snapshot_path_selector.set("beam")
    window.save_controls.screenshot_path_selector.set("beam_screen")
    window.save_controls.snapshot_seconds_selector.set(3)
    window.save_controls.screenshot_checkbox.set(also_screenshot)
    window.bars.status_snapshot_button.widget.click()
    assert len(requests) == 1
    assert (tmp_path / "screenshots" / "beam_screen.png").is_file() == also_screenshot
    assert requests[0][0] == tmp_path / "snapshots" / "beam"
    assert requests[0][-1] == {"seconds": 3}
    assert not window.bars.status_snapshot_button.widget.isEnabled()
    assert not window.save_controls.snapshot_button.widget.isEnabled()
    window.captures.on_action_finished("snapshot")
    assert window.bars.status_snapshot_button.widget.isEnabled()
    assert window.save_controls.snapshot_button.widget.isEnabled()


def test_bottom_bar_order_moves_readouts_across_groups(
    window: "MainWindow", monkeypatch: pytest.MonkeyPatch
):
    from src.analysis.processing import FitSummary

    monkeypatch.setattr(window, "width", lambda: 3000)
    window.bar_controls.readout_places["fit_minor"].set_and_trigger(BarPlacement.BOTTOM)
    window.bar_controls.readout_places["d80"].set_and_trigger(BarPlacement.BOTTOM)
    window.bar_controls.readout_places["roi_mean"].set_and_trigger(BarPlacement.BOTTOM)
    order = [
        "roi_mean",
        "fit_error",
        "fit_minor",
        "fps",
        "d80",
        *(
            key
            for key in window.bars._bottom_order
            if key not in {"roi_mean", "fit_error", "fit_minor", "fps", "d80"}
        ),
    ]
    monkeypatch.setattr("src.gui.window.bars.edit_item_order", returns(order))
    window.state.last_status = Status(
        d80_px=61,
        mean_percent=15,
        fps=22,
        fit_summary=FitSummary.from_fit((1, 2, 3, 4, 5, 0, 0, 0.1), None),
    )
    window.bars.edit_bottom_order()
    assert window.bars.status_readouts.text().startswith(
        "ROI mean: 15.0 %  |  Fit: Err: 10 % · Minor: 4 [px]  |  FPS: 22  |  D80: 61 px"
    )
    assert window.gui_state.value("bottom_bar/readout_order", type=list) == order


def test_status_bar_keeps_summary_of_multiline_log(window: "MainWindow"):
    terminal = window.output_terminal
    assert terminal is not None
    # Only the first line goes to the status bar, shortened to 24 characters.
    terminal.log(
        "[Warning] Restore of the settings failed\n"
        "Supported signatures:\n  Qt.setValue(val: int)"
    )
    run_events_for(0.1)
    assert window.bars.status_message.text() == "[Warning] Restore of ..."
    assert (
        window.bars.status_message.toolTip()
        == "[Warning] Restore of the settings failed"
    )
    assert window.bars.status_message.isHidden()  # the open sidebar shows messages
    window.sidebar.set_expanded_state(False)
    run_events_for(0.1)
    assert not window.bars.status_message.isHidden()
    assert "Qt.setValue(val: int)" in terminal.widget.toPlainText()


def test_bottom_bar_messages_can_be_hidden_without_hiding_log(window: "MainWindow"):
    assert window.bar_controls.rate.get() == 2.0
    assert (
        present(window.bar_controls.readout_places["fit_ellipticity"].label).text()
        == "Fit ellipticity"
    )
    window.sidebar.set_expanded_state(False)  # messages show only then
    window.bar_controls.messages.set_and_trigger(BarPlacement.OFF)
    present(window.output_terminal).log("Message while hidden")
    run_events_for(0.1)
    assert window.bars.status_message.isHidden()
    assert (
        "Message while hidden" in present(window.output_terminal).widget.toPlainText()
    )
    window.bar_controls.messages.set_and_trigger(BarPlacement.BOTTOM)
    assert window.bars.status_message.isVisible()
    assert window.bars.status_message.toolTip() == "Message while hidden"


def test_fit_error_hover_text_tells_the_size_of_the_beam_in_fitted_pixels():
    from src.analysis.processing import FitSummary
    from src.gui.bottom_bar import readout_segments, readout_values

    fit = FitSummary.from_fit((1.0, 9.0, 9.0, 53.4, 40.1, 0.0, 0.0, 0.02), None)
    values = readout_values(
        Status(fit_summary=fit),
        fit_enabled=True,
        pixel_size_um=None,
        normalize_d80=False,
        marker_positions={},
    )
    order = ["fit_error"]
    segments = readout_segments(values, order, set(order), fitted_beam_px=(53.4, 40.1))
    assert "about 53 × 40 pixels" in "\n".join(tip for *_, tip in segments.fit)
    unknown = readout_segments(values, order, set(order))
    assert "pixels" not in "\n".join(tip for *_, tip in unknown.fit)


def test_bottom_readouts_are_built_without_a_window():
    from src.gui.bottom_bar import (
        DIMMED_COLOR,
        Readout,
        readout_segments,
        readout_values,
    )

    status = Status(fps=30, max_percent=101.0, clipped_pixels=(3, 300), d80_px=10.0)
    values = readout_values(
        status,
        fit_enabled=False,
        pixel_size_um=2.0,
        normalize_d80=False,
        marker_positions={"x_marker": (4.4, 5.6)},
    )
    assert "fit_fps" not in values and "quality" not in values
    assert "missing_frames" not in values  # not counted
    assert values["d80"] == ("D80", 20.0, "µm")
    assert values["x_marker"] == ("X H/V", "9/11", "µm")  # positions in µm too
    segments = readout_segments(
        values, ["fps", "clipped", "d80", "frame_max"], {"clipped", "d80", "fps"}
    )
    assert [text for text, *_ in segments.general] == [
        "FPS: 30",
        "Clipped: 3 px (1 %)",
        "D80: 20.0 µm",
    ]
    counted = readout_values(
        Status(missing_frames=1234),
        fit_enabled=False,
        pixel_size_um=None,
        normalize_d80=False,
        marker_positions={},
    )
    missed = readout_segments(counted, ["missing_frames"], {"missing_frames"})
    assert [text for text, *_ in missed.general] == ["Missed: 1234"]
    assert [text for text, *_ in segments.rates] == ["FPS: 30"]
    # each readout has its own hover text
    assert segments.general[2][3] == "D80: 20.0 µm"
    assert segments.details == [
        "Clipped pixels (full image, at or above 100 %): 3 px (1 %)",
        "D80: 20.0 µm",
    ]

    angles: dict[str, Readout] = {
        "fit_angle": ("Angle", 0.0, "°"),
        "d4s_angle": ("D4σ angle", 30.0, "°"),
    }
    segments = readout_segments(
        angles, list(angles), set(angles), dimmed={"fit_angle": "not fitted"}
    )
    assert [s[:2] for s in segments.fit] == [
        ("Fit:", None),
        (" Angle: 0°", DIMMED_COLOR),
    ]
    assert segments.details[0] == "Fit angle: 0 ° (not fitted)"
    angles["fit_average"] = ("Diam", 12.0, "px")
    order = ["fit_angle", "fit_average", "d4s_angle"]
    segments = readout_segments(angles, order, set(angles))
    assert "".join(s[0] for s in segments.fit) == "Fit: Angle: 0° · Diam: 12 [px]"
    status = Status(d4s_px=(4.0, 8.0, 30.0), d4s_peak_noise=41.6)
    values = readout_values(
        status,
        fit_enabled=False,
        pixel_size_um=None,
        normalize_d80=False,
        marker_positions={},
    )
    assert values["d4s_angle"] == ("D4σ angle", 30.0, "°")
    segments = readout_segments(
        values, ["d4s_minor", "d4s_peak_noise"], {"d4s_minor", "d4s_peak_noise"}
    )
    assert [text for text, *_ in segments.general] == [
        "D4σ min: 4 px",
        "Peak/noise: 41.6",
    ]
    assert "Peak/noise: 41.6" in segments.general[0][3]


def test_bar_readouts_merge_roi_power_flag_limits_and_count_y_upward():
    from src.gui.bottom_bar import (
        LIMITED_FPS_COLOR,
        QUALITY_ISSUE_COLOR,
        readout_segments,
        readout_values,
    )

    status = Status(
        fps=30,
        roi_power_range_percent=(0.5, 60.0),
        roi_sum_percent=3_690_000,
        peak_xy_px=(3, 2),
        frame_height_px=10,
    )
    details = "Measurement quality\nFit error high"
    values = readout_values(
        status,
        fit_enabled=False,
        pixel_size_um=None,
        normalize_d80=False,
        marker_positions={},
        quality=("Fit error high", details),
    )
    assert values["peak_y"][1] == 7  # row 2 of 10, counted from the bottom
    keys = ["fps", "roi_max", "roi_sum", "quality"]
    segments = readout_segments(
        values, keys, set(keys), fps_limit="processing (5 of 40 ms)",
        quality_details=details,
    )  # fmt: skip
    (quality,) = segments.fit  # on the left with the fit values, also without any
    fps, *roi = segments.general
    assert fps[1] == LIMITED_FPS_COLOR and "Limited by processing" in fps[3]
    assert "".join(s[0] for s in roi) == "ROI: max: 60.0 [%] · sum: 3690 k%"
    assert "1 k% (kilopercent)" in roi[-1][3]
    values["roi_mean"] = ("ROI mean", 12.0, "%")
    keys = ["roi_max", "roi_mean", "roi_sum"]
    roi = readout_segments(values, keys, set(keys)).general
    assert "".join(s[0] for s in roi) == (
        "ROI: max: 60.0 · mean: 12.0 [%] · sum: 3690 k%"
    )
    sum_only = readout_segments(values, ["roi_sum"], {"roi_sum"}).general[0]
    assert (
        sum_only[0] == "ROI sum: 3690 k%" and "1,000 percentage points" in sum_only[3]
    )
    assert quality[1] == QUALITY_ISSUE_COLOR and quality[3] == details
    fps = readout_segments(values, ["fps"], {"fps"}, fps_limit="camera").general[0]
    assert fps[1] is None and "Limited by camera" in fps[3]


def test_bottom_bar_selects_formats_and_throttles_values(window: "MainWindow"):
    from src.analysis.processing import FitSummary
    from src.gui.bottom_bar import format_bottom_value

    assert [
        format_bottom_value(x) for x in (0.001234, 9.999, 12.345, 99.99, 1234.56)
    ] == [
        "0.00123",
        "10.0",
        "12.3",
        "100",
        "1235",
    ]
    assert format_bottom_value(123.45, 2) == "120"
    without_fit_consumers(window)  # no fit, no Fit FPS
    window.bar_controls.rate.set_and_trigger(5)
    window.bar_controls.readout_places["roi_mean"].set_and_trigger(BarPlacement.BOTTOM)
    window.bar_controls.readout_places["fps"].set_and_trigger(BarPlacement.OFF)
    window.state.last_bottom_update = float("-inf")
    window.status_reports.on_status(Status(fps=30, mean_percent=1.234))
    assert window.bars.status_readouts.text() == "ROI mean: 1.23 %"
    assert "FPS:" not in window.bars.status_readouts.text()
    window.status_reports.on_status(Status(max_percent=125, mean_percent=345.6))
    assert window.bars.status_readouts.text() == "ROI mean: 1.23 %"
    assert window.get_banner_showing_state()
    run_events_for(0.3)
    assert window.bars.status_readouts.text() == "ROI mean: 346 %"
    window.bar_controls.readout_places["roi_mean"].set_and_trigger(BarPlacement.OFF)
    window.bar_controls.readout_places["clipped"].set_and_trigger(BarPlacement.BOTTOM)
    window.status_reports.on_status(Status(clipped_pixels=(0, 1000)))
    run_events_for(0.3)
    assert window.bars.status_readouts.text() == "Clipped: 0"
    window.status_reports.on_status(Status(clipped_pixels=(12, 200000)))
    run_events_for(0.3)
    assert window.bars.status_readouts.text() == "Clipped: 12 px (0.006 %)"
    window.bar_controls.readout_places["clipped"].set_and_trigger(BarPlacement.OFF)
    window.bar_controls.readout_places["roi_mean"].set_and_trigger(BarPlacement.BOTTOM)

    window.bar_controls.readout_places["fit_error"].set_and_trigger(BarPlacement.BOTTOM)
    window.status_reports.on_status(
        Status(fit_summary=FitSummary.from_fit((1, 2, 3, 4, 5, 0, 0, 0.004567), None))
    )
    run_events_for(0.3)
    assert "Fit: Err: 0.46 %" in window.bars.status_readouts.text()
    window.fit_controls.symmetric_fit_checkbox.set_and_trigger(True)
    assert (
        window.settings.symmetric_fit
        and "Err" not in window.bars.status_readouts.text()
    )


def test_bottom_fit_readings_include_error_and_constraint_warning(window: "MainWindow"):
    from cameras import Camera
    from src.analysis.processing import FitSummary

    for key in ("fit_x", "fit_y", "fit_average"):  # the top bar: no fit readouts
        window.bar_controls.readout_places[key].set_and_trigger(BarPlacement.OFF)
    window.bar_controls.readout_places["fit_minor"].set_and_trigger(BarPlacement.BOTTOM)
    window.bar_controls.readout_places["fit_error"].set_and_trigger(BarPlacement.OFF)
    window.bar_controls.readout_places["fps"].set_and_trigger(BarPlacement.TOP)
    window.state.last_status = Status(
        fps=20,
        fit_summary=FitSummary.from_fit((1, 2, 3, 4, 5, 0, 0, 0.12), None),
        fit_limits=("min width [px]", "ROI edge", "ROI width", "max width [µm]"),
    )
    window.bars.refresh_bottom_bar()
    fit = window.bars.status_readouts
    assert "Fit: Err: 12 %" in fit.text()
    assert "fit limit" not in fit.text()  # the quality readout reports it
    window.acquisition.camera.camera = Camera()
    window.status_reports.refresh_quality()
    hover = present(window.state.quality)[1]
    assert "Fit → Min width [px]" in hover
    assert "Fit → Max width [µm]" in hover
    assert "Fit → Allow center outside ROI" in hover
    assert "Fit → Allow widths larger than ROI" in hover
    assert [color for _, color, *_ in fit.fit_segments][:3] == [
        None,
        config.FIT_ERROR_COLORS[2],
        None,  # no extra color for fit limits
    ]
    # an image without a fit: the values keep their places
    names = [text.split(":")[0] for text, *_ in fit.fit_segments]
    window.state.last_status = Status(fps=20, max_percent=50)
    window.bars.refresh_bottom_bar()
    assert [text.split(":")[0] for text, *_ in fit.fit_segments] == names
    assert "Fit: Err: -- % · Minor: -- [px]" in fit.text()
    window.state.last_status = Status()  # no camera
    window.bars.refresh_bottom_bar()
    assert "Fit:" not in fit.text()
    window.state.last_status = Status(fps=20, max_percent=50)
    for key in ("fit_minor", "fit_major", "fit_average"):
        window.bar_controls.readout_places[key].set_and_trigger(BarPlacement.OFF)
    assert "Err" not in fit.text()


def test_bottom_bar_drops_trailing_zeros_from_pixel_widths(window: "MainWindow"):
    from src.analysis.processing import FitSummary

    for key in ("fit_minor", "fit_major"):
        window.bar_controls.readout_places[key].set_and_trigger(BarPlacement.BOTTOM)
    window.bar_controls.readout_places["d4s_minor"].set_and_trigger(BarPlacement.BOTTOM)
    window.bar_controls.readout_places["d4s_average"].set_and_trigger(
        BarPlacement.BOTTOM
    )
    assert "d4s_average" in window.settings.bottom_size_readouts
    window.bar_controls.readout_places["d80"].set_and_trigger(BarPlacement.BOTTOM)
    window.state.last_status = Status(
        fit_summary=FitSummary.from_fit((1, 2, 3, 61, 63.5, 0, 0, 0), None),
        d4s_px=(61, 63.5, 0),
        d80_px=61,
    )
    window.bars.refresh_bottom_bar()
    assert window.bars.status_readouts.text().startswith(
        "Fit: Err: 0 % · Minor: 61 · Major: 63.5 · Diam: 62.2 · H-pos: 2.00 · "
        "V-pos: 3.00 [px]  |  "
    )
    assert "D4σ min: 61 px" in window.bars.status_readouts.text()
    assert "D4σ avg: 62.2 px" in window.bars.status_readouts.text()
    assert "D80: 61 px" in window.bars.status_readouts.text()


def test_messages_keep_latest_visible_when_shrinking(window: "MainWindow"):
    splitter = window.findChild(QSplitter, "sidebar_messages_splitter")
    assert splitter is not None
    terminal = window.output_terminal
    assert terminal is not None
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


def test_messages_and_quality_in_the_bars(
    window: "MainWindow", monkeypatch: pytest.MonkeyPatch
):
    from cameras import Camera

    window.resize(2000, window.height())  # room for the whole quality note
    for message, color in (("[Warning] hot", "#f5a524"), ("[Error] no", "#e5484d")):
        window.bars._on_message_changed(message)
        assert color in window.bars.status_message.styleSheet()
    window.bars._on_message_changed("Saved")
    assert window.bars.status_message.styleSheet() == ""
    window.status_reports.refresh_quality()
    window.bars.refresh_bottom_bar()
    assert "Quality" not in window.bars.status_readouts.text()  # no camera, no quality
    window.acquisition.camera.camera = Camera()
    flags = {"General": ["ROI outside image"]}
    monkeypatch.setattr(window.acquisition, "quality_flags", lambda: flags)
    window.status_reports.refresh_quality()
    window.bars.refresh_bottom_bar()
    warning = "Quality problems: ROI outside image"
    assert window.bars.status_readouts.fit_segments[-1][0] == warning  # beside the fit
    assert warning not in window.bars.top_readouts.text()
    label = window.bars.status_readouts
    label.grab()  # painting finds out where each readout is
    rect = next(r for r, text in label._hover_areas if text.startswith("Measurement"))
    QTest.mouseClick(label, Qt.MouseButton.LeftButton, pos=rect.center())
    assert present(window.status_reports._readiness_dialog).isVisible()
    window.bar_controls.readout_places["quality"].set_and_trigger(BarPlacement.TOP)
    assert warning in window.bars.top_readouts.text()
    assert warning not in window.bars.status_readouts.text()
    window.bar_controls.readout_places["quality"].set_and_trigger(BarPlacement.BOTTOM)
    flags.clear()
    window.status_reports.refresh_quality()
    window.bars.refresh_bottom_bar()
    assert "Quality" not in window.bars.status_readouts.text()  # nothing to report


def test_bar_exposure_field_fits_and_keeps_its_width(window: "MainWindow"):
    window.camera_controls.exposure_selector.setEnabled(True)  # else it is hidden
    window.bars._place_bar_items()
    field = window.bars.status_exposure_selector
    slider = present(field.slider)
    for limits, logarithmic in (((-13.0, -1.0), False), ((0.02, 4000.0), True)):
        window.camera_manager._configure_exposure_display(
            "unit", limits, 1.0, logarithmic
        )
        run_events_for(0.2)  # the bar lays out its fields
        widths = set()
        for position in (0, 200, 257, 333, 500, 1000):
            slider.setValue(position)
            run_events_for(0.02)
            editor = field.widget.lineEdit()
            text_width = editor.fontMetrics().horizontalAdvance(editor.text())
            assert field.isVisible()
            assert editor.width() >= text_width + 8, editor.text()  # margins, cursor
            widths.add(field.widget.width())
        assert len(widths) == 1


def test_bottom_controls_font_marker_positions_and_fit_alignment(window: "MainWindow"):
    window.bar_controls.button_places["background"].set_and_trigger(BarPlacement.OFF)
    window.bar_controls.button_places["record"].set_and_trigger(BarPlacement.BOTTOM)
    window.bar_controls.button_places["exposure"].set_and_trigger(BarPlacement.BOTTOM)
    base = window.bars._bar_base_point_size
    window.bar_controls.bottom_font_size.set_and_trigger(base)
    exposure_width = window.bars.status_exposure_selector.width()
    window.bar_controls.bottom_font_size.set_and_trigger(2 * base)
    assert window.bars.status_exposure_selector.width() == round(2 * exposure_width)
    window.bar_controls.bottom_font_size.set_and_trigger(12)
    assert window.bars.status_bg_button.isHidden()
    assert not window.bars.status_record_button.isHidden()
    assert window.bars.status_readouts.font().pointSize() == 12
    assert not window.bars.status_snapshot_button.widget.icon().isNull()

    window.display_controls.show_x_checkbox.set_and_trigger(True)
    window.display_controls.show_circle_checkbox.set_and_trigger(True)
    window.bar_controls.readout_places["x_marker"].set_and_trigger(BarPlacement.BOTTOM)
    window.bar_controls.readout_places["circle_marker"].set_and_trigger(
        BarPlacement.BOTTOM
    )
    assert "X H/V" in window.bars.status_readouts.text()
    assert "O H/V" in window.bars.status_readouts.text()
    # the center of the pixel in column 20, like a beam measured there
    height = window.image_view.img_item.sceneBoundingRect().height()
    for marker in (window.image_view.x_marker, window.image_view.circle_marker):
        marker.set_center(20.5, 30.5, user_positioned=True)
        assert window.camera_views.marker_position(marker) == (20, height - 31)


def test_bar_readouts_stay_in_place_and_can_be_copied(
    qapp: QApplication, monkeypatch: pytest.MonkeyPatch
):
    from src.gui import bottom_bar

    label = bottom_bar.BottomReadoutLabel()
    label.resize(900, 24)

    def show(fit: str, power: str) -> list[int]:
        label.set_segments(
            [(f"Avg: {fit} µm", None, False, ""), ("Fit H: 5 µm", None, False, "")],
            [(f"Max: {power} %", None, False, ""), ("FPS: 30", None, False, "")],
        )
        label.grab()  # painting finds out where each readout is
        return [left for left, *_ in label._text_areas]

    now = 1000.0  # whole seconds: adding to the real time can round down
    monkeypatch.setattr(bottom_bar.time, "monotonic", lambda: now)
    places = show("1000", "-10.5")
    assert show("9.5", "7") == places
    for _ in range(2):  # the room shrinks once it was not needed for a while
        now += bottom_bar.KEEP_WIDTH_S
        shrunk = show("9.5", "7")
    assert shrunk[1] < places[1] and shrunk[2] > places[2]
    assert shrunk[3] == places[3]

    advance = label.fontMetrics().horizontalAdvance
    left = Qt.MouseButton.LeftButton
    number = QPoint(shrunk[0] + advance("Avg: 9"), 12)
    QTest.mouseDClick(label, left, pos=number)
    assert label.selected_text() == "9.5"
    show("12", "8")  # waits
    QTest.keyClick(label, Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier)
    assert qapp.clipboard().text() == "9.5" and "Avg: 9.5" in label.text()
    QTest.mouseClick(label, left, pos=number)
    assert not label.selected_text() and "Avg: 12 µm" in label.text()

    places = show("12", "8")
    QTest.mousePress(label, left, pos=QPoint(places[1], 12))
    QTest.mouseMove(label, QPoint(places[2] + advance("Max: 8"), 12))
    show("13", "9")
    QTest.mouseRelease(label, left, pos=QPoint(places[2] + advance("Max: 8"), 12))
    assert label.selected_text() == "Fit H: 5 µm  |  Max: 8"
    QTest.keyClick(label, Qt.Key.Key_Escape)
    assert "Max: 9 %" in label.text()


def test_text_positions_of_readouts_without_a_separator(qapp: QApplication):
    from src.gui.bottom_bar import BottomReadoutLabel

    label = BottomReadoutLabel()
    label.resize(900, 24)
    label.set_segments(
        [
            ("Fit:", None, False, ""),
            (" Err: 5 %", "#ff0000", True, ""),
            (" · Diam: 2 [px]", None, False, ""),
        ],
        [("FPS: 30", None, False, "")],
    )
    label.grab()
    assert label.text() == "Fit: Err: 5 % · Diam: 2 [px]  |  FPS: 30"
    for _left, text, start in label._text_areas:
        assert label.text()[start:].startswith(text)


def test_long_quality_note_leaves_room_for_the_frame_rates(
    window: "MainWindow", monkeypatch: pytest.MonkeyPatch
):
    window.state.last_status = Status(fps=30, mean_percent=12)
    label = window.bars.status_readouts
    window.bars.refresh_bottom_bar()
    places = [s[0] for s in label.general_segments]
    assert places[-1] == "FPS: 30"
    window.state.quality = ("Ellipse reaches the ROI edge " * 20, "details")
    window.bars.refresh_bottom_bar()
    assert [s[0] for s in label.general_segments] == places
    note = label.fit_segments[-1][0]
    assert note.startswith("Quality problems: ") and note.endswith("…")


def test_bottom_bar_hides_help_and_rates_before_message(
    window: "MainWindow", monkeypatch: pytest.MonkeyPatch
):
    window.sidebar.set_expanded_state(False)  # messages show only then
    for key in ("fit_x", "fit_y", "fit_average"):
        window.bar_controls.readout_places[key].set_and_trigger(BarPlacement.OFF)
    window.bars._on_message_changed("camera message")
    window.status_reports.on_status(Status(fps=45, max_percent=50))
    window.bar_controls.readout_places["frame_max"].set_and_trigger(BarPlacement.BOTTOM)
    assert "FPS:" in window.bars.status_readouts.text()
    assert not window.bars.status_help_button.isHidden()

    controls = sum(
        min(
            max(item.sizeHint().width(), item.minimumWidth()),
            item.maximumWidth(),
        )
        + 5
        for item in window.bars.status_controls.values()
        if not item.isHidden()
        and item is not window.bars.status_help_button
        and window.statusBar().isAncestorOf(item)
    )
    width_for_message = (
        controls + 40 + window.bars.status_message.sizeHint().width() + 5
    )
    labels = window.bars.status_readouts
    width_for_message += labels.segment_width([("Max: 50.0 %", None, False, "")])
    monkeypatch.setattr(window, "width", lambda: width_for_message)
    window.bars.refresh_bottom_bar()
    assert "FPS:" not in labels.text()
    assert window.bars.status_help_button.isHidden()
    assert not window.bars.status_message.isHidden()
    monkeypatch.setattr(window, "width", lambda: width_for_message - 10)
    window.bars.refresh_bottom_bar()
    assert window.bars.status_message.isHidden()
    # A second refresh at the same width must not flash hidden widgets.
    shown: list[bool] = []
    for widget in (window.bars.status_help_button, window.bars.status_message):
        monkeypatch.setattr(widget, "setVisible", shown.append)
    window.bars.refresh_bottom_bar()
    assert not any(shown)


@pytest.mark.parametrize(
    ("unit", "displayed", "native"),
    [
        ("µs", 0.120, 120.0),
        ("ms", 0.120, 0.120),
        ("OpenCV units", -6.0, -6.0),
    ],
)
def test_bottom_exposure_edits_the_camera_control(
    window: "MainWindow",
    unit: str,
    displayed: float,
    native: float,
):
    from cameras import Camera

    class ExposureCamera(Camera):
        exposure_unit = unit

        def exposure_limits(self):
            return (-10, 0) if unit == "OpenCV units" else (0.01, 1000)

    window.camera_manager.on_source_changed(ExposureCamera())
    bottom = window.bars.status_exposure_selector
    sidebar = window.camera_controls.exposure_selector
    display_unit = "OpenCV units" if unit == "OpenCV units" else "ms"
    assert not bottom.isHidden()
    assert present(sidebar.label).text() == f"Camera exposure [{display_unit}]"
    assert bottom.widget.suffix() == ""
    assert display_unit in bottom.toolTip()
    bottom.set_and_trigger(displayed)
    assert sidebar.get() == displayed
    assert window.settings.exposure == pytest.approx(native)
    sidebar.set_and_trigger(displayed / 2)
    assert bottom.get() == displayed / 2
    assert window.settings.exposure == pytest.approx(native / 2)


def test_bar_exposure_highlights_only_when_the_camera_has_room(window: "MainWindow"):
    from cameras import Camera

    class ExposureCamera(Camera):
        exposure_unit = "µs"

        def exposure_limits(self):
            return 100.0, 1000.0

    window.camera_manager.on_source_changed(ExposureCamera())
    field = window.bars.status_exposure_selector
    label = present(field.label)
    placement = window.bar_controls.button_places["exposure"]
    for bar in (BarPlacement.BOTTOM, BarPlacement.TOP):
        placement.set_and_trigger(bar)
        assert field.isVisible()
        for peak, exposure_ms, expected in (
            (4.9, 0.1, "↑"),
            (4.9, 1.0, ""),
            (5.0, 0.5, ""),
            (95.0, 0.5, ""),
            (95.1, 0.1, ""),
            (95.1, 1.0, "↓"),
            (None, 0.5, ""),
        ):
            window.status_reports.on_status(Status(max_percent=peak))
            field.set_and_trigger(exposure_ms)
            window.bars.refresh_bottom_bar()
            assert label.text() == ("Exp. " + expected).rstrip()
            assert bool(label.styleSheet()) == bool(expected)
            assert window.settings.exposure == pytest.approx(exposure_ms * 1000)

    window.status_reports.on_status(Status(max_percent=96.0))
    window.bars.refresh_bottom_bar()
    assert label.toolTip().startswith("Decrease exposure")
    field.set_and_trigger(0.1)
    assert not label.styleSheet()
    field.set_and_trigger(0.5)
    assert label.styleSheet()
    placement.set_and_trigger(BarPlacement.OFF)
    assert field.isHidden()
    assert not label.styleSheet()

    class UnknownRangeCamera(Camera):
        exposure_unit = "µs"

    placement.set_and_trigger(BarPlacement.BOTTOM)
    window.camera_manager.on_source_changed(UnknownRangeCamera())
    field.set_and_trigger(0.5)
    window.status_reports.on_status(Status(max_percent=99.0))
    window.bars.refresh_bottom_bar()
    assert not label.styleSheet()


def test_bottom_zoom_buttons_zoom_roi_or_view_and_hide_in_full(window: "MainWindow"):
    view = window.image_view
    window.resize(1400, 900)
    window.docks["full"].raise_()
    show_camera_image(window)
    window.display_controls.roi_mode_radio.set_and_trigger(0)  # ROI
    assert window.bar_controls.button_places["zoom"].get() == BarPlacement.TOP
    assert "zoom" in window.bars._update_bottom_controls()
    view.set_roi_rect((100, 80, 200, 160))
    window.camera_views.zoom_region(2.0)
    assert view.get_roi_rect() == (150, 120, 100, 80)  # same center
    window.camera_views.zoom_region(0.01)  # never past the image
    assert view.get_roi_rect() == (0, 0, 640, 512)
    window.display_controls.roi_mode_radio.set_and_trigger(2)  # Zoomed
    run_events_for(0.1)
    shown = view.visible_image_rect().width()
    window.camera_views.zoom_region(2.0)
    assert view.visible_image_rect().width() < shown
    window.display_controls.roi_mode_radio.set_and_trigger(1)  # Full
    assert "zoom" not in window.bars._update_bottom_controls()
    assert window.bars.status_zoom_controls.isHidden()


def test_center_on_peak_moves_the_roi_or_the_zoomed_view(window: "MainWindow"):
    view, mode = window.image_view, window.display_controls.roi_mode_radio
    window.resize(1400, 900)
    window.docks["full"].raise_()
    show_camera_image(window)
    places = window.bar_controls.button_places
    assert places["center_peak"].get() == BarPlacement.TOP
    window.camera_views.center_on_peak()  # no camera: nothing happens
    frame = np.zeros((512, 640), np.uint8)
    frame[300, 400] = 200
    window.shared.display_frame.set(frame)
    window.state.camera_image_shown = True

    mode.set_and_trigger(0)  # ROI
    assert "center_peak" in window.bars._update_bottom_controls()
    view.set_roi_rect((10, 20, 100, 80))
    window.bars.status_center_button.widget.click()
    assert view.get_roi_rect() == (350, 260, 100, 80)
    frame[300, 400], frame[5, 635] = 0, 200
    window.camera_views.center_on_peak()  # the ROI stays inside the image
    assert view.get_roi_rect() == (540, 0, 100, 80)

    mode.set_and_trigger(2)  # Zoomed
    run_events_for(0.1)
    frame[5, 635], frame[300, 400] = 0, 200
    view.zoom_by(5)
    window.camera_views.center_on_peak()
    center = view.visible_image_rect().center()
    assert (center.x(), center.y()) == pytest.approx((400.5, 300.5), abs=1)
    mode.set_and_trigger(1)  # Full
    assert "center_peak" not in window.bars._update_bottom_controls()


def test_zoom_buttons_glide_but_the_analyzed_region_is_the_end_at_once(
    window: "MainWindow", monkeypatch: pytest.MonkeyPatch
):
    view, views = window.image_view, window.camera_views
    window.resize(1400, 900)
    window.docks["full"].raise_()
    show_camera_image(window)
    window.display_controls.roi_mode_radio.set_and_trigger(2)  # Zoomed
    run_events_for(0.1)
    frame = np.zeros((512, 640), np.uint8)
    frame[300, 400] = 200
    window.shared.display_frame.set(frame)

    def steps() -> None:
        view.reset_zoom()
        views.zoom_region(2.0)
        views.zoom_region(1.5)  # again while the first zoom still moves
        views.center_on_peak()

    steps()  # without animation
    expected, scale = view.visible_image_rect(), view.transform().m11()
    view.reset_zoom()
    whole = view.transform().m11()
    monkeypatch.setattr("src.gui.image_view.animations_enabled", returns(True))
    steps()
    assert view.visible_image_rect() == expected and view.zoomed_in
    assert view.transform().m11() < scale  # the picture is still on its way
    run_events_for(0.4)
    assert view.visible_image_rect() == expected
    assert view.transform().m11() == scale
    views.zoom_region(0.01)
    view.reset_zoom()  # another change ends the movement
    run_events_for(0.3)
    assert view.transform().m11() == pytest.approx(whole)


def test_diagnostics_names_what_limits_the_frame_rate():
    from src.core.frame_timing import frame_rate_limit as _rate_limit

    assert _rate_limit((), ()) == "waiting for frames"
    assert _rate_limit((0.04, 0.04), (0.03, 0.03)).startswith("camera (30 of 40 ms")
    assert _rate_limit((0.04,), (0.001,)).startswith("processing")
    # frames already waiting when read: the camera delivers faster than we process
    waiting = (True,) * 6 + (False,) * 4
    assert _rate_limit((0.04,) * 10, (0.03,) * 10, waiting).startswith("processing")


def test_frame_rate_hover_suggests_what_to_change(window: "MainWindow"):
    window.docks["metrics"].raise_()
    run_events_for(0.1)
    window.state.last_status = Status(fps=20, fps_limit="camera (30 of 40 ms)")
    assert window.bars._speed_tips() == ""  # the camera limits: nothing to change here
    window.state.last_status = Status(fps=20, fps_limit="processing (60 %)")
    window.camera_controls.camera_avg_selector.set_and_trigger(5)
    tips = window.bars._speed_tips()
    assert "Metrics → Max redraw FPS" in tips and "average fewer frames" in tips
    assert "3D" not in tips  # only for what is in use


# --- Private helpers ---


def _rgb(color: QColor) -> tuple[int, int, int]:
    return color.red(), color.green(), color.blue()
