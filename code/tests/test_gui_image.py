"""The image view, ROI, markers, zoom and colors."""

import time
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING

import cv2
import numpy as np
import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPixmap, QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMenu
from src.analysis.processing import ColormapMode
from src.core.state import Status
from src.gui.image_view import ImageView

from tests.helpers import (
    present,
    run_events_for,
    save_values,
    saved_in,
    show_camera_image,
)

if TYPE_CHECKING:
    from src.gui.main_window import MainWindow


@pytest.mark.parametrize("roi_width, roi_height", [(920, 600), (60, 36)])
def test_roi_grid_lines_survive_pixmap_scaling(
    window: "MainWindow", roi_width: int, roi_height: int
):
    window.roi_view_image.setFixedSize(297, 203)
    window.display_controls.roi_same_cmap_checkbox.set(True)
    window.drawing.set_grid_lines(5)
    window.display_controls.edge_numbers_checkbox.set_and_trigger(False)
    window.settings.shown_contours = frozenset()
    window.settings.roi_rect = (5, 9, roi_width, roi_height)
    for marker in window.image_view.markers:
        marker.hide()
    rgb = np.zeros((roi_height + 9, roi_width + 5, 3), dtype=np.uint8)
    window.drawing._update_roi_view(rgb)

    image = window.roi_view_image.pixmap().toImage()
    spacing = image.width() / 6
    for extent, sample in (
        (image.width(), partial(_red_at_row, image, 0)),
        (image.height(), partial(_red_at_column, image, 0)),
    ):
        lines = [position for position in range(extent) if sample(position) > 0]
        centered = [extent / 2 + i * spacing for i in range(-2, 3)]
        expected = [position for position in centered if 0 < position < extent]
        assert lines == pytest.approx(expected, abs=1)
    assert not rgb.any()


@pytest.mark.parametrize("count, shown", [(1, 1), (9, 9), (10, 11)])
@pytest.mark.parametrize("height", [480, 512, 640])
def test_grid_has_a_line_through_the_image_center(count: int, shown: int, height: int):
    from PySide6.QtCore import QRectF
    from src.gui.image_drawing import draw_image_grid

    def positions(
        subdivisions: int, visible: QRectF | None = None
    ) -> tuple[list[int], list[int]]:
        canvas = QImage(640, height, QImage.Format.Format_RGB32)
        canvas.fill(0)
        with QPainter(canvas) as painter:
            draw_image_grid(
                painter, QRectF(canvas.rect()), count, visible, subdivisions
            )
        corner = (0, 0) if visible is None else (int(visible.x()), int(visible.y()))
        return (
            [x for x in range(640) if _red_at_row(canvas, corner[1], x) > 0],
            [y for y in range(height) if _red_at_column(canvas, corner[0], y) > 0],
        )

    x, y = positions(1)
    assert len(x) == shown and 320 in x and height // 2 in y
    assert min(x) > 0 and min(y) > 0
    assert [640 - position for position in reversed(x)] == pytest.approx(x, abs=1)
    assert [height - position for position in reversed(y)] == pytest.approx(y, abs=1)
    finer = positions(2)
    assert set(x) <= set(finer[0]) and set(y) <= set(finer[1])
    part = positions(2, QRectF(101, 51, 60, 40))
    assert part[0] == [position for position in finer[0] if 101 <= position <= 161]


@pytest.mark.parametrize("same_colors", [False, True])
def test_roi_fit_strokes_scale_with_display_size_without_baked_overlay(
    qapp: QApplication, same_colors: bool
):
    from src.core.state import Settings, SharedData
    from src.gui.panels.roi_view import RoiView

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
    assert window.drawing.colormap_entries().count("Default") == 1
    timer = window.drawing._colormap_history_timer
    assert timer.interval() == 600_000

    combo.setCurrentText("Turbo")
    assert timer.isActive()
    assert window.drawing._recent_colormaps == []
    timer.timeout.emit()
    combo.setCurrentText("Gray")
    timer.timeout.emit()
    assert window.drawing.colormap_entries()[:3] == ["Default", "Gray", "Turbo"]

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
        window.state.camera is None or panel.view.state.beam is None
    ) and time.monotonic() < deadline:
        run_events_for(0.1)
    window.threads[2].pause()  # the metrics loop would replace the samples below
    run_events_for(0.2)
    window.camera_manager._set_pixel_size(2.0)
    assert panel.view.lines() == ["No target"]
    assert panel.hint.isVisible() and not panel.view.isVisible()
    panel.use_beam_button.widget.click()
    assert panel.view.isVisible() and not panel.hint.isVisible()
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
    window.camera_manager._set_pixel_size(None)
    assert show(106.0, 42.0)[2] == "r 10.0 px"
    window.settings.mirror = True  # another orientation: the target would be wrong
    assert show(106.0, 42.0) == ["No target"]
    assert panel.hint.isVisible()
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
    window.status_reports.on_status(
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
    window.status_reports.on_status(Status(image_range_percent=(0, 100)))
    assert (
        window.display_controls.cmap_range_label.text()
        == "Current full range: 12.0 to 85.5 %"
    )
    window.status_reports.on_status(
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

    camera = present(window.state.camera)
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


def test_display_roi_outline_is_independent_of_analysis(window: "MainWindow"):
    assert window.settings.use_roi
    window.display_controls.show_roi_checkbox.set_and_trigger(False)
    assert not window.image_view.roi.isVisible()
    assert window.settings.use_roi
    window.display_controls.show_roi_checkbox.set_and_trigger(True)
    assert window.image_view.roi.isVisible()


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


def test_distance_tool_and_edge_numbers(
    window: "MainWindow", capsys: pytest.CaptureFixture[str]
):
    view = window.image_view
    window.camera_manager._set_pixel_size(2.0)
    window.bars.toggle_measure()
    assert (
        view.measure_mode and window.bars.status_measure_button.widget.text() == "Stop"
    )
    view._add_measure_point(QPointF(10, 20))
    view._add_measure_point(QPointF(40, 60))
    assert view.measurement() == (30, 40)
    assert "100 µm (Δx 60 µm, Δy 80 µm) · 50.0 px" in capsys.readouterr().out
    view.set_edge_numbers(True)
    assert not view.grab().isNull()  # draws the measurement and the numbers
    QTest.keyClick(view, Qt.Key.Key_Escape)
    assert not view.measure_mode and view.measurement() is None


def test_edge_numbers_follow_the_pixel_size_on_an_unchanged_view(
    qapp: QApplication,
):
    from PySide6.QtCore import QRectF
    from PySide6.QtGui import QImage, QPainter
    from src.gui.image_drawing import draw_edge_numbers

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
    from src.gui.image_drawing import draw_image_ruler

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


def test_zoomed_region_mode_analyzes_the_visible_part(window: "MainWindow"):
    from PySide6.QtCore import QRectF

    view = window.image_view
    window.resize(1400, 900)
    window.docks["full"].raise_()
    show_camera_image(window)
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
    window.drawing.repaint_image()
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


@pytest.mark.parametrize(
    ("color", "expected"),
    [
        ("gray", (128, 128, 128)),
        ("green", (0, 128, 0)),
        ("#12ab9f", (18, 171, 159)),
        ("no color", (128, 128, 128)),  # the fallback
    ],
)
def test_colors_by_name_and_hex(color: str, expected: tuple[int, int, int]):
    from src.analysis.processing import parse_color_to_rgb
    from src.gui.image_items import qcolor

    assert parse_color_to_rgb(color) == expected
    assert qcolor(color).getRgb() == (*expected, 255)


# --- Private helpers ---


def test_markers_can_be_dragged_in_the_roi_view(window: "MainWindow"):
    view = window.roi_view_image
    window.docks["roi"].raise_()
    run_events_for(0.1)
    marker = window.image_view.x_marker
    window.display_controls.show_x_checkbox.set_and_trigger(True)
    marker.set_center(150, 100, user_positioned=True)
    rgb = np.full((400, 500, 3), 40, dtype=np.uint8)

    def draw() -> QImage:
        window.settings.roi_rect = (100, 50, 200, 100)
        view.update_view(
            rgb, same_colors=True, grid_lines=0, edge_numbers=True, ruler=True
        )
        return view.pixmap().toImage()

    without = draw()
    box = view.contentsRect()
    pixmap = view.pixmap()
    left = box.left() + (box.width() - pixmap.width()) / 2
    top = box.top() + (box.height() - pixmap.height()) / 2
    scale = pixmap.width() / 200

    def at(x: float, y: float) -> QPoint:
        return QPointF(left + (x - 100) * scale, top + (y - 50) * scale).toPoint()

    QTest.mouseMove(view, at(150, 100))
    assert view.cursor().shape() == Qt.CursorShape.SizeAllCursor
    QTest.mousePress(view, Qt.MouseButton.LeftButton, pos=at(150, 100))
    QTest.mouseMove(view, at(220, 80))
    QTest.mouseRelease(view, Qt.MouseButton.LeftButton, pos=at(220, 80))
    center = marker.center_in_image()
    assert (center.x(), center.y()) == pytest.approx((220, 80), abs=1)
    assert draw() != without  # drawn at its new place
    assert (rgb == 40).all()  # never into the main image
    QTest.mousePress(view, Qt.MouseButton.LeftButton, pos=at(120, 140))  # beside it
    QTest.mouseMove(view, at(130, 140))
    QTest.mouseRelease(view, Qt.MouseButton.LeftButton, pos=at(130, 140))
    assert marker.center_in_image() == center
    assert view.cursor().shape() == Qt.CursorShape.ArrowCursor


def test_alignment_map_puts_the_beam_on_its_side_of_the_target(qapp: QApplication):
    from src.gui.panels.alignment import AlignmentState, AlignmentView

    view = AlignmentView()
    for size in ((600, 300), (300, 600)):  # numbers beside or below the map
        view.resize(*size)
        view.show_state(
            AlignmentState(
                beam=(130.0, 70.0),
                target=(100.0, 50.0),
                tolerance_px=5.0,
                trail=((120.0, 60.0), (130.0, 70.0)),
            )
        )
        area, _text = view._areas()
        image = view.grab().toImage()
        white = [
            (x, y)
            for x in range(int(area.width()))
            for y in range(int(area.height()))
            if image.pixelColor(x, y).name() == "#ffffff"
        ]
        x, y = np.mean(white, axis=0)
        assert x > area.center().x() and y < area.center().y()  # right and up


def _red_at_row(image: QImage, row: int, x: int) -> int:
    return image.pixelColor(x, row).red()


def _red_at_column(image: QImage, column: int, y: int) -> int:
    return image.pixelColor(column, y).red()
