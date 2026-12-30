import json
import time
from pathlib import Path

import cv2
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

from tests.helpers import returns

RAW = np.full((4, 5), 30000, dtype=np.uint16)
MINUS = RAW.astype(np.int32) - 29000
RGB = np.zeros((4, 5, 3), np.uint8)


@pytest.mark.parametrize("fmt", list(SnapshotFormat))
@pytest.mark.smoke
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
            # Windows Explorer: Properties > Details > Comments
            comment = bytes(preview.tags[0x9C9C].value).decode("utf-16-le")
            assert comment.startswith("Camaconda snapshot. Page 1: color")
    if fmt is SnapshotFormat.RAW_TIFF:
        with tifffile.TiffFile(path) as tif:
            np.testing.assert_array_equal(tif.pages[0].asarray(), RAW)
            np.testing.assert_array_equal(tif.pages[1].asarray(), MINUS)
    if fmt is SnapshotFormat.TIFF_PNG:
        assert path.with_suffix(".png").is_file()
    if fmt is SnapshotFormat.NUMPY:
        with np.load(path) as data:
            np.testing.assert_array_equal(data["raw"], RAW)
            np.testing.assert_array_equal(data["raw_minus_background"], MINUS)
    if fmt is SnapshotFormat.CSV:
        np.testing.assert_array_equal(np.loadtxt(path, delimiter=","), MINUS)
    sidecar = path.with_name(path.name + ".json")
    has_room = fmt in (
        SnapshotFormat.TIFF,
        SnapshotFormat.TIFF_PNG,
        SnapshotFormat.RAW_TIFF,
    )
    assert sidecar.exists() != has_room


def test_tiff_and_png_snapshots_share_a_free_name(tmp_path: Path):
    (tmp_path / "snap.png").touch()  # only the PNG name is taken
    path = save_snapshot(tmp_path / "snap", SnapshotFormat.TIFF_PNG, RGB, RAW, None, {})
    assert path.name == "snap_0.tif" and path.with_suffix(".png").is_file()


def test_unique_path_does_not_overwrite(tmp_path: Path):
    first = unique_path(tmp_path / "a", ".tif")
    first.write_bytes(b"x")
    assert unique_path(tmp_path / "a", ".tif") != first
    assert unique_path(tmp_path / "a", ".tif", overwrite=True) == first


def test_strip_ending():
    assert strip_ending(Path("x/a.png"), [".tif", ".png"]).name == "a"


def test_save_notification_runs_off_thread_only_with_launcher(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    import threading

    import pyapp_api
    from src.core.saving import notify_saved

    path = tmp_path / "recording.tif"
    path.touch()
    sent = threading.Event()
    calls: list[tuple[str, str, str, threading.Thread]] = []

    def notify(title: str, message: str, *, open_path: str) -> None:
        calls.append((title, message, open_path, threading.current_thread()))
        sent.set()

    monkeypatch.setattr(pyapp_api, "notify", notify)
    monkeypatch.setattr(pyapp_api, "launched", lambda: False)
    notify_saved("Direct", "test", path)
    monkeypatch.setattr(pyapp_api, "launched", lambda: True)
    notify_saved("Done", "saved", path)
    assert sent.wait(3)
    assert len(calls) == 1
    assert calls[0][:3] == ("Done", "saved", str(path))
    assert calls[0][3] is not threading.current_thread()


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


def test_raw_recording_can_also_write_an_mp4(tmp_path: Path):
    recorder = VideoRecorder()
    path = recorder.start(
        tmp_path / "rec",
        RecordingFormat.RAW_TIFF_MP4,
        PowerScale(0.0, 1.0),
        fps=10,
    )
    for i in range(3):
        recorder.add(np.full((4, 6), i, np.uint16), np.zeros((4, 6, 3), np.uint8))
    recorder.stop()
    assert path.suffix == ".tif" and path.with_suffix(".mp4").is_file()


def test_recording_averages_the_last_frames(tmp_path: Path):
    recorder = VideoRecorder()
    path = recorder.start(
        tmp_path / "rec",
        RecordingFormat.RAW_TIFF,
        PowerScale(0.0, 1.0),
        fps=10,
        average_frames=2,
    )
    for i in range(3):
        recorder.add(np.full((4, 6), 2 * i, np.uint16), np.zeros((4, 6, 3), np.uint8))
    recorder.stop()
    with tifffile.TiffFile(path) as tif:
        means = [float(page.asarray().mean()) for page in tif.pages]
    assert means == [0.0, 1.0, 3.0]  # each frame: the mean of the last two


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
    deadline = time.monotonic() + 2
    while recorder.is_recording and time.monotonic() < deadline:
        time.sleep(0.01)
    assert not recorder.is_recording
    recorder.stop()
    assert recorder.completed  # it ended by itself, not by the user


def test_recording_stopped_early_is_not_completed(tmp_path: Path):
    recorder = VideoRecorder()
    recorder.start(
        tmp_path / "rec", RecordingFormat.COLOR_AVI, PowerScale(0, 1), 30, 60
    )
    recorder.add(RAW, np.zeros((16, 16, 3), np.uint8))
    recorder.stop()
    assert not recorder.completed
    assert (tmp_path / "rec.avi").is_file()


def test_background_save_failure_preserves_previous_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    from cameras import Camera
    from src import config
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
    from cameras import Camera
    from src import config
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
    assert reconnected.max_power_allowed_percent == 83  # remembered per unit
    assert reconnected.run_self_correction_every_s == 45
    assert second.max_power_allowed_percent == 99
    np.testing.assert_array_equal(load_background(first), frame)
    assert load_dead_pixels(first) == ((1, 2),)
    assert load_background(second) is None
    assert load_dead_pixels(second) == ()
    assert background_path(first).parent != background_path(second).parent


def test_camera_limits_can_override_the_backend_power_warning_default(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    from cameras import Camera
    from src import config
    from src.core.saving import camera_data_path, load_camera_limits

    class CameraWithWarningsDisabled(Camera):
        power_warning_enabled = False

    monkeypatch.setattr(config, "CAMERA_DATA_DIR", tmp_path)
    camera = CameraWithWarningsDisabled()
    load_camera_limits(camera)
    assert not camera.power_warning_enabled

    path = camera_data_path(camera) / "limits.json"
    path.parent.mkdir(parents=True)
    path.write_text('{"power_warning_enabled": true}', encoding="utf-8")
    load_camera_limits(camera)
    assert camera.power_warning_enabled


def test_power_warning_level_and_messages_are_remembered_per_camera(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    from cameras import Camera
    from src import config
    from src.core.saving import load_camera_limits, save_camera_limits

    monkeypatch.setattr(config, "CAMERA_DATA_DIR", tmp_path)
    camera = Camera()
    camera.max_power_allowed_percent = 80.0
    camera.power_messages_enabled = False
    save_camera_limits(camera)
    again = Camera()
    load_camera_limits(again)
    assert again.max_power_allowed_percent == 80.0
    assert not again.power_messages_enabled


def test_stop_without_waiting_returns_while_the_queue_is_full(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    import threading

    from src import config

    release = threading.Event()

    class SlowWriter:
        def __init__(self, _path: Path, *, bigtiff: bool):
            assert bigtiff
            _path.write_bytes(b"test")

        def write(self, *_args: object, **_kwargs: object) -> None:
            release.wait(5)

        def close(self) -> None:
            pass

    monkeypatch.setattr(config, "RECORDING_QUEUE_FRAMES", 300)
    monkeypatch.setattr(config, "RECORDING_QUEUE_BYTES", RAW.nbytes * 2)
    monkeypatch.setattr(tifffile, "TiffWriter", SlowWriter)
    recorder = VideoRecorder()
    recorder.start(tmp_path / "rec", RecordingFormat.RAW_TIFF, PowerScale(0, 1), 30)
    for _ in range(5):  # the writer holds one frame, the queue fills up
        recorder.add(RAW, RGB)
        time.sleep(0.02)
    assert recorder.frames_dropped > 0
    assert "Buffer 100%" in recorder.health()
    with monkeypatch.context() as patch:

        def unexpected_copy(*args: object, **kwargs: object) -> None:
            pytest.fail("copied dropped frame")

        patch.setattr(np, "array", unexpected_copy)
        recorder.add(RAW, RGB)
    started = time.perf_counter()
    recorder.stop(wait=False)
    assert time.perf_counter() - started < 0.5
    assert recorder.is_finishing
    release.set()
    recorder.stop()  # waits for the writer
    assert not recorder.is_finishing
    assert recorder.frames_written + recorder.frames_dropped == 6


def test_mp4_encoder_failure_is_reported(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    from src.core import saving

    class ClosedWriter:
        def __init__(self, *_args: object):
            pass

        def isOpened(self) -> bool:
            return False

        def write(self, _frame: np.ndarray) -> None:
            raise AssertionError("must not write to an unopened encoder")

        def release(self) -> None:
            pass

        @staticmethod
        def fourcc(*_chars: str) -> int:
            return 0

    class FakeCv2:
        VideoWriter = ClosedWriter
        COLOR_RGB2BGR = 0

        @staticmethod
        def cvtColor(frame: np.ndarray, _code: int) -> np.ndarray:
            return frame

    monkeypatch.setattr(saving, "cv2", FakeCv2)
    finished: list[Path] = []
    recorder = VideoRecorder(on_finished=finished.append)
    path = recorder.start(
        tmp_path / "rec", RecordingFormat.COLOR_MP4, PowerScale(0, 1), 30
    )
    recorder.add(RAW, np.zeros((16, 16, 3), np.uint8))
    recorder.stop()
    assert finished == [path]
    assert recorder.frames_written == 0
    assert recorder.error is not None and "encoder" in recorder.error


def test_background_keeps_capture_conditions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    from cameras import Camera
    from src import config
    from src.core.saving import (
        load_background,
        read_background,
        save_background,
        save_background_image,
    )

    monkeypatch.setattr(config, "CAMERA_DATA_DIR", tmp_path)
    camera = Camera()
    frames = [np.full((3, 4), value, np.uint16) for value in (10, 11, 15)]
    expected = np.mean(np.stack(frames).astype(np.float64), axis=0).astype(np.float32)
    np.testing.assert_array_equal(save_background(frames, camera), expected)
    np.testing.assert_array_equal(load_background(camera), expected)
    old_style = read_background(camera)
    assert old_style is not None and old_style[1] == {}
    conditions = {"exposure": 250.0, "exposure_unit": "us"}
    save_background_image(expected, camera, conditions)
    loaded = read_background(camera)
    assert loaded is not None
    np.testing.assert_array_equal(loaded[0], expected)
    assert loaded[1] == conditions


@pytest.mark.parametrize("fmt", list(SnapshotFormat))
def test_snapshots_save_to_paths_with_special_characters(
    tmp_path: Path, fmt: SnapshotFormat
):
    path = save_snapshot(
        tmp_path / "Müller" / "beam_50µm", fmt, RGB + 7, RAW, MINUS, {}
    )
    assert path.is_file()
    if fmt in (SnapshotFormat.PNG, SnapshotFormat.TIFF_PNG):
        png = np.frombuffer(path.with_suffix(".png").read_bytes(), np.uint8)
        np.testing.assert_array_equal(cv2.imdecode(png, cv2.IMREAD_COLOR), RGB + 7)


def test_failed_png_has_no_sidecar(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    from unittest.mock import Mock

    monkeypatch.setattr(
        "src.core.saving.cv2.imencode", Mock(return_value=(False, None))
    )
    with pytest.raises(OSError, match="PNG"):
        save_snapshot(tmp_path / "failed", SnapshotFormat.PNG, RGB, RAW, MINUS, {})
    assert not (tmp_path / "failed.png.json").exists()


@pytest.mark.parametrize("fmt", list(SnapshotFormat))
def test_failed_snapshot_keeps_the_replaced_files_and_leaves_no_others(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fmt: SnapshotFormat
):
    from unittest.mock import Mock

    for ending in fmt.endings:
        (tmp_path / ("snap" + ending)).write_text("earlier")
    before = {path: path.read_bytes() for path in tmp_path.iterdir()}
    full = Mock(side_effect=OSError("disk full"))
    if SnapshotFormat(fmt) in (SnapshotFormat.TIFF, SnapshotFormat.RAW_TIFF):
        monkeypatch.setattr(tifffile.TiffWriter, "write", full)
    elif fmt is SnapshotFormat.TIFF_PNG:  # after the TIFF was written
        monkeypatch.setattr(Path, "write_bytes", full)
    else:  # after the main file was written
        monkeypatch.setattr(Path, "write_text", full)
    for overwrite in (True, False):
        with pytest.raises(OSError, match="disk full"):
            save_snapshot(tmp_path / "snap", fmt, RGB, RAW, MINUS, {}, overwrite)
        assert {path: path.read_bytes() for path in tmp_path.iterdir()} == before


def test_damaged_tiff_is_a_value_error_with_old_tifffile_versions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    from unittest.mock import Mock

    from src.core.diff_reference import read_diff_tiff

    class OldTiffFileError(Exception):
        """As in the tifffile versions for Python 3.10."""

    monkeypatch.setattr(tifffile, "TiffFileError", OldTiffFileError)
    monkeypatch.setattr(
        tifffile, "TiffFile", Mock(side_effect=OldTiffFileError("not a TIFF"))
    )
    with pytest.raises(ValueError, match="not a TIFF"):
        read_diff_tiff(tmp_path / "damaged.tif")


@pytest.mark.parametrize("frame", [RAW.T, RAW.astype(np.float32)])
def test_recording_drains_only_compatible_frames(tmp_path: Path, frame: np.ndarray):
    recorder = VideoRecorder()
    path = recorder.start(
        tmp_path / "rec", RecordingFormat.RAW_TIFF, PowerScale(0, 65535), 30
    )
    recorder.add(RAW, RGB)
    recorder.add(frame, RGB)
    assert not recorder.is_recording
    recorder.stop()
    assert recorder.frames_written == 1
    np.testing.assert_array_equal(tifffile.imread(path), RAW)


@pytest.mark.parametrize(
    "fmt", [SnapshotFormat.PNG, SnapshotFormat.CSV, SnapshotFormat.NUMPY]
)
def test_orphaned_metadata_protects_the_whole_snapshot(
    tmp_path: Path, fmt: SnapshotFormat
):
    old = tmp_path / ("beam.v1" + fmt.ending + ".json")
    old.write_text("original")
    path = save_snapshot(tmp_path / "beam.v1", fmt, RGB, RAW, None, {})
    assert path.name == "beam.v1_0" + fmt.ending
    assert old.read_text() == "original"
    assert path.with_name(path.name + ".json").is_file()


def test_fractional_recording_rate_round_trips(tmp_path: Path):
    from cameras.file_source import FileCamera

    recorder = VideoRecorder()
    path = recorder.start(
        tmp_path / "slow",
        RecordingFormat.RAW_TIFF,
        PowerScale(0, 65535),
        30,
        every_nth=120,
    )
    for _ in range(241):
        recorder.add(RAW, None)
    recorder.stop()
    camera = FileCamera(path)
    camera.open()
    try:
        assert camera.fps == 0.25
        assert camera.count == 3
    finally:
        camera.close()


@pytest.mark.parametrize("failure", ["tiff", "mp4", "release"])
def test_paired_recording_finishes_both_outputs_before_callback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failure: str
):
    from unittest.mock import Mock

    events: list[str] = []
    video = Mock()
    video.isOpened.return_value = failure != "mp4"

    def release():
        events.append("released")
        if failure == "release":
            raise OSError("failed to release MP4")

    video.release.side_effect = release
    monkeypatch.setattr(
        "src.core.saving.cv2.VideoWriter",
        Mock(return_value=video, fourcc=Mock(return_value=0)),
    )
    if failure == "tiff":
        monkeypatch.setattr(
            tifffile.TiffWriter, "write", Mock(side_effect=OSError("TIFF full"))
        )
    recorder = VideoRecorder(lambda _path: events.append("finished"))
    recorder.start(
        tmp_path / "pair", RecordingFormat.RAW_TIFF_MP4, PowerScale(0, 65535), 30
    )
    recorder.add(RAW, RGB)
    deadline = time.monotonic() + 3
    while (
        failure != "release" and recorder.is_recording and time.monotonic() < deadline
    ):
        time.sleep(0.01)
    if failure != "release":
        assert not recorder.is_recording
    recorder.stop()
    assert recorder.error
    assert events == ["released", "finished"]
    assert not recorder.is_finishing


def test_recording_budget_includes_both_histories_and_releases_memory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    from src import config

    monkeypatch.setattr(config, "RECORDING_AVERAGE_BYTES", RAW.size * 10)
    recorder = VideoRecorder()
    path = recorder.start(
        tmp_path / "raw",
        RecordingFormat.RAW_TIFF,
        PowerScale(0, 65535),
        30,
        average_frames=3,
        every_nth=2,
    )
    for value in (0, 15, 30):
        recorder.add(np.full_like(RAW, value), None)
    recorder.stop()
    assert not recorder.error
    assert recorder._raw_average.buffered_frames == 0
    with tifffile.TiffFile(path) as tif:
        np.testing.assert_array_equal(tif.pages[1].asarray(), 15)
    recorder.start(
        tmp_path / "both",
        RecordingFormat.RAW_TIFF_MP4,
        PowerScale(0, 65535),
        30,
        average_frames=3,
    )
    recorder.add(RAW, RGB)
    recorder.stop()
    assert recorder.error and "MiB" in recorder.error
    assert recorder.frames_written == 0


def test_paired_recording_keeps_the_same_decimated_averages(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    from unittest.mock import Mock

    video = Mock()

    def create(path: str, *_args: object):
        Path(path).write_bytes(b"test")
        return video

    monkeypatch.setattr("src.core.saving._verify_video", Mock())
    monkeypatch.setattr(
        "src.core.saving.cv2.VideoWriter",
        Mock(side_effect=create, fourcc=Mock(return_value=0)),
    )
    recorder = VideoRecorder()
    path = recorder.start(
        tmp_path / "pair",
        RecordingFormat.RAW_TIFF_MP4,
        PowerScale(0, 255),
        30,
        every_nth=2,
        average_frames=2,
    )
    for value in (10, 20, 40, 60, 100):
        recorder.add(np.full_like(RAW, value), np.full_like(RGB, value))
    recorder.stop()
    assert recorder.error is None
    assert recorder.frames_written == 3
    assert [call.args[0][0, 0, 0] for call in video.write.call_args_list] == [
        10,
        30,
        80,
    ]
    with tifffile.TiffFile(path) as tif:
        assert [page.asarray()[0, 0] for page in tif.pages] == [10, 30, 80]


@pytest.mark.parametrize(
    "fmt", [SnapshotFormat.TIFF, SnapshotFormat.TIFF_PNG, SnapshotFormat.RAW_TIFF]
)
@pytest.mark.parametrize("background", [False, True])
@pytest.mark.parametrize("legacy", [False, True])
def test_snapshot_planes_round_trip(
    tmp_path: Path, fmt: SnapshotFormat, background: bool, legacy: bool
):
    from cameras.file_source import FileCamera
    from src.core.diff_reference import read_diff_tiff

    info: dict[str, object] = {"power_zero_level": 0, "power_full_scale": 65535}
    path = save_snapshot(
        tmp_path / "test", fmt, RGB, RAW, MINUS if background else None, info
    )
    if legacy:
        tifffile.tiffcomment(path, json.dumps({"camaconda_snapshot": info}))
    camera = FileCamera(path)
    camera.open()
    try:
        diff = read_diff_tiff(path).frame
        np.testing.assert_array_equal(camera.read(), RAW)
        np.testing.assert_array_equal(diff.raw, RAW)
        for plane in (camera.corrected, diff.corrected):
            if background:
                np.testing.assert_array_equal(plane, MINUS)
            else:
                assert plane is None
    finally:
        camera.close()


def test_paired_recording_round_trip_odd_size_and_fractional_fps(tmp_path: Path):
    import csv

    import cv2
    from cameras.file_source import FileCamera

    recorder = VideoRecorder()
    path = recorder.start(
        tmp_path / "demo", RecordingFormat.RAW_TIFF_MP4, PowerScale(0, 65535), 109.677
    )
    for i in range(3):
        recorder.add(
            np.full((63, 65), i, np.uint16),
            np.full((63, 65, 3), 60 * i, np.uint8),
            captured_at=recorder._start_time + i / 109.677,
        )
    recorder.stop()
    assert recorder.error is None
    with tifffile.TiffFile(path) as tif:
        assert tif.is_bigtiff and len(tif.pages) == 3
    camera = FileCamera(path)
    camera.open()
    try:
        assert camera.fps == pytest.approx(109.677)
        camera.seek(2)
        np.testing.assert_array_equal(camera.read(), np.full((63, 65), 2))
    finally:
        camera.close()
    with (tmp_path / "demo.tif.frames.csv").open() as stream:
        rows = list(csv.DictReader(stream))
    assert len(rows) == 3 and float(rows[-1]["elapsed_s"]) == pytest.approx(2 / 109.677)
    capture = cv2.VideoCapture(str(path.with_suffix(".mp4")))
    try:
        assert capture.isOpened() and capture.getBackendName()
        rate = capture.get(cv2.CAP_PROP_FPS)
        assert 3 / rate == pytest.approx(3 / 109.677, rel=0.001)
        for i in range(3):
            ok, frame = capture.read()
            assert ok and frame.shape[:2] == (64, 66)
            assert frame[20, 20].mean() == pytest.approx(60 * i, abs=8)
        assert not capture.read()[0]
    finally:
        capture.release()


@pytest.mark.parametrize("existing", [True, False])
def test_failed_paired_replacement_preserves_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, existing: bool
):
    from unittest.mock import Mock

    recorder = VideoRecorder()
    base = tmp_path / "pair"
    if existing:
        recorder.start(base, RecordingFormat.RAW_TIFF_MP4, PowerScale(0, 65535), 30)
        recorder.add(np.ones((32, 32), np.uint16), np.ones((32, 32, 3), np.uint8))
        recorder.stop()
        assert recorder.error is None
    before = {p.name: p.read_bytes() for p in tmp_path.iterdir()}
    writer = Mock()
    writer.isOpened.return_value = False
    monkeypatch.setattr(
        "src.core.saving.cv2.VideoWriter",
        Mock(return_value=writer, fourcc=Mock(return_value=0)),
    )
    recorder.start(
        base, RecordingFormat.RAW_TIFF_MP4, PowerScale(0, 65535), 30, overwrite=True
    )
    recorder.add(RAW, RGB)
    recorder.stop()
    assert recorder.error and "encoder" in recorder.error
    assert {p.name: p.read_bytes() for p in tmp_path.iterdir()} == before


@pytest.mark.parametrize(
    ("fmt", "other"),
    [
        (RecordingFormat.COLOR_MP4, RecordingFormat.COLOR_AVI),
        (RecordingFormat.COLOR_AVI, RecordingFormat.COLOR_MP4),
        (RecordingFormat.RAW_TIFF_MP4, RecordingFormat.COLOR_AVI),
        (RecordingFormat.RAW_TIFF_MP4, RecordingFormat.RAW_TIFF),
    ],
)
@pytest.mark.parametrize("silent", [False, True])
def test_after_an_encoder_failure_the_suggested_format_records(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    fmt: RecordingFormat,
    other: RecordingFormat,
    silent: bool,
):
    """``silent``: the encoder opens, but writes nothing."""
    import cv2

    broken = "MJPG" if fmt is RecordingFormat.COLOR_AVI else "mp4v"
    make_writer = cv2.VideoWriter

    class Writer:
        fourcc = make_writer.fourcc

        def __new__(cls, path: str, code: int, fps: float, size: tuple[int, int]):
            if code != make_writer.fourcc(*broken):
                return make_writer(path, code, fps, size)
            return super().__new__(cls)

        def isOpened(self) -> bool:
            return silent

        def write(self, _frame: np.ndarray) -> None:
            pass

        def release(self) -> None:
            pass

    monkeypatch.setattr("src.core.saving.cv2.VideoWriter", Writer)
    recorder = VideoRecorder()
    existing = tmp_path / f"rec{fmt.ending}"
    existing.write_bytes(b"an earlier recording")

    def record(chosen: RecordingFormat) -> None:
        recorder.start(
            tmp_path / "rec", chosen, PowerScale(0, 65535), 30, overwrite=True
        )
        for _ in range(3):
            recorder.add(np.ones((32, 32), np.uint16), np.ones((32, 32, 3), np.uint8))
        recorder.stop()

    record(fmt)
    assert recorder.error is not None and other.label in recorder.error
    assert existing.read_bytes() == b"an earlier recording"
    if fmt.raw and silent:  # only the video is bad
        kept = tmp_path / "rec_0.tif"
        assert recorder.kept == recorder.path == kept and kept.name in recorder.error
        assert len(tifffile.imread(kept)) == 3
        timing = tmp_path / "rec_0.tif.frames.csv"
        assert set(tmp_path.iterdir()) == {existing, kept, timing}
    else:
        assert recorder.kept is None and list(tmp_path.iterdir()) == [existing]
    record(other)
    assert recorder.error is None and recorder.frames_written == 3
    assert (tmp_path / f"rec{other.ending}").stat().st_size > 100


@pytest.mark.parametrize(
    "fmt", [RecordingFormat.RAW_TIFF, RecordingFormat.RAW_TIFF_MP4]
)
def test_a_full_disk_keeps_the_raw_frames_written_so_far(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fmt: RecordingFormat
):
    import csv

    write = tifffile.FileHandle.write
    room = 60_000

    def write_until_full(handle: tifffile.FileHandle, data: bytes) -> int:
        nonlocal room
        part = memoryview(data).cast("B")
        if len(part) <= room:
            room -= len(part)
            return write(handle, part)
        write(handle, part[:room])
        room = 0
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(tifffile.FileHandle, "write", write_until_full)
    existing = tmp_path / "rec.tif"
    existing.write_bytes(b"an earlier recording")
    finished: list[Path] = []
    recorder = VideoRecorder(finished.append)
    recorder.start(tmp_path / "rec", fmt, PowerScale(0, 65535), 30, overwrite=True)
    noise = np.random.default_rng(0).integers(0, 4096, (30, 64, 64), np.uint16)
    for frame in noise:
        recorder.add(frame, np.zeros((64, 64, 3), np.uint8))
    recorder.stop()
    count = recorder.frames_written
    kept = tmp_path / "rec_incomplete.tif"
    timing = tmp_path / "rec_incomplete.tif.frames.csv"
    assert 0 < count < 30 and finished == [kept] and recorder.kept == kept
    assert "No space left" in (recorder.error or "")
    assert f"up to frame {count} is kept: {kept.name}" in (recorder.error or "")
    with tifffile.TiffFile(kept) as tif:  # without the half-written page
        assert len(tif.pages) == count
        np.testing.assert_array_equal(tif.asarray(), noise[:count])
    with timing.open(encoding="utf-8") as stream:
        assert len(list(csv.DictReader(stream))) == count
    assert set(tmp_path.iterdir()) == {existing, kept, timing}
    assert existing.read_bytes() == b"an earlier recording"


def test_a_recording_that_cannot_replace_a_file_is_kept(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    original_replace = Path.replace

    def replace(source: Path, target: Path) -> Path:
        if target.name == "rec.tif.frames.csv":  # open in Excel
            raise PermissionError("locked")
        return original_replace(source, target)

    monkeypatch.setattr(Path, "replace", replace)
    existing = tmp_path / "rec.tif"
    existing.write_bytes(b"an earlier recording")
    recorder = VideoRecorder()
    recorder.start(
        tmp_path / "rec",
        RecordingFormat.RAW_TIFF,
        PowerScale(0, 65535),
        30,
        overwrite=True,
    )
    recorder.add(RAW, None)
    recorder.stop()
    assert "is complete: rec_0.tif" in (recorder.error or "")
    np.testing.assert_array_equal(tifffile.imread(tmp_path / "rec_0.tif"), RAW)
    assert existing.read_bytes() == b"an earlier recording"


def test_a_recording_ends_normally_before_the_disk_is_full(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    from types import SimpleNamespace

    from src import config

    usage = SimpleNamespace(free=config.RECORDING_RESERVE_BYTES - 1)
    monkeypatch.setattr("src.core.saving.shutil.disk_usage", returns(usage))
    recorder = VideoRecorder()
    path = recorder.start(
        tmp_path / "rec", RecordingFormat.RAW_TIFF, PowerScale(0, 65535), 30
    )
    recorder.add(RAW, None)
    deadline = time.monotonic() + 3
    while recorder.is_recording and time.monotonic() < deadline:
        time.sleep(0.01)
    assert not recorder.is_recording
    recorder.stop()
    assert recorder.error is None and not recorder.completed
    np.testing.assert_array_equal(tifffile.imread(path), RAW)
    assert "of disk space left" in capsys.readouterr().out


def test_failure_installing_a_companion_rolls_back_both_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    from src.outputs import staged_outputs

    first, second = tmp_path / "a.csv", tmp_path / "b.csv"
    for path in (first, second):
        path.write_bytes(b"old")
    original_replace = Path.replace

    def replace(source: Path, target: Path):
        if source.name.endswith(".b.csv") and target == second:
            raise OSError("locked")
        return original_replace(source, target)

    monkeypatch.setattr(Path, "replace", replace)
    with (
        pytest.raises(OSError, match="locked"),
        staged_outputs(first, second) as drafts,
    ):
        for draft in drafts:
            draft.write_bytes(b"new")
    assert set(tmp_path.iterdir()) == {first, second}
    assert first.read_bytes() == second.read_bytes() == b"old"


@pytest.mark.parametrize("collision", [".tif", ".tif.frames.csv", ".mp4"])
def test_recording_respects_a_new_file_created_during_capture(
    tmp_path: Path, collision: str, monkeypatch: pytest.MonkeyPatch
):
    finished: list[Path] = []
    recorder = VideoRecorder(on_finished=finished.append)
    paired = collision == ".mp4"
    fmt = RecordingFormat.RAW_TIFF_MP4 if paired else RecordingFormat.RAW_TIFF
    raw = np.full((32, 32), 30000, dtype=np.uint16)
    rgb = np.zeros((32, 32, 3), np.uint8) if paired else None
    path = recorder.start(tmp_path / "rec", fmt, PowerScale(0, 65535), 30)
    recorder.add(raw, rgb)
    other = tmp_path / ("rec" + collision)
    other.write_bytes(b"another capture")
    occupied = tmp_path / "rec_0.tif.frames.csv"
    exists = Path.exists

    def race_on_first_numbered_name(candidate: Path) -> bool:
        # A second writer takes the timing file just after the free-name check.
        taken = exists(candidate)
        if candidate == occupied and not taken:
            occupied.write_bytes(b"other timing")
        return taken

    monkeypatch.setattr(Path, "exists", race_on_first_numbered_name)
    recorder.stop()

    assert path == tmp_path / "rec.tif"
    assert other.read_bytes() == b"another capture"
    assert occupied.read_bytes() == b"other timing"
    assert recorder.error is None
    saved = tmp_path / "rec_1.tif"
    assert recorder.path == saved and finished == [saved]
    np.testing.assert_array_equal(tifffile.imread(saved), raw)
    timing = tmp_path / "rec_1.tif.frames.csv"
    assert len(timing.read_text(encoding="utf-8").splitlines()) == 2
    expected = {other, occupied, saved, timing}
    if paired:
        import cv2

        video = saved.with_suffix(".mp4")
        reader = cv2.VideoCapture(str(video))
        try:
            assert reader.read()[0]
        finally:
            reader.release()
        expected.add(video)
    assert set(tmp_path.iterdir()) == expected
