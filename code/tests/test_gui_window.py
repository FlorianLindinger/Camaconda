"""Start, saved state and messages of the whole window."""

import sys
from itertools import pairwise
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox, QSplitter
from src.gui.bottom_bar import BarPlacement
from src.gui.widgets.terminal import OutputTerminal

from tests.helpers import present, records, returns, run_events_for, saved_in

if TYPE_CHECKING:
    from src.gui.main_window import MainWindow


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


def test_report_button_disabled_without_launcher(window: "MainWindow"):
    button = window.advanced_controls.report_button
    assert not button.widget.isEnabled()
    assert "PyApp" in button.toolTip()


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
    first.camera_manager._set_pixel_size(2.0)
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
    present(first.bars.status_digital_gain_selector.slider).setValue(35)
    gain = first.bars.status_digital_gain_selector.get()
    assert gain > 1
    assert (
        first.display_controls.digital_gain_selector.get()
        == first.settings.digital_gain
        == gain
    )
    for value in (0.1, 250):  # beyond the slider
        first.display_controls.digital_gain_selector.widget.setValue(value)
        assert first.settings.digital_gain == value
        assert first.bars.status_digital_gain_selector.get() == value
    first.display_controls.digital_gain_selector.widget.setValue(1)
    QTest.keyClick(
        present(first.display_controls.digital_gain_selector.slider), Qt.Key.Key_Right
    )
    gain = first.display_controls.digital_gain_selector.get()
    assert gain == 1.02
    assert (
        first.bars.status_digital_gain_selector.get()
        == first.settings.digital_gain
        == gain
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
        and second.bars.status_message.isHidden()
    )
    assert second.bar_controls.readout_places["fit_error"].get() == BarPlacement.OFF
    assert second.fit_controls.error_thresholds == (3, 10, 15)
    assert second.height_map_panel.get_saved_state() == [-5.0, None]
    assert second.height_map_panel.height_locks[0].isChecked()
    assert (
        second.bars.status_digital_gain_selector.get()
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


def test_help_button_replaces_f1_and_quit_shortcuts(
    window: "MainWindow", monkeypatch: pytest.MonkeyPatch
):
    dialogs = []
    monkeypatch.setattr(QMessageBox, "information", records(dialogs))
    shortcuts = {action.shortcut().toString() for action in window.actions()}
    assert "F1" not in shortcuts and "Ctrl+Q" not in shortcuts
    assert window.bars.status_help_button.x() < window.bars.status_bg_button.x()
    window.bars.status_help_button.widget.click()
    assert len(dialogs) == 1
    text = str(dialogs[0][2])
    assert "Ctrl+S" in text and "Ctrl+P" in text
    assert "F1" not in text and "Ctrl+Q" not in text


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


def test_starting_skips_slow_imports_until_they_are_needed(
    window: "MainWindow", qapp: QApplication
):
    empty_canvas = window.height_map_panel.canvas
    qapp.processEvents()  # with another tab in front
    assert window.height_map_panel.canvas is empty_canvas
    window.docks["height_map"].raise_()
    qapp.processEvents()
    assert window.height_map_panel.canvas is not empty_canvas


def test_gui_reset_discards_later_direct_writes(window: "MainWindow"):
    state = window.gui_state
    state.reset()
    state.setValue("camera/sample/gain", 7)
    state.setValue("reminder", 85)
    state.save_state()
    assert state.allKeys() == []


def test_start_message_closes_with_the_window(window: "MainWindow"):
    from PySide6.QtWidgets import QMessageBox

    window.show()
    window.status_reports.show_start_message("Data folder")
    box = window.findChild(QMessageBox, "start_message")
    assert isinstance(box, QMessageBox)
    assert box.isVisible() and not box.isModal()
    assert window.close()
    assert box.close()
