"""Full-frame comparisons of saved camera measurements."""

import math
from dataclasses import dataclass

import cv2
import numpy as np
from src.analysis.m2 import aperture_notes
from src.analysis.second_moments import SecondMoments, second_moment_widths
from src.core.diff_reference import DiffFrame, comparison_planes


@dataclass(frozen=True)
class Comparison:
    reference: np.ndarray
    current: np.ndarray
    difference: np.ndarray
    rows: list[tuple[str, float, float, float, str]]
    warnings: list[str]
    basis: str
    normalized: bool
    translation: tuple[float, float] | None


def compare_measurements(
    reference: DiffFrame, current: DiffFrame, *, normalized: bool, register: bool
) -> Comparison:
    """Compare two saved measurements in the current image coordinate system.

    Parameters
    ----------
    reference
        First measurement, the baseline for changes.
    current
        Second measurement, measured before optional translation.
    normalized
        Divide each image by its positive peak after removing configured zero.
    register
        Translate the current image to match the reference centroid for plots only.
    """
    if not (
        (reference.corrected is not None and current.corrected is not None)
        or (reference.raw is not None and current.raw is not None)
    ):
        raise ValueError(
            "Both files must contain raw planes or both must contain corrected planes."
        )
    a, b, basis = comparison_planes(current, reference)
    corrected = reference.corrected is not None and current.corrected is not None
    warnings = _conditions(reference, current)
    if (reference.corrected is None) != (current.corrected is None):
        warnings.append(
            "Only one file has a corrected plane. Using raw counts for both."
        )
    first = _moments(a, "Reference", warnings)
    second = _moments(b, "Current", warnings)
    pitch = _number(reference.info.get("pixel_size_um"))
    if (
        pitch is None
        or pitch <= 0
        or pitch != _number(current.info.get("pixel_size_um"))
    ):
        pitch = None
        warnings.append("No common pixel calibration. Distances are in pixels.")
    unit = "µm" if pitch else "px"
    scale = pitch or 1.0
    rows = []
    for label, x, y in (
        ("D4σ major", first.d_major, second.d_major),
        ("D4σ minor", first.d_minor, second.d_minor),
    ):
        rows.append((f"{label} [{unit}]", x * scale, y * scale, 100 * (y / x - 1), "%"))
    ratio_a = first.d_minor / first.d_major
    ratio_b = second.d_minor / second.d_major
    rows.append(("Ellipticity", ratio_a, ratio_b, ratio_b - ratio_a, ""))
    for label, x, y in (
        ("Center X", first.center_x, second.center_x),
        ("Center Y", first.center_y, second.center_y),
    ):
        rows.append((f"{label} [{unit}]", x * scale, y * scale, (y - x) * scale, unit))
    left = _signal(a, reference, normalized, corrected)
    right = _signal(b, current, normalized, corrected)
    translation = None
    if register:
        translation = (
            first.center_x - second.center_x,
            first.center_y - second.center_y,
        )
        dx, dy = translation
        h, w = right.shape
        right = cv2.warpAffine(
            right,
            np.array([[1.0, 0.0, dx], [0.0, 1.0, dy]]),
            (w, h),
            flags=cv2.INTER_LINEAR,
            borderMode=cv2.BORDER_REPLICATE,
        )
        # Exclude non-overlap, including fractional edge samples, from both profiles.
        cols = np.arange(w) - dx
        lines = np.arange(h) - dy
        right[:, (cols < 0) | (cols > w - 1)] = np.nan
        right[(lines < 0) | (lines > h - 1), :] = np.nan
        left = left.copy()
        left[~np.isfinite(right)] = np.nan
        if not np.isfinite(right).any():
            raise ValueError("The images have no common area after translation.")
    return Comparison(
        left, right, right - left, rows, warnings, basis, normalized, translation
    )


# --- Private helpers ---


def _moments(image: np.ndarray, name: str, warnings: list[str]) -> SecondMoments:
    moments = second_moment_widths(image)
    if (
        moments is None
        or not math.isfinite(moments.d_major)
        or not 0 < moments.d_minor <= moments.d_major
    ):
        raise ValueError(f"{name} has no measurable two-dimensional beam.")
    warnings.extend(f"{name} — {note}" for note in aperture_notes(moments, image.shape))
    return moments


def _number(value: object) -> float | None:
    if (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
    ):
        return float(value)
    return None


def _signal(
    plane: np.ndarray, frame: DiffFrame, normalized: bool, corrected: bool
) -> np.ndarray:
    values = plane.astype(np.float64, copy=False)
    if not normalized:
        return values
    zero = 0.0 if corrected else _number(frame.info.get("power_zero_level")) or 0.0
    peak = float(values.max()) - zero
    if peak <= 0:
        raise ValueError(
            "Peak normalization requires positive signal above zero in both images."
        )
    return (values - zero) / peak


def _conditions(reference: DiffFrame, current: DiffFrame) -> list[str]:
    warnings = []
    missing = []
    for key, label in (
        ("camera", "Camera"),
        ("exposure", "Exposure"),
        ("exposure_unit", "Exposure unit"),
        ("gain", "Gain"),
        ("gain_unit", "Gain unit"),
        ("pixel_size_um", "Pixel size"),
        ("magnification", "Magnification"),
        ("power_zero_level", "Signal zero"),
        ("power_full_scale", "Full scale"),
        ("camera_average_frames", "Camera averaging"),
        ("averaged_frames", "Capture averaging"),
        ("dead_pixel_correction", "Dead pixel correction"),
        ("two_photon_correction", "Two-photon setting"),
        ("roi_rect", "Saved ROI"),
    ):
        x, y = reference.info.get(key), current.info.get(key)
        if x != y:
            warnings.append(f"{label} differs ({x} → {y}).")
        if (x is None or y is None) and key in (
            "camera",
            "exposure",
            "gain",
            "pixel_size_um",
            "magnification",
            "power_zero_level",
            "power_full_scale",
        ):
            missing.append(label.lower())
    if missing:
        warnings.append("Unverified settings — " + ", ".join(missing) + ".")
    rotations = [_number(f.info.get("rotation_deg")) for f in (reference, current)]
    if any(angle is None or angle % 90 for angle in rotations) or any(
        not isinstance(f.info.get("mirror"), bool) for f in (reference, current)
    ):
        warnings.append(
            "Orientation incomplete. Check rotation and mirroring before comparison."
        )
    elif any(reference.info[k] != current.info[k] for k in ("rotation_deg", "mirror")):
        warnings.append("Reference reoriented to match the current image.")
    for name, frame in (("Reference", reference), ("Current", current)):
        full = _number(frame.info.get("power_full_scale"))
        if full is not None and frame.raw is not None and frame.raw.max() >= full:
            warnings.append(f"{name} reaches the configured full scale.")
        if frame.info.get("quality_flags"):
            warnings.append(
                f"{name} contains saved quality warnings. Review the metadata."
            )
    return warnings
