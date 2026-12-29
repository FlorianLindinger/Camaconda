"""Stage related outputs beside their destinations before publishing them."""

import logging
import os
from collections.abc import Callable, Generator, Iterator
from contextlib import ExitStack, contextmanager
from pathlib import Path
from uuid import uuid4

# True explicitly replaces the set. Ask mode can replace only confirmed versions.
Overwrite = bool | dict[Path, os.stat_result]


def unique_path(
    path_without_ending: Path,
    ending: str,
    overwrite: Overwrite = False,
    also: tuple[str, ...] = (),
) -> Path:
    """``path + ending``; with ``overwrite=False`` adds _0, _1, ... if the file exists.

    ``also``: further endings written beside it (e.g. ".png"); their files must be
    free under the same name too. A confirmation only covers unchanged files.
    """
    return next(_available_sets(path_without_ending, (ending, *also), overwrite))[0]


def publish_numbered(
    drafts: list[Path], base: Path, endings: tuple[str, ...], overwrite: Overwrite
) -> Path:
    """Install a completed set together, keeping drafts for a late collision."""
    candidates = _available_sets(base, endings, overwrite)
    while True:
        paths = next(candidates)
        try:
            # A one-sample run may reserve the stats name without writing it.
            _install(drafts, paths[: len(drafts)], overwrite)
        except FileExistsError:
            if overwrite is True:
                raise
            continue
        return paths[0]


@contextmanager
def staged_outputs(
    *paths: Path,
    publish: Callable[[list[Path]], None] | None = None,
    rescue: Callable[[list[Path]], None] | None = None,
) -> Generator[list[Path], None, None]:
    """Validate drafts and publish them together.

    By default replace existing files and roll back failed renames. A custom
    publisher can instead choose the final names once all drafts are ready.
    After an error the drafts are deleted. ``rescue`` can rename some before that.
    """
    token = uuid4().hex
    drafts = [p.with_name(f".{token}.{p.name}") for p in paths]
    try:
        yield drafts
        if not all(draft.stat().st_size for draft in drafts):
            raise OSError("An output file was empty.")
        if publish is None:
            _install(drafts, paths, True)
        else:
            publish(drafts)
    except Exception:
        if rescue is not None:
            rescue(drafts)
        raise
    finally:
        for draft in drafts:
            draft.unlink(missing_ok=True)


# --- Private helpers ---


def _available_sets(
    base: Path, endings: tuple[str, ...], overwrite: Overwrite
) -> Iterator[tuple[Path, ...]]:
    stem = base.name
    number = 0
    while True:
        paths = tuple(base.with_name(stem + suffix) for suffix in endings)
        if overwrite is True or all(
            not path.exists()
            or (
                isinstance(overwrite, dict)
                and path in overwrite
                and _unchanged(path, overwrite[path])
            )
            for path in paths
        ):
            yield paths
        stem = f"{base.name}_{number}"
        number += 1


def _unchanged(path: Path, approved: os.stat_result) -> bool:
    try:
        current = path.stat()
    except FileNotFoundError:
        return False
    return (
        os.path.samestat(approved, current)
        and approved.st_size == current.st_size
        and approved.st_mtime_ns == current.st_mtime_ns
    )


def _install(drafts: list[Path], paths: tuple[Path, ...], overwrite: Overwrite) -> None:
    backups: list[Path] = []
    with ExitStack() as rollback:
        for draft, path in zip(drafts, paths, strict=True):
            approved = overwrite.get(path) if isinstance(overwrite, dict) else None
            if (overwrite is True or approved is not None) and path.exists():
                if not path.is_file():
                    raise IsADirectoryError(str(path))
                backup = draft.with_name(draft.name + ".bak")
                path.replace(backup)
                backups.append(backup)
                rollback.callback(_restore_backup, backup, path)
                # Recheck the file actually moved, in case it changed after selection.
                if approved is not None and not _unchanged(backup, approved):
                    raise FileExistsError(str(path))
            if overwrite is True:
                draft.replace(path)
                rollback.callback(path.replace, draft)
            elif os.name == "nt":
                # Windows rename refuses existing targets, POSIX rename replaces them.
                draft.rename(path)
                rollback.callback(path.rename, draft)
            else:
                path.hardlink_to(draft)
                rollback.callback(path.unlink)
        rollback.pop_all()
    for backup in backups:
        backup.unlink()


def _restore_backup(backup: Path, path: Path) -> None:
    # A different writer can claim the name while the old file is in backup.
    try:
        if os.name == "nt":
            backup.rename(path)
        else:
            path.hardlink_to(backup)
            backup.unlink()
    except FileExistsError:
        logging.getLogger(__name__).warning(
            f"{path} was taken during rollback. The previous file is in {backup}."
        )
