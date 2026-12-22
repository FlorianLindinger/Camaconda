"""Pixel comparisons and the local TIFF copy of the active reference."""

import json
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from tempfile import NamedTemporaryFile

import numpy as np
import tifffile
from src.analysis.processing import orient


@dataclass(frozen=True, eq=False)
class DiffFrame:
    raw: np.ndarray | None
    corrected: np.ndarray | None
    info: dict[str, object] = field(default_factory=dict)


@dataclass(frozen=True)
class DiffReference:
    frame: DiffFrame
    source: Path | None = None
    signature: tuple[int, ...] = ()
    plain_tiff: bool = False


def compare_frames(live: DiffFrame, reference: DiffFrame) -> tuple[np.ndarray, str]:
    """Return signed live minus reference counts and the chosen background basis."""
    saved, current, basis = comparison_planes(live, reference)
    return np.subtract(current, saved, dtype=np.float64), basis


def comparison_planes(
    live: DiffFrame, reference: DiffFrame
) -> tuple[np.ndarray, np.ndarray, str]:
    """Return reference and current planes in current orientation on a common basis."""
    if live.corrected is not None and reference.corrected is not None:
        current, saved = live.corrected, reference.corrected
        basis = "Background-subtracted"
    elif live.raw is not None and reference.raw is not None:
        current, saved = live.raw, reference.raw
        basis = "Raw (both images)" if live.corrected is not None else "Raw"
    else:
        raise ValueError(
            "The reference is background-subtracted. Enable live background subtraction."
        )
    saved = _align(saved, reference.info, live.info)
    if current.shape != saved.shape:
        raise ValueError(
            f"Image sizes differ: live {current.shape[1]} × {current.shape[0]}, "
            f"reference {saved.shape[1]} × {saved.shape[0]}."
        )
    return saved, current, basis


def tiff_metadata(tif: tifffile.TiffFile) -> dict[str, object]:
    """Read the first page description without decoding any pixels."""
    if not len(tif.pages):
        raise ValueError("The TIFF has no image page.")
    first = tif.pages[0]
    if not isinstance(first, tifffile.TiffPage):
        raise TypeError("The TIFF has no image page.")
    try:
        description = json.loads(first.description or "{}")
    except ValueError:
        return {}
    return description if isinstance(description, dict) else {}


def snapshot_planes(
    tif: tifffile.TiffFile, metadata: dict[str, object]
) -> tuple[np.ndarray, np.ndarray | None]:
    """Decode both layouts, including older snapshots without explicit roles."""
    first = tif.pages.first
    preview = first.photometric == tifffile.PHOTOMETRIC.RGB
    start = int(preview)
    count = len(tif.pages) - start
    if count not in (1, 2):
        raise ValueError("Invalid snapshot page count.")
    roles = ["Color", "Raw"] if preview else ["Raw"]
    if count == 2:
        roles.append("Raw minus background")
    if metadata.get("planes", roles) != roles:
        raise ValueError("Snapshot page roles disagree with TIFF layout.")
    raw = read_plane(tif.pages[start])
    corrected = read_plane(tif.pages[start + 1]) if count == 2 else None
    if corrected is not None and corrected.shape != raw.shape:
        raise ValueError("Snapshot page dimensions disagree.")
    return raw, corrected


@contextmanager
def open_tiff(path: Path) -> Generator[tifffile.TiffFile, None, None]:
    """``tifffile.TiffFile`` that raises ValueError for a damaged file.

    The ``TiffFileError`` of the tifffile versions for Python 3.10 is not a ValueError.
    """
    try:
        with tifffile.TiffFile(path) as tif:
            yield tif
    except tifffile.TiffFileError as error:
        raise ValueError(str(error)) from error


def read_diff_tiff(path: Path) -> DiffReference:
    """Read a local reference copy, Camaconda snapshot, or single grayscale image."""
    with open_tiff(path) as tif:
        description = tiff_metadata(tif)
        if description:
            local = description.get("camaconda_diff_reference")
            if isinstance(local, dict):
                info = local.get("info")
                if not isinstance(info, dict):
                    raise TypeError("The saved reference has invalid metadata.")
                index = 0
                raw = None
                corrected = None
                if local["raw"]:
                    raw = read_plane(tif.pages[index])
                    index += 1
                if local["corrected"]:
                    corrected = read_plane(tif.pages[index])
                if raw is None and corrected is None:
                    raise ValueError("The saved reference has no image data.")
                source = local.get("source")
                return DiffReference(
                    DiffFrame(raw, corrected, info),
                    Path(source) if source else None,
                    tuple(local.get("signature", ())),
                    bool(local.get("plain_tiff")),
                )
            snapshot = description.get("camaconda_snapshot")
            if isinstance(snapshot, dict):
                return DiffReference(
                    DiffFrame(*snapshot_planes(tif, description), snapshot)
                )
        if len(tif.pages) == 1:
            return DiffReference(
                DiffFrame(read_plane(tif.pages[0]), None), plain_tiff=True
            )
    raise ValueError("Choose a Camaconda snapshot or a single grayscale TIFF.")


def write_diff_reference(path: Path, reference: DiffReference) -> None:
    """Replace the local TIFF atomically, including its source and fingerprint."""
    frame = reference.frame
    description = json.dumps(
        {
            "camaconda_diff_reference": {
                "info": frame.info,
                "raw": frame.raw is not None,
                "corrected": frame.corrected is not None,
                "source": str(reference.source) if reference.source is not None else "",
                "signature": reference.signature,
                "plain_tiff": reference.plain_tiff,
            }
        }
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, suffix=".tiff", delete=False) as handle:
        temporary = Path(handle.name)
    try:
        with tifffile.TiffWriter(temporary) as tif:
            for plane in (frame.raw, frame.corrected):
                if plane is not None:
                    tif.write(
                        plane,
                        photometric="minisblack",
                        description=description,
                        metadata=None,
                    )
                    description = ""
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def tiff_signature(path: Path) -> tuple[int, ...]:
    """Identify edits and atomic replacement without decoding an unchanged TIFF."""
    stat = path.stat()
    return stat.st_mtime_ns, stat.st_ctime_ns, stat.st_size, stat.st_ino


def read_plane(page: tifffile.TiffPage | tifffile.TiffFrame) -> np.ndarray:
    image = page.asarray()
    if image.ndim != 2 or not image.size or image.dtype.kind not in "uif":
        raise ValueError("The TIFF must contain numeric grayscale pixels.")
    if not np.isfinite(image).all():
        raise ValueError("The TIFF contains non-finite pixel values.")
    return image


# --- Private helpers ---


def _align(
    frame: np.ndarray, saved: dict[str, object], live: dict[str, object]
) -> np.ndarray:
    saved_rotation, live_rotation = saved.get("rotation_deg"), live.get("rotation_deg")
    if (
        not isinstance(saved_rotation, (int, float))
        or not isinstance(live_rotation, (int, float))
        or saved_rotation % 90 != 0
        or live_rotation % 90 != 0
    ):
        return frame
    saved_mirror, live_mirror = bool(saved.get("mirror")), bool(live.get("mirror"))
    if (saved_rotation, saved_mirror) == (live_rotation, live_mirror):
        return frame
    # Undo the stored rotation before undoing the stored mirror.
    sensor = np.rot90(frame, -(int(saved_rotation) // 90))
    if saved_mirror:
        sensor = sensor[:, ::-1]
    return orient(sensor, live_rotation, live_mirror)
