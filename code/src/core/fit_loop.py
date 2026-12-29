"""The worker loop of the Gaussian fit, which runs in its own process."""

import logging
import math
import multiprocessing
import threading
import time
from collections.abc import Collection
from concurrent.futures import BrokenExecutor, CancelledError, ProcessPoolExecutor
from dataclasses import replace

import cv2
import numpy as np
from pyapp.DONT_CHANGE.toolkit.utils import call_by_name, prepare_worker_process
from src import config
from src.analysis.processing import (
    FitSummary,
    PowerScale,
    downscaled_to_full_px,
    full_to_downscaled_px,
)
from src.core.regions import RoiBounds, roi_bounds, roi_bounds_from_shape
from src.core.state import FitIntensityBounds, FitJob, FitResult, Settings, SharedData

log = logging.getLogger(__name__)


class FitLoop:
    """Fit thread: fits the newest FitJob in a worker process (keeps the GUI responsive)."""

    def __init__(self, settings: Settings, shared: SharedData):
        self.settings = settings
        self.shared = shared
        self._executor: ProcessPoolExecutor | None = None
        self._executor_failures = 0  # in a row
        self._executor_retry_at = float("-inf")  # time.monotonic()
        self._executor_lock = threading.Lock()  # two threads may need the first one
        self._fit_count = 0
        self._fit_clock = time.perf_counter()
        self._last_error = ""  # logged once until a fit succeeds again

    def step(self) -> None:
        settings = self.settings
        if not settings.fit_enabled or (
            settings.window_minimized
            and not (settings.capture_active or settings.metrics_in_background)
        ):
            self._fit_count = 0
            self._fit_clock = time.perf_counter()
            self.shared.fit_fps.set(None)
            time.sleep(0.1)
            return
        job = self.shared.fit_job.swap(None)
        if job is None:
            time.sleep(0.005)
            return
        try:
            result = self.fit(job)
        except Exception as error:
            if repr(error) != self._last_error:
                self._last_error = repr(error)
                log.exception("Error during the fit")
            time.sleep(0.1)
            return
        self._last_error = ""
        with self.shared.fit_lock:
            if (
                not self.settings.fit_enabled
                or job.epoch != self.shared.fit_epoch.get()
                or job.symmetric != self.settings.symmetric_fit
            ):
                return  # the camera or settings changed meanwhile
            self.shared.fit_limit_result.set(
                (result, near_fit_limits(job, result)) if result is not None else None
            )
            self.shared.fitted_beam_px.set(
                (result, fitted_beam_px(job, result)) if result is not None else None
            )
            self.shared.fit_source.set(job.source if result is not None else None)
            self.shared.fit_result.set(result)
            self.shared.fit_result_time.set(
                time.time() if result is not None else float("-inf")
            )
        self._count_fit()

    def shutdown(self) -> None:
        with self._executor_lock:
            executor, self._executor = self._executor, None
        if executor is not None:
            executor.shutdown(wait=False, cancel_futures=True)

    def fit(self, job: FitJob) -> FitResult | None:
        """Fit ``job`` in the worker process and wait for it (from any thread)."""
        previous = self.shared.fit_result.get()
        crop = _steady_beam_crop(job, previous)
        if crop is not None and previous is not None:  # no need to search the image
            result = self._fit_shrunk(crop, previous)
            if result is not None and _similar(result, previous):
                return result
        result = self._fit_shrunk(job, previous)
        crop = _small_beam_crop(job, result)
        if crop is None:
            return result
        fine = self._fit_shrunk(crop, result)
        if fine is None or result is None:
            return fine or result
        # the crop can hide what does not fit the Gaussian, such as a second beam
        return (*fine[:7], max(fine[7], result[7]))

    def _fit_shrunk(self, job: FitJob, start: FitResult | None) -> FitResult | None:
        """Fit the image of ``job``, shrunk if it is large, from an earlier result."""
        image = job.image
        h, w = image.shape[:2]
        scale = _shrink_factor(h, w)
        if scale > 1.0:
            image = _shrunk(image, scale)
        sx, sy = w / image.shape[1], h / image.shape[0]

        guess = None
        if start is not None and np.all(np.isfinite(start[:7])):
            guess = list(start[:7])
            guess[1] = full_to_downscaled_px(guess[1] - job.x0, sx)
            guess[2] = full_to_downscaled_px(guess[2] - job.y0, sy)
            guess[3] /= sx
            guess[4] /= sy
        bounds_x = bounds_y = None
        if job.center_bounds is not None:
            x_lo, x_hi, y_lo, y_hi = job.center_bounds
            bounds_x = (
                full_to_downscaled_px(x_lo, sx),
                full_to_downscaled_px(x_hi, sx),
            )
            bounds_y = (
                full_to_downscaled_px(y_lo, sy),
                full_to_downscaled_px(y_hi, sy),
            )

        diameter_bounds = None
        if job.diameter_bounds_px is not None:
            diameter_bounds = tuple(
                tuple(value / scale if value is not None else None for value in pair)
                for pair, scale in zip(job.diameter_bounds_px, (sx, sy))
            )
        args = (
            image,
            config.FIT_MAX_EVALUATIONS,
            guess,
            bounds_x,
            bounds_y,
            job.symmetric,
            sx / sy,
            diameter_bounds,
            *job.intensity_bounds,
        )
        result = self._run(args)
        if result is None:
            return None
        result = list(result)
        result[1] = downscaled_to_full_px(result[1], sx) + job.x0
        result[2] = downscaled_to_full_px(result[2], sy) + job.y0
        result[3] *= sx
        result[4] = result[3] if job.symmetric else result[4] * sy
        return tuple(result)

    def _run(self, args: tuple[object, ...]) -> FitResult | None:
        executor = self._get_executor()
        if executor is not None:
            try:
                # by name: this process does not have to import the fit
                future = executor.submit(call_by_name, *_FIT_FUNCTION, *args)
            except (RuntimeError, OSError) as error:  # ended or could not start
                self._on_worker_failure(executor, error)
            else:
                try:
                    result = future.result()
                except (BrokenExecutor, CancelledError) as error:
                    self._on_worker_failure(executor, error)
                else:  # an error of the fit itself is raised: the process still works
                    self._executor_failures = 0
                    return result
        return call_by_name(*_FIT_FUNCTION, *args)

    def _on_worker_failure(
        self, executor: ProcessPoolExecutor, error: BaseException
    ) -> None:
        with self._executor_lock:
            if self._executor is not executor:
                return  # shut down, or the other thread has reported it
            self._executor = None
            self._executor_failures += 1
            self._executor_retry_at = time.monotonic() + config.FIT_WORKER_RESTART_S
            final = self._executor_failures >= config.FIT_WORKER_MAX_FAILURES
        executor.shutdown(wait=False, cancel_futures=True)
        plan = (
            "Fits stay slower until Camaconda restarts"
            if final
            else f"Next try in {config.FIT_WORKER_RESTART_S:g} s, slower fits until then"
        )
        log.warning(
            f"Fit worker process failed ({error or type(error).__name__}). {plan}."
        )

    def _get_executor(self) -> ProcessPoolExecutor | None:
        with self._executor_lock:
            if (
                self._executor is None
                and self._executor_failures < config.FIT_WORKER_MAX_FAILURES
                and time.monotonic() >= self._executor_retry_at
            ):
                self._executor = ProcessPoolExecutor(
                    max_workers=1,
                    mp_context=multiprocessing.get_context("spawn"),
                    initializer=prepare_worker_process,
                )
            return self._executor

    def _count_fit(self) -> None:
        self._fit_count += 1
        if self._fit_count >= config.FIT_FPS_AVERAGING_FITS:
            now = time.perf_counter()
            fit_fps = self._fit_count / max(now - self._fit_clock, 1e-9)
            self.shared.fit_fps.set(fit_fps)
            self._fit_clock = now
            self._fit_count = 0


_FIT_FUNCTION = ("src.analysis.fitting", "fit_2d_gaussian")


def fit_region_bounds(
    frame: np.ndarray, settings: Settings
) -> tuple[int, int, int, int] | None:
    """(x0, y0, x1, y1) of the fitted crop: the ROI plus 20 % on each side."""
    h, w = frame.shape[:2]
    if not settings.use_roi or settings.roi_rect is None:
        return 0, 0, w, h
    roi = roi_bounds(frame, settings.roi_rect)
    if roi is None:
        return None
    rx, ry, right, bottom = roi
    rw, rh = right - rx, bottom - ry
    pad_x, pad_y = int(rw * 0.2), int(rh * 0.2)  # fit a bit around the ROI
    x0, y0 = max(0, rx - pad_x), max(0, ry - pad_y)
    x1, y1 = min(w, rx + rw + pad_x), min(h, ry + rh + pad_y)
    if x1 - x0 < 8 or y1 - y0 < 8:
        return None
    return x0, y0, x1, y1


def make_fit_job(
    frame_shape: tuple[int, ...],
    region: tuple[np.ndarray, int, int],
    settings: Settings,
    scale: PowerScale,
    subtracted: bool,
    epoch: int = 0,
) -> FitJob | None:
    """Fit of ``region`` (a crop with its x0, y0) with the limits from ``settings``."""
    image, x0, y0 = region
    h, w = frame_shape[:2]
    bounds = (-0.5, w - 0.5, -0.5, h - 0.5)
    center_limited_to_roi = False
    width_limit_unit = settings.fit_width_limit_unit
    minimum, maximum = settings.fit_width_limits_px
    if width_limit_unit == "µm":
        pixel_size = settings.pixel_size_um
        minimum, maximum = (
            (
                value / pixel_size if value is not None else None
                for value in settings.fit_width_limits_um
            )
            if pixel_size
            else (None, None)
        )
    # both diameters turn with the beam, so the longer image side limits each of them
    limit = max(w, h, minimum or 0) if maximum is None else maximum
    max_x = max_y = limit
    roi_width_axes = (False, False)
    if settings.use_roi and settings.roi_rect is not None:
        roi = roi_bounds_from_shape(frame_shape, settings.roi_rect)
        if roi is None:
            return None
        rx, ry, right, bottom = roi
        rw, rh = right - rx, bottom - ry
        center_limited_to_roi = not settings.fit_center_outside_roi
        cx1, cy1, cx2, cy2 = roi if center_limited_to_roi else (0, 0, w, h)
        bounds = (cx1 - x0 - 0.5, cx2 - x0 - 0.5, cy1 - y0 - 0.5, cy2 - y0 - 0.5)
        if not settings.fit_width_larger_than_roi:
            max_x, max_y = min(rw, limit), min(rh, limit)
            roi_width_axes = (max_x == rw, max_y == rh)
    return FitJob(
        epoch=epoch,
        image=image.copy(),
        x0=x0,
        y0=y0,
        center_bounds=bounds,
        symmetric=settings.symmetric_fit,
        intensity_bounds=_fit_intensity_bounds_counts(
            settings, scale, subtracted, float(np.ptp(image))
        ),
        diameter_bounds_px=((minimum, max_x), (minimum, max_y)),
        center_limited_to_roi=center_limited_to_roi,
        width_limit_unit=width_limit_unit,
        roi_width_axes=roi_width_axes,
        user_max_width_axes=(max_x == maximum, max_y == maximum),
    )


def fit_info(fit: FitResult, pixel_size_um: float | None) -> dict[str, object]:
    """The fit as stored in saved files."""
    summary = FitSummary.from_fit(fit, pixel_size_um)
    info: dict[str, object] = {
        "d_short_um": summary.d_short_um,
        "d_long_um": summary.d_long_um,
        "ellipticity": summary.ellipticity,
        "angle_deg": summary.angle_deg,
        "center_x_px": summary.center_x_px,
        "center_y_px": summary.center_y_px,
        "error_percent": summary.error_percent,
    }
    if pixel_size_um is None:
        info.update(d_short_px=summary.d_short_px, d_long_px=summary.d_long_px)
    return info


def fit_problems(
    fit: FitResult,
    near_limits: Collection[str],
    roi: RoiBounds | None,
    settings: Settings,
) -> list[str]:
    """Quality flags of a finite fit."""
    problems = []
    if fit[7] * 100 >= settings.fit_warning_percent:
        problems.append(f"Fit error {fit[7] * 100:.0f}% — review fit")
    if near_limits:
        problems.append("Check fit limits: " + ", ".join(near_limits))
    if roi is not None:
        left, top, right, bottom = roi
        _, x, y, dx, dy, angle, *_ = fit
        c, s = math.cos(angle), math.sin(angle)
        if math.hypot(dx * c, dy * s) / 2 >= min(
            x - left + 0.5, right - x - 0.5
        ) or math.hypot(dx * s, dy * c) / 2 >= min(y - top + 0.5, bottom - y - 0.5):
            problems.append("Ellipse reaches the ROI edge — enlarge ROI")
    return problems


def near_fit_limits(job: FitJob, result: FitResult) -> tuple[str, ...]:
    _, x, y, dx, dy, *_ = result
    reasons = []
    if job.center_bounds is not None:
        left, right, top, bottom = job.center_bounds
        if (
            min(
                x - job.x0 - left,
                right - (x - job.x0),
                y - job.y0 - top,
                bottom - (y - job.y0),
            )
            <= _FIT_LIMIT_CENTER_MARGIN_PX
        ):
            reasons.append("ROI edge" if job.center_limited_to_roi else "frame edge")
    if job.diameter_bounds_px is not None:
        widths = tuple(zip((dx, dy), job.diameter_bounds_px))
        margin = _FIT_LIMIT_WIDTH_MARGIN
        if any(
            low is not None and value - low <= low * margin
            for value, (low, _) in widths
        ):
            reasons.append(f"min width [{job.width_limit_unit}]")
        near_max = tuple(
            high is not None and high - value <= high * margin
            for value, (_, high) in widths
        )
        if any(near and roi for near, roi in zip(near_max, job.roi_width_axes)):
            reasons.append("ROI width")
        if any(near and user for near, user in zip(near_max, job.user_max_width_axes)):
            reasons.append(f"max width [{job.width_limit_unit}]")
        if any(
            near and not roi and not user
            for near, roi, user in zip(
                near_max, job.roi_width_axes, job.user_max_width_axes
            )
        ):
            reasons.append("image size")
    for name, value, (low, high) in zip(
        ("amplitude", "offset", "peak"),
        (result[0], result[6], result[0] + result[6]),
        job.intensity_bounds,
    ):
        if low == high:
            continue
        tolerance = max(1e-6, abs(result[0]) * _FIT_LIMIT_WIDTH_MARGIN)
        if low is not None and value - low <= tolerance:
            reasons.append(f"min {name}")
        if high is not None and high - value <= tolerance:
            reasons.append(f"max {name}")
    return tuple(reasons)


def fitted_beam_px(job: FitJob, result: FitResult) -> tuple[float, float]:
    """About how many pixels of the fitted, maybe shrunk, image the diameters cover."""
    crop = _small_beam_crop(job, result) or job
    h, w = crop.image.shape[:2]
    scale = _shrink_factor(h, w)
    return result[3] / scale, result[4] / scale


# --- Private helpers ---


# a fit this close to a center limit [px] or a width limit [fraction] is "near" it
_FIT_LIMIT_CENTER_MARGIN_PX = 0.5

_FIT_LIMIT_WIDTH_MARGIN = 0.01

_MIN_FIT_SIDE_PX = 8

# a steady beam: the last fit error, and the brightness of the rest of the image
_STEADY_MAX_ERROR = 0.05
_STEADY_MAX_REST = 0.1  # of the peak: dimmer pixels have no weight in the fit error


def _shrink_factor(height: int, width: int) -> float:
    """How much a fitted image is shrunk: the same for both axes, to keep angles."""
    longest, shortest = max(height, width), min(height, width)
    return max(
        1.0, min(longest / config.FIT_MAX_DIMENSION_PX, shortest / _MIN_FIT_SIDE_PX)
    )


def _shrunk(image: np.ndarray, scale: float) -> np.ndarray:
    h, w = image.shape[:2]
    return cv2.resize(
        np.asarray(image, np.float32),
        (round(w / scale), round(h / scale)),
        interpolation=cv2.INTER_AREA,
    )


def _steady_beam_crop(job: FitJob, previous: FitResult | None) -> FitJob | None:
    """The surroundings of a small beam that is still where it was, else None.

    None also if anything else in the image is bright enough to count in the fit error.
    """
    if previous is None or not previous[7] < _STEADY_MAX_ERROR:
        return None
    crop = _small_beam_crop(job, previous)
    if crop is None:
        return None
    h, w = job.image.shape[:2]
    # the mean of 3 x 3 pixels: noise and hot pixels do not count
    shrunk = cv2.blur(_shrunk(job.image, _shrink_factor(h, w)), (3, 3))
    sx, sy = w / shrunk.shape[1], h / shrunk.shape[0]
    left, top = crop.x0 - job.x0, crop.y0 - job.y0
    crop_h, crop_w = crop.image.shape[:2]
    base = float(np.median(shrunk))
    inside = shrunk[
        int(top / sy) : math.ceil((top + crop_h) / sy),
        int(left / sx) : math.ceil((left + crop_w) / sx),
    ]
    peak = float(inside.max()) - base
    inside[:] = base
    if peak <= 0 or float(shrunk.max()) - base > _STEADY_MAX_REST * peak:
        return None
    return crop


def _similar(result: FitResult, previous: FitResult) -> bool:
    """Whether the crop around ``previous`` is also right for ``result``."""
    size, before = max(result[3:5]), max(previous[3:5])
    moved = math.hypot(result[1] - previous[1], result[2] - previous[2])
    return moved < 0.25 * before and 0.8 * before < size < 1.25 * before


def _small_beam_crop(job: FitJob, result: FitResult | None) -> FitJob | None:
    """The surroundings of a beam that is only a few pixels wide in the shrunk image.

    Without a ``result``, those of the brightest spot. None: ``result`` is good enough.
    """
    h, w = job.image.shape[:2]
    scale = _shrink_factor(h, w)
    if scale == 1.0:
        return None
    if result is None:
        spot = _brightest_spot(job, scale)
        if spot is None:
            return None
        (x, y), half = spot, 3 * scale
    else:
        _, x, y, d_x, d_y, *_ = result
        if not np.all(np.isfinite(result[:7])):
            return None
        if min(d_x, d_y) >= config.FIT_MIN_BEAM_PX * scale:
            return None
        x, y = x - job.x0, y - job.y0
        # reaches 3 beam radii: enough background for the offset
        half = max(1.5 * max(d_x, d_y), 2 * scale)
    half = max(half, _MIN_FIT_SIDE_PX)
    left, top = max(0, math.floor(x - half)), max(0, math.floor(y - half))
    right, bottom = min(w, math.ceil(x + half) + 1), min(h, math.ceil(y + half) + 1)
    if min(right - left, bottom - top) < _MIN_FIT_SIDE_PX:
        return None  # the center is outside the image
    if _shrink_factor(bottom - top, right - left) >= scale:
        return None
    bounds = job.center_bounds
    if bounds is not None:
        x_lo, x_hi, y_lo, y_hi = bounds
        bounds = (x_lo - left, x_hi - left, y_lo - top, y_hi - top)
    return replace(
        job,
        image=job.image[top:bottom, left:right],
        x0=job.x0 + left,
        y0=job.y0 + top,
        center_bounds=bounds,
    )


def _brightest_spot(job: FitJob, scale: float) -> tuple[float, float] | None:
    """(x, y) in the image of ``job``; None if the center of a fit may not be there."""
    h, w = job.image.shape[:2]
    shrunk = _shrunk(job.image, scale)
    row, column = np.unravel_index(np.argmax(shrunk), shrunk.shape)
    x = downscaled_to_full_px(int(column), w / shrunk.shape[1])
    y = downscaled_to_full_px(int(row), h / shrunk.shape[0])
    if job.center_bounds is not None:
        x_lo, x_hi, y_lo, y_hi = job.center_bounds
        if not (x_lo <= x <= x_hi and y_lo <= y <= y_hi):
            return None
    return x, y


def _fit_intensity_bounds_counts(
    settings: Settings, scale: PowerScale, subtracted: bool, image_range: float
) -> FitIntensityBounds:
    """The fit's intensity limits in camera counts (they may be set in %).

    Without a maximum the amplitude is limited to 100 % of the camera range, or to
    ``image_range`` (counts) if the fitted image spans more than that.
    """
    (a_min, a_max), *others = settings.fit_intensity_bounds
    if a_max is None:
        a_max = max(scale.span, image_range)
        if settings.fit_intensity_unit == "%":
            a_max = a_max / scale.span * 100.0
        a_max = max(a_max, a_min or 0.0)
    offset, peak = others
    if settings.fit_intensity_unit != "%":
        return (a_min, a_max), offset, peak

    def counts(value: float | None, *, amplitude: bool) -> float | None:
        if value is None:
            return None
        if amplitude:  # a height above the offset: only the span counts
            return float(value) / 100.0 * scale.span
        return float(scale.to_raw(value, subtracted))

    (o_min, o_max), (p_min, p_max) = offset, peak
    return (
        (counts(a_min, amplitude=True), counts(a_max, amplitude=True)),
        (counts(o_min, amplitude=False), counts(o_max, amplitude=False)),
        (counts(p_min, amplitude=False), counts(p_max, amplitude=False)),
    )
