"""Replace an app's files with those of another release, keeping everything the app did not ship.

plan_update compares three sets: the files the installed release shipped, the files of the new release
and the folder itself. Only shipped files are replaced or removed, so data, logs and added files stay
without being declared. Text files that differ only in their line endings (LF or CRLF, for example after
Git's autocrlf) count as unchanged. apply_update first saves every file it will touch in one ZIP; a failure
puts them back, and after a power cut ``restore`` does the same.

Standalone: standard library only. A copy in each backup folder restores without the launcher:

    python app_files.py BACKUP_FOLDER
"""

from __future__ import annotations

import fnmatch
import hashlib
import json
import os
import posixpath
import re
import shutil
import stat
import sys
import time
import zipfile
import zlib
from pathlib import Path, PurePosixPath
from typing import Any, Callable, Dict, List, NamedTuple, Optional, Sequence

MARKER = "code/pyapp/developer_settings.py"  # tells where the project starts inside an archive
BACKUP_FILES = "files.zip"
RECORD = "update.json"
RESTORE_FILE = "Restore this version.cmd"
CHANGED_LATER = "changed after the update"
USER_DATA = "user data"
ATTEMPTS = 20  # an editor or virus scanner may hold a file briefly
DELAY_SECONDS = 0.5


class Step(NamedTuple):
    """One file to "add", "replace" or "remove"; ``before`` and ``after`` are its SHA-256, "" for no file."""

    path: str
    action: str
    before: str
    after: str


class Plan(NamedTuple):
    steps: List[Step]
    modified: List[str]  # changed on this PC and replaced; the backup has them
    kept: List[str]  # changed on this PC or protected, and left as they are


class Release:
    """The files of a release ZIP by their path in the project; the ZIP's own top folder is left out."""

    def __init__(self, archive: Path) -> None:
        self.archive = archive
        with zipfile.ZipFile(archive) as bundle:
            names = [name for name in bundle.namelist() if not name.endswith("/")]
            roots = [name[: -len(MARKER)] for name in names if name == MARKER or name.endswith("/" + MARKER)]
            if not roots:
                raise OSError(f"{archive.name} is not a release of an app: it has no {MARKER}.")
            self.root = min(roots, key=len)  # the ZIP's own top folder
            self.names = [name[len(self.root) :] for name in names if name.startswith(self.root)]
            for name in self.names:
                _require_safe(name)
            if len({name.casefold() for name in self.names}) != len(self.names):
                raise OSError(f"{archive.name} has file names that differ only in upper and lower case.")
            self.files = {name: hashlib.sha256(bundle.read(self.root + name)).hexdigest() for name in self.names}

    def read(self, name: str) -> bytes:
        with zipfile.ZipFile(self.archive) as bundle:
            return bundle.read(self.root + name)


def differing_from_git(release: Release, entries: Dict[str, str]) -> List[str]:
    """The files of a source archive that are not those of its Git commit.

    Parameters
    ----------
    release
        The archive, as GitHub or "git archive" makes it.
    entries
        Every file of the commit with its Git object ID (SHA-1).

    Notes
    -----
    A .gitattributes file can make the archive differ on purpose. CRLF line endings count as equal. Files that
    export-ignore, export-subst or a filter such as Git LFS may have left out or changed are not reported.
    """
    roots = [path[: -len(MARKER)] for path in entries if path == MARKER or path.endswith("/" + MARKER)]
    root = min(roots, key=len, default="")
    expected = {path[len(root) :]: digest for path, digest in entries.items() if path.startswith(root)}
    different: List[str] = []
    rules = b""
    with zipfile.ZipFile(release.archive) as bundle:
        for name in release.names:
            content = bundle.read(release.root + name)
            if expected.get(name) not in (_git_id(content), _git_id(content.replace(b"\r\n", b"\n"))):
                different.append(name)
            elif posixpath.basename(name) == ".gitattributes":
                rules += content  # only of a file that is itself the one in Git
    missing = sorted(expected.keys() - set(release.names))
    if re.search(rb"export-subst|filter=|working-tree-encoding|\bident\b", rules):
        different = [name for name in different if name not in expected]
    return different + ([] if b"export-ignore" in rules else missing)


def plan_update(root: Path, shipped: Optional[Dict[str, str]], new: Dict[str, str], keep: Sequence[str] = ()) -> Plan:
    """What has to change in ``root`` for the release ``new``.

    Parameters
    ----------
    root
        The project folder.
    shipped
        The files of the installed release with their SHA-256. None if unknown: then nothing is removed,
        and every differing file counts as modified.
    new
        The files of the release to install.
    keep
        Paths or patterns such as "code/presets/*" that are never replaced or removed.
    """
    steps: List[Step] = []
    modified: List[str] = []
    kept: List[str] = []
    before = shipped or {}
    for name, after in sorted(new.items()):
        local = file_hash(root / name)
        if local == after:
            continue
        # Nothing of the user's is lost if the text is the one of the installed or of the new release.
        unchanged = not local or _same_text(root / name, local, (before.get(name, ""), after))
        if local and _matches(name, keep):
            if not _same_text(root / name, local, (after,)):
                kept.append(name)
            continue
        steps.append(Step(name, "replace" if local else "add", local, after))
        if not unchanged:
            modified.append(name)
    # On Windows, a file renamed only in upper and lower case is still the same file.
    current = {name.casefold() for name in new}
    for name, digest in sorted(before.items()):
        if name.casefold() in current:
            continue
        local = file_hash(root / name)
        if local and (_matches(name, keep) or not _same_text(root / name, local, (digest,))):
            kept.append(name)
        elif local:
            steps.append(Step(name, "remove", local, ""))
    return Plan(steps, modified, kept)


def apply_update(
    root: Path,
    release: Release,
    steps: Sequence[Step],
    backup: Path,
    details: Dict[str, Any],
    user_files: Sequence[Path] = (),
) -> None:
    """Back up every affected file, then change them; any failure puts all of them back.

    Parameters
    ----------
    root
        The project folder.
    release
        The release the steps were planned for.
    steps
        The approved steps. Nothing is changed if a file no longer matches them.
    backup
        A folder that does not exist yet.
    details
        JSON values to keep in the backup's record, such as the two versions.
    user_files
        Files the update leaves alone, of which the backup gets a copy too.
    """
    for step in steps:
        if file_hash(root / step.path) != step.before or (step.after and release.files.get(step.path) != step.after):
            raise OSError(f"{step.path} changed since the preview. Start the update again.")
    backup.mkdir(parents=True)
    for file in user_files:
        (backup / USER_DATA).mkdir(exist_ok=True)
        shutil.copy2(file, backup / USER_DATA)
    with zipfile.ZipFile(backup / BACKUP_FILES, "w", zipfile.ZIP_DEFLATED) as bundle:
        for step in steps:
            if step.before:
                bundle.write(root / step.path, step.path)
    _flush(backup / BACKUP_FILES)
    shutil.copyfile(__file__, backup / Path(__file__).name)
    _write_restore_file(backup)
    record = {
        **details,
        "root": os.path.relpath(root, backup),
        "steps": [list(step) for step in steps],
        "state": "applying",
    }
    _write_record(backup, record)
    try:
        for step in steps:
            if step.action == "remove":
                _remove(root, step.path)
            else:
                _write(root / step.path, release.read(step.path))
    except BaseException:
        restore(backup)
        raise
    _write_record(backup, {**record, "state": "done"})


def restore(backup: Path) -> Dict[str, Any]:
    """Put back the files from before an update, also one that was interrupted; returns its record.

    It can be repeated. A file changed since the update is first copied into the backup folder.
    """
    record = read_record(backup)
    root = (backup / record["root"]).resolve()
    _require_complete(backup, record)
    _write_record(backup, {**record, "state": "applying"})  # until every file is back
    with zipfile.ZipFile(backup / BACKUP_FILES) as bundle:
        for values in reversed(record["steps"]):
            step = Step(*values)
            _require_safe(step.path)
            target = root / step.path
            local = file_hash(target)
            if local and local not in (step.before, step.after):
                saved = backup / CHANGED_LATER / step.path
                saved.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(target, saved)
            if step.action == "add":
                if local:
                    _remove(root, step.path)
            elif local != step.before:
                _write(target, bundle.read(step.path))
    record["state"] = "restored"
    _write_record(backup, record)
    return record


def read_record(backup: Path) -> Dict[str, Any]:
    """The record of an update; its "state" is "applying", "done" or "restored"."""
    try:
        record = json.loads((backup / RECORD).read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise OSError(f"{backup} is not the backup of an app update: {error}") from error
    if not isinstance(record, dict) or not isinstance(record.get("steps"), list):
        raise OSError(f"{backup} is not the backup of an app update.")
    return record


def file_hash(path: Path) -> str:
    """The SHA-256 of a file, "" if there is none."""
    if path.is_dir():
        raise OSError(f"{path} is a folder, but the release has a file with this name.")
    digest = hashlib.sha256()
    try:
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
    except (FileNotFoundError, NotADirectoryError):
        return ""
    return digest.hexdigest()


def main() -> int:
    backup = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parent
    try:
        record = restore(backup.resolve())
    except OSError as error:
        print(f"The files could not be restored: {error}\nClose the app and try again.")
        return 1
    print(f"Version {record.get('from') or 'before the update'} is back. Run the Setup file in the app's folder now.")
    return 0


# --- Private helpers ---


def _require_safe(name: str) -> None:
    parts = PurePosixPath(name).parts
    if not parts or name.startswith("/") or "\\" in name or ":" in name or ".." in parts or parts[0].lower() == ".git":
        raise OSError(f"Unsafe path in the release: {name}")


def _git_id(content: bytes) -> str:
    """The ID that Git gives a file with this content; Git defines it as SHA-1."""
    return hashlib.sha1(b"blob %d\0" % len(content) + content).hexdigest()  # noqa: S324


def _same_text(path: Path, local: str, digests: Sequence[str]) -> bool:
    """Whether the file with the SHA-256 ``local`` has one of ``digests``, also with LF or CRLF line endings."""
    if local in digests:
        return True
    content = path.read_bytes()
    if b"\0" in content:  # not a text file
        return False
    unix = content.replace(b"\r\n", b"\n")
    return any(hashlib.sha256(text).hexdigest() in digests for text in (unix, unix.replace(b"\n", b"\r\n")))


def _matches(name: str, patterns: Sequence[str]) -> bool:
    path = name.casefold()
    for value in patterns:
        pattern = posixpath.normpath(value.replace("\\", "/").strip("/")).casefold()  # also "./code/presets"
        if fnmatch.fnmatchcase(path, pattern) or path.startswith(pattern + "/"):
            return True
    return False


def _require_complete(backup: Path, record: Dict[str, Any]) -> None:
    """Raise OSError, before anything is changed, when the saved files cannot all be read."""
    try:
        with zipfile.ZipFile(backup / BACKUP_FILES) as bundle:
            for values in record["steps"]:
                step = Step(*values)
                if step.before and hashlib.sha256(bundle.read(step.path)).hexdigest() != step.before:
                    raise OSError(f"{step.path} is damaged in {backup / BACKUP_FILES}.")
    except (zipfile.BadZipFile, zlib.error, EOFError, KeyError) as error:
        raise OSError(f"{backup / BACKUP_FILES} is damaged: {error}") from error


def _write(target: Path, contents: bytes) -> None:
    """Replace the file in one step, so an interruption leaves either the old or the new one."""
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name("~pyapp.tmp")
    temporary.write_bytes(contents)
    _flush(temporary)

    def replace() -> None:
        if target.exists():
            target.chmod(target.stat().st_mode | stat.S_IWRITE)
        temporary.replace(target)

    try:
        _retry(replace)
    finally:
        temporary.unlink(missing_ok=True)


def _remove(root: Path, name: str) -> None:
    target = root / name

    def remove() -> None:
        target.chmod(target.stat().st_mode | stat.S_IWRITE)
        target.unlink()

    _retry(remove)
    # An empty package folder would still be importable.
    for folder in target.parents:
        if folder == root:
            return
        if [entry.name for entry in folder.iterdir()] == ["__pycache__"]:
            shutil.rmtree(folder / "__pycache__", ignore_errors=True)
        try:
            folder.rmdir()
        except OSError:
            return


def _retry(action: Callable[[], None]) -> None:
    for attempt in range(ATTEMPTS):
        try:
            action()
            return
        except PermissionError:
            if attempt == ATTEMPTS - 1:
                raise
            time.sleep(DELAY_SECONDS)


def _flush(path: Path) -> None:
    with path.open("r+b") as stream:
        os.fsync(stream.fileno())


def _write_restore_file(backup: Path) -> None:
    lines = [
        "@echo off",
        "chcp 65001 >nul",
        "rem Puts back the app's files from before the update. Close the app first.",
        '"{}" -I -B "%~dp0{}" "%~dp0."'.format(sys.executable.replace("%", "%%"), Path(__file__).name),
        "pause",
    ]
    (backup / RESTORE_FILE).write_bytes(("\r\n".join(lines) + "\r\n").encode("utf-8"))


def _write_record(backup: Path, record: Dict[str, Any]) -> None:
    temporary = backup / (RECORD + ".tmp")
    temporary.write_text(json.dumps(record, indent=2), encoding="utf-8")
    _flush(temporary)
    temporary.replace(backup / RECORD)


if __name__ == "__main__":
    raise SystemExit(main())
