"""Beam quality M² from a caustic: beam diameters measured at several positions z.

ISO 11146: fit d(z)² = a + b z + c z² to the D4σ diameters, then
z0 = -b / 2c, d0 = sqrt(a - b² / 4c), Θ = sqrt(c), M² = π d0 Θ / 4λ, zR = d0 / Θ.
"""

import csv
from collections.abc import Sequence
from dataclasses import asdict, dataclass, fields
from pathlib import Path

import numpy as np
from numpy.typing import ArrayLike
from src.analysis.second_moments import SecondMoments

#: ISO 11146 asks for at least this many positions, half of them within one Rayleigh
#: length of the waist and half beyond two Rayleigh lengths.
ISO_MIN_POINTS = 10
#: ISO 11146 integrates over 3 beam diameters around the centroid.
APERTURE_DIAMETERS = 3.0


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

    def diameter_um(self, z_mm: ArrayLike) -> np.ndarray:
        """Fitted diameter at ``z_mm``."""
        a, b, c = self.coefficients
        z = np.asarray(z_mm, dtype=np.float64)
        return np.sqrt(np.maximum(a + b * z + c * z * z, 0.0))

    def coverage(self, z_mm: ArrayLike) -> tuple[int, int]:
        """Positions within one Rayleigh length of the waist and beyond two."""
        distance = np.abs(np.asarray(z_mm, dtype=np.float64) - self.waist_position_mm)
        z_r = self.rayleigh_length_mm
        return int((distance <= z_r).sum()), int((distance >= 2 * z_r).sum())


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
    c, b, a = np.polyfit(z, d * d, 2)
    discriminant = 4 * a * c - b * b
    if c <= 0 or discriminant <= 0:
        return None
    z0 = -b / (2 * c)  # mm
    d0 = np.sqrt(discriminant / (4 * c))  # µm
    theta = np.sqrt(c)  # µm/mm = mrad
    wavelength_um = wavelength_nm * 1e-3
    # d0 [µm] * Θ [mrad = 1e-3 rad] / λ [µm]
    m2 = np.pi * d0 * theta * 1e-3 / (4 * wavelength_um)
    return CausticFit(
        m2=float(m2),
        waist_diameter_um=float(d0),
        waist_position_mm=float(z0),
        rayleigh_length_mm=float(d0 / theta),
        divergence_mrad=float(theta),
        coefficients=(float(a), float(b), float(c)),
    )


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
) -> Path:
    """Points and fit results as two CSV files (``path`` and ``path``_fit.csv)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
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
    fit_path = path.with_name(path.stem + "_fit.csv")
    with fit_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        names = [
            name for name in CausticFit.__dataclass_fields__ if name != "coefficients"
        ]
        writer.writerow(
            ["axis", "wavelength_nm", *names, "a_um2", "b_um2_per_mm", "c_um2_per_mm2"]
        )
        for axis, fit in fits.items():
            if fit is None:
                writer.writerow([axis, wavelength_nm])
                continue
            values = asdict(fit)
            writer.writerow(
                [axis, wavelength_nm, *(values[n] for n in names), *fit.coefficients]
            )
    return path


def load_csv(path: Path) -> tuple[list[M2Point], float | None]:
    """Points from a file written by :func:`save_csv` and its wavelength, if stored.

    Raises
    ------
    ValueError
        If the file has no ``z_mm``, ``d_x_px`` or ``d_y_px`` column.
    """
    with path.open(newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    if rows and not {"z_mm", "d_x_px", "d_y_px"} <= rows[0].keys():
        raise ValueError(f"{path.name} is not an M² point file")
    points = [
        M2Point(
            z_mm=float(row["z_mm"]),
            d_x_px=float(row["d_x_px"]),
            d_y_px=float(row["d_y_px"]),
            pixel_size_um=float(row["pixel_size_um"])
            if row.get("pixel_size_um")
            else None,
            image=row.get("image") or "",
            rotation_deg=int(float(row.get("rotation_deg") or 0)),
            mirror=(row.get("mirror") or "").lower() == "true",
            notes=row.get("notes") or "",
        )
        for row in rows
    ]
    wavelength = None
    fit_path = path.with_name(path.stem + "_fit.csv")
    if fit_path.exists():
        with fit_path.open(newline="", encoding="utf-8") as f:
            for row in csv.DictReader(f):
                if row.get("wavelength_nm"):
                    wavelength = float(row["wavelength_nm"])
                    break
    return points, wavelength


def results_text(
    fits: dict[str, CausticFit | None], z_mm: ArrayLike, points: int
) -> str:
    """Fixed-width table of the fit results with ISO 11146 coverage hints."""
    header = (
        f"{'':10} {'M²':>7} {'d0 [µm]':>9} {'z0 [mm]':>9} {'zR [mm]':>9} "
        f"{'Θ [mrad]':>9} {'≤zR/≥2zR':>9}"
    )
    lines = [header]
    problems = []
    for axis, fit in fits.items():
        if fit is None:
            lines.append(f"{axis:10} {'-':>7}")
            continue
        near, far = fit.coverage(z_mm)
        lines.append(
            f"{axis:10} {fit.m2:7.3f} {fit.waist_diameter_um:9.4g} "
            f"{fit.waist_position_mm:9.4g} {fit.rayleigh_length_mm:9.4g} "
            f"{fit.divergence_mrad:9.4g} {f'{near}/{far}':>9}"
        )
        if fit.m2 < 1:
            problems.append(f"{axis} M² < 1 is impossible: check the data")
        if points >= ISO_MIN_POINTS and (2 * near < points - 1 or 2 * far < points - 1):
            problems.append(
                f"{axis}: ISO wants about half the points within zR and half beyond 2 zR"
            )
    if points < ISO_MIN_POINTS:
        problems.append(
            f"{points} points (ISO 11146 asks for at least {ISO_MIN_POINTS})"
        )
    return "\n".join(lines + problems)


# --- Private helpers ---

_POINT_FIELDS = tuple(f.name for f in fields(M2Point))
