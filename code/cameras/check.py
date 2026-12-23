"""Test a camera: connection, frames and controls, with a report for a bug report.

Run it from the ``code`` folder: ``python -m cameras.check --list``, then
``python -m cameras.check --camera KEY``, or ``--choose`` to pick it by number. Close
other programs that use the camera. ``Test a camera.cmd`` here does this on a
double-click. Camaconda runs the same test under Advanced → Debug → Test camera.
"""

import argparse
import importlib
import io
import logging
import math
import platform
import sys
import threading
import time
import traceback
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from statistics import fmean, median, pstdev

import cv2
import numpy as np
import pyapp_api

from cameras import (
    Camera,
    Source,
    create_camera,
    list_network_sources,
    list_sources,
    register_camera,
)
from cameras.simulated import SIMULATED_KEY

OK, WARNING, FAILED, SKIPPED = "ok", "warning", "FAILED", "skipped"

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Finding:
    """One line of the report."""

    status: str  # OK, WARNING, FAILED or SKIPPED
    title: str
    text: str

    def __str__(self) -> str:
        return f"[{self.status}] {self.title}: {self.text}"


class Cancelled(Exception):
    """The test was cancelled."""


class CameraTest:
    """Runs all steps with one camera. Use it from a single thread, except ``cancel``.

    Parameters
    ----------
    key
        Source key, as listed by ``list_sources``.
    report
        Gets each finding as soon as it is known.
    ask
        Shows an instruction and returns True once the user followed it, False to
        skip the step. None: no steps that need a person.
    stream_s
        Seconds of frames for the frame rate and missing frames.

    Notes
    -----
    The camera must not be open elsewhere. Exposure and gain are changed and set back.
    Serial numbers and device paths are left out of the report.
    """

    def __init__(
        self,
        key: str,
        *,
        report: Callable[[Finding], object],
        ask: Callable[[str], bool] | None = None,
        stream_s: float = 3.0,
    ) -> None:
        self.key = key
        self.findings: list[Finding] = []
        self._report = report
        self._ask = ask
        self._stream_s = stream_s
        self._cancelled = threading.Event()
        self._camera: Camera | None = None
        self._serial = ""  # kept out of the report
        self._interval = 0.1  # seconds between frames, measured later
        self._bright: np.ndarray | None = None  # pixels that show the brightness

    def cancel(self) -> None:
        """End the test soon, from any thread; ``run`` then raises ``Cancelled``."""
        self._cancelled.set()

    @property
    def cancelled(self) -> bool:
        return self._cancelled.is_set()

    def run(self) -> list[Finding]:
        """All findings. The camera is closed afterwards."""
        try:
            with self._step("Search"):
                self._search()
            with self._step("Connection"):
                self._connect("Connection")
            if self._camera is None:
                return self.findings
            with self._step("Frames"):
                self._stream(self._camera)
            for name in ("exposure", "gain"):
                with self._step(name.capitalize()):
                    self._control(self._camera, name)
            with self._step("Reopening"):
                self._reopen()
            if self._ask is not None and self._camera is not None:
                with self._step("Dark image"):
                    self._dark(self._camera, self._ask)
                with self._step("Saturation"):
                    self._saturation(self._camera, self._ask)
                with self._step("Unplugging"):
                    self._unplug(self._camera, self._ask)
        finally:
            self._close()
        return self.findings

    # --- Steps ---

    def _search(self) -> None:
        if self.key == SIMULATED_KEY:
            return
        start = time.perf_counter()
        sources = list_sources()
        seconds = time.perf_counter() - start
        keys = {source.key for source in sources}
        if self.key not in keys:
            keys |= {s.key for found in list_network_sources().values() for s in found}
        if self.key in keys:
            self._add(OK, "Search", f"in the camera list, searched for {seconds:.1f} s")
        else:
            self._add(
                WARNING, "Search", "not in the camera list. Trying to open it anyway"
            )

    def _connect(self, title: str) -> None:
        start = time.perf_counter()
        camera = create_camera(self.key)
        self._camera = camera
        try:
            camera.open()
            opened = time.perf_counter() - start
            self._serial = str(camera.serial_number or "")
            self._pause(camera.wait_after_open_s)
            if not camera.is_connected():
                raise ConnectionError("is_connected() is False after open()")
            wait_s = max(5.0, camera.reconnect_after_no_frames_s)
            if next(self._frames(camera, 1, wait_s), None) is None:
                raise ConnectionError(f"no frame within {wait_s:g} s")
        except BaseException:
            self._close()
            raise
        first = time.perf_counter() - start
        self._add(
            OK, title, f"opened in {opened:.2f} s, first frame after {first:.2f} s"
        )

    def _stream(self, camera: Camera) -> None:
        for _frame in self._frames(camera, 3, 5.0):  # the start can be uneven
            pass
        times: list[float] = []
        formats: set[tuple[tuple[int, ...], str]] = set()
        reused = repeated = 0
        used_bits = 0
        low, high = math.inf, -math.inf
        previous = copy = None
        self._empty_reads = 0
        for frame in self._frames(camera, None, self._stream_s):
            times.append(self._read_at)
            formats.add((frame.shape, frame.dtype.name))
            if previous is not None and copy is not None:
                reused += np.shares_memory(frame, previous)
                repeated += np.array_equal(frame, copy)
            previous, copy = frame, frame.copy()
            low, high = min(low, float(frame.min())), max(high, float(frame.max()))
            if frame.dtype.kind == "u":
                used_bits |= int(np.bitwise_or.reduce(frame, axis=None))
        if len(times) < 3 or previous is None:
            self._add(FAILED, "Frames", f"only {len(times)} in {self._stream_s:g} s")
            return
        self._report_format(camera, formats, previous, used_bits, low, high)
        self._report_timing(times)
        if reused:
            self._add(
                FAILED,
                "Frame memory",
                "a new frame overwrites the one before. read() must return a copy",
            )
        if repeated:
            self._add(
                WARNING,
                "Repeated frames",
                f"{repeated} of {len(times)} frames equal the one before. read() should "
                "return None until there is a new frame",
            )

    def _report_format(
        self,
        camera: Camera,
        formats: set[tuple[tuple[int, ...], str]],
        frame: np.ndarray,
        used_bits: int,
        low: float,
        high: float,
    ) -> None:
        if len(formats) > 1:
            self._add(FAILED, "Image format", f"changes between {sorted(formats)}")
            return
        if frame.ndim != 2 or frame.dtype.kind not in "iuf":
            self._add(
                FAILED,
                "Image format",
                f"shape {frame.shape}, {frame.dtype}. read() must return a 2-D array "
                "of numbers",
            )
            return
        height, width = frame.shape
        text = f"{width} × {height} pixels, {frame.dtype}, values {low:g} to {high:g}"
        shift = (used_bits & -used_bits).bit_length() - 1 if used_bits else 0
        if shift > 0:
            text += f", all multiples of {1 << shift}"
        self._add(OK, "Image format", text)
        span = camera.full_scale - camera.zero_level
        shown = [100 * (value - camera.zero_level) / span for value in (low, high)]
        text = (
            f"0 % = {camera.zero_level:g}, 100 % = {camera.full_scale:g}: the image "
            f"has {shown[0]:.1f} to {shown[1]:.1f} %"
        )
        fits = shown[0] >= -10 and shown[1] <= 101
        if not fits:
            text += ". Check zero_level and full_scale"
        self._add(OK if fits else WARNING, "Signal scale", text)

    def _report_timing(self, times: Sequence[float]) -> None:
        intervals = np.diff(times)
        self._interval = usual = float(median(intervals))
        rate = (len(times) - 1) / (times[-1] - times[0])
        self._add(
            OK,
            "Frame rate",
            f"{rate:.1f} per second, {1000 * fmean(intervals):.1f} ± "
            f"{1000 * pstdev(intervals):.1f} ms apart, longest {1000 * intervals.max():.1f} ms",
        )
        missing = _missing_frames(intervals, usual)
        if missing:
            self._add(
                WARNING,
                "Missing frames",
                f"about {missing} besides the {len(times)} received. A busy computer, "
                "the USB port or cable, or the camera can cause this",
            )
        else:
            self._add(OK, "Missing frames", "none")

    def _control(self, camera: Camera, name: str) -> None:
        title = name.capitalize()
        unit = getattr(camera, f"{name}_unit")
        if unit is None:
            self._add(SKIPPED, title, "this camera type has no such control")
            return
        write = camera.set_exposure if name == "exposure" else camera.set_gain
        actual = camera.actual_exposure if name == "exposure" else camera.actual_gain
        limits = (
            camera.exposure_limits() if name == "exposure" else camera.gain_limits()
        )
        before = actual()
        values = _test_values(before, limits, logarithmic=name == "exposure", unit=unit)
        if values is None:
            self._add(SKIPPED, title, "neither its limits nor its value are known")
            return
        if name == "exposure":
            values = tuple(camera.nearest_exposure(value) for value in values)
        base, other = values
        try:
            write(base)
            self._bright = None  # chosen again with this value
            level, noise = self._settled_level(camera)
            write(other)
            reported = actual()
            changed, other_noise = self._settled_level(camera)
            reported = actual() if reported is None else reported
            step = changed - level
            text = f"{base:g} → {other:g} {unit}"
            if reported is not None:
                text += f" (reported: {reported:g})"
            if reported is not None and abs(reported - other) > 0.1 * abs(other - base):
                self._add(WARNING, title, f"{text}. The camera uses another value")
            else:
                self._add(OK, title, text)
            span = camera.full_scale - camera.zero_level
            if abs(step) < max(6 * noise, 6 * other_noise, 0.002 * abs(span)):
                self._add(
                    WARNING,
                    f"{title} effect",
                    "the brightness did not change. Repeat it with light on the "
                    "camera, without saturation",
                )
                return
            self._add(
                OK,
                f"{title} effect",
                f"brightness {100 * step / span:+.1f} % of the range",
            )
            late = self._old_frames(camera, write, (base, other), (level, changed))
            self._report_settling(camera, title, late)
        finally:
            write(base if before is None else before)

    def _report_settling(self, camera: Camera, title: str, late: int | None) -> None:
        title = f"{title} delay"
        skipped = camera.control_settling_frames
        if late is None:
            self._add(
                WARNING, title, "unclear: the brightness did not settle at each value"
            )
        elif late > skipped:
            self._add(
                FAILED,
                title,
                f"{late} old frames after a change, but only {skipped} are skipped. "
                f"Set control_settling_frames = {late}",
            )
        else:
            self._add(
                OK,
                title,
                f"at most {late} old frames after a change, {skipped} are skipped "
                "(control_settling_frames)",
            )

    def _old_frames(
        self,
        camera: Camera,
        write: Callable[[float], object],
        values: tuple[float, float],
        levels: tuple[float, float],
    ) -> int | None:
        """Most frames that still had the old brightness after a change."""
        most = 0
        tolerance = 0.25 * abs(levels[1] - levels[0])
        for trial in range(_DELAY_TRIALS):
            target = trial % 2  # the last value was values[1]
            if trial >= _DELAY_TRIALS // 2:
                self._pause(4 * self._interval)  # a slow program: frames queue up
            write(values[target])
            frames = self._frames(camera, _MAX_SETTLING_FRAMES, 10.0)
            late = [
                abs(self._brightness(frame) - levels[target]) > tolerance
                for frame in frames
            ]
            if not late or late[-1]:
                return None
            most = max(most, *(i + 1 for i, old in enumerate(late) if old), 0)
        return most

    def _settled_level(self, camera: Camera) -> tuple[float, float]:
        """Brightness and its spread, once a change must have taken effect."""
        frames = self._fresh(camera)
        if self._bright is None:
            self._bright = _bright_pixels(frames[0], camera)
        levels = [self._brightness(frame) for frame in frames]
        return fmean(levels), pstdev(levels)

    def _brightness(self, frame: np.ndarray) -> float:
        assert self._bright is not None  # chosen by _settled_level
        return float(frame.take(self._bright).mean())

    def _reopen(self) -> None:
        camera, self._camera = self._camera, None
        assert camera is not None  # opened before
        camera.close()
        camera.close()  # must be harmless
        self._connect("Reopening")

    def _dark(self, camera: Camera, ask: Callable[[str], bool]) -> None:
        if not ask("Block all light: cover the camera or block the beam."):
            self._add(SKIPPED, "Dark image", "")
            return
        level = float(median([float(np.median(f)) for f in self._fresh(camera)]))
        span = camera.full_scale - camera.zero_level
        percent = 100 * (level - camera.zero_level) / span
        text = f"median {level:g} = {percent:.1f} %"
        if abs(percent) <= _DARK_TOLERANCE_PERCENT:
            self._add(OK, "Dark image", text)
        else:
            self._add(
                WARNING,
                "Dark image",
                f"{text}. If no light reached it: set zero_level = {level:g}",
            )

    def _saturation(self, camera: Camera, ask: Callable[[str], bool]) -> None:
        if not ask(
            "Saturate part of the image: point the camera at a bright lamp. Do not use "
            "a beam that could damage it."
        ):
            self._add(SKIPPED, "Saturation", "")
            return
        frames = self._fresh(camera)
        highest = max(float(frame.max()) for frame in frames)
        clipped = max(int(np.count_nonzero(frame == highest)) for frame in frames)
        span = camera.full_scale - camera.zero_level
        percent = 100 * (highest - camera.zero_level) / span
        text = f"highest value {highest:g} = {percent:.1f} %, in {clipped} pixels"
        if clipped < _MIN_CLIPPED_PIXELS:
            self._add(
                WARNING, "Saturation", f"{text}. Too few: the image is not saturated"
            )
        elif abs(percent - 100) <= 1:
            self._add(OK, "Saturation", text)
        else:
            self._add(WARNING, "Saturation", f"{text}. Set full_scale = {highest:g}")

    def _unplug(self, camera: Camera, ask: Callable[[str], bool]) -> None:
        if not ask("Unplug the camera, then continue."):
            self._add(SKIPPED, "Unplugging", "")
            return
        limit = camera.reconnect_after_no_frames_s
        noticed = self._noticed_loss(camera, limit)
        if noticed:
            self._add(OK, "Unplugging", noticed)
        else:
            self._add(FAILED, "Unplugging", f"frames still arrive after {limit:g} s")
        self._close()
        if not ask("Plug the camera in again and wait a few seconds."):
            self._add(SKIPPED, "Plugging in", "")
            return
        deadline = time.perf_counter() + _RECONNECT_S
        while True:
            try:
                self._connect("Plugging in")
                return
            except Exception:
                if time.perf_counter() >= deadline:
                    raise
            self._pause(0.5)

    def _noticed_loss(self, camera: Camera, limit: float) -> str:
        """How the camera reports that it is gone; empty if it still sends frames."""
        last_frame = start = time.perf_counter()
        while time.perf_counter() - start < 2 * limit:
            self._check_cancelled()
            if not camera.is_connected():
                return "is_connected() turned False"
            try:
                frame = camera.read()
            except Exception as error:  # noqa: BLE001 - any error is a valid sign
                return f"read() raised {type(error).__name__}"
            now = time.perf_counter()
            if frame is not None:
                last_frame = now
            elif now - last_frame >= limit:
                return f"no frames, but no error either. Camaconda reconnects after {limit:g} s"
            time.sleep(0.001)
        return ""

    # --- Reading ---

    def _fresh(self, camera: Camera) -> list[np.ndarray]:
        """A few frames, long enough after a change or the user's action."""
        frames = list(self._frames(camera, _MAX_SETTLING_FRAMES + 5, 15.0))
        if not frames:
            raise ConnectionError("no frames")
        return frames[-5:]

    def _frames(
        self, camera: Camera, count: int | None, limit_s: float
    ) -> Iterator[np.ndarray]:
        """Up to ``count`` frames within ``limit_s``; ``_read_at`` is their time."""
        end = time.perf_counter() + limit_s
        found = 0
        while count is None or found < count:
            self._check_cancelled()
            frame = camera.read()
            self._read_at = time.perf_counter()
            if self._read_at > end:
                return
            if frame is None:
                time.sleep(0.001)
                continue
            found += 1
            yield frame

    def _pause(self, seconds: float) -> None:
        self._cancelled.wait(seconds)
        self._check_cancelled()

    def _check_cancelled(self) -> None:
        if self.cancelled:
            raise Cancelled

    # --- Reporting ---

    @contextmanager
    def _step(self, title: str) -> Iterator[None]:
        """Report an error of this step and go on with the next one."""
        try:
            yield
        except Exception as error:
            if isinstance(error, Cancelled):
                raise
            log.debug("Camera test step failed", exc_info=True)
            place = traceback.extract_tb(error.__traceback__)[-1]
            self._add(
                FAILED,
                title,
                f"{type(error).__name__}: {error} "
                f"({Path(place.filename).name}, line {place.lineno})",
            )

    def _add(self, status: str, title: str, text: str) -> None:
        finding = Finding(status, title, self._without_identity(text) or "skipped")
        self.findings.append(finding)
        self._report(finding)

    def _without_identity(self, text: str) -> str:
        if len(self._serial) > 3:
            text = text.replace(self._serial, "(serial number)")
        kind, separator, unit = self.key.partition(":")
        if separator and len(unit) > 3:
            text = text.replace(self.key, f"{kind}:…").replace(unit, "…")
        return text

    def _close(self) -> None:
        camera, self._camera = self._camera, None
        if camera is None:
            return
        try:
            camera.close()
        except Exception as error:  # noqa: BLE001 - the report is the place for it
            self._add(FAILED, "Closing", f"{type(error).__name__}: {error}")


def report_header(key: str) -> str:
    """Versions and the camera type: the start of the report."""
    try:
        cls = type(create_camera(key))
        kind = f"{cls.type_name} ({cls.__module__})"
    except Exception as error:  # noqa: BLE001 - e.g. unplugged; the test says more
        kind = f"unknown ({type(error).__name__})"
    system = f"{platform.system()} {platform.version()}"
    return "\n".join(
        (
            f"Camera test, {time.strftime('%Y-%m-%d %H:%M')}",
            f"Camaconda {pyapp_api.runtime_info().app_version or '(own environment)'}",
            f"Camera type: {kind}",
            f"{system}, Python {platform.python_version()}",
            f"OpenCV {cv2.__version__}, NumPy {np.__version__}",
        )
    )


def summary(findings: Sequence[Finding]) -> str:
    """The number of problems, for the end of the report."""
    failed = sum(finding.status == FAILED for finding in findings)
    warnings = sum(finding.status == WARNING for finding in findings)
    return f"Result: {failed} failed, {warnings} warnings"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--list", action="store_true", help="list the cameras and exit")
    parser.add_argument(
        "--camera", metavar="KEY", help="key of the camera, from --list"
    )
    parser.add_argument(
        "--choose", action="store_true", help="show the cameras and ask for one"
    )
    parser.add_argument(
        "--type",
        metavar="FOLDER",
        help="like --choose, only for the cameras of this folder in code/cameras; "
        "works before the type is registered",
    )
    parser.add_argument(
        "--simulate", action="store_true", help="use the simulated beam, for a try"
    )
    parser.add_argument(
        "--guided",
        action="store_true",
        help="also dark image, saturation and unplugging, with instructions",
    )
    parser.add_argument(
        "--seconds",
        type=float,
        default=3.0,
        help="time for the frame rate (default: 3)",
    )
    args = parser.parse_args(argv)
    if not 0.5 <= args.seconds <= 3600:
        parser.error("--seconds must be between 0.5 and 3600")
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")  # also into a file
    if args.type is not None and not _register_folder(args.type):
        return 2
    key, guided = SIMULATED_KEY if args.simulate else args.camera, args.guided
    if key is None and not args.list and (args.choose or args.type is not None):
        key = _choose_camera(args.type)
        if key is None:
            return 2
        guided = guided or _confirmed(
            "Also test darkness, saturation and unplugging, with your help?"
        )
    if args.list or key is None:
        for source in _camera_sources(args.type):
            print(f"{source.key}    {source.description}")
        if not args.list:
            print("\nChoose one with --camera KEY.", file=sys.stderr)
        return 0 if args.list else 2
    print(report_header(key), flush=True)
    test = CameraTest(
        key,
        report=lambda finding: print(finding, flush=True),
        ask=_ask_in_console if guided else None,
        stream_s=args.seconds,
    )
    try:
        findings = test.run()
    except KeyboardInterrupt:
        print("Cancelled", file=sys.stderr)
        return 1
    print(summary(findings))
    return int(any(finding.status == FAILED for finding in findings))


# --- Private helpers ---

_MAX_SETTLING_FRAMES = 12  # later than this, a change counts as without effect
_DELAY_TRIALS = 6  # the second half after a pause, with a full queue of frames
_DARK_TOLERANCE_PERCENT = 3.0
_MIN_CLIPPED_PIXELS = 20  # with the same highest value: more than hot pixels
_RECONNECT_S = 15.0


def _bright_pixels(frame: np.ndarray, camera: Camera) -> np.ndarray:
    """Indices of the brightest 1 % that are not saturated: a beam can be small."""
    pixels = frame.astype(np.float64).ravel()
    limit = camera.zero_level + 0.95 * (camera.full_scale - camera.zero_level)
    usable = np.flatnonzero(pixels < limit)
    if usable.size < _MIN_CLIPPED_PIXELS:
        return np.arange(pixels.size)
    count = max(_MIN_CLIPPED_PIXELS, usable.size // 100)
    return usable[np.argpartition(pixels[usable], -count)[-count:]]


def _missing_frames(intervals: np.ndarray, usual: float) -> int:
    """Frames that fit into the gaps, without those that only arrived late."""
    missing = 0
    for index in np.flatnonzero(intervals > 1.5 * usual):
        lost = round(intervals[index] / usual) - 1
        following = intervals[index + 1 : index + 1 + lost]
        # frames right after each other: they waited in the queue
        in_time = np.flatnonzero(following >= 0.6 * usual)
        missing += lost - int(in_time[0] if in_time.size else following.size)
    return missing


def _test_values(
    current: float | None,
    limits: tuple[float, float] | None,
    *,
    logarithmic: bool,
    unit: str,
) -> tuple[float, float] | None:
    """Two values to switch between, near the present one; None: nothing is known.

    The second is lower where possible, so the test does not add light or saturate.
    """
    if logarithmic and unit == "OpenCV units":  # powers of two of a second
        if current is None:
            return None
        low, high = limits or (current - 2, current)
        other = current - 2 if current - 2 >= low else min(current + 2, high)
        return current, other
    if limits is None:
        if not current:
            return None
        return current, current / 4 if logarithmic else current / 2
    low, high = limits
    if logarithmic:
        base = min(high, max(low, 1e-9) * 16) if current is None else current
        return base, base / 4 if base / 4 >= low else min(base * 4, high)
    step = (high - low) / 4
    base = low + step if current is None else current
    return base, base - step if base - step >= low else base + step


def _camera_sources(folder: str | None = None) -> list[Source]:
    """The cameras that can be opened, of all types or of the type in ``folder``."""
    return [
        source
        for source in list_sources(network=list_network_sources())
        if not (source.install_packages or source.setup_for or source.driver_for)
        and (folder is None or _is_from_folder(source, folder))
    ]


def _is_from_folder(source: Source, folder: str) -> bool:
    try:
        camera = create_camera(source.key)
    except (ConnectionError, OSError, ValueError):  # just unplugged
        return False
    return type(camera).__module__.startswith(f"cameras.{folder}.")


def _register_folder(folder: str) -> bool:
    """Make the types in ``folder`` known for this run, if they are not registered yet."""
    name = f"cameras.{folder}.camera"
    if not (Path(__file__).parent / folder / "camera.py").is_file():
        print(f"There is no camera.py in code/cameras/{folder}.", file=sys.stderr)
        return False
    module = importlib.import_module(name)
    for cls in vars(module).values():
        if (
            isinstance(cls, type)
            and issubclass(cls, Camera)
            and cls.__module__ == name
            and not cls.__name__.startswith("_")
        ):
            register_camera(cls)
    return True


def _choose_camera(folder: str | None) -> str | None:
    """The key of the camera that the user picks by number; None: none."""
    while True:
        print("Searching for cameras...", flush=True)
        sources = _camera_sources(folder)
        for number, source in enumerate(sources, start=1):
            print(f"  [{number}] {source.description}")
        if not sources:
            print("  No camera found.")
            if folder is not None:
                print(
                    f"  Is it plugged in, and does the code in code/cameras/{folder} find "
                    "it?\n  See DEVICE_NAME_HINTS in its settings.py or list_sources() in "
                    "its camera.py."
                )
        answer = _input("\n>>> Number of the camera (Enter: search again, q: quit)  ")
        if answer is None or answer.lower() == "q":
            return None
        if answer.isdecimal() and 1 <= int(answer) <= len(sources):
            return sources[int(answer) - 1].key
        if answer:
            print(f'"{answer}" is not in the list.\n')


def _confirmed(question: str) -> bool:
    return (_input(f"\n>>> {question} (y/N)  ") or "").lower().startswith("y")


def _input(prompt: str) -> str | None:
    """The answer without spaces around it; None: there is no console or it was closed."""
    try:
        return input(prompt).strip()
    except (EOFError, KeyboardInterrupt):
        return None


def _ask_in_console(instruction: str) -> bool:
    answer = input(f"\n>>> {instruction}\n    Enter: done, s + Enter: skip  ")
    return not answer.strip().lower().startswith("s")


if __name__ == "__main__":
    raise SystemExit(main())
