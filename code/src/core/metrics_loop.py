"""The worker loop that collects the Metrics history and long-term runs."""

import time
from collections.abc import Set as AbstractSet

import cv2
import numpy as np
from pyapp.DONT_CHANGE.toolkit.utils import LockedValue
from src import config
from src.analysis.m2 import aperture_notes
from src.analysis.processing import FitSummary, find_peak
from src.analysis.second_moments import (
    binned_second_moment_widths,
    encircled_power_d80_circle,
    peak_to_noise,
    second_moment_widths,
)
from src.core.regions import roi_bounds
from src.core.stability_run import (
    ANGLE_KEYS,
    METRIC_KEYS,
    POSITION_KEYS,
    SIZE_KEYS,
    MetricsHistory,
    StabilityRun,
)
from src.core.state import MetricSample, Settings, SharedData


class MetricsLoop:
    """Samples ROI width, signal and position every ``METRICS_COLLECT_PERIOD_S`` for the
    metrics plots and, while one runs, for a stability measurement."""

    def __init__(self, settings: Settings, shared: SharedData):
        self.settings = settings
        self.shared = shared
        self.stability = StabilityRun()
        self._reset_requested = True
        self._history = MetricsHistory(
            (
                *METRIC_KEYS,
                *POSITION_KEYS,
                *SIZE_KEYS,
                *ANGLE_KEYS,
                "fit_error_percent",
                "exposure_changes",
                "exposure_time",
                "clipped",
            ),
            config.METRICS_HISTORY_POINTS,
        )
        self._t0: float | None = None
        self._enable_time = float("-inf")
        self._last_sample_time: float | None = None
        self._file_sequence: float | None = None
        self._file_key: tuple[object, ...] | None = None  # of the last file sample
        self._sizes_scope: tuple[object, ...] | None = None
        self._size_counts = {"d4s": 0, "d80": 0}
        self._rate_start = time.perf_counter()
        self._sizes_due = {"d4s": 0.0, "d80": 0.0}  # time.perf_counter()
        self._measured_sizes: dict[str, float] = {}  # those of the last sample itself
        self._last_history_time: float | None = None
        self._history_gap = False
        self._pause_requested = LockedValue(False)

    def request_reset(self) -> None:
        self._reset_requested = True

    def pause_history(self) -> None:
        """Break the trace at the next sample, even for a pause between ticks."""
        self._pause_requested.set(True)

    def step(self) -> None:
        if self._reset_requested:
            self._reset_requested = False
            self._t0 = None
            self._last_sample_time = None
            self._last_history_time = None
            self._history_gap = False
            self._pause_requested.set(False)
            self._enable_time = time.time() + _METRICS_FIT_WARMUP_S
            self._history.clear()
            self.shared.metrics_series.set(None)
            self.shared.latest_metrics.set(None)

        time.sleep(config.METRICS_COLLECT_PERIOD_S)
        settings = self.settings
        collect_history = settings.metrics_history_active
        recording = self.stability.running
        if not collect_history:
            self._history_gap = True
        publish = collect_history or recording or settings.alignment_shown
        if not (publish or settings.visible_size_readouts):
            self.shared.beam_sizes.set(None)
            return
        captured = self.shared.metrics_frame.get()
        if captured is None:
            self.shared.beam_sizes.set(None)
            return
        if captured[0] == self._last_sample_time:
            return
        captured_at, frame, metadata = captured
        self._last_sample_time = captured_at
        offline = "file_frame" in metadata
        if offline:
            key = self._sample_key(frame, metadata["sequence"])
            if key == self._file_key and self.shared.beam_sizes.get() is not None:
                return
            self._file_key = key
        sample = self._sample(
            frame, every_size=offline, state=metadata.get("measurement_state")
        )
        if sample is None:
            return
        sample.update(metadata)
        if "fit_captured_at" in sample:
            sample["fit_age"] = captured_at - sample["fit_captured_at"]
            if (
                not offline
                and not 0 <= sample["fit_age"] <= config.METRICS_FIT_FRESHNESS_S
            ):
                sample = {
                    k: v
                    for k, v in sample.items()
                    if not k.startswith("fit_") and k != "width_um"
                }
        for group in ("d4s", "d80"):
            if any(k.startswith(group + "_") for k in self._measured_sizes):
                sample[group + "_sequence"] = metadata.get("sequence", np.nan)
                sample[group + "_captured_at"] = captured_at
        sample["measured_at"] = time.time()
        if publish:
            self.shared.latest_metrics.set(dict(sample))
        if offline and (collect_history or recording):
            if self._file_sequence == metadata["sequence"]:
                return
            self._file_sequence = metadata["sequence"]
        if collect_history:
            if self._t0 is None:
                self._t0 = captured_at
            sample["t"] = captured_at - self._t0
            previous = self._last_history_time
            # the history keeps a fixed number of points: long histories store fewer
            # samples per second (a long-term run still gets every sample)
            period = history_period_s(settings.metrics_history_s)
            if (
                previous is not None
                and not self._history_gap
                and captured_at - previous < period * 0.999
            ):
                if recording:
                    self.stability.add_capture(captured_at, self._as_measured(sample))
                return
            paused = self._pause_requested.swap(False)
            if previous is not None and (
                self._history_gap
                or paused
                or captured_at - previous > max(1.0, 3 * period)
            ):
                self._history.append({"t": (previous + captured_at) / 2 - self._t0})
            self._history_gap = False
            self._last_history_time = captured_at
            self._history.append(sample)
            self.shared.metrics_series.set(self._history.series())
        if recording:
            self.stability.add_capture(captured_at, self._as_measured(sample))

    def _as_measured(self, sample: MetricSample) -> MetricSample:
        """``sample`` without the beam sizes repeated from an earlier one."""
        return {
            key: value
            for key, value in sample.items()
            if not key.startswith(("d4s_", "d80_"))
            or key in self._measured_sizes
            or key.endswith(("_sequence", "_captured_at"))
        }

    def _sample_key(self, frame: np.ndarray, sequence: object) -> tuple[object, ...]:
        """Changes with everything the sample of a file image depends on."""
        settings = self.settings
        return (
            sequence,
            frame.shape,
            settings.roi_rect if settings.use_roi else None,
            settings.pixel_size_um,
            settings.peak_blur_px,
            settings.two_photon_correction,
            self.shared.background_subtracted.get(),
            self.shared.power_scale.get(),
            self.shared.fit_result.get(),
            self._requested_sizes(),
            settings.d4s_binning,
            settings.metrics_history_active,
            settings.alignment_shown,
            self.stability.running,
        )

    def _requested_sizes(self) -> frozenset[str]:
        settings = self.settings
        requested = settings.visible_size_readouts
        if settings.metrics_history_active:
            requested |= settings.size_plots
        if self.stability.running:
            requested |= settings.stability_quantities - {
                "d4s_sequence",
                "d80_sequence",
                "d4s_age",
                "d80_age",
            }
            if "d4s_angle_deg" in requested:
                requested |= {"d4s_angle"}
        return requested

    def _sample(
        self, frame: np.ndarray, *, every_size: bool = False, state: object = None
    ) -> MetricSample | None:
        """Sample ROI signal, brightest pixel, centroid and any fresh fit.

        ``every_size``: measure the beam sizes regardless of their maximum rates.
        ``state``: changes with the camera settings, as in ``_update_sizes``.
        """
        settings = self.settings
        bounds = roi_bounds(frame, settings.roi_rect if settings.use_roi else None)
        if bounds is None:
            self.shared.beam_sizes.set(None)
            return None
        x1, y1, x2, y2 = bounds
        roi = frame[y1:y2, x1:x2].astype(np.float32)
        scale = self.shared.power_scale.get()
        subtracted = self.shared.background_subtracted.get()
        peak_x, peak_y = find_peak(roi, settings.peak_blur_px)
        peak = maximum = roi[peak_y, peak_x]
        if settings.peak_blur_px > 0:  # the blur moves the position, not the maximum
            x, y = find_peak(roi)
            maximum = roi[y, x]
        # sampled positions count upward from the frame's bottom row (as shown)
        height = frame.shape[0]
        sample = {
            "max": float(scale.to_percent(maximum, subtracted)),
            "peak_x_px": float(x1 + peak_x) if np.isfinite(peak) else np.nan,
            "peak_y_px": float(height - 1 - (y1 + peak_y))
            if np.isfinite(peak)
            else np.nan,
            "mean": float(scale.to_percent(roi.mean(dtype=np.float64), subtracted)),
            "pixels": float(roi.size),
        }
        sample["sum"] = sample["mean"] * sample["pixels"] / 1000.0
        # signal-weighted centroid above the ROI median (robust start for pointing)
        weights = np.maximum(roi - _median(frame[y1:y2, x1:x2]), 0)
        total = float(weights.sum())
        um = settings.pixel_size_um
        sample["centroid_x_um"] = sample["centroid_y_um"] = np.nan
        if total > 0:
            x_weights = weights.sum(axis=0, dtype=np.float64)
            y_weights = weights.sum(axis=1, dtype=np.float64)
            sample["centroid_x_px"] = (
                float(np.arange(roi.shape[1]) @ x_weights) / total + x1
            )
            sample["centroid_y_px"] = (
                height - 1 - (float(np.arange(roi.shape[0]) @ y_weights) / total + y1)
            )
            if um is not None:
                sample["centroid_x_um"] = sample["centroid_x_px"] * um
                sample["centroid_y_um"] = sample["centroid_y_px"] * um

        sample["width_um"] = sample["fit_x_um"] = sample["fit_y_um"] = np.nan
        with self.shared.fit_lock:
            fit = self.shared.fit_result.get()
            fit_time = self.shared.fit_result_time.get()
            source = self.shared.fit_source.get()
        if (
            settings.fit_enabled
            and fit is not None
            and fit_time >= self._enable_time
            and time.time() - fit_time <= config.METRICS_FIT_FRESHNESS_S
        ):
            d_avg = 0.5 * (fit[3] + fit[4])
            if np.isfinite(d_avg) and d_avg > 0:
                summary = FitSummary.from_fit(fit, um)
                sample["fit_time"] = fit_time
                if source is not None:
                    sample["fit_sequence"], sample["fit_captured_at"] = source
                sample["fit_x_px"] = summary.center_x_px
                sample["fit_y_px"] = height - 1 - summary.center_y_px
                sample["fit_d_px"] = float(d_avg)
                sample["fit_d_short_px"] = summary.d_short_px
                sample["fit_d_long_px"] = summary.d_long_px
                if um is not None:
                    sample["width_um"] = d_avg * um
                    sample["fit_x_um"] = fit[1] * um
                    sample["fit_y_um"] = sample["fit_y_px"] * um
                    sample["fit_d_short_um"] = summary.d_short_px * um
                    sample["fit_d_long_um"] = summary.d_long_px * um
                sample["fit_ellipticity"] = summary.ellipticity
                sample["fit_angle_deg"] = summary.angle_deg
                sample["fit_error_percent"] = summary.error_percent
        sizes = self._update_sizes(roi, um, (x1, y1), every_size, state)
        self.shared.beam_sizes.set(sizes)
        sample.update(sizes)
        return sample

    def _update_sizes(
        self,
        roi: np.ndarray,
        pixel_size_um: float | None,
        origin: tuple[int, int],
        all_due: bool,
        state: object = None,
    ) -> dict[str, float]:
        """The requested beam sizes: new ones if due, else the last ones.

        ``state`` changes with the camera settings: sizes from before are not kept.
        """
        settings = self.settings
        now = time.perf_counter()
        requested = self._requested_sizes()
        scope = (
            origin,
            roi.shape,
            pixel_size_um,
            requested,
            state,
            settings.d4s_binning,
        )
        held = self.shared.beam_sizes.get()
        if held is None or scope != self._sizes_scope:
            held, all_due = dict[str, float](), True
        self._sizes_scope = scope
        sizes: dict[str, float] = {}
        self._measured_sizes = {}
        for group, rate in (
            ("d4s", settings.d4s_rate_hz),
            ("d80", settings.d80_rate_hz),
        ):
            wanted = {key for key in requested if key.startswith(group)}
            if not wanted:
                continue
            if not all_due and rate > 0 and now < self._sizes_due[group]:
                sizes |= {k: v for k, v in held.items() if k.startswith(group)}
                continue
            # from the planned time, so sample times that don't fit the rate average out
            period = 1 / rate if rate > 0 else 0.0
            self._sizes_due[group] = max(
                self._sizes_due[group] + period, now + period / 2
            )
            self._measured_sizes |= measure_beam_sizes(
                roi, wanted, pixel_size_um, origin, binned_d4s=settings.d4s_binning
            )
            self._size_counts[group] += 1
        elapsed = now - self._rate_start
        if elapsed >= 1:
            self.shared.size_rates.set(
                (
                    now,
                    self._size_counts["d4s"] / elapsed,
                    self._size_counts["d80"] / elapsed,
                )
            )
            self._size_counts = {"d4s": 0, "d80": 0}
            self._rate_start = now
        return sizes | self._measured_sizes


def history_period_s(history_s: float) -> float:
    """Seconds between stored history points so ``history_s`` fits the point budget."""
    return max(
        config.METRICS_COLLECT_PERIOD_S, history_s / config.METRICS_HISTORY_POINTS
    )


def measure_beam_sizes(
    roi: np.ndarray,
    requested: AbstractSet[str],
    pixel_size_um: float | None,
    origin: tuple[int, int],
    *,
    binned_d4s: bool = False,
) -> dict[str, float]:
    """Requested model-free sizes; "*_cx"/"*_cy": centers in frame pixels.

    "*_hidden" is set if the image has a beam but noise hides its size. ``binned_d4s``:
    D4σ from 2 × 2 pixel averages (faster, slightly different widths).
    """
    sizes = {}
    finite = bool(np.isfinite(roi).all())
    d4s = requested & _D4S_READOUTS
    contrast = peak_to_noise(roi) if finite else None
    visible = contrast is not None and contrast > _VISIBLE_PEAK_TO_NOISE
    if "d80" in requested:
        circle = encircled_power_d80_circle(roi)
        if circle is None and visible:
            sizes["d80_hidden"] = 1.0
        if circle is not None:
            sizes["d80_cx"] = circle[0] + origin[0]
            sizes["d80_cy"] = circle[1] + origin[1]
            sizes["d80_px"] = circle[2]
            cx, cy, diameter = circle
            if diameter / 2 >= min(
                cx + 0.5, cy + 0.5, roi.shape[1] - cx - 0.5, roi.shape[0] - cy - 0.5
            ):
                sizes["d80_truncated"] = 1.0
    if d4s:
        if contrast is not None:
            sizes["d4s_peak_noise"] = contrast
        widths = binned_second_moment_widths if binned_d4s else second_moment_widths
        moments = widths(roi) if finite else None
        if moments is None and visible:
            sizes["d4s_hidden"] = 1.0
        if moments is not None:
            if aperture_notes(moments, roi.shape):
                sizes["d4s_truncated"] = 1.0
            sizes.update(
                d4s_minor_px=moments.d_minor,
                d4s_major_px=moments.d_major,
                d4s_average_px=(moments.d_minor + moments.d_major) / 2,
                d4s_angle_deg=float(np.degrees(moments.angle_rad) % 180),
                d4s_cx=moments.center_x + origin[0],
                d4s_cy=moments.center_y + origin[1],
            )
    if pixel_size_um is not None:
        for key, value in tuple(sizes.items()):
            if key.endswith("_px"):
                sizes[key.removesuffix("_px") + "_um"] = value * pixel_size_um
    return sizes


# --- Private helpers ---


_METRICS_FIT_WARMUP_S = 0.25  # metrics ignore fits for this long after a reset
_D4S_READOUTS = frozenset(
    ("d4s_minor", "d4s_major", "d4s_average", "d4s_angle", "d4s_peak_noise")
)
# Noise alone does not reach this peak/noise, even with millions of pixels.
_VISIBLE_PEAK_TO_NOISE = 7.0


def _median(image: np.ndarray) -> float:
    """``np.median``, from a histogram for camera integers (about 10x faster)."""
    if image.dtype not in (np.uint8, np.uint16):
        return float(np.median(image))
    levels = np.iinfo(image.dtype).max + 1
    counts = cv2.calcHist([image], [0], None, [levels], [0, levels]).ravel()
    below = np.cumsum(counts, dtype=np.float64)
    middle = ((image.size - 1) // 2 + 1, image.size // 2 + 1)
    return float(np.searchsorted(below, middle).mean())
