"""Measures and colors the images of snapshots and measurement runs."""

import copy
import logging
import math
from collections.abc import Callable, Mapping
from collections.abc import Set as AbstractSet

import numpy as np
from src import config
from src.analysis.processing import PowerScale, apply_colormap, colormap_limits
from src.core.annotation import annotate_image, detail_lines, enlarged, fit_line
from src.core.fit_loop import (
    fit_info,
    fit_problems,
    fit_region_bounds,
    make_fit_job,
    near_fit_limits,
)
from src.core.metrics_loop import measure_beam_sizes
from src.core.overlays import OverlayPainter, crosshair_peak, region_contours
from src.core.regions import roi_bounds
from src.core.state import FitJob, FitResult, ImageAnnotations, Settings

log = logging.getLogger(__name__)

FitFunction = Callable[[FitJob], FitResult | None]


def saved_image_function(
    settings: Settings,
    scale: PowerScale,
    info: dict[str, object],
    *,
    live_sizes: Mapping[str, float],
    fit: FitFunction | None,
) -> Callable[[np.ndarray, bool, np.ndarray], np.ndarray]:
    """Measures and colors a saved image with the settings of now (save thread).

    The returned function takes the image, whether its background is subtracted, and
    the raw image. It replaces the fit and its quality flags in ``info``, which come
    from the live image, with those of the saved image, and returns the color image.
    ``live_sizes`` are the live beam sizes: those measured are measured again.
    """
    settings = copy.copy(settings)  # they may change before the image is saved
    settings.visible_shape = None  # line widths for the whole image
    settings.window_minimized = False  # the overlays still belong on the image
    mode = settings.colormap_mode
    custom = settings.colormap_custom_percent
    gain = settings.digital_gain
    colormap, log_colors = settings.colormap, settings.colormap_log
    annotated = settings.annotate_color_image
    roi = settings.roi_rect if settings.use_roi else None
    pixel_size_um = settings.pixel_size_um
    requested = settings.visible_size_readouts | {
        key for key in ("d80", "d4s_average") if f"{key}_px" in live_sizes
    }
    hidden = settings.hidden_annotations

    def color(shown: np.ndarray, subtracted: bool, raw: np.ndarray) -> np.ndarray:
        fitted, sizes = _measure(
            shown, subtracted, settings, scale, requested, info, fit
        )
        limits = colormap_limits(
            shown, mode, scale, subtracted, custom, digital_gain=gain
        )
        rgb = apply_colormap(shown, limits, colormap, log_colors)
        if not annotated:
            return rgb
        bounds = roi_bounds(shown, roi)
        region = shown
        if bounds is not None:
            x0, y0, x1, y1 = bounds
            region = shown[y0:y1, x0:x1]
        contour_percents: list[tuple[float, float]] = []
        if "overlays" not in hidden:
            if settings.highlight_saturated:
                limit = float(scale.to_raw(settings.saturation_percent))
                rgb[raw >= limit] = config.SATURATED_COLOR
            contours, levels = region_contours(shown, bounds, settings)
            annotations = ImageAnnotations(
                peak_xy=crosshair_peak(region, bounds, settings),
                contours=contours,
            )
            contour_percents = [
                (fraction, float(scale.to_percent(level, subtracted)))
                for fraction, level in levels
            ]
            rgb, zoom = enlarged(rgb)
            rgb = np.ascontiguousarray(rgb)  # for OpenCV
            OverlayPainter().draw(rgb, annotations, settings, sizes, fitted, zoom)
        low, high = (float(v) for v in scale.to_percent(limits, subtracted))
        fit_text = (
            fit_line(fitted, pixel_size_um, scale, subtracted, shown.shape[0], hidden)
            if fitted is not None
            else ""
        )
        return annotate_image(
            rgb,
            scale.to_percent(region, subtracted),
            (low, high),
            colormap,
            log_colors,
            detail_lines(info, fit_text, sizes, shown.shape[:2], hidden),
            hidden,
            contour_percents,
        )

    return color


def size_flags(sizes: Mapping[str, float]) -> dict[str, list[str]]:
    """Quality flags of measured D4σ and D80 sizes."""
    flags = {}
    hidden = "Noise hides the beam size — use a smaller ROI or average frames"
    if sizes.get("d4s_hidden"):
        flags["D4σ"] = [hidden]
    elif sizes.get("d4s_truncated"):
        # a larger ROI would add noise to a weak beam
        weak = sizes.get("d4s_peak_noise", math.inf) < _WEAK_PEAK_TO_NOISE
        advice = "average frames, then enlarge ROI" if weak else "enlarge ROI"
        flags["D4σ"] = [f"Three-diameter window crosses ROI edge — {advice}"]
    if sizes.get("d80_hidden"):
        flags["D80"] = [hidden]
    elif sizes.get("d80_truncated"):
        flags["D80"] = ["D80 circle reaches ROI edge — enlarge ROI"]
    return flags


# --- Private helpers ---


_WEAK_PEAK_TO_NOISE = 20.0  # below: noise clearly changes D4σ


def _measure(
    shown: np.ndarray,
    subtracted: bool,
    settings: Settings,
    scale: PowerScale,
    requested: AbstractSet[str],
    info: dict[str, object],
    fit_image: FitFunction | None,
) -> tuple[FitResult | None, dict[str, float]]:
    """Fit and beam sizes of a saved image, also written to its ``info``."""
    rect = settings.roi_rect if settings.use_roi else None
    bounds = roi_bounds(shown, rect)
    sizes: dict[str, float] = {}
    if bounds is not None:
        x0, y0, x1, y1 = bounds
        sizes = measure_beam_sizes(
            shown[y0:y1, x0:x1].astype(np.float32),
            requested,
            settings.pixel_size_um,
            (x0, y0),
        )
    flags = info["quality_flags"]
    assert isinstance(flags, dict)
    for name in ("Gaussian", "D4σ", "D80"):
        flags.pop(name, None)
    info.pop("fit", None)
    fit = None
    if settings.fit_enabled and fit_image is not None:
        problems = ["No fit of the saved image — check ROI"]
        job = None
        region = fit_region_bounds(shown, settings)
        if region is not None:
            x0, y0, x1, y1 = region
            crop = shown[y0:y1, x0:x1], x0, y0
            job = make_fit_job(shown.shape, crop, settings, scale, subtracted)
        if job is not None:
            try:
                fit = fit_image(job)
            except Exception:  # the image is still worth saving
                log.exception("Error fitting the saved image")
            if fit is not None and not all(math.isfinite(v) for v in fit):
                fit = None
            if fit is not None:
                limits = near_fit_limits(job, fit)
                problems = fit_problems(fit, limits, bounds, settings)
                info["fit"] = fit_info(fit, settings.pixel_size_um)
        if problems:
            flags["Gaussian"] = problems
    flags.update(size_flags(sizes))
    return fit, sizes
