"""Beam quality M² from a caustic: beam diameters measured at several positions z.

ISO 11146: fit d(z)² = a + b z + c z² to the D4σ diameters, then
z0 = -b / 2c, d0 = sqrt(a - b² / 4c), Θ = sqrt(c), M² = π d0 Θ / 4λ, zR = d0 / Θ.
"""

import csv
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np
from numpy.typing import ArrayLike

#: ISO 11146 asks for at least this many positions, half of them within one Rayleigh
#: length of the waist and half beyond two Rayleigh lengths.
ISO_MIN_POINTS = 10


@dataclass(frozen=True)
class M2Point:
    """One measured position. Diameters in pixels; µm needs ``pixel_size_um``."""

    z_mm: float
    d_x_px: float
    d_y_px: float
    pixel_size_um: float | None
    image: str = ""  # saved snapshot, empty if none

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
        writer.writerow(
            ["z_mm", "d_x_um", "d_y_um", "d_x_px", "d_y_px", "pixel_size_um", "image"]
        )
        for p in points:
            writer.writerow(
                [
                    p.z_mm,
                    p.d_x_um,
                    p.d_y_um,
                    p.d_x_px,
                    p.d_y_px,
                    p.pixel_size_um,
                    p.image,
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


def results_text(fits: dict[str, CausticFit | None], points: int) -> str:
    """Fixed-width table of the fit results for the GUI."""
    lines = [
        f"{'':10} {'M²':>7} {'d0 [µm]':>9} {'z0 [mm]':>9} {'zR [mm]':>9} {'Θ [mrad]':>9}"
    ]
    for axis, fit in fits.items():
        if fit is None:
            lines.append(f"{axis:10} {'-':>7}")
            continue
        lines.append(
            f"{axis:10} {fit.m2:7.3f} {fit.waist_diameter_um:9.4g} "
            f"{fit.waist_position_mm:9.4g} {fit.rayleigh_length_mm:9.4g} "
            f"{fit.divergence_mrad:9.4g}"
        )
    if points < ISO_MIN_POINTS:
        lines.append(f"{points} points (ISO 11146 asks for at least {ISO_MIN_POINTS})")
    return "\n".join(lines)
