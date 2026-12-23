"""The sidebar's sections, search and controls."""

from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np
import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QLocale, QPoint, QPointF, Qt
from PySide6.QtGui import QStandardItemModel, QValidator, QWheelEvent
from PySide6.QtTest import QSignalSpy, QTest
from PySide6.QtWidgets import (
    QApplication,
    QLabel,
    QLayout,
    QSplitter,
    QToolButton,
    QWidget,
)
from src import config
from src.gui.bottom_bar import BarPlacement
from src.gui.widgets.choices import Checkbox, ChoiceHeader, SourceDropdown
from src.gui.widgets.number_fields import FloatSelector, IntSelector
from src.gui.widgets.sidebar import CollapsibleSection
from src.gui.widgets.toolbar import ButtonsOrMenu, ScrollingRow

from tests.helpers import present, returns, run_events_for, saved_in

if TYPE_CHECKING:
    from src.gui.main_window import MainWindow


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


def test_source_dropdown(qapp: QApplication):
    selected = []
    dropdown = SourceDropdown(lambda: [("a", "Camera A")], on_change=selected.append)
    dropdown.set("a")
    assert dropdown.widget.currentText() == "Camera A"
    dropdown.trigger()
    dropdown.trigger()
    assert selected == ["a"]


def test_dropdown_triggers_again_after_forget(qapp: QApplication):
    selected = []
    dropdown = SourceDropdown(lambda: [("a", "Camera A")], on_change=selected.append)
    dropdown.set("a")
    dropdown.trigger()
    dropdown.forget_last_trigger()
    dropdown.trigger()
    assert selected == ["a", "a"]


def test_label_field_uses_free_space_in_its_bar(window: "MainWindow"):
    field = window.bars.status_label_field
    widths: list[int] = []
    for width in (2400, 700, 2400):
        window.resize(width, 700)
        run_events_for(0.2)
        window.bars.refresh_bottom_bar()
        run_events_for(0.1)
        widths.append(field.width())
    assert widths[0] == widths[2] > 1.5 * widths[1]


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
    window.camera_manager.on_source_changed(camera)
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
    window.camera_manager._set_pixel_size(2.5)
    assert physical_item.isEnabled()
    unit.set_and_trigger("µm")
    assert all(field.isHidden() for field in window.fit_controls.fit_width_fields)
    field = window.fit_controls.fit_width_um_fields[0]
    assert not field.isHidden() and field.isEnabled()
    field.set_and_trigger(25)
    window.camera_manager._set_pixel_size(None)
    assert not field.isEnabled()
    assert window.settings.fit_width_limits_um == (25, None)
    assert "Camera → Pixel size" in window.fit_controls.fit_width_message.text()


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
    live = window.acquisition.contours
    contours = partial(live.measure, analysis_scope=None)
    assert contours(frame, bounds) == ((), ())
    assert all(contours(frame, None))
    window.display_controls.contours_of_region_checkbox.set_and_trigger(True)
    assert all(contours(frame, bounds))


def test_no_setting_or_line_plot_changes_on_wheel(window: "MainWindow"):
    """The wheel scrolls: it never changes a setting or zooms a line plot."""
    from PySide6.QtWidgets import QAbstractSpinBox, QComboBox, QSlider
    from src.gui.panels.live_plot import LazyPlotPanel, LivePlot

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
        run_events_for(0.2)  # it glides there
        assert get() == original
        assert scrollbar.value() > 0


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


# --- Private helpers ---


def _widget_at(layout: QLayout, index: int) -> QWidget:
    item = present(layout.itemAt(index))
    return present(item.widget())


def test_a_wheel_notch_glides_and_quick_notches_add_up(window: "MainWindow"):
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtGui import QWheelEvent

    sidebar = window.sidebar
    bar = sidebar.verticalScrollBar()
    bar.setMaximum(2000)
    bar.setValue(0)

    def notch(angle: int) -> None:
        event = QWheelEvent(
            QPointF(5, 5),
            QPointF(5, 5),
            QPoint(),
            QPoint(0, angle),
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
            Qt.ScrollPhase.NoScrollPhase,
            False,
        )
        sidebar.wheelEvent(event)

    step = bar.singleStep() * QApplication.wheelScrollLines()
    notch(-120)
    notch(-120)
    assert bar.value() < 2 * step
    run_events_for(0.4)
    assert bar.value() == 2 * step
    notch(120)
    notch(240)
    run_events_for(0.4)
    assert bar.value() == 0
