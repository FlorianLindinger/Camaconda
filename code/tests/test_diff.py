"""Reference planes, live differences, and TIFF tracking across restarts."""

import time
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np
import pytest
import tifffile
from PySide6.QtTest import QTest
from src import config
from src.analysis.processing import orient
from src.core.diff_reference import DiffFrame, compare_frames, read_diff_tiff
from src.core.saving import SnapshotFormat, save_snapshot

from tests.helpers import present, saved_in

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

    state = tmp_path / "state"
    source = tmp_path / "reference.tiff"
    cache = config.CAMERA_DATA_DIR / "diff-reference.tiff"
    frame = np.array([[-2.25, 1.5], [0.0, 3.25]], dtype=np.float32)
    tifffile.imwrite(source, frame, photometric="minisblack")
    first = MainWindow(open_profile=saved_in(state))
    try:
        assert first.diff_panel.load_reference(source)
        first.diff_panel.plain_corrected.setChecked(True)
        np.testing.assert_array_equal(read_diff_tiff(cache).frame.corrected, frame)
    finally:
        first.close()
    source.unlink()
    second = MainWindow(open_profile=saved_in(state))
    try:
        second.show()
        second.docks["diff"].raise_()
        panel = second.diff_panel
        assert panel.notice.text() == "TIFF not found. Using the app's saved copy."
        assert read_diff_tiff(cache).source == source
        assert panel.plain_corrected.isChecked()
        second.shared.diff_frame.set(DiffFrame(None, frame + [[1, -1], [1, -1]]))
        # A timer draws the comparison every 100 ms, but later on a busy PC.
        deadline = time.monotonic() + 10
        while (
            "Mean absolute 1" not in panel.summary.text()
            and time.monotonic() < deadline
        ):
            QTest.qWait(50)
        signed = panel.image.img_item.pixmap().toImage()
        assert signed.pixelColor(0, 0).name() == "#ff0000"
        assert signed.pixelColor(1, 0).name() == "#0000ff"
        assert "Mean absolute 1" in panel.summary.text()
        assert panel.image.isVisible() and panel.hint.isHidden()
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
        assert panel.hint.isVisible() and panel.image.isHidden()
        assert not cache.exists()
        assert source.exists()
    finally:
        second.close()


def test_diff_use_live_uses_snapshot_average(qapp: "QApplication", tmp_path: Path):
    from src.gui.main_window import MainWindow

    state = tmp_path / "state"
    cache = config.CAMERA_DATA_DIR / "diff-reference.tiff"
    window = MainWindow(open_profile=saved_in(state))
    try:
        window.show()
        window.docks["diff"].raise_()
        window.save_controls.snapshot_seconds_selector.set_and_trigger(0.5)
        window.advanced_controls.simulated_beam_checkbox.set_and_trigger(True)
        deadline = time.monotonic() + 10
        while (
            not window.diff_panel.use_live_button.isEnabled()
            and time.monotonic() < deadline
        ):
            QTest.qWait(100)
        assert window.diff_panel.use_live_button.isEnabled()
        # On a busy PC the first frames can come further apart than the averaging time.
        # Start averaging once frames arrive steadily.
        for _ in range(5):
            shown = window.shared.diff_frame.get()
            deadline = time.monotonic() + 10
            while window.shared.diff_frame.get() is shown:
                assert time.monotonic() < deadline, "no further frame"
                QTest.qWait(10)
        window.diff_panel.use_live_button.click()
        deadline = time.monotonic() + 10
        while not cache.exists() and time.monotonic() < deadline:
            QTest.qWait(100)
        reference = read_diff_tiff(cache)
        assert reference.source is None
        count = reference.frame.info["averaged_frames"]
        assert isinstance(count, int) and count > 1  # all frames of 0.5 s
        assert present(reference.frame.raw).shape == (512, 640)
    finally:
        window.close()


def test_comparison_preserves_displacement_when_registering():
    from src.analysis.comparison import compare_measurements

    y, x = np.indices((120, 160))
    beam = 100 * np.exp(-2 * ((x - 70) ** 2 / 14**2 + (y - 60) ** 2 / 9**2))
    moved = np.roll(beam, (-3, 6), axis=(0, 1))
    info: dict[str, object] = {
        "pixel_size_um": 2.5,
        "power_zero_level": 10,
        "exposure": 1,
        "rotation_deg": 0,
        "mirror": False,
    }
    a = DiffFrame(beam + 10, None, info)
    b = DiffFrame(2 * moved + 10, None, {**info, "exposure": 2})
    result = compare_measurements(a, b, normalized=True, register=True)
    assert result.translation == pytest.approx((-6, 3), abs=1e-5)
    assert result.rows[0][1] == pytest.approx(70, rel=1e-4)
    assert result.rows[1][1] == pytest.approx(45, rel=1e-4)
    assert result.rows[2][1] == pytest.approx(9 / 14, rel=1e-4)
    assert result.rows[3][3] == pytest.approx(15)
    assert result.rows[4][3] == pytest.approx(-7.5)
    assert np.isnan(result.difference[0]).all()
    assert np.nanmax(abs(result.difference)) < 1e-10
    assert "Exposure differs" in str(result.warnings)
    counts = compare_measurements(a, b, normalized=False, register=False)
    np.testing.assert_allclose(counts.difference, 2 * moved - beam, atol=1e-12)


def test_comparison_matches_orientation_and_rejects_bad_inputs():
    from src.analysis.comparison import compare_measurements

    y, x = np.indices((90, 124))
    beam = 100 * np.exp(-2 * ((x - 58) ** 2 / 12**2 + (y - 46) ** 2 / 7**2))
    a = DiffFrame(
        beam + 123, beam, {"rotation_deg": 0, "mirror": False, "pixel_size_um": 2}
    )
    b = DiffFrame(
        None,
        orient(beam, 90, True),
        {"rotation_deg": 90, "mirror": True, "pixel_size_um": 3},
    )
    result = compare_measurements(a, b, normalized=False, register=False)
    assert result.basis == "Background-subtracted"
    np.testing.assert_array_equal(result.difference, 0)
    assert "Pixel size differs" in str(result.warnings)
    assert result.rows[3][-1] == "px"
    with pytest.raises(ValueError, match="sizes differ"):
        compare_measurements(
            a, DiffFrame(beam[:50], None), normalized=False, register=False
        )
    with pytest.raises(ValueError, match="no measurable"):
        compare_measurements(
            a, DiffFrame(np.zeros_like(beam), None), normalized=True, register=False
        )


def test_compare_saved_dialog_exports_original_analysis(
    qapp: "QApplication", tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    import hashlib

    from PySide6.QtCore import QEventLoop, QTimer
    from PySide6.QtWidgets import QFileDialog
    from src.gui.main_window import MainWindow

    from tests.helpers import returns

    y, x = np.indices((100, 140))
    beam = (3000 * np.exp(-2 * ((x - 60) ** 2 / 11**2 + (y - 50) ** 2 / 8**2))).astype(
        np.uint16
    )
    a = save_snapshot(
        tmp_path / "first",
        SnapshotFormat.TIFF,
        np.zeros((*x.shape, 3), np.uint8),
        beam,
        None,
        {"camera": "<script>test</script>"},
    )
    b = tmp_path / "second.tif"
    tifffile.imwrite(b, beam * 2)
    window = MainWindow(open_profile=saved_in(tmp_path / "test"))
    try:
        window.show()
        window.docks["diff"].raise_()
        panel = window.diff_panel
        panel.compare_button.click()
        dialog = present(panel.comparison)
        dialog.select_file(0, a)
        dialog.select_file(1, b)
        loop = QEventLoop()
        dialog.finished_report.connect(loop.quit)
        timer = QTimer()
        timer.setSingleShot(True)
        timer.timeout.connect(loop.quit)
        timer.start(20000)
        dialog.run.click()
        loop.exec()
        assert dialog.export.isEnabled(), dialog.status.text()
        assert "D4σ major [px]" in dialog.preview.toPlainText()
        digest = hashlib.sha256(b.read_bytes()).hexdigest()
        b.unlink()
        out = tmp_path / "report.html"
        monkeypatch.setattr(QFileDialog, "getSaveFileName", returns((str(out), "")))
        dialog.export.click()
        html = out.read_text(encoding="utf-8")
        assert "data:image/png;base64," in html and digest in html
        assert "<script>" not in html and "&lt;script&gt;" in html
        dialog.register.click()
        assert not dialog.export.isEnabled() and dialog.preview.toPlainText() == ""
        assert not panel._reference
    finally:
        # left open, it would cover the windows of later tests: no mouse hover there
        if window.diff_panel.comparison is not None:
            window.diff_panel.comparison.close()
        window.close()


def test_diff_reports_unreadable_references_and_keeps_the_last_one(
    qapp: "QApplication", tmp_path: Path
):
    from src.gui.main_window import MainWindow

    good, broken = tmp_path / "good.tiff", tmp_path / "broken.tiff"
    tifffile.imwrite(good, np.ones((2, 2), np.uint16), photometric="minisblack")
    broken.write_bytes(b"not a TIFF")
    window = MainWindow(open_profile=saved_in(tmp_path / "state"))
    try:
        panel = window.diff_panel
        assert panel.load_reference(good)
        assert not panel.load_reference(broken)
        assert "Could not read TIFF" in panel.notice.text()
        assert "Keeping the current reference" in panel.notice.text()
        assert present(panel._reference).source == good
        good.write_bytes(b"overwritten")
        assert not panel._refresh_source(good, force=True)
        assert "Using the app's saved copy" in panel.notice.text()
        window.shared.diff_frame.set(DiffFrame(np.ones((3, 5), np.uint16), None))
        panel._redraw()
        assert "Image sizes differ" in panel.summary.text()
        panel._clear_reference()
        assert panel._reference is None and not panel.reload_button.isEnabled()
    finally:
        window.close()
