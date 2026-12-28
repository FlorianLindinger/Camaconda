"""Saving files so that an error or a crash never leaves a damaged one."""

from __future__ import annotations

import logging
import os
from collections.abc import Iterator, Sequence
from contextlib import ExitStack
from pathlib import Path
from types import TracebackType
from typing import final
from uuid import uuid4

log = logging.getLogger(__name__)


@final
class SafeFiles:
    """Writes one or more files as drafts and gives them their names once all are complete.

    After an error in the ``with`` block there are no new files, and the old ones are unchanged::

        with SafeFiles("scan.csv", "scan.png") as files:
            data, picture = files.drafts
            data.write_text(text)
            pixmap.save(str(picture))
        print(files.paths)  # scan.csv and scan.png, or scan_0.csv and scan_0.png

    Parameters
    ----------
    *paths
        The files to write. Missing folders are made.
    overwrite
        True: replace existing files. By default, a name that is taken gets _0, _1, ...; several
        files get the same number, so their names must start like the first one without its ending.

    Notes
    -----
    The drafts are beside the final files, with names like ``.3f2a....scan.csv``. They remain only if
    the whole program is ended while it writes.
    """

    def __init__(self, *paths: str | Path, overwrite: bool = False) -> None:
        if not paths:
            raise ValueError("SafeFiles needs at least one path")
        #: The files; with their final names after the ``with`` block.
        self.paths = [Path(path) for path in paths]
        self._overwrite = overwrite
        if not overwrite:
            _numbered(self.paths, 0)  # refuses names that cannot share a number
        token = uuid4().hex
        #: Write to these, in the order of ``paths``, and close them before the block ends.
        self.drafts = [path.with_name(f".{token}.{path.name}") for path in self.paths]

    def __enter__(self) -> SafeFiles:
        for path in self.paths:
            path.parent.mkdir(parents=True, exist_ok=True)
        return self

    def __exit__(
        self,
        error_type: type[BaseException] | None,
        _error: BaseException | None,
        _traceback: TracebackType | None,
    ) -> None:
        try:
            if error_type is None:
                self._publish()
        finally:
            for draft in self.drafts:
                try:
                    draft.unlink()
                except FileNotFoundError:
                    pass
                except OSError as error:  # must not hide an error of the block
                    log.warning(f"Could not delete {draft}: {error}")

    def _publish(self) -> None:
        for draft, path in zip(self.drafts, self.paths):
            if not draft.is_file() or not draft.stat().st_size:
                raise OSError(f"Nothing was written for {path.name}.")
        if self._overwrite:
            _install(self.drafts, self.paths, overwrite=True)
            return
        for paths in _free_names(self.paths):
            try:
                _install(self.drafts, paths, overwrite=False)
            except FileExistsError:  # another program was faster
                continue
            self.paths = paths
            return


def unique_path(path: str | Path) -> Path:
    """``path``, or the first of path_0, path_1, ... that does not exist yet.

    For files that must have their final name from the start, e.g. long recordings. Otherwise use
    ``SafeFiles``, which also notices a file that another program makes meanwhile.
    """
    return next(_free_names([Path(path)]))[0]


# --- Private helpers ---


def _numbered(paths: Sequence[Path], number: int) -> list[Path]:
    stem = paths[0].stem
    if not all(path.name.startswith(stem) for path in paths):
        raise ValueError(f"To share a number, all names must start with {stem!r}.")
    return [
        path.with_name(f"{stem}_{number}{path.name[len(stem) :]}") for path in paths
    ]


def _free_names(paths: list[Path]) -> Iterator[list[Path]]:
    candidate, number = paths, 0
    while True:
        if not any(path.exists() for path in candidate):
            yield candidate
        candidate = _numbered(paths, number)
        number += 1


def _install(drafts: Sequence[Path], paths: Sequence[Path], *, overwrite: bool) -> None:
    """Rename all drafts, or none if one fails."""
    if overwrite and len(paths) == 1 and not paths[0].is_dir():
        drafts[0].replace(
            paths[0]
        )  # in one step: the old file is there until the new one is
        return
    backups: list[Path] = []
    with ExitStack() as undo:
        for draft, path in zip(drafts, paths):
            if not overwrite:
                _rename_to_free_name(draft, path)
                undo.callback(path.replace, draft)
                continue
            if path.exists():
                if not path.is_file():
                    raise IsADirectoryError(str(path))
                backup = draft.with_name(f"{draft.name}.bak")
                path.replace(backup)
                backups.append(backup)
                undo.callback(backup.replace, path)
            draft.replace(path)
            undo.callback(path.replace, draft)
        undo.pop_all()
    for backup in backups:
        try:
            backup.unlink()
        except OSError as error:  # the new files are in place
            log.warning(f"Could not delete {backup}: {error}")


def _rename_to_free_name(draft: Path, path: Path) -> None:
    """Raises FileExistsError if ``path`` exists."""
    if os.name == "nt":
        draft.rename(path)
    else:  # rename would replace the file there
        os.link(draft, path)
        draft.unlink()
