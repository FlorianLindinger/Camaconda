"""Swap a folder for a prepared new version once a process has ended, keeping the old one as a backup.

Run the helper from outside the folder it replaces. PyApp passes a status callback and waits
for the developer tool's window to close because its batch file lives inside that folder.

Standalone: copy this file anywhere. Standard library only; waiting for the process is Windows only.

    python launcher_swap.py CURRENT NEW BACKUP WAIT_PID [--versions CURRENT_VERSION TARGET_VERSION CURRENT_DIGEST NEW_DIGEST] [AFTER_COMMAND...]

AFTER_COMMAND (e.g. the new launcher's Setup) is offered once the swap has worked.
"""

from __future__ import annotations

import ctypes
import hashlib
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Callable, Dict, List, NamedTuple, Optional

SYNCHRONIZE = 0x00100000
WAIT_SECONDS = 600  # how long the developer may keep the old window open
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


def wait_for_process(pid: int, seconds: float = WAIT_SECONDS) -> None:
    """Return when process `pid` has ended (or at once if it is gone or this is not Windows)."""
    if os.name != "nt" or pid <= 0:
        return
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.restype = ctypes.c_void_p
    handle = kernel32.OpenProcess(SYNCHRONIZE, False, pid)
    if not handle:
        return
    try:
        kernel32.WaitForSingleObject(ctypes.c_void_p(handle), int(seconds * 1000))
    finally:
        kernel32.CloseHandle(ctypes.c_void_p(handle))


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


def main(argv: Optional[List[str]] = None, *, status: Optional[Callable[[str, str], None]] = None) -> int:
    arguments = sys.argv[1:] if argv is None else argv
    current, new, backup = (Path(value) for value in arguments[:3])
    wait_pid, after = int(arguments[3]), arguments[4:]
    title = "Update PyApp launcher"
    if status is None:
        status = _standalone_status
    status(title, "INPUT REQUIRED")
    print("Waiting for the developer tool's window to close ...")
    wait_for_process(wait_pid)
    status(title, "RUNNING")
    transaction = None
    if after[:1] == ["--versions"]:
        transaction = UpdateTransaction(current, new, backup, after[1], after[2], after[3], after[4])
        after = after[5:]
    try:
        cache_problem = transaction.activate() if transaction else swap(current, new, backup)
    except OSError as error:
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
    status(title, result)
    input("\nPress Enter to close this window.")
    return 0


# --- Private helpers ---


def _standalone_status(title: str, outcome: str) -> None:
    if os.name == "nt":
        ctypes.windll.kernel32.SetConsoleTitleW(f"{outcome} - {title}")


if __name__ == "__main__":
    raise SystemExit(main())
