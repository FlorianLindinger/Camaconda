import json
import time

import numpy as np
import pytest
import tifffile

from analysis.processing import PowerScale
from cameras.video_file import VideoFileCamera
from core.saving import (
    RecordingFormat,
    SnapshotFormat,
    VideoRecorder,
    save_snapshot,
    strip_ending,
    unique_path,
)

RAW = np.full((4, 5), 30000, dtype=np.uint16)
MINUS = RAW.astype(np.int32) - 29000
RGB = np.zeros((4, 5, 3), np.uint8)


@pytest.mark.parametrize("fmt", list(SnapshotFormat))
def test_snapshot_formats(tmp_path, fmt):
    path = save_snapshot(tmp_path / "snap", fmt, RGB, RAW, MINUS, {"fit": {"d": 1}})
    assert path.name == "snap" + fmt.ending and path.exists()
    if fmt is SnapshotFormat.TIFF:
        with tifffile.TiffFile(path) as tif:
            assert tif.pages[0].shape == (4, 5, 3)  # color first: Explorer preview
            np.testing.assert_array_equal(tif.pages[1].asarray(), RAW)
            np.testing.assert_array_equal(tif.pages[2].asarray(), MINUS)
            info = json.loads(tif.pages[0].description)["camaconda_snapshot"]
            assert info == {"fit": {"d": 1}}
    if fmt is SnapshotFormat.NPZ:
        data = np.load(path)
        np.testing.assert_array_equal(data["raw_minus_background"], MINUS)


def test_unique_path_does_not_overwrite(tmp_path):
    first = unique_path(tmp_path / "a", ".tif")
    first.write_bytes(b"x")
    assert unique_path(tmp_path / "a", ".tif") != first
    assert unique_path(tmp_path / "a", ".tif", overwrite=True) == first


def test_strip_ending():
    assert (
        strip_ending(__import__("pathlib").Path("x/a.npz"), [".tif", ".npz"]).name
        == "a"
    )


def test_raw_recording_is_replayable(tmp_path):
    finished = []
    recorder = VideoRecorder(on_finished=finished.append)
    scale = PowerScale(10.0, 20.0)
    path = recorder.start(
        tmp_path / "rec", RecordingFormat.RAW_TIFF, scale, fps=30, every_nth=2
    )
    for i in range(6):
        recorder.add(np.full((4, 5), i, np.uint16), RGB)
    recorder.stop()
    assert finished == [path] and recorder.frames_written == 3
    camera = VideoFileCamera(path)
    camera.open()
    assert camera.num_frames == 3 and camera.zero_level == 10.0 and camera.fps == 15.0
    np.testing.assert_array_equal(camera.read(), np.full((4, 5), 0))


def test_recording_stops_after_max_seconds(tmp_path):
    recorder = VideoRecorder()
    recorder.start(
        tmp_path / "rec",
        RecordingFormat.COLOR_MP4,
        PowerScale(0, 1),
        fps=30,
        max_seconds=0.05,
    )
    recorder.add(RAW, np.zeros((16, 16, 3), np.uint8))
    time.sleep(0.1)
    recorder.add(RAW, np.zeros((16, 16, 3), np.uint8))
    assert not recorder.is_recording
