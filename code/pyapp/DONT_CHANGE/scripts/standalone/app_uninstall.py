"""Removes a compiled program and its files: asks first, waits until it is closed, uses the Recycle Bin.

Windows does not delete a running .exe, and a hidden helper script looks like malware to virus
scanners. So uninstall() works like usual uninstallers: it starts a copy of the .exe from the
temporary folder. finish() recognizes that start, waits until the program is closed and moves
everything to the Recycle Bin. Only the copy stays until Windows cleans its temporary files.

Standalone: copy this file anywhere, together with text_dialog.py (needs it next to it, in one
package folder). Standard library only (ctypes); Windows only.
"""

from __future__ import annotations

import contextlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Iterator, List, Sequence, Set

WAIT_SECONDS = 60.0  # for the program to close, before asking the user to close it
RETRY_SECONDS = 10.0  # for a file that a virus scanner still reads
REQUEST = "PYAPP_UNINSTALL"  # environment variable of the second start: what to delete, as JSON


def uninstall(name: str, places: Sequence[Path], folders: Sequence[Path], single_file: bool) -> bool:
    """Show what will be deleted and ask; True when the user agreed: the program must close then.

    Parameters
    ----------
    name
        The program's name, for the messages.
    places
        Files and folders of the program; missing ones are left out.
    folders
        Folders that hold them, deleted only when nothing else is in them.
    single_file
        Whether the .exe is the whole program. A program folder is not deleted, because people may
        have put other files into it: the user gets it shown instead.
    """
    program = program_path()
    found = list(dict.fromkeys(place.absolute() for place in places if place.exists()))
    for place in found:
        _refuse_shared_folder(place, [program, *(folder.absolute().parent for folder in folders)])
    if single_file:
        found.insert(0, program)
    if not _ask(name, question(name, found, folders, None if single_file else program.parent)):
        return False
    request = {
        "program": str(program),
        "delete": [str(place) for place in found],
        "folders": [str(folder) for folder in folders],
        "show": "" if single_file else str(program.parent),
    }
    env = {key: value for key, value in os.environ.items() if not key.startswith(("_PYI", "_MEI", "NUITKA_ONEFILE"))}
    env.update({REQUEST: json.dumps(request), "PYINSTALLER_RESET_ENVIRONMENT": "1"})
    for worker in [_copy(program), program] if single_file else [program]:
        try:
            # From another folder: a program cannot delete the folder it runs in.
            subprocess.Popen([str(worker)], env=env, cwd=os.environ.get("SYSTEMROOT"), close_fds=True)  # noqa: S603
        except OSError:  # a company may allow no programs there; the original shows the .exe at the end
            continue
        return True
    return False


def question(name: str, found: Sequence[Path], folders: Sequence[Path], program_folder: object = None) -> str:
    """The text of the confirmation: what is deleted, what stays."""
    lines = [f"Uninstall {name}?", "", "This moves to the Recycle Bin:"]
    lines += [f"  •  {place}  ({_size_text(place)})" for place in found]
    if not found:
        lines[-1] = "It has saved no files."
    kept = [folder for folder in folders if _other_files(folder, found)]
    if kept:
        lines += ["", "This stays, because it also holds other files:", *(f"  •  {folder}" for folder in kept)]
    if program_folder:
        lines += ["", "Delete the folder of the program yourself; it is shown at the end:", f"  •  {program_folder}"]
    return "\n".join([*lines, "", f"{name} closes now. Save your work first."])


def finish(name: str) -> None:
    """In the second start: delete what the user agreed to and end. Returns at once in a normal start."""
    text = os.environ.pop(REQUEST, "")
    if not text or os.name != "nt":
        return
    request = json.loads(text)
    while _others(Path(request["program"])):
        if not _wait(Path(request["program"])) and not _retry(name):
            os._exit(0)  # nothing was deleted
    left = [place for place in map(Path, request["delete"]) if place.exists() and not _recycle_patiently(place)]
    for folder in map(Path, request["folders"]):
        with contextlib.suppress(OSError):
            folder.rmdir()  # only an empty one
    if left:
        from .text_dialog import show as show_text

        text = "These could not be deleted. Delete them yourself:\n\n" + "\n".join(map(str, left))
        show_text(f"Uninstall {name}", text, ["Close"])
    else:
        text = f"{name} was uninstalled. You can restore its files from the Recycle Bin."
        if request["show"]:
            text += "\n\nThe program's folder is shown next. Delete it if you do not need anything in it."
        information = 0x40
        _message(name, text, information)
    show = request["show"] or (str(left[0]) if left else "")
    if show:
        explorer = Path(os.environ.get("SYSTEMROOT", r"C:\Windows"), "explorer.exe")
        subprocess.Popen(f'"{explorer}" /select,"{show}"')  # noqa: S603 - paths of this program
    os._exit(0)  # the main script must not start


def program_path() -> Path:
    """The .exe the user started. Nuitka's single file runs another one from a temporary folder."""
    outer = os.environ.get("NUITKA_ONEFILE_PARENT", "")
    found = _path_of(int(outer)) if outer.isdecimal() else ""
    return Path(found or _path_of(os.getpid()) or sys.executable)


def recycle(place: Path) -> bool:
    """Move a file or folder to the Recycle Bin. Windows asks first where it can only delete for good."""
    import ctypes
    from ctypes import wintypes

    class Operation(ctypes.Structure):
        if ctypes.sizeof(ctypes.c_void_p) == 4:
            _pack_ = 1
        _fields_ = (
            ("window", wintypes.HWND),
            ("function", wintypes.UINT),
            ("source", ctypes.c_void_p),
            ("target", ctypes.c_void_p),
            ("flags", ctypes.c_ushort),
            ("aborted", wintypes.BOOL),
            ("names", ctypes.c_void_p),
            ("title", ctypes.c_void_p),
        )

    delete = 3
    flags = (
        0x40 | 0x10 | 0x4 | 0x400 | 0x4000
    )  # undo, no confirmation, silent, no error window, warn before real deletion
    source = ctypes.create_unicode_buffer(str(place) + "\0")  # a list, so it ends with two zeros
    operation = Operation(function=delete, source=ctypes.addressof(source), flags=flags)
    ctypes.WinDLL("shell32").SHFileOperationW(ctypes.byref(operation))
    return not place.exists()


# --- Private helpers ---


def _copy(program: Path) -> Path:
    """The program's copy in the temporary folder; the program itself when that fails."""
    target = Path(tempfile.gettempdir(), f"uninstall {program.stem}", program.name)
    try:
        target.parent.mkdir(exist_ok=True)
        shutil.copyfile(str(program), str(target))
    except OSError:
        return program
    return target


def _refuse_shared_folder(place: Path, inside: Sequence[Path]) -> None:
    """A mistake in an app must not delete a folder that other programs use.

    ``inside``: more paths that must survive, with every folder above them.
    """
    names = ("USERPROFILE", "LOCALAPPDATA", "APPDATA", "PUBLIC", "PROGRAMDATA", "PROGRAMFILES", "SYSTEMROOT")
    shared = [Path(os.environ[name]) for name in names if os.environ.get(name)]
    home = Path(os.environ.get("USERPROFILE", ""))
    shared += [home / name for name in ("Desktop", "Documents", "Downloads", "Pictures", "Videos", "Music")]
    resolved = place.resolve()
    if any(resolved == path or resolved in path.parents for path in (item.resolve() for item in [*shared, *inside])):
        raise ValueError(f"uninstall() does not delete this folder: {place}")


def _files(place: Path) -> Iterator[Path]:
    return (path for path in place.rglob("*") if path.is_file()) if place.is_dir() else iter([place])


def _size_text(place: Path) -> str:
    total = 0
    for path in _files(place):
        with contextlib.suppress(OSError):
            total += path.stat().st_size
    return f"{total / 1e6:.0f} MB" if total >= 1e6 else f"{max(1, round(total / 1e3))} KB"


def _other_files(folder: Path, found: Sequence[Path]) -> bool:
    return folder.is_dir() and any(path not in found for path in folder.absolute().iterdir())


def _others(program: Path) -> List[int]:
    """The processes of other running copies of the program."""
    import ctypes
    from ctypes import wintypes

    own: Set[str] = {str(os.getpid()), str(os.getppid()), os.environ.get("NUITKA_ONEFILE_PARENT", "")}
    ids = (wintypes.DWORD * 16384)()
    used = wintypes.DWORD()
    ctypes.WinDLL("psapi").EnumProcesses(ids, ctypes.sizeof(ids), ctypes.byref(used))
    running = ids[: used.value // ctypes.sizeof(wintypes.DWORD)]
    wanted = os.path.normcase(str(program))
    return [each for each in running if str(each) not in own and os.path.normcase(_path_of(each)) == wanted]


def _path_of(process: int) -> str:
    """The .exe file of a process; "" when it ended or belongs to someone else."""
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32")
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.QueryFullProcessImageNameW.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        wintypes.LPWSTR,
        ctypes.POINTER(wintypes.DWORD),
    ]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    limited_information = 0x1000
    handle = kernel.OpenProcess(limited_information, False, process)
    if not handle:
        return ""
    size = wintypes.DWORD(32768)
    text = ctypes.create_unicode_buffer(size.value)
    done = kernel.QueryFullProcessImageNameW(handle, 0, text, ctypes.byref(size))
    kernel.CloseHandle(handle)
    return text.value if done else ""


def _wait(program: Path) -> bool:
    end = time.monotonic() + WAIT_SECONDS
    while time.monotonic() < end:
        if not _others(program):
            return True
        time.sleep(0.3)
    return False


def _recycle_patiently(place: Path) -> bool:
    end = time.monotonic() + RETRY_SECONDS
    while not recycle(place):
        if time.monotonic() > end:
            return False
        time.sleep(0.5)
    return True


def _ask(name: str, text: str) -> bool:
    from .text_dialog import show

    return show(f"Uninstall {name}", text, ["&Uninstall", "Cancel"], default=1) == 0


def _retry(name: str) -> bool:
    retry_cancel, warning, retry = 0x5, 0x30, 4
    text = f"{name} is still running, so nothing was deleted yet. Close all its windows, then choose Retry."
    return _message(name, text, warning | retry_cancel) == retry


def _message(name: str, text: str, style: int) -> int:
    import ctypes
    from ctypes import wintypes

    user = ctypes.WinDLL("user32")
    user.GetActiveWindow.restype = wintypes.HWND
    user.MessageBoxW.argtypes = [wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.UINT]
    foreground = 0x10000
    return user.MessageBoxW(user.GetActiveWindow(), text, f"Uninstall {name}", style | foreground)
