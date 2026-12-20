"""Log files and crash reports for a program without a launcher, e.g. a compiled one.

start(name, folder) sends prints and errors into a new log file when the program has no console. When
the main script ends with an error, it saves a crash log and shows a message that offers to open it. A
crash of the interpreter itself ends the program at once, so the next start reports that one.
data_folder(name) is a good place for them: a folder in the user's Documents.

Standalone: copy this file anywhere, with text_dialog.py (shows the message) next to it in one package
folder, and leak_patterns.py when start() gets a report_url (needs it to remove personal data).
Standard library only (ctypes); Windows only.
"""

from __future__ import annotations

import atexit
import contextlib
import faulthandler
import os
import platform
import sys
import threading
import time
import traceback
import webbrowser
from pathlib import Path
from types import TracebackType
from typing import IO, Callable, List, NamedTuple, Optional, Tuple, Type
from urllib.parse import quote, urlencode

LOGS, CRASH_LOGS = "logs", "crash logs"
KEEP = 50  # files in each of the two folders; older ones are deleted
# How faulthandler starts its report of an interpreter crash.
_FATAL = ("Fatal Python error: ", "Windows fatal exception: ")
_ENDED = "Ended normally."
_TAIL_BYTES = 256 * 1024  # where that report is looked for: reading large logs completely would delay each start


def start(
    name: str, folder: str, version: str = "", console: bool = False, report_url: str = "", build: str = ""
) -> Optional[Path]:
    """Start logging; returns the log file, None with a console or where nothing can be written.

    Parameters
    ----------
    name
        The program's name in the log and the message.
    folder
        Gets the folders "logs" and "crash logs".
    version
        The program's version for the log. Default: not shown.
    console
        True: the program has a console. Prints stay there, and a crash is reported there too.
    report_url
        Address of a new issue, e.g. https://github.com/me/app/issues/new?template=bug.yml. The message
        then offers to open it, filled in with the error. Default: not offered.
    build
        How the program was built, for the log and the report, e.g. "PyInstaller, single file". Default: not shown.
    """
    # multiprocessing starts the same .exe again for every worker.
    if os.name != "nt" or "--multiprocessing-fork" in sys.argv:
        return None
    root = Path(folder)
    app = _App(name, version, report_url, build)
    header = f"{f'{name} {version}'.strip()}, started {time.strftime('%Y-%m-%d %H:%M:%S')}\n"
    header += f"Python {platform.python_version()}, {platform.platform()}\n"
    header += f"Compiled: {build}\n\n" if build else "\n"
    log: Optional[Path] = None
    try:
        for part in (LOGS, CRASH_LOGS):
            (root / part).mkdir(parents=True, exist_ok=True)
        if not console:
            _report_last_crash(app, root)
            log = _free_path(root / LOGS, "log")
            _redirect(log, header)
        for part in (LOGS, CRASH_LOGS):
            _delete_old(root / part)
    except OSError:
        log = None  # e.g. a full disk: the program still starts
    sys.excepthook = _crash_hook(app, root, header, log, sys.excepthook)
    return log


def system_line(name: str, version: str = "", build: str = "") -> str:
    """The program, Python, Windows and how it was built in one line, for a problem report."""
    line = f"App: {name} {version}".strip() + f", Python: {platform.python_version()}, Windows: {platform.platform()}"
    return f"{line}, Started: compiled .exe" + (f" ({build})" if build else "")


def data_folder(name: str) -> Path:
    """The folder ``name`` in the user's Documents, created if missing; in %LOCALAPPDATA% if that fails.

    Windows' "Controlled folder access" can block Documents for programs it does not know.
    """
    import ctypes
    from ctypes import wintypes

    get = ctypes.WinDLL("shell32").SHGetFolderPathW
    get.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR]
    found = ctypes.create_unicode_buffer(wintypes.MAX_PATH)
    personal = 5  # Documents, wherever it is, e.g. in OneDrive
    if get(None, personal, None, 0, found) == 0 and found.value:
        folder = Path(found.value, name)
        with contextlib.suppress(OSError):
            folder.mkdir(parents=True, exist_ok=True)
            return folder
    folder = Path(os.environ["LOCALAPPDATA"], name)
    folder.mkdir(parents=True, exist_ok=True)
    return folder


# --- Private helpers ---

_Hook = Callable[[Type[BaseException], BaseException, Optional[TracebackType]], object]
_URL_LIMIT = 7500  # GitHub refuses longer addresses


class _App(NamedTuple):
    name: str
    version: str
    report_url: str
    build: str = ""


def _redirect(log: Path, header: str) -> None:
    """Send prints, errors and interpreter crashes into ``log``, open until the program ends."""
    stream: IO[str] = log.open("w", encoding="utf-8", errors="backslashreplace", buffering=1)
    stream.write(header)
    empty = stream.tell()
    if sys.stdout is None or sys.stdout.name == os.devnull:
        sys.stdout = stream
    if sys.stderr is None or sys.stderr.name == os.devnull:
        sys.stderr = stream
    faulthandler.enable(stream)

    def finish() -> None:
        with contextlib.suppress(OSError, ValueError):
            unused = stream.tell() == empty
            stream.write(f"\n{_ENDED}\n")
            stream.flush()
            if unused:  # nothing to read in it
                faulthandler.disable()
                for output in ("stdout", "stderr"):
                    if getattr(sys, output) is stream:
                        setattr(sys, output, None)
                stream.close()
                log.unlink()

    atexit.register(finish)


def _crash_hook(app: _App, root: Path, header: str, log: Optional[Path], previous: _Hook) -> _Hook:
    def hook(kind: Type[BaseException], error: BaseException, trace: Optional[TracebackType]) -> None:
        previous(kind, error, trace)  # prints it, so it is in the log or the console
        # GUI toolkits also report errors in button clicks etc. here, and the program continues.
        if trace is None or not _in_main_script(trace) or issubclass(kind, KeyboardInterrupt):
            return
        details = "".join(traceback.format_exception(kind, error, trace))
        report = header
        if log is not None:
            with contextlib.suppress(OSError):
                report = log.read_text(encoding="utf-8")
        if details.strip() not in report:  # printed elsewhere, or in another format
            report += details
        path = _save_crash_log(root, report)
        summary = "".join(traceback.format_exception_only(kind, error)).strip()
        if log is None and sys.stderr is not None:
            if path is not None:
                print(f"\nCrash log: {path}", file=sys.stderr)
        else:
            _show_message(app, f"{app.name} stopped because of an error:\n\n{summary[-600:]}", path, details)
            if getattr(sys, "frozen", False):
                _end_without_second_message()

    return hook


def _end_without_second_message() -> None:
    """End like Python does, but before PyInstaller shows its own message about the same error."""
    with contextlib.suppress(Exception):
        getattr(threading, "_shutdown", lambda: None)()  # waits for threads that are not daemons
    with contextlib.suppress(Exception):
        getattr(atexit, "_run_exitfuncs", lambda: None)()
    for stream in (sys.stdout, sys.stderr):
        with contextlib.suppress(Exception):
            stream.flush()
    os._exit(1)


def _in_main_script(trace: TracebackType) -> bool:
    """Whether the error went through the main script's own lines, which ends the program."""
    frame = trace.tb_frame
    return frame.f_code.co_name == "<module>" and frame.f_globals.get("__name__") == "__main__"


def _report_last_crash(app: _App, root: Path) -> None:
    """Move logs that end with an interpreter crash to the crash logs and tell about the newest one."""
    newest: Optional[Path] = None
    details = ""
    for log in _files(root / LOGS):
        with contextlib.suppress(OSError):
            with log.open("rb") as stream:
                stream.seek(max(0, log.stat().st_size - _TAIL_BYTES))
                text = stream.read().decode("utf-8", "replace").replace("\r\n", "\n")
            if _ENDED in text[-100:] or not any(sign in text for sign in _FATAL):
                continue
            target = _free_path(root / CRASH_LOGS, "crash_log")
            log.replace(target)  # fails while another running copy writes to it
            newest = target
            details = text[max(text.rfind(sign) for sign in _FATAL) :]
    if newest is not None:
        text = f"{app.name} stopped unexpectedly the last time: its Python interpreter crashed."
        arguments = (app, text, newest, details)
        threading.Thread(target=_show_message, args=arguments, name="crash message", daemon=True).start()


def _save_crash_log(root: Path, report: str) -> Optional[Path]:
    with contextlib.suppress(OSError):
        path = _free_path(root / CRASH_LOGS, "crash_log")
        path.write_text(report, encoding="utf-8", errors="backslashreplace")
        return path
    return None


def _show_message(app: _App, text: str, path: Optional[Path], details: str) -> None:
    """Show the error with buttons for the crash log and the problem report; the first stays open for both."""
    choices: List[Tuple[str, Callable[[], object]]] = []
    if path is not None:
        text += f"\n\nThe report is saved in\n{path}"
        choices.append(("Open the crash log", lambda: os.startfile(path)))  # noqa: S606 - the file just written
    if app.report_url:
        choices.append(("Report the problem ...", lambda: webbrowser.open(_issue_address(app, details))))
    while True:
        answer = _ask(app.name, text, [label for label, _ in choices])
        if answer is None:
            return
        with contextlib.suppress(Exception):
            choices[answer][1]()


def _ask(title: str, text: str, labels: List[str]) -> Optional[int]:
    """An error message with these buttons and Close; returns the clicked one's index, None for Close."""
    from .text_dialog import show

    answer = show(title, text, [*labels, "Close"], default=len(labels))
    return answer if 0 <= answer < len(labels) else None


def _issue_address(app: _App, details: str) -> str:
    """The report page with the error filled in; the person sees and can change it before sending."""
    from .leak_patterns import clean_text

    system = system_line(app.name, app.version, app.build)
    log = clean_text(details.strip())
    title = f"Crash: {log.splitlines()[-1][:120]}" if log.startswith("Traceback") else "Crash of the Python interpreter"
    while True:
        # The fields of the template's bug form; another address gets them as the text.
        fields = {"title": title, "version": system, "log": log}
        if "template=" not in app.report_url:
            fields = {"title": title, "body": f"{system}\n\n{log}"}
        address = app.report_url + ("&" if "?" in app.report_url else "?") + urlencode(fields, quote_via=quote)
        if len(address) <= _URL_LIMIT or len(log) < 200:
            return address
        log = "... (shortened)\n" + log[len(log) // 4 :]  # the error is at the end


def _free_path(folder: Path, prefix: str) -> Path:
    """A new file name with the date and time; a number is added when two copies start together."""
    stem = f"{prefix}_{time.strftime('%Y-%m-%d_%H-%M-%S')}"
    path, number = folder / f"{stem}.txt", 2
    while path.exists():
        path = folder / f"{stem}_{number}.txt"
        number += 1
    return path


def _files(folder: Path) -> List[Path]:
    """The folder's own log files, oldest first."""
    return sorted(folder.glob("*log_????-??-??_??-??-??*.txt"))


def _delete_old(folder: Path) -> None:
    for path in _files(folder)[:-KEEP]:
        with contextlib.suppress(OSError):  # still in use
            path.unlink()
