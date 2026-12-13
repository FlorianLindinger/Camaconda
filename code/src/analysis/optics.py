"""Imaging with one thin lens: distances, magnification and object-plane pixels.

Sign convention: distances in front of (object) and behind (image) the lens are
positive; 1/f = 1/s_o + 1/s_i and M = -s_i/s_o.
"""

import math
from dataclasses import dataclass


@dataclass(frozen=True)
class ThinLensImage:
    """One thin-lens imaging configuration."""

    focal_length_mm: float  # positive: converging lens
    object_distance_mm: float  # lens to object, in front of the lens
    image_distance_mm: float  # lens to image, behind; negative: virtual image

    @property
    def magnification(self) -> float:
        """Image size / object size; negative: inverted."""
        return -self.image_distance_mm / self.object_distance_mm

    @property
    def object_to_image_mm(self) -> float:
        """Distance from the object to the image (the track length for a real image)."""
        return self.object_distance_mm + self.image_distance_mm

    def object_pixel_um(self, camera_pixel_um: float) -> float:
        """Size of one camera pixel in the object plane."""
        return camera_pixel_um / abs(self.magnification)


def thin_lens_image(focal_length_mm: float, object_distance_mm: float) -> ThinLensImage:
    """Image of an object ``object_distance_mm`` in front of a thin lens.

    Parameters
    ----------
    focal_length_mm
        Focal length; positive for a converging lens.
    object_distance_mm
        Lens to object (e.g. the beam plane to measure); positive.

    Raises
    ------
    ValueError
        For a non-positive or non-finite distance, a zero focal length, or an object
        in the focal plane (image at infinity).
    """
    f, s_o = _checked(focal_length_mm, object_distance_mm)
    if f == 0 or s_o <= 0:
        raise ValueError("Use a non-zero focal length and a positive distance.")
    if math.isclose(s_o, f):
        raise ValueError("The object is in the focal plane: the image is at infinity.")
    return ThinLensImage(f, s_o, f * s_o / (s_o - f))


def thin_lens_object(focal_length_mm: float, image_distance_mm: float) -> ThinLensImage:
    """Where the object must be for an image ``image_distance_mm`` behind the lens.

    Parameters
    ----------
    focal_length_mm
        Focal length; positive for a converging lens.
    image_distance_mm
        Lens to image (e.g. to the camera sensor); negative for a virtual image.

    Raises
    ------
    ValueError
        For non-finite or zero values, an image in the focal plane, or a result that
        needs the object behind the lens.
    """
    f, s_i = _checked(focal_length_mm, image_distance_mm)
    if f == 0:
        raise ValueError("Use a non-zero focal length.")
    if s_i == 0 or math.isclose(s_i, f):
        raise ValueError("No object gives an image there (the object is at infinity).")
    s_o = f * s_i / (s_i - f)
    if s_o <= 0:
        raise ValueError("No real object gives this image with this lens.")
    return ThinLensImage(f, s_o, s_i)


def thin_lens_focal_length(
    object_distance_mm: float, image_distance_mm: float
) -> ThinLensImage:
    """The lens that images an object ``object_distance_mm`` to ``image_distance_mm``.

    Raises
    ------
    ValueError
        For non-finite values, a non-positive object distance, or ``s_o + s_i = 0``.
    """
    s_o, s_i = _checked(object_distance_mm, image_distance_mm)
    if s_o <= 0 or s_i == 0 or math.isclose(s_o + s_i, 0.0):
        raise ValueError(
            "Use a positive object distance and a non-zero image distance."
        )
    return ThinLensImage(s_o * s_i / (s_o + s_i), s_o, s_i)


def thin_lens_for_track(
    focal_length_mm: float, object_to_image_mm: float
) -> list[ThinLensImage]:
    """Lens positions that image an object onto a screen ``object_to_image_mm`` away.

    Returns both real-image solutions (one enlarging, one reducing; one when the
    distance is exactly 4f).

    Raises
    ------
    ValueError
        Unless the lens converges and the distance is at least four focal lengths.
    """
    f, distance = _checked(focal_length_mm, object_to_image_mm)
    if f <= 0 or distance < 4 * f:
        raise ValueError("A real image needs a converging lens and a distance ≥ 4f.")
    root = math.sqrt(max(0.0, 1 - 4 * f / distance))
    object_distances = dict.fromkeys(
        (distance / 2 * (1 - root), distance / 2 * (1 + root))
    )
    return [ThinLensImage(f, s_o, distance - s_o) for s_o in object_distances]


def thin_lens_for_magnification(
    focal_length_mm: float, magnification: float
) -> ThinLensImage:
    """Distances for a real, inverted image ``|magnification|`` times the object.

    Raises
    ------
    ValueError
        Unless the lens converges and the magnification is non-zero.
    """
    f, m = _checked(focal_length_mm, abs(magnification))
    if f <= 0 or m == 0:
        raise ValueError("A real image needs a converging lens and a non-zero |M|.")
    return ThinLensImage(f, f * (1 + 1 / m), f * (1 + m))


# --- Private helpers ---


def _checked(first: float, second: float) -> tuple[float, float]:
    a, b = float(first), float(second)
    if not (math.isfinite(a) and math.isfinite(b)):
        raise ValueError("Use finite values.")
    return a, b
