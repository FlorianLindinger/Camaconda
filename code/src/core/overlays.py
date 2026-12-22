"""Contours, crosshairs, beam sizes and the Gaussian fit drawn into the shown image."""

import logging
import math
import time
from collections.abc import Mapping

import cv2
import numpy as np
from src import config
from src.analysis.processing import (
    beam_contours_and_levels,
    draw_beam_contours,
    draw_crosshairs,
    draw_fit_ellipse,
    draw_fit_guides,
    draw_size_overlays,
    find_peak,
    overlay_thickness,
    parse_color_to_rgb,
    valid_fit_geometry,
)
from src.core.regions import RoiBounds
from src.core.state import FitResult, ImageAnnotations, Settings

log = logging.getLogger(__name__)

Contours = tuple[tuple[np.ndarray, ...], ...]


class LiveContours:
    """Measured beam outlines, at most as often as ``Settings.contour_rate_hz`` allows."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self.levels: tuple[tuple[float, float], ...] = ()  # (fraction, value)
        self._contours: Contours = ()
        self._scope: tuple[object, ...] | None = None  # what they belong to
        self._due = 0.0  # time.perf_counter() of the next ones

    def reset(self) -> None:
        self._scope = None
        self.levels = ()

    def measure(
        self, frame: np.ndarray, bounds: RoiBounds | None, analysis_scope: object
    ) -> Contours:
        """Outlines in the analyzed region (frame pixel coordinates).

        Those of the last frame while the rate allows no new ones. ``analysis_scope``
        changes with everything else that changes the frame's values.
        """
        settings = self._settings
        shown = settings.shown_contours
        if not shown:
            self.levels = ()
            return ()
        scope = (
            shown,
            bounds,
            frame.shape,
            settings.contours_of_region,
            analysis_scope,
        )
        now = time.perf_counter()
        rate = settings.contour_rate_hz
        if rate > 0 and scope == self._scope and now < self._due:
            return self._contours
        # from the planned time, so frame times that don't fit the rate average out
        period = 1 / rate if rate > 0 else 0.0
        self._due = max(self._due + period, now + period / 2)
        self._scope = scope
        self._contours, self.levels = region_contours(frame, bounds, settings)
        return self._contours


class OverlayPainter:
    """Draws every overlay that is on."""

    def __init__(self) -> None:
        self._failed = False
        rim, dashes = config.FIT_ELLIPSE_COLORS
        self._fit_colors = (parse_color_to_rgb(rim), parse_color_to_rgb(dashes))

    def draw(
        self,
        rgb: np.ndarray,
        annotations: ImageAnnotations,
        settings: Settings,
        sizes: Mapping[str, float],
        fit: FitResult | None,
        scale: int = 1,
    ) -> None:
        """Every overlay that is on, on the full image enlarged by ``scale``."""
        thickness = _line_width(rgb, scale, settings)
        if annotations.contours:
            draw_beam_contours(
                rgb,
                annotations.contours,
                [color for _fraction, color in config.BEAM_CONTOURS],
                scale=(scale, scale),
                thickness=_line_width(rgb, scale, settings, outline=True),
            )
        points = annotations.crosshairs(settings, sizes, fit)
        if points:
            draw_crosshairs(
                rgb,
                points,
                config.CROSSHAIR_STYLES,
                scale=(scale, scale),
                thickness=thickness,
            )
        if settings.show_d4s_ellipse or settings.show_d80_circle:
            draw_size_overlays(
                rgb,
                sizes,
                d4s=settings.show_d4s_ellipse,
                d80=settings.show_d80_circle,
                scale=(scale, scale),
                thickness=thickness,
            )
        if settings.fit_enabled and fit is not None:
            self.draw_fit(rgb, fit, settings, scale)

    def draw_fit(
        self, rgb: np.ndarray, fit: FitResult, settings: Settings, scale: int = 1
    ) -> None:
        try:
            if not self._render_fit(rgb, fit, settings, scale):
                return  # no clear beam: an implausible fit is expected, not an error
        except (ValueError, OverflowError, TypeError, cv2.error) as error:
            if not self._failed:  # a plausible fit that failed to draw: a bug
                log.warning(
                    "Couldn't draw the fit overlay (x, y, dx, dy, angle %s): %s",
                    fit[1:6],
                    error,
                )
            self._failed = True
        else:
            self._failed = False

    def _render_fit(
        self, rgb: np.ndarray, fit: FitResult, settings: Settings, scale: int = 1
    ) -> bool:
        """Draw the fit into ``rgb``; False, drawing nothing, for an implausible fit."""
        _amp, x, y, d_x, d_y, angle_rad, *_ = fit
        x, y = (x + 0.5) * scale - 0.5, (y + 0.5) * scale - 0.5
        d_x, d_y = d_x * scale, d_y * scale
        angle_deg = math.degrees(angle_rad)
        if not valid_fit_geometry(rgb.shape, x, y, d_x / 2, d_y / 2, angle_deg):
            return False
        thickness = _line_width(rgb, scale, settings)
        if (
            settings.show_fit_minor
            or settings.show_fit_major
            or settings.show_fit_center
        ):
            draw_fit_guides(
                rgb,
                x,
                y,
                d_x,
                d_y,
                angle_rad,
                minor=settings.show_fit_minor,
                major=settings.show_fit_major,
                center=settings.show_fit_center,
                thickness=thickness,
                center_radius=max(7, 3 * thickness),
            )
        if settings.show_fit:
            draw_fit_ellipse(
                rgb,
                x,
                y,
                d_x / 2,
                d_y / 2,
                angle_deg,
                self._fit_colors,
                thickness=_line_width(rgb, scale, settings, outline=True),
            )
        return True


def crosshair_peak(
    power_roi: np.ndarray,
    bounds: RoiBounds | None,
    settings: Settings,
) -> tuple[int, int] | None:
    """Brightest pixel of the analyzed region (frame x, y) for its crosshair."""
    if not settings.crosshair_peak:
        return None
    x, y = find_peak(power_roi, settings.peak_blur_px)
    if bounds is not None:
        x, y = x + bounds[0], y + bounds[1]
    return x, y


def region_contours(
    image: np.ndarray, bounds: tuple[int, int, int, int] | None, settings: Settings
) -> tuple[tuple[tuple[np.ndarray, ...], ...], tuple[tuple[float, float], ...]]:
    """Beam outlines in the analyzed region (image pixel coordinates) and their values.

    The outlines have one entry per ``config.BEAM_CONTOURS`` level, empty when hidden, so
    that colors stay matched. The values are (fraction, image value) of the shown ones.
    """
    region = image
    x1, y1 = 0, 0
    if bounds is not None:
        x1, y1, x2, y2 = bounds
        region = image[y1:y2, x1:x2]
    fractions = [fraction for fraction, _color in config.BEAM_CONTOURS]
    wanted = [fraction for fraction in fractions if fraction in settings.shown_contours]
    if not wanted:
        return (), ()
    own_levels = region.shape == image.shape or settings.contours_of_region
    contours, levels = beam_contours_and_levels(
        region, wanted, reference=None if own_levels else image
    )
    found = dict(zip(wanted, contours))
    offset = np.array([[[x1, y1]]], dtype=np.int32)
    outlines = tuple(tuple(c + offset for c in found.get(f, ())) for f in fractions)
    return outlines, tuple(zip(wanted, levels))


def shape_on_screen(rgb: np.ndarray, settings: Settings) -> tuple[int, int]:
    """(height, width) of the part of the image the view shows."""
    height, width = rgb.shape[:2]
    visible = settings.visible_shape or (height, width)
    return min(visible[0], height), min(visible[1], width)


# --- Private helpers ---


def _line_width(
    rgb: np.ndarray, zoom: int, settings: Settings, *, outline: bool = False
) -> int:
    """Stroke width [image px] for the part on screen: zooming in magnifies it.

    Images drawn enlarged by ``zoom`` always get the thinnest lines.
    """
    if zoom > 1:
        return 1
    return overlay_thickness(
        shape_on_screen(rgb, settings),
        settings.double_outlines_from_px if outline else settings.double_lines_from_px,
    )
