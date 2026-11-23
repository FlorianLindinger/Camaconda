import json
import time

import numpy as np
import pytest
import tifffile

from analysis.processing import PowerScale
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


def test_unique_path_does_not_overwrite(tmp_path):
    first = unique_path(tmp_path / "a", ".tif")
    first.write_bytes(b"x")
    assert unique_path(tmp_path / "a", ".tif") != first
    assert unique_path(tmp_path / "a", ".tif", overwrite=True) == first


def test_strip_ending():
    assert (
        strip_ending(__import__("pathlib").Path("x/a.png"), [".tif", ".png"]).name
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
    with tifffile.TiffFile(path) as tif:
        assert len(tif.pages) == 3
        info = json.loads(tif.pages[0].description)["camaconda_video"]
        assert info == {"zero_level": 10.0, "full_scale": 20.0, "fps": 15.0}
        np.testing.assert_array_equal(tif.pages[0].asarray(), np.full((4, 5), 0))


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


def test_background_save_failure_preserves_previous_file(tmp_path, monkeypatch):
    import config
    from core.saving import background_path, save_background

    monkeypatch.setattr(config, "BACKGROUND_DIR", tmp_path)
    original = np.full((4, 4), 15, dtype=np.uint16)
    save_background([original], "camera")

    def fail_write(path, *_args, **_kwargs):
        path.write_bytes(b"partial TIFF")
        raise OSError("simulated write failure")

    monkeypatch.setattr(tifffile, "imwrite", fail_write)
    with pytest.raises(OSError):
        save_background([original + 1], "camera")
    path = background_path("camera")
    np.testing.assert_array_equal(tifffile.imread(path), original)
    assert list(tmp_path.iterdir()) == [path]
