"""Check the tracked release payload and exercise the real updater in a temporary project."""

from __future__ import annotations

import ctypes
import stat
import sys
import tempfile
from pathlib import Path

import _ui
import release
from _paths import CODE_DIR

sys.path.insert(0, str(CODE_DIR))
from pyapp.DONT_CHANGE.scripts.dev_tools import update_launcher
from pyapp.DONT_CHANGE.scripts.standalone import launcher_swap


def check_upgrade(candidate: Path, version: str, root: Path) -> None:
    """Simulate a customized older app, including a failed swap and a manual downgrade."""
    app = root / "code/pyapp"
    current = app / "DONT_CHANGE"
    backup = root / "old"
    staged = update_launcher.extract_launcher(candidate, root / "new")
    current.mkdir(parents=True)
    metadata = current / "pyapp_settings.py"
    original = b'LAUNCHER_VERSION = "0.0.0"\r\n'
    metadata.write_bytes(original)
    files = {
        root / "code/main.py": b"print('customer')",
        app / "developer_settings.py": b'program_name = "Customer"',
        app / "icons/icon.ico": (CODE_DIR / "pyapp/icons/icon.ico").read_bytes(),
        app / "generated/uv.lock": b"custom lock",
        root / "code/requirements.txt": b"idna==3.10",
    }
    for path, data in files.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    problem = update_launcher.update_problem(
        update_launcher.launcher_version(current), update_launcher.launcher_version(staged), True
    )
    if problem:
        raise RuntimeError(problem)
    # Deny delete sharing on the replacement directory. Windows must reject the second rename
    # after the old version moved to backup, leaving the original app usable on retry.
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateFileW.restype = ctypes.c_void_p
    handle = kernel.CreateFileW(str(staged), 1, 3, None, 3, 0x02000000, None)
    if handle == ctypes.c_void_p(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        try:
            launcher_swap.swap(current, staged, backup, attempts=1)
        except PermissionError as error:
            if not error.filename or metadata.read_bytes() != original or backup.exists():
                raise RuntimeError("A blocked update did not restore the original launcher.") from error
            print("Expected locked folder diagnostic:", error)
        else:
            raise RuntimeError("The locked replacement unexpectedly moved.")
    finally:
        kernel.CloseHandle(ctypes.c_void_p(handle))
    if launcher_swap.swap(current, staged, backup) or update_launcher.launcher_version(current) != version:
        raise RuntimeError("The launcher upgrade failed.")
    for path, data in files.items():
        if path.read_bytes() != data:
            raise RuntimeError(f"Upgrade changed {path}")
    if launcher_swap.swap(current, backup, staged) or metadata.read_bytes() != original:
        raise RuntimeError("Rollback failed.")
    for path, data in files.items():
        if path.read_bytes() != data:
            raise RuntimeError(f"Rollback changed {path}")


def main() -> int:
    version = release.current_version(release.read_text(release.SETTINGS_PATH)[0])
    files = release.tracked_launcher_files()
    with tempfile.TemporaryDirectory(prefix="pyapp-upgrade-") as folder:
        root = Path(folder)
        candidate = release.build_zip(version, files, destination=root)
        print(f"Launcher {version}, {len(files)} tracked files")
        check_upgrade(candidate, version, root)
        original = candidate.read_bytes()
        candidate.chmod(stat.S_IREAD)
        try:
            release.build_zip(version, files, destination=root)
        except PermissionError as error:
            print("Expected read-only ZIP diagnostic:", error)
            if candidate.read_bytes() != original:
                raise RuntimeError("A failed replacement damaged the release ZIP.") from error
        else:
            raise RuntimeError("A read-only ZIP was overwritten.")
        finally:
            candidate.chmod(stat.S_IWRITE)
    _ui.success("ZIP, locked update, retry, rollback and read-only destination passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(_ui.run(main))
