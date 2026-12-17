import json
from pathlib import Path

import cv2
import numpy as np
import pytest
import tifffile
from cameras import flir_boson
from cameras.simulated import (
    FrameRenderer,
    SimulatedBeamCamera,
    scenario_beams,
    write_test_video,
)
from cameras.simulated.settings import SCENARIO_LENGTH_S
from numpy.typing import ArrayLike

from tests.helpers import present

pytestmark = pytest.mark.smoke

SPAN = flir_boson.FULL_SCALE - flir_boson.ZERO_LEVEL


def to_percent(values: ArrayLike) -> np.ndarray:
    return (np.asarray(values, dtype=np.float64) - flir_boson.ZERO_LEVEL) / SPAN * 100.0


def test_scenario_covers_the_test_cases():
    assert len(scenario_beams(1.0)) == 1
    peak = max(scenario_beams(t)[0].peak_percent for t in np.arange(10, 14, 0.1))
    assert peak > 100.0  # triggers the power warning
    assert scenario_beams(15.0) == []
    assert len(scenario_beams(19.0)) == 2
    assert scenario_beams(1.0) == scenario_beams(1.0 + SCENARIO_LENGTH_S)


def test_rendered_frame_matches_ground_truth():
    frame = FrameRenderer(seed=1).render(1.0, 0)
    assert frame.dtype == np.uint16 and frame.shape == (512, 640)
    beam = scenario_beams(1.0)[0]
    center = frame[
        round(beam.y) - 1 : round(beam.y) + 2, round(beam.x) - 1 : round(beam.x) + 2
    ]
    assert to_percent(center.mean()) == pytest.approx(beam.peak_percent, abs=4.0)


def test_beam_off_frame_is_background_only():
    smoothed = cv2.blur(to_percent(FrameRenderer(seed=2).render(15.0, 3)), (9, 9))
    assert smoothed.max() < 6.0
    assert abs(np.median(smoothed)) < 1.5


def test_renderer_is_deterministic():
    np.testing.assert_array_equal(
        FrameRenderer(seed=5).render(7.3, 11), FrameRenderer(seed=5).render(7.3, 11)
    )


def test_camera_interface():
    camera = SimulatedBeamCamera(realtime=False)
    assert camera.read() is None
    camera.open()
    assert camera.is_simulated and present(camera.read()).shape == (512, 640)


def test_exported_tiff_round_trips(tmp_path: Path):
    path = write_test_video(tmp_path / "test_video.tif", seconds=0.3, fps=10)
    with tifffile.TiffFile(path) as tif:
        assert len(tif.pages) == 3
        info = json.loads(tif.pages.first.description)["camaconda_video"]
        assert info["zero_level"] == pytest.approx(flir_boson.ZERO_LEVEL)
        np.testing.assert_array_equal(
            tif.pages[0].asarray(), FrameRenderer().render(0.0, 0)
        )
