import json
import time
from pathlib import Path

import numpy as np
import pytest
import tifffile
from src.analysis.processing import PowerScale
from src.core.saving import (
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
def test_snapshot_formats(tmp_path: Path, fmt: SnapshotFormat):
    path = save_snapshot(tmp_path / "snap", fmt, RGB, RAW, MINUS, {"fit": {"d": 1}})
    assert path.name == "snap" + fmt.ending and path.exists()
    if fmt is SnapshotFormat.TIFF:
        with tifffile.TiffFile(path) as tif:
            preview = tif.pages[0]
            assert isinstance(preview, tifffile.TiffPage)
            assert preview.shape == (4, 5, 3)  # color first: Explorer preview
            np.testing.assert_array_equal(tif.pages[1].asarray(), RAW)
            np.testing.assert_array_equal(tif.pages[2].asarray(), MINUS)
            info = json.loads(preview.description)["camaconda_snapshot"]
            assert info == {"fit": {"d": 1}}


def test_unique_path_does_not_overwrite(tmp_path: Path):
    first = unique_path(tmp_path / "a", ".tif")
    first.write_bytes(b"x")
    assert unique_path(tmp_path / "a", ".tif") != first
    assert unique_path(tmp_path / "a", ".tif", overwrite=True) == first


def test_strip_ending():
    assert (
        strip_ending(Path("x/a.png"), [".tif", ".png"]).name
        == "a"
    )


def test_raw_recording_is_replayable(tmp_path: Path):
    finished: list[Path] = []
    recorder = VideoRecorder(on_finished=finished.append)
    scale = PowerScale(10.0, 20.0)
    settings = {"exposure": 250.0, "exposure_unit": "us", "roi_rect": (1, 2, 3, 4)}
    path = recorder.start(
        tmp_path / "rec",
        RecordingFormat.RAW_TIFF,
        scale,
        fps=30,
        every_nth=2,
        info=settings,
    )
    for i in range(6):
        recorder.add(np.full((4, 5), i, np.uint16), RGB)
    recorder.stop()
    assert finished == [path] and recorder.frames_written == 3
    with tifffile.TiffFile(path) as tif:
        assert len(tif.pages) == 3
        first_frame = tif.pages[0]
        assert isinstance(first_frame, tifffile.TiffPage)
        info = json.loads(first_frame.description)["camaconda_video"]
        assert info["settings"] == {**settings, "roi_rect": [1, 2, 3, 4]}
        del info["settings"]
        assert info == {"zero_level": 10.0, "full_scale": 20.0, "fps": 15.0}
        np.testing.assert_array_equal(first_frame.asarray(), np.full((4, 5), 0))


def test_recording_stops_after_max_seconds(tmp_path: Path):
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


def test_background_save_failure_preserves_previous_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    import config
    from cameras import Camera
    from src.core.saving import background_path, save_background

    monkeypatch.setattr(config, "CAMERA_DATA_DIR", tmp_path)
    camera = Camera()
    original = np.full((4, 4), 15, dtype=np.uint16)
    save_background([original], camera)

    def fail_write(path: Path, *_args: object, **_kwargs: object) -> None:
        path.write_bytes(b"partial TIFF")
        raise OSError("simulated write failure")

    monkeypatch.setattr(tifffile, "imwrite", fail_write)
    with pytest.raises(OSError):
        save_background([original + 1], camera)
    path = background_path(camera)
    np.testing.assert_array_equal(tifffile.imread(path), original)
    assert list(path.parent.iterdir()) == [path]


def test_camera_calibration_is_isolated_for_two_units(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    import config
    from cameras import Camera
    from src.core.saving import (
        background_path,
        load_background,
        load_camera_limits,
        load_dead_pixels,
        save_background,
        save_camera_limits,
        save_dead_pixels,
    )

    monkeypatch.setattr(config, "CAMERA_DATA_DIR", tmp_path)
    first, second = Camera(), Camera()
    first.source_identity, second.source_identity = "video:0", "video:1"
    frame = np.full((4, 4), 15, dtype=np.uint16)
    save_background([frame], first)
    save_dead_pixels(first, ((1, 2),))
    first.max_power_allowed_percent = 83
    first.run_self_correction_every_s = 45
    save_camera_limits(first)
    reconnected = Camera()
    reconnected.source_identity = first.source_identity
    load_camera_limits(reconnected)
    load_camera_limits(second)
    assert reconnected.max_power_allowed_percent == 99  # the default: not kept
    assert reconnected.run_self_correction_every_s == 45
    assert second.max_power_allowed_percent == 99
    np.testing.assert_array_equal(load_background(first), frame)
    assert load_dead_pixels(first) == ((1, 2),)
    assert load_background(second) is None
    assert load_dead_pixels(second) == ()
    assert background_path(first).parent != background_path(second).parent
