"""Beam quality M² from beam diameters along the beam (ISO 11146 caustic fit).

Fit d(z)² = a + b·z + c·z² to the 1/e² (or second-moment) diameters, then

    z0 = -b / 2c                      waist position
    d0 = sqrt(4ac - b²) / (2 sqrt(c))  waist diameter
    Θ  = sqrt(c)                       full far-field divergence
    zR = d0 / Θ                        Rayleigh length
    M² = π d0 Θ / (4 λ) = π sqrt(4ac - b²) / (8 λ)
"""

from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class CausticFit:
    m2: float
    waist_diameter_um: float
    waist_position_mm: float
    rayleigh_length_mm: float
    divergence_mrad: float  # full angle
    coefficients: tuple[float, float, float]  # a, b, c of d² = a + b z + c z² (µm², mm)

    def diameter_um(self, z_mm):
        a, b, c = self.coefficients
        return np.sqrt(
            np.maximum(a + b * np.asarray(z_mm) + c * np.asarray(z_mm) ** 2, 0)
        )


def fit_caustic(z_mm, d_um, wavelength_nm) -> CausticFit | None:
    """Fit the caustic; ``None`` if the points don't describe a focus (c <= 0 etc.)."""
    z = np.asarray(z_mm, np.float64)
    d = np.asarray(d_um, np.float64)
    valid = np.isfinite(z) & np.isfinite(d) & (d > 0)
    if valid.sum() < 3:
        return None
    c, b, a = np.polyfit(z[valid], d[valid] ** 2, 2)
    discriminant = 4 * a * c - b * b
    if c <= 0 or discriminant <= 0:
        return None
    waist_um = np.sqrt(discriminant) / (2 * np.sqrt(c))
    divergence_rad = np.sqrt(c) * 1e-3  # µm per mm = mrad -> rad
    wavelength_um = wavelength_nm * 1e-3
    m2 = np.pi * (waist_um * 1e-6) * divergence_rad / (4 * wavelength_um * 1e-6)
    return CausticFit(
        m2=float(m2),
        waist_diameter_um=float(waist_um),
        waist_position_mm=float(-b / (2 * c)),
        rayleigh_length_mm=float(waist_um / np.sqrt(c)),
        divergence_mrad=float(divergence_rad * 1e3),
        coefficients=(float(a), float(b), float(c)),
    )


def iso_check(z_mm, fit: CausticFit) -> str:
    """ISO 11146 asks for >= 10 points, about half within one Rayleigh length of the waist
    and half beyond two Rayleigh lengths. Returns a hint or an empty string."""
    z = np.asarray(z_mm, np.float64)
    distance = np.abs(z - fit.waist_position_mm) / max(fit.rayleigh_length_mm, 1e-12)
    near, far = int((distance <= 1).sum()), int((distance >= 2).sum())
    hints = []
    if len(z) < 10:
        hints.append(f"only {len(z)} points (ISO: >= 10)")
    if near < len(z) // 3:
        hints.append(f"{near} points within 1 zR of the waist (ISO: about half)")
    if far < len(z) // 3:
        hints.append(f"{far} points beyond 2 zR (ISO: about half)")
    return "; ".join(hints)
