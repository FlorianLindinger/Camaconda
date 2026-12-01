"""Reference planes, live differences, and TIFF tracking across restarts."""

import time
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np
import pytest
import tifffile
from PySide6.QtTest import QTest
from src.analysis.processing import orient
from src.core.diff_reference import DiffFrame, compare_frames, read_diff_tiff
from src.core.saving import SnapshotFormat, save_snapshot
from src.tests.helpers import present

if TYPE_CHECKING:
    from PySide6.QtWidgets import QApplication


def test_snapshot_comparison_uses_matching_planes_and_orientation(tmp_path: Path):
    raw = np.arange(6, dtype=np.uint16).reshape(2, 3) + 10
    corrected = raw.astype(np.float32) - 13.5
    shape = raw.shape
    path = save_snapshot(
        tmp_path / "snapshot",
        SnapshotFormat.TIFF,
        np.zeros((*shape, 3), dtype=np.uint8),
        raw,
        corrected,
        {"rotation_deg": 0, "mirror": False},
    )
    saved = read_diff_tiff(path).frame
    info: dict[str, object] = {"rotation_deg": 90, "mirror": True}
    live_raw = orient(raw, 90, True) - 2
    live_corrected = orient(corrected, 90, True) + 0.25
    delta, basis = compare_frames(DiffFrame(live_raw, live_corrected, info), saved)
    assert basis == "Background-subtracted"
    np.testing.assert_array_equal(delta, np.full((3, 2), 0.25))
    delta, basis = compare_frames(DiffFrame(live_raw, None, info), saved)
    assert basis == "Raw"
    np.testing.assert_array_equal(delta, np.full((3, 2), -2))
    with pytest.raises(ValueError, match="Enable live background subtraction"):
        compare_frames(DiffFrame(live_raw, None), DiffFrame(None, corrected))
    with pytest.raises(ValueError, match="Image sizes differ"):
        compare_frames(DiffFrame(live_raw, None), saved)


def test_diff_tab_tracks_tiff_and_keeps_last_readable_copy(
    qapp: "QApplication", tmp_path: Path
):
    from src.gui.main_window import MainWindow

    state = tmp_path / "state.ini"
    source = tmp_path / "reference.tiff"
    cache = state.with_suffix(".diff.tiff")
    frame = np.array([[-2.25, 1.5], [0.0, 3.25]], dtype=np.float32)
    tifffile.imwrite(source, frame, photometric="minisblack")
    first = MainWindow(state_file_path=state)
    try:
        assert first.diff_panel.load_reference(source)
        first.diff_panel.plain_corrected.setChecked(True)
        np.testing.assert_array_equal(read_diff_tiff(cache).frame.corrected, frame)
    finally:
        first.close()
    source.unlink()
    second = MainWindow(state_file_path=state)
    try:
        second.show()
        second.docks["diff"].raise_()
        panel = second.diff_panel
        assert panel.notice.text() == "TIFF not found. Using the app's saved copy."
        assert read_diff_tiff(cache).source == source
        assert panel.plain_corrected.isChecked()
        second.shared.diff_frame.set(DiffFrame(None, frame + [[1, -1], [1, -1]]))
        QTest.qWait(150)
        signed = panel.image.img_item.pixmap().toImage()
        assert signed.pixelColor(0, 0).name() == "#ff0000"
        assert signed.pixelColor(1, 0).name() == "#0000ff"
        assert "Mean absolute 1" in panel.summary.text()
        panel.mode.setCurrentText("Absolute")
        absolute = panel.image.img_item.pixmap().toImage()
        assert absolute.pixelColor(1, 0).name() == "#ffffff"
        source.write_bytes(b"unfinished TIFF")
        panel.reload_button.click()
        assert "Using the app's saved copy" in panel.notice.text()
        np.testing.assert_array_equal(read_diff_tiff(cache).frame.corrected, frame)
        tifffile.imwrite(source, frame + 1, photometric="minisblack")
        deadline = time.monotonic() + 4
        while panel.notice.text() and time.monotonic() < deadline:
            QTest.qWait(100)
        assert not panel.notice.text()
        np.testing.assert_array_equal(read_diff_tiff(cache).frame.corrected, frame + 1)
        panel.clear_button.click()
        assert not cache.exists()
        assert source.exists()
    finally:
        second.close()


def test_diff_use_live_uses_snapshot_average(qapp: "QApplication", tmp_path: Path):
    from src.gui.main_window import MainWindow

    state = tmp_path / "state.ini"
    cache = state.with_suffix(".diff.tiff")
    window = MainWindow(state_file_path=state)
    try:
        window.show()
        window.docks["diff"].raise_()
        window.save_controls.snapshot_avg_selector.set_and_trigger(3)
        window.advanced_controls.simulated_beam_checkbox.set_and_trigger(True)
        deadline = time.monotonic() + 10
        while (
            not window.diff_panel.use_live_button.isEnabled()
            and time.monotonic() < deadline
        ):
            QTest.qWait(100)
        assert window.diff_panel.use_live_button.isEnabled()
        window.diff_panel.use_live_button.click()
        deadline = time.monotonic() + 10
        while not cache.exists() and time.monotonic() < deadline:
            QTest.qWait(100)
        reference = read_diff_tiff(cache)
        assert reference.source is None
        assert reference.frame.info["averaged_frames"] == 3
        assert present(reference.frame.raw).shape == (512, 640)
    finally:
        window.close()
