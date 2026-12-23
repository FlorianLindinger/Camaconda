"""Image processing for display and analysis (no Qt): signal scale, color map, averaging,
orientation and the overlays drawn into images."""

import logging
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from enum import IntEnum
from html import escape
from math import isfinite

import cv2
import numpy as np
from numpy.typing import ArrayLike
from src import config

log = logging.getLogger(__name__)

_RGB = tuple[int, int, int]
_Color = str | tuple[float, float, float] | tuple[float, float, float, float]


class ColormapMode(IntEnum):
    RELATIVE = 0  # image min..max
    ABSOLUTE = 1  # 0..100 %
    CUSTOM = 2  # user range in %


@dataclass(frozen=True)
class PowerScale:
    """Camera counts as a percentage of the configured signal range.

    ``zero_level`` is 0 % and ``full_scale`` is 100 %.
    After background subtraction the zero is already removed, so only the span is used.
    """

    zero_level: float
    full_scale: float

    @property
    def span(self) -> float:
        return max(self.full_scale - self.zero_level, 1e-12)

    def to_percent(self, raw: ArrayLike, background_subtracted: bool = False):
        raw = np.asarray(raw, dtype=np.float64)
        offset = 0.0 if background_subtracted else self.zero_level
        return (raw - offset) / self.span * 100.0

    def to_raw(self, percent: ArrayLike, background_subtracted: bool = False):
        value = np.asarray(percent, dtype=np.float64) / 100.0 * self.span
        return value if background_subtracted else value + self.zero_level


class RollingAverage:
    """Mean of the last ``length`` frames, O(pixels) per frame thanks to a running sum."""

    def __init__(self):
        self._frames = []
        self._sum: np.ndarray | None = None

    @property
    def buffered_frames(self) -> int:
        """Number of inputs retained for a rolling mean longer than one frame."""
        return len(self._frames)

    def maximum(self, current: np.ndarray) -> np.ndarray:
        """Peak over all inputs to the current mean, including its initial history."""
        if not self._frames or self._sum is None:
            return current.copy()
        integer = self._sum.dtype.kind == "i"
        peak = self._frames[0].astype(np.int64 if integer else np.float64)
        for frame in self._frames[1:]:
            np.maximum(peak, frame, out=peak)
        return peak

    def reset(self) -> None:
        self._frames = []
        self._sum = None

    def add(
        self, frame: np.ndarray, length: float | str, *, fractional: bool = False
    ) -> np.ndarray:
        length = max(1, int(length))
        if length == 1:
            self.reset()
            return frame
        self.accumulate(frame, length)
        total = self._sum
        assert total is not None
        count = len(self._frames)
        if fractional:
            return np.divide(total, count, dtype=np.float32)
        if frame.dtype.kind in "iu":
            # values fit: the mean of the frames lies within their own range
            mean = np.empty(frame.shape, dtype=np.int32)
            return np.floor_divide(total, count, out=mean, casting="unsafe")
        return total / count

    @staticmethod
    def sum_dtype(dtype: np.dtype, length: int) -> np.dtype:
        """Accumulator dtype for this window, also used to budget memory."""
        if dtype.kind not in "iu":
            return np.dtype(np.float64)
        # 32 bits hold 2^15 - 1 frames of up to 16 bits plus the next one.
        small = dtype.itemsize <= 2 and length < 2**15 - 1
        return np.dtype(np.int32 if small else np.int64)

    def accumulate(self, frame: np.ndarray, length: int) -> None:
        """Advance a multi-frame window without computing an unused mean."""
        # Keep the frames in their own dtype and sum exactly in integers / float64: no
        # widened copy per frame (large frames made this the slowest step).
        sum_dtype = self.sum_dtype(frame.dtype, length)
        if (
            self._sum is None
            or self._sum.shape != frame.shape
            or self._sum.dtype != sum_dtype
            or (self._frames and self._frames[0].dtype != frame.dtype)
        ):
            self.reset()
            self._sum = np.zeros(frame.shape, dtype=sum_dtype)
        total = self._sum
        frame = frame.copy()
        self._frames.append(frame)
        np.add(total, frame, out=total)
        while len(self._frames) > length:
            np.subtract(total, self._frames.pop(0), out=total)


class FrameAccumulator:
    """Collect a fixed number of frames or a timed series ending with ``last``.

    Parameters
    ----------
    frames
        Target count. Omit for a timed capture.
    """

    def __init__(self, frames: int | None = None):
        if frames is not None and frames < 1:
            raise ValueError("At least one frame is required")
        self.frames = frames
        self.count = 0
        self.complete = False
        self.cancelled = False
        self.clipped = False
        self.peak: np.ndarray | None = None
        self.corrected: np.ndarray | None = None
        self._raw: np.ndarray | None = None
        self._scope: tuple[object, ...] = ()

    def add(
        self,
        raw: np.ndarray,
        scope: tuple[object, ...],
        *,
        corrected: np.ndarray | None = None,
        peak_input: np.ndarray | None = None,
        history: RollingAverage | None = None,
        clipped: bool = False,
        last: bool = False,
    ) -> bool:
        """Accept a compatible frame or cancel the series and return False.

        Parameters
        ----------
        raw
            Image to average.
        scope
            Measurement settings that must stay constant.
        corrected
            Optional signed image in the same orientation as raw.
        peak_input
            Optional unaveraged sensor frame in native orientation.
        history
            Rolling inputs contributing to the first peak.
        clipped
            Whether any contributing pixel reached full scale.
        last
            End a timed series with this frame.
        """
        if self.complete or self.cancelled:
            return False
        signature = (
            scope,
            raw.shape,
            corrected is not None,
            None if peak_input is None else peak_input.shape,
        )
        if (corrected is not None and corrected.shape != raw.shape) or (
            self.count and signature != self._scope
        ):
            self.cancel()
            return False
        if self._raw is None:
            self._scope = signature
            self._raw = raw.copy() if self.frames == 1 else raw.astype(np.float64)
            if corrected is not None:
                self.corrected = (
                    corrected.copy()
                    if self.frames == 1
                    else corrected.astype(np.float64)
                )
        else:
            self._raw += raw
            if self.corrected is not None and corrected is not None:
                self.corrected += corrected
        if peak_input is not None:
            if self.peak is None:
                # The first mean can contain exposures from before this request.
                self.peak = (
                    history.maximum(peak_input)
                    if history is not None
                    else peak_input.copy()
                )
            else:
                np.maximum(self.peak, peak_input, out=self.peak)
        self.clipped |= clipped
        self.count += 1
        self.complete = self.count == self.frames if self.frames is not None else last
        return True

    def cancel(self) -> None:
        """Discard incomplete sums and prevent any further additions."""
        self.cancelled = True
        self.complete = False
        self._raw = self.corrected = self.peak = None

    def finish(self) -> tuple[np.ndarray, np.ndarray | None]:
        """Consume the sums once, preserving native dtypes for single exposures."""
        if not self.complete or self._raw is None:
            raise ValueError("No complete capture available")
        raw, corrected = self._raw, self.corrected
        self._raw = self.corrected = None
        if self.frames == 1:
            return raw, corrected
        raw /= self.count
        if corrected is not None:
            corrected /= self.count
        return raw.astype(np.float32), (
            corrected.astype(np.float32) if corrected is not None else None
        )


def orient(image: np.ndarray, rotation_deg: float | str, mirror: bool) -> np.ndarray:
    """Rotate counter-clockwise by a multiple of 90° and optionally mirror left-right."""
    if mirror:
        image = image[:, ::-1]
    k = (int(rotation_deg) // 90) % 4
    if k:
        image = np.rot90(image, k)
    return np.ascontiguousarray(image) if (mirror or k) else image


def linearize_two_photon(
    image: ArrayLike, scale: PowerScale, background_subtracted: bool = False
):
    """Estimate relative excitation from a quadratic camera signal.

    Parameters
    ----------
    image
        Camera values, optionally after background subtraction.
    scale
        Camera calibration for zero and full scale.
    background_subtracted
        Use zero as the baseline when a background has already been subtracted.

    Returns
    -------
    np.ndarray
        Float32 values on the same scale, with negative signal clipped at baseline.
    """
    zero = 0.0 if background_subtracted else scale.zero_level
    corrected = np.subtract(image, np.float32(zero), dtype=np.float32)
    np.maximum(corrected, 0.0, out=corrected)
    corrected *= np.float32(scale.span)
    np.sqrt(corrected, out=corrected)
    if zero:
        corrected += np.float32(zero)
    return corrected


def colormap_limits(
    image: ArrayLike | None,
    mode: ColormapMode,
    scale: PowerScale | None,
    background_subtracted: bool,
    custom_percent: tuple[float, float] | None,
    *,
    image_range: tuple[float, float] | None = None,
    digital_gain: float = 1.0,
):
    """Raw values that map to the ends of the color map, including display gain."""
    if mode == ColormapMode.RELATIVE:
        if image_range is None:
            values = np.asarray(image)  # min/max work without copying the pixels
            image_range = float(values.min()), float(values.max())
        vmin, vmax = image_range
    else:
        color_range = (0.0, 100.0) if mode == ColormapMode.ABSOLUTE else custom_percent
        if color_range is None:
            raise TypeError("Custom colormaps require a minimum and maximum")
        if scale is None:
            raise AttributeError("Absolute and custom colormaps require a power scale")
        low, high = color_range
        vmin = float(scale.to_raw(low, background_subtracted))
        vmax = float(scale.to_raw(high, background_subtracted))
    if vmax <= vmin:
        vmax = vmin + 1.0
    if digital_gain != 1.0:
        vmax = vmin + (vmax - vmin) / digital_gain
    return vmin, vmax


_COLOR_BLOCK_ROWS = 64  # image rows colored at a time
_COLOR_TABLE_MIN_PIXELS = 4 * 65536  # 16-bit images from this size on use a table
LOG_COLOR_DECADES = 3  # the log color scale spans 1000:1 below the color maximum

_DEFAULT_COLORMAP_RGB = bytes.fromhex(
    "010103 010103 000005 393840 2f2f3b 2e2d3d 2e2f43 292941"
    "262745 242446 1f2147 1d1f48 1a1d48 171a47 151748 121548"
    "0b1047 0b114b 0e0f4f 090a4b 0a084a 0a074e 05024f 060555"
    "060555 020457 010461 000666 000569 00086d 020876 010978"
    "000d7d 011381 001485 02198b 011c8f 001e93 02259b 00299f"
    "0330a7 0035a9 023eb0 0145b4 004cb6 0154bc 025abe 0162c3"
    "0069c5 0072cb 0074cb 0179cf 007ed2 0085d4 0492de 0198df"
    "00a2e3 00aae8 01b4ee 01bcf3 00c1f4 00c8f9 05cfff 04d5fe"
    "00d9fc 00e0fc 03e4ff 01e5ff 01e5fe 01e7fe 01e9ff 02ebfc"
    "01eaf8 02ecf5 01eaef 00e9ea 03e9e6 02e9e1 01e6df 02e8db"
    "02e5d2 03e7ce 03e6cb 01e2c4 00e0bc 01deb5 00dbaf 00d7a6"
    "00d6a0 01d59b 01d396 03d493 02ce8f 00cc8b 02cd8d 01ca86"
    "00c77b 01c778 01c475 00c371 00c06d 02c26c 00bb64 01be62"
    "00bb5c 00bc58 01ba55 00b951 01b64d 00b449 02b347 02b446"
    "03b142 03b13e 02b03d 03b23b 03b337 05b536 08b633 0bb731"
    "0cb72b 10b729 17bb27 1cbc26 1dba23 22bb22 28bf26 2ac023"
    "30c223 34c520 3ac921 3fcc1d 44ce18 4ad115 52d316 59d618"
    "5ad515 61d918 69da18 70df17 73df10 7be40e 80e80f 87eb0d"
    "8be90c 90eb0a 98ee0f 9ff110 a5f20c a9f30a b0f608 b5f908"
    "baf704 c0fa05 c9fd07 ccfd04 d1fb04 d4fb04 d8fc06 ddfd06"
    "e1fd08 e3fb05 e7fd05 e9fc04 f2fe06 f3fc01 f8fd03 fafb01"
    "fdfc03 fffc04 fff903 fff701 fff402 fdf100 fdec00 ffeb01"
    "ffe500 ffe202 fcdc00 fbd800 fcd702 fbd101 fbcb00 fdc702"
    "fec202 ffbb02 feb300 ffad00 ffa802 ffa202 fe9d00 fd9800"
    "ff9103 fe8a01 fd8401 fc7f01 fd7601 fc7001 fe6902 fc6200"
    "fe5d03 fd5401 fe4e02 fd4600 ff4202 ff3e04 fd3600 fd3100"
    "ff2b03 ff2702 fb2000 fb1b00 fe1800 ff1502 fe1101 fc0c00"
    "fe0a02 fc0800 fc0500 fa0300 fa0100 fa0100 fd0000 fb0200"
    "f70102 f60a0a fb1718 f82220 f93330 fd4a46 ff5c5d fc6b6e"
    "fd817f fd9594 fea9ac fdbdbe fdcdcd fedfdc ffefec fef3f1"
    "fffbf8 fdfcfa fefdfb fefdfb fefefe ffffff feffff feffff"
    "fcffff fcffff fdfdfd fffeff fefafb fff9fc fff4f8 fff3f7"
)

COLORMAPS = {
    "Default": _DEFAULT_COLORMAP_RGB,
    "Gray": None,
    "Jet": cv2.COLORMAP_JET,
    "Viridis": cv2.COLORMAP_VIRIDIS,
    "Turbo": cv2.COLORMAP_TURBO,
    "White Hot": None,
    "Ironbow": (
        "#000000",
        "#1e0a40",
        "#551075",
        "#a3226a",
        "#dc493a",
        "#fd9221",
        "#fff066",
        "#fffbed",
    ),
    "Rainbow": cv2.COLORMAP_RAINBOW,
    "Hot": cv2.COLORMAP_HOT,
    "Inferno": cv2.COLORMAP_INFERNO,
    "Magma": cv2.COLORMAP_MAGMA,
    "Plasma": cv2.COLORMAP_PLASMA,
    "Black Hot": None,
    "Thermal Rainbow": (
        "#100023",
        "#500078",
        "#002bd8",
        "#00c9de",
        "#21d84b",
        "#eeec00",
        "#e51600",
        "#ffa000",
        "#fffce2",
    ),
    "Beam Rainbow": (
        "#200040",
        "#2020b0",
        "#007aff",
        "#00eeff",
        "#25cf32",
        "#ffeb00",
        "#ff7700",
        "#ff0000",
    ),
    "Fire": ("#000000", "#3d0010", "#970012", "#e43f08", "#ff9f12", "#fff26b"),
    "Ice": ("#11001e", "#3b1e75", "#264aa6", "#187ec1", "#30b9d1", "#b3faff"),
    "Bone": cv2.COLORMAP_BONE,
    "Green Scale": None,
    "Gray 64": None,
    "Gray 8": None,
}


def colormap_lut(name: str) -> np.ndarray:
    """256 x 1 x 3 RGB lookup table of a color map from ``COLORMAPS``."""
    lut = _lut_cache.get(name)
    if lut is None:
        gray_ramp = np.arange(256, dtype=np.uint8).reshape(256, 1)
        palette = COLORMAPS.get(name, cv2.COLORMAP_JET)
        if isinstance(palette, tuple):
            anchors = np.linspace(0, 255, len(palette))
            from matplotlib.colors import to_rgb  # slow import: not while starting

            stops = np.array([to_rgb(color) for color in palette])
            channels = [
                np.interp(gray_ramp[:, 0], anchors, channel) for channel in stops.T
            ]
            lut = np.rint(np.stack(channels, axis=-1)[:, None, :] * 255).astype(
                np.uint8
            )
        elif isinstance(palette, bytes):
            lut = np.frombuffer(palette, dtype=np.uint8).reshape(256, 1, 3).copy()
        elif palette is None:
            levels = {"Gray 64": 64, "Gray 8": 8, "Green Scale": 128}.get(name)
            if levels is not None:
                bins = gray_ramp.astype(np.uint16) * levels // 256
                gray_ramp = np.rint(bins * (255 / (levels - 1))).astype(np.uint8)
            if name == "Black Hot":
                gray_ramp = 255 - gray_ramp
            lut = np.repeat(gray_ramp[:, :, None], 3, axis=2)
            if name == "Green Scale":
                lut[:, :, (0, 2)] = 0
        else:
            lut = np.ascontiguousarray(
                cv2.applyColorMap(gray_ramp, palette)[:, :, ::-1]
            )
        _lut_cache[name] = lut
    return lut


def colormap_indices(levels: np.ndarray, name: str) -> np.ndarray:
    """Convert scaled levels in [0, 255] to palette indices."""
    if name == "Default":
        # Match the high-byte lookup over the full 16-bit range.
        return np.minimum(levels * (256 / 255), 255).astype(np.uint8)
    return levels.astype(np.uint8)


def apply_colormap(
    image: ArrayLike,
    limits: tuple[float, float],
    colormap: str = config.DEFAULT_COLORMAP,
    log_scale: bool = False,
) -> np.ndarray:
    """Grayscale -> RGB uint8 between ``limits`` = (vmin, vmax).

    ``log_scale`` spreads the colors logarithmically over ``LOG_COLOR_DECADES``
    decades below vmax (see ``log_color_levels``), which shows faint wings.
    """
    pixels = np.asarray(image)
    if (
        colormap == "Default"
        and not log_scale
        and pixels.dtype == np.uint16
        and limits == (0, 65535)
    ):
        indices = (pixels >> 8).astype(np.uint8)
        return cv2.applyColorMap(indices, colormap_lut(colormap))
    if pixels.dtype == np.uint8 and pixels.ndim == 2:
        # color the 256 possible values, then look the pixels up: same colors, and
        # about 7x faster
        values = np.arange(256, dtype=np.float32)[:, None]
        table = apply_colormap(values, limits, colormap, log_scale)
        return cv2.applyColorMap(pixels, table)
    indices = None
    if (
        pixels.dtype == np.uint16
        and pixels.ndim == 2
        and pixels.size >= _COLOR_TABLE_MIN_PIXELS
    ):
        # same for the palette indices of the 65536 possible values: about 2x faster
        values = np.arange(65536, dtype=np.uint16).reshape(256, 256)
        table = _palette_indices(values, limits, colormap, log_scale)
        try:
            indices = cv2.LUT(pixels, table.reshape(1, -1))
        except cv2.error:  # older OpenCV versions only look up 8 bit
            pass
    if indices is None:
        indices = _palette_indices(pixels, limits, colormap, log_scale)
    return cv2.applyColorMap(indices, colormap_lut(colormap))


def log_color_levels(levels: np.ndarray) -> np.ndarray:
    """Map linear color levels 0..255 (float32, changed in place) logarithmically.

    255 stays 255; each decade below the top gets 255 / ``LOG_COLOR_DECADES`` levels,
    and 0 stays 0. Returns ``levels``.
    """
    top = np.float32(10.0**LOG_COLOR_DECADES - 1)
    levels *= top / np.float32(255.0)
    levels += 1
    cv2.log(levels, levels)  # about 4x faster than np.log1p
    levels *= np.float32(255.0 / np.log1p(top))
    return levels


def parse_color_to_rgb(
    color_value: _Color, fallback: _Color = "gray"
) -> tuple[int, int, int]:
    """Named/hex/matplotlib color -> RGB tuple (0-255)."""
    if isinstance(color_value, str) and color_value in _START_COLORS:
        return _START_COLORS[color_value]
    from matplotlib.colors import to_rgb

    try:
        rgb = to_rgb(color_value)
    except ValueError:
        rgb = to_rgb(fallback)
        log.warning(f'Invalid color "{color_value}", using "{fallback}".')
    r, g, b = (round(c * 255) for c in rgb)
    return r, g, b


def beam_contours(
    image: ArrayLike,
    fractions: Sequence[float],
    baseline: float | None = None,
    reference: ArrayLike | None = None,
) -> tuple[tuple[np.ndarray, ...], ...]:
    """Outlines where the beam crosses each fraction of its peak above the baseline.

    Parameters
    ----------
    image
        The analyzed region (camera values, as shown).
    fractions
        E.g. 0.5 (FWHM) and 0.135 (1/e²) of the peak above the baseline.
    baseline
        The level of "no beam"; None: the median of the region's border pixels, which
        also covers a dark level above the camera's zero (the region should be larger
        than the beam, as for D4σ).
    reference
        Image whose peak and border the levels come from; None: ``image`` itself.

    Returns
    -------
    tuple
        Per fraction, OpenCV contours (N x 1 x 2 int32 arrays of x, y pixel centers);
        largest first, at most ``config.MAX_CONTOURS``. Islands with fewer pixels than
        ``config.MIN_CONTOUR_PIXELS`` are left out. Empty when the peak is within
        8 noise σ (of the border) of the baseline: no beam.
    """
    return beam_contours_and_levels(image, fractions, baseline, reference)[0]


def beam_contours_and_levels(
    image: ArrayLike,
    fractions: Sequence[float],
    baseline: float | None = None,
    reference: ArrayLike | None = None,
) -> tuple[tuple[tuple[np.ndarray, ...], ...], tuple[float, ...]]:
    """`beam_contours` and the image value of each outline; no values without a beam."""
    data = np.asarray(image, dtype=np.float32)
    if min(data.shape[:2], default=0) < 3:
        return tuple(() for _ in fractions), ()
    smooth, step = _smoothed(data)
    source = smooth if reference is None else _smoothed(reference)[0]
    border = np.concatenate((source[0], source[-1], source[1:-1, 0], source[1:-1, -1]))
    if baseline is None:
        baseline = float(np.median(border))
    peak = float(source.max())
    # no beam: the peak must stand clear of the edge's noise (robust σ from the MAD);
    # float32 blurring also leaves a flat image a few ulps above its value
    noise = 1.4826 * float(np.median(np.abs(border - np.median(border))))
    if peak - baseline <= max(8 * noise, 1e-5 * max(1.0, abs(peak))):
        return tuple(() for _ in fractions), ()
    result = []
    for fraction in fractions:
        height = fraction * (peak - baseline)
        # a view of the booleans as 0/1 bytes: no copy of a large image
        mask = (smooth >= baseline + height).view(np.uint8)
        rows = mask[::16]
        edges = np.count_nonzero(rows[:, 1:] != rows[:, :-1])
        # thousands of specks would be slow to outline; a dark level clipped at 0
        # hides the noise at the border, so also count the specks themselves
        if height < 5 * noise or edges > 16 * len(rows):
            mask = cv2.medianBlur(mask, 5)
        found, _ = cv2.findContours(mask, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
        # enclosed pixels: an outline runs through the centers of the outer ones
        sizes = [
            (cv2.contourArea(contour) + cv2.arcLength(contour, True) / 2 + 1) * step**2
            for contour in found
        ]
        order = sorted(range(len(found)), key=sizes.__getitem__, reverse=True)
        smallest = config.MIN_CONTOUR_PIXELS.get(fraction, 1)
        result.append(
            tuple(
                found[i] * step
                for i in order[: config.MAX_CONTOURS]
                if sizes[i] >= smallest
            )
        )
    levels = tuple(baseline + fraction * (peak - baseline) for fraction in fractions)
    return tuple(result), levels


def draw_beam_contours(
    image: np.ndarray,
    contours: Sequence[Sequence[np.ndarray]],
    colors: Sequence[tuple[int, int, int]],
    *,
    origin: tuple[float, float] = (0.0, 0.0),
    scale: tuple[float, float] = (1.0, 1.0),
    thickness: int = 1,
) -> None:
    """Draw ``contours`` (per level, from ``beam_contours``) in ``colors``.

    ``origin`` and ``scale`` as in ``draw_size_overlays``.
    """
    offset = np.array(origin, dtype=np.float64)
    factor = np.array(scale, dtype=np.float64)
    for level, color in zip(contours, colors):
        if not level:
            continue
        shown = [
            np.round((c.reshape(-1, 2) - offset + 0.5) * factor - 0.5).astype(np.int32)
            for c in level
        ]
        rim_width = thickness + int(thickness > 1)
        for line_color, width in (((0, 0, 0), rim_width), (color, thickness)):
            cv2.polylines(image, shown, True, line_color, width, cv2.LINE_AA)


def draw_crosshairs(
    image: np.ndarray,
    points: Mapping[str, tuple[float, float]],
    styles: Mapping[str, tuple[tuple[int, int, int], int]],
    *,
    origin: tuple[float, float] = (0.0, 0.0),
    scale: tuple[float, float] = (1.0, 1.0),
    thickness: int = 1,
) -> None:
    """Lines across the whole ``image`` through each of ``points`` (frame x, y).

    ``styles`` gives each point's (RGB, dash length in px; 0 = solid). Lines get a
    black outline; ``origin`` and ``scale`` as in ``draw_size_overlays``.
    """
    height, width = image.shape[:2]
    for key, (x, y) in points.items():
        color, dash = styles[key]
        column = round((x - origin[0] + 0.5) * scale[0] - 0.5)
        row = round((y - origin[1] + 0.5) * scale[1] - 0.5)
        dash = dash * thickness
        for line_color, half in (((0, 0, 0), thickness), (color, (thickness - 1) // 2)):
            for horizontal, position, length in (
                (True, row, width),
                (False, column, height),
            ):
                along = np.arange(length)
                if dash:
                    along = along[(along // dash) % 2 == 0]
                low = max(0, position - half)
                high = min(height if horizontal else width, position + half + 1)
                if low >= high:
                    continue
                if horizontal:
                    image[low:high, along] = line_color
                else:
                    image[along, low:high] = line_color


_REDUCED_PEAK_BLUR_PX = 5.0  # from this σ on, search a reduced image first


def find_peak(image: np.ndarray, blur_px: float = 0.0) -> tuple[int, int]:
    """(x, y) of the brightest pixel, after a Gaussian blur of ``blur_px`` (σ) if > 0.

    The blur keeps a single hot pixel or noise from winning over the beam's center.
    """
    image = np.asarray(image)
    if blur_px <= 0 and image.dtype in (np.uint8, np.uint16) and image.size:
        y, x = divmod(int(np.argmax(image)), image.shape[1])
        return x, y
    data = image.astype(np.float32, copy=False)
    if blur_px > 0 and min(data.shape[:2]) > 1:
        if blur_px >= _REDUCED_PEAK_BLUR_PX and min(data.shape) > 8 * blur_px:
            return _blurred_peak(_nan_to_num(data), float(blur_px))
        data = cv2.GaussianBlur(_nan_to_num(data), (0, 0), float(blur_px))
    # argmax is far faster than nanargmax and agrees with it when it lands on a
    # finite value (it would stop at a NaN or +inf)
    index = int(np.argmax(data)) if data.size else 0
    if data.size and not np.isfinite(data.flat[index]):
        index = int(np.nanargmax(data)) if np.isfinite(data).any() else 0
    y, x = divmod(index, data.shape[1])
    return x, y


def full_to_downscaled_px(position: float, scale: float):
    """Pixel-center position in the full image -> position in the image shrunk by ``scale``.

    With area averaging, the center of full pixel 0 is not at downscaled 0: the edges line
    up, so positions map as (x + 0.5) / scale - 0.5 (plain x / scale is off by
    (scale - 1) / 2 px).
    """
    return (float(position) + 0.5) / scale - 0.5


def downscaled_to_full_px(position: float, scale: float):
    """Inverse of ``full_to_downscaled_px``."""
    return (float(position) + 0.5) * scale - 0.5


def fit_error_color(
    error_percent: float, thresholds: Iterable[float] = config.FIT_ERROR_THRESHOLDS
) -> str:
    return config.FIT_ERROR_COLORS[
        sum(error_percent >= threshold for threshold in thresholds)
    ]


@dataclass(frozen=True)
class FitSummary:
    """A Gaussian fit with optional conversion from pixels to micrometers."""

    d_short_px: float
    d_long_px: float
    angle_deg: float  # long axis, counter-clockwise from horizontal, 0-180
    center_x_px: float
    center_y_px: float
    error_percent: float
    pixel_size_um: float | None

    @classmethod
    def from_fit(cls, fit_result: Sequence[float], pixel_size_um: float | None):
        _amp, x, y, d_x, d_y, angle_rad, _offset, rel_error = fit_result
        angle_deg = float(np.degrees(angle_rad))
        if d_y > d_x:
            angle_deg += 90.0
        return cls(
            d_short_px=min(d_x, d_y),
            d_long_px=max(d_x, d_y),
            angle_deg=(-angle_deg) % 180.0,
            center_x_px=float(x),
            center_y_px=float(y),
            error_percent=rel_error * 100.0,
            pixel_size_um=pixel_size_um,
        )

    @property
    def d_short_um(self) -> float | None:
        return (
            None if self.pixel_size_um is None else self.d_short_px * self.pixel_size_um
        )

    @property
    def d_long_um(self) -> float | None:
        return (
            None if self.pixel_size_um is None else self.d_long_px * self.pixel_size_um
        )

    @property
    def d_avg_um(self) -> float | None:
        if self.pixel_size_um is None:
            return None
        return (self.d_short_px + self.d_long_px) * self.pixel_size_um / 2

    @property
    def ellipticity(self) -> float:
        """Short / long diameter (1 = round), as in ISO 11146."""
        return self.d_short_px / self.d_long_px if self.d_long_px > 0 else float("nan")

    def texts(self) -> tuple[str, str, str]:
        """Full, medium and compact fit results in the available unit."""
        scale = self.pixel_size_um if self.pixel_size_um is not None else 1.0
        unit = "µm" if self.pixel_size_um is not None else "px"
        short, long_, avg = (
            f"{v * scale:.4g}"
            for v in (
                self.d_short_px,
                self.d_long_px,
                (self.d_short_px + self.d_long_px) / 2,
            )
        )
        angle = round(self.angle_deg, 1)
        ell = f"{self.ellipticity:.2f}"
        cx, cy = round(self.center_x_px, 1), round(self.center_y_px, 1)
        err = round(self.error_percent)
        color = escape(fit_error_color(err))

        def error_html(text: str):
            return (
                f"<span style='color: {color}; font-weight: 700;'>{escape(text)}</span>"
            )

        full = (
            f"Fit Diameter (1/e\u00b2) Short|Long|Avg [{unit}]: {short} | {long_} | {avg} | "
            f"Ellipticity: {ell} | Angle: {angle}° | Center x|y [px]: {cx} | {cy} | "
            f"{error_html(f'{err}% error')}"
        )
        medium = (
            f"<b>Fit 1/e²</b> · Short {short} / Long {long_} / Avg {avg} {unit}"
            f" · {error_html(f'{err}% error')}"
        )
        compact = f"<b>Fit 1/e²</b> · {short} × {long_} {unit} (avg {avg})"
        return full, medium, compact

    def plain_text(self) -> str:
        return strip_html(self.texts()[0])


def draw_fit_guides(
    image: np.ndarray,
    x: float,
    y: float,
    d_x: float,
    d_y: float,
    angle: float,
    *,
    minor: bool,
    major: bool,
    center: bool,
    thickness: int = 1,
    center_radius: int = 7,
) -> None:
    """Draw optional principal axes outside the center circle, plus its optional rim."""
    from math import cos, sin

    # a diverging fit (huge or non-finite values) can't be drawn: OpenCV needs int32
    limit = 4 * max(image.shape[:2])
    values = (x, y, d_x, d_y, angle)
    if not all(isfinite(v) for v in values) or max(abs(x), abs(y)) > limit:
        return
    d_x, d_y = min(d_x, 4 * limit), min(d_y, 4 * limit)
    vx, vy = cos(angle), sin(angle)
    axes = [(d_x, vx, vy), (d_y, -vy, vx)]
    if d_x > d_y:
        axes.reverse()
    lines = [
        (diameter / 2, dx, dy)
        for enabled, (diameter, dx, dy) in zip((minor, major), axes)
        if enabled and diameter / 2 > center_radius
    ]
    point = (round(x), round(y))
    if lines:
        cx, cy = point
        h, w = image.shape[:2]
        x1, x2 = max(0, cx - center_radius), min(w, cx + center_radius + 1)
        y1, y2 = max(0, cy - center_radius), min(h, cy + center_radius + 1)
        restore_center = None
        if x1 < x2 and y1 < y2:
            ys, xs = np.ogrid[y1:y2, x1:x2]
            inside = (xs - cx) ** 2 + (ys - cy) ** 2 < center_radius**2
            center_patch = image[y1:y2, x1:x2]
            restore_center = (center_patch, inside, center_patch[inside])
        for half_width, dx, dy in lines:
            for side in (-1, 1):
                start = (
                    round(x + side * center_radius * dx),
                    round(y + side * center_radius * dy),
                )
                end = (
                    round(x + side * half_width * dx),
                    round(y + side * half_width * dy),
                )
                cv2.line(image, start, end, (0, 0, 0), thickness + 2)
                cv2.line(image, start, end, (255, 255, 255), thickness)
        # Round line caps can cross the circle edge, especially for thicker ROI strokes.
        if restore_center is not None:
            center_patch, inside, original = restore_center
            center_patch[inside] = original
    if center:
        cv2.circle(image, point, center_radius, (0, 0, 0), thickness + 2)
        cv2.circle(image, point, center_radius, (255, 255, 255), thickness)


def draw_size_overlays(
    image: np.ndarray,
    sizes: Mapping[str, float],
    *,
    d4s: bool,
    d80: bool,
    origin: tuple[float, float] = (0.0, 0.0),
    scale: tuple[float, float] = (1.0, 1.0),
    thickness: int = 1,
) -> None:
    """Draw the D4σ ellipse with its centroid and the D80 circle from ``sizes``.

    Parameters
    ----------
    image
        RGB image drawn into.
    sizes
        From the metrics loop: "d4s_*" and "d80_*" keys; missing ones are skipped.
    d4s, d80
        Which overlays to draw.
    origin, scale
        Frame pixel shown at the image's top left, and image pixels per frame pixel
        (x, y); the defaults draw onto the full frame.
    thickness
        Line width in image pixels.
    """

    def to_image(x: float, y: float) -> tuple[int, int]:
        return (
            round((x - origin[0] + 0.5) * scale[0] - 0.5),
            round((y - origin[1] + 0.5) * scale[1] - 0.5),
        )

    size_scale = min(scale)
    limit = 4 * max(image.shape[:2])  # OpenCV needs int32 coordinates
    if d4s and {"d4s_cx", "d4s_cy", "d4s_minor_px", "d4s_major_px"} <= sizes.keys():
        center = to_image(sizes["d4s_cx"], sizes["d4s_cy"])
        axes = (
            round(sizes["d4s_major_px"] * size_scale / 2),
            round(sizes["d4s_minor_px"] * size_scale / 2),
        )
        if max(*map(abs, center), *axes) < limit:
            # d4s_angle_deg is counter-clockwise; OpenCV turns clockwise (y down)
            angle = -sizes.get("d4s_angle_deg", 0.0)
            arm = max(4, 3 * thickness)
            for color, width in (
                ((0, 0, 0), thickness + 2),
                (config.D4S_OVERLAY_COLOR, thickness),
            ):
                cv2.ellipse(image, center, axes, angle, 0, 360, color, width)
                cv2.drawMarker(image, center, color, cv2.MARKER_CROSS, 2 * arm, width)
    if d80 and {"d80_cx", "d80_cy", "d80_px"} <= sizes.keys():
        center = to_image(sizes["d80_cx"], sizes["d80_cy"])
        radius = round(sizes["d80_px"] * size_scale / 2)
        if max(*map(abs, center), radius) < limit:
            for color, width in (
                ((0, 0, 0), thickness + 2),
                (config.D80_OVERLAY_COLOR, thickness),
            ):
                cv2.circle(image, center, radius, color, width)


def gaussian_image(
    fit_result: Sequence[float], x0: int, y0: int, width: int, height: int
) -> np.ndarray:
    """The fitted model on the pixel grid of a crop starting at (x0, y0)."""
    amp, x, y, d_x, d_y, angle_rad, offset, _err = fit_result
    yy, xx = np.mgrid[y0 : y0 + height, x0 : x0 + width].astype(np.float64)
    c, s = np.cos(angle_rad), np.sin(angle_rad)
    xp = c * (xx - x) + s * (yy - y)
    yp = -s * (xx - x) + c * (yy - y)
    return amp * np.exp(-8.0 * ((xp / d_x) ** 2 + (yp / d_y) ** 2)) + offset


def strip_html(text: object) -> str:
    import re

    return re.sub(r"<[^>]*>", "", str(text or ""))


def average_frames(frames: Sequence[np.ndarray]):
    """Return a copy for one frame or the float32 mean of several frames."""
    average = FrameAccumulator(len(frames))
    for frame in frames:
        if not average.add(frame, ()):
            raise ValueError("Frame shapes changed during averaging")
    return average.finish()[0]


def draw_text_box_multiline(
    image: np.ndarray,
    text: object,
    origin: tuple[int, int] = (10, 10),
    font: int = cv2.FONT_HERSHEY_SIMPLEX,
    font_scale: float = 0.8,
    thickness: int = 2,
    text_color: _RGB = (255, 255, 255),
    bg_color: _RGB = (0, 0, 0),
    pad: int = 4,
    line_gap: int = 3,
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


def valid_fit_geometry(
    shape: Sequence[int], x: float, y: float, ax: float, ay: float, angle: float
) -> bool:
    """Keep subpixel and extreme fits out of OpenCV's integer drawing routines."""
    limit = min(8 * max(shape[:2]), 2**28)
    return (
        isfinite(angle)
        and abs(angle) < 2**30
        and abs(x) <= limit
        and abs(y) <= limit
        and 0.5 <= ax <= limit
        and 0.5 <= ay <= limit
    )


def overlay_thickness(shape: Sequence[int], double_from: float) -> int:
    """Line width for an image of ``shape``, in proportion to its shorter side.

    It becomes 2 at a shorter side of ``double_from`` pixels; 0 keeps it at 1.
    """
    if double_from <= 0:
        return 1
    return max(1, round(1.5 * min(shape[:2]) / double_from))


def draw_fit_ellipse(
    image: np.ndarray,
    center_x: float,
    center_y: float,
    axis_x: float,
    axis_y: float,
    angle_deg: float,
    colors: tuple[_RGB, _RGB],
    *,
    thickness: int = 1,
    dash_px: float | None = None,
) -> None:
    """Anti-aliased ellipse: a solid ``colors[0]`` rim under ``colors[1]`` dashes.

    ``axis_x``/``axis_y`` are semi-axes and the center is in pixel coordinates
    (subpixel). ``dash_px`` is the dash length along the outline, default
    6 × ``thickness``. Invalid or extreme geometry draws nothing.
    """
    if not valid_fit_geometry(
        image.shape, center_x, center_y, axis_x, axis_y, angle_deg
    ):
        return
    shift = 4  # OpenCV fixed point: 1/16 px
    count = int(np.clip(np.pi * max(axis_x, axis_y), 64, 8192))
    t = np.linspace(0.0, 2 * np.pi, count + 1)
    angle = np.radians(angle_deg)
    ex, ey = axis_x * np.cos(t), axis_y * np.sin(t)
    xs = center_x + ex * np.cos(angle) - ey * np.sin(angle)
    ys = center_y + ex * np.sin(angle) + ey * np.cos(angle)
    points = np.round(np.column_stack((xs, ys)) * (1 << shift)).astype(np.int32)
    width = max(1, thickness)
    rim_width = width + int(width > 1)
    cv2.polylines(image, [points[:-1]], True, colors[0], rim_width, cv2.LINE_AA, shift)
    dash = float(dash_px) if dash_px else 6.0 * width
    along = np.concatenate(([0.0], np.cumsum(np.hypot(np.diff(xs), np.diff(ys)))))
    on = (along // dash) % 2 == 0
    # each run of "on" points is one dash
    edges = np.flatnonzero(np.diff(on.astype(np.int8))) + 1
    dashes = [
        points[run]
        for run in np.split(np.arange(points.shape[0]), edges)
        if run.size > 1 and on[run[0]]
    ]
    if dashes:
        cv2.polylines(image, dashes, False, colors[1], width, cv2.LINE_AA, shift)


def invert_marker_inplace(
    image: np.ndarray,
    center_x: float,
    center_y: float,
    half_size: float,
    thickness: float = 1,
    line_type: int = cv2.LINE_8,
    supersample_factor: int = 1,
    *,
    circle: bool = False,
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

    mask = np.zeros((h, w), dtype=np.uint8)
    if circle:
        cv2.circle(
            mask, (round(cx), round(cy)), round(half), 255, thickness_i, line_type
        )
    else:
        left, right = round(cx - half), round(cx + half)
        top, bottom = round(cy - half), round(cy + half)
        cv2.line(mask, (left, top), (right, bottom), 255, thickness_i, line_type)
        cv2.line(mask, (left, bottom), (right, top), 255, thickness_i, line_type)

    valid = mask > 0
    if not np.any(valid):
        return
    image[valid] = 255 - image[valid]


def draw_grid_lines_inplace(
    image: np.ndarray,
    line_count: float | str = 0,
    color: _RGB = (170, 170, 170),
    alpha: float = 0.35,
):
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

_lut_cache: dict[str, np.ndarray] = {}
#: The colors every start needs, without importing matplotlib (about 0.3 s) for them.
_START_COLORS: dict[str, _RGB] = {
    "black": (0, 0, 0),
    "gray": (128, 128, 128),
    "white": (255, 255, 255),
}


def _smoothed(image: ArrayLike) -> tuple[np.ndarray, int]:
    """``image`` blurred by σ = 1 px and the pixels per result pixel (1 or 2).

    The blur keeps one-pixel noise from making ragged contours.
    """
    data = _nan_to_num(np.asarray(image, dtype=np.float32))
    if data.size < config.CONTOUR_HALF_RESOLUTION_PIXELS:
        return cv2.GaussianBlur(data, (0, 0), 1.0), 1
    height, width = data.shape
    halved = cv2.resize(
        data[: height // 2 * 2, : width // 2 * 2],
        (width // 2, height // 2),
        interpolation=cv2.INTER_AREA,
    )
    # averaging 2 x 2 pixels blurs by σ² = 1/4 px²; the rest of 1 px² in halved pixels
    return cv2.GaussianBlur(halved, (0, 0), 0.75**0.5 / 2), 2


def _blurred_peak(data: np.ndarray, sigma: float) -> tuple[int, int]:
    """(x, y) of the maximum after a wide blur, which costs far more than finding it.

    A reduced image tells where the maximum is; only its surroundings get the full blur.
    """
    factor = int(sigma / 2.5)  # still well sampled after the blur
    height, width = data.shape
    small = cv2.resize(
        data, (width // factor, height // factor), interpolation=cv2.INTER_AREA
    )
    scale_x, scale_y = width / small.shape[1], height / small.shape[0]
    small = cv2.GaussianBlur(
        small, (0, 0), sigmaX=sigma / scale_x, sigmaY=sigma / scale_y
    )
    row, col = divmod(int(np.argmax(small)), small.shape[1])
    x, y = int((col + 0.5) * scale_x), int((row + 0.5) * scale_y)
    search = 2 * factor
    margin = search + int(np.ceil(4 * sigma)) + 2  # the blur kernel reaches 4 σ
    left, top = max(0, x - margin), max(0, y - margin)
    part = cv2.GaussianBlur(
        data[top : y + margin + 1, left : x + margin + 1], (0, 0), sigma
    )
    x1, y1 = max(0, x - search), max(0, y - search)
    part = part[y1 - top : y + search + 1 - top, x1 - left : x + search + 1 - left]
    row, col = divmod(int(np.argmax(part)), part.shape[1])
    return x1 + col, y1 + row


def _palette_indices(
    pixels: np.ndarray, limits: tuple[float, float], colormap: str, log_scale: bool
) -> np.ndarray:
    """uint8 indices of the pixels' colors in ``colormap_lut(colormap)``."""
    vmin, vmax = limits
    # float32 + a precomputed RGB lookup table: about 2x faster than float64 plus an
    # extra BGR->RGB conversion (matters for large machine vision sensors). Blocks of
    # rows stay in the processor cache, which halves the time again.
    indices = np.empty(pixels.shape, dtype=np.uint8)
    for start in range(0, len(pixels), _COLOR_BLOCK_ROWS):
        rows = slice(start, start + _COLOR_BLOCK_ROWS)
        scaled = pixels[rows].astype(np.float32, copy=False) - np.float32(vmin)
        scaled *= np.float32(255.0 / (vmax - vmin))
        np.clip(scaled, 0.0, 255.0, out=scaled)
        if log_scale:
            log_color_levels(scaled)
        indices[rows] = colormap_indices(scaled, colormap)
    return indices


def _nan_to_num(data: np.ndarray) -> np.ndarray:
    """``np.nan_to_num(data)``, returning ``data`` itself when all values are finite."""
    # a NaN or inf makes the sum non-finite; a sum that overflows only takes the
    # slower path, which gives the same result. Much cheaper than nan_to_num's copy.
    if np.isfinite(data.sum()):
        return data
    return np.nan_to_num(data)
