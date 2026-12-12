"""Swap a folder for a prepared new version once a process has ended, keeping the old one as a backup.

The developer tool update-launcher copies this file to the temporary folder and starts it there, so
it runs outside the folder it replaces, after the tool's own window (whose batch file lives in that
folder) has closed.

Standalone: copy this file anywhere. Standard library only; waiting for the process is Windows only.

    python launcher_swap.py CURRENT NEW BACKUP WAIT_PID [AFTER_COMMAND...]

AFTER_COMMAND (e.g. the new launcher's Setup) is offered once the swap has worked.
"""

from __future__ import annotations

import ctypes
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import List, Optional

SYNCHRONIZE = 0x00100000
WAIT_SECONDS = 600  # how long the developer may keep the old window open
RENAME_ATTEMPTS = 60  # one per second: a running app or an editor may hold the folder briefly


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
    current: Path, new: Path, backup: Path, attempts: int = RENAME_ATTEMPTS, delay: float = 1.0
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
        try:
            current.rename(backup)
            break
        except OSError:
            if attempt == attempts - 1:
                raise
            time.sleep(delay)
    try:
        new.rename(current)
    except OSError:
        backup.rename(current)
        raise
    # The swap is done: a failed copy must not be reported as a failed update.
    if (backup / "tmp").is_dir():
        try:
            shutil.copytree(backup / "tmp", current / "tmp", dirs_exist_ok=True)
        except OSError as error:  # shutil.Error is an OSError too
            return error
    return None


def main(argv: Optional[List[str]] = None) -> int:
    arguments = sys.argv[1:] if argv is None else argv
    current, new, backup = (Path(value) for value in arguments[:3])
    wait_pid, after = int(arguments[3]), arguments[4:]
    title = "Update PyApp launcher"
    if os.name == "nt":
        ctypes.windll.kernel32.SetConsoleTitleW(title)
    print("Waiting for the developer tool's window to close ...")
    wait_for_process(wait_pid)
    try:
        cache_problem = swap(current, new, backup)
    except OSError as error:
        print(f"\nThe update did not finish: {error}")
        print(f"{current} is unchanged. Close running apps and editors that use it, then run update-launcher again.")
        input("Press Enter to close this window.")
        return 1
    print(f"\nUpdated {current}.\nThe previous version is kept in {backup}.")
    if cache_problem is not None:
        print(f"\nThe local caches (tmp) were not all copied over: {cache_problem}")
        print(f"The new version works without them; they are still in {backup / 'tmp'}.")
    if after and input("\nPress Enter to run Setup with the new version now (s = skip): ").strip().lower() != "s":
        # The command the developer tool named: the new launcher's own Setup.
        env = {**os.environ, "PYAPP_TERMINAL_TITLE": title}
        subprocess.run(after, cwd=str(current.parent), env=env, check=False)  # noqa: S603
    input("\nPress Enter to close this window.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
