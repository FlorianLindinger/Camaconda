"""Builds the readings of the bars and tabs from a processed frame."""

import cv2
import numpy as np
from src import config
from src.analysis.processing import FitSummary, PowerScale, find_peak
from src.core.regions import RoiBounds
from src.core.state import Settings, SharedData, Status


def frame_status(
    settings: Settings,
    shared: SharedData,
    *,
    max_percent: float,
    image_range: tuple[float, float],
    scale: PowerScale,
    background_subtracted: bool,
    roi: np.ndarray,
    full_frame: bool,
    roi_rect: RoiBounds | None,
    color_limits: tuple[float, float],
    colormap: str,
    two_photon: bool,
    power_roi: np.ndarray,
    contour_levels: tuple[tuple[float, float], ...],
    peak_hold: float | None,
    fps: float | None,
    fps_limit: str,
    missing_frames: int | None = None,
    clipped_pixels: tuple[int, int] | None = None,
    frame_height: int | None = None,
) -> Status:
    """The readings of one frame.

    ``roi`` is the analyzed region of the shown image, ``power_roi`` that of the camera
    signal: the same array unless the two-photon correction is on.
    """
    fit_summary = None
    fit_limits = ()
    fitted_beam_px = None
    fit = shared.fit_result.get()
    if settings.fit_enabled and fit is not None:
        fit_summary = FitSummary.from_fit(fit, settings.pixel_size_um)
        fit_limit_result = shared.fit_limit_result.get()
        if fit_limit_result is not None and fit_limit_result[0] is fit:
            fit_limits = fit_limit_result[1]
        beam = shared.fitted_beam_px.get()
        if beam is not None and beam[0] is fit:
            fitted_beam_px = beam[1]
    low, high = scale.to_percent(image_range, background_subtracted)
    roi_low, roi_high = (
        (low, high)
        if full_frame
        else scale.to_percent((roi.min(), roi.max()), background_subtracted)
    )
    power_low, power_high = (roi_low, roi_high)
    if power_roi is not roi:
        power_low, power_high = scale.to_percent(
            (power_roi.min(), power_roi.max()), background_subtracted
        )
    # marks on the power bar: about 130,000 pixels of a large region are plenty
    step = 4 if full_frame else max(1, int((power_roi.size / 130_000) ** 0.5))
    sample = power_roi[::step, ::step]
    p05, p50, p95 = scale.to_percent(
        np.percentile(sample, (5, 50, 95)), background_subtracted
    )
    histogram = None
    if settings.power_histogram:
        histogram = level_histogram(sample, scale, background_subtracted)
    sizes = shared.beam_sizes.get() or {}
    mean = float(scale.to_percent(_mean(power_roi), background_subtracted))
    peak_x, peak_y = find_peak(power_roi, settings.peak_blur_px)
    if not full_frame and roi_rect is not None:
        x, y, *_ = roi_rect
        peak_x += max(0, x)
        peak_y += max(0, y)
    color_low, color_high = scale.to_percent(color_limits, background_subtracted)
    contour_percents = []
    for fraction, level in contour_levels if settings.image_shown else ():
        percent = float(scale.to_percent(level, background_subtracted))
        if two_photon:  # the bar shows the camera signal, the image its square root
            percent = max(0.0, percent) ** 2 / 100
        contour_percents.append((fraction, percent))
    return Status(
        max_percent=max_percent,
        fps=fps,
        fps_limit=fps_limit,
        missing_frames=missing_frames,
        fit_fps=shared.fit_fps.get() if settings.fit_enabled else None,
        fit_summary=fit_summary,
        fit_limits=fit_limits,
        fitted_beam_px=fitted_beam_px,
        image_range_percent=(float(low), float(high)),
        roi_range_percent=(float(roi_low), float(roi_high)),
        low_percent=float(p05),
        high_percent=float(p95),
        mean_percent=mean,
        roi_sum_percent=mean * power_roi.size,
        peak_xy_px=(peak_x, peak_y),
        frame_height_px=frame_height,
        peak_hold_percent=peak_hold,
        d4s_px=(
            sizes["d4s_minor_px"],
            sizes["d4s_major_px"],
            sizes["d4s_angle_deg"],
        )
        if "d4s_minor_px" in sizes
        else None,
        d80_px=sizes.get("d80_px"),
        d4s_peak_noise=sizes.get("d4s_peak_noise"),
        roi_power_range_percent=(float(power_low), float(power_high)),
        colormap_limits_percent=(float(color_low), float(color_high)),
        colormap_name=colormap,
        colormap_log=settings.colormap_log,
        two_photon_corrected=two_photon,
        clipped_pixels=clipped_pixels,
        median_percent=float(p50),
        histogram=histogram,
        contour_percents=tuple(contour_percents),
    )


def level_histogram(
    pixels: np.ndarray, scale: PowerScale, background_subtracted: bool
) -> tuple[int, ...]:
    """Pixels per level from 0 to 100 % signal; those beyond count at the ends."""
    bins = config.POWER_HISTOGRAM_BINS
    zero = np.float32(scale.to_raw(0, background_subtracted))
    levels = np.subtract(pixels, zero, dtype=np.float32)
    levels *= np.float32(bins / scale.span)
    np.clip(levels, 0, bins - 0.5, out=levels)
    levels[np.isnan(levels)] = -1  # outside the histogram: not counted
    # several times faster than np.histogram
    counts = cv2.calcHist([np.ascontiguousarray(levels)], [0], None, [bins], [0, bins])
    return tuple(counts.ravel().astype(int).tolist())


# --- Private helpers ---


def _mean(pixels: np.ndarray) -> float:
    """``pixels.mean(dtype=np.float64)``, about 15x faster for camera integers."""
    if pixels.dtype in (np.uint8, np.uint16) and pixels.ndim == 2 and pixels.size:
        return cv2.sumElems(pixels)[0] / pixels.size
    return float(pixels.mean(dtype=np.float64))
