"""Recordings that a crash of Camaconda has left behind."""

import csv
import json
import logging
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
import pytest
import tifffile
from src import config
from src.core.recording_recovery import crashed_recordings, recover_recordings
from src.core.saving import RecordingFormat, VideoRecorder

from tests.helpers import run_events_for, saved_in


def _crash_while_recording(folder: Path, fmt: RecordingFormat, frames: int) -> None:
    """Record in another process that ends without any cleanup."""
    script = f"""
import os, sys, time
from pathlib import Path
sys.path.insert(0, {str(config.CODE_DIR)!r})
import numpy as np
from src import config
from src.analysis.processing import PowerScale
from src.core.saving import RecordingFormat, VideoRecorder
folder = Path({str(folder)!r})
config.DATA_DIR = Path({str(config.DATA_DIR)!r})
recorder = VideoRecorder()
recorder.start(folder / "beam", RecordingFormat[{fmt.name!r}], PowerScale(0, 65535), 30)
rng = np.random.default_rng(0)
for number in range({frames}):
    raw = rng.integers(0, 60000, (64, 80), np.uint16)
    raw[0, 0] = number
    recorder.add(raw, np.zeros((64, 80, 3), np.uint8))
while recorder.frames_written < {frames}:
    time.sleep(0.01)
os._exit(1)
"""
    done = subprocess.run([sys.executable, "-c", script], check=False, timeout=60)
    assert done.returncode == 1


@pytest.mark.parametrize(
    "fmt", [RecordingFormat.RAW_TIFF, RecordingFormat.RAW_TIFF_MP4]
)
def test_raw_frames_survive_a_crash(tmp_path: Path, fmt: RecordingFormat):
    _crash_while_recording(tmp_path, fmt, 20)
    assert all(path.name.startswith(".") for path in tmp_path.iterdir())
    (tmp_path / "beam_incomplete.tif").write_bytes(b"an earlier one")
    [(path, frames, readable)] = recover_recordings()
    assert path == tmp_path / "beam_incomplete_0.tif" and readable
    # the last frame may still have been in memory
    assert frames is not None and 19 <= frames <= 20
    images = tifffile.imread(path)
    assert images.shape == (frames, 64, 80)
    np.testing.assert_array_equal(images[:, 0, 0], np.arange(frames))
    times = path.with_name(path.name + ".frames.csv")
    with times.open(encoding="utf-8", newline="") as file:
        assert len(list(csv.reader(file))) == 21  # with the heading
    earlier = tmp_path / "beam_incomplete.tif"
    assert set(tmp_path.iterdir()) == {earlier, path, times}
    assert not crashed_recordings() and not recover_recordings()


def test_unreadable_video_of_a_crash_is_not_deleted(tmp_path: Path):
    _crash_while_recording(tmp_path, RecordingFormat.COLOR_MP4, 20)
    [(path, frames, readable)] = recover_recordings()
    assert path == tmp_path / "beam_damaged.mp4" and path.stat().st_size
    assert frames is None and not readable


def test_running_recording_is_not_taken_for_a_crashed_one(tmp_path: Path):
    from src.analysis.processing import PowerScale

    recorder = VideoRecorder()
    recorder.start(tmp_path / "beam", RecordingFormat.RAW_TIFF, PowerScale(0, 255), 30)
    recorder.add(np.zeros((8, 8), np.uint8), None)
    deadline = time.monotonic() + 10
    while not crashed_recordings() and time.monotonic() < deadline:
        time.sleep(0.01)
    assert crashed_recordings()
    if sys.platform == "win32":  # others compare the process
        assert not recover_recordings()
    recorder.stop()
    assert recorder.error is None and (tmp_path / "beam.tif").is_file()
    assert not crashed_recordings()


def test_note_waits_for_a_drive_that_is_not_connected(tmp_path: Path):
    folder = config.DATA_DIR / "unfinished-recordings"
    folder.mkdir()
    missing = tmp_path / "drive"
    note = {
        "pid": 0,
        "drafts": [str(missing / ".x.beam.tif")],
        "base": str(missing / "beam"),
        "endings": [".tif"],
        "raw": True,
    }
    (folder / "a.json").write_text(json.dumps(note), encoding="utf-8")
    (folder / "b.json").write_text('{"pid": 1', encoding="utf-8")  # half-written
    assert not recover_recordings()
    assert len(crashed_recordings()) == 1
    missing.mkdir()  # connected, but the drafts are gone
    assert not recover_recordings() and not crashed_recordings()


@pytest.mark.usefixtures("qapp")
def test_window_tells_about_a_recovered_recording(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
):
    from src.gui.main_window import MainWindow

    _crash_while_recording(tmp_path, RecordingFormat.RAW_TIFF, 5)
    with caplog.at_level(logging.WARNING):
        window = MainWindow(open_profile=saved_in(tmp_path / "state"))
        for _ in range(100):
            if (tmp_path / "beam_incomplete.tif").exists():
                break
            run_events_for(0.05)
        run_events_for(0.2)
        window.close()
    assert "ended during a recording" in caplog.text
