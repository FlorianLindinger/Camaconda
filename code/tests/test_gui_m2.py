"""The M² tab."""

import time
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np
import pytest
from PySide6.QtWidgets import QApplication, QMessageBox

from tests.helpers import present, returns, run_events_for

if TYPE_CHECKING:
    from src.gui.main_window import MainWindow
    from src.gui.panels.m2 import M2Panel


def test_m2_tab_captures_points_at_entered_positions(
    window: "MainWindow", tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    from cameras.simulated import camera as simulated
    from src import config

    monkeypatch.setattr(config, "CAPTURES_DIR", tmp_path)
    # a steady beam: on a slow computer the captures would reach the scenario's dark part
    steady = simulated.scenario_beams(0)
    monkeypatch.setattr(simulated, "scenario_beams", returns(steady))
    window.advanced_controls.simulated_beam_checkbox.set_and_trigger(True)
    window.docks["m2"].raise_()
    panel = window.m2_panel
    assert not panel.hint.isHidden() and present(panel.plots.parentWidget()).isHidden()
    panel.frames_selector.set(2)
    panel.position_selector.set(5.0)
    panel.step_selector.set(-1.5)
    deadline = time.monotonic() + 20.0
    while not window.acquisition.camera.connected and time.monotonic() < deadline:
        run_events_for(0.1)
    run_events_for(1.0)  # the first connection can be replaced right away
    window.camera_manager._set_pixel_size(None)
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
    window.camera_manager._set_pixel_size(2.0)  # applies to points taken without one
    assert all(p.pixel_size_um == 2.0 and p.d_x_um > 0 for p in panel.points)
    assert panel.table.rowCount() == 3
    assert panel.table.isVisible() and panel.hint.isHidden()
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
    assert not panel.points and panel.hint.isVisible()
    panel.open_session(session / "m2.csv")
    assert [p.z_mm for p in panel.points] == [3.5, 5.0]
    assert panel.points[0].image.endswith(".tif")


def test_m2_measurements_started_in_same_second_are_independent(
    qapp: QApplication, tmp_path: Path
):
    from datetime import datetime
    from unittest.mock import Mock, patch

    from src.analysis import m2
    from src.core.state import Settings
    from src.gui.panels.m2 import M2Panel

    acquisition = Mock(fps=30)
    acquisition.camera.camera = None
    acquisition.camera.connected = True
    panel = M2Panel(Settings(), acquisition)
    panel.save_image_checkbox.set(False)
    with (
        patch("src.gui.panels.m2.captures_folder", return_value=tmp_path),
        patch("src.gui.panels.m2.datetime") as clock,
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
    window.camera_manager._set_pixel_size(None)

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


def test_m2_points_can_be_moved_removed_and_forgotten(
    window: "MainWindow", tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    from src.analysis import m2

    panel = window.m2_panel
    panel._session_dir = tmp_path
    window.camera_manager._set_pixel_size(None)
    for z in (0.0, 1.0, 2.0):
        _deliver_m2_point(panel, _beam(0), z, pixel_size=None)

    def positions() -> list[float]:
        saved, _wavelength = m2.load_csv(tmp_path / "m2.csv")
        assert saved == panel.points
        return [point.z_mm for point in saved]

    present(panel.table.item(0, 0)).setText("1,5")  # a German decimal comma
    assert positions() == [1.0, 1.5, 2.0]
    present(panel.table.item(0, 0)).setText("abc")
    assert positions() == [1.0, 1.5, 2.0]
    assert present(panel.table.item(0, 0)).text().startswith("1")
    panel.remove_selected()  # nothing selected
    panel.table.selectRow(1)
    panel.remove_selected()
    assert positions() == [1.0, 2.0]

    monkeypatch.setattr(panel, "_confirm", returns(False))
    panel.clear()
    assert positions() == [1.0, 2.0]
    monkeypatch.setattr(panel, "_confirm", returns(True))
    panel.clear()
    assert not panel.points and (tmp_path / "m2.csv").exists()

    choose = "src.gui.panels.m2.QFileDialog.getOpenFileName"
    monkeypatch.setattr(choose, returns(("", "")))
    panel.open_session()  # cancelled
    assert not panel.points
    monkeypatch.setattr(choose, returns((str(tmp_path / "m2.csv"), "")))
    panel.open_session()
    assert positions() == [1.0, 2.0]
    (tmp_path / "broken.csv").write_text("no points", "utf-8")
    panel.open_session(tmp_path / "broken.csv")
    assert positions() == [1.0, 2.0]  # kept

    window.camera_manager._set_pixel_size(3.0)
    monkeypatch.setattr(panel, "_confirm", returns(False))
    panel.apply_calibration()
    assert [point.pixel_size_um for point in panel.points] == [None, None]
    monkeypatch.setattr(panel, "_confirm", returns(True))
    panel.apply_calibration()
    assert [point.pixel_size_um for point in panel.points] == [3.0, 3.0]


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
        "src.gui.panels.m2.QFileDialog.getSaveFileName", returns((str(copy), ""))
    )
    panel.save_as()
    monkeypatch.setattr(panel, "_confirm", returns(True))
    window.settings.pixel_size_um = 7.5
    panel.apply_calibration()
    assert [p.pixel_size_um for p in m2.load_csv(copy)[0]] == [7.5, 3.2]
    assert m2.load_csv(original)[0][0].pixel_size_um is None


# --- Private helpers ---


def _deliver_m2_point(
    panel: "M2Panel",
    frame: np.ndarray,
    z: float,
    *,
    roi: tuple[int, int, int, int] | None = None,
    pixel_size: float | None = 2.0,
    background: bool = True,
) -> None:
    """Hand ``panel`` a finished capture as the acquisition thread would."""
    from src.analysis.processing import PowerScale
    from src.core.capture_requests import FrameCapture, FrameCaptureResult
    from src.gui.panels.m2 import _CaptureContext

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
