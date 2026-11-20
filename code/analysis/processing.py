"""Image processing for display and analysis (no Qt): power scale, color map, averaging,
orientation and the overlays drawn into images."""

from dataclasses import dataclass
from enum import IntEnum
from html import escape

import cv2
import matplotlib.colors
import numpy as np

import config


class ColormapMode(IntEnum):
    RELATIVE = 0  # image min..max
    ABSOLUTE = 1  # 0..100 %
    CUSTOM = 2  # user range in %


@dataclass(frozen=True)
class PowerScale:
    """Raw camera values <-> "% power". ``zero_level`` is 0 %, ``full_scale`` 100 %.

    After background subtraction the zero is already removed, so only the span is used.
    """

    zero_level: float
    full_scale: float

    @property
    def span(self) -> float:
        return max(self.full_scale - self.zero_level, 1e-12)

    def to_percent(self, raw, background_subtracted=False):
        raw = np.asarray(raw, dtype=np.float64)
        offset = 0.0 if background_subtracted else self.zero_level
        return (raw - offset) / self.span * 100.0

    def to_raw(self, percent, background_subtracted=False):
        value = np.asarray(percent, dtype=np.float64) / 100.0 * self.span
        return value if background_subtracted else value + self.zero_level


class RollingAverage:
    """Mean of the last ``length`` frames, O(pixels) per frame thanks to a running sum."""

    def __init__(self):
        self._frames = []
        self._sum = None

    def reset(self) -> None:
        self._frames = []
        self._sum = None

    def add(self, frame: np.ndarray, length: int) -> np.ndarray:
        length = max(1, int(length))
        if length == 1:
            self.reset()
            return frame
        frame = frame.astype(np.int64 if frame.dtype.kind in "iu" else np.float64)
        if self._sum is None or self._sum.shape != frame.shape:
            self.reset()
            self._sum = np.zeros_like(frame)
        self._frames.append(frame)
        self._sum += frame
        while len(self._frames) > length:
            self._sum -= self._frames.pop(0)
        if frame.dtype.kind == "i":
            return (self._sum // len(self._frames)).astype(np.int32)
        return self._sum / len(self._frames)


def orient(image: np.ndarray, rotation_deg: int, mirror: bool) -> np.ndarray:
    """Rotate counter-clockwise by a multiple of 90° and optionally mirror left-right."""
    if mirror:
        image = image[:, ::-1]
    k = (int(rotation_deg) // 90) % 4
    if k:
        image = np.rot90(image, k)
    return np.ascontiguousarray(image) if (mirror or k) else image


def colormap_limits(
    image, mode, scale: PowerScale, background_subtracted, custom_percent
):
    """(vmin, vmax) raw values that map to the ends of the color map."""
    if mode == ColormapMode.RELATIVE:
        values = np.asarray(image)  # no float copy: min/max work on any dtype
        vmin, vmax = float(values.min()), float(values.max())
    else:
        low, high = (0.0, 100.0) if mode == ColormapMode.ABSOLUTE else custom_percent
        vmin = float(scale.to_raw(low, background_subtracted))
        vmax = float(scale.to_raw(high, background_subtracted))
    if vmax <= vmin:
        vmax = vmin + 1.0
    return vmin, vmax


def apply_colormap(image, limits) -> np.ndarray:
    """Grayscale -> RGB uint8 between ``limits`` = (vmin, vmax)."""
    vmin, vmax = limits
    # float32 + a precomputed RGB lookup table: about 2x faster than float64 plus an
    # extra BGR->RGB conversion (matters for large machine vision sensors).
    scaled = np.asarray(image, dtype=np.float32) - np.float32(vmin)
    scaled *= np.float32(255.0 / (vmax - vmin))
    np.clip(scaled, 0.0, 255.0, out=scaled)
    return cv2.applyColorMap(scaled.astype(np.uint8), _colormap_lut_rgb())


def parse_color_to_rgb(color_value, fallback="gray") -> tuple[int, int, int]:
    """Named/hex/matplotlib color -> RGB tuple (0-255)."""
    try:
        rgb = matplotlib.colors.to_rgb(color_value)
    except ValueError:
        rgb = matplotlib.colors.to_rgb(fallback)
        print(f'[Warning] Invalid color "{color_value}", using "{fallback}".')
    return tuple(round(c * 255) for c in rgb)


def full_to_downscaled_px(position, scale):
    """Pixel-center position in the full image -> position in the image shrunk by ``scale``.

    With area averaging, the center of full pixel 0 is not at downscaled 0: the edges line
    up, so positions map as (x + 0.5) / scale - 0.5 (plain x / scale is off by
    (scale - 1) / 2 px).
    """
    return (float(position) + 0.5) / scale - 0.5


def downscaled_to_full_px(position, scale):
    """Inverse of ``full_to_downscaled_px``."""
    return (float(position) + 0.5) * scale - 0.5


def fit_error_color(error_percent: float) -> str:
    for threshold, color in config.FIT_ERROR_COLORS:
        if error_percent >= threshold:
            return color
    return config.FIT_ERROR_COLORS[-1][1]


@dataclass(frozen=True)
class FitSummary:
    """A fit converted to what the GUI shows (µm, degrees, %)."""

    d_short_um: float
    d_long_um: float
    angle_deg: float  # long axis, counter-clockwise from horizontal, 0-180
    center_x_px: float
    center_y_px: float
    error_percent: float
    offset_um: tuple[float, float] | None = None  # center - reference marker (x, y)
    coupling: float | None = None  # estimated fiber coupling efficiency 0..1

    @classmethod
    def from_fit(cls, fit_result, pixel_size_um, reference_px=None, fiber_mfd_um=0.0):
        _amp, x, y, d_x, d_y, angle_rad, _offset, rel_error = fit_result
        angle_deg = float(np.degrees(angle_rad))
        if d_y > d_x:
            angle_deg += 90.0
        offset_um = coupling = None
        if reference_px is not None:
            dx_px, dy_px = x - reference_px[0], y - reference_px[1]
            offset_um = (dx_px * pixel_size_um, dy_px * pixel_size_um)
            if fiber_mfd_um > 0:
                coupling = fiber_coupling_efficiency(
                    d_x * pixel_size_um,
                    d_y * pixel_size_um,
                    angle_rad,
                    offset_um,
                    fiber_mfd_um,
                )
        return cls(
            d_short_um=min(d_x, d_y) * pixel_size_um,
            d_long_um=max(d_x, d_y) * pixel_size_um,
            angle_deg=(-angle_deg) % 180.0,
            center_x_px=float(x),
            center_y_px=float(y),
            error_percent=rel_error * 100.0,
            offset_um=offset_um,
            coupling=coupling,
        )

    @property
    def d_avg_um(self) -> float:
        return (self.d_short_um + self.d_long_um) / 2

    @property
    def ellipticity(self) -> float:
        """Short / long diameter (1 = round), as in ISO 11146."""
        return self.d_short_um / self.d_long_um if self.d_long_um > 0 else float("nan")

    def texts(self) -> tuple[str, str, str]:
        """Full, medium and compact HTML line for the title bar."""
        short, long_, avg = (
            round(v) for v in (self.d_short_um, self.d_long_um, self.d_avg_um)
        )
        angle = round(self.angle_deg, 1)
        ell = f"{self.ellipticity:.2f}"
        cx, cy = round(self.center_x_px, 1), round(self.center_y_px, 1)
        err = round(self.error_percent)
        color = escape(fit_error_color(err))

        def error_html(text):
            return (
                f"<span style='color: {color}; font-weight: 700;'>{escape(text)}</span>"
            )

        reference = coupling = ""
        if self.offset_um is not None:
            ox, oy = (round(v, 1) for v in self.offset_um)
            reference = f"Δref x|y [µm]: {ox} | {oy} | "
        if self.coupling is not None:
            coupling = f"Coupling ≈ {self.coupling * 100:.0f}% | "
        full = (
            f"Fit Diameter (1/e\u00b2) Short|Long|Avg [µm]: {short} | {long_} | {avg} | "
            f"Ellipticity: {ell} | Angle: {angle}° | Center x|y [px]: {cx} | {cy} | "
            f"{reference}{coupling}{error_html(f'{err}% error')}"
        )
        medium = (
            f"D(1/e\u00b2) Sh.|Lo.|Avg [µm]: {short}|{long_}|{avg} | Ell. {ell} | {angle}° | "
            f"{reference}{coupling}{error_html(f'{err}% err.')}"
        )
        compact = (
            f"D [µm]: {short}|{long_}|{avg}|{ell}|{angle}°|{coupling}"
            f"{error_html(f'{err}%')}"
        )
        return full, medium, compact

    def plain_text(self) -> str:
        return strip_html(self.texts()[0])


def fiber_coupling_efficiency(d_x_um, d_y_um, angle_rad, offset_um, mfd_um) -> float:
    """Overlap of the fitted Gaussian beam with a Gaussian fiber mode (0..1).

    Assumes the camera sees the fiber facet plane (1:1) and flat wavefronts (beam waist at
    the facet). Per beam axis i: 2 w_i w_f / (w_i² + w_f²) * exp(-2 o_i² / (w_i² + w_f²))
    with w = 1/e² radius and o the offset along that axis.
    """
    w_fiber = mfd_um / 2.0
    c, s = np.cos(angle_rad), np.sin(angle_rad)
    dx, dy = offset_um
    efficiency = 1.0
    for d_um, offset in ((d_x_um, c * dx + s * dy), (d_y_um, -s * dx + c * dy)):
        w = d_um / 2.0
        sum_sq = w * w + w_fiber * w_fiber
        efficiency *= 2 * w * w_fiber / sum_sq * np.exp(-2 * offset * offset / sum_sq)
    return float(efficiency)


def gaussian_image(fit_result, x0, y0, width, height) -> np.ndarray:
    """The fitted model on the pixel grid of a crop starting at (x0, y0)."""
    amp, x, y, d_x, d_y, angle_rad, offset, _err = fit_result
    yy, xx = np.mgrid[y0 : y0 + height, x0 : x0 + width].astype(np.float64)
    c, s = np.cos(angle_rad), np.sin(angle_rad)
    xp = c * (xx - x) + s * (yy - y)
    yp = -s * (xx - x) + c * (yy - y)
    return amp * np.exp(-8.0 * ((xp / d_x) ** 2 + (yp / d_y) ** 2)) + offset


def strip_html(text) -> str:
    import re

    return re.sub(r"<[^>]*>", "", str(text or ""))


def average_frames(frames):
    first_frame = np.asarray(frames[0])
    if len(frames) == 1:
        return first_frame.copy()

    mean_frame = np.mean(
        np.stack([np.asarray(frame, dtype=np.float64) for frame in frames], axis=0),
        axis=0,
    )
    if np.issubdtype(first_frame.dtype, np.integer):
        return np.rint(mean_frame).astype(first_frame.dtype)
    return mean_frame.astype(first_frame.dtype, copy=False)


def draw_text_box_multiline(
    image,
    text,
    origin=(10, 10),
    font=cv2.FONT_HERSHEY_SIMPLEX,
    font_scale=0.8,
    thickness=2,
    text_color=(255, 255, 255),
    bg_color=(0, 0, 0),
    pad=4,
    line_gap=3,
):
    lines = str(text).split("\n")
    if len(lines) == 0:
        return

    sizes = [cv2.getTextSize(line, font, font_scale, thickness) for line in lines]
    text_width = max(s[0][0] for s in sizes)
    text_height = sum(s[0][1] for s in sizes) + line_gap * (len(lines) - 1)
    baseline_max = max(s[1] for s in sizes)

    x0, y0 = origin
    cv2.rectangle(
        image,
        (x0 - pad, y0 - pad),
        (x0 + text_width + pad, y0 + text_height + baseline_max + pad),
        bg_color,
        -1,
    )

    y = y0
    for line, ((_tw, th), _bl) in zip(lines, sizes):
        cv2.putText(
            image,
            line,
            org=(x0, y + th),
            fontFace=font,
            fontScale=font_scale,
            color=text_color,
            thickness=thickness,
            lineType=cv2.LINE_AA,
        )
        y += th + line_gap


def blend_points_inplace(image, ys, xs, color, alpha):
    alpha = float(np.clip(alpha, 0.0, 1.0))
    if alpha <= 0.0:
        return
    if alpha >= 1.0:
        image[ys, xs] = color
        return
    base = image[ys, xs].astype(np.float32)
    overlay = np.array(color, dtype=np.float32)
    image[ys, xs] = np.clip(base * (1.0 - alpha) + overlay * alpha, 0, 255).astype(
        np.uint8
    )


def blend_two_tone_fit_points_inplace(
    image,
    ys,
    xs,
    color_1,
    color_2,
    alpha,
    dash_period=12,
    dash_on=6,
):
    ys = np.asarray(ys, dtype=np.int32).reshape(-1)
    xs = np.asarray(xs, dtype=np.int32).reshape(-1)
    if ys.size == 0 or xs.size == 0:
        return

    # Base continuous line in color 1.
    blend_points_inplace(image, ys, xs, color_1, alpha)

    period = max(1, int(dash_period))
    on = max(0, min(int(dash_on), period))
    if on <= 0:
        return

    # Sort points around center for stable dash pattern along the ring.
    cy = float(np.mean(ys))
    cx = float(np.mean(xs))
    angles = np.arctan2(ys - cy, xs - cx)
    order = np.argsort(angles)
    idx = np.arange(order.size, dtype=np.int32)
    sel = (idx % period) < on
    if not np.any(sel):
        return

    ys2 = ys[order][sel]
    xs2 = xs[order][sel]
    blend_points_inplace(image, ys2, xs2, color_2, alpha)


def blend_two_tone_fit_ellipse_inplace(
    image,
    center_x,
    center_y,
    axis_x,
    axis_y,
    angle_deg,
    color_1,
    color_2,
    alpha,
    dash_period=12,
    dash_on=6,
    thickness=1,
    line_type=cv2.LINE_8,
):
    h, w = image.shape[:2]
    if h <= 0 or w <= 0:
        return
    ax = max(1, round(float(axis_x)))
    ay = max(1, round(float(axis_y)))
    cx = float(center_x)
    cy = float(center_y)
    pad = max(ax, ay) + max(1, round(thickness)) + 2
    x1 = max(0, int(np.floor(cx - pad)))
    x2 = min(w, int(np.ceil(cx + pad + 1)))
    y1 = max(0, int(np.floor(cy - pad)))
    y2 = min(h, int(np.ceil(cy + pad + 1)))
    if x2 <= x1 or y2 <= y1:
        return

    local_mask = np.zeros((y2 - y1, x2 - x1), dtype=np.uint8)
    cv2.ellipse(
        local_mask,
        center=(round(cx - x1), round(cy - y1)),
        axes=(ax, ay),
        angle=float(angle_deg),
        startAngle=0,
        endAngle=360,
        color=255,
        thickness=max(1, round(thickness)),
        lineType=line_type,
    )
    ys, xs = np.where(local_mask > 0)
    if ys.size == 0 or xs.size == 0:
        return
    blend_two_tone_fit_points_inplace(
        image[y1:y2, x1:x2],
        ys,
        xs,
        color_1,
        color_2,
        alpha,
        dash_period=dash_period,
        dash_on=dash_on,
    )


def build_two_tone_fit_ellipse_overlay(
    image_shape,
    center_x,
    center_y,
    axis_x,
    axis_y,
    angle_deg,
    dash_period=12,
    dash_on=6,
    thickness=1,
    line_type=cv2.LINE_8,
):
    h, w = image_shape[:2]
    if h <= 0 or w <= 0:
        return None
    ax = max(1, round(float(axis_x)))
    ay = max(1, round(float(axis_y)))
    cx = float(center_x)
    cy = float(center_y)
    thickness_i = max(1, round(thickness))
    pad = max(ax, ay) + thickness_i + 2
    x1 = max(0, int(np.floor(cx - pad)))
    x2 = min(w, int(np.ceil(cx + pad + 1)))
    y1 = max(0, int(np.floor(cy - pad)))
    y2 = min(h, int(np.ceil(cy + pad + 1)))
    if x2 <= x1 or y2 <= y1:
        return None

    local_mask = np.zeros((y2 - y1, x2 - x1), dtype=np.uint8)
    cv2.ellipse(
        local_mask,
        center=(round(cx - x1), round(cy - y1)),
        axes=(ax, ay),
        angle=float(angle_deg),
        startAngle=0,
        endAngle=360,
        color=255,
        thickness=thickness_i,
        lineType=line_type,
    )
    ys, xs = np.where(local_mask > 0)
    if ys.size == 0 or xs.size == 0:
        return None

    ys = np.asarray(ys, dtype=np.int32).reshape(-1)
    xs = np.asarray(xs, dtype=np.int32).reshape(-1)
    ys_dash = np.empty(0, dtype=np.int32)
    xs_dash = np.empty(0, dtype=np.int32)
    period = max(1, int(dash_period))
    on = max(0, min(int(dash_on), period))
    if on > 0:
        cy_local = float(np.mean(ys))
        cx_local = float(np.mean(xs))
        angles = np.arctan2(ys - cy_local, xs - cx_local)
        order = np.argsort(angles)
        idx = np.arange(order.size, dtype=np.int32)
        sel = (idx % period) < on
        if np.any(sel):
            ys_dash = ys[order][sel]
            xs_dash = xs[order][sel]

    return (x1, y1, x2, y2, ys, xs, ys_dash, xs_dash)


def blend_cached_two_tone_fit_ellipse_inplace(image, overlay, color_1, color_2, alpha):
    if overlay is None:
        return
    x1, y1, x2, y2, ys, xs, ys_dash, xs_dash = overlay
    view = image[y1:y2, x1:x2]
    blend_points_inplace(view, ys, xs, color_1, alpha)
    if ys_dash.size > 0 and xs_dash.size > 0:
        blend_points_inplace(view, ys_dash, xs_dash, color_2, alpha)


def invert_x_marker_inplace(
    image,
    center_x,
    center_y,
    half_size,
    thickness=1,
    line_type=cv2.LINE_8,
    supersample_factor=1,
):
    h, w = image.shape[:2]
    if h <= 0 or w <= 0:
        return
    sf = max(1, round(float(supersample_factor)))
    half = max(1.0, float(half_size)) * float(sf)
    cx = float(center_x)
    cy = float(center_y)
    if sf > 1:
        # Map source-pixel coordinates to the center pixel of each repeated sf x sf block,
        # while keeping the line itself 1 displayed pixel wide.
        cx = cx * float(sf) + 0.5 * float(sf - 1)
        cy = cy * float(sf) + 0.5 * float(sf - 1)
    thickness_i = max(1, round(thickness))

    p1 = (cx - half, cy - half)
    p2 = (cx + half, cy + half)
    p3 = (cx - half, cy + half)
    p4 = (cx + half, cy - half)

    mask = np.zeros((h, w), dtype=np.uint8)
    cv2.line(
        mask,
        (round(p1[0]), round(p1[1])),
        (round(p2[0]), round(p2[1])),
        255,
        thickness_i,
        line_type,
    )
    cv2.line(
        mask,
        (round(p3[0]), round(p3[1])),
        (round(p4[0]), round(p4[1])),
        255,
        thickness_i,
        line_type,
    )

    valid = mask > 0
    if not np.any(valid):
        return
    image[valid] = 255 - image[valid]


def draw_grid_lines_inplace(image, line_count=0, color=(170, 170, 170), alpha=0.35):
    n_lines = max(0, int(line_count))
    if n_lines <= 0:
        return
    h, w = image.shape[:2]
    if h <= 0 or w <= 0:
        return
    spacing = max(float(max(h, w)) / float(n_lines + 1), 1.0)
    idx = np.arange(1, n_lines + 1, dtype=np.float32)
    rows = np.unique(np.round(idx * spacing).astype(np.int32))
    cols = np.unique(np.round(idx * spacing).astype(np.int32))
    rows = rows[(rows >= 0) & (rows < h)]
    cols = cols[(cols >= 0) & (cols < w)]
    if rows.size == 0 and cols.size == 0:
        return
    a = float(np.clip(alpha, 0.0, 1.0))
    c = np.array(color, dtype=np.float32)
    if rows.size > 0:
        if a >= 1.0:
            image[rows, :, :] = c.astype(np.uint8)
        else:
            base = image[rows, :, :].astype(np.float32)
            image[rows, :, :] = np.clip(base * (1.0 - a) + c * a, 0, 255).astype(
                np.uint8
            )
    if cols.size > 0:
        if a >= 1.0:
            image[:, cols, :] = c.astype(np.uint8)
        else:
            base = image[:, cols, :].astype(np.float32)
            image[:, cols, :] = np.clip(base * (1.0 - a) + c * a, 0, 255).astype(
                np.uint8
            )


# --- Private helpers ---

_lut_cache: dict = {}


def _colormap_lut_rgb():
    """256 x 1 x 3 RGB lookup table usable as a user color map in ``cv2.applyColorMap``."""
    lut = _lut_cache.get(config.COLORMAP)
    if lut is None:
        gray_ramp = np.arange(256, dtype=np.uint8).reshape(256, 1)
        lut = np.ascontiguousarray(
            cv2.applyColorMap(gray_ramp, config.COLORMAP)[:, :, ::-1]
        )
        _lut_cache[config.COLORMAP] = lut
    return lut
