"""Swap a folder for a prepared new version once a process has ended, keeping the old one as a backup.

Run the helper from outside the folder it replaces. PyApp passes a status callback and waits
for the developer tool's window to close because its batch file lives inside that folder.

Standalone: copy this file anywhere. Standard library only; waiting for the process is Windows only.

    python launcher_swap.py CURRENT NEW BACKUP WAIT_PID [--versions CURRENT_VERSION TARGET_VERSION CURRENT_DIGEST NEW_DIGEST] [AFTER_COMMAND...]

AFTER_COMMAND (e.g. the new launcher's Setup) is offered once the swap has worked.
"""

from __future__ import annotations

import contextlib
import ctypes
import hashlib
import os
import re
import shutil
import stat
import subprocess
import sys
import time
from pathlib import Path
from typing import Callable, Dict, List, NamedTuple, Optional, TypeVar

T = TypeVar("T")
SYNCHRONIZE = 0x00100000
WAIT_SECONDS = 24 * 60 * 60  # how long the old window may stay open
KEPT_BACKUPS = 3  # of the launcher, and as many of the app
RENAME_ATTEMPTS = 60  # one per second: a running app or an editor may hold the folder briefly


def file_hashes(folder: Path) -> Dict[str, str]:
    """Hash release files only. Local runtime and tool caches change during normal use."""
    ignored = {"tmp", "__pycache__", ".ruff_cache", ".pytest_cache"}
    hashes = {}

    def unreadable(error: OSError) -> None:
        raise error

    for parent, directories, files in os.walk(folder, onerror=unreadable):
        directories[:] = [name for name in directories if name not in ignored]
        for name in files:
            path = Path(parent) / name
            digest = hashlib.sha256()
            with path.open("rb") as stream:
                for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                    digest.update(chunk)
            hashes[path.relative_to(folder).as_posix()] = digest.hexdigest()
    return hashes


def fingerprint(files: Dict[str, str]) -> str:
    """Bind the approval to both relative names and contents."""
    digest = hashlib.sha256()
    for name in sorted(files):
        digest.update(name.encode("utf-8") + b"\0" + files[name].encode("ascii"))
    return digest.hexdigest()


class UpdateTransaction(NamedTuple):
    """The two versions approved together and the paths used for activation."""

    current: Path
    new: Path
    backup: Path
    installed: str
    target: str
    current_digest: str
    new_digest: str

    def activate(self) -> Optional[OSError]:
        """Serialize the version check and both renames outside the replaceable tree."""
        self.backup.parent.mkdir(parents=True, exist_ok=True)
        with (self.backup.parent / "activation.lock").open("a+b") as lock:
            if os.name == "nt":
                import msvcrt

                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            for folder, expected in ((self.current, self.installed), (self.new, self.target)):
                text = (folder / "pyapp_settings.py").read_text(encoding="utf-8")
                match = re.search(r'(?m)^LAUNCHER_VERSION = "([^"]+)"', text)
                if not match or match.group(1) != expected:
                    raise OSError(f"{folder} no longer matches approved version {expected}. Run update-launcher again.")
            return swap(self.current, self.new, self.backup, approval=self)

    def verify_contents(self) -> None:
        for folder, expected in ((self.current, self.current_digest), (self.new, self.new_digest)):
            if fingerprint(file_hashes(folder)) != expected:
                raise OSError(f"{folder} changed since the update preview. Run update-launcher again.")


def wait_for_process(pid: int, seconds: float = WAIT_SECONDS) -> bool:
    """Whether process `pid` ended within `seconds`; True at once if it is gone or this is not Windows."""
    if os.name != "nt" or pid <= 0:
        return True
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.restype = ctypes.c_void_p
    handle = kernel32.OpenProcess(SYNCHRONIZE, False, pid)
    if not handle:
        return True
    try:
        return kernel32.WaitForSingleObject(ctypes.c_void_p(handle), int(seconds * 1000)) == 0  # 258: timeout
    finally:
        kernel32.CloseHandle(ctypes.c_void_p(handle))


def change_when_closed(
    wait_pid: int, change: Callable[[], T], refuse_if_running: Optional[Callable[[], None]] = None
) -> T:
    """Replace files that the old window and the app use: wait, check, then return what ``change`` returns.

    Parameters
    ----------
    wait_pid
        The process of the old window. OSError if it is still open after WAIT_SECONDS.
    change
        Replaces the files.
    refuse_if_running
        Raises if the app is running: it may have been started during the wait.
    """
    # cmd.exe would go on reading the old window's batch file in the middle of the new version.
    if not wait_for_process(wait_pid):
        raise OSError("The old window is still open. Close it, then update again.")
    if refuse_if_running is not None:
        refuse_if_running()
    return change()


def remove_old_backups(folder: Path, name: str, state: Optional[Callable[[Path], str]] = None) -> int:
    """Delete all but the newest KEPT_BACKUPS backups after an update that worked; return how many.

    Parameters
    ----------
    folder
        The folder of the backups.
    name
        Pattern of the whole folder name; the names must sort by time. Other folders are left alone.
    state
        Returns the state of an app backup: "done", "restored" (does not count as one of the newest), or
        anything else for one that may still be needed to repair the app and is kept.
    """
    removed = kept = 0
    backups = [path for path in folder.iterdir() if re.fullmatch(name, path.name) and path.is_dir()]
    for backup in sorted(backups, key=lambda path: path.name, reverse=True):
        found = state(backup) if state else "done"
        if found not in ("done", "restored"):
            continue
        if kept < KEPT_BACKUPS:
            kept += found == "done"
            continue
        # Renamed first: a backup that is only partly deleted must not look like a complete one.
        leftover = backup.with_name("x-" + backup.name[-10:])
        try:
            backup.rename(leftover)
        except OSError:  # in use: the next update tries again
            continue
        removed += 1
    for leftover in folder.glob("x-*"):
        if re.fullmatch(r"x-\d{10}", leftover.name):
            _delete(leftover)
    return removed


def swap(
    current: Path,
    new: Path,
    backup: Path,
    attempts: int = RENAME_ATTEMPTS,
    delay: float = 1.0,
    *,
    approval: Optional[UpdateTransaction] = None,
) -> Optional[OSError]:
    """current -> backup, new -> current; if a rename fails, everything is put back as it was.

    The old folder's tmp contents (local caches) are then copied into the new one, so they stay.
    Returns the error of that copy (the new version is active anyway), or None.
    """
    if not new.is_dir():
        raise FileNotFoundError(f"The new version is missing: {new}")
    if backup.exists():
        raise FileExistsError(f"The backup folder already exists: {backup}")
    backup.parent.mkdir(parents=True, exist_ok=True)
    for attempt in range(attempts):
        if approval:
            approval.verify_contents()
        try:
            current.rename(backup)
            break
        except OSError:
            if attempt == attempts - 1:
                raise
            time.sleep(delay)
    try:
        new.rename(current)
    except OSError as install_error:
        for attempt in range(attempts):
            try:
                backup.rename(current)
                break
            except OSError as rollback_error:
                if attempt == attempts - 1 or current.exists():
                    raise OSError(
                        f"Install failed ({install_error}). Restore failed ({rollback_error}). Backup: {backup}"
                    ) from rollback_error
                time.sleep(delay)
        raise
    # The swap is done: a failed copy must not be reported as a failed update.
    if (backup / "tmp").is_dir():
        try:
            shutil.copytree(backup / "tmp", current / "tmp", dirs_exist_ok=True)
        except OSError as error:  # shutil.Error is an OSError too
            return error
    return None


def main(
    argv: Optional[List[str]] = None,
    *,
    status: Optional[Callable[[str, str], None]] = None,
    refuse_if_running: Optional[Callable[[], None]] = None,
) -> int:
    """Wait, swap and offer AFTER_COMMAND; nothing changes while the old window or the app is still open."""
    arguments = sys.argv[1:] if argv is None else argv
    current, new, backup = (Path(value) for value in arguments[:3])
    wait_pid, after = int(arguments[3]), arguments[4:]
    title = "Update PyApp launcher"
    if status is None:
        status = _standalone_status
    status(title, "INPUT REQUIRED")
    print("Waiting for the developer tool's window to close ...")
    transaction = None
    if after[:1] == ["--versions"]:
        transaction = UpdateTransaction(current, new, backup, after[1], after[2], after[3], after[4])
        after = after[5:]

    def change() -> Optional[OSError]:
        status(title, "RUNNING")
        return transaction.activate() if transaction else swap(current, new, backup)

    try:
        cache_problem = change_when_closed(wait_pid, change, refuse_if_running)
    except (OSError, RuntimeError) as error:  # RuntimeError: the launcher's SetupError
        print(f"\nThe update did not finish: {error}")
        print(f"Launcher folder {current}: {'present' if current.is_dir() else 'missing'}.")
        if backup.is_dir() and not current.exists():
            print(
                f"Backup available at {backup}. Close running apps and restore it to the missing launcher folder before retrying."
            )
        else:
            print("Close running apps and editors before retrying.")
        status(title, "FAILED")
        input("Press Enter to close this window.")
        return 1
    if transaction and new.name == "new":
        try:
            new.parent.rmdir()
        except OSError:
            print(f"Update completed. Staging folder still present: {new.parent}")
    print(f"\nUpdated {current}.\nThe previous version is kept in {backup}.")
    if cache_problem is not None:
        print(f"\nThe local caches (tmp) were not all copied over: {cache_problem}")
        print(f"The new version works without them; they are still in {backup / 'tmp'}.")
    result = "CHECK OUTPUT" if cache_problem is not None else "DONE"
    if after:
        status(title, "INPUT REQUIRED")
    if after and input("\nPress Enter to run Setup with the new version now (s = skip): ").strip().lower() != "s":
        # The command the developer tool named: the new launcher's own Setup.
        env = {**os.environ, "PYAPP_TERMINAL_TITLE": title}
        status("Setup", "RUNNING")
        setup = subprocess.run(after, cwd=str(current.parent), env=env, check=False)  # noqa: S603
        if setup.returncode:
            result = "CHECK OUTPUT"
    if result == "DONE" and transaction:
        _tidy(backup.parent)
    status(title, result)
    input("\nPress Enter to close this window.")
    return 0


# --- Private helpers ---


def _tidy(backups: Path) -> None:
    try:
        removed = remove_old_backups(backups, r"\d{12}")
    except OSError as error:  # the update itself worked
        print(f"Old backups could not be deleted: {error}")
    else:
        if removed:
            print(f"Deleted {removed} older launcher backup(s); the newest {KEPT_BACKUPS} stay.")


def _delete(folder: Path) -> None:
    """Delete a folder as far as possible, also read-only files; links in it are not followed."""
    for parent, _, names in os.walk(folder):
        for name in names:
            path = Path(parent, name)
            with contextlib.suppress(OSError):
                if not path.is_symlink():
                    path.chmod(path.stat().st_mode | stat.S_IWRITE)
    shutil.rmtree(folder, ignore_errors=True)


def _standalone_status(title: str, outcome: str) -> None:
    if os.name == "nt":
        ctypes.windll.kernel32.SetConsoleTitleW(f"{outcome} - {title}")


if __name__ == "__main__":
    raise SystemExit(main())
