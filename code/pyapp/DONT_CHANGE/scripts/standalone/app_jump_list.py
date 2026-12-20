"""The right-click menu (jump list) of a program that registers it itself, e.g. a compiled app.

start(entries) returns at once; a background thread writes the menu a few seconds later and never
disturbs the program: any problem only means that the menu is missing. Windows finds the menu by
the program's .exe file (or the AppUserModelID it sets), so nothing has to be installed.

Standalone: copy this file anywhere, together with jump_list.py and com_tools.py (needs both next
to it, in one package folder). Standard library only (ctypes); Windows only.
"""

from __future__ import annotations

import os
import sys
import threading
import time
from pathlib import Path
from typing import List, Optional, Sequence, Tuple

Entry = Tuple[str, str, str, str]  # title, kind ("folder", "url" or "separator"), address, icon name

# An app may set its own AppUserModelID at its start; the menu has to be written for that one.
DELAY_SECONDS = 3.0


def start(entries: Sequence[Entry], icon_folder: str = "", delay: float = DELAY_SECONDS) -> Optional[threading.Thread]:
    """Write the menu in the background; returns the thread, None where there is no menu to write.

    Parameters
    ----------
    entries
        The menu from top to bottom. "folder" opens the folder or file in its address; without
        one, the folder of the program's .exe file.
    icon_folder
        Folder with <icon name>.ico files that stays on the PC. A missing icon becomes the program's own
        (Explorer's for the folder).
    delay
        Seconds to wait first.
    """
    # multiprocessing starts the same .exe again for every worker.
    if os.name != "nt" or not entries or "--multiprocessing-fork" in sys.argv:
        return None
    thread = threading.Thread(target=_write, args=(list(entries), icon_folder, delay), name="jump list", daemon=True)
    thread.start()
    return thread


# --- Private helpers ---


def _write(entries: List[Entry], icon_folder: str, delay: float) -> None:
    time.sleep(delay)
    try:
        from .jump_list import SEPARATOR, Task, set_tasks

        program = _program_path()
        system = Path(os.environ["SYSTEMROOT"])
        tasks: List[Task] = []
        for title, kind, address, icon in entries:
            picture = Path(icon_folder, f"{icon}.ico")
            own = str(picture) if icon_folder and picture.is_file() else ""
            if kind == "separator":
                tasks.append(SEPARATOR)
            elif kind == "folder":
                explorer = str(system / "explorer.exe")
                target = address or str(Path(program).parent)
                tasks.append(Task(title, explorer, f'"{target}"', own or explorer))
            else:
                # Opens the default browser; unlike explorer.exe it takes any address.
                tasks.append(
                    Task(
                        title,
                        str(system / "System32" / "rundll32.exe"),
                        f"url.dll,FileProtocolHandler {address}",
                        own or program,
                    )
                )
        set_tasks(_app_id(), tasks)
    except Exception:  # noqa: S110 - the menu is an extra; there is no log to write to in a shipped program
        pass


def _program_path() -> str:
    """The running .exe file; sys.executable is not it in a Nuitka build."""
    import ctypes

    buffer = ctypes.create_unicode_buffer(32768)
    ctypes.WinDLL("kernel32").GetModuleFileNameW(None, buffer, len(buffer))
    return buffer.value


def _app_id() -> str:
    """The AppUserModelID this process set for itself; "" without one (Windows then uses the .exe file)."""
    import ctypes

    text = ctypes.c_wchar_p()
    get = ctypes.WinDLL("shell32").GetCurrentProcessExplicitAppUserModelID
    get.argtypes = [ctypes.POINTER(ctypes.c_wchar_p)]
    get.restype = ctypes.c_long
    return (text.value or "") if get(ctypes.byref(text)) == 0 else ""
