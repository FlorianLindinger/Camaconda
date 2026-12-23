"""Measures the frame rate and tells what limits it."""

import time
from collections import deque
from collections.abc import Iterable
from statistics import median

from src import config


class FrameTiming:
    """Times between the live frames, the waits for them and the frame rate."""

    def __init__(self) -> None:
        self._intervals: deque[float] = deque(maxlen=120)
        # time spent inside camera.read() per frame: shows whether the camera or the
        # processing limits the frame rate
        self._read_waits: deque[float] = deque(maxlen=120)
        # per frame read ahead: it had arrived before the loop asked for it
        self._frames_waiting: deque[bool] = deque(maxlen=120)
        self.last_read: float | None = None  # time.perf_counter()
        self.max_fps = 0  # the user's limit; 0: none
        self.cap_waited = False  # the next frame was held back by it
        self._capped = False  # so was the last one
        self._counter = 0
        self._clock = time.perf_counter()
        self.measured_fps: float | None = None  # over the last full sample
        self._missing = _MissingFrames()

    @property
    def missing_frames(self) -> int | None:
        """About how many camera frames never arrived since the camera connected.

        Estimated from gaps between the frames. None while the user's frame rate limit
        leaves out frames on purpose. A processing that is always slower than the
        camera leaves no gaps: see ``limit``.
        """
        return None if self.max_fps else self._missing.count

    def forget_missing_frames(self) -> None:
        """Count from 0 again, for a new connection."""
        self._missing = _MissingFrames()

    def expect_new_rate(self) -> None:
        """The camera may send at another rate now, e.g. with a new exposure time."""
        self._missing.restart()

    @property
    def intervals(self) -> tuple[float, ...]:
        """The latest times between frames [s]."""
        return tuple(self._intervals)

    @property
    def fps(self) -> float | None:
        """The measured rate; before the first sample is full, from the intervals."""
        if self.measured_fps is None:
            intervals = tuple(self._intervals)
            if intervals and sum(intervals) > 0:
                return len(intervals) / sum(intervals)
        return self.measured_fps

    @property
    def limit(self) -> str:
        """What held back the latest live frames."""
        if self._capped:
            return f"Camera → Max framerate ({self.max_fps:g} FPS)"
        return frame_rate_limit(self._intervals, self._read_waits, self._frames_waiting)

    @property
    def intentional_wait(self) -> float:
        """Seconds the frame rate limit holds back the next frame."""
        return 1 / self.max_fps if self.cap_waited and self.max_fps else 0.0

    def note_frame(
        self, captured_at: float, read_wait: float, *, was_waiting: bool | None
    ) -> float | None:
        """Count a frame; returns the seconds since the last one, if there was one."""
        period = None
        if self.last_read is not None:
            period = captured_at - self.last_read
            self._intervals.append(period)
            self._read_waits.append(read_wait)
            if was_waiting is not None:
                self._frames_waiting.append(was_waiting)
            if not self.max_fps:
                self._missing.add(period)
        self.last_read = captured_at
        self._capped = self.cap_waited
        self.cap_waited = False
        return period

    def forget_last_frame(self) -> None:
        """Also start over: the time since the last frame says nothing."""
        self.reset()
        self.last_read = None

    def reset(self) -> None:
        self._intervals.clear()
        self._read_waits.clear()
        self._frames_waiting.clear()
        self._missing.restart()
        self.measured_fps = None
        self._counter = 0
        self.cap_waited = False
        self._capped = False

    def count_frame(self) -> None:
        self._counter += 1
        frames = config.FPS_AVERAGING_FRAMES
        if self.max_fps:
            # At low limits a 60-frame sample would take a minute.
            frames = min(frames, max(2, self.max_fps))
        if self._counter >= frames:
            now = time.perf_counter()
            intervals = self._counter - (self.measured_fps is None)
            self.measured_fps = intervals / max(now - self._clock, 1e-9)
            self._clock = now
            self._counter = 0
        elif self._counter == 1 and self.measured_fps is None:
            self._clock = time.perf_counter()


def frame_rate_limit(
    intervals: Iterable[float],
    read_waits: Iterable[float],
    frames_waiting: Iterable[bool] = (),
) -> str:
    """Whether the camera or the processing limits the frame rate, with the numbers.

    Parameters
    ----------
    intervals
        Recent times between frames [s].
    read_waits
        Time spent waiting inside the camera's ``read()`` for those frames [s].
    frames_waiting
        Per frame read ahead: whether it had already arrived when the loop asked.

    Notes
    -----
    A frame that already waits when the loop is ready for it means the processing
    is slower than the camera. Cameras without read-ahead fall back to the share of
    each frame period spent waiting inside ``read()``.
    """
    intervals, read_waits = list(intervals), list(read_waits)
    waiting = list(frames_waiting)
    if not intervals or not read_waits:
        return "waiting for frames"
    period = sum(intervals) / len(intervals)
    wait = sum(read_waits) / len(read_waits)
    numbers = (
        f"{1000 * wait:.0f} of {1000 * period:.0f} ms per frame waiting for the camera"
    )
    if len(waiting) >= _MIN_FRAMES_FOR_WAITING_SHARE:
        share = sum(waiting) / len(waiting)
        numbers = f"{share:.0%} of frames were already waiting, {numbers}"
        return f"processing ({numbers})" if share >= 0.5 else f"camera ({numbers})"
    # reading blocks for a good share of each frame only when the camera is slower
    return f"camera ({numbers})" if wait >= 0.3 * period else f"processing ({numbers})"


# --- Private helpers ---

_MIN_FRAMES_FOR_WAITING_SHARE = 10  # read-ahead frames before judging by them
_USUAL_FRAMES = 30  # the usual time between frames is their median
_MIN_USUAL_FRAMES = 10
_STEADY_FRAMES = 3  # in a row at the usual rate: the gap is over
_MAX_GAP_FRAMES = 30  # not steady by then: the camera has a new rate


class _MissingFrames:
    """Counts the frames that fit into gaps between the others.

    Frames can also just arrive late, in quick succession after a gap: a gap is judged
    only once the frames come at the usual rate again.
    """

    def __init__(self) -> None:
        self.count = 0
        self._usual: deque[float] = deque(maxlen=_USUAL_FRAMES)
        self._gap: list[float] = []  # the times between frames since it began

    def restart(self) -> None:
        """Learn the usual rate again; the count stays."""
        self._usual.clear()
        self._gap.clear()

    def add(self, interval: float) -> None:
        usual = median(self._usual) if len(self._usual) >= _MIN_USUAL_FRAMES else None
        if usual is None or (not self._gap and interval <= 1.5 * usual):
            self._usual.append(interval)
            return
        self._gap.append(interval)
        # 0.7 of a frame, not 0.5: a single late frame shifts all after it a little
        missing = int(sum(self._gap) / usual - len(self._gap) + 0.3)
        steady = len(self._gap) > _STEADY_FRAMES and all(
            0.6 * usual <= time <= 1.5 * usual for time in self._gap[-_STEADY_FRAMES:]
        )
        if missing <= 0 or steady:
            self.count += max(0, missing)
            self._gap.clear()
        elif len(self._gap) >= _MAX_GAP_FRAMES:
            recent = self._gap[-_MIN_USUAL_FRAMES:]
            self.restart()
            self._usual.extend(recent)
