"""The 3D tab."""

import time
from typing import TYPE_CHECKING
from unittest.mock import Mock

import numpy as np
import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QColor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QPushButton
from src import config
from src.gui.bottom_bar import BarPlacement

from tests.helpers import present, records, run_events_for, show_camera_image

if TYPE_CHECKING:
    from src.gui.main_window import MainWindow


def test_second_moments_and_height_map(window: "MainWindow"):
    window.bar_controls.readout_places["d4s_average"].set_and_trigger(BarPlacement.OFF)
    window.advanced_controls.simulated_beam_checkbox.set_and_trigger(True)
    window.bar_controls.readout_places["d4s_major"].set_and_trigger(BarPlacement.BOTTOM)
    window.bar_controls.readout_places["d80"].set_and_trigger(BarPlacement.BOTTOM)
    window.docks["height_map"].raise_()
    deadline = time.monotonic() + 30  # a busy computer connects and measures slowly
    while (
        not all(size in window.bars.status_readouts.text() for size in ("D4σ", "D80"))
        and time.monotonic() < deadline
    ):
        run_events_for(0.1)
    assert "D4σ" in window.bars.status_readouts.text()
    assert "D80" in window.bars.status_readouts.text()
    window.bar_controls.readout_places["d4s_major"].set_and_trigger(BarPlacement.OFF)
    window.bar_controls.readout_places["d80"].set_and_trigger(BarPlacement.OFF)
    run_events_for(0.3)
    assert not window.settings.bottom_size_readouts
    assert not window.shared.beam_sizes.get()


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
        panel.update_map(frame, (0, 15), "Jet", window.drawing._to_percent)
        assert panel.view_angles == expected
        assert not panel.axis_visible[hidden_axis]
        assert sum(panel.axis_visible.values()) == 2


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


def test_dragging_the_3d_view_pauses_the_side_panels(
    window: "MainWindow", monkeypatch: pytest.MonkeyPatch
):
    show_camera_image(window, (40, 60))
    window.state.visible_docks = {"full", "roi"}
    shown: list[tuple[object, ...]] = []
    monkeypatch.setattr(window.drawing, "_update_roi_view", records(shown))
    window.height_map_panel._set_dragging(True)
    window.drawing._last_interaction_display_t = 0.0
    window.drawing.repaint_image()
    assert shown == []  # the full image updated, the ROI view waits
    window.height_map_panel._set_dragging(False)
    window._layout_interaction_deadline = 0.0
    window.drawing._last_interaction_aux_t = 0.0
    window.drawing.repaint_image()
    assert len(shown) == 1
    window.image_view.set_zoom_enabled(True)
    window.image_view.zoom_by(2)  # moving the image: a rare redraw is enough
    now = time.perf_counter()
    window.drawing._last_interaction_display_t = 0.0
    window.drawing._last_interaction_aux_t = (
        now - 2 * config.INTERACTIVE_SIDE_PANEL_REFRESH_S
    )
    window.drawing.repaint_image()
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
    from src.gui.panels.height_map import _AMBIENT, _camera_light, _hillshade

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
    from src.gui.panels.height_map import HeightMapPanel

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


def test_3d_view_without_opengl_offers_the_install(
    qapp: QApplication, monkeypatch: pytest.MonkeyPatch
):
    from src.gui.panels import height_map as height_map_panel

    monkeypatch.setattr(height_map_panel, "_gl_module", lambda: None)
    panel = height_map_panel.HeightMapPanel()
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
    from src.gui.panels import height_map as height_map_panel

    monkeypatch.setattr(
        height_map_panel, "_gl_module", object
    )  # PyOpenGL installed ...
    monkeypatch.setattr(
        height_map_panel, "_opengl_works", lambda: False
    )  # ... but no driver
    panel = height_map_panel.HeightMapPanel()
    panel.load_3d_view()
    assert panel.canvas.objectName() == "missing_opengl"
    assert panel.canvas.findChild(QPushButton) is None
    message = panel.canvas.findChild(QLabel)
    assert message is not None
    assert "doesn't provide" in message.text()
    panel.update_map(np.arange(16).reshape(4, 4), (0, 15), "Gray", lambda v: v)
    assert panel.height_limits == (0, 15)


def test_heights_between_the_surface_points_are_linear():
    from src.gui.panels.height_map import _heights_at

    columns, rows = np.array([0.0, 2.0, 5.0]), np.array([10.0, 14.0])
    surface = 3 * columns + 7 * rows[:, None]
    x, y = np.array([0.0, 1.5, 4.0, 5.0, 9.0]), np.array([10.0, 11.0, 13.0, 14.0, 20.0])
    expected = 3 * np.minimum(x, 5) + 7 * np.minimum(y, 14)  # outside: that of the edge
    np.testing.assert_allclose(_heights_at(surface, columns, rows, x, y), expected)
    one_row = _heights_at(surface[:1], columns, rows[:1], x, y)
    np.testing.assert_allclose(one_row, 3 * np.minimum(x, 5) + 70)


def test_3d_wire_is_cut_where_it_leaves_the_height_range():
    from src.gui.panels.height_map import _clip_wire_heights

    segments = np.array(
        [
            [[0, 0, 0], [10, 0, 100]],  # through the whole range
            [[0, 5, 30], [10, 5, 40]],  # inside
            [[0, 9, 90], [10, 9, 95]],  # above
            [[0, 7, 20], [10, 7, 20]],  # level, on the limit
        ],
        dtype=np.float64,
    )
    clipped, visible = _clip_wire_heights(segments, 20, 80)
    assert visible.tolist() == [True, True, False, True]
    assert clipped[0].tolist() == [[2, 0, 20], [8, 0, 80]]
    assert np.array_equal(clipped[1:], segments[[1, 3]])


def test_3d_axes_and_wires_match_the_image(
    window: "MainWindow", monkeypatch: pytest.MonkeyPatch
):
    """What is sent to the graphics card, which the tests don't have."""
    panel = window.height_map_panel
    items = Mock()
    monkeypatch.setattr(panel, "_items", items)
    monkeypatch.setattr(panel, "_text", QColor("white"))
    panel.restore_saved_state((0, 50))
    outline = np.array([[[10, 10]], [[20, 10]], [[20, 30]]], np.int32)
    panel.show_contours.set(True)
    panel.update_map(
        np.full((41, 81), 30.0), (0, 100), "Default", lambda image: image,
        fit=(70, 25, 27, 26, 18, 0.2, 5, 0.01),
        contours=[((255, 160, 0), outline)],
    )  # fmt: skip
    panel._draw_surface()
    panel._draw_contours()
    panel._draw_fit_wire()
    panel._draw_axes()
    labels, _color = items.set_labels.call_args.args
    assert [text for _pos, text in labels["x"]] == [
        "0",
        "20",
        "40",
        "60",
        "80",
        "Horizontal [px]",
    ]
    assert [text for _pos, text in labels["y"]][-1] == "Vertical [px]"
    heights = {text: position[2] for position, text in labels["z"][:-1]}
    assert heights["0"] == pytest.approx(0)
    assert heights["50"] == pytest.approx(panel.BOX_HEIGHT)
    left, right = (labels["x"][index][0][0] for index in (0, 4))
    assert -left == pytest.approx(right)  # centered
    surface = items.surface.setData.call_args.kwargs
    assert surface["z"].shape == (81, 41) and len(surface["colors"]) == 81 * 41
    assert np.allclose(surface["z"], 30 / 50 * panel.BOX_HEIGHT)
    contour = items.contours.setData.call_args.kwargs["pos"]
    assert contour.shape == (6, 3)
    assert (contour[:, 2] > surface["z"].max()).all()  # clear of the surface
    wire = items.wire.setData.call_args.kwargs["pos"]
    assert len(wire) and wire[:, 2].max() <= panel.BOX_HEIGHT * 1.0001
    items.set_labels.reset_mock()
    panel._draw_axes()  # nothing changed
    items.set_labels.assert_not_called()
