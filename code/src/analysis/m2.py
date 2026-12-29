"""Beam quality M² from a caustic: beam diameters measured at several positions z.

ISO 11146: fit d(z)² = a + b z + c z² to the D4σ diameters, then
z0 = -b / 2c, d0 = sqrt(a - b² / 4c), Θ = sqrt(c), M² = π d0 Θ / 4λ, zR = d0 / Θ.
"""

import csv
import math
from collections.abc import Sequence
from dataclasses import asdict, dataclass, fields
from pathlib import Path

import numpy as np
from numpy.typing import ArrayLike
from src.analysis.second_moments import SecondMoments
from src.outputs import staged_outputs

#: ISO 11146 asks for at least this many positions, half of them within one Rayleigh
#: length of the waist and half beyond two Rayleigh lengths.
ISO_MIN_POINTS = 10
#: ISO 11146 integrates over 3 beam diameters around the centroid.
APERTURE_DIAMETERS = 3.0
#: axis names in image mode
IMAGE_AXES = ("Horizontal", "Vertical")
#: a point counts as elliptical (its own axis angle is meaningful) above this ratio
ELLIPTICAL_RATIO = 1.1
#: principal axes rotating more than this along z: general astigmatism
AXIS_TWIST_WARNING_DEG = 10.0


@dataclass(frozen=True)
class M2Point:
    """One measured position. Diameters in pixels; µm needs ``pixel_size_um``."""

    z_mm: float
    d_x_px: float
    d_y_px: float
    pixel_size_um: float | None
    image: str = ""  # saved snapshot, empty if none
    rotation_deg: int = 0  # image orientation the diameters refer to
    mirror: bool = False
    notes: str = ""  # warnings about this point, "; "-separated
    d_major_px: float | None = None  # D4σ along the beam's principal axes
    d_minor_px: float | None = None
    angle_deg: float | None = None  # major axis, counter-clockwise from horizontal
    exposure: float | None = None
    exposure_unit: str = ""
    gain: float | None = None
    gain_unit: str = ""
    roi: str = ""  # "x y w h" of the analyzed region, empty for the full image
    background_subtracted: bool | None = None
    raw_peak_percent: float | None = None

    @property
    def d_x_um(self) -> float:
        return self.d_x_px * self.pixel_size_um if self.pixel_size_um else np.nan

    @property
    def d_y_um(self) -> float:
        return self.d_y_px * self.pixel_size_um if self.pixel_size_um else np.nan


@dataclass(frozen=True)
class CausticFit:
    """Result of the hyperbola fit along one axis."""

    m2: float
    waist_diameter_um: float
    waist_position_mm: float
    rayleigh_length_mm: float
    divergence_mrad: float  # full far-field angle
    coefficients: tuple[float, float, float]  # a [µm²], b [µm²/mm], c [µm²/mm²]
    # 1σ from the fit covariance; NaN with only 3 positions
    m2_sigma: float = math.nan
    waist_diameter_sigma_um: float = math.nan
    waist_position_sigma_mm: float = math.nan

    def diameter_um(self, z_mm: ArrayLike) -> np.ndarray:
        """Fitted diameter at ``z_mm``."""
        # not from a + b z + c z²: far from z = 0 its terms cancel and lose precision
        distance = np.asarray(z_mm, dtype=np.float64) - self.waist_position_mm
        return np.hypot(self.waist_diameter_um, self.divergence_mrad * distance)

    def coverage(self, z_mm: ArrayLike) -> tuple[int, int]:
        """Positions within one Rayleigh length of the waist and beyond two."""
        distance = np.abs(_positions(z_mm) - self.waist_position_mm)
        z_r = self.rayleigh_length_mm
        return int((distance <= z_r).sum()), int((distance >= 2 * z_r).sum())

    def coverage_advice(self, z_mm: ArrayLike) -> str | None:
        """What ISO 11146 still lacks, e.g. "3 more beyond 2 zR (z ≤ ... or ≥ ...)"."""
        near, far = self.coverage(z_mm)
        need = ISO_MIN_POINTS // 2
        z0, z_r = self.waist_position_mm, self.rayleigh_length_mm
        parts = []
        if near < need:
            parts.append(
                f"{need - near} more within zR ({z0 - z_r:.4g} … {z0 + z_r:.4g} mm)"
            )
        if far < need:
            parts.append(
                f"{need - far} more beyond 2 zR "
                f"(≤ {z0 - 2 * z_r:.4g} or ≥ {z0 + 2 * z_r:.4g} mm)"
            )
        return "need " + " and ".join(parts) if parts else None


def fit_caustic(
    z_mm: ArrayLike, d_um: ArrayLike, wavelength_nm: float
) -> CausticFit | None:
    """Fit d² = a + b z + c z² (ISO 11146) and derive M², waist and Rayleigh length.

    Parameters
    ----------
    z_mm
        Positions along the beam [mm].
    d_um
        Beam diameters (D4σ) at those positions [µm]; non-finite values are skipped.
    wavelength_nm
        Wavelength [nm].

    Returns
    -------
    CausticFit or None
        ``None`` for fewer than 3 distinct positions or a curve without a minimum.
    """
    z = np.asarray(z_mm, dtype=np.float64)
    d = np.asarray(d_um, dtype=np.float64)
    valid = np.isfinite(z) & np.isfinite(d) & (d > 0)
    z, d = z[valid], d[valid]
    if np.unique(z).size < 3 or not wavelength_nm > 0:
        return None
    # fit over u = (z - center) / scale in -1..1: at z far from 0 the columns 1, z, z²
    # are almost parallel and the fit fails
    center = z.mean()
    scale = np.abs(z - center).max()
    u = (z - center) / scale
    design = np.column_stack((np.ones_like(u), u, u * u))
    (a, b, c), *_ = np.linalg.lstsq(design, d * d, rcond=None)
    s = a * c - b * b / 4  # (d0 Θ scale)², > 0 for a real waist
    if c <= 1e-12 * (d * d).max() or s <= 0:  # a constant width leaves rounding errors
        return None
    z0 = center - scale * b / (2 * c)  # mm
    d0 = np.sqrt(s / c)  # µm
    theta = np.sqrt(c) / scale  # µm/mm = mrad
    # d0 [µm] * Θ [mrad = 1e-3 rad] / λ [µm]
    k = np.pi * 1e-3 / (4 * wavelength_nm * 1e-3) / scale
    m2 = k * np.sqrt(s)  # d0 Θ = sqrt(s) / scale
    sigmas = [math.nan] * 3
    if len(z) > 3:
        residual = d * d - design @ (a, b, c)
        inverse = np.linalg.pinv(design.T @ design)
        # HC3 covariance: the d² errors grow with d, so one common variance (the
        # textbook formula) overstates the far field and understates the waist
        leverage = np.einsum("ij,jk,ik->i", design, inverse, design)
        weights = (residual / np.maximum(1 - leverage, 0.05)) ** 2
        cov = inverse @ (design.T * weights) @ design @ inverse
        root = np.sqrt(s)
        gradients = (
            (k * c / (2 * root), -k * b / (4 * root), k * a / (2 * root)),  # M²
            (1 / (2 * d0), -b / (4 * c * d0), b * b / (8 * c * c * d0)),  # d0
            (0.0, -scale / (2 * c), scale * b / (2 * c * c)),  # z0
        )
        sigmas = [
            float(np.sqrt(max(g @ cov @ g, 0.0))) for g in map(np.array, gradients)
        ]
    slope, curvature = b / scale, c / scale**2  # at the center, in µm²/mm and µm²/mm²
    return CausticFit(
        m2=float(m2),
        waist_diameter_um=float(d0),
        waist_position_mm=float(z0),
        rayleigh_length_mm=float(d0 / theta),
        divergence_mrad=float(theta),
        coefficients=(
            float(a - slope * center + curvature * center**2),
            float(slope - 2 * curvature * center),
            float(curvature),
        ),
        m2_sigma=sigmas[0],
        waist_diameter_sigma_um=sigmas[1],
        waist_position_sigma_mm=sigmas[2],
    )


def outlier_notes(
    fits: dict[str, CausticFit | None],
    z_mm: ArrayLike,
    diameters: dict[str, np.ndarray],
    wavelength_nm: float,
) -> list[str]:
    """Points far off the curve fitted to all other points (needs 5+ points)."""
    z = np.asarray(z_mm, dtype=np.float64)
    notes = []
    for axis, fit in fits.items():
        d = np.asarray(diameters[axis], dtype=np.float64)
        if fit is None or len(z) < 5:
            continue
        for i in range(len(z)):
            others = np.arange(len(z)) != i
            rest = fit_caustic(z[others], d[others], wavelength_nm)
            if rest is None:
                continue
            spread = d[others] - rest.diameter_um(z[others])
            sigma = np.sqrt(spread @ spread / max(others.sum() - 3, 1))
            off = d[i] - float(rest.diameter_um(z[i]))
            if abs(off) > max(4 * sigma, 0.02 * d[i]):
                notes.append(
                    f"{axis}: point at {z[i]:g} mm is {off:+.3g} µm off the curve of the "
                    "others: check it"
                )
    return notes


def beam_axis_angle(points: Sequence[M2Point]) -> float | None:
    """Common principal-axis angle [°] of the elliptical points, None if all round.

    Axis angles repeat every 180°, so the mean uses doubled angles, weighted by how
    elliptical each point is.
    """
    total = 0j
    for p in points:
        if p.d_major_px and p.d_minor_px is not None and p.angle_deg is not None:
            weight = (p.d_major_px**2 - p.d_minor_px**2) / (
                p.d_major_px**2 + p.d_minor_px**2
            )
            total += weight * np.exp(2j * np.deg2rad(p.angle_deg))
    if abs(total) < 1e-9:
        return None
    return float(np.rad2deg(np.angle(total) / 2))


def diameters_along(point: M2Point, angle_deg: float) -> tuple[float, float]:
    """D4σ [px] along ``angle_deg`` and perpendicular to it (NaN without moments)."""
    if point.d_major_px is None or point.d_minor_px is None or point.angle_deg is None:
        return math.nan, math.nan
    delta = np.deg2rad(angle_deg - point.angle_deg)
    major, minor = point.d_major_px**2, point.d_minor_px**2
    cos2, sin2 = np.cos(delta) ** 2, np.sin(delta) ** 2
    return float(np.sqrt(major * cos2 + minor * sin2)), float(
        np.sqrt(major * sin2 + minor * cos2)
    )


def axis_twist_deg(points: Sequence[M2Point], angle_deg: float) -> float:
    """Largest deviation of an elliptical point's axes from ``angle_deg`` (mod 90°)."""
    deviations = [
        abs((p.angle_deg - angle_deg + 45) % 90 - 45)
        for p in points
        if p.d_major_px
        and p.d_minor_px
        and p.angle_deg is not None
        and p.d_major_px > ELLIPTICAL_RATIO * p.d_minor_px
    ]
    return max(deviations, default=0.0)


def aperture_notes(moments: SecondMoments, shape: tuple[int, ...]) -> list[str]:
    """Warnings when the ISO integration area (3 diameters) leaves the analyzed crop."""
    height, width = shape[:2]
    notes = []
    for name, center, diameter, size in (
        ("horizontal", moments.center_x, moments.d_x, width),
        ("vertical", moments.center_y, moments.d_y, height),
    ):
        half = 0.5 * APERTURE_DIAMETERS * diameter
        if center - half < -0.5 or center + half > size - 0.5:
            notes.append(f"ROI/image narrower than 3 beam diameters ({name})")
    return notes


def save_csv(
    path: Path,
    points: Sequence[M2Point],
    fits: dict[str, CausticFit | None],
    wavelength_nm: float,
    *,
    beam_axes: bool | None = None,
) -> Path:
    """Points and fit results as two CSV files (``path`` and ``path``_fit.csv)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fit_path = path.with_name(path.stem + "_fit.csv")
    with staged_outputs(path, fit_path) as (samples, companion):
        with samples.open("w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow(["z_mm", "d_x_um", "d_y_um", *_POINT_FIELDS[1:]])
            for p in points:
                writer.writerow(
                    [
                        p.z_mm,
                        p.d_x_um,
                        p.d_y_um,
                        *(getattr(p, n) for n in _POINT_FIELDS[1:]),
                    ]
                )
        with companion.open("w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            names = [
                name
                for name in CausticFit.__dataclass_fields__
                if name != "coefficients"
            ]
            writer.writerow(
                [
                    "axis",
                    "wavelength_nm",
                    *names,
                    "a_um2",
                    "b_um2_per_mm",
                    "c_um2_per_mm2",
                    "beam_axes",
                ]
            )
            for axis, fit in fits.items():
                if fit is None:
                    writer.writerow(
                        [axis, wavelength_nm, *([""] * (len(names) + 3)), beam_axes]
                    )
                    continue
                values = asdict(fit)
                writer.writerow(
                    [
                        axis,
                        wavelength_nm,
                        *(values[n] for n in names),
                        *fit.coefficients,
                        beam_axes,
                    ]
                )
    return path


def load_csv(path: Path) -> tuple[list[M2Point], float | None]:
    """Points from a file written by :func:`save_csv` and its wavelength, if stored.

    Excel may have saved it again, also with semicolons and decimal commas.

    Raises
    ------
    ValueError
        If the file has no ``z_mm``, ``d_x_px`` or ``d_y_px`` column.
    """
    columns, rows = _read_table(path)
    if not {"z_mm", "d_x_px", "d_y_px"} <= columns:
        raise ValueError(f"{path.name} is not an M² point file")
    points = [
        M2Point(
            z_mm=_number(row["z_mm"]),
            d_x_px=_number(row["d_x_px"]),
            d_y_px=_number(row["d_y_px"]),
            pixel_size_um=_number(row["pixel_size_um"])
            if row.get("pixel_size_um")
            else None,
            image=row.get("image") or "",
            rotation_deg=int(_number(row.get("rotation_deg") or "0")),
            mirror=_bool_or_none(row.get("mirror")) or False,
            notes=row.get("notes") or "",
            d_major_px=_float_or_none(row.get("d_major_px")),
            d_minor_px=_float_or_none(row.get("d_minor_px")),
            angle_deg=_float_or_none(row.get("angle_deg")),
            exposure=_float_or_none(row.get("exposure")),
            exposure_unit=row.get("exposure_unit") or "",
            gain=_float_or_none(row.get("gain")),
            gain_unit=row.get("gain_unit") or "",
            roi=row.get("roi") or "",
            raw_peak_percent=_float_or_none(row.get("raw_peak_percent")),
            background_subtracted=_bool_or_none(row.get("background_subtracted")),
        )
        for row in rows
    ]
    wavelength = None
    fit_path = path.with_name(path.stem + "_fit.csv")
    if fit_path.exists():
        for row in _read_table(fit_path)[1]:
            if row.get("wavelength_nm"):
                wavelength = _number(row["wavelength_nm"])
                break
    return points, wavelength


def saved_beam_axes(path: Path) -> bool | None:
    """Read the selected mode or infer it from older fit axis names."""
    fit_path = path.with_name(path.stem + "_fit.csv")
    if not fit_path.exists():
        return None
    _columns, rows = _read_table(fit_path)
    if not rows:
        return None
    row = rows[0]
    if row.get("beam_axes"):
        return _bool_or_none(row["beam_axes"])
    axis = row.get("axis", "")
    return axis.startswith("Axis ") if axis else None


def results_text(
    fits: dict[str, CausticFit | None],
    z_mm: ArrayLike,
    points: int,
    diameters: dict[str, np.ndarray] | None = None,
) -> str:
    """Fixed-width table of the fit results with ISO 11146 coverage hints."""
    header = (
        f"{'':12} {'M²':>13} {'d0 [µm]':>9} {'z0 [mm]':>9} {'zR [mm]':>9} "
        f"{'Θ [mrad]':>9} {'≤zR/≥2zR':>9}"
    )
    z = np.asarray(z_mm, dtype=np.float64)
    valid = np.isfinite(z)
    if diameters:
        for widths in diameters.values():
            valid &= np.isfinite(widths) & (widths > 0)
    positions = _positions(z[valid]).size
    lines = [f"{points} measurements at {positions} positions", header]
    problems = []
    for axis, fit in fits.items():
        if fit is None:
            lines.append(f"{axis:12} {'-':>13}")
            continue
        axis_z = z
        if diameters is not None and axis in diameters:
            widths = diameters[axis]
            axis_z = z[np.isfinite(widths) & (widths > 0)]
        near, far = fit.coverage(axis_z)
        m2 = f"{fit.m2:.3f}"
        if np.isfinite(fit.m2_sigma):
            m2 += f" ± {fit.m2_sigma:.3f}"
        lines.append(
            f"{axis:12} {m2:>13} {fit.waist_diameter_um:9.4g} "
            f"{fit.waist_position_mm:9.4g} {fit.rayleigh_length_mm:9.4g} "
            f"{fit.divergence_mrad:9.4g} {f'{near}/{far}':>9}"
        )
        if fit.m2 < 1:
            problems.append(f"{axis} M² < 1 is impossible: check the data")
        advice = fit.coverage_advice(axis_z)
        if advice:
            problems.append(f"{axis} (ISO 11146): {advice}")
    first, second = fits.values() if len(fits) == 2 else (None, None)
    if first is not None and second is not None:
        delta = first.waist_position_mm - second.waist_position_mm
        z_r = (first.rayleigh_length_mm + second.rayleigh_length_mm) / 2
        sigma = math.hypot(
            first.waist_position_sigma_mm, second.waist_position_sigma_mm
        )
        error = f" ± {sigma:.3g}" if np.isfinite(sigma) else ""
        lines.append(
            f"Astigmatism: Δz0 = {delta:.4g}{error} mm ({abs(delta) / z_r:.2g} zR)"
        )
    if positions < ISO_MIN_POINTS:
        problems.append(
            f"{positions} positions (ISO 11146 asks for at least {ISO_MIN_POINTS})"
        )
    return "\n".join(lines + problems)


# --- Private helpers ---


def _positions(z_mm: ArrayLike) -> np.ndarray:
    """Group finite positions using the panel's repeat threshold in millimetres."""
    z = np.asarray(z_mm, dtype=np.float64)
    distinct: list[float] = []
    for value in np.sort(z[np.isfinite(z)]):
        if not distinct or value - distinct[-1] >= 1e-9:
            distinct.append(float(value))
    return np.asarray(distinct, dtype=np.float64)


_POINT_FIELDS = tuple(f.name for f in fields(M2Point))


def _read_table(path: Path) -> tuple[set[str], list[dict[str, str]]]:
    """Column names and rows of a CSV file, also of one saved again by Excel."""
    # Excel writes a byte order mark, and semicolons where the decimal sign is a comma
    with path.open(newline="", encoding="utf-8-sig") as file:
        delimiter = ";" if ";" in file.readline() else ","
        file.seek(0)
        reader = csv.DictReader(file, delimiter=delimiter)
        rows = list(reader)
    return set(reader.fieldnames or ()), rows


def _number(text: str) -> float:
    return float(text.replace(",", "."))


def _float_or_none(text: str | None) -> float | None:
    return _number(text) if text not in (None, "") else None


def _bool_or_none(text: str | None) -> bool | None:
    return None if text in (None, "") else text.lower() in ("true", "wahr")
