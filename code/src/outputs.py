"""Stage related outputs beside their destinations before publishing them."""

from collections.abc import Callable, Generator
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4


@contextmanager
def staged_outputs(
    *paths: Path, publish: Callable[[list[Path]], None] | None = None
) -> Generator[list[Path], None, None]:
    """Validate drafts and publish them together.

    By default replace existing files and roll back failed renames. A custom
    publisher can instead choose the final names once all drafts are ready.
    """
    token = uuid4().hex
    drafts = [p.with_name(f".{token}.{p.name}") for p in paths]
    backups: dict[Path, Path] = {}
    installed = []
    try:
        yield drafts
        if not all(draft.stat().st_size for draft in drafts):
            raise OSError("An output file was empty.")
        if publish is not None:
            publish(drafts)
            return
        try:
            for draft, path in zip(drafts, paths, strict=True):
                if path.exists():
                    if not path.is_file():
                        raise IsADirectoryError(str(path))
                    backup = path.with_name(f".{token}.{path.name}.bak")
                    path.replace(backup)
                    backups[path] = backup
                draft.replace(path)
                installed.append(path)
        except OSError:
            for path in installed:
                if path not in backups:
                    path.unlink(missing_ok=True)
            for path, backup in backups.items():
                backup.replace(path)
            raise
        for backup in backups.values():
            backup.unlink()
    finally:
        for draft in drafts:
            draft.unlink(missing_ok=True)
