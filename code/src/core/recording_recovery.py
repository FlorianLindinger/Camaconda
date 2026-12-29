"""Saving what a recording has written when it, or Camaconda itself, ended early.

A recording is written to hidden drafts. While it runs, a small file in the data folder
says where they are, so the next start finds those of a crash.
"""

import json
import logging
import os
import struct
from collections.abc import Sequence
from pathlib import Path
from typing import IO, NamedTuple
from uuid import uuid4

import cv2
import tifffile
from src import config
from src.outputs import publish_numbered

log = logging.getLogger(__name__)

INCOMPLETE = "_incomplete"  # added to the name of a recording that ended early
DAMAGED = "_damaged"  # added if the video can't be read


class Recovered(NamedTuple):
    """A recording saved from a crash."""

    path: Path  # its main file
    frames: int | None  # raw frames; None: a video
    readable: bool


class RunningRecording:
    """Notes the drafts of a recording until it is closed."""

    def __init__(self) -> None:
        self._file: IO[str] | None = None

    def note(
        self, drafts: Sequence[Path], base: Path, endings: Sequence[str], *, raw: bool
    ) -> None:
        """Say where the ``drafts`` are and which name and ``endings`` they will get."""
        note = {
            "pid": os.getpid(),
            "drafts": [str(draft.absolute()) for draft in drafts],
            "base": str(base.absolute()),
            "endings": list(endings),
            "raw": raw,
        }
        try:
            _folder().mkdir(parents=True, exist_ok=True)
            # stays open: Windows then refuses to rename it, so no other Camaconda
            # takes the recording for a crashed one
            self._file = (_folder() / f"{uuid4().hex}.json").open("w", encoding="utf-8")
            json.dump(note, self._file)
            self._file.flush()
        except OSError as error:  # the recording itself can still work
            log.warning(f"A crash would leave this recording hidden: {error}")

    def close(self) -> None:
        """Delete the note: the recording has ended, with or without an error."""
        if self._file is None:
            return
        try:
            self._file.close()
            Path(self._file.name).unlink(missing_ok=True)
        except OSError as error:
            log.warning(f"Could not delete {self._file.name}: {error}")


def crashed_recordings() -> list[Path]:
    """Notes of recordings that did not end, also of those that still run."""
    return sorted(_folder().glob("*.json"))


def recover_recordings() -> list[Recovered]:
    """Give the drafts of crashed recordings a visible name beside the planned one.

    Can take a while for long recordings. Notes of a drive that is not connected stay
    for the next start.
    """
    recovered = []
    for found in crashed_recordings():
        claimed = found.with_name(f"{uuid4().hex}.json")
        try:
            found.rename(claimed)
        except OSError:  # still recording, or another Camaconda was faster
            continue
        done = True
        with claimed.open(encoding="utf-8") as file:  # open: claimed, see above
            try:
                note = _read_note(file)
                if note is not None:
                    if _still_runs(note.pid) or not note.base.parent.is_dir():
                        done = False
                    elif (result := _recover(note)) is not None:
                        recovered.append(result)
            except OSError as error:
                done = False
                log.warning(f"Could not recover a recording yet: {error}")
        if done:
            claimed.unlink(missing_ok=True)
    return recovered


def end_tiff_after(path: Path, pages: int) -> bool:
    """Cut a half-written page off a BigTIFF; False if not all ``pages`` are there.

    Works on a full disk: it only overwrites the link to the next page.
    """
    try:
        with tifffile.TiffFile(path) as tif:
            offset, order = tif.pages[pages - 1].offset, tif.byteorder
        with path.open("r+b") as file:
            # a page starts with its number of tags (8 bytes) and the tags (20 each)
            file.seek(offset)
            tags = struct.unpack(order + "Q", file.read(8))[0]
            file.seek(offset + 8 + 20 * tags)
            file.write(bytes(8))
    except (OSError, IndexError, tifffile.TiffFileError, struct.error):
        return False
    return True


def is_video(path: Path) -> bool:
    """Whether the first frame of ``path`` can be read."""
    capture = cv2.VideoCapture(str(path))
    try:
        return capture.isOpened() and capture.read()[0]
    finally:
        capture.release()


# --- Private helpers ---


class _Note(NamedTuple):
    pid: int
    drafts: list[Path]
    base: Path
    endings: tuple[str, ...]
    raw: bool


def _folder() -> Path:
    return config.DATA_DIR / "unfinished-recordings"


def _read_note(file: IO[str]) -> _Note | None:
    try:
        note = json.load(file)
        return _Note(
            int(note["pid"]),
            [Path(draft) for draft in note["drafts"]],
            Path(note["base"]),
            tuple(map(str, note["endings"])),
            bool(note["raw"]),
        )
    except (ValueError, KeyError, TypeError):  # the crash was while writing it
        return None


def _still_runs(pid: int) -> bool:
    """Whether another process still records; Windows tells by the open note."""
    if os.name == "nt" or pid == os.getpid():
        return False
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def _recover(note: _Note) -> Recovered | None:
    """Publish the usable drafts and delete the others."""
    main = note.drafts[0]
    # main file and frame times; the MP4 beside a raw recording has no index yet
    kept = [draft for draft in note.drafts[:2] if draft.is_file()]
    frames = None
    readable = False
    if main in kept and main.stat().st_size:
        if note.raw:
            frames = _whole_pages(main)
            readable = frames > 0 and end_tiff_after(main, frames)
        else:
            readable = is_video(main)
    result = None
    if main in kept and main.stat().st_size and frames != 0:
        name = note.base.name + (INCOMPLETE if readable else DAMAGED)
        path = publish_numbered(kept, note.base.with_name(name), note.endings, False)
        result = Recovered(path, frames, readable)
    for draft in note.drafts:
        draft.unlink(missing_ok=True)
    return result


def _whole_pages(path: Path) -> int:
    """How many pages at the start of a TIFF are complete."""
    size, count = path.stat().st_size, 0
    try:
        with tifffile.TiffFile(path) as tif:
            try:
                while True:
                    page = tif.pages[count]
                    ends = map(sum, zip(page.dataoffsets, page.databytecounts))
                    if max(ends, default=size + 1) > size:
                        break
                    count += 1
            except (IndexError, tifffile.TiffFileError, struct.error):
                pass  # the link to the next page leads nowhere
            while count:  # the last data may not have reached the disk
                try:
                    tif.pages[count - 1].asarray()
                    break
                except Exception:  # noqa: BLE001  damaged data fails in many ways
                    count -= 1
    except tifffile.TiffFileError:
        return 0
    return count
