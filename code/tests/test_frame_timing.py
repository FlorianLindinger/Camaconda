"""Estimate of camera frames that never arrived (``src/core/frame_timing.py``)."""

import pytest
from src.core.frame_timing import FrameTiming

STEADY = [1.0] * 20


@pytest.mark.parametrize(
    ("intervals", "missing"),
    [
        ([*STEADY, 4, 1, 1, 1, 1], 3),
        ([*STEADY, 2, 1, 1, 1, 2, 1, 1, 1], 2),
        ([*STEADY, 4, 0.1, 0.1, 0.1, 1, 1, 1], 0),  # late, they waited in the queue
        ([*STEADY, 4, 0.1, 1, 1, 1], 2),  # the queue kept one of the three
        ([*STEADY, 1.6, 0.4, 1.4, 0.6, 1, 1, 1], 0),  # uneven, but complete
        ([*STEADY, 1.6, 1, 1, 1], 0),
        ([*STEADY, *[3.0] * 60], 0),  # another rate from here on
        ([*STEADY, *[3.0] * 60, 6, 3, 3, 3], 1),
        ([*STEADY, *[0.2] * 60, 0.4, 0.2, 0.2, 0.2], 1),
    ],
)
def test_missing_frames_are_estimated_from_gaps(intervals: list[float], missing: int):
    timing = FrameTiming()
    now = 0.0
    timing.note_frame(now, 0.0, was_waiting=None)
    for interval in intervals:
        now += interval
        timing.note_frame(now, 0.0, was_waiting=None)
    assert timing.missing_frames == missing

    timing.max_fps = 5
    assert timing.missing_frames is None  # frames are left out on purpose
    timing.max_fps = 0
    timing.forget_missing_frames()
    assert timing.missing_frames == 0


def test_a_new_exposure_time_is_no_gap():
    timing = FrameTiming()
    now = 0.0
    for interval in [*STEADY, None, 5, 5, *STEADY]:
        if interval is None:
            timing.expect_new_rate()
            continue
        now += interval
        timing.note_frame(now, 0.0, was_waiting=None)
    assert timing.missing_frames == 0
