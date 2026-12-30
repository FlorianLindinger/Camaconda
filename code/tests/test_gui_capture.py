"""Snapshots, screenshots, recordings, backgrounds and file names."""

import time
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np
import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QDesktopServices, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QInputDialog,
    QLabel,
    QMessageBox,
)
from src import config
from src.gui.bottom_bar import BarPlacement

from tests.helpers import (
    present,
    records,
    returns,
    run_events_for,
    save_values,
    saved_in,
)

if TYPE_CHECKING:
    from src.gui.main_window import MainWindow


def test_keep_awake_until_recording_flush_and_snapshot_finish(
    window: "MainWindow", tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    calls: list[bool] = []
    monkeypatch.setattr("src.gui.window.status.set_windows_awake", calls.append)
    monkeypatch.setattr(config, "CAPTURES_DIR", tmp_path)
    window.advanced_controls.simulated_beam_checkbox.set_and_trigger(True)
    deadline = time.monotonic() + 5
    while not window.acquisition.camera.connected and time.monotonic() < deadline:
        run_events_for(0.1)
    assert window.acquisition.camera.connected
    window.save_controls.screenshot_checkbox.set(False)
    window.save_controls.snapshot_seconds_selector.set(0.5)
    window.captures.on_record_click()
    window.captures.on_snapshot_click()
    assert calls == [True]
    window.captures.on_record_click()
    assert window.settings.capture_active
    window.settings.window_minimized = True
    deadline = time.monotonic() + 30  # the fit process starts first
    while window.settings.capture_active and time.monotonic() < deadline:
        run_events_for(0.1)
    assert calls == [True, False]
    assert list((tmp_path / "snapshots").glob("*.tif"))


@pytest.mark.parametrize("fails", [False, True])
def test_the_image_border_flashes_only_after_a_saved_snapshot(
    window: "MainWindow", tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fails: bool
):
    def save(*_args: object) -> Path:
        if fails:
            raise OSError("disk full")
        return tmp_path / "a.tif"

    flashes: list[float] = []
    view = window.image_view
    monkeypatch.setattr("src.core.acquisition.save_snapshot", save)
    monkeypatch.setattr("src.gui.image_view.animations_enabled", returns(True))
    monkeypatch.setattr(config, "CAPTURES_DIR", tmp_path)
    window.docks["full"].raise_()
    view._flash_animation.valueChanged.connect(flashes.append)
    window.save_controls.screenshot_checkbox.set(False)
    window.advanced_controls.simulated_beam_checkbox.set_and_trigger(True)
    deadline = time.monotonic() + 15
    while not window.state.camera_image_shown and time.monotonic() < deadline:
        run_events_for(0.1)
    window.captures.on_snapshot_click()
    assert not flashes  # not at the click
    while window.settings.capture_active and time.monotonic() < deadline:
        run_events_for(0.05)
    run_events_for(0.5)
    assert bool(flashes) != fails
    assert view._flash_opacity == 0


def test_always_awake_outlasts_a_capture_and_ends_with_the_window(
    window: "MainWindow", monkeypatch: pytest.MonkeyPatch
):
    calls: list[bool] = []
    monkeypatch.setattr("src.gui.window.status.set_windows_awake", calls.append)
    checkbox = window.advanced_controls.always_awake_checkbox
    assert not checkbox.get()  # off by default
    checkbox.set_and_trigger(True)
    assert calls == [True] and not window.settings.capture_active
    window.status_reports.set_operation_active("recording", True)
    assert window.settings.capture_active
    window.status_reports.set_operation_active("recording", False)
    assert calls == [True] and not window.settings.capture_active
    window.close()
    assert calls == [True, False]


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
    field = window.bars.status_label_field
    assert (
        window.bars.top_bar.isAncestorOf(field) and field.isVisible()
    )  # on by default
    editor = present(field.widget.lineEdit())
    editor.setFocus()
    QTest.keyClicks(editor, "GaSe 45°/2")
    assert window.save_controls.label_field.get() == "GaSe 45°/2"
    QTest.keyClick(editor, Qt.Key.Key_Return)
    base = tmp_path / "snapshots" / "GaSe 45°_2"  # no new folder
    assert requests == [(base, "GaSe 45°/2")]
    assert editor.selectedText() == "GaSe 45°/2"  # ready for the next one
    window.captures.on_action_finished("snapshot")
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


def test_label_is_kept_after_a_restart(window: "MainWindow", tmp_path: Path):
    from src.gui.main_window import MainWindow

    run_events_for(0.3)  # the saved state is restored once events run
    editor = present(window.bars.status_label_field.widget.lineEdit())
    QTest.keyClicks(editor, "GaSe")
    window.close()
    second = MainWindow(open_profile=saved_in(tmp_path / "state"))
    try:
        second.show()
        run_events_for(0.3)
        assert second.settings.label == "GaSe"
        assert second.bars.status_label_field.get() == "GaSe"
        assert second.save_controls.label_field.get() == "GaSe"
    finally:
        second.close()


def test_session_collects_new_files_in_its_folder(
    window: "MainWindow", tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    import json

    from src.core import session

    monkeypatch.setattr(config, "CAPTURES_DIR", tmp_path)
    window.advanced_controls.simulated_beam_checkbox.set_and_trigger(True)
    deadline = time.monotonic() + 5
    while window.state.camera is None and time.monotonic() < deadline:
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
    window.camera_manager._set_pixel_size(3.5)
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
    scale = window.bars._bar_scale[BarPlacement.BOTTOM]  # 11 pt bars by default
    assert window.bars.status_digital_gain_selector.width() == round(206 * scale)
    assert not window.bars.status_screenshot_button.isHidden()
    messages: list[str] = []
    window.signals.print_html.connect(messages.append)
    window.bars.status_screenshot_button.widget.click()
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
    monkeypatch.setattr("src.gui.window.capture.annotate", record)
    window.bars.status_screenshot_button.widget.click()
    controls, view = window.display_controls, window.image_view
    controls.show_x_checkbox.set_and_trigger(True)
    controls.show_circle_checkbox.set_and_trigger(True)
    view.circle_marker.set_diameter(40)
    window.settings.pixel_size_um = 5.0
    camera = SimulatedBeamCamera()
    camera.exposure_unit = "µs"
    window.state.camera, window.settings.exposure = camera, 2500.0
    window.bars.status_screenshot_button.widget.click()
    hidden, shown = ("\n".join(lines) for lines in texts)
    assert "marker" not in hidden and "Circle" not in hidden
    assert "Exposure" not in hidden and "Exposure: 2.5 ms" in shown
    x, y = window.camera_views.marker_position(view.circle_marker)
    assert f"Circle: H {5 * x:.1f}, V {5 * y:.1f}, diameter 200.0 µm" in shown
    x, y = window.camera_views.marker_position(view.x_marker)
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

    window.bars.status_screenshot_button.widget.click()
    assert window.bars.status_snapshot_button.widget.isEnabled()
    screenshot_dir = tmp_path / "screenshots"
    assert not QImage(str(screenshot_dir / "beam_screen.png")).isNull()
    assert sorted(path.name for path in screenshot_dir.iterdir()) == ["beam_screen.png"]
    assert not (tmp_path / "snapshots").exists()


def test_background_subtraction_toggle_stays_synced(
    window: "MainWindow", monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(window.acquisition, "background_exists", lambda: False)
    window.bars.status_bg_checkbox.widget.click()
    assert not window.settings.subtract_background
    assert (
        not window.camera_controls.bg_checkbox.get()
        and not window.bars.status_bg_checkbox.get()
    )

    monkeypatch.setattr(window.acquisition, "background_exists", lambda: True)
    window.bars.status_bg_checkbox.widget.click()
    assert window.settings.subtract_background
    assert (
        window.camera_controls.bg_checkbox.get()
        and window.bars.status_bg_checkbox.get()
    )
    window.camera_controls.bg_checkbox.widget.click()
    assert not window.settings.subtract_background
    assert not window.bars.status_bg_checkbox.get()

    window.camera_controls.bg_checkbox.widget.click()
    assert window.bars.status_bg_checkbox.get()
    window.signals.background_switched_off.emit()
    assert not window.settings.subtract_background
    assert (
        not window.camera_controls.bg_checkbox.get()
        and not window.bars.status_bg_checkbox.get()
    )


def test_annotation_checkboxes_choose_what_saved_images_show(window: "MainWindow"):
    boxes = window.save_controls.annotation_checkboxes
    assert window.settings.hidden_annotations == frozenset()
    assert all(box.get() and box.objectName() for box in boxes.values())
    boxes["fit_center"].set_and_trigger(False)
    boxes["roi"].set_and_trigger(False)
    assert window.settings.hidden_annotations == {"fit_center", "roi"}
    boxes["roi"].set_and_trigger(True)
    assert window.settings.hidden_annotations == {"fit_center"}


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
        else window.bars.status_bg_checkbox
    )
    clicked.widget.click()
    pending = window.captures._background_request
    assert pending is not None
    assert not window.settings.subtract_background
    for button in (window.camera_controls.bg_checkbox, window.bars.status_bg_checkbox):
        assert not button.isEnabled() and not button.get()
        button.widget.click()
    assert window.captures._background_request is pending

    deadline = time.monotonic() + 5
    while not window.shared.background_subtracted.get() and time.monotonic() < deadline:
        run_events_for(0.1)
    assert window.acquisition.background_exists()
    assert window.shared.background_subtracted.get()
    assert (
        window.camera_controls.bg_checkbox.isEnabled()
        and window.camera_controls.bg_checkbox.get()
    )
    assert (
        window.bars.status_bg_checkbox.isEnabled()
        and window.bars.status_bg_checkbox.get()
    )


def test_failed_auto_background_capture_leaves_subtraction_off(
    window: "MainWindow", tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    from src import config

    def fail_save(*_args):
        raise OSError("simulated write failure")

    monkeypatch.setattr(config, "CAMERA_DATA_DIR", tmp_path)
    monkeypatch.setattr("src.core.background.save_background_image", fail_save)
    window.advanced_controls.simulated_beam_checkbox.set_and_trigger(True)
    run_events_for(1.0)
    window.camera_controls.bg_seconds_selector.set(0.0)
    window.bars.status_bg_checkbox.widget.click()
    assert window.captures._background_request is not None
    deadline = time.monotonic() + 5
    while (
        window.captures._background_request is not None and time.monotonic() < deadline
    ):
        run_events_for(0.1)
    assert window.captures._background_request is None
    assert not window.settings.subtract_background
    assert (
        window.camera_controls.bg_checkbox.isEnabled()
        and not window.camera_controls.bg_checkbox.get()
    )
    assert (
        window.bars.status_bg_checkbox.isEnabled()
        and not window.bars.status_bg_checkbox.get()
    )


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
        assert window.captures._background_request is None
        assert not window.acquisition.background_exists()
        assert not window.settings.subtract_background
    finally:
        window.close()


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


def test_file_naming_options(
    window: "MainWindow", tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    from PySide6.QtWidgets import QFileDialog
    from src.gui.file_naming import FILE_NAMING

    base = tmp_path / "shot"
    dropdown = window.save_controls.file_naming_dropdown
    assert window.captures._output_target(base, ".tif") == (base, False)
    replace = FILE_NAMING["replace"]  # a choice of its own, e.g. the recording's
    assert window.captures._output_target(base, ".tif", naming=replace) == (base, True)
    dropdown.set(FILE_NAMING["replace"])
    assert window.captures._output_target(base, ".tif") == (base, True)
    dropdown.set(FILE_NAMING["time"])
    named, overwrite = present(window.captures._output_target(base, ".tif"))
    assert named.name.startswith("shot_20") and not overwrite
    dropdown.set(FILE_NAMING["ask"])
    monkeypatch.setattr(
        QFileDialog, "getSaveFileName", returns((str(tmp_path / "x.tif"), ""))
    )
    assert window.captures._output_target(base, ".tif") == (tmp_path / "x", False)
    (tmp_path / "x.png").touch()
    monkeypatch.setattr(QMessageBox, "question", returns(QMessageBox.StandardButton.No))
    assert window.captures._output_target(base, ".tif", also=(".png",)) is None
    monkeypatch.setattr(QFileDialog, "getSaveFileName", returns(("", "")))
    assert window.captures._output_target(base, ".tif") is None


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


def test_session_buttons_ask_for_a_name_or_a_folder(
    window: "MainWindow",
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
):
    from src.core import session

    opened: list[tuple[object, ...]] = []
    monkeypatch.setattr(config, "CAPTURES_DIR", tmp_path)
    monkeypatch.setattr(QDesktopServices, "openUrl", records(opened))
    controls = window.save_controls.session
    monkeypatch.setattr(QInputDialog, "getText", returns(("GaSe", False)))
    controls._on_start_or_end()  # cancelled
    controls._open_notes()
    assert session.active_session() is None and not opened
    monkeypatch.setattr(QInputDialog, "getText", returns(("GaSe", True)))
    controls._on_start_or_end()
    folder = present(session.active_session())
    controls._open_notes()
    assert (folder / session.NOTES_FILE).exists() and len(opened) == 1
    renamed = folder.rename(tmp_path / "moved")
    controls._open_notes()  # reports it
    assert "Could not open the notes" in capsys.readouterr().out and len(opened) == 1
    renamed.rename(folder)
    controls._on_start_or_end()  # the same button ends it
    assert session.active_session() is None
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", returns(""))
    controls._on_open()  # cancelled
    assert session.active_session() is None
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", returns(str(folder)))
    controls._on_open()
    assert session.active_session() == folder


def test_a_session_that_cannot_be_created_is_reported(
    window: "MainWindow",
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
):
    from src.core import session

    blocked = tmp_path / "a file, not a folder"
    blocked.touch()
    monkeypatch.setattr(config, "CAPTURES_DIR", blocked)
    window.save_controls.session.start("GaSe")
    assert session.active_session() is None
    assert "Could not start the session" in capsys.readouterr().out
