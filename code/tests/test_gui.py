"""Runs the real window with the simulated test video (no camera needed)."""

import sys
import time
from collections.abc import Callable
from functools import partial
from itertools import pairwise
from pathlib import Path
from typing import TYPE_CHECKING

import cv2
import numpy as np
import pyqtgraph as pg
import pytest
from PySide6.QtCore import (
    QCoreApplication,
    QEvent,
    QEventLoop,
    QLocale,
    QPoint,
    QPointF,
    QRectF,
    Qt,
    QTimer,
)
from PySide6.QtGui import (
    QAction,
    QColor,
    QImage,
    QMouseEvent,
    QPainter,
    QPalette,
    QPen,
    QPixmap,
    QStandardItemModel,
    QValidator,
    QWheelEvent,
)
from PySide6.QtTest import QSignalSpy, QTest
from PySide6.QtWidgets import (
    QApplication,
    QDockWidget,
    QLabel,
    QLayout,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QSplitter,
    QTabBar,
    QToolButton,
    QWidget,
)
from src import config
from src.analysis.processing import ColormapMode
from src.core.state import Status
from src.gui.bottom_bar import BOTTOM_BUTTONS, BOTTOM_READOUTS, BarPlacement
from src.gui.image_view import ImageView
from src.gui.sidebar.display import POWER_BAR_FILLS, RoiMode, StartZoom
from src.gui.widgets.choices import Checkbox, ChoiceHeader, SourceDropdown
from src.gui.widgets.level_bar import ColoredProgressBar
from src.gui.widgets.number_fields import FloatSelector, IntSelector
from src.gui.widgets.sidebar import CollapsibleSection
from src.gui.widgets.terminal import OutputTerminal
from src.gui.widgets.toolbar import ButtonsOrMenu, ScrollingRow

from tests.helpers import present, records, returns, save_values, saved_in

if TYPE_CHECKING:
    from src.gui.main_window import MainWindow
    from src.gui.panels import M2Panel
    from src.gui.plots import MetricsTimePlots


def run_events_for(seconds: float) -> None:
    loop = QEventLoop()
    QTimer.singleShot(int(seconds * 1000), loop.quit)
    loop.exec()


def without_fit_consumers(window: "MainWindow") -> None:
    """Hide the fit overlay and the fit readouts placed in the bars by default."""
    window.fit_controls.show_fit_checkbox.set_and_trigger(False)
    for key in ("fit_x", "fit_y", "fit_average"):
        window.bar_controls.readout_places[key].set_and_trigger(BarPlacement.OFF)


@pytest.fixture
def window(qapp: QApplication, tmp_path: Path):
    from src.gui.main_window import MainWindow

    win = MainWindow(open_profile=saved_in(tmp_path / "state"))
    win.show()
    assert win.display_controls.roi_mode_radio.get() == RoiMode.ZOOMED  # default
    win.display_controls.roi_mode_radio.set_and_trigger(RoiMode.ROI)  # most tests
    try:
        yield win
    finally:
        win.close()
        # Flush queued callbacks while the window still exists. Each closed window
        # otherwise keeps thousands of Qt widgets until the test process exits.
        qapp.processEvents()
        for plot in win.findChildren(pg.PlotWidget):
            # pyqtgraph owns both menus outside the window's widget tree.
            item = plot.getPlotItem()
            if item is None:
                continue
            for menu in (plot.getViewBox().menu, item.ctrlMenu):
                if menu is not None:
                    menu.deleteLater()
        win.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_window_leaves_the_icon_to_pyapp(
    monkeypatch: pytest.MonkeyPatch, qapp: QApplication, tmp_path: Path
):
    from unittest.mock import Mock

    from src.gui.main_window import MainWindow

    launcher_icon = Path(__file__).resolve().parents[1] / "pyapp" / "icons" / "icon.ico"
    assert launcher_icon.is_file()
    monkeypatch.setenv("ICON_PATH", str(launcher_icon))
    set_icon = Mock()
    monkeypatch.setattr(MainWindow, "setWindowIcon", set_icon)
    window = MainWindow(open_profile=saved_in(tmp_path / "state"))
    try:
        set_icon.assert_not_called()
    finally:
        window.close()


def test_simulated_source_runs_with_fit(window: "MainWindow"):
    window.resize(3200, window.height())  # room for every readout
    window.advanced_controls.simulated_beam_checkbox.set_and_trigger(True)
    window.bar_controls.readout_places["fit_minor"].set_and_trigger(BarPlacement.BOTTOM)
    window.docks["profile"].raise_()
    deadline = time.monotonic() + 15.0
    while window._last_status.fit_summary is None and time.monotonic() < deadline:
        run_events_for(0.1)
    assert window.acquisition.camera.connected
    assert window.windowTitle() == f"{config.APP_NAME}   [NOT A REAL CAMERA]"
    assert window.shared.fit_result.get() is not None
    label = window.status_readouts
    hover = "\n".join(s[3] for s in label.fit_segments + label.general_segments)
    assert "Fit error" in hover
    assert "Limited by camera" in hover  # paced
    assert window.status_readouts.text()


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


def test_display_modes_show_a_banner_and_copies_on_top_of_the_sidebar(
    window: "MainWindow",
):
    banner = window.mode_banner
    active = window.active_modes.section
    assert banner.isHidden() and active.isHidden()
    window.camera_controls.two_photon_checkbox.set_and_trigger(True)
    window.display_controls.log_colors_checkbox.set_and_trigger(True)
    assert window.settings.two_photon_correction and window.settings.colormap_log
    assert (
        banner.isVisible() and "TWO-PHOTON" in banner.text() and "LOG" in banner.text()
    )
    banner_bottom = banner.mapTo(window, QPoint(0, banner.height())).y()
    assert banner_bottom <= window.workspace.mapTo(window, QPoint()).y()  # above
    content = present(window.sidebar.widget())
    assert active.isVisible()
    assert active.y() < window.recent_settings.section.y()  # first in the sidebar
    copies = [box for box in active.findChildren(Checkbox) if not box.isHidden()]
    assert len(copies) == 2 and all(box.get() for box in copies)
    copies[0].widget.click()  # unticking a copy switches the mode off
    assert not window.settings.two_photon_correction
    assert "TWO-PHOTON" not in banner.text() and banner.isVisible()
    window.display_controls.log_colors_checkbox.set_and_trigger(False)
    assert banner.isHidden() and active.isHidden()
    assert content.isAncestorOf(active)


def test_report_button_disabled_without_launcher(window: "MainWindow"):
    button = window.advanced_controls.report_button
    assert not button.widget.isEnabled()
    assert "PyApp" in button.toolTip()


def test_power_warning_banner_and_label(window: "MainWindow"):
    sidebar_before = window.sidebar.column.mapTo(window, QPoint())
    window._on_status(Status(max_percent=100.0))
    assert window.get_banner_showing_state()
    assert present(window.centralWidget()).autoFillBackground()
    window._on_status(Status(max_percent=120.0))
    assert window.get_banner_showing_state()
    present(present(window.centralWidget()).layout()).activate()
    assert (
        window.top_banner.geometry().bottom()
        <= window.workspace.mapTo(present(window.centralWidget()), QPoint()).y()
    )
    # above the image only: the sidebar stays where it was and stays clickable
    assert window.sidebar.column.mapTo(window, QPoint()) == sidebar_before
    banner_left = window.top_banner.mapTo(window, QPoint()).x()
    assert banner_left >= sidebar_before.x() + window.sidebar.column.width()
    assert window.power_label.text() == "120.0"  # real value, bar stops at 100 %
    assert window.power_bar.get_fill_percent() == 100.0
    window._on_status(Status(max_percent=50.0))
    assert not present(window.centralWidget()).autoFillBackground()
    assert window.get_banner_showing_state()  # kept: the signal may come back
    window._on_status(Status(max_percent=120.0))
    window._on_status(Status(max_percent=50.0))
    run_events_for(config.BANNER_HOLD_S * 0.6)
    assert window.get_banner_showing_state()  # the dip restarted the wait
    run_events_for(config.BANNER_HOLD_S * 0.6)
    assert not window.get_banner_showing_state()


def test_power_warning_toggle_confirms_and_restores_per_camera(
    window: "MainWindow", tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    from cameras import Camera
    from src.core.saving import load_camera_limits

    monkeypatch.setattr(config, "CAMERA_DATA_DIR", tmp_path)
    camera, other, reconnected = Camera(), Camera(), Camera()
    camera.serial_number = reconnected.serial_number = "first"
    other.serial_number = "second"
    window._on_source_changed(camera)
    checkbox = window.advanced_controls.disable_power_warning_checkbox
    window._on_status(Status(max_percent=110.0))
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
    assert window.power_label.text() == "110.0"
    window.settings.source = "first"
    window._on_connection_lost("first")
    assert window.get_banner_showing_state()
    assert "CAMERA DISCONNECTED" in window.top_banner.text()

    load_camera_limits(other)
    window._on_source_changed(other)
    assert not checkbox.get() and window.mode_banner.isHidden()
    load_camera_limits(reconnected)
    window._on_source_changed(reconnected)
    assert checkbox.get() and window.mode_banner.isVisible()
    window._on_status(Status(max_percent=110.0))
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
    monkeypatch.setattr(window, "_show_tray_message", records(notices))
    window.signals.power_saturated.emit(100)
    assert alerts == [(window, 6000)] and not notices  # off by default
    window.advanced_controls.power_notification_checkbox.set_and_trigger(True)
    window.signals.power_saturated.emit(100)
    assert "100.0 %" in str(notices[0][1])


def test_gold_power_arrow_is_only_a_reminder_and_palette_keeps_raw_fill(
    window: "MainWindow", monkeypatch: pytest.MonkeyPatch
):
    from cameras import Camera

    camera = Camera()
    window._camera = camera
    monkeypatch.setattr("src.gui.main_window.save_camera_limits", returns(None))
    window._load_camera_limits(camera)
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
    window._on_status(Status(max_percent=75))
    assert not window.get_banner_showing_state()

    window.display_controls.power_bar_colormap.set_and_trigger(POWER_BAR_FILLS[0])
    window._on_status(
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
    window._on_status(status)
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
    window._on_status(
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


@pytest.mark.parametrize("roi_width, roi_height", [(920, 600), (60, 36)])
def test_roi_grid_lines_survive_pixmap_scaling(
    window: "MainWindow", roi_width: int, roi_height: int
):
    window.roi_view_image.setFixedSize(297, 203)
    window.display_controls.roi_same_cmap_checkbox.set(True)
    window._set_grid_lines(5)
    window.display_controls.edge_numbers_checkbox.set_and_trigger(False)
    window.settings.shown_contours = frozenset()
    window.settings.roi_rect = (5, 9, roi_width, roi_height)
    for marker in window.image_view.markers:
        marker.hide()
    rgb = np.zeros((roi_height + 9, roi_width + 5, 3), dtype=np.uint8)
    window._update_roi_view(rgb)

    image = window.roi_view_image.pixmap().toImage()
    spacing = image.width() / 6
    for extent, sample in (
        (image.width(), partial(_red_at_row, image, 0)),
        (image.height(), partial(_red_at_column, image, 0)),
    ):
        lines = [position for position in range(extent) if sample(position) > 0]
        expected = [i * spacing for i in range(1, 6) if i * spacing < extent]
        assert lines == pytest.approx(expected, abs=1)
    assert not rgb.any()


@pytest.mark.parametrize("same_colors", [False, True])
def test_roi_fit_strokes_scale_with_display_size_without_baked_overlay(
    qapp: QApplication, same_colors: bool
):
    from src.core.state import Settings, SharedData
    from src.gui.roi_view import RoiView

    # A live window's acquisition thread can clear the injected frame and fit
    # while it resets the display on startup.
    settings = Settings(
        roi_rect=(10, 10, 120, 120),
        colormap="Gray",
        fit_enabled=True,
        show_fit=False,
        show_fit_major=True,
        show_fit_center=True,
        shown_contours=frozenset(),
    )
    shared = SharedData()
    shared.fit_result.set((1, 69.5, 69.5, 70, 40, 0, 0, 0))
    shared.display_frame.set(np.zeros((140, 140), dtype=np.uint16))
    rgb = np.full((140, 140, 3), 70, dtype=np.uint8)
    view = RoiView(settings, shared, ImageView(QPixmap(140, 140)))
    view.ensurePolished()

    def stroke_width(size: int) -> int:
        view.setFixedSize(size, size)
        view.update_view(
            rgb, same_colors=same_colors, grid_lines=0, edge_numbers=False, ruler=False
        )
        image = view.pixmap().toImage()
        assert image.size() == view.contentsRect().size()
        assert image.pixelColor(0, 0).red() == 0
        assert (
            image.pixelColor(image.width() // 2, int(image.height() * 0.48)).red()
            == 255
        )
        x = image.width() // 3
        return sum(image.pixelColor(x, y).red() == 255 for y in range(image.height()))

    assert stroke_width(240) == 1
    assert stroke_width(720) > 1
    assert np.all(rgb == 70)


def test_top_bar_shows_what_is_placed_there_and_hides_when_empty(
    window: "MainWindow",
):
    controls = window.bar_controls
    for key in BOTTOM_READOUTS:
        controls.readout_places[key].set_and_trigger(BarPlacement.OFF)
    for key in BOTTOM_BUTTONS:
        controls.button_places[key].set_and_trigger(BarPlacement.BOTTOM)
    run_events_for(0.05)
    assert window.top_bar.isHidden()

    controls.readout_places["fps"].set_and_trigger(BarPlacement.TOP)
    run_events_for(0.05)
    assert window.top_bar.isVisible() and "FPS" in window.top_readouts.text()
    # full width, above the sidebar
    top_bottom = window.top_bar.mapTo(window, QPoint(0, window.top_bar.height())).y()
    assert top_bottom <= window.sidebar.column.mapTo(window, QPoint()).y()
    assert window.top_bar.width() > window.workspace.width()
    assert "FPS" not in window.status_readouts.text()

    controls.button_places["snapshot"].set_and_trigger(BarPlacement.TOP)
    snapshot = window.status_snapshot_button
    assert window.top_bar.isAncestorOf(snapshot) and snapshot.isVisible()
    width = snapshot.widget.width()
    controls.top_font_size.set_and_trigger(2 * window._bar_base_point_size)
    assert window.top_readouts.font().pointSize() == 2 * window._bar_base_point_size
    assert snapshot.widget.width() > width  # the button grows with its bar's font
    assert (
        window.status_readouts.font().pointSize()
        != window.top_readouts.font().pointSize()
    )

    controls.button_places["snapshot"].set_and_trigger(BarPlacement.BOTTOM)
    assert window.statusBar().isAncestorOf(snapshot)
    controls.readout_places["fps"].set_and_trigger(BarPlacement.OFF)
    run_events_for(0.05)
    assert window.top_bar.isHidden()


def test_gui_state_round_trip(qapp: QApplication, tmp_path: Path):
    from src.gui.main_window import MainWindow

    path = tmp_path / "state"
    first = MainWindow(open_profile=saved_in(path))
    first.show()
    run_events_for(0.2)
    first.display_controls.grid_lines_selector.set(3)
    first.display_controls.crosshair_checkboxes["centroid"].set(True)
    first.fit_controls.fit_guides[0].set_and_trigger(True)
    first.metrics_controls.normalize_d80.set_and_trigger(True)
    first.workspace.removeDockWidget(first.docks["profile_max"])
    first.fit_controls.symmetric_fit_checkbox.set_and_trigger(True)
    first.fit_controls.fit_center_outside_roi.set_and_trigger(False)
    first.fit_controls.fit_width_larger_than_roi.set_and_trigger(False)
    first.fit_controls.fit_width_fields[0].set_and_trigger(13)
    first._set_pixel_size(2.0)
    first.fit_controls.fit_width_unit.set_and_trigger("µm")
    first.fit_controls.fit_width_um_fields[1].set_and_trigger(50)
    first.bar_controls.rate.set_and_trigger(2.5)
    first.fit_controls.analysis_avg_selector.set_and_trigger(5)
    first.metrics_controls.metrics_avg_selector.set_and_trigger(17)
    first.roi_metrics_plot_widget.show_x_axis.set_and_trigger(True)
    first.roi_metrics_plot_widget.background_history.set_and_trigger(True)
    first.bar_controls.messages.set_and_trigger(BarPlacement.OFF)
    first.bar_controls.readout_places["fit_error"].set_and_trigger(BarPlacement.OFF)
    first.fit_controls.fit_error_fields[0].set_and_trigger(3)
    first.height_map_panel.height_locks[0].setChecked(True)
    first.height_map_panel.height_fields[0].widget.setValue(-5)
    present(first.status_digital_gain_selector.slider).setValue(35)
    gain = first.status_digital_gain_selector.get()
    assert gain > 1
    assert (
        first.display_controls.digital_gain_selector.get()
        == first.settings.digital_gain
        == gain
    )
    for value in (0.1, 250):  # beyond the slider
        first.display_controls.digital_gain_selector.widget.setValue(value)
        assert first.settings.digital_gain == value
        assert first.status_digital_gain_selector.get() == value
    first.display_controls.digital_gain_selector.widget.setValue(1)
    QTest.keyClick(
        present(first.display_controls.digital_gain_selector.slider), Qt.Key.Key_Right
    )
    gain = first.display_controls.digital_gain_selector.get()
    assert gain == 1.02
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
    first.docks["metrics"].raise_()
    first.metrics_controls.metric_checkboxes["peak_x"].set_and_trigger(True)
    first.metrics_controls.metric_checkboxes["peak_y"].set_and_trigger(False)
    metrics = first.roi_metrics_plot_widget
    for key in ("peak_x", "peak_y"):
        metrics.plot_area.removeDockWidget(
            metrics.plot_docks[metrics.position_plots[key]]
        )
    first.display_controls.show_circle_checkbox.set_and_trigger(True)
    first.image_view.circle_marker.set_center(114, 97, user_positioned=True)
    splitter = first.findChild(QSplitter, "sidebar_messages_splitter")
    assert splitter is not None
    splitter.setSizes([450, 280])
    output_height = splitter.sizes()[1]
    first.close()

    second = MainWindow(open_profile=saved_in(path))
    second.show()
    run_events_for(0.2)
    assert second.display_controls.grid_lines_selector.get() == 3
    assert second.display_controls.crosshair_checkboxes["centroid"].get()
    assert second.settings.crosshair_centroid
    assert second.settings.show_fit_minor
    assert second.metrics_controls.normalize_d80.get()
    assert (
        second.workspace.dockWidgetArea(second.docks["profile_max"])
        != Qt.DockWidgetArea.NoDockWidgetArea
    )
    assert second.settings.symmetric_fit
    assert not second.settings.fit_center_outside_roi
    assert not second.settings.fit_width_larger_than_roi
    assert second.settings.fit_width_limits_px == (13, None)
    assert second.settings.fit_width_limit_unit == "µm"
    assert second.settings.fit_width_limits_um == (None, 50)
    assert not second.fit_controls.fit_width_um_fields[1].isEnabled()
    assert second.bar_controls.rate.get() == 2.5
    assert second.settings.analysis_average_frames == 5
    assert second.settings.metrics_average_frames == 17
    assert second.roi_metrics_plot_widget.show_x_axis.get()
    assert second.settings.metrics_in_background
    assert (
        second.bar_controls.messages.get() == BarPlacement.OFF
        and second.status_message.isHidden()
    )
    assert second.bar_controls.readout_places["fit_error"].get() == BarPlacement.OFF
    assert second.fit_controls.error_thresholds == (3, 10, 15)
    assert second.height_map_panel.get_saved_state() == [-5.0, None]
    assert second.height_map_panel.height_locks[0].isChecked()
    assert (
        second.status_digital_gain_selector.get()
        == second.display_controls.digital_gain_selector.get()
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
    assert not second.docks["profile"].isHidden()
    assert second.docks["profile"] in second.workspace.tabifiedDockWidgets(
        second.docks["full"]
    )
    assert second.display_controls.show_circle_checkbox.get()
    center = second.image_view.circle_marker.center_in_image()
    assert (center.x(), center.y()) == (114, 97)
    metrics = second.roi_metrics_plot_widget
    peak_x = metrics.plot_docks[metrics.position_plots["peak_x"]]
    peak_y = metrics.plot_docks[metrics.position_plots["peak_y"]]
    assert (
        metrics.plot_area.dockWidgetArea(peak_x) != Qt.DockWidgetArea.NoDockWidgetArea
    )
    assert not peak_x.isHidden()
    assert peak_y.isHidden()
    splitter = second.findChild(QSplitter, "sidebar_messages_splitter")
    assert splitter is not None
    assert splitter.sizes()[1] == pytest.approx(output_height, abs=15)
    second.close()


def test_progress_bar_clamps(qapp: QApplication):
    bar = ColoredProgressBar(min_val=0.0, max_val=100.0)
    bar.set(130)
    assert bar.get_fill_percent() == 100.0 and bar.get() == 130.0


def test_source_dropdown(qapp: QApplication):
    selected = []
    dropdown = SourceDropdown(lambda: [("a", "Camera A")], on_change=selected.append)
    dropdown.set("a")
    assert dropdown.widget.currentText() == "Camera A"
    dropdown.trigger()
    dropdown.trigger()
    assert selected == ["a"]


def test_open_source_list_keeps_all_entries_without_the_selected_camera(
    window: "MainWindow", monkeypatch: pytest.MonkeyPatch
):
    from cameras import Source

    monkeypatch.setattr(
        "src.gui.main_window.list_sources",
        lambda all_installs=False, include_alternate_backends=False: [
            Source("video:0", "Webcam", "0"),
            Source("video:1", "Integrated Camera", "1", integrated=True),
        ],
    )
    run_events_for(0.5)  # the copies are rebuilt once after the start
    original = window.camera_controls.source_dropdown
    copy = next(
        dropdown
        for dropdown in window.findChildren(SourceDropdown)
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


def test_terminal_shows_log_messages_with_level_prefix_and_color(qapp: QApplication):
    import logging

    from src.core.log import PROBLEM

    terminal = OutputTerminal(copy_prints_to_log=False)
    messages: list[str] = []
    terminal.message_changed.connect(messages.append)
    log = logging.getLogger("test_terminal")
    log.log(PROBLEM, "Take a background first")
    log.error("Disk full")
    log.info("Saved")
    qapp.processEvents()
    html = terminal.widget.toHtml()
    assert "[Problem] Take a background first" in html and "[Error] Disk full" in html
    assert "#f5a524" in html and "#e5484d" in html  # problem orange, error red
    assert messages[-1] == "Saved"
    terminal.close()  # stops showing messages
    log.error("after close")
    qapp.processEvents()
    assert "after close" not in terminal.widget.toHtml()


def test_full_terminal_drops_old_lines_in_blocks(qapp: QApplication):
    terminal = OutputTerminal(copy_prints_to_log=False, max_history=100)
    document = terminal.widget.document()
    counts = []
    for number in range(130):
        terminal.log(f"line {number}")
        qapp.processEvents()
        counts.append(document.blockCount())
    assert max(counts) <= 100  # each removal is slow: once per 10 lines, not per line
    assert sum(b < a for a, b in pairwise(counts)) <= 4
    text = terminal.widget.toPlainText()
    assert text.endswith("line 129") and "line 0\n" not in text
    terminal.close()


def test_terminal_uses_pyapp_print_affixes(
    qapp: QApplication, monkeypatch: pytest.MonkeyPatch
):
    import logging
    import re
    from io import StringIO

    runtime = (
        Path(__file__).resolve().parents[1]
        / "pyapp"
        / "DONT_CHANGE"
        / "scripts"
        / "runtime"
    )
    monkeypatch.syspath_prepend(str(runtime))
    from pyapp.DONT_CHANGE.scripts.runtime.script_wrapper import PipeSplitter

    console = StringIO()
    log_file = StringIO()
    stdout = PipeSplitter(
        console,
        log_file,
        print_timestamp_format="%Y | ",
        print_postfix=" <done & ready>",
        log_print_postfix=" [log]",
    )
    monkeypatch.setattr(sys, "stdout", stdout)
    terminal = OutputTerminal()
    try:
        print("first\nsecond")
        logging.getLogger("test_terminal").warning("camera warning")
        print("fragment", end="")
        terminal.log("<b>GUI-only notice</b>")
        qapp.processEvents()

        text = terminal.widget.toPlainText()
        for message in ("first", "second", "[Warning] camera warning"):
            expected = rf"\d{{4}} \| {re.escape(message)} <done & ready>"
            assert re.search(expected, text)
            assert re.search(expected, console.getvalue())
            assert f"{message} [log]" in log_file.getvalue()
        assert "fragment <done & ready>" not in text
        assert "GUI-only notice <done & ready>" not in text
        assert text.count("<done & ready>") == 3
        assert "#f5a524" in terminal.widget.toHtml()
    finally:
        terminal.close()


def test_terminal_print_hook_can_be_found_like_the_builtin(qapp: QApplication):
    # Numba's import resolves builtins.print by module and name (in-thread fit fallback)
    import builtins

    terminal = OutputTerminal(copy_prints_to_log=True)
    try:
        hook = builtins.print
        assert hook is terminal._print_hook
        assert getattr(sys.modules[hook.__module__], hook.__name__) is hook
    finally:
        terminal.close()


def test_terminal_colors_errors(qapp: QApplication):
    terminal = OutputTerminal(copy_prints_to_log=False)
    assert terminal._auto_color("[Error] boom")
    assert terminal._auto_color('  File "x.py"')  # traceback continues
    assert terminal._auto_color("all good") is None
    assert terminal._auto_color("[Warning] hot")


def test_dead_pixel_ctrl_click_maps_to_raw(
    window: "MainWindow", tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    from src import config

    monkeypatch.setattr(config, "CAMERA_DATA_DIR", tmp_path)
    window.advanced_controls.simulated_beam_checkbox.set_and_trigger(True)
    run_events_for(1.0)
    window.dead_pixel_controls.toggle_pixel(10, 20)  # x, y in the shown image
    assert (20, 10) in present(window._camera).dead_pixels
    window.dead_pixel_controls.toggle_pixel(10, 20)
    assert (20, 10) not in present(window._camera).dead_pixels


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
    save_background_image(background, present(window._camera))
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
    assert present(window._camera).dead_pixels == ((4, 3),)

    monkeypatch.setattr(QMessageBox, "question", answer(QMessageBox.StandardButton.Yes))
    window.dead_pixel_controls.detect()
    assert present(window._camera).dead_pixels == ((4, 3), (20, 10))
    window.dead_pixel_controls.clear()
    assert present(window._camera).dead_pixels == ()
    window.dead_pixel_controls.undo_dead_button.widget.click()
    assert present(window._camera).dead_pixels == ((4, 3), (20, 10))
    window.dead_pixel_controls.undo_dead_button.widget.click()
    assert present(window._camera).dead_pixels == ((4, 3),)
    window.dead_pixel_controls.undo_dead_button.widget.click()
    assert present(window._camera).dead_pixels == ()
    assert not window.dead_pixel_controls.undo_dead_button.isEnabled()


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
    assert all(present(window._camera).description not in text for text in labels)
    assert not window.status_message.text().startswith("Connected to ")
    for key in ("peak_x", "peak_y"):
        plot = window.roi_metrics_plot_widget.position_plots[key]
        _, peaks = plot.curve.getData()
        assert len(present(peaks))
    assert not window.settings.image_shown  # Metrics in front: no coloring
    assert "FPS:" in window.status_readouts.text()
    window.sidebar.verticalScrollBar().setValue(
        window.sidebar.verticalScrollBar().maximum()
    )
    assert present(window.output_terminal).isVisible()
    assert not window.sidebar.isAncestorOf(present(window.output_terminal))
    print("Latest camera message")
    run_events_for(0.1)
    assert window.status_message.text() == "Latest camera message"
    assert window.status_message.toolTip() == "Latest camera message"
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
    assert window._last_status.peak_hold_percent is not None
    message = window.status_message.text()
    window._reset_peak_hold()
    assert window.acquisition._peak_hold is None
    assert window.status_message.text() == message


def test_feedback_uses_only_launcher_with_camera_context(
    monkeypatch: pytest.MonkeyPatch,
):
    from unittest.mock import Mock

    import pyapp_api
    from PySide6.QtGui import QDesktopServices
    from src.gui import feedback

    report = Mock(return_value=True)
    browser = Mock(return_value=True)
    monkeypatch.setattr(pyapp_api, "report_issue", report)
    monkeypatch.setattr(pyapp_api, "launched", returns(True))
    monkeypatch.setattr(QDesktopServices, "openUrl", browser)
    assert feedback.open_issue_page("USB", "Test Camera")
    report.assert_called_once_with(
        kind="either", extra={"Camera": "Test Camera", "Backend": "USB"}, attach=None
    )
    browser.assert_not_called()
    report.return_value = False
    assert not feedback.open_issue_page(None)
    browser.assert_not_called()


def test_completed_long_term_run_links_to_saved_data(
    window: "MainWindow", tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    notices: list[tuple[object, ...]] = []
    monkeypatch.setattr(config, "CAPTURES_DIR", tmp_path)
    monkeypatch.setattr("src.gui.panels.notify_saved", records(notices))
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


def test_keep_awake_until_recording_flush_and_snapshot_finish(
    window: "MainWindow", tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    calls: list[bool] = []
    monkeypatch.setattr("src.gui.main_window.set_windows_awake", calls.append)
    monkeypatch.setattr(config, "CAPTURES_DIR", tmp_path)
    window.advanced_controls.simulated_beam_checkbox.set_and_trigger(True)
    deadline = time.monotonic() + 5
    while not window.acquisition.camera.connected and time.monotonic() < deadline:
        run_events_for(0.1)
    assert window.acquisition.camera.connected
    window.save_controls.screenshot_checkbox.set(False)
    window.save_controls.snapshot_seconds_selector.set(0.5)
    window._on_record_click()
    window._on_snapshot_click()
    assert calls == [True]
    window._on_record_click()
    assert window.settings.capture_active
    window.settings.window_minimized = True
    deadline = time.monotonic() + 30  # the fit process starts first
    while window.settings.capture_active and time.monotonic() < deadline:
        run_events_for(0.1)
    assert calls == [True, False]
    assert list((tmp_path / "snapshots").glob("*.tif"))


def test_keep_awake_for_stability_without_camera_frames(
    window: "MainWindow", monkeypatch: pytest.MonkeyPatch
):
    without_fit_consumers(window)  # only the run needs the fit
    calls: list[bool] = []
    monkeypatch.setattr("src.gui.main_window.set_windows_awake", calls.append)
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


def test_always_awake_outlasts_a_capture_and_ends_with_the_window(
    window: "MainWindow", monkeypatch: pytest.MonkeyPatch
):
    calls: list[bool] = []
    monkeypatch.setattr("src.gui.main_window.set_windows_awake", calls.append)
    checkbox = window.advanced_controls.always_awake_checkbox
    assert not checkbox.get()  # off by default
    checkbox.set_and_trigger(True)
    assert calls == [True] and not window.settings.capture_active
    window._set_operation_active("recording", True)
    assert window.settings.capture_active
    window._set_operation_active("recording", False)
    assert calls == [True] and not window.settings.capture_active
    window.close()
    assert calls == [True, False]


def test_plots_are_made_when_their_tab_is_first_shown(
    qapp: QApplication, tmp_path: Path
):
    from src.gui.main_window import MainWindow
    from src.gui.plots import LazyPlotPanel

    def made(win: "MainWindow") -> set[str]:
        panels = {key: dock.widget() for key, dock in win.docks.items()}
        return {
            key
            for key, panel in panels.items()
            if isinstance(panel, LazyPlotPanel) and panel._plots_built
        }

    def start() -> "MainWindow":
        win = MainWindow(open_profile=saved_in(tmp_path / "state"))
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
    panel.run.start(60)
    for i in range(3):
        panel.run.add(panel.run.start_time + i, {"max": 50.0 + i})
    panel.refresh()
    assert "Peak power" in panel.stats_label.text()  # needs no plots
    assert not panel._plots_built
    window.docks["stability"].raise_()
    run_events_for(0.1)
    assert panel._plots_built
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
    window._set_pixel_size(None)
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


def test_second_moments_and_height_map(window: "MainWindow"):
    window.bar_controls.readout_places["d4s_average"].set_and_trigger(BarPlacement.OFF)
    window.advanced_controls.simulated_beam_checkbox.set_and_trigger(True)
    window.bar_controls.readout_places["d4s_major"].set_and_trigger(BarPlacement.BOTTOM)
    window.bar_controls.readout_places["d80"].set_and_trigger(BarPlacement.BOTTOM)
    window.docks["height_map"].raise_()
    deadline = time.monotonic() + 30  # a busy computer connects and measures slowly
    while (
        not all(size in window.status_readouts.text() for size in ("D4σ", "D80"))
        and time.monotonic() < deadline
    ):
        run_events_for(0.1)
    assert "D4σ" in window.status_readouts.text()
    assert "D80" in window.status_readouts.text()
    window.bar_controls.readout_places["d4s_major"].set_and_trigger(BarPlacement.OFF)
    window.bar_controls.readout_places["d80"].set_and_trigger(BarPlacement.OFF)
    run_events_for(0.3)
    assert not window.settings.bottom_size_readouts
    assert not window.shared.beam_sizes.get()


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
    window._update_profile_plots(window.profile_panels.keys())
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
    from src.core.acquisition import METRIC_KEYS, POSITION_KEYS, SIZE_KEYS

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


def test_new_camera_type_starts_at_minimum_exposure(
    window: "MainWindow", monkeypatch: pytest.MonkeyPatch
):
    from cameras.simulated import SimulatedBeamCamera

    monkeypatch.setattr(SimulatedBeamCamera, "exposure_unit", "µs", raising=False)
    monkeypatch.setattr(SimulatedBeamCamera, "set_exposure", returns(None))
    monkeypatch.setattr(SimulatedBeamCamera, "exposure_limits", returns((4.0, 30000.0)))
    camera = SimulatedBeamCamera()
    window._camera = camera
    window._load_camera_settings(camera)
    assert window.settings.exposure == 4.0
    assert window.camera_controls.exposure_selector.get() == 0.004
    # remembered: the next time the stored value wins over the minimum
    window.camera_controls.exposure_selector.set_and_trigger(0.010)
    window._load_camera_settings(camera)
    assert window.settings.exposure == 10.0


def test_picking_a_camera_ends_the_simulation(window: "MainWindow"):
    from cameras.simulated import SIMULATED_KEY

    assert SIMULATED_KEY not in dict(window._source_entries())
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
    assert SIMULATED_KEY in dict(window._source_entries())
    assert window.camera_controls.source_dropdown.isEnabled()
    window.advanced_controls.simulated_beam_checkbox.set_and_trigger(False)
    assert (
        window.settings.source
        == window.camera_controls.source_dropdown.get()
        == "video:7"
    )
    assert SIMULATED_KEY not in dict(window._source_entries())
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
        "src.gui.main_window.list_sources",
        lambda all_installs=False, include_alternate_backends=False: sources.copy(),
    )
    assert not window.advanced_controls.hide_integrated_camera.get()  # shown by default
    window.advanced_controls.hide_integrated_camera.set_and_trigger(True)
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
    ]
    window.advanced_controls.hide_integrated_camera.set_and_trigger(False)
    assert window._source_entries()[-1][0] == "video:0"
    window.settings.source = window.acquisition.camera.source = ""


@pytest.mark.parametrize(
    ("saved", "restored"),
    [("Default", "Default"), ("Retired palette", "Default"), ("Jet", "Jet")],
)
def test_colormap_saved_selection_is_restored(
    qapp: QApplication, tmp_path: Path, saved: str, restored: str
):
    from src.gui.main_window import MainWindow

    path = tmp_path / "state"
    save_values(path, {"value/colormap": saved})

    window = MainWindow(open_profile=saved_in(path))
    try:
        run_events_for(0.02)  # GUI state is restored on the next event-loop turn
        assert window.display_controls.colormap_dropdown.get() == restored
        assert window.settings.colormap == restored
    finally:
        window.close()


def test_colormap_preview_restores_selection_and_recency_requires_dwell(
    window: "MainWindow",
):
    combo = window.display_controls.colormap_dropdown.widget
    assert combo.itemText(0) == "Default"
    assert window._colormap_entries().count("Default") == 1
    timer = window._colormap_history_timer
    assert timer.interval() == 600_000

    combo.setCurrentText("Turbo")
    assert timer.isActive()
    assert window._recent_colormaps == []
    timer.timeout.emit()
    combo.setCurrentText("Gray")
    timer.timeout.emit()
    assert window._colormap_entries()[:3] == ["Default", "Gray", "Turbo"]

    combo.showPopup()
    QTest.keyClick(combo.view(), Qt.Key.Key_Down)
    assert window.settings.colormap == combo.itemText(combo.currentIndex() + 1)
    assert window.settings.colormap != "Gray"
    assert not timer.isActive()
    QTest.keyClick(combo.view(), Qt.Key.Key_Escape)
    run_events_for(0.05)
    assert window.settings.colormap == "Gray"
    assert window.gui_state.value("display/recent_colormaps", type=list) == [
        "Gray",
        "Turbo",
    ]


def test_new_pointgrey_starts_at_minimum_exposure_and_zero_gain(
    window: "MainWindow",
    monkeypatch: pytest.MonkeyPatch,
):
    from cameras.flir_pointgrey.camera import PointGreyCamera

    camera = PointGreyCamera()
    monkeypatch.setattr(camera, "exposure_limits", returns((20.0, 30_000.0)))
    monkeypatch.setattr(camera, "gain_limits", returns((0.0, 20.0)))
    monkeypatch.setattr(window, "_camera", camera)

    window._load_camera_settings(camera)

    assert window.settings.exposure == 20.0
    assert window.settings.gain == 0.0


def test_dropdown_triggers_again_after_forget(qapp: QApplication):
    selected = []
    dropdown = SourceDropdown(lambda: [("a", "Camera A")], on_change=selected.append)
    dropdown.set("a")
    dropdown.trigger()
    dropdown.forget_last_trigger()
    dropdown.trigger()
    assert selected == ["a", "a"]


def test_exposure_and_gain_sliders(window: "MainWindow"):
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
    window._on_source_changed(generic)
    assert window.camera_controls.pixel_size_selector.widget.text() == "Unset"
    window.camera_controls.pixel_size_selector.set_and_trigger(4.2)
    window._on_source_changed(SimulatedBeamCamera())
    assert window.settings.pixel_size_um == 12.0
    window._on_source_changed(generic)
    assert window.settings.pixel_size_um == 4.2
    window.camera_controls.pixel_size_selector.set_and_trigger(0.0)
    window._on_source_changed(generic)
    assert window.settings.pixel_size_um is None


def test_snapshot_and_screenshot_paths(
    window: "MainWindow", tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    from src import config

    monkeypatch.setattr(config, "CAPTURES_DIR", tmp_path)
    selector = window.save_controls.snapshot_path_selector
    selector.set("test/beam.tif")
    assert selector.target() == tmp_path / "snapshots" / "test" / "beam"
    selector.set(str(tmp_path / "beam.tif"))
    assert selector.target() == tmp_path / "beam"


def test_label_names_the_files_saved_with_it(
    window: "MainWindow", tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    requests: list[tuple[Path, str]] = []

    def request_snapshot(base: Path, *_args: object, **_kwargs: object) -> None:
        requests.append((base, window.settings.label))

    monkeypatch.setattr(config, "CAPTURES_DIR", tmp_path)
    monkeypatch.setattr(window.acquisition, "request_snapshot", request_snapshot)
    monkeypatch.setattr(type(window.acquisition.camera), "connected", True)
    field = window.status_label_field
    assert window.top_bar.isAncestorOf(field) and field.isVisible()  # on by default
    editor = present(field.widget.lineEdit())
    editor.setFocus()
    QTest.keyClicks(editor, "GaSe 45°/2")
    assert window.save_controls.label_field.get() == "GaSe 45°/2"
    QTest.keyClick(editor, Qt.Key.Key_Return)
    base = tmp_path / "snapshots" / "GaSe 45°_2"  # no new folder
    assert requests == [(base, "GaSe 45°/2")]
    assert editor.selectedText() == "GaSe 45°/2"  # ready for the next one
    window._on_action_finished("snapshot")
    selector = window.save_controls.snapshot_path_selector
    selector.set("{label}_{num}")
    base.parent.mkdir(parents=True)
    (base.parent / "other_007.tif").touch()
    QTest.keyClicks(editor, "b")
    QTest.keyClick(editor, Qt.Key.Key_Return)
    assert requests[-1] == (base.with_name("b_008"), "b")
    for control in (field, window.save_controls.label_field):
        items = [control.widget.itemText(i) for i in range(control.widget.count())]
        assert items == ["b", "GaSe 45°/2"]


def test_label_field_uses_free_space_in_its_bar(window: "MainWindow"):
    field = window.status_label_field
    widths: list[int] = []
    for width in (2400, 700, 2400):
        window.resize(width, 700)
        run_events_for(0.2)
        window._refresh_bottom_bar()
        run_events_for(0.1)
        widths.append(field.width())
    assert widths[0] == widths[2] > 1.5 * widths[1]


def test_label_is_kept_after_a_restart(window: "MainWindow", tmp_path: Path):
    from src.gui.main_window import MainWindow

    run_events_for(0.3)  # the saved state is restored once events run
    editor = present(window.status_label_field.widget.lineEdit())
    QTest.keyClicks(editor, "GaSe")
    window.close()
    second = MainWindow(open_profile=saved_in(tmp_path / "state"))
    try:
        second.show()
        run_events_for(0.3)
        assert second.settings.label == "GaSe"
        assert second.status_label_field.get() == "GaSe"
        assert second.save_controls.label_field.get() == "GaSe"
    finally:
        second.close()


def test_alignment_shows_the_distance_to_a_remembered_target(window: "MainWindow"):
    window.advanced_controls.simulated_beam_checkbox.set_and_trigger(True)
    panel = window.alignment_panel
    assert not window.settings.alignment_shown
    window.docks["alignment"].raise_()
    run_events_for(0.1)
    assert window.settings.alignment_shown
    deadline = time.monotonic() + 10
    # connecting loads the camera's pixel size, maybe after the first position
    while (
        window._camera is None or panel.view.state.beam is None
    ) and time.monotonic() < deadline:
        run_events_for(0.1)
    window.threads[2].pause()  # the metrics loop would replace the samples below
    run_events_for(0.2)
    window._set_pixel_size(2.0)
    assert panel.view.lines() == ["No target"]
    panel.beam_button.widget.click()
    assert panel.view.state.offset == (0, 0) and panel.view.state.aligned
    panel._timer.stop()

    def show(x: float, y: float) -> list[str]:
        sample = {"centroid_x_px": x, "centroid_y_px": y, "measured_at": time.time()}
        window.shared.latest_metrics.set(sample)
        panel.refresh()
        return panel.view.lines()

    panel.set_target((100.0, 50.0))
    assert show(106.0, 42.0) == ["Δx +12.0 µm", "Δy −16.0 µm", "r 20.0 µm"]
    assert not panel.view.state.aligned
    show(103.0, 54.0)
    assert panel.view.state.aligned  # 10 µm = the tolerance
    window._set_pixel_size(None)
    assert show(106.0, 42.0)[2] == "r 10.0 px"
    window.settings.mirror = True  # another orientation: the target would be wrong
    assert show(106.0, 42.0) == ["No target"]
    window.settings.mirror = False
    assert show(106.0, 42.0)[2] == "r 10.0 px"
    window.image_view.x_marker.set_center(20.5, 30.5, user_positioned=True)
    panel.marker_button.widget.click()
    height = window.image_view.img_item.sceneBoundingRect().height()
    assert panel.view.state.target == (20, height - 31)
    panel.show_full_screen()
    view = present(panel.full_screen_view)
    assert view.isFullScreen() and view.state == panel.view.state
    QTest.keyClick(view, Qt.Key.Key_Escape)
    assert panel.full_screen_view is None


def test_check_conditions_follows_the_camera(window: "MainWindow"):
    from src.gui.readiness import readiness_checks

    window._check_conditions()
    dialog = present(window._readiness_dialog)
    assert "1 to look at" in dialog.summary.text()  # no camera
    window.advanced_controls.simulated_beam_checkbox.set_and_trigger(True)
    deadline = time.monotonic() + 10
    while window._camera is None and time.monotonic() < deadline:
        run_events_for(0.1)
    window._set_pixel_size(None)
    window.settings.gain = 1.0
    run_events_for(1)
    problems = {c.key: c.problems for c in window._readiness()}
    assert (
        problems["camera"] == () and problems["background"] and problems["pixel_size"]
    )

    def click(title: str) -> None:
        buttons = {b.text(): b for b in dialog.findChildren(QPushButton)}
        buttons[title].click()

    click("Show Setting")
    run_events_for(0.3)
    assert window.camera_controls.pixel_size_selector.isVisible()
    window._set_pixel_size(3.0)
    # Exercise the timer-driven row replacement even on a fast test run.
    dialog.refresh()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    click("Take Background")
    deadline = time.monotonic() + 10
    while not window.settings.subtract_background and time.monotonic() < deadline:
        run_events_for(0.1)
    run_events_for(0.6)
    problems = {check.key: check.problems for check in window._readiness()}
    assert problems["background"] == () == problems["pixel_size"]
    titles = {check.key: check.title for check in window._readiness()}
    assert "3 µm" in titles["pixel_size"] and "12 µm" in titles["pixel_size"]
    assert "subtracted" in titles["background"] and "gain" in titles["background"]
    # every quality problem shows up somewhere
    flags = {
        "General": ["Camera average still filling", "ROI outside image", "New problem"],
        "Gaussian": ["Fit error 50% — review fit", "Fit average still filling"],
        "D80": ["D80 circle reaches ROI edge — enlarge ROI"],
    }
    window.settings.fit_enabled = True
    checks = readiness_checks(flags, window._camera, window.settings, ["d80_px"])
    listed = sorted(problem for check in checks for problem in check.problems)
    assert listed == sorted(problem for found in flags.values() for problem in found)


def test_session_collects_new_files_in_its_folder(
    window: "MainWindow", tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    import json

    from src.core import session

    monkeypatch.setattr(config, "CAPTURES_DIR", tmp_path)
    window.advanced_controls.simulated_beam_checkbox.set_and_trigger(True)
    deadline = time.monotonic() + 5
    while window._camera is None and time.monotonic() < deadline:
        run_events_for(0.1)
    controls = window.save_controls.session
    controls.start("GaSe: test")
    folder = present(session.active_session())
    assert folder.parent == tmp_path and folder.name.endswith("_GaSe_ test")
    assert folder.name in window.windowTitle()
    for selector, group in zip(
        window.path_selectors, ("snapshots", "screenshots", "recordings", "long-term")
    ):
        assert selector.target().parent == folder / group
    window._set_pixel_size(3.5)
    controls.end()
    assert session.active_session() is None and folder.name not in window.windowTitle()
    assert window.path_selectors[0].target().parent == tmp_path / "snapshots"
    document = json.loads((folder / "session.json").read_text("utf-8"))
    (camera,) = document["cameras"].values()
    assert camera["pixel_size_um"] == 3.5 and document["camaconda_version"]
    window.gui_state.load_profile(folder / "settings.json")  # a usable GUI profile
    controls.open(tmp_path)  # no session there
    assert session.active_session() is None
    controls.open(folder)
    assert session.active_session() == folder
    window.close()
    assert session.active_session() is None


def test_screenshot_without_camera_saves_a_standalone_png(
    window: "MainWindow", tmp_path: Path
):
    window.save_controls.screenshot_path_selector.set(str(tmp_path / "beam_screen"))
    scale = window._bar_scale[BarPlacement.BOTTOM]  # 11 pt bars by default
    assert window.status_digital_gain_selector.width() == round(206 * scale)
    assert not window.status_screenshot_button.isHidden()
    messages: list[str] = []
    window.signals.print_html.connect(messages.append)
    window.status_screenshot_button.widget.click()
    from PySide6.QtGui import QImage

    assert not QImage(str(tmp_path / "beam_screen.png")).isNull()
    assert sorted(path.name for path in tmp_path.iterdir()) == ["beam_screen.png"]
    # links to the file and its folder
    links = [(tmp_path / "beam_screen.png").as_uri(), tmp_path.as_uri()]
    assert len(messages) == 1 and all(f'href="{link}"' in messages[0] for link in links)


def test_screenshot_text_has_the_shown_markers(
    window: "MainWindow", tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    from cameras.simulated import SimulatedBeamCamera

    texts: list[list[str]] = []

    def record(shot: QImage, lines: list[str], _font: object) -> QImage:
        texts.append(lines)
        return shot

    monkeypatch.setattr(config, "CAPTURES_DIR", tmp_path)
    monkeypatch.setattr("src.gui.main_window.annotate", record)
    window.status_screenshot_button.widget.click()
    controls, view = window.display_controls, window.image_view
    controls.show_x_checkbox.set_and_trigger(True)
    controls.show_circle_checkbox.set_and_trigger(True)
    view.circle_marker.set_diameter(40)
    window.settings.pixel_size_um = 5.0
    camera = SimulatedBeamCamera()
    camera.exposure_unit = "µs"
    window._camera, window.settings.exposure = camera, 2500.0
    window.status_screenshot_button.widget.click()
    hidden, shown = ("\n".join(lines) for lines in texts)
    assert "marker" not in hidden and "Circle" not in hidden
    assert "Exposure" not in hidden and "Exposure: 2.5 ms" in shown
    x, y = window._marker_position(view.circle_marker)
    assert f"Circle: H {5 * x:.1f}, V {5 * y:.1f}, diameter 200.0 µm" in shown
    x, y = window._marker_position(view.x_marker)
    assert f"X marker: H {5 * x:.1f}, V {5 * y:.1f} µm" in shown


def test_screenshot_with_camera_saves_no_snapshot(
    window: "MainWindow", tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(config, "CAPTURES_DIR", tmp_path)
    window.save_controls.screenshot_path_selector.set("beam_screen")
    window.save_controls.screenshot_checkbox.set(True)  # only for the snapshot button
    window.advanced_controls.simulated_beam_checkbox.set_and_trigger(True)
    deadline = time.monotonic() + 10
    while not window.acquisition.camera.connected and time.monotonic() < deadline:
        run_events_for(0.05)
    assert window.acquisition.camera.connected

    window.status_screenshot_button.widget.click()
    assert window.status_snapshot_button.widget.isEnabled()
    screenshot_dir = tmp_path / "screenshots"
    assert not QImage(str(screenshot_dir / "beam_screen.png")).isNull()
    assert sorted(path.name for path in screenshot_dir.iterdir()) == ["beam_screen.png"]
    assert not (tmp_path / "snapshots").exists()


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
    button = window.status_bg_button.widget
    assert button.text() == "BG" and not button.icon().isNull()
    button.click()
    assert requests == [2.5]
    assert not window.status_bg_button.widget.isEnabled()
    assert not window.camera_controls.take_bg_button.widget.isEnabled()
    window._on_take_background_click()
    assert requests == [2.5]
    window.signals.background_finished.emit(request, True)
    assert window.status_bg_button.widget.isEnabled()
    assert window.camera_controls.take_bg_button.widget.isEnabled()


def test_docks_can_move_but_have_no_close_or_float_buttons(window: "MainWindow"):
    movable = QDockWidget.DockWidgetFeature.DockWidgetMovable
    assert all(dock.features() == movable for dock in window.docks.values())
    assert all(not dock.isFloating() for dock in window.docks.values())
    assert window.workspace.createPopupMenu() is None
    window.workspace.addDockWidget(
        Qt.DockWidgetArea.RightDockWidgetArea, window.docks["roi"]
    )
    run_events_for(0.1)
    assert {"full", "roi"} <= window._visible_docks
    button = (
        window.docks["roi"].titleBarWidget().findChild(QToolButton, "return_to_tabs")
    )
    deadline = time.monotonic() + 1
    assert button is not None
    while not button.isVisible() and time.monotonic() < deadline:
        run_events_for(0.05)
    assert button.isVisible()
    assert button.text() == "" and not button.icon().isNull()
    assert button.toolTip() == "Back to tabs"
    button.click()
    run_events_for(0.1)
    # the tab shown before stays in front
    assert "full" in window._visible_docks and "roi" not in window._visible_docks
    assert window.docks["roi"] in window.workspace.tabifiedDockWidgets(
        window.docks["full"]
    )
    assert button.isHidden()


@pytest.mark.parametrize("key", ["roi", "profile"])  # profile: title bar folded away
def test_drag_from_tab_strip_docks_inside_and_cancels_outside(
    window: "MainWindow", key: str
):
    workspace = window.workspace
    roi = window.docks[key]
    left = Qt.MouseButton.LeftButton
    none = Qt.MouseButton.NoButton
    nomod = Qt.KeyboardModifier.NoModifier
    run_events_for(0.1)

    def mouse(
        target: QWidget,
        kind: QEvent.Type,
        position: QPoint,
        button: Qt.MouseButton = none,
        buttons: Qt.MouseButton = left,
    ) -> None:
        event = QMouseEvent(
            kind,
            QPointF(target.mapFromGlobal(position)),
            QPointF(position),
            button,
            buttons,
            nomod,
        )
        QCoreApplication.sendEvent(target, event)

    def press_roi_tab():
        bar = next(
            bar
            for bar in workspace.findChildren(QTabBar)
            if bar.parent() is workspace and bar.isVisible()
        )
        index = next(
            i for i in range(bar.count()) if bar.tabText(i) == roi.windowTitle()
        )
        QTest.mousePress(bar, left, nomod, bar.tabRect(index).center())
        return bar, index

    bar, index = press_roi_tab()
    reorder = bar.mapToGlobal(bar.tabRect(index + 1).topRight() - QPoint(2, -8))
    mouse(bar, QEvent.Type.MouseMove, reorder)
    assert QWidget.mouseGrabber() is not roi
    mouse(bar, QEvent.Type.MouseButtonRelease, reorder, left, none)
    run_events_for(0.1)
    reordered_tabs = [bar.tabText(i) for i in range(bar.count())]
    assert reordered_tabs.index(roi.windowTitle()) > index

    def drag(drop: QPoint) -> QWidget | None:
        bar, _ = press_roi_tab()
        mouse(bar, QEvent.Type.MouseMove, drop)
        assert QWidget.mouseGrabber() is roi
        run_events_for(0.1)
        drop += QPoint(0, 1)
        mouse(roi, QEvent.Type.MouseMove, drop)
        run_events_for(0.1)
        mouse(roi, QEvent.Type.MouseButtonRelease, drop, left, none)
        run_events_for(0.1)

    drag(workspace.mapToGlobal(QPoint(-120, workspace.height() // 2)))
    assert not roi.isFloating() and not roi.isHidden()
    assert roi in workspace.tabifiedDockWidgets(window.docks["full"])
    drag(workspace.mapToGlobal(QPoint(workspace.width() // 2, workspace.height() - 2)))
    assert not roi.isFloating() and not roi.isHidden()
    assert not workspace.tabifiedDockWidgets(roi)
    assert key in window._visible_docks and len(window._visible_docks) == 2
    QTest.mouseRelease(roi, Qt.MouseButton.LeftButton)  # else pressed in later tests


@pytest.mark.parametrize("side", ["left", "bottom"])
def test_tab_dropped_beside_another_gets_half_of_its_space(
    window: "MainWindow", side: str
):
    workspace = window.workspace
    window.resize(1600, 1000)
    window.docks["full"].raise_()
    run_events_for(0.3)
    full, profile = window.docks["full"], window.docks["profile"]
    before = full.geometry()
    none = Qt.MouseButton.NoButton
    left = Qt.MouseButton.LeftButton
    nomod = Qt.KeyboardModifier.NoModifier

    def mouse(target: QWidget, position: QPoint) -> None:
        event = QMouseEvent(
            QEvent.Type.MouseMove,
            QPointF(target.mapFromGlobal(position)),
            QPointF(position),
            none,
            left,
            nomod,
        )
        QCoreApplication.sendEvent(target, event)

    bar = present(_tab_bar_of(workspace, profile))
    index = [bar.tabText(i) for i in range(bar.count())].index(profile.windowTitle())
    QTest.mousePress(bar, left, nomod, bar.tabRect(index).center())
    drop = {
        "left": QPoint(6, workspace.height() // 2),
        "bottom": QPoint(workspace.width() // 2, workspace.height() - 6),
    }[side]
    drop = workspace.mapToGlobal(drop)
    mouse(bar, drop)
    run_events_for(0.1)
    mouse(profile, drop + QPoint(0, 1))
    run_events_for(0.2)
    QTest.mouseRelease(profile, left, nomod, profile.mapFromGlobal(drop))
    run_events_for(0.8)
    assert not workspace.tabifiedDockWidgets(profile)
    if side == "left":
        assert profile.width() == pytest.approx(before.width() / 2, abs=20)
    else:
        assert profile.height() == pytest.approx(before.height() / 2, abs=20)


def test_dragging_the_sidebar_below_half_its_minimum_hides_it(
    window: "MainWindow", tmp_path: Path
):
    from src.gui.main_window import MainWindow

    run_events_for(0.3)
    sidebar = window.sidebar
    splitter = window.sidebar_main_splitter
    handle = splitter.handle(1)
    minimum = sidebar.column.minimumSizeHint().width()
    sidebar.set_width(minimum + 60)
    width = splitter.sizes()[0]
    left = Qt.MouseButton.LeftButton

    def drag_to(x: int) -> None:
        center = handle.rect().center()
        QTest.mousePress(handle, left, pos=center)
        target = splitter.mapToGlobal(QPoint(x, center.y()))
        QTest.mouseMove(handle, handle.mapFromGlobal(target))
        QTest.mouseRelease(handle, left, pos=handle.mapFromGlobal(target))
        run_events_for(0.1)

    drag_to(round(0.7 * minimum))
    assert sidebar.is_expanded() and splitter.sizes()[0] == minimum
    sidebar.set_width(width)
    drag_to(round(0.3 * minimum))
    assert not sidebar.is_expanded() and sidebar.column.isHidden()
    window.close()  # saves the hidden sidebar with its former width
    second = MainWindow(open_profile=saved_in(tmp_path / "state"))
    try:
        second.show()
        run_events_for(0.3)
        assert not second.sidebar.is_expanded()
        second.sidebar.toggle_button.click()
        run_events_for(0.1)
        assert second.sidebar.is_expanded()
        assert second.sidebar_main_splitter.sizes()[0] == width
    finally:
        second.close()


def test_sidebar_output_stops_at_one_line(window: "MainWindow"):
    splitter = window.findChild(QSplitter, "sidebar_messages_splitter")
    assert splitter is not None
    assert splitter.orientation() == Qt.Orientation.Vertical
    assert not splitter.childrenCollapsible()
    output = window.output_terminal
    assert output is not None
    output.log("[Warning] no date prefix")  # the launcher adds the time it is set to
    run_events_for(0.1)
    assert output.widget.toPlainText().splitlines()[-1] == "[Warning] no date prefix"
    output.log("Long message " * 120)
    run_events_for(0.1)
    splitter.setSizes([10000, 0])
    run_events_for(0.1)
    browser = output.widget
    assert not output.wrap_button.isChecked()
    assert browser.horizontalScrollBar().isVisible()
    text_height = browser.viewport().height() - 2 * browser.document().documentMargin()
    assert output.min_lines == 1
    assert text_height >= browser.fontMetrics().lineSpacing()
    output.wrap_button.click()
    run_events_for(0.1)
    assert not browser.horizontalScrollBar().isVisible()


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
    assert low.pen.style() == Qt.PenStyle.DotLine
    assert high.pen.style() == Qt.PenStyle.DashLine
    # bold and opaque: easy to see over the data
    assert high.pen.widthF() == low.pen.widthF() == 2
    assert high.pen.color() != low.pen.color()
    assert low.label.toPlainText() == "MIN"
    assert high.label.toPlainText() == "MAX"


def test_camera_source_restores_after_debug_is_turned_off(
    qapp: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    from src.gui.main_window import MainWindow

    # Preserve the prior selection even when the physical camera is unplugged.
    monkeypatch.setattr(
        "src.gui.main_window.list_sources",
        lambda all_installs=False, include_alternate_backends=False: [],
    )
    monkeypatch.setattr("src.core.acquisition.CameraHandler.connect", returns(False))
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


def test_decimal_point_used_under_german_locale(qapp: QApplication, tmp_path: Path):
    from src.gui.main_window import MainWindow

    QLocale.setDefault(QLocale(QLocale.Language.German))
    window = MainWindow(open_profile=saved_in(tmp_path / "state"))
    try:
        widget = window.camera_controls.gain_selector.widget
        widget.setValue(2.5)
        assert widget.text() == "2.5"
        widget.lineEdit().setText("3.75")
        widget.interpretText()
        assert widget.value() == 3.75
    finally:
        window.close()


def test_number_selectors_do_not_trigger_while_constructed(qapp: QApplication):
    # Limits that clamp the spin box's initial 0 used to call on_change before the
    # owner (e.g. MainWindow.profile_panels) existed.
    calls: list[float] = []
    IntSelector(calls.append, start_value=1, min_int=1, max_int=10)
    FloatSelector(calls.append, start_value=2.0, min_float=1.0, max_float=10.0)
    assert calls == []

    selector = IntSelector(calls.append, start_value=1, min_int=1, max_int=10)
    selector.widget.setValue(3)
    assert calls == [3]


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
    window.status_snapshot_button.widget.click()
    assert len(requests) == 1
    assert (tmp_path / "screenshots" / "beam_screen.png").is_file() == also_screenshot
    assert requests[0][0] == tmp_path / "snapshots" / "beam"
    assert requests[0][-1] == {"seconds": 3}
    assert not window.status_snapshot_button.widget.isEnabled()
    assert not window.save_controls.snapshot_button.widget.isEnabled()
    window._on_action_finished("snapshot")
    assert window.status_snapshot_button.widget.isEnabled()
    assert window.save_controls.snapshot_button.widget.isEnabled()


def test_help_button_replaces_f1_and_quit_shortcuts(
    window: "MainWindow", monkeypatch: pytest.MonkeyPatch
):
    dialogs = []
    monkeypatch.setattr(QMessageBox, "information", records(dialogs))
    shortcuts = {action.shortcut().toString() for action in window.actions()}
    assert "F1" not in shortcuts and "Ctrl+Q" not in shortcuts
    assert window.status_help_button.x() < window.status_bg_button.x()
    window.status_help_button.widget.click()
    assert len(dialogs) == 1
    text = str(dialogs[0][2])
    assert "Ctrl+S" in text and "Ctrl+P" in text
    assert "F1" not in text and "Ctrl+Q" not in text


def test_height_map_view_buttons_survive_surface_refresh(window: "MainWindow"):
    panel = window.height_map_panel
    frame = np.arange(16).reshape(4, 4)
    for name, expected, hidden_axis in (
        ("Front", (0, -90), "y"),
        ("Back", (0, 90), "y"),
        ("Left", (0, 180), "x"),
        ("Right", (0, 0), "x"),
        ("Top", (90, -90), "z"),
    ):
        panel.view_buttons[name].click()
        assert panel.view_angles == expected
        panel.update_map(frame, (0, 15), "Jet", window._to_percent)
        assert panel.view_angles == expected
        assert not panel.axis_visible[hidden_axis]
        assert sum(panel.axis_visible.values()) == 2


def test_markers_always_move_with_the_arrow_keys(window: "MainWindow"):
    from PySide6.QtGui import QKeyEvent

    view = window.image_view
    window.display_controls.show_x_checkbox.set_and_trigger(True)
    view.x_marker.set_center(100, 120, user_positioned=True)
    right = QKeyEvent(
        QEvent.Type.KeyPress, Qt.Key.Key_Right, Qt.KeyboardModifier.NoModifier
    )
    view.x_marker.keyPressEvent(right)
    assert view.x_marker.center_in_image() == QPointF(101, 120)


def test_saved_layout_does_not_bring_back_the_roi_view_outside_roi_mode(
    window: "MainWindow",
):
    roi_dock = window.docks["roi"]
    layout_with_roi_view = window.workspace.get_saved_state()
    window.display_controls.roi_mode_radio.set_and_trigger(2)  # Zoomed
    assert roi_dock.isHidden()
    window.workspace.restore_saved_state(layout_with_roi_view)  # as on start-up
    assert roi_dock.isHidden()
    window.display_controls.roi_mode_radio.set_and_trigger(0)
    assert not roi_dock.isHidden()
    roi_dock.hide()
    hidden_layout = window.workspace.get_saved_state()
    roi_dock.show()
    window.workspace.restore_saved_state(hidden_layout)
    assert roi_dock in window.workspace.hidden_docks()


def test_dividers_stay_when_the_window_gets_its_size_after_the_layout(
    window: "MainWindow",
):
    """A maximized window is still small when the saved layout is restored."""
    workspace, image, metrics = (
        window.workspace,
        window.docks["full"],
        window.docks["metrics"],
    )
    window.resize(2400, 900)
    workspace.addDockWidget(
        Qt.DockWidgetArea.RightDockWidgetArea, metrics, Qt.Orientation.Horizontal
    )
    image.raise_()
    run_events_for(0.1)
    workspace.resizeDocks([image, metrics], [5000, 1], Qt.Orientation.Horizontal)
    run_events_for(0.1)
    widths = image.width(), metrics.width()
    assert sum(widths) < workspace.width()  # side by side
    layout = workspace.get_saved_state()
    window.resize(1200, 900)
    run_events_for(0.1)
    workspace.restore_saved_state(layout)
    run_events_for(0.05)
    window.resize(2400, 900)
    run_events_for(0.1)
    assert (image.width(), metrics.width()) == widths


def test_sidebar_search_skips_recently_used_and_ends_with_blank_text(
    window: "MainWindow",
):
    sidebar = window.sidebar
    recent = window.recent_settings
    recent._note_used("colormap")
    run_events_for(0.02)
    shown = {w: w.isHidden() for w in sidebar.findChildren(CollapsibleSection)}
    sidebar.search.setText("color map")
    assert QSignalSpy(sidebar._search_timer.timeout).wait(2000)
    assert recent.section.isHidden()
    assert not window.display_controls.colormap_dropdown.isHidden()
    sidebar.search.setText("gain")
    sidebar.search.setText("   ")
    assert not sidebar._search_timer.isActive()
    assert {w: w.isHidden() for w in shown} == shown


def test_bit_depth_choice_is_offered_only_by_cameras_with_several(
    window: "MainWindow", monkeypatch: pytest.MonkeyPatch
):
    from unittest.mock import Mock

    from cameras import Camera

    reconnect = Mock()
    monkeypatch.setattr(window.acquisition, "request_reconnect", reconnect)
    window.threads[0].pause()  # no connection to these cameras
    window._apply_camera_selection("basler:1")
    reconnect.reset_mock()
    dropdown = window.camera_controls.bit_depth_dropdown
    window._on_source_changed(Camera())
    assert dropdown.isHidden()
    camera = Camera()
    camera.choose_bit_depth((12, 8))
    window._on_source_changed(camera)
    assert not dropdown.isHidden() and dropdown.get() == "8 bit"
    reconnect.assert_not_called()
    dropdown.widget.setCurrentText("12 bit")
    assert window.settings.bit_depth == 12
    reconnect.assert_called_once()
    window._apply_camera_selection("basler:2")
    assert window.settings.bit_depth == 8  # its own choice
    window._apply_camera_selection("basler:1")
    assert window.settings.bit_depth == 12


def test_sidebar_search_survives_replacing_hidden_recent_settings(window: "MainWindow"):
    from shiboken6 import isValid

    sidebar = window.sidebar
    recent = window.recent_settings
    recent.set_count(2)
    recent._note_used("grid_lines")
    recent._note_used("colormap")
    run_events_for(0.02)
    old_color = present(recent.copies[0].parentWidget())

    sidebar.search.setText("grid lines")
    assert QSignalSpy(sidebar._search_timer.timeout).wait(2000)
    assert recent.section in sidebar._search_hidden
    recent.set_count(1)
    QCoreApplication.sendPostedEvents(old_color, QEvent.Type.DeferredDelete)
    assert not isValid(old_color)
    run_events_for(0.02)  # let Qt show the replacement row

    # Call the slot directly so failures aren't swallowed by Qt's signal dispatch.
    sidebar._filter_settings("color map")
    color = present(recent.copies[0].parentWidget())
    sidebar.search.clear()
    assert not color.isHidden()


def test_sidebar_search_shows_only_matching_settings_and_restores(window: "MainWindow"):
    sidebar = window.sidebar
    sections = window._sidebar_sections
    camera, colors = sections["Camera"], sections["Image"]
    assert camera.get() and not colors.get()  # few sections open by default
    window.display_controls.cmap_use_current_button.hide()  # hidden by the app: must stay hidden
    QTest.keyClicks(sidebar.search, "colormap")
    assert (
        not colors.get()
    )  # rapid typing leaves the layout alone until the timer fires
    assert QSignalSpy(sidebar._search_timer.timeout).wait(2000)
    assert colors.get() and not colors.isHidden()
    assert not window.display_controls.colormap_dropdown.isHidden()
    assert window.display_controls.digital_gain_selector.isHidden()
    assert window.display_controls.cmap_use_current_button.isHidden()
    assert camera.isHidden()
    toggles = QSignalSpy(colors.toggle.toggled)
    sidebar.search.setText("colorma")
    assert QSignalSpy(sidebar._search_timer.timeout).wait(2000)
    assert toggles.count() == 0  # matching groups stay open between queries
    sidebar.search.setText("auto exposure")  # nested section title
    assert QSignalSpy(sidebar._search_timer.timeout).wait(2000)
    assert (
        not camera.isHidden()
        and not window.camera_controls.auto_exposure_checkbox.isHidden()
    )
    assert window.camera_controls.source_dropdown.isHidden()
    bars = window._sidebar_sections["Top & bottom bars"]
    assert bars.toggle.text() == "Top && bottom bars"  # Qt shows a literal "&"
    sidebar.search.setText("messages")  # a matching choice row keeps its column titles
    assert QSignalSpy(sidebar._search_timer.timeout).wait(2000)
    messages = window.bar_controls.messages
    header = present(messages.parentWidget()).findChildren(ChoiceHeader)[0]
    assert not messages.isHidden() and not header.isHidden()
    assert window.bar_controls.rate.isHidden()
    sidebar.search.clear()
    assert not camera.isHidden() and not colors.get()
    assert not window.camera_controls.source_dropdown.isHidden()
    assert "Background" not in sections and "ROI" not in sections
    for control in (
        window.camera_controls.take_bg_button,
        window.camera_controls.two_photon_checkbox,
    ):
        assert colors.isAncestorOf(control)
    assert sections["Display"].isAncestorOf(window.display_controls.roi_mode_radio)
    for control in (
        window.dead_pixel_controls.dead_correct_checkbox,
        window.camera_controls.zero_level_selector,
    ):
        assert sections["Advanced"].isAncestorOf(control)
    assert list(sections) == [
        "Important", "Recently used",
        "Camera", "Image", "Display", "Fit", "Metrics", "Long-term", "Capture",
        "Top & bottom bars", "Advanced",
    ]  # fmt: skip
    for control in (
        window.save_controls.snapshot_button,
        window.save_controls.screenshot_button,
        window.save_controls.record_button,
    ):
        assert sections["Capture"].isAncestorOf(control)
    assert sections["Long-term"].isAncestorOf(
        window.metrics_controls.run_every_selector
    )
    assert sections["Camera"].isAncestorOf(
        window.camera_controls.correction_interval_selector
    )
    advanced = window.advanced_controls
    layout = sections["Advanced"].content_layout
    assert present(layout.itemAt(0)).widget() is advanced.report_button  # on top
    debug = next(
        group
        for group in sections["Advanced"].findChildren(CollapsibleSection)
        if group.title == "Debug"
    )
    assert not debug.get()
    assert (
        present(advanced.simulated_beam_checkbox.label).text()
        == "Debug: Simulated beam"
    )
    for control in (
        advanced.simulated_beam_checkbox,
        advanced.simulate_warning_checkbox,
        advanced.diagnostics,
        advanced.open_camera_types_button,
    ):
        assert debug.isAncestorOf(control)
    assert not advanced.diagnostics.fixed  # a nested group with one long entry
    orientation = next(
        section
        for section in sections["Image"].findChildren(CollapsibleSection)
        if section.title == "Orientation"
    )
    assert orientation.fixed and orientation.get()  # two entries: always open
    orientation.set(False)
    assert orientation.get() and not orientation.content.isHidden()
    assert not window.advanced_controls.diagnostics.get()
    assert not window.display_controls.digital_gain_selector.isHidden()
    assert window.display_controls.cmap_use_current_button.isHidden()
    assert sidebar.verticalScrollBar().singleStep() == 16  # 20 % slower than Qt's 20


@pytest.mark.smoke
def test_image_right_click_menu_offers_display_options(window: "MainWindow"):
    from PySide6.QtGui import QContextMenuEvent

    view = window.image_view
    point = view.viewport().rect().center()

    def right_click():
        view.contextMenuEvent(
            QContextMenuEvent(QContextMenuEvent.Reason.Mouse, point, point)
        )

    right_click()
    menu = present(window.plot_menus.image_menu)
    texts = {action.text() for action in menu.actions()}
    assert {"Show X", "Show Circle", "Measure distance (M)", "Analyzed region"} <= texts
    assert texts.isdisjoint({"Coordinates on edges", "Subtract background"})
    region = next(
        action.menu() for action in menu.actions() if action.text() == "Analyzed region"
    )
    assert isinstance(region, QMenu)
    full = next(action for action in region.actions() if action.text() == "Full")
    full.trigger()
    assert not window.settings.use_roi
    menu.close()
    view.set_measure_mode(True)
    QTest.mousePress(view.viewport(), Qt.MouseButton.RightButton, pos=point)
    QTest.mouseRelease(view.viewport(), Qt.MouseButton.RightButton, pos=point)
    right_click()  # the click that ends measuring opens no menu
    assert window.plot_menus.image_menu is menu and not view.measure_mode


def test_tab_right_click_hides_tabs_and_lists_them_to_show_again(window: "MainWindow"):
    workspace = window.workspace
    profile = window.docks["profile"]

    def menu_for(
        dock: QDockWidget | None,
    ) -> tuple[QMenu, dict[str, QAction], dict[str, QAction]]:
        workspace.show_dock_menu(dock, QPoint(0, 0))
        menu = workspace._tab_menu
        assert menu is not None
        actions = {action.text(): action for action in menu.actions()}
        hidden = next(a.menu() for a in menu.actions() if a.text() == "Hidden tabs")
        assert isinstance(hidden, QMenu)
        return menu, actions, {a.text(): a for a in hidden.actions()}

    button = workspace.hidden_tabs_button
    run_events_for(0.5)  # the new window finishes polishing its widgets first
    assert not button.isVisible()  # nothing hidden yet
    menu, actions, _hidden = menu_for(profile)
    actions["Hide Profile Mean"].trigger()
    menu.close()
    assert profile.isHidden()
    run_events_for(0.1)
    assert button.isVisible() and button.text() == "Hidden tabs (1)"
    assert button.geometry().right() <= workspace.width()
    window.display_controls.roi_mode_radio.set_and_trigger(
        1
    )  # the ROI View hides with the mode ...
    menu, actions, hidden = menu_for(None)
    assert set(hidden) == {"Show Profile Mean"}  # ... and is not a hidden tab
    hidden["Show Profile Mean"].trigger()
    menu.close()
    assert not profile.isHidden() and profile in workspace.tabifiedDockWidgets(
        window.docks["full"]
    )
    run_events_for(0.1)
    assert not button.isVisible()
    assert window.sidebar.column.maximumWidth() == config.SIDEBAR_MAX_WIDTH_PX


def test_dragging_a_tab_out_shows_the_tab_shown_before_it(window: "MainWindow"):
    workspace = window.workspace
    full, profile = window.docks["full"], window.docks["profile"]
    assert profile in workspace.tabifiedDockWidgets(full)
    full.raise_()
    run_events_for(0.1)
    # pressing the Profile tab (as a drag starts) remembers the Full Image tab shown
    workspace._shown_before_press = (full, [])
    workspace._start_dock_drag(present(_tab_bar_of(workspace, full)), profile, _move())
    workspace.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, profile)  # dropped
    run_events_for(0.2)
    assert profile not in workspace.tabifiedDockWidgets(full)
    bar = present(_tab_bar_of(workspace, full))
    assert bar.tabText(bar.currentIndex()) == full.windowTitle()


def test_moving_several_tabs_out_goes_back_through_the_chosen_tabs(
    window: "MainWindow",
):
    workspace, docks = window.workspace, window.docks
    run_events_for(0.3)  # the tab bars are watched once they are laid out
    chosen = [docks[key] for key in ("m2", "full", "stability", "profile")]
    for dock in chosen:
        dock.raise_()
        run_events_for(0.05)
    while len(chosen) > 2:
        dragged = chosen.pop()
        bar = present(_tab_bar_of(workspace, dragged))
        workspace._shown_before_press = (dragged, list(workspace._tab_history))
        workspace._start_dock_drag(bar, dragged, _move())
        workspace.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, dragged)
        run_events_for(0.2)
        bar = present(_tab_bar_of(workspace, chosen[-1]))
        assert bar.tabText(bar.currentIndex()) == chosen[-1].windowTitle()
    workspace._hide_dock(chosen.pop())
    run_events_for(0.2)
    bar = present(_tab_bar_of(workspace, docks["m2"]))
    assert bar.tabText(bar.currentIndex()) == docks["m2"].windowTitle()


def test_important_settings_copy_the_defaults_and_follow_the_chosen_order(
    window: "MainWindow",
):
    from cameras import Camera
    from src.gui.bottom_bar import BAR_BUTTON_SETTINGS
    from src.gui.main_window import IMPORTANT_SETTINGS
    from src.gui.widgets.number_fields import FloatSelector

    important = window.important_settings
    places = window.bar_controls.button_places
    on_bars = {
        name
        for key, name in BAR_BUTTON_SETTINGS.items()
        if places[key].get() != BarPlacement.OFF
    }
    assert on_bars and on_bars <= set(IMPORTANT_SETTINGS)
    # every default exists; those on a bar are left out
    assert len(important.copies) == len(IMPORTANT_SETTINGS) - len(on_bars)
    assert set(IMPORTANT_SETTINGS) <= set(important.labels())
    camera = Camera()
    camera.serial_number = "A"
    window._on_source_changed(camera)
    important._sync()
    pixel_size = important.copies[1]  # below the camera
    assert isinstance(pixel_size, FloatSelector) and pixel_size.isEnabled()
    pixel_size.set_and_trigger(5.5)
    assert window.settings.pixel_size_um == 5.5
    places["exposure"].set_and_trigger(BarPlacement.OFF)
    assert len(important.copies) == len(IMPORTANT_SETTINGS) - len(on_bars) + 1
    important.set_names(["colormap", "camera_exposure"])
    assert len(important.copies) == 2
    assert window.gui_state.string_list("sidebar/important") == [
        "colormap",
        "camera_exposure",
    ]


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


def test_recently_used_settings_are_copied_to_the_top_of_the_sidebar(
    window: "MainWindow",
):
    recent = window.recent_settings.section
    assert window.sidebar.widget() is not None
    assert recent.isAncestorOf(window.recent_settings.empty_label)
    assert window.recent_settings.copies == []
    layout = present(present(window.sidebar.widget()).layout())
    # above the sections (below Active modes), also after reordering
    assert _widget_at(layout, 0) is window.active_modes.section
    assert _widget_at(layout, 1) is window.important_settings.section
    assert _widget_at(layout, 2) is recent
    used = [
        window.display_controls.ruler_checkbox,
        window.display_controls.grid_lines_selector,
        window.display_controls.edge_numbers_checkbox,
        window.camera_controls.mirror_checkbox,
        window.display_controls.peak_blur_selector,
        window.display_controls.ruler_checkbox,  # used again: moves to the top, no duplicate
    ]
    for setting in used:
        if isinstance(setting, Checkbox):
            QTest.keyClick(setting.widget, Qt.Key.Key_Space)
        else:
            QTest.keyClick(setting.widget, Qt.Key.Key_Up)
        run_events_for(0.05)
    names = [s.objectName() for s in used]
    expected = list(dict.fromkeys(reversed(names)))[:5]
    assert window.recent_settings.names == expected
    assert window.gui_state.value("sidebar/recent_settings") == expected
    copies = window.recent_settings.copies
    assert len(copies) == 5 and not window.recent_settings.empty_label.isVisible()
    ruler_copy = copies[0]
    assert isinstance(ruler_copy, Checkbox)
    # each copy says which section it comes from
    captions = [
        {label.text() for label in present(copy.parentWidget()).findChildren(QLabel)}
        for copy in copies
    ]
    assert "Display" in captions[0]  # Show Ruler
    assert any("Image › Orientation" in texts for texts in captions)  # Mirror
    assert ruler_copy.get() == window.display_controls.ruler_checkbox.get()
    ruler_copy.widget.click()  # changing the copy changes the setting
    assert window.display_controls.ruler_checkbox.get() == ruler_copy.get()
    window.display_controls.ruler_checkbox.set_and_trigger(
        not window.display_controls.ruler_checkbox.get()
    )
    run_events_for(0.4)  # ... and the copy follows changes made elsewhere
    assert ruler_copy.get() == window.display_controls.ruler_checkbox.get()
    assert window.recent_settings.names == expected  # using a copy doesn't reorder
    count = window.advanced_controls.recent_settings_count
    assert count.get() == config.RECENT_SETTINGS
    count.set_and_trigger(2)
    assert len(window.recent_settings.copies) == 2
    count.set_and_trigger(5)  # the older names come back
    assert len(window.recent_settings.copies) == 5


def test_recently_used_ignores_settings_that_keep_their_value(window: "MainWindow"):
    recent, display = window.recent_settings, window.display_controls
    grid = display.grid_lines_selector
    QTest.mouseClick(grid.widget.lineEdit(), Qt.MouseButton.LeftButton)
    QTest.keyClick(grid.widget.lineEdit(), Qt.Key.Key_Left)
    run_events_for(0.4)
    assert recent.names == []
    # a typed value counts once it is committed
    grid.widget.lineEdit().selectAll()
    QTest.keyClicks(grid.widget.lineEdit(), "7")
    run_events_for(0.05)
    assert recent.names == []
    QTest.keyClick(grid.widget.lineEdit(), Qt.Key.Key_Return)
    run_events_for(0.05)
    assert grid.get() == 7 and recent.names == ["grid_lines"]
    display.ruler_checkbox.set_and_trigger(False)  # not by the user
    run_events_for(0.4)
    assert recent.names == ["grid_lines"]


def test_circle_and_x_markers_can_be_shown_independently(window: "MainWindow"):
    view = window.image_view
    window.display_controls.show_x_checkbox.set_and_trigger(True)
    window.display_controls.show_circle_checkbox.set_and_trigger(True)
    assert view.x_marker.isVisible() and view.circle_marker.isVisible()
    x_center = view.x_marker.center_in_image()
    view.circle_marker.set_center(150, 210, user_positioned=True)
    window.display_controls.show_circle_checkbox.set_and_trigger(False)
    assert view.x_marker.isVisible() and not view.circle_marker.isVisible()
    window.display_controls.show_circle_checkbox.set_and_trigger(True)
    assert view.circle_marker.center_in_image() == QPoint(150, 210)
    assert view.x_marker.center_in_image() == x_center


def test_custom_colormap_range_can_be_replaced_by_typing(window: "MainWindow"):
    image = window._sidebar_sections["Image"]
    image.set(True)
    colors = next(
        child for child in image.findChildren(type(image)) if child.title == "Color map"
    )
    assert colors.isAncestorOf(window.display_controls.cmap_min_selector)
    assert colors.isAncestorOf(window.display_controls.digital_gain_selector)
    colors.set(True)
    custom = window.display_controls.cmap_radio.buttons_by_id[ColormapMode.CUSTOM]
    window.sidebar.ensureWidgetVisible(custom)
    QTest.mouseClick(custom, Qt.MouseButton.LeftButton)
    assert window.settings.colormap_mode == ColormapMode.CUSTOM

    for selector, text in (
        (window.display_controls.cmap_min_selector, "-12.5"),
        (window.display_controls.cmap_max_selector, "92.5"),
    ):
        editor = selector.widget.lineEdit()
        window.sidebar.ensureWidgetVisible(editor)
        QTest.mouseClick(
            editor, Qt.MouseButton.LeftButton, pos=QPoint(editor.width() - 3, 4)
        )
        QApplication.processEvents()
        QTest.keyClicks(editor, text)
        QTest.keyClick(editor, Qt.Key.Key_Return)

    assert window.settings.colormap_custom_percent == (-12.5, 92.5)


def test_use_current_range_in_absolute_mode(window: "MainWindow"):
    assert window.display_controls.colormap_dropdown.widget.itemText(0) == "Default"
    assert window.display_controls.cmap_radio.button_labels == [
        "Image",
        "100%",
        "Custom",
    ]
    window.display_controls.cmap_radio.set_and_trigger(ColormapMode.ABSOLUTE)
    window._on_status(
        Status(image_range_percent=(12.0, 85.5), roi_range_percent=(20.5, 65.1))
    )
    assert (
        window.display_controls.cmap_range_label.text()
        == "Current full range: 12.0 to 85.5 %"
    )
    assert (
        window.display_controls.cmap_roi_range_label.text()
        == "Current ROI range: 20.5 to 65.1 %"
    )
    window._on_status(Status(image_range_percent=(0, 100)))
    assert (
        window.display_controls.cmap_range_label.text()
        == "Current full range: 12.0 to 85.5 %"
    )
    window._on_status(
        Status(image_range_percent=(12.0, 85.5), roi_range_percent=(20.5, 65.1))
    )
    assert window.display_controls.cmap_use_current_button.widget.isEnabled()
    window.display_controls.cmap_use_current_button.widget.click()
    assert window.display_controls.cmap_radio.get() == ColormapMode.CUSTOM
    assert window.settings.colormap_mode == ColormapMode.CUSTOM
    assert window.settings.colormap_custom_percent == (12.0, 85.5)
    window.display_controls.cmap_radio.set_and_trigger(ColormapMode.ABSOLUTE)
    assert window.display_controls.cmap_use_roi_range_button.widget.isEnabled()
    window.display_controls.cmap_use_roi_range_button.widget.click()
    assert window.settings.colormap_mode == ColormapMode.CUSTOM
    assert window.settings.colormap_custom_percent == (20.5, 65.1)


def test_background_subtraction_toggle_stays_synced(
    window: "MainWindow", monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(window.acquisition, "background_exists", lambda: False)
    window.status_bg_checkbox.widget.click()
    assert not window.settings.subtract_background
    assert (
        not window.camera_controls.bg_checkbox.get()
        and not window.status_bg_checkbox.get()
    )

    monkeypatch.setattr(window.acquisition, "background_exists", lambda: True)
    window.status_bg_checkbox.widget.click()
    assert window.settings.subtract_background
    assert window.camera_controls.bg_checkbox.get() and window.status_bg_checkbox.get()
    window.camera_controls.bg_checkbox.widget.click()
    assert not window.settings.subtract_background
    assert not window.status_bg_checkbox.get()

    window.camera_controls.bg_checkbox.widget.click()
    assert window.status_bg_checkbox.get()
    window.signals.background_switched_off.emit()
    assert not window.settings.subtract_background
    assert (
        not window.camera_controls.bg_checkbox.get()
        and not window.status_bg_checkbox.get()
    )


def test_imported_ini_restores_typed_controls_from_strings(
    qapp: QApplication, tmp_path: Path
):
    from src.gui.main_window import MainWindow
    from src.gui.saved_state import import_gui_state

    path, ini = tmp_path / "state", tmp_path / "gui_state.ini"
    ini.write_text(
        "[value]\ngrid_lines=7\nmetrics_history_s=42\nfit_average_frames=5\ncamera_average_frames=4\nprofile_show_fit=false\nmetric_visible_mean=false\n",
        encoding="utf-8",
    )
    import_gui_state(ini, saved_in(path)())
    window = MainWindow(open_profile=saved_in(path))
    try:
        run_events_for(0.2)
        assert window.display_controls.grid_lines_selector.get() == 7
        assert window.metrics_controls.metrics_seconds_selector.get() == 42
        assert window.settings.analysis_average_frames == 5
        assert window.settings.camera_average_frames == 4
        assert window.settings.metrics_average_frames == 1
        assert not window.profile_panels["profile"].show_fit.get()
        assert window.profile_panels["profile_max"].show_fit.get()
        assert not window.metrics_controls.metric_checkboxes["mean"].get()
        assert (
            "Could not restore"
            not in present(window.output_terminal).widget.toPlainText()
        )
    finally:
        window.close()


def test_gui_profile_round_trips_settings_on_next_start(
    qapp: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    from PySide6.QtWidgets import QFileDialog
    from src.gui.main_window import MainWindow

    profile = tmp_path / "settings.json"
    first = MainWindow(open_profile=saved_in(tmp_path / "first"))
    first.show()
    run_events_for(0.05)
    try:
        first.display_controls.grid_lines_selector.set_and_trigger(7)
        first.display_controls.cmap_min_selector.set_and_trigger(12.5)
        first.metrics_controls.record_checkboxes["d80"].set_and_trigger(False)
        first.gui_state.setValue("camera/HIKMICRO Mini2/gain", 3.75)
        first.gui_state.setValue("sidebar/section_order", ["Colors", "Camera"])
        monkeypatch.setattr(QFileDialog, "getSaveFileName", returns((str(profile), "")))
        first.advanced_controls.save_gui_profile()
        assert profile.is_file()
    finally:
        first.close()

    second_path = tmp_path / "second"
    second = MainWindow(open_profile=saved_in(second_path))
    second.show()
    run_events_for(0.05)
    try:
        second.display_controls.grid_lines_selector.set_and_trigger(3)
        notices = []
        monkeypatch.setattr(QFileDialog, "getOpenFileName", returns((str(profile), "")))
        monkeypatch.setattr(QMessageBox, "information", records(notices))
        second.advanced_controls.load_gui_profile()
        assert second.display_controls.grid_lines_selector.get() == 3
        assert "next time" in str(notices[0][-1])
    finally:
        second.close()

    restored = MainWindow(open_profile=saved_in(second_path))
    restored.show()
    try:
        run_events_for(0.1)
        assert restored.display_controls.grid_lines_selector.get() == 7
        assert restored.display_controls.cmap_min_selector.get() == 12.5
        assert not restored.metrics_controls.record_checkboxes["d80"].get()
        assert (
            restored.gui_state.value("camera/HIKMICRO Mini2/gain", type=float) == 3.75
        )
        assert restored._sidebar_order[2:4] == ["Image", "Camera"]
        assert not restored.gui_state.contains("profile/pending")
    finally:
        restored.close()


def test_unrelated_json_is_not_queued_as_gui_settings(
    window: "MainWindow", tmp_path: Path
):
    path = tmp_path / "not-a-profile.json"
    path.write_text('{"settings": {}}', encoding="utf-8")
    with pytest.raises(ValueError, match="Camaconda GUI settings"):
        window.gui_state.load_profile(path)
    assert not window.gui_state.contains("profile/pending")


def test_image_annotations_crosshairs_contours_and_saturation(window: "MainWindow"):
    from src import config

    display = window.display_controls
    assert display.highlight_saturated_checkbox.get()  # on by default
    assert display.saturation_percent_selector.get() == 99.0
    assert window.settings.saturation_percent == 99.0
    assert all(c.get() for c in display.beam_contour_checkboxes.values())
    window.advanced_controls.simulated_beam_checkbox.set_and_trigger(True)
    for checkbox in display.beam_contour_checkboxes.values():
        checkbox.set_and_trigger(True)
    for checkbox in display.crosshair_checkboxes.values():
        checkbox.set_and_trigger(True)
    assert window.settings.fit_enabled  # the fit crosshair needs the fit
    window.docks["roi"].raise_()
    deadline = time.monotonic() + 30
    points: dict[str, tuple[float, float]] = {}
    while time.monotonic() < deadline:
        run_events_for(0.1)
        annotations = window.shared.annotations.get()
        points = annotations.crosshairs(
            window.settings,
            window.shared.beam_sizes.get(),
            window.shared.fit_result.get(),
        )
        if len(points) == 3 and all(annotations.contours):
            break
    assert set(points) == {"peak", "centroid", "fit"}
    fwhm, wide = window.shared.annotations.get().contours
    assert fwhm and wide  # 50 % and 13.5 % outlines of the simulated beam
    assert cv2.contourArea(max(wide, key=cv2.contourArea)) > cv2.contourArea(
        max(fwhm, key=cv2.contourArea)
    )
    display.beam_contour_checkboxes[0.5].set_and_trigger(False)  # each level alone
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        run_events_for(0.1)
        fwhm, wide = window.shared.annotations.get().contours
        if not fwhm:
            break
    assert not fwhm and wide

    camera = present(window._camera)
    display.colormap_dropdown.set_and_trigger(
        "Jet"
    )  # this palette does not include white
    assert config.SATURATED_COLOR == (255, 255, 255)
    # The beam exceeds this cutoff, while the clipped background fraction varies.
    camera.full_scale = camera.zero_level + 1
    highlighted_pixels = None
    for highlight in (True, False):
        previous_rgb = window.shared.display_rgb.get()
        display.highlight_saturated_checkbox.set_and_trigger(highlight)
        deadline = time.monotonic() + 5
        has_highlight = not highlight
        while time.monotonic() < deadline:
            run_events_for(0.1)
            rgb = window.shared.display_rgb.get()
            if rgb is None or rgb is previous_rgb:
                continue
            if highlight:
                highlighted_pixels = window.shared.annotations.get().saturated
            if highlighted_pixels is None or not highlighted_pixels.any():
                continue
            white = np.all(rgb[highlighted_pixels] == config.SATURATED_COLOR, axis=-1)
            has_highlight = float(white.mean()) > 0.90
            if has_highlight == highlight:
                break
        assert has_highlight == highlight
    # A threshold above the brightest pixel highlights nothing.
    camera.full_scale = camera.zero_level + 10_000
    display.highlight_saturated_checkbox.set_and_trigger(True)
    display.saturation_percent_selector.set_and_trigger(100.0)
    assert window.settings.saturation_percent == 100.0
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        run_events_for(0.1)
        if window.shared.annotations.get().saturated is None:
            break
    assert window.shared.annotations.get().saturated is None


def test_annotation_checkboxes_choose_what_saved_images_show(window: "MainWindow"):
    boxes = window.save_controls.annotation_checkboxes
    assert window.settings.hidden_annotations == frozenset()
    assert all(box.get() and box.objectName() for box in boxes.values())
    boxes["fit_center"].set_and_trigger(False)
    boxes["roi"].set_and_trigger(False)
    assert window.settings.hidden_annotations == {"fit_center", "roi"}
    boxes["roi"].set_and_trigger(True)
    assert window.settings.hidden_annotations == {"fit_center"}


def test_fit_width_inputs_default_blank_and_can_be_cleared(window: "MainWindow"):
    assert (
        window.fit_controls.fit_center_outside_roi.get()
        and window.fit_controls.fit_width_larger_than_roi.get()
    )
    minimum, maximum = window.fit_controls.fit_width_fields
    assert not minimum.widget.lineEdit().text().strip()
    assert not maximum.widget.lineEdit().text().strip()
    assert window.settings.fit_width_limits_px == (None, None)
    assert minimum.widget.decimals() == 0
    text = "15.25"
    assert minimum.widget.validate(text, len(text))[0] != QValidator.State.Acceptable
    minimum.set_and_trigger(15)
    maximum.set_and_trigger(10)
    assert window.settings.fit_width_limits_px == (15, 10)
    assert (
        not window.fit_controls.fit_width_message.isHidden()
    )  # its section may be folded
    minimum.widget.lineEdit().clear()
    QTest.keyClick(minimum.widget, Qt.Key.Key_Return)
    assert window.settings.fit_width_limits_px == (None, 10)
    assert window.fit_controls.fit_width_message.isHidden()


def test_micrometer_width_fields_depend_on_camera_pixel_size(window: "MainWindow"):
    unit = window.fit_controls.fit_width_unit
    model = unit.widget.model()
    assert isinstance(model, QStandardItemModel)
    physical_item = present(model.item(1))
    assert not physical_item.isEnabled()
    window._set_pixel_size(2.5)
    assert physical_item.isEnabled()
    unit.set_and_trigger("µm")
    assert all(field.isHidden() for field in window.fit_controls.fit_width_fields)
    field = window.fit_controls.fit_width_um_fields[0]
    assert not field.isHidden() and field.isEnabled()
    field.set_and_trigger(25)
    window._set_pixel_size(None)
    assert not field.isEnabled()
    assert window.settings.fit_width_limits_um == (25, None)
    assert "Camera → Pixel size" in window.fit_controls.fit_width_message.text()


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

    from src.core.acquisition import METRIC_KEYS, POSITION_KEYS, SIZE_KEYS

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
    narrow, wide = metrics.mean_plot, metrics.max_plot  # in the same column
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


def test_metrics_default_layout_matches_the_six_plot_view(window: "MainWindow"):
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

    left = [
        metrics.plot_docks[plot]
        for plot in (metrics.max_plot, metrics.mean_plot, metrics.int_plot)
    ]
    right = [
        metrics.plot_docks[plot]
        for plot in (
            metrics.avg_plot,
            metrics.position_plots["fit_x"],
            metrics.position_plots["fit_y"],
        )
    ]
    assert {metrics.plot_docks[plot] for plot in metrics._shown_plots} == set(
        left + right
    )
    assert left[0].x() < right[0].x()
    assert left[0].width() / (left[0].width() + right[0].width()) == pytest.approx(
        0.61, abs=0.04
    )
    for column in (left, right):
        assert len({dock.x() for dock in column}) == 1
        assert column[0].y() < column[1].y() < column[2].y()
        assert column[0].height() / sum(
            dock.height() for dock in column
        ) == pytest.approx(0.56, abs=0.04)
    for left_dock, right_dock in zip(left, right, strict=True):
        assert left_dock.y() == pytest.approx(right_dock.y(), abs=3)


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
        plots = (metrics.max_plot, metrics.mean_plot, metrics.int_plot)
        heights.append([metrics.plot_docks[plot].height() for plot in plots])
        window.docks["full"].raise_()
        run_events_for(0.1)
        window.close()
    for top, *rest in heights:  # the tall top row of the default layout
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
    from src.gui.plots import ProfilePlot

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
    from src.gui.plots import MaxOnExposure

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
    from src.gui.plots import MaxOnExposure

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
    from src.gui.plots import MetricsTimePlots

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


def test_empty_contour_rate_means_no_limit(window: "MainWindow"):
    selector = window.display_controls.contour_rate_selector
    assert window.settings.contour_rate_hz == selector.get() == 15
    editor = selector.widget.lineEdit()
    editor.clear()
    QTest.keyClick(editor, Qt.Key.Key_Return)
    assert window.settings.contour_rate_hz == 0
    assert not editor.text().strip()


def test_line_width_limits_reach_the_settings(window: "MainWindow"):
    for key, selector in window.display_controls.line_width_selectors.items():
        assert getattr(window.settings, key) == selector.get() > 0
        selector.set_and_trigger(250)
        assert getattr(window.settings, key) == 250
        editor = selector.widget.lineEdit()
        editor.clear()
        QTest.keyClick(editor, Qt.Key.Key_Return)
        assert getattr(window.settings, key) == 0


def test_contour_levels_use_the_whole_image_unless_chosen(window: "MainWindow"):
    yy, xx = np.mgrid[0:100, 0:200]
    weak, strong = (np.exp(-((xx - x) ** 2 + (yy - 50) ** 2) / 200) for x in (50, 150))
    frame = (100 * weak + 1000 * strong).astype(np.float32)
    bounds = (0, 0, 100, 100)  # only the weak beam
    contours = window.acquisition._beam_contours
    assert contours(frame, bounds) == ((), ())
    assert all(contours(frame, None))
    window.display_controls.contours_of_region_checkbox.set_and_trigger(True)
    assert all(contours(frame, bounds))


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
            for key in window._bottom_order
            if key not in {"roi_mean", "fit_error", "fit_minor", "fps", "d80"}
        ),
    ]
    monkeypatch.setattr("src.gui.main_window.edit_item_order", returns(order))
    window._last_status = Status(
        d80_px=61,
        mean_percent=15,
        fps=22,
        fit_summary=FitSummary.from_fit((1, 2, 3, 4, 5, 0, 0, 0.1), None),
    )
    window._edit_bottom_order()
    assert window.status_readouts.text().startswith(
        "ROI mean: 15.0 %  |  Fit: Err: 10 % · Minor: 4 [px]  |  FPS: 22  |  D80: 61 px"
    )
    assert window.gui_state.value("bottom_bar/readout_order", type=list) == order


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
        "metrics" not in window._visible_docks and not window.settings.metrics_enabled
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
    first, second = metrics.avg_plot, metrics.position_plots["peak_x"]

    _wait_for_metrics_layout(metrics)
    assert first.viewport().updatesEnabled()
    area = metrics.plot_area
    area.resizeDocks(
        [metrics.plot_docks[first], metrics.plot_docks[second]],
        [200, 700],
        Qt.Orientation.Horizontal,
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


def test_no_setting_or_line_plot_changes_on_wheel(window: "MainWindow"):
    """The wheel scrolls: it never changes a setting or zooms a line plot."""
    from PySide6.QtWidgets import QAbstractSpinBox, QComboBox, QSlider
    from src.gui.plots import LazyPlotPanel, LivePlot

    for section in window.findChildren(CollapsibleSection):
        section.set(True)
    for key in ("averaging", "auto_exposure", "exposure"):
        window.bar_controls.button_places[key].set_and_trigger(BarPlacement.BOTTOM)
    window.diff_panel.compare_button.click()  # its dialog too
    run_events_for(0.1)

    def wheel_on(widget: QWidget) -> None:
        for delta in (QPoint(0, -120), QPoint(0, 120)):
            QApplication.sendEvent(
                widget,
                QWheelEvent(
                    QPointF(5, 5), QPointF(widget.mapToGlobal(QPoint(5, 5))),
                    QPoint(), delta, Qt.MouseButton.NoButton,
                    Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase,
                    False,
                ),
            )  # fmt: skip

    inputs = window.findChildren(QComboBox) + window.findChildren(QAbstractSpinBox)
    inputs += window.findChildren(QSlider)
    assert len(inputs) > 50  # the sidebar, its Important copies, bars and tabs
    for widget in inputs:
        widget.setEnabled(True)
        if isinstance(widget, QComboBox):
            if widget.count() < 2:
                widget.addItems(["a", "b", "c"])
            widget.setCurrentIndex(1)
            before = widget.currentIndex()
            wheel_on(widget)
            assert widget.currentIndex() == before, widget.objectName()
        else:
            before = widget.text() if isinstance(widget, QAbstractSpinBox) else None
            value = widget.value() if isinstance(widget, QSlider) else None
            wheel_on(widget)
            if isinstance(widget, QSlider):
                assert widget.value() == value
            else:
                assert widget.text() == before, widget.objectName()
    for panel in window.findChildren(LazyPlotPanel):
        panel.build_plots()
    plots = window.findChildren(LivePlot)
    assert len(plots) > 20  # Metrics, profiles, Long-term and M²
    for plot in plots:
        view_box = plot.getViewBox()
        view_box.setRange(xRange=(0, 10), yRange=(0, 10), padding=0)
        ranges = view_box.viewRange()
        wheel_on(plot.viewport())
        assert view_box.viewRange() == ranges
    present(window.diff_panel.comparison).close()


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


def test_3d_plot_popup_opens_on_click_and_leaves_right_drag_available(
    window: "MainWindow",
):
    window.docks["height_map"].raise_()
    run_events_for(0.1)
    panel = window.height_map_panel
    canvas = panel._input  # the OpenGL window, or the install hint without PyOpenGL
    pos = panel.canvas.rect().center()
    menu = panel._plot_popup
    no_keys = Qt.KeyboardModifier.NoModifier
    QTest.mousePress(canvas, Qt.MouseButton.RightButton, no_keys, pos)
    QTest.mouseMove(canvas, pos + QPoint(50, 0))
    QTest.mouseRelease(canvas, Qt.MouseButton.RightButton, no_keys, pos + QPoint(50, 0))
    run_events_for(0.05)
    assert menu is not None
    assert not menu.isVisible()
    QTest.mouseClick(canvas, Qt.MouseButton.RightButton, no_keys, pos)
    run_events_for(0.05)
    assert menu.isVisible()
    texts = {action.text() for action in menu.actions()}
    assert texts.isdisjoint({"Colors", "Color range"})
    assert {
        "View",
        "Height limits",
        "Detail (points per side)…",
        "Gaussian fit",
        "Match Full Image colors",
        "Distinguish below surface",
    } <= texts
    menu.close()
    QTest.mouseDClick(canvas, Qt.MouseButton.LeftButton, no_keys, pos)
    assert menu.isVisible()
    menu.close()


def test_status_bar_keeps_summary_of_multiline_log(window: "MainWindow"):
    terminal = window.output_terminal
    assert terminal is not None
    # Only the first line goes to the status bar, shortened to 24 characters.
    terminal.log(
        "[Warning] Restore of the settings failed\n"
        "Supported signatures:\n  Qt.setValue(val: int)"
    )
    run_events_for(0.1)
    assert window.status_message.text() == "[Warning] Restore of ..."
    assert window.status_message.toolTip() == "[Warning] Restore of the settings failed"
    assert window.status_message.isHidden()  # the open sidebar shows messages
    window.sidebar.set_expanded_state(False)
    run_events_for(0.1)
    assert not window.status_message.isHidden()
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
    assert window.status_message.isHidden()
    assert (
        "Message while hidden" in present(window.output_terminal).widget.toPlainText()
    )
    window.bar_controls.messages.set_and_trigger(BarPlacement.BOTTOM)
    assert window.status_message.isVisible()
    assert window.status_message.toolTip() == "Message while hidden"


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
    status = Status(d4s_px=(4.0, 8.0, 30.0))
    values = readout_values(
        status,
        fit_enabled=False,
        pixel_size_um=None,
        normalize_d80=False,
        marker_positions={},
    )
    assert values["d4s_angle"] == ("D4σ angle", 30.0, "°")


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


def test_steady_metric_y_range_and_symmetric_plot_columns():
    from src.core.utils import flip_y
    from src.gui.plots import _plot_columns, _steady_range

    assert _steady_range((0, 10), (2, 8)) == (0, 10)  # small change: kept
    assert _steady_range((0, 100), (2, 8)) == pytest.approx((1.4, 8.6))
    assert _steady_range((3, 10), (2, 8)) == pytest.approx((1.4, 8.6))
    assert _plot_columns(3, 2.0) == 1  # three stacked, not two plus one
    assert _plot_columns(4, 2.0) == 2
    assert flip_y(0, 10) == 9 and flip_y(None, 10) is None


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
    window._last_bottom_update = float("-inf")
    window._on_status(Status(fps=30, mean_percent=1.234))
    assert window.status_readouts.text() == "ROI mean: 1.23 %"
    assert "FPS:" not in window.status_readouts.text()
    window._on_status(Status(max_percent=125, mean_percent=345.6))
    assert window.status_readouts.text() == "ROI mean: 1.23 %"
    assert window.get_banner_showing_state()
    run_events_for(0.3)
    assert window.status_readouts.text() == "ROI mean: 346 %"
    window.bar_controls.readout_places["roi_mean"].set_and_trigger(BarPlacement.OFF)
    window.bar_controls.readout_places["clipped"].set_and_trigger(BarPlacement.BOTTOM)
    window._on_status(Status(clipped_pixels=(0, 1000)))
    run_events_for(0.3)
    assert window.status_readouts.text() == "Clipped: 0"
    window._on_status(Status(clipped_pixels=(12, 200000)))
    run_events_for(0.3)
    assert window.status_readouts.text() == "Clipped: 12 px (0.006 %)"
    window.bar_controls.readout_places["clipped"].set_and_trigger(BarPlacement.OFF)
    window.bar_controls.readout_places["roi_mean"].set_and_trigger(BarPlacement.BOTTOM)

    window.bar_controls.readout_places["fit_error"].set_and_trigger(BarPlacement.BOTTOM)
    window._on_status(
        Status(fit_summary=FitSummary.from_fit((1, 2, 3, 4, 5, 0, 0, 0.004567), None))
    )
    run_events_for(0.3)
    assert "Fit: Err: 0.46 %" in window.status_readouts.text()
    window.fit_controls.symmetric_fit_checkbox.set_and_trigger(True)
    assert window.settings.symmetric_fit and "Err" not in window.status_readouts.text()


def test_peak_coordinate_plots_track_extremes_and_pin_first_value(window: "MainWindow"):
    from src.core.acquisition import METRIC_KEYS, POSITION_KEYS, SIZE_KEYS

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
    from src.core.acquisition import METRIC_KEYS, POSITION_KEYS, SIZE_KEYS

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
    from src.gui.plots import MetricTimePlot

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
    from src.core.acquisition import METRIC_KEYS, POSITION_KEYS, SIZE_KEYS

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
    from src.core.acquisition import METRIC_KEYS, POSITION_KEYS, SIZE_KEYS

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


def test_bottom_fit_readings_include_error_and_constraint_warning(window: "MainWindow"):
    from cameras import Camera
    from src.analysis.processing import FitSummary

    for key in ("fit_x", "fit_y", "fit_average"):  # the top bar: no fit readouts
        window.bar_controls.readout_places[key].set_and_trigger(BarPlacement.OFF)
    window.bar_controls.readout_places["fit_minor"].set_and_trigger(BarPlacement.BOTTOM)
    window.bar_controls.readout_places["fit_error"].set_and_trigger(BarPlacement.OFF)
    window.bar_controls.readout_places["fps"].set_and_trigger(BarPlacement.TOP)
    window._last_status = Status(
        fps=20,
        fit_summary=FitSummary.from_fit((1, 2, 3, 4, 5, 0, 0, 0.12), None),
        fit_limits=("min width [px]", "ROI edge", "ROI width", "max width [µm]"),
    )
    window._refresh_bottom_bar()
    fit = window.status_readouts
    assert "Fit: Err: 12 %" in fit.text()
    assert "fit limit" not in fit.text()  # the quality readout reports it
    window.acquisition.camera.camera = Camera()
    window._refresh_quality()
    hover = present(window._quality)[1]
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
    window._last_status = Status(fps=20, max_percent=50)
    window._refresh_bottom_bar()
    assert [text.split(":")[0] for text, *_ in fit.fit_segments] == names
    assert "Fit: Err: -- % · Minor: -- [px]" in fit.text()
    window._last_status = Status()  # no camera
    window._refresh_bottom_bar()
    assert "Fit:" not in fit.text()
    window._last_status = Status(fps=20, max_percent=50)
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
    window._last_status = Status(
        fit_summary=FitSummary.from_fit((1, 2, 3, 61, 63.5, 0, 0, 0), None),
        d4s_px=(61, 63.5, 0),
        d80_px=61,
    )
    window._refresh_bottom_bar()
    assert window.status_readouts.text().startswith(
        "Fit: Err: 0 % · Minor: 61 · Major: 63.5 · Diam: 62.2 · H-pos: 2.00 · "
        "V-pos: 3.00 [px]  |  "
    )
    assert "D4σ min: 61 px" in window.status_readouts.text()
    assert "D4σ avg: 62.2 px" in window.status_readouts.text()
    assert "D80: 61 px" in window.status_readouts.text()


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


def test_marker_drag_uses_circle_interior_and_prefers_x_on_overlap(
    window: "MainWindow",
):
    view = window.image_view
    viewport = view.viewport()
    window.display_controls.show_circle_checkbox.set_and_trigger(True)
    run_events_for(0.1)
    original = view.circle_marker.center_in_image()
    press = view.mapFromScene(original)
    QTest.mousePress(viewport, Qt.MouseButton.LeftButton, pos=press)
    assert view.circle_marker.is_interacting()
    target = press + QPoint(20, 0)
    QTest.mouseMove(viewport, target)
    QTest.mouseRelease(viewport, Qt.MouseButton.LeftButton, pos=target)
    assert view.circle_marker.center_in_image().x() > original.x()

    window.display_controls.show_x_checkbox.set_and_trigger(True)
    center = view.x_marker.center_in_image()
    view.circle_marker.set_center(center.x(), center.y())
    press = view.mapFromScene(center)
    QTest.mousePress(viewport, Qt.MouseButton.LeftButton, pos=press)
    assert view.x_marker.is_interacting()
    assert not view.circle_marker.is_interacting()
    QTest.mouseRelease(viewport, Qt.MouseButton.LeftButton, pos=press)


def test_circle_is_resized_by_its_edge(
    window: "MainWindow", monkeypatch: pytest.MonkeyPatch
):
    view = window.image_view
    window.display_controls.show_circle_checkbox.set_and_trigger(True)
    run_events_for(0.1)
    circle = view.circle_marker
    center, radius = circle.center_in_image(), circle.half_size_in_image()

    def drag(start: QPointF, end: QPointF) -> None:
        viewport = view.viewport()
        press, target = view.mapFromScene(start), view.mapFromScene(end)
        QTest.mousePress(viewport, Qt.MouseButton.LeftButton, pos=press)
        QTest.mouseMove(viewport, target)
        QTest.mouseRelease(viewport, Qt.MouseButton.LeftButton, pos=target)

    def center_pixels() -> np.ndarray:
        picture = (
            view.viewport()
            .grab()
            .toImage()
            .convertToFormat(QImage.Format.Format_RGB888)
        )
        middle = view.mapFromScene(center)
        return np.array(
            [
                picture.pixelColor(middle.x() + dx, middle.y()).red()
                for dx in range(-5, 6)
            ]
        )

    idle = center_pixels()
    press = view.mapFromScene(center)
    QTest.mousePress(view.viewport(), Qt.MouseButton.LeftButton, pos=press)
    assert (center_pixels() != idle).sum() >= 8  # a cross while it is held
    QTest.mouseRelease(view.viewport(), Qt.MouseButton.LeftButton, pos=press)
    np.testing.assert_array_equal(center_pixels(), idle)
    shown: list[float] = []
    draw = view._draw_circle_diameter

    def record(painter: QPainter) -> None:
        shown.append(2 * circle.half_size_in_image())
        draw(painter)

    monkeypatch.setattr(view, "_draw_circle_diameter", record)
    edge = view.mapFromScene(center + QPointF(radius, 0))
    QTest.mousePress(view.viewport(), Qt.MouseButton.LeftButton, pos=edge)
    view.viewport().grab()
    assert shown == [2 * radius]  # the diameter while the edge is held
    QTest.mouseRelease(view.viewport(), Qt.MouseButton.LeftButton, pos=edge)
    view.viewport().grab()
    assert len(shown) == 1
    drag(center + QPointF(radius, 0), center + QPointF(0, 60))  # any direction
    assert circle.center_in_image() == center
    assert circle.half_size_in_image() == pytest.approx(60, abs=3)
    drag(center + QPointF(60, 0), center + QPointF(9999, 0))  # up to the image's edge
    assert circle.center_in_image() == center
    bounds = view.sceneRect()
    assert circle.half_size_in_image() == pytest.approx(
        min(center.x(), center.y(), bounds.right() - center.x()), abs=1
    )
    circle.set_diameter(120)
    drag(center, center + QPointF(20, 0))  # the inside moves it
    assert circle.center_in_image().x() == pytest.approx(center.x() + 20, abs=3)
    assert circle.half_size_in_image() == 60
    circle.set_view_scale(0.01)  # a chosen size stays when zoomed out
    assert circle.half_size_in_image() == 60
    state = view.get_saved_state()
    circle.set_diameter(30)
    view.restore_saved_state(state)
    assert circle.half_size_in_image() == 60


def test_marker_positions_survive_the_small_image_without_a_camera(
    window: "MainWindow",
):
    large = QPixmap(1920, 1200)
    first, second = ImageView(large), ImageView(QPixmap(640, 512))
    first.x_marker.set_center(1500, 900, user_positioned=True)
    first.circle_marker.set_center(1300, 600, user_positioned=True)
    first.circle_marker.set_diameter(900)
    state = first.get_saved_state()
    second.restore_saved_state(state)
    assert second.sceneRect().contains(second.x_marker.center_in_image())
    assert second.get_saved_state() == state  # closed again without a camera
    second.setPixmap(large)
    assert second.x_marker.center_in_image() == QPointF(1500, 900)
    assert second.circle_marker.center_in_image() == QPointF(1300, 600)
    assert second.circle_marker.half_size_in_image() == 450


def test_new_markers_appear_in_the_middle_of_the_view(window: "MainWindow"):
    view = window.image_view
    view.set_zoom_enabled(True, QRectF(20, 30, 100, 80))
    for checkbox, marker in (
        (window.display_controls.show_x_checkbox, view.x_marker),
        (window.display_controls.show_circle_checkbox, view.circle_marker),
    ):
        checkbox.set_and_trigger(True)
        offset = marker.center_in_image() - view.visible_image_rect().center()
        assert offset.manhattanLength() < 1


@pytest.mark.parametrize("checkbox", ["sidebar", "status_bar"])
def test_subtraction_captures_missing_background_once(
    window: "MainWindow",
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    checkbox: str,
):
    from src import config

    monkeypatch.setattr(config, "CAMERA_DATA_DIR", tmp_path)
    window.advanced_controls.simulated_beam_checkbox.set_and_trigger(True)
    run_events_for(1.0)
    assert window.acquisition.camera.connected
    assert not window.acquisition.background_exists()
    assert window.display_controls.colormap_dropdown.get() == "Default"

    window.camera_controls.bg_seconds_selector.set(0.2)
    clicked = (
        window.camera_controls.bg_checkbox
        if checkbox == "sidebar"
        else window.status_bg_checkbox
    )
    clicked.widget.click()
    pending = window._background_request
    assert pending is not None
    assert not window.settings.subtract_background
    for button in (window.camera_controls.bg_checkbox, window.status_bg_checkbox):
        assert not button.isEnabled() and not button.get()
        button.widget.click()
    assert window._background_request is pending

    deadline = time.monotonic() + 5
    while not window.shared.background_subtracted.get() and time.monotonic() < deadline:
        run_events_for(0.1)
    assert window.acquisition.background_exists()
    assert window.shared.background_subtracted.get()
    assert (
        window.camera_controls.bg_checkbox.isEnabled()
        and window.camera_controls.bg_checkbox.get()
    )
    assert window.status_bg_checkbox.isEnabled() and window.status_bg_checkbox.get()


def test_failed_auto_background_capture_leaves_subtraction_off(
    window: "MainWindow", tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    from src import config

    def fail_save(*_args):
        raise OSError("simulated write failure")

    monkeypatch.setattr(config, "CAMERA_DATA_DIR", tmp_path)
    monkeypatch.setattr("src.core.acquisition.save_background_image", fail_save)
    window.advanced_controls.simulated_beam_checkbox.set_and_trigger(True)
    run_events_for(1.0)
    window.camera_controls.bg_seconds_selector.set(0.0)
    window.status_bg_checkbox.widget.click()
    assert window._background_request is not None
    deadline = time.monotonic() + 5
    while window._background_request is not None and time.monotonic() < deadline:
        run_events_for(0.1)
    assert window._background_request is None
    assert not window.settings.subtract_background
    assert (
        window.camera_controls.bg_checkbox.isEnabled()
        and not window.camera_controls.bg_checkbox.get()
    )
    assert window.status_bg_checkbox.isEnabled() and not window.status_bg_checkbox.get()


def test_saved_subtraction_preference_does_not_capture_on_startup(
    qapp: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    from src import config
    from src.gui.main_window import MainWindow

    monkeypatch.setattr(config, "CAMERA_DATA_DIR", tmp_path / "backgrounds")
    path = tmp_path / "state"
    selection = {"active": "simulated", "last_camera": ""}
    save_values(
        path,
        {"camera/source_selection": selection, "value/subtract_background": True},
    )
    window = MainWindow(open_profile=saved_in(path))
    try:
        window.show()
        run_events_for(1.0)
        assert window.acquisition.camera.connected
        assert window._background_request is None
        assert not window.acquisition.background_exists()
        assert not window.settings.subtract_background
    finally:
        window.close()


def test_sidebar_wheel_scrolls_without_changing_controls(window: "MainWindow"):
    image = window._sidebar_sections["Image"]
    image.set(True)
    for section in image.findChildren(type(image)):
        section.set(True)
    run_events_for(0.1)
    window.camera_controls.gain_selector.setEnabled(True)
    window.camera_controls.gain_selector.set_slider_range((0, 20))
    controls = (
        (
            window.display_controls.colormap_dropdown.widget,
            window.display_controls.colormap_dropdown.get,
        ),
        (
            window.display_controls.grid_lines_selector.widget,
            window.display_controls.grid_lines_selector.get,
        ),
        (
            window.camera_controls.gain_selector.slider,
            window.camera_controls.gain_selector.get,
        ),
    )
    scrollbar = window.sidebar.verticalScrollBar()
    for widget, get in controls:
        scrollbar.setValue(0)
        original = get()
        assert widget is not None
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


def test_dragging_the_3d_view_pauses_the_side_panels(
    window: "MainWindow", monkeypatch: pytest.MonkeyPatch
):
    window.current_image = np.zeros((40, 60, 3), dtype=np.uint8)
    window._visible_docks = {"full", "roi"}
    shown: list[tuple[object, ...]] = []
    monkeypatch.setattr(window, "_update_roi_view", records(shown))
    window.height_map_panel._set_dragging(True)
    window._last_interaction_display_t = 0.0
    window._repaint_image()
    assert shown == []  # the full image updated, the ROI view waits
    window.height_map_panel._set_dragging(False)
    window._layout_interaction_deadline = 0.0
    window._last_interaction_aux_t = 0.0
    window._repaint_image()
    assert len(shown) == 1
    window.image_view.set_zoom_enabled(True)
    window.image_view.zoom_by(2)  # moving the image: a rare redraw is enough
    now = time.perf_counter()
    window._last_interaction_display_t = 0.0
    window._last_interaction_aux_t = now - 2 * config.INTERACTIVE_SIDE_PANEL_REFRESH_S
    window._repaint_image()
    assert len(shown) == 1


def test_height_map_follows_new_frames_and_keeps_the_view(window: "MainWindow"):
    panel = window.height_map_panel
    first = np.arange(16).reshape(4, 4)
    panel.update_map(first, (0, 15), "Default", lambda values: values)
    panel.view_buttons["Left"].click()
    panel.update_map(first + 20, (20, 35), "Default", lambda values: values)
    assert panel.height_limits == (20, 35)
    assert panel.view_angles == (0, 180)
    # image rows go down: the top row lies at +y, the left column at -x
    x, y, z = panel._to_world(np.array([0, 3]), np.array([0, 3]), np.array([20, 35]))
    assert x[0] < x[1] and y[0] > y[1] and z[0] == 0 and z[1] == panel.BOX_HEIGHT


def test_height_map_shading_lights_slopes_facing_the_camera_light(window: "MainWindow"):
    from src.gui.panels import _AMBIENT, _camera_light, _hillshade

    panel = window.height_map_panel
    rows, cols = np.mgrid[0:41, 0:41]
    # a gentle bump: steep flanks would tilt past the light and darken again
    frame = 20 * np.exp(-(((cols - 20) / 8) ** 2 + ((rows - 20) / 8) ** 2))
    panel.restore_saved_state((0, 100))
    panel.update_map(frame, (0, 100), "Default", lambda image: image)
    x, y, z = panel._to_world(panel._columns, panel._rows, present(panel._heights))
    light = _camera_light(*panel.view_angles)
    assert np.linalg.norm(light) == pytest.approx(1) and light[2] > 0
    shade = _hillshade(x, y, z, light)
    # flanks 8 px from the peak, towards and away from the light (scene +y = image up)
    dx, dy = 8 * light[:2] / np.linalg.norm(light[:2])
    lit = shade[round(20 - dy), round(20 + dx)]
    dark = shade[round(20 + dy), round(20 - dx)]
    assert lit > shade[0, 0] > dark
    assert shade.min() >= _AMBIENT and shade.max() <= 1.0
    unshaded = present(panel._colors).copy()
    panel.shading.set_and_trigger(False)
    panel.shading.set_and_trigger(True)
    assert np.array_equal(
        present(panel._colors), unshaded
    )  # redraws never darken twice


def test_height_map_can_shrink_and_fit_wire_matches_the_beam(window: "MainWindow"):
    panel = window.height_map_panel
    assert panel.minimumSizeHint().width() < 330
    rows, cols = np.mgrid[0:81, 0:101]
    frame = 70 * np.exp(-8 * (((cols - 40) / 30) ** 2 + ((rows - 35) / 25) ** 2)) + 5
    panel.update_map(
        frame, (0, 100), "Default", lambda image: image,
        fit=(70, 40, 35, 30, 25, 0.0, 5, 0),
    )  # fmt: skip
    assert (panel._columns[-1], panel._rows[-1]) == (100, 80)
    wire = panel._fit_segments
    assert (wire[:, :, 0].min(), wire[:, :, 0].max()) == (0, 100)
    assert (wire[:, :, 1].min(), wire[:, :, 1].max()) == (0, 80)
    peak = wire.reshape(-1, 3)[wire[:, :, 2].argmax()]
    assert peak == pytest.approx((40, 35, 75))  # on the measured peak
    panel.restore_saved_state((10, 65))
    assert panel.height_limits == (10, 65)


def test_height_map_can_fix_either_limit_and_set_custom_range(window: "MainWindow"):
    panel = window.height_map_panel
    frame = np.arange(16).reshape(4, 4)

    def show(values: np.ndarray) -> None:
        panel.update_map(values, (0, 50), "Gray", lambda data: data)

    show(frame)
    initial_low, initial_high = panel.height_limits
    lock_min, lock_max = panel.height_locks
    min_field, max_field = panel.height_fields

    lock_min.click()
    show(frame + 20)
    assert panel.height_limits[0] == initial_low
    assert panel.height_limits[1] == 35  # the new maximum

    lock_max.click()
    max_field.widget.setValue(29)
    min_field.widget.setValue(-7)
    show(frame + 20)
    assert panel.height_limits == (-7, 29)
    max_field.widget.setValue(-10)
    assert max_field.get() == 29
    assert panel.height_limits == (-7, 29)

    lock_min.click()
    show(frame + 100)
    low, high = panel.height_limits
    assert low < high == 29

    lock_max.click()
    show(frame)
    assert panel.height_limits == (initial_low, initial_high)


def test_disconnect_warning_uses_top_banner_and_clears_on_reconnection(
    window: "MainWindow",
):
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
    assert window.get_banner_text().startswith("HIGH POWER")
    assert window.top_banner.styleSheet() == red_style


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


def test_display_roi_outline_is_independent_of_analysis(window: "MainWindow"):
    assert window.settings.use_roi
    window.display_controls.show_roi_checkbox.set_and_trigger(False)
    assert not window.image_view.roi.isVisible()
    assert window.settings.use_roi
    window.display_controls.show_roi_checkbox.set_and_trigger(True)
    assert window.image_view.roi.isVisible()


def test_step_buttons_change_fields_and_stay_in_the_range(qapp: QApplication):
    values: list[float] = []
    field = FloatSelector(values.append, 100.0, -1e6, 1e7, 1, label="Exp.")
    field.add_slider(inline=True)
    field.add_step_buttons()
    minus, plus = field.findChildren(QToolButton)
    field.set_slider_range((10, 130), logarithmic=True)
    plus.click()
    assert field.get() == pytest.approx(120)
    minus.click()
    assert field.get() == pytest.approx(100)
    plus.click()
    plus.click()
    assert field.get() == 130 and values[-1] == 130
    field.set(500)  # typed beyond the slider: a step up must not jump down
    plus.click()
    assert field.get() == 500
    field.set_slider_range(None)
    plus.click()
    assert field.get() == 501


def test_start_zoom_is_asked_and_remembered_per_camera(window: "MainWindow"):
    from cameras import Camera

    window.display_controls.roi_mode_radio.set_and_trigger(RoiMode.ZOOMED)
    view, banner = window.image_view, window.start_zoom_banner
    title = window.docks["full"].windowTitle

    def start() -> None:  # like the first frames of a camera after a start of the app
        camera = Camera()
        window._camera = camera
        view.zoom_by(4)
        window._start_zoom_checked.clear()
        window._load_start_zoom(camera)
        window._last_status = Status(max_percent=50)
        window._refresh_health()

    start()
    assert not banner.isHidden() and title() == "Zoomed Image"
    window._answer_start_zoom(None, True)
    assert banner.isHidden() and not window._zoomed_in()
    assert title() == "Full Image"  # in Zoomed mode with the whole image shown
    start()
    assert not banner.isHidden()  # not remembered
    window._answer_start_zoom(StartZoom.ZOOM_OUT, True)
    start()
    assert banner.isHidden() and not window._zoomed_in()
    window.display_controls.start_zoom_dropdown.set_and_trigger("Keep the zoom")
    start()
    assert banner.isHidden() and window._zoomed_in()


def test_view_and_metrics_lines_are_remembered_per_camera(window: "MainWindow"):
    from cameras import Camera

    window.threads[0].pause()  # the frames come from this test
    run_events_for(0.3)
    window.display_controls.roi_mode_radio.set_and_trigger(RoiMode.ZOOMED)
    view, metrics = window.image_view, window.roi_metrics_plot_widget

    def connect(serial: str, rows: int, columns: int) -> None:
        camera = Camera()
        camera.serial_number = serial
        window._on_source_changed(None)
        window.shared.display_frame.set(None)
        window.shared.display_rgb.set(np.zeros((300, 400, 3), np.uint8))
        run_events_for(0.1)
        window._on_source_changed(camera)
        window.shared.display_frame.set(np.zeros((rows, columns), np.float32))
        window.shared.display_rgb.set(np.zeros((rows, columns, 3), np.uint8))
        window._last_status = Status(max_percent=50)
        run_events_for(0.2)
        for plot in metrics.tracked_plots:
            plot.update_plot(np.arange(2.0), np.array([20.0, 20.0]))
        metrics._apply_saved_levels("px")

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


def test_orientation_and_color_range_are_remembered_per_camera(window: "MainWindow"):
    from cameras import Camera
    from src.core.acquisition import FrameInfo

    window.threads[0].pause()  # the frames come from this test
    run_events_for(0.3)
    controls, colors = window.camera_controls, window.display_controls
    settings, view = window.settings, window.image_view

    def connect(serial: str) -> None:
        camera = Camera()
        camera.serial_number = serial
        window._on_source_changed(None)
        window._on_source_changed(camera)
        window._last_status = Status(max_percent=50)

    def show(rotation: int) -> None:
        shape = (300, 200) if rotation % 180 else (200, 300)
        window.acquisition.frame_info = FrameInfo(
            captured=0, sequence=1, shape=(200, 300), dtype="uint8", minimum=0,
            maximum=1, clipped=0, rotation=rotation, mirror=False, averaged=1,
            image_shape=shape, clipped_window=False, controls=(), failed=(),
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
    assert window._camera_view_pending
    show(90)
    assert not window._camera_view_pending
    assert view.get_roi_rect() == (20, 220, 60, 70)
    connect("B")
    assert image_settings() == (0, True, ColormapMode.ABSOLUTE, (0, 100))


def test_whole_image_shrinks_with_the_view(qapp: QApplication):
    from src.gui.image_view import ImageView

    view = ImageView(QPixmap(400, 300))
    view.resize(800, 600)
    view.show()
    view.set_zoom_enabled(True)
    run_events_for(0.05)
    assert view.visible_fraction() == pytest.approx(1.0, abs=0.01)
    for width in (700, 500, 350, 600):  # a divider is dragged
        view.resize(width, 600)
        run_events_for(0.002)
    run_events_for(0.1)
    assert view.visible_fraction() == pytest.approx(1.0, abs=0.01)
    assert view.get_zoom_state() == "full"
    view.zoom_by(3)
    scale = view.transform().m11()
    view.resize(450, 600)
    run_events_for(0.1)
    assert view.transform().m11() == scale  # a chosen zoom stays
    view.close()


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

    monkeypatch.setattr("src.gui.panels.unique_path", slow_path)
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
    with caplog.at_level("INFO", logger="src.gui.panels"):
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
    monkeypatch.setattr("src.gui.panels.BACKUP_PERIOD_S", 0.0)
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
    monkeypatch.setattr("src.gui.panels.stability.save_csv", disk_full)
    panel.run.add(panel.run.start_time, {"max": 21.0})
    panel.toggle()
    panel.wait_until_saved()
    (path,) = folder.glob("*_unfinished.csv")  # keeps all samples
    assert len(path.read_text(encoding="utf-8").splitlines()) == 3


def test_resizing_a_zoomed_image_keeps_its_center(qapp: QApplication):
    view = ImageView(QPixmap(1000, 1000))
    view.resize(600, 600)
    view.show()
    run_events_for(0.2)
    view.set_zoom_enabled(True, QRectF(400, 400, 200, 200))
    before = view.visible_image_rect()
    view.resize(400, 600)
    run_events_for(0.2)
    after = view.visible_image_rect()
    assert after.width() < 0.7 * before.width()
    assert after.center().x() == pytest.approx(before.center().x(), abs=1)
    view.close()


@pytest.mark.parametrize(
    ("color", "field"),
    [("#000080", "#ffff7f"), ("#808080", "#000000"), ("#707070", "#ffffff")],
)
def test_zoom_badge_contrasts_with_the_image(
    qapp: QApplication, color: str, field: str
):
    pixmap = QPixmap(1000, 1000)
    pixmap.fill(QColor(color))
    view = ImageView(pixmap)
    view.resize(600, 600)
    view.show()
    run_events_for(0.2)

    def corner() -> str:  # inside the badge, left of its text
        shown = view.viewport().grab().toImage()
        ratio = shown.devicePixelRatio()
        x, y = view.viewport().width() - 12, 20
        return shown.pixelColor(round(x * ratio), round(y * ratio)).name()

    assert corner() == color
    view.set_zoom_enabled(True, QRectF(400, 400, 200, 200))
    run_events_for(0.1)
    assert corner() == field
    view.close()


def test_select_folder_keeps_the_file_name(
    qapp: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    from src.gui.sidebar.saving import SavePathSelector

    selector = SavePathSelector("snapshots", "beam", "")
    assert selector.folder_label.toolTip() == str(config.CAPTURES_DIR / "snapshots")
    monkeypatch.setattr(
        "src.gui.sidebar.saving.QFileDialog.getExistingDirectory",
        returns(str(tmp_path)),
    )
    selector.resize(260, selector.sizeHint().height())
    selector.show()
    run_events_for(0.05)
    assert selector.widget.width() < 40 < selector.path_box.width()
    assert selector.widget.x() > selector.path_box.geometry().right()  # beside it
    selector.widget.click()
    assert Path(selector.get()) == tmp_path / "beam"
    assert selector.folder_label.toolTip() == str(tmp_path)
    selector.choose_folder(config.CAPTURES_DIR / "snapshots" / "today")
    assert Path(selector.get()) == Path("today/beam")


def test_messages_and_quality_in_the_bars(
    window: "MainWindow", monkeypatch: pytest.MonkeyPatch
):
    from cameras import Camera

    window.resize(2000, window.height())  # room for the whole quality note
    for message, color in (("[Warning] hot", "#f5a524"), ("[Error] no", "#e5484d")):
        window._on_message_changed(message)
        assert color in window.status_message.styleSheet()
    window._on_message_changed("Saved")
    assert window.status_message.styleSheet() == ""
    window._refresh_quality()
    window._refresh_bottom_bar()
    assert "Quality" not in window.status_readouts.text()  # no camera, no quality
    window.acquisition.camera.camera = Camera()
    flags = {"General": ["ROI outside image"]}
    monkeypatch.setattr(window.acquisition, "quality_flags", lambda: flags)
    window._refresh_quality()
    window._refresh_bottom_bar()
    warning = "Quality problems: ROI outside image"
    assert window.status_readouts.fit_segments[-1][0] == warning  # beside the fit
    assert warning not in window.top_readouts.text()
    label = window.status_readouts
    label.grab()  # painting finds out where each readout is
    rect = next(r for r, text in label._hover_areas if text.startswith("Measurement"))
    QTest.mouseClick(label, Qt.MouseButton.LeftButton, pos=rect.center())
    assert present(window._readiness_dialog).isVisible()
    window.bar_controls.readout_places["quality"].set_and_trigger(BarPlacement.TOP)
    assert warning in window.top_readouts.text()
    assert warning not in window.status_readouts.text()
    window.bar_controls.readout_places["quality"].set_and_trigger(BarPlacement.BOTTOM)
    flags.clear()
    window._refresh_quality()
    window._refresh_bottom_bar()
    assert "Quality" not in window.status_readouts.text()  # nothing to report


def test_sidebar_section_order_moves_actual_widgets(
    window: "MainWindow", monkeypatch: pytest.MonkeyPatch
):
    from src.gui import main_window

    monkeypatch.setattr(
        main_window,
        "edit_item_order",
        returns(["Measurement", "Camera"]),  # "Measurement": an older name of Fit
    )
    window._edit_sidebar_order()
    layout = present(window.sidebar.widget()).layout()
    assert layout is not None
    assert _widget_at(layout, 0) is window.active_modes.section  # always first
    assert _widget_at(layout, 1) is window.important_settings.section
    assert _widget_at(layout, 2) is window.recent_settings.section
    assert _widget_at(layout, 3).objectName() == "section_Fit"
    assert _widget_at(layout, 4).objectName() == "section_Camera"
    saved_order = window.gui_state.value("sidebar/section_order", type=list)
    assert isinstance(saved_order, list)
    assert saved_order[:4] == ["Important", "Recently used", "Fit", "Camera"]
    window._apply_sidebar_order(["Camera", "Recently used"])
    assert _widget_at(layout, 2) is window._sidebar_sections["Camera"]
    assert _widget_at(layout, 3) is window.recent_settings.section


def test_buttons_or_menu_show_separate_buttons_only_when_the_row_fits(
    qapp: QApplication,
):
    clicks = []
    tooltips = {"A": "Show the first view", "B": "Show the second view"}
    group = ButtonsOrMenu(
        "View",
        ((name, partial(clicks.append, name), text) for name, text in tooltips.items()),
    )
    row = ScrollingRow()
    row.addWidget(group)
    row.resize(400, 40)
    row.show()
    run_events_for(0.05)
    assert group.is_expanded() and not group.buttons["A"].isHidden()
    assert {
        name: button.toolTip() for name, button in group.buttons.items()
    } == tooltips
    row.resize(present(group.menu_button.sizeHint()).width() + 2, 40)
    run_events_for(0.05)
    assert not group.is_expanded() and not group.menu_button.isHidden()
    assert present(group.menu_button.menu()).toolTipsVisible()
    for action in present(group.menu_button.menu()).actions():
        assert action.toolTip() == tooltips[action.text()]
        action.trigger()
    assert clicks == ["A", "B"]
    row.close()


def test_opening_a_section_at_the_bottom_scrolls_to_its_content(
    window: "MainWindow",
):
    sidebar = window.sidebar
    bar = sidebar.verticalScrollBar()
    viewport = sidebar.viewport()
    sections = window._sidebar_sections.values()
    for section in sections:
        section.set(False)
    last = [section for section in sections if section.isVisible()][-1]
    camera = window._sidebar_sections["Camera"]
    camera.set(True)  # enough to scroll
    run_events_for(0.1)
    bar.setValue(bar.maximum())
    before = bar.value()
    last.toggle.click()
    run_events_for(0.1)
    header = last.toggle.mapTo(viewport, QPoint(0, 0)).y()
    content = last.content.mapTo(viewport, QPoint(0, 0)).y()
    assert bar.value() > before and header >= 0
    wanted = min(last.content.height(), round(0.4 * viewport.height()))
    assert viewport.height() - content >= wanted

    last.toggle.click()  # closing it and opening one in sight scroll nothing
    run_events_for(0.1)
    camera.set(False)
    run_events_for(0.1)
    bar.setValue(0)
    camera.toggle.click()
    run_events_for(0.1)
    assert bar.value() == 0


def test_narrow_row_offers_its_hidden_controls_in_a_menu(
    qapp: QApplication, monkeypatch: pytest.MonkeyPatch
):
    from PySide6.QtWidgets import QInputDialog, QLabel, QMenu
    from src.gui.widgets.buttons import Button
    from src.gui.widgets.choices import Checkbox, Dropdown
    from src.gui.widgets.number_fields import IntSelector
    from src.gui.widgets.toolbar import ScrollingRow

    clicks = []
    shown = Checkbox(label="Show")
    frames = IntSelector(start_value=3, max_int=50, label="Frames")
    frames.setToolTip("Enable averaging to choose how many frames to combine.")
    mode = Dropdown(["Signed", "Absolute"], label="Mode")
    button = Button(partial(clicks.append, "open"), "Open")
    row = ScrollingRow()
    row.addWidget(QLabel("always here"))
    optional = (shown, frames, mode, button)
    for control in optional:
        row.addWidget(control, optional=True)
    row.row.addStretch()
    row.resize(900, 40)
    row.show()
    run_events_for(0.05)
    more = present(row.more_button)
    assert more.isHidden() and not any(control.isHidden() for control in optional)

    hidden_counts = []
    for width in range(900, 100, -20):  # the last control hides first
        row.resize(width, 40)
        run_events_for(0.01)
        hidden = [control.isHidden() for control in optional]
        assert hidden == sorted(hidden) and more.isHidden() != any(hidden)
        hidden_counts.append(sum(hidden))
    assert hidden_counts == sorted(hidden_counts) and hidden_counts[-1] == 4

    menu = present(more.menu())
    frames.setEnabled(False)
    menu.aboutToShow.emit()
    disabled_frames = next(
        action for action in menu.actions() if action.text().startswith("Frames:")
    )
    assert menu.toolTipsVisible() and not disabled_frames.isEnabled()
    assert disabled_frames.toolTip() == frames.toolTip()
    frames.setEnabled(True)
    menu.aboutToShow.emit()
    actions = {action.text(): action for action in menu.actions()}
    assert list(actions) == ["Show", "Frames: 3…", "Mode", "Open"]
    actions["Show"].trigger()
    actions["Open"].trigger()
    assert shown.get() and clicks == ["open"]
    monkeypatch.setattr(QInputDialog, "getInt", returns((7, True)))
    assert actions["Frames: 3…"].isEnabled()
    actions["Frames: 3…"].trigger()
    assert frames.get() == 7
    choices = actions["Mode"].menu()
    assert isinstance(choices, QMenu)
    choices.actions()[1].trigger()
    assert mode.get() == "Absolute"
    row.resize(900, 40)
    run_events_for(0.05)
    assert more.isHidden() and not button.isHidden()
    row.close()


def test_bar_exposure_field_fits_and_keeps_its_width(window: "MainWindow"):
    window.camera_controls.exposure_selector.setEnabled(True)  # else it is hidden
    window._place_bar_items()
    field = window.status_exposure_selector
    slider = present(field.slider)
    for limits, logarithmic in (((-13.0, -1.0), False), ((0.02, 4000.0), True)):
        window._configure_exposure_display("unit", limits, 1.0, logarithmic)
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
    base = window._bar_base_point_size
    window.bar_controls.bottom_font_size.set_and_trigger(base)
    exposure_width = window.status_exposure_selector.width()
    window.bar_controls.bottom_font_size.set_and_trigger(2 * base)
    assert window.status_exposure_selector.width() == round(2 * exposure_width)
    window.bar_controls.bottom_font_size.set_and_trigger(12)
    assert window.status_bg_button.isHidden()
    assert not window.status_record_button.isHidden()
    assert window.status_readouts.font().pointSize() == 12
    assert not window.status_snapshot_button.widget.icon().isNull()

    window.display_controls.show_x_checkbox.set_and_trigger(True)
    window.display_controls.show_circle_checkbox.set_and_trigger(True)
    window.bar_controls.readout_places["x_marker"].set_and_trigger(BarPlacement.BOTTOM)
    window.bar_controls.readout_places["circle_marker"].set_and_trigger(
        BarPlacement.BOTTOM
    )
    assert "X H/V" in window.status_readouts.text()
    assert "O H/V" in window.status_readouts.text()
    # the center of the pixel in column 20, like a beam measured there
    height = window.image_view.img_item.sceneBoundingRect().height()
    for marker in (window.image_view.x_marker, window.image_view.circle_marker):
        marker.set_center(20.5, 30.5, user_positioned=True)
        assert window._marker_position(marker) == (20, height - 31)


def test_3d_tab_shows_its_redraw_rate_and_limit(window: "MainWindow"):
    window.docks["height_map"].raise_()
    run_events_for(0.1)
    panel = window.height_map_panel
    assert panel.rate_selector.isVisible() and panel.redraw_fps_label.isVisible()
    surface = np.full((41, 41), 30.0)
    for _ in range(12):
        panel.update_map(surface, (0, 100), "Default", lambda image: image)
    panel._redraws_since = time.monotonic() - 2
    panel._show_redraw_rate()
    assert panel.redraw_fps_label.text() == "FPS: 6"
    panel._show_redraw_rate()  # nothing new was drawn
    assert panel.redraw_fps_label.text() == "FPS: 0"
    panel.hide()
    assert panel.redraw_fps_label.text() == "FPS: —"


def test_3d_tab_hides_controls_step_by_step_when_narrow(qapp: QApplication):
    from src.gui.panels import HeightMapPanel

    panel = HeightMapPanel()
    panel.show()

    def shown(width: int) -> tuple[bool, bool, bool]:
        panel.resize(width, 400)
        run_events_for(0.05)
        return (
            not panel.view_buttons["Front"].isHidden(),
            not panel.detail_selector.isHidden(),
            not panel.rate_selector.isHidden(),
        )

    widths = (1400, 1000, 800, 700, 600, 550, 500, 450, 400, 350, 300, 250)
    forms = [shown(width) for width in widths]
    assert list(dict.fromkeys(forms)) == [
        (True, True, True),
        (False, True, True),
        (False, False, True),
        (False, False, False),
    ]
    assert shown(1400) == (True, True, True)
    panel.close()


def test_3d_fit_wire_has_segments_above_and_below_measured_surface(
    window: "MainWindow",
):
    panel = window.height_map_panel
    surface = np.full((41, 41), 30.0)
    panel.update_map(
        surface,
        (0, 100),
        "Default",
        lambda image: image,
        fit=(70, 25, 27, 26, 18, 0.2, 5, 0.01),
        origin=(5, 7),
    )
    assert 0 < panel._fit_above.sum() < len(panel._fit_above)
    assert panel.height_limits[1] >= 75
    assert panel._fit_segments.shape[1:] == (2, 3)
    central = panel._fit_segments[panel._fit_central]
    through_center = (central[:, :, 0] == 20) | (central[:, :, 1] == 20)
    assert len(central) and through_center.all()
    outline = np.array([[[10, 10]], [[20, 10]], [[20, 30]]], np.int32)
    panel.update_map(
        surface, (0, 100), "Default", lambda image: image,
        contours=[((255, 160, 0), outline)],
    )  # fmt: skip
    assert not panel._fit_segments.size and not panel._fit_central.size
    closing = [[20, 30, 30], [10, 10, 30]]  # the last segment closes the outline
    assert panel._contour_segments.shape == (3, 2, 3)
    assert panel._contour_segments[-1].tolist() == closing
    assert panel._contour_colors[0] == pytest.approx((1, 160 / 255, 0, 1))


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

    now = time.monotonic()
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
    window._last_status = Status(fps=30, mean_percent=12)
    label = window.status_readouts
    window._refresh_bottom_bar()
    places = [s[0] for s in label.general_segments]
    assert places[-1] == "FPS: 30"
    window._quality = ("Ellipse reaches the ROI edge " * 20, "details")
    window._refresh_bottom_bar()
    assert [s[0] for s in label.general_segments] == places
    note = label.fit_segments[-1][0]
    assert note.startswith("Quality problems: ") and note.endswith("…")


def test_live_label_waits_while_its_text_is_selected(qapp: QApplication):
    from src.gui.widgets.live_label import LiveLabel

    label = LiveLabel("12.5 %")
    label.setSelection(0, 4)
    label.setText("13 %")
    assert label.selectedText() == "12.5" and label.text() == "12.5 %"
    label._release_timer.timeout.emit()
    assert label.text() == "13 %" and not label.hasSelectedText()


def test_bottom_bar_hides_help_and_rates_before_message(
    window: "MainWindow", monkeypatch: pytest.MonkeyPatch
):
    window.sidebar.set_expanded_state(False)  # messages show only then
    for key in ("fit_x", "fit_y", "fit_average"):
        window.bar_controls.readout_places[key].set_and_trigger(BarPlacement.OFF)
    window._on_message_changed("camera message")
    window._on_status(Status(fps=45, max_percent=50))
    window.bar_controls.readout_places["frame_max"].set_and_trigger(BarPlacement.BOTTOM)
    assert "FPS:" in window.status_readouts.text()
    assert not window.status_help_button.isHidden()

    controls = sum(
        min(
            max(item.sizeHint().width(), item.minimumWidth()),
            item.maximumWidth(),
        )
        + 5
        for item in window.status_controls.values()
        if not item.isHidden()
        and item is not window.status_help_button
        and window.statusBar().isAncestorOf(item)
    )
    width_for_message = controls + 40 + window.status_message.sizeHint().width() + 5
    labels = window.status_readouts
    width_for_message += labels.segment_width([("Max: 50.0 %", None, False, "")])
    monkeypatch.setattr(window, "width", lambda: width_for_message)
    window._refresh_bottom_bar()
    assert "FPS:" not in labels.text()
    assert window.status_help_button.isHidden()
    assert not window.status_message.isHidden()
    monkeypatch.setattr(window, "width", lambda: width_for_message - 10)
    window._refresh_bottom_bar()
    assert window.status_message.isHidden()
    # A second refresh at the same width must not flash hidden widgets.
    shown: list[bool] = []
    for widget in (window.status_help_button, window.status_message):
        monkeypatch.setattr(widget, "setVisible", shown.append)
    window._refresh_bottom_bar()
    assert not any(shown)


def test_pixel_size_click_selects_the_existing_value(window: "MainWindow"):
    widget = window.camera_controls.pixel_size_selector
    widget.setEnabled(True)
    widget.set(24.5)
    editor = widget.widget.lineEdit()
    QTest.mouseClick(editor, Qt.MouseButton.LeftButton)
    run_events_for(0.03)
    assert editor.selectedText() == editor.text()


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

    window._on_source_changed(ExposureCamera())
    bottom = window.status_exposure_selector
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

    window._on_source_changed(ExposureCamera())
    field = window.status_exposure_selector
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
            window._on_status(Status(max_percent=peak))
            field.set_and_trigger(exposure_ms)
            window._refresh_bottom_bar()
            assert label.text() == ("Exp. " + expected).rstrip()
            assert bool(label.styleSheet()) == bool(expected)
            assert window.settings.exposure == pytest.approx(exposure_ms * 1000)

    window._on_status(Status(max_percent=96.0))
    window._refresh_bottom_bar()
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
    window._on_source_changed(UnknownRangeCamera())
    field.set_and_trigger(0.5)
    window._on_status(Status(max_percent=99.0))
    window._refresh_bottom_bar()
    assert not label.styleSheet()


def test_webcam_exposure_moves_in_factors_of_two(window: "MainWindow"):
    import cv2
    from cameras.generic.camera import GenericCamera

    camera = GenericCamera(backend=cv2.CAP_DSHOW)
    window.camera_preferences.set(camera, "exposure", -7.62)  # DirectShow's own value
    window._on_source_changed(camera)
    sidebar = window.camera_controls.exposure_selector
    bottom = window.status_exposure_selector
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

    window._on_source_changed(ExposureCamera())
    bottom = window.status_exposure_selector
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

    window._on_source_changed(ExposureCamera())
    window.camera_controls.exposure_selector.set_and_trigger(1.0)
    progress = window.power_bar.progress
    assert not window.camera_controls.auto_exposure_checkbox.get()  # off by default
    assert progress.draggable_level("exposure") is None
    window.camera_controls.auto_exposure_checkbox.set_and_trigger(True)
    assert progress.draggable_level("exposure") == pytest.approx(0.9)
    window._on_power_arrow_moved("exposure", 0.8)
    assert window.camera_controls.auto_exposure_level.get() == 80.0
    window._on_power_arrow_moved("exposure", 0.5)
    assert window.camera_controls.auto_exposure_target.get() < 50
    window._on_power_arrow_moved("exposure", 0.8)
    window.camera_controls.auto_exposure_target.set_and_trigger(70)
    window.acquisition.request_frame_capture(3)
    window._on_status(Status(max_percent=95.0))
    assert window.settings.exposure == 1000
    window.acquisition.cancel_frame_capture()
    capsys.readouterr()
    window._on_status(Status(max_percent=95.0))
    assert window.settings.exposure == pytest.approx(1000 * 70 / 95, abs=0.01)
    assert "exposure lowered from 1 to 0.7368 ms" in capsys.readouterr().out
    window._on_status(Status(max_percent=95.0))  # waits for frames with the new value
    assert window.settings.exposure == pytest.approx(736.84)
    window._auto_exposure_hold_until = 0.0
    window._on_status(Status(max_percent=100.0))  # clipped: halve
    assert window.settings.exposure == pytest.approx(368.42)
    window.camera_controls.auto_exposure_checkbox.set_and_trigger(False)
    assert progress.draggable_level("exposure") is None
    window._auto_exposure_hold_until = 0.0
    window._on_status(Status(max_percent=100.0))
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
    window._camera = camera
    window._load_camera_limits(camera)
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
    window._reset_power_scale()
    assert camera.full_scale == 255.0
    assert "full_scale" not in json.loads(limits.read_text())


def test_distance_tool_and_edge_numbers(
    window: "MainWindow", capsys: pytest.CaptureFixture[str]
):
    view = window.image_view
    window._set_pixel_size(2.0)
    window._toggle_measure()
    assert view.measure_mode and window.status_measure_button.widget.text() == "Stop"
    view._add_measure_point(QPointF(10, 20))
    view._add_measure_point(QPointF(40, 60))
    assert view.measurement() == (30, 40)
    assert "100 µm (Δx 60 µm, Δy 80 µm) · 50.0 px" in capsys.readouterr().out
    view.set_edge_numbers(True)
    assert not view.grab().isNull()  # draws the measurement and the numbers
    QTest.keyClick(view, Qt.Key.Key_Escape)
    assert not view.measure_mode and view.measurement() is None


def test_file_naming_options(
    window: "MainWindow", tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    from PySide6.QtWidgets import QFileDialog
    from src.gui.file_naming import FILE_NAMING

    base = tmp_path / "shot"
    dropdown = window.save_controls.file_naming_dropdown
    assert window._output_target(base, ".tif") == (base, False)
    replace = FILE_NAMING["replace"]  # a choice of its own, e.g. the recording's
    assert window._output_target(base, ".tif", naming=replace) == (base, True)
    dropdown.set(FILE_NAMING["replace"])
    assert window._output_target(base, ".tif") == (base, True)
    dropdown.set(FILE_NAMING["time"])
    named, overwrite = present(window._output_target(base, ".tif"))
    assert named.name.startswith("shot_20") and not overwrite
    dropdown.set(FILE_NAMING["ask"])
    monkeypatch.setattr(
        QFileDialog, "getSaveFileName", returns((str(tmp_path / "x.tif"), ""))
    )
    assert window._output_target(base, ".tif") == (tmp_path / "x", False)
    (tmp_path / "x.png").touch()
    monkeypatch.setattr(QMessageBox, "question", returns(QMessageBox.StandardButton.No))
    assert window._output_target(base, ".tif", also=(".png",)) is None
    monkeypatch.setattr(QFileDialog, "getSaveFileName", returns(("", "")))
    assert window._output_target(base, ".tif") is None


def test_edge_numbers_follow_the_pixel_size_on_an_unchanged_view(
    qapp: QApplication,
):
    from PySide6.QtCore import QRectF
    from PySide6.QtGui import QImage, QPainter
    from src.gui.image_view import draw_edge_numbers

    def drawn(pixel_size_um: float | None) -> QImage:
        image = QImage(300, 200, QImage.Format.Format_RGB32)
        image.fill(Qt.GlobalColor.black)
        with QPainter(image) as painter:
            draw_edge_numbers(
                painter, QRectF(image.rect()), QRectF(0, 0, 60, 40), pixel_size_um, 40
            )
        return image

    pixels = drawn(None)
    assert drawn(2.0) != pixels  # µm labels, not the remembered pixel labels
    assert drawn(None) == pixels


def test_ruler_ticks_span_the_displayed_distance(qapp: QApplication):
    from PySide6.QtCore import QRectF
    from PySide6.QtGui import QImage, QPainter
    from src.gui.image_view import draw_image_ruler

    image = QImage(250, 120, QImage.Format.Format_RGB32)
    image.fill(Qt.GlobalColor.black)
    with QPainter(image) as painter:
        draw_image_ruler(painter, QRectF(image.rect()), 2.0)
    # 20% of 500 µm is a 100 µm bar. At 2 µm/px the end ticks are 50 px apart.
    assert image.pixelColor(10, 108) == QColor("white")
    assert image.pixelColor(60, 108) == QColor("white")
    assert image.pixelColor(35, 108) == QColor("black")
    image.fill(Qt.GlobalColor.black)
    with QPainter(image) as painter:  # pixel size unset: image pixels
        draw_image_ruler(painter, QRectF(image.rect()), 2.0, "px")
    assert image.pixelColor(60, 108) == QColor("white")  # same bar, labeled "100 px"


def test_m2_tab_captures_points_at_entered_positions(
    window: "MainWindow", tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    from src import config

    monkeypatch.setattr(config, "CAPTURES_DIR", tmp_path)
    window.advanced_controls.simulated_beam_checkbox.set_and_trigger(True)
    window.docks["m2"].raise_()
    panel = window.m2_panel
    panel.frames_selector.set(2)
    panel.position_selector.set(5.0)
    panel.step_selector.set(-1.5)
    deadline = time.monotonic() + 20.0
    while not window.acquisition.camera.connected and time.monotonic() < deadline:
        run_events_for(0.1)
    run_events_for(1.0)  # the first connection can be replaced right away
    window._set_pixel_size(None)
    for _ in range(3):
        panel.capture()
        assert panel.capturing
        deadline = time.monotonic() + 20.0  # for each capture: CI runners are slow
        while panel.capturing and time.monotonic() < deadline:
            run_events_for(0.05)
        assert not panel.capturing
    assert [p.z_mm for p in panel.points] == [2.0, 3.5, 5.0]
    assert panel.position_selector.get() == pytest.approx(0.5)
    # the TIFF is written before the capture ends, so the stage may move right away
    (session,) = (tmp_path / "m2").iterdir()
    assert sorted(p.image for p in panel.points) == sorted(
        path.name for path in session.glob("*.tif")
    )
    assert all("no background subtracted" in p.notes for p in panel.points)
    assert "Set the camera pixel size" in panel.results_label.text()
    window._set_pixel_size(2.0)  # applies to points taken without one
    assert all(p.pixel_size_um == 2.0 and p.d_x_um > 0 for p in panel.points)
    assert panel.table.rowCount() == 3
    assert (session / "m2.csv").exists() and (session / "m2_fit.csv").exists()

    window.camera_controls.rotation_radio.set_and_trigger(1)
    panel.capture()
    assert not panel.capturing  # horizontal/vertical would swap
    window.camera_controls.rotation_radio.set_and_trigger(0)

    panel.table.selectRow(0)
    panel.remove_selected()
    assert [p.z_mm for p in panel.points] == [3.5, 5.0]
    monkeypatch.setattr(
        QMessageBox, "question", returns(QMessageBox.StandardButton.Yes)
    )
    panel.clear()
    assert not panel.points
    panel.open_session(session / "m2.csv")
    assert [p.z_mm for p in panel.points] == [3.5, 5.0]
    assert panel.points[0].image.endswith(".tif")


def test_bottom_zoom_buttons_zoom_roi_or_view_and_hide_in_full(window: "MainWindow"):
    view = window.image_view
    window.resize(1400, 900)
    window.docks["full"].raise_()
    run_events_for(0.2)
    window.display_controls.roi_mode_radio.set_and_trigger(0)  # ROI
    assert "zoom" not in window._update_bottom_controls()  # off by default
    window.bar_controls.button_places["zoom"].set_and_trigger(BarPlacement.BOTTOM)
    assert "zoom" in window._update_bottom_controls()
    view.set_roi_rect((100, 80, 200, 160))
    window._zoom_region(2.0)
    assert view.get_roi_rect() == (150, 120, 100, 80)  # same center
    window._zoom_region(0.01)  # never past the image
    assert view.get_roi_rect() == (0, 0, 640, 512)
    window.display_controls.roi_mode_radio.set_and_trigger(2)  # Zoomed
    run_events_for(0.1)
    shown = view.visible_image_rect().width()
    window._zoom_region(2.0)
    assert view.visible_image_rect().width() < shown
    window.display_controls.roi_mode_radio.set_and_trigger(1)  # Full
    assert "zoom" not in window._update_bottom_controls()
    assert window.status_zoom_controls.isHidden()


def test_zoomed_region_mode_analyzes_the_visible_part(window: "MainWindow"):
    from PySide6.QtCore import QRectF

    view = window.image_view
    window.resize(1400, 900)
    window.docks["full"].raise_()
    run_events_for(0.2)
    view.set_roi_rect((100, 80, 200, 160))
    window.display_controls.roi_mode_radio.set_and_trigger(2)
    assert view.zoom_enabled and window.settings.use_roi
    assert not view.roi.isVisible()
    assert not window.display_controls.show_roi_checkbox.isEnabled()
    shown = view.visible_image_rect()
    roi = QRectF(100, 80, 200, 160)
    assert shown.intersects(roi) and shown.width() < view.sceneRect().width()
    run_events_for(0.1)
    # the zoom was a layout change: end its hold directly instead of waiting
    window._layout_interaction_deadline = 0.0
    window.current_image = np.zeros((512, 640, 3), np.uint8)
    window._repaint_image()
    shown = view.visible_image_rect()  # after the layout settled
    _x, _y, w, h = present(window.settings.roi_rect)
    assert (w, h) == (int(shown.width()), int(shown.height()))

    view.zoom_by(2.0)
    assert view.visible_image_rect().width() < shown.width()
    center = view.visible_image_rect().center()
    view._scroll_by_scene(QPointF(20, 0))
    assert view.visible_image_rect().center().x() == pytest.approx(
        center.x() + 20, abs=1
    )

    wheel = QWheelEvent(
        QPointF(10, 10), QPointF(10, 10), QPoint(), QPoint(0, -120 * 20),
        Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
        Qt.ScrollPhase.NoScrollPhase, False,
    )  # fmt: skip
    view.wheelEvent(wheel)  # zooming out stops at the whole image
    assert view.visible_image_rect() == view.sceneRect()

    assert window.docks["roi"].isHidden()
    window.display_controls.roi_mode_radio.set_and_trigger(1)
    assert not view.zoom_enabled and not window.settings.use_roi
    assert window.docks["roi"].isHidden()
    window.display_controls.roi_mode_radio.set_and_trigger(0)
    assert view.roi.isVisible() and window.settings.use_roi
    roi_dock = window.docks["roi"]
    assert not roi_dock.isHidden()
    assert roi_dock in window.workspace.tabifiedDockWidgets(window.docks["full"])


def test_install_entries_ask_and_install_instead_of_connecting(
    window: "MainWindow", monkeypatch: pytest.MonkeyPatch
):
    from cameras.base import Source
    from src.core.packages import install_description

    source = Source(
        "install:pypylon", "Install support: Basler", install_packages=("pypylon",)
    )
    window._camera_sources = {source.key: source}
    previous = window.settings.source
    started: list[tuple[str, ...]] = []
    questions: list[str] = []
    monkeypatch.setattr(window.package_installer, "install", started.append)

    def answer(_parent: QWidget, _title: str, text: str) -> QMessageBox.StandardButton:
        questions.append(text)
        return QMessageBox.StandardButton.No

    monkeypatch.setattr(QMessageBox, "question", answer)
    window._on_source_selected(source.key)
    assert window.settings.source == previous and not started
    # the command depends on the environment (pip, uv or the PyApp launcher)
    assert install_description(("pypylon",)) in questions[0]
    assert "Basler" in questions[0]
    monkeypatch.setattr(
        QMessageBox, "question", returns(QMessageBox.StandardButton.Yes)
    )
    window._on_source_selected(source.key)
    assert started == [("pypylon",)] and window.settings.source == previous


def test_setup_entries_explain_vendor_software_instead_of_connecting(
    window: "MainWindow", monkeypatch: pytest.MonkeyPatch
):
    from cameras.base import Source

    source = Source(
        "setup:Thorlabs scientific", "Set up", setup_for="Thorlabs scientific"
    )
    window._camera_sources = {source.key: source}
    previous = window.settings.source
    shown = []

    def record(box: QMessageBox) -> int:
        shown.append((box.text(), box.informativeText()))
        return 0

    monkeypatch.setattr(QMessageBox, "exec", record)
    window._on_source_selected(source.key)
    assert window.settings.source == previous
    text, steps = shown[0]
    assert "Thorlabs scientific" in text and "DLL_DIR" in steps


def test_the_data_folder_button_creates_and_opens_it(
    window: "MainWindow", monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    from PySide6.QtCore import QUrl
    from PySide6.QtGui import QDesktopServices
    from PySide6.QtWidgets import QAbstractButton

    urls: list[QUrl] = []
    monkeypatch.setattr(QDesktopServices, "openUrl", urls.append)
    monkeypatch.setattr("src.config.DATA_DIR", tmp_path / "data")
    buttons = window.findChildren(QAbstractButton)
    next(b for b in buttons if b.text() == "Open Data Folder").click()
    assert (tmp_path / "data").is_dir()
    assert Path(urls[0].toLocalFile()) == tmp_path / "data"


def test_install_note_explains_the_drivers_with_links():
    from cameras.base import Source
    from src.gui.main_window import _camera_install_note, _with_links

    note = _camera_install_note(Source("x", "x", install_packages=("pyusb", "libusb")))
    assert "Zadig" in note and "289D:0011" in note
    note = _camera_install_note(Source("x", "x", install_packages=("pylablib",)))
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
    window._show_camera_setup(PointGreyCamera.type_name)
    assert len(urls) == 1 and opened in urls[0].toString().lower()
    assert sdk_folder.is_dir() == (button == "Open SDK Folder")
    assert f"Python {sys.version_info.major}.{sys.version_info.minor}" in texts[0]


def test_starting_skips_slow_imports_until_they_are_needed(
    window: "MainWindow", qapp: QApplication
):
    empty_canvas = window.height_map_panel.canvas
    qapp.processEvents()  # with another tab in front
    assert window.height_map_panel.canvas is empty_canvas
    window.docks["height_map"].raise_()
    qapp.processEvents()
    assert window.height_map_panel.canvas is not empty_canvas


def test_color_names_match_matplotlib():
    from matplotlib.colors import CSS4_COLORS, to_rgb
    from src.analysis.processing import parse_color_to_rgb
    from src.gui.image_view import qcolor

    for name in (*CSS4_COLORS, "g", "tab:blue", "0.25", "#12ab9f"):
        expected = tuple(round(value * 255) for value in to_rgb(name))
        assert parse_color_to_rgb(name) == expected
        assert qcolor(name).getRgb() == (*expected, 255)


def test_3d_view_without_opengl_offers_the_install(
    qapp: QApplication, monkeypatch: pytest.MonkeyPatch
):
    from src.gui import panels

    monkeypatch.setattr(panels, "_gl_module", lambda: None)
    panel = panels.HeightMapPanel()
    panel.load_3d_view()  # done by the first show
    requests = []
    panel.install_requested.connect(lambda: requests.append(True))
    button = panel.canvas.findChild(QPushButton)
    assert button is not None
    assert button.text() == "Install PyOpenGL"
    button.click()
    assert requests == [True]
    panel.update_map(np.arange(16).reshape(4, 4), (0, 15), "Gray", lambda v: v)
    assert panel.height_limits == (0, 15)


def test_3d_view_without_an_opengl_display_says_so_instead_of_crashing(
    qapp: QApplication, monkeypatch: pytest.MonkeyPatch
):
    from src.gui import panels

    monkeypatch.setattr(panels, "_gl_module", object)  # PyOpenGL installed ...
    monkeypatch.setattr(panels, "_opengl_works", lambda: False)  # ... but no driver
    panel = panels.HeightMapPanel()
    panel.load_3d_view()
    assert panel.canvas.objectName() == "missing_opengl"
    assert panel.canvas.findChild(QPushButton) is None
    message = panel.canvas.findChild(QLabel)
    assert message is not None
    assert "doesn't provide" in message.text()
    panel.update_map(np.arange(16).reshape(4, 4), (0, 15), "Gray", lambda v: v)
    assert panel.height_limits == (0, 15)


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


def _deliver_m2_point(
    panel: "M2Panel",
    frame: np.ndarray,
    z: float,
    *,
    roi: tuple[int, int, int, int] | None = None,
    pixel_size: float = 2.0,
    background: bool = True,
) -> None:
    """Hand ``panel`` a finished capture as the acquisition thread would."""
    from src.analysis.processing import PowerScale
    from src.core.acquisition import FrameCapture, FrameCaptureResult
    from src.gui.panels import _CaptureContext

    request = FrameCapture(1)
    panel._pending = request
    panel._pending_context = _CaptureContext(
        z, roi, pixel_size, 0, False,
        exposure=2.5, exposure_unit="ms", gain=1.0, gain_unit="dB",
    )  # fmt: skip
    panel.on_capture_finished(FrameCaptureResult(
        request, frame, frame, PowerScale(0, 1000), background,
    ))  # fmt: skip


def _beam(
    z: float,
    *,
    shape: tuple[int, int] = (200, 240),
    center: tuple[float, float] = (120, 100),
    tilt_deg: float = 0.0,
    peak: float = 500.0,
) -> np.ndarray:
    """Elliptical Gaussian whose D4σ grows with |z| (waist 40/24 px at z = 0)."""
    rows, cols = np.indices(shape, dtype=np.float64)
    grow = np.sqrt(1 + (z / 4.0) ** 2)
    major, minor = 40 * grow, 24 * grow  # D4σ = 2 w
    t = np.deg2rad(tilt_deg)
    x, y = cols - center[0], -(rows - center[1])  # angles counter-clockwise, y up
    u, v = x * np.cos(t) + y * np.sin(t), -x * np.sin(t) + y * np.cos(t)
    return peak * np.exp(-2 * ((u / (major / 2)) ** 2 + (v / (minor / 2)) ** 2))


def test_m2_measurements_started_in_same_second_are_independent(
    qapp: QApplication, tmp_path: Path
):
    from datetime import datetime
    from unittest.mock import Mock, patch

    from src.analysis import m2
    from src.core.state import Settings
    from src.gui.panels import M2Panel

    acquisition = Mock(fps=30)
    acquisition.camera.camera = None
    acquisition.camera.connected = True
    panel = M2Panel(Settings(), acquisition)
    panel.save_image_checkbox.set(False)
    with (
        patch("src.gui.panels.captures_folder", return_value=tmp_path),
        patch("src.gui.panels.datetime") as clock,
    ):
        clock.now.return_value = datetime(2026, 12, 18, 14, 30, 1)
        panel.capture()
        _deliver_m2_point(panel, _beam(0), 0)
        first = present(panel._session_dir)
        original = {p.name: p.read_bytes() for p in first.iterdir()}
        with patch.object(panel, "_confirm", return_value=True):
            panel.clear()
        panel.capture()
        _deliver_m2_point(panel, _beam(1), 1)
        second = present(panel._session_dir)

    assert first != second
    assert {p.name: p.read_bytes() for p in first.iterdir()} == original
    assert [p.z_mm for p in m2.load_csv(first / "m2.csv")[0]] == [0]
    assert [p.z_mm for p in m2.load_csv(second / "m2.csv")[0]] == [1]


def test_m2_panel_rejects_bad_points_and_saves_metadata(
    window: "MainWindow",
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
):
    from src.analysis import m2

    panel = window.m2_panel
    panel._session_dir = tmp_path
    window._set_pixel_size(None)

    _deliver_m2_point(panel, _beam(0, peak=995.0), 0.0)  # 99.5 % of full scale
    assert not panel.points and "saturated" in capsys.readouterr().out

    # beam close to the ROI edge: the 3-diameter ISO window is cut off
    _deliver_m2_point(panel, _beam(0, center=(30, 100)), 1.0, roi=(0, 0, 240, 200))
    (clipped,) = panel.points
    assert "narrower than 3 beam diameters (horizontal)" in clipped.notes
    assert clipped.roi == "0 0 240 200"
    assert (clipped.exposure, clipped.exposure_unit) == (2.5, "ms")
    assert clipped.background_subtracted is True
    assert clipped.raw_peak_percent == pytest.approx(50)
    panel.points.clear()

    # mixed pixel sizes: each point keeps its own, so µm widths follow the optics
    _deliver_m2_point(panel, _beam(0), 0.0, pixel_size=2.0)
    _deliver_m2_point(panel, _beam(0), 0.5, pixel_size=3.0, background=False)
    first, second = panel.points
    assert second.d_x_um / first.d_x_um == pytest.approx(1.5, rel=1e-6)
    assert second.background_subtracted is False and "no background" in second.notes

    # same position: asked first; a repeat is noted
    asked: list[str] = []

    def decline(_title: str, text: str) -> bool:
        asked.append(text)
        return False

    monkeypatch.setattr(panel, "_confirm", decline)
    window.advanced_controls.simulated_beam_checkbox.set_and_trigger(True)
    deadline = time.monotonic() + 20.0
    while not window.acquisition.camera.connected and time.monotonic() < deadline:
        run_events_for(0.1)
    panel.position_selector.set(0.5)
    panel.capture()
    assert "Point 2 is already at 0.5 mm" in asked[0] and not panel.capturing
    _deliver_m2_point(panel, _beam(0), 0.5, pixel_size=3.0)
    assert "same z as point 2" in panel.points[-1].notes

    saved, _wavelength = m2.load_csv(tmp_path / "m2.csv")
    assert saved == panel.points
    assert (tmp_path / "m2_plot.png").stat().st_size > 1000


def test_m2_panel_fits_tilted_beams_along_their_own_axes(
    window: "MainWindow", tmp_path: Path
):
    panel = window.m2_panel
    panel._session_dir = tmp_path
    panel.wavelength_selector.set(1030.0)
    positions = [-20, -14, -9, -3, -1, 0, 1, 3, 9, 14, 20]
    for z in positions:
        _deliver_m2_point(panel, _beam(z, shape=(500, 500), center=(250, 250),
                                       tilt_deg=30.0, peak=300.0), float(z))  # fmt: skip
    image_fits = dict(panel.fits)
    panel.beam_axes_checkbox.set_and_trigger(True)
    assert panel.beam_angle_deg == pytest.approx(30, abs=0.5)
    major, minor = panel.fits.values()
    # the waist widths (40/24 px at 2 µm/px) appear only along the beam's own axes
    assert major is not None
    assert major.waist_diameter_um == pytest.approx(80, rel=0.02)
    assert minor is not None
    assert minor.waist_diameter_um == pytest.approx(48, rel=0.02)
    assert min(present(f).waist_diameter_um for f in image_fits.values()) > 50
    assert present(panel.table.horizontalHeaderItem(1)).text() == "D4σ Axis 30.0°"
    text = panel.results_label.text()
    assert "Beam axes at 30.0°" in text and "±" in text and "Astigmatism" in text
    assert all(region.isVisible() for region in panel._zr_regions)
    curve_z, _ = panel._curves[0].getData()
    assert curve_z is not None
    assert curve_z.min() < min(positions) and curve_z.max() > max(positions)
    residual_z, residual_d = panel._residuals[0].getData()
    assert len(present(residual_z)) == len(positions)
    assert np.abs(present(residual_d)).max() < 2
    panel.beam_axes_checkbox.set(False)
    panel.open_session(tmp_path / "m2.csv")
    assert panel.beam_axes_checkbox.get()
    reopened = next(iter(panel.fits.values()))
    assert reopened is not None
    assert reopened.waist_diameter_um == pytest.approx(80, rel=0.02)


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


def _tab_bar_of(workspace: QMainWindow, dock: QDockWidget) -> QTabBar | None:
    """The tab bar that holds ``dock``'s tab."""
    for bar in workspace.findChildren(QTabBar):
        if dock.windowTitle() in (bar.tabText(i) for i in range(bar.count())):
            return bar
    return None


def _move() -> QMouseEvent:
    return QMouseEvent(
        QEvent.Type.MouseMove,
        QPointF(5, 5),
        QPointF(5, 5),
        Qt.MouseButton.NoButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )


def _rgb(color: QColor) -> tuple[int, int, int]:
    return color.red(), color.green(), color.blue()


def _red_at_row(image: QImage, row: int, x: int) -> int:
    return image.pixelColor(x, row).red()


def _red_at_column(image: QImage, column: int, y: int) -> int:
    return image.pixelColor(column, y).red()


def _pen(curve: pg.PlotDataItem) -> QPen:
    """The pen a pyqtgraph curve draws with (its options are untyped)."""
    pen = curve.opts["pen"]
    assert isinstance(pen, QPen)
    return pen


def _widget_at(layout: QLayout, index: int) -> QWidget:
    item = present(layout.itemAt(index))
    return present(item.widget())


def test_max_framerate_is_saved_per_camera(qapp: QApplication, tmp_path: Path):
    from cameras.generic.camera import GenericCamera
    from src.gui.main_window import MainWindow

    path = tmp_path / "state"
    first, second = GenericCamera(), GenericCamera()
    first.serial_number, second.serial_number = "A", "B"
    window = MainWindow(open_profile=saved_in(path))
    try:
        limit = window.camera_controls.max_fps_selector
        window._on_source_changed(first)
        limit.widget.setValue(20)
        assert window.settings.camera_max_fps == 20
        window._on_source_changed(second)
        assert limit.widget.text() == "Unlimited"
        assert window.settings.camera_max_fps == 0
        limit.widget.setValue(5)
    finally:
        window.close()

    restored = MainWindow(open_profile=saved_in(path))
    try:
        limit = restored.camera_controls.max_fps_selector
        restored._on_source_changed(first)
        assert limit.get() == restored.settings.camera_max_fps == 20
        limit.widget.setValue(0)
        restored._on_source_changed(None)
        assert not limit.isEnabled()
        restored._on_source_changed(second)
        assert limit.get() == restored.settings.camera_max_fps == 5
        restored._on_source_changed(first)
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


def test_m2_plot_failure_reports_saved_csv(
    window: "MainWindow",
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
):
    from unittest.mock import Mock

    panel = window.m2_panel
    panel._session_dir = tmp_path
    monkeypatch.setattr(
        panel.plots, "grab", Mock(return_value=Mock(save=Mock(return_value=False)))
    )
    _deliver_m2_point(panel, _beam(0), 0.0)
    assert (tmp_path / "m2.csv").is_file()
    assert "Saved m2.csv but could not save" in caplog.text


def test_camera_pairing_requires_confirmation_and_remembers_serial(
    window: "MainWindow", monkeypatch: pytest.MonkeyPatch
):
    from unittest.mock import Mock

    from cameras import Source
    from PySide6.QtWidgets import QMessageBox

    key = "boson:COM5:serial:path"
    window._camera_sources[key] = Source(key, "COM5 and video 2", confirm_pairing=True)
    question = Mock(
        side_effect=[QMessageBox.StandardButton.No, QMessageBox.StandardButton.Yes]
    )
    select = Mock()
    monkeypatch.setattr(QMessageBox, "question", question)
    monkeypatch.setattr(window, "_apply_camera_selection", select)
    window._on_source_selected(key)
    select.assert_not_called()
    window._on_source_selected(key)
    window._on_source_selected(key)
    assert question.call_count == 2 and select.call_count == 2


def test_diagnostics_names_what_limits_the_frame_rate():
    from src.core.acquisition import frame_rate_limit as _rate_limit

    assert _rate_limit((), ()) == "waiting for frames"
    assert _rate_limit((0.04, 0.04), (0.03, 0.03)).startswith("camera (30 of 40 ms")
    assert _rate_limit((0.04,), (0.001,)).startswith("processing")
    # frames already waiting when read: the camera delivers faster than we process
    waiting = (True,) * 6 + (False,) * 4
    assert _rate_limit((0.04,) * 10, (0.03,) * 10, waiting).startswith("processing")


def test_frame_rate_hover_suggests_what_to_change(window: "MainWindow"):
    window.docks["metrics"].raise_()
    run_events_for(0.1)
    window._last_status = Status(fps=20, fps_limit="camera (30 of 40 ms)")
    assert window._speed_tips() == ""  # the camera limits: nothing to change here
    window._last_status = Status(fps=20, fps_limit="processing (60 %)")
    window.camera_controls.camera_avg_selector.set_and_trigger(5)
    tips = window._speed_tips()
    assert "Metrics → Max redraw FPS" in tips and "average fewer frames" in tips
    assert "3D" not in tips  # only for what is in use


@pytest.mark.skipif(sys.platform != "win32", reason="Windows USB driver check")
def test_driver_diagnostics_work_without_an_open_camera(
    qapp: QApplication, monkeypatch: pytest.MonkeyPatch
):
    from unittest.mock import Mock

    from src.core import acquisition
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
        acquisition, "create_camera", Mock(side_effect=ConnectionError("Camera busy"))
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


def test_calibration_change_saves_run_without_overwriting_stats(
    window: "MainWindow", tmp_path: Path
):
    old = tmp_path / "run_stats.csv"
    old.write_text("original")
    panel = window.stability_panel
    panel.output_target = lambda: (tmp_path / "run", False)
    window._set_pixel_size(2.0)
    panel.toggle()
    panel.run.add(panel.run.start_time, {"fit_x_px": 90.0})
    panel.run.add(panel.run.start_time + 1, {"fit_x_px": 91.0})
    window._set_pixel_size(5.0)
    assert not panel.run.running
    panel.wait_until_saved()
    assert old.read_text() == "original"
    assert (tmp_path / "run_0_stats.csv").is_file()
    assert "180.0" in (tmp_path / "run_0.csv").read_text(encoding="utf-8")


def test_m2_copy_preserves_path_missing_calibration_and_empty_session(
    window: "MainWindow", tmp_path: Path
):
    from src.analysis import m2

    panel = window.m2_panel
    original = tmp_path / "m2.csv"
    original.write_bytes(b"untouched")
    copy = tmp_path / "m2_copy.csv"
    m2.save_csv(copy, [m2.M2Point(0, 10, 12, None)], {"Horizontal": None}, 1030)
    window.settings.pixel_size_um = 8.5
    panel.open_session(copy)
    panel.refresh()
    panel.wavelength_selector.set_and_trigger(1050)
    assert panel.points[0].pixel_size_um is None
    assert m2.load_csv(copy)[1] == 1050
    panel.table.selectRow(0)
    panel.remove_selected()
    assert m2.load_csv(copy)[0] == []
    assert original.read_bytes() == b"untouched"
    assert (tmp_path / "m2_copy_plot.png").exists()


def test_disabled_camera_controls_explain_how_to_enable_them(window: "MainWindow"):
    window._load_camera_settings(None)
    controls = window.camera_controls
    for control, requirement in (
        (controls.pixel_size_selector, "open a TIFF in Offline"),
        (controls.exposure_selector, "driver supports exposure control"),
        (controls.gain_selector, "driver supports gain control"),
        (controls.max_fps_selector, "Connect a live camera"),
    ):
        assert not control.isEnabled()
        assert requirement in control.toolTip()


def test_review_controls_have_hover_help(window: "MainWindow"):
    from src.gui.widgets.base import ValueWidget

    missing = []
    for control in window.findChildren(ValueWidget):
        name = control.objectName()
        if not name or name.startswith(("bar_button_", "bar_readout_", "section_")):
            continue
        parent: QWidget | None = control
        while parent is not None and not parent.toolTip():
            parent = parent.parentWidget()
        if parent is None:
            missing.append(name)
    assert not missing


def test_peak_only_run_and_independent_video(
    window: "MainWindow", monkeypatch: pytest.MonkeyPatch
):
    from unittest.mock import Mock

    window.settings.window_minimized = True
    window.settings.metrics_in_background = False
    window.settings.stability_quantities = frozenset({"max"})
    window._set_operation_active("stability", True)
    assert not window.settings.fit_enabled
    recorder = window.acquisition.recorder
    window._recording_for_run = recorder.recording_id
    recorder.recording_id += 1
    monkeypatch.setattr(type(recorder), "is_recording", True)
    toggle = Mock()
    monkeypatch.setattr(window, "_toggle_recording", toggle)
    window._on_stability_activity(False)
    toggle.assert_not_called()
    window._set_operation_active("stability", False)


def test_gui_reset_discards_later_direct_writes(window: "MainWindow"):
    state = window.gui_state
    state.reset()
    state.setValue("camera/sample/gain", 7)
    state.setValue("reminder", 85)
    state.save_state()
    assert state.allKeys() == []


def test_review_dead_pixel_preview_and_recording_hint(
    window: "MainWindow", tmp_path: Path
):
    from src.gui.dead_pixel_preview import DeadPixelPreview

    image = np.zeros((10, 10), dtype=np.uint16)
    preview = DeadPixelPreview(image, image, ((2, 2),), 0, False, "Gray")
    assert any(
        "up to 0 camera units" in label.text() for label in preview.findChildren(QLabel)
    )
    selector = window.save_controls.snapshot_path_selector
    (tmp_path / "GaSe.test.tif").touch()
    selector.set(str(tmp_path / "GaSe.test"))
    selector.show_target()
    assert "GaSe.test_0" in selector.folder_label.text()
    window.metrics_controls.low_rate_button.widget.click()
    assert window.settings.d4s_rate_hz == 2 and window.settings.d80_rate_hz == 1


def test_m2_save_as_and_explicit_calibration(
    window: "MainWindow", tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    from src.analysis import m2

    panel = window.m2_panel
    original = tmp_path / "m2.csv"
    m2.save_csv(
        original,
        [m2.M2Point(0, 10, 12, None), m2.M2Point(1, 15, 17, 3.2)],
        {"Horizontal": None},
        1030,
    )
    panel.open_session(original)
    copy = tmp_path / "new.csv"
    monkeypatch.setattr(
        "src.gui.panels.QFileDialog.getSaveFileName", returns((str(copy), ""))
    )
    panel.save_as()
    monkeypatch.setattr(panel, "_confirm", returns(True))
    window.settings.pixel_size_um = 7.5
    panel.apply_calibration()
    assert [p.pixel_size_um for p in m2.load_csv(copy)[0]] == [7.5, 3.2]
    assert m2.load_csv(original)[0][0].pixel_size_um is None
