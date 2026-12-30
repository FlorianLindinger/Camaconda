"""The performance test: artificial frames through the running app, for each preset."""

from __future__ import annotations  # MainWindow only in annotations: see TYPE_CHECKING

import logging
import os
import threading
import time
from collections import defaultdict
from collections.abc import Callable, Generator, Sequence
from contextlib import suppress
from dataclasses import dataclass, field
from functools import wraps
from typing import TYPE_CHECKING, ParamSpec, TypeVar

import numpy as np
from cameras.file_source import FILE_PREFIX
from cameras.simulated.benchmark import BenchmarkCamera, benchmark_key
from pyapp.DONT_CHANGE.toolkit.report_dialog import ReportDialog
from PySide6.QtCore import QObject, Qt, QTimer, Signal, Slot
from src.core.session import active_session
from src.gui.sidebar.performance import CUSTOM, PRESETS

if TYPE_CHECKING:
    from src.gui.main_window import MainWindow

log = logging.getLogger(__name__)

P = ParamSpec("P")
T = TypeVar("T")

DEFAULT_SIZE = (1920, 1200)
DEFAULT_FPS = 40.0


@dataclass(frozen=True)
class Measurement:
    """What one set of update rates reached."""

    name: str
    processing_fps: float  # with frames available at once
    screen_fps: float  # images drawn at the camera's frame rate
    reply_ms: float  # 95 % of the replies of the window come within this
    worst_reply_ms: float
    cpu_percent: float  # of the whole computer, without the fit's own process
    step_ms: dict[str, float] = field(default_factory=dict)  # per processed frame

    def keeps_up(self, camera_fps: float) -> bool:
        """Whether every camera frame is processed, with some reserve."""
        return self.processing_fps >= _RESERVE * camera_fps

    @property
    def responsive(self) -> bool:
        return self.reply_ms <= _GOOD_REPLY_MS


class PerformanceTest(QObject):
    """Measures the present update rates, then the presets, and restores everything.

    Parameters
    ----------
    window
        The running app. Its other settings and visible tabs stay as they are.
    size, bits, camera_fps
        Of the artificial frames; None: like the connected camera, else 1920 × 1200,
        8 bit and 40 per second.
    """

    line = Signal(str)
    finished = Signal()

    def __init__(
        self,
        window: MainWindow,
        *,
        size: tuple[int, int] | None = None,
        bits: int | None = None,
        camera_fps: float | None = None,
    ) -> None:
        super().__init__(window)
        self.measurements: list[Measurement] = []
        self._window = window
        self._shape, camera_bits, fps = _connected_format(window)
        self.size = size or self._shape
        self.bits = bits or camera_bits
        self.camera_fps = camera_fps or fps
        self._source = window.settings.source
        self._subtract_background = window.settings.subtract_background
        view = window.image_view
        self._view = view.get_saved_state(), view.get_zoom_state()
        self._rates = window.performance._values()
        self._steps = StepTimes()
        self._replies = _ReplyTimes()
        self._phases = self._measure()
        self._key = benchmark_key(*self.size, self.bits)
        self._timer = QTimer(self, singleShot=True)
        self._timer.timeout.connect(self._advance)

    def start(self) -> None:
        self._timer.start(0)

    def stop(self) -> None:
        """End the test now and put everything back."""
        self._timer.stop()
        self._phases.close()

    # --- Phases ---

    @Slot()
    def _advance(self) -> None:
        try:
            wait_s = next(self._phases)
        except StopIteration:
            self.finished.emit()
        except Exception as error:
            log.exception("The performance test failed")
            self.line.emit(f"The test itself failed: {error}")
            self.finished.emit()
        else:
            self._timer.start(round(1000 * wait_s))

    def _measure(self) -> Generator[float]:
        """All phases; yields the seconds until the next one."""
        window = self._window
        try:
            width, height = self.size
            self.line.emit(
                f"Artificial camera: {width} × {height} pixels, {self.bits} bit, "
                f"{self.camera_fps:.0f} frames per second"
            )
            self._replies.start()
            window.camera_manager._apply_camera_selection(self._key)
            camera = yield from self._connected_camera()
            if self.size == self._shape and self._source:
                window.image_view.restore_saved_state(self._view[0])
                window.image_view.restore_zoom_state(self._view[1])
            self._time_steps()
            self.line.emit(f"\n{'Update rates':<30}{'Possible':>10}{'Shown':>8}"
                           f"{'Window reply':>15}{'CPU':>6}")  # fmt: skip
            self.line.emit(f"{'':<30}{'frames/s':>10}{'per s':>8}"
                           f"{'95 % within':>15}{'':>6}")  # fmt: skip
            for name, rates in self._candidates():
                window.performance._set(rates)
                result = yield from self._measure_rates(name, camera)
                self.measurements.append(result)
                self.line.emit(
                    f"{name:<30}{result.processing_fps:>10.0f}{result.screen_fps:>8.0f}"
                    f"{result.reply_ms:>12.0f} ms{result.cpu_percent:>4.0f} %"
                )
            self.line.emit("\n" + conclusion(self.measurements, self.camera_fps))
        finally:
            self._restore()

    def _connected_camera(self) -> Generator[float, None, BenchmarkCamera]:
        """Wait for the first frames and the first fit (it compiles its code)."""
        window = self._window
        deadline = time.monotonic() + _START_S
        while time.monotonic() < deadline:
            yield 0.1
            camera = window.acquisition.camera.camera
            if isinstance(camera, BenchmarkCamera):
                camera.fps = self.camera_fps
                fitted = window.shared.fit_result.get() is not None
                if camera.frames > 10 and (fitted or not window.settings.fit_enabled):
                    return camera
        camera = window.acquisition.camera.camera
        if not isinstance(camera, BenchmarkCamera):
            raise TimeoutError("the artificial camera did not start")
        return camera  # without a fit

    def _candidates(self) -> list[tuple[str, tuple[float, ...]]]:
        """The present rates first, then changes to them, the smallest first."""
        window = self._window
        performance = window.performance
        shown = next(
            (name for name, rates in PRESETS.items() if _same(rates, self._rates)),
            CUSTOM,
        )
        candidates = [(f"Now ({shown})", self._rates)]
        redraw = performance.fields.index(window.metrics_controls.redraw_rate)
        metrics_shown = not window.roi_metrics_plot_widget.visibleRegion().isEmpty()
        if metrics_shown and not 0 < self._rates[redraw] <= _METRICS_REDRAW_FPS:
            rates = list(self._rates)
            rates[redraw] = _METRICS_REDRAW_FPS
            candidates.append((METRICS_REDRAW, tuple(rates)))
        candidates += [item for item in PRESETS.items() if item[0] != shown]
        return candidates

    def _measure_rates(
        self, name: str, camera: BenchmarkCamera
    ) -> Generator[float, None, Measurement]:
        camera.fps = 0  # as fast as the app can process them
        yield 0.5
        self._check_source()
        self._steps.take()
        frames, start = camera.frames, time.perf_counter()
        yield 1.5
        self._check_source()
        processed = max(1, camera.frames - frames)
        processing_fps = processed / (time.perf_counter() - start)
        steps = {
            step: 1000 * seconds / processed
            for step, (_calls, seconds) in self._steps.take().items()
        }
        camera.fps = self.camera_fps
        yield 0.5
        self._steps.take()
        self._replies.take()
        start, cpu = time.perf_counter(), time.process_time()
        yield 2.0
        self._check_source()
        seconds = time.perf_counter() - start
        cpu_share = (time.process_time() - cpu) / seconds / (os.cpu_count() or 1)
        replies = self._replies.take()
        drawn = self._steps.take().get(_DRAWING_STEP, (0, 0.0))[0]
        return Measurement(
            name,
            processing_fps,
            drawn / seconds,
            float(np.percentile(replies, 95)),
            max(replies),
            100 * cpu_share,
            steps,
        )

    def _check_source(self) -> None:
        if self._window.settings.source != self._key:
            raise RuntimeError("the camera was changed")

    def _time_steps(self) -> None:
        loop = self._window.acquisition
        for owner, name, title in (
            (loop, "_live_image", "correction and averaging"),
            (loop, "_hand_over_for_analysis", "preparing the fit and the plots"),
            (loop, "_show", "colors and readings"),
            (loop.contours, "measure", "beam contours"),
            (loop._overlays, "draw", _DRAWING_STEP),
        ):
            self._steps.watch(owner, name, title)

    def _restore(self) -> None:
        window = self._window
        self._steps.stop()
        self._replies.stop()
        window.performance._set(self._rates)
        if window.settings.source == self._key:
            window.state.restore_background_on_connect = self._subtract_background
            window.camera_manager._apply_camera_selection(self._source)
            window.camera_manager.update_connect_button()


class PerformanceTestDialog(ReportDialog):
    """Runs the performance test with the present settings."""

    def __init__(self, window: MainWindow) -> None:
        super().__init__(
            window,
            "Performance Test",
            "Sends artificial camera frames through Camaconda with your present settings "
            "and tabs, then with each performance preset. It shows what limits the frame "
            "rate and suggests a preset. It takes about 20 seconds. The "
            "camera disconnects meanwhile. Your settings come back afterwards. "
            "Leave the main window visible and other programs idle.",
        )
        self._window = window
        self._test: PerformanceTest | None = None

    def start_test(self) -> None:
        problem = self._window.busy_reason()
        if not problem and self._window.settings.source.startswith(FILE_PREFIX):
            problem = "Close the file first."
        if not problem and active_session() is not None:
            problem = "End the session first: its notes list every camera."
        if problem:
            self.add_line(problem)
            return
        self.set_running(True)
        self._test = PerformanceTest(self._window)
        self._test.line.connect(self.add_line)
        self._test.finished.connect(self._finish)
        self._test.start()

    def stop_test(self) -> None:
        if self._test is not None:
            self._test.stop()
            self.add_line("Cancelled")
            self._finish()

    def wait_until_stopped(self) -> None:
        self.stop_test()

    def _finish(self) -> None:
        if self._test is not None:
            self._test.deleteLater()
        self._test = None
        self.set_running(False)


class StepTimes:
    """Times methods of running objects, each without the watched ones it calls."""

    def __init__(self) -> None:
        self._watched: list[tuple[object, str]] = []
        self._totals: defaultdict[str, tuple[int, float]] = defaultdict(
            lambda: (0, 0.0)
        )
        self._lock = threading.Lock()
        self._inner = threading.local()  # seconds in watched calls inside this one

    def watch(self, owner: object, name: str, title: str) -> None:
        setattr(owner, name, self._timed(getattr(owner, name), title))
        self._watched.append((owner, name))

    def stop(self) -> None:
        for owner, name in self._watched:
            with suppress(AttributeError):
                delattr(owner, name)  # shows the method of the class again
        self._watched.clear()

    def take(self) -> dict[str, tuple[int, float]]:
        """Calls and seconds per title since the last time."""
        with self._lock:
            totals = dict(self._totals)
            self._totals.clear()
        return totals

    def _timed(self, function: Callable[P, T], title: str) -> Callable[P, T]:
        inner = self._inner

        @wraps(function)
        def timed(*args: P.args, **kwargs: P.kwargs) -> T:
            outside = getattr(inner, "seconds", 0.0)
            inner.seconds = 0.0
            start = time.perf_counter()
            try:
                return function(*args, **kwargs)
            finally:
                seconds = time.perf_counter() - start
                with self._lock:
                    calls, total = self._totals[title]
                    own = seconds - inner.seconds
                    self._totals[title] = (calls + 1, total + own)
                inner.seconds = outside + seconds

        return timed


def conclusion(measurements: Sequence[Measurement], camera_fps: float) -> str:
    """What limits the present settings (the first measurement) and what helps."""
    now, *others = measurements
    if now.keeps_up(camera_fps) and now.responsive:
        return (
            f"Result: no change needed. Camaconda could process {now.processing_fps:.0f} "
            f"frames per second. The camera limits the rate to {camera_fps:.0f}."
        )
    lines = []
    if not now.keeps_up(camera_fps):
        lines.append(
            f"Bottleneck: processing the camera frames. {now.processing_fps:.0f} per second "
            f"are possible, the camera sends {camera_fps:.0f}."
        )
        if now.step_ms:
            step, step_ms = max(now.step_ms.items(), key=lambda item: item[1])
            lines.append(f"The slowest part: {step}, {step_ms:.1f} ms per frame.")
    if not now.responsive:
        lines.append(
            f"Bottleneck: drawing the window. It replies within {now.reply_ms:.0f} ms "
            f"(95 %), at worst {now.worst_reply_ms:.0f} ms. Close plots you don't need."
        )
    good = [m for m in others if m.keeps_up(camera_fps) and m.responsive]
    if good:
        lines.append(f"Suggestion: {good[0].name}.")
    else:
        # the lower of both shares of the goal counts
        best = max(
            measurements,
            key=lambda m: (
                min(1.0, m.processing_fps / (_RESERVE * camera_fps))
                * min(1.0, _GOOD_REPLY_MS / max(m.reply_ms, 1.0))
            ),
        )
        if best is now:
            lines.append("No preset is better.")
        else:
            lines.append(f"Suggestion: {best.name}. It helps, but is not enough alone.")
        lines.append("A smaller camera image or a lower frame rate helps more.")
    return "\n".join(lines)


# --- Private helpers ---

METRICS_REDRAW = "Metrics redraw at 10 per s"
_METRICS_REDRAW_FPS = 10.0
_RESERVE = 1.2  # processing this much faster than the camera leaves time for captures
_GOOD_REPLY_MS = 100.0  # slower replies feel sluggish
_START_S = 30.0
_DRAWING_STEP = "fit ellipse and marks"


class _ReplyTimes(QObject):
    """Measures how long the window takes to handle an event, about 50 times per second."""

    _asked = Signal()

    def __init__(self) -> None:
        super().__init__()
        self._replied = threading.Event()
        self._stopped = threading.Event()
        self._times: list[float] = []
        self._asked.connect(self._reply, Qt.ConnectionType.QueuedConnection)
        self._thread = threading.Thread(
            target=self._ask, name="reply-times", daemon=True
        )

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stopped.set()
        self._replied.set()
        if self._thread.is_alive():
            self._thread.join(timeout=1)

    def take(self) -> list[float]:
        """The replies since the last time, in ms; at least one value."""
        times = self._times
        self._times = list[float]()
        return times or [0.0]

    @Slot()
    def _reply(self) -> None:
        self._replied.set()

    def _ask(self) -> None:
        while not self._stopped.wait(0.02):
            self._replied.clear()
            start = time.perf_counter()
            self._asked.emit()
            self._replied.wait()
            self._times.append(1000 * (time.perf_counter() - start))


def _same(first: Sequence[float], second: Sequence[float]) -> bool:
    return all(abs(a - b) < 0.06 for a, b in zip(first, second, strict=True))


def _connected_format(window: MainWindow) -> tuple[tuple[int, int], int, float]:
    """Image size, bit depth and frame rate of the live camera, or the defaults."""
    frame, camera = window.acquisition.frame_info, window.state.camera
    if frame is None or camera is None or not window.settings.source:
        return DEFAULT_SIZE, 8, DEFAULT_FPS
    height, width = frame.shape[:2]
    bits = 8 if frame.dtype == np.uint8 else 16
    if frame.dtype == np.uint16 and 255 < camera.full_scale < 65535:
        bits = int(camera.full_scale).bit_length()
    return (width, height), bits, window.acquisition.fps or DEFAULT_FPS
