"""Log files and crash reports for a program without a launcher, e.g. a compiled one.

start(name, folder) sends prints and errors into a new log file when the program has no console. When
the main script ends with an error, it saves a crash log and shows a message that offers to open it. A
crash of the interpreter itself ends the program at once, so the next start reports that one.
data_folder(name) is a good place for them: a folder in the user's Documents.

Standalone: copy this file with text_dialog.py and clipboard.py for the crash message, and
leak_patterns.py when start() gets a report_url (to remove personal data).
Standard library only (ctypes); Windows only.
"""

from __future__ import annotations

import atexit
import contextlib
import faulthandler
import os
import platform
import re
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
VARIABLES = "_variables"  # added to the name of the crash log for the file with the variable values
VARIABLES_MAX_BYTES = 1_000_000  # larger files are slow to open
LOG_NAME, CRASH_LOG_NAME = "log_%Y-%m-%d_%H-%M-%S.txt", "crash_log_%Y-%m-%d_%H-%M-%S.txt"
KEEP = 50  # files in each of the two folders; older ones are deleted
# How faulthandler starts its report of an interpreter crash.
_FATAL = ("Fatal Python error: ", "Windows fatal exception: ")
_ENDED = "Ended normally."
_TAIL_BYTES = 256 * 1024  # where that report is looked for: reading large logs completely would delay each start


def start(
    name: str,
    folder: str,
    version: str = "",
    console: bool = False,
    report_url: str = "",
    build: str = "",
    *,
    file_names: Tuple[str, str] = (LOG_NAME, CRASH_LOG_NAME),
    on_crash: Optional[Callable[[Optional[Path], str], bool]] = None,
    quiet: bool = False,
    variables: Optional[Callable[[BaseException, str], str]] = None,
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
    file_names
        Names of the logs and the crash logs with strftime codes. A number is added to a name that exists.
    on_crash
        Called with the crash log and the error when the main script failed. True: show no message then.
    quiet
        True: do not tell about an interpreter crash of the last run; its log still moves to the crash logs.
    variables
        Called with an error and its traceback; returns the values of its variables, which are saved in a file of
        their own beside the crash log, because they can be secret. Default: no such file.
    """
    global _active
    # multiprocessing starts the same .exe again for every worker.
    if os.name != "nt" or "--multiprocessing-fork" in sys.argv:
        return None
    root = Path(folder)
    app = _App(name, version, report_url, build, file_names, on_crash, variables)
    header = f"{f'{name} {version}'.strip()}, started {time.strftime('%Y-%m-%d %H:%M:%S')}\n"
    header += f"Python {platform.python_version()}, {platform.platform()}\n"
    header += f"Compiled: {build}\n\n" if build else "\n"
    log: Optional[Path] = None
    try:
        for part in (LOGS, CRASH_LOGS):
            (root / part).mkdir(parents=True, exist_ok=True)
        if not console:
            _report_last_crash(app, root, quiet)
            log = _free_path(root / LOGS, file_names[0])
            _redirect(log, header)
        for part, pattern in zip((LOGS, CRASH_LOGS), file_names):
            _delete_old(root / part, pattern)
    except OSError:
        log = None  # e.g. a full disk: the program still starts
    sys.excepthook = _crash_hook(app, root, header, log, sys.excepthook)
    _active = _Active(app, root, header, log)
    return log


def save_error(error: BaseException, note: str = "") -> Optional[Path]:
    """Write a crash log for an error the program handled; None before start() or when it cannot be written."""
    if _active is None:
        return None
    title = "Handled error (the program kept running)" + (f": {note}" if note else "")
    details = "".join(traceback.format_exception(type(error), error, error.__traceback__))
    report = _printed(_active.log, _active.header)
    path = _save_crash_log(_active.root, f"{report}\n{title}\n\n{details}", _active.app.file_names[1])
    _save_variables(_active.app, path, error, details)
    return path


def system_line(name: str, version: str = "", build: str = "") -> str:
    """The program, Python, Windows and how it was built in one line, for a problem report."""
    line = f"App: {name} {version}".strip() + f", Python: {platform.python_version()}, Windows: {platform.platform()}"
    return f"{line}, Started: compiled .exe" + (f" ({build})" if build else "")


def data_folder(name: str) -> Path:
    """The folder ``name`` in the user's Documents, created if missing; in %LOCALAPPDATA% if that fails.

    Windows' "Controlled folder access" can block Documents for programs it does not know.
    """
    documents = _windows_documents()
    if documents is not None:
        folder = documents / name
        with contextlib.suppress(OSError):
            folder.mkdir(parents=True, exist_ok=True)
            return folder
    folder = Path(os.environ["LOCALAPPDATA"], name)
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def documents_folder() -> Path:
    """Find Documents, including when Windows redirects it."""
    return _windows_documents() or Path.home() / "Documents"


# --- Private helpers ---


def _windows_documents() -> Optional[Path]:
    if os.name != "nt":
        return None
    import ctypes
    from ctypes import wintypes

    get = ctypes.WinDLL("shell32").SHGetFolderPathW
    get.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR]
    found = ctypes.create_unicode_buffer(wintypes.MAX_PATH)
    personal = 5  # Documents, wherever it is, e.g. in OneDrive
    if get(None, personal, None, 0, found) == 0 and found.value:
        return Path(found.value)
    return None


_Hook = Callable[[Type[BaseException], BaseException, Optional[TracebackType]], object]
_URL_LIMIT = 7500  # GitHub refuses longer addresses


class _App(NamedTuple):
    name: str
    version: str
    report_url: str
    build: str = ""
    file_names: Tuple[str, str] = (LOG_NAME, CRASH_LOG_NAME)
    on_crash: Optional[Callable[[Optional[Path], str], bool]] = None
    variables: Optional[Callable[[BaseException, str], str]] = None


class _Active(NamedTuple):
    app: _App
    root: Path
    header: str
    log: Optional[Path]


_active: Optional[_Active] = None  # what start() set up, for save_error()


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
                    current = getattr(sys, output)
                    # With log prefixes, a splitter writes to the log.
                    if current is stream or getattr(current, "log_stream", None) is stream:
                        setattr(sys, output, None)
                stream.close()
                log.unlink()

    atexit.register(finish)


def _crash_hook(app: _App, root: Path, header: str, log: Optional[Path], previous: _Hook) -> _Hook:
    def hook(kind: Type[BaseException], error: BaseException, trace: Optional[TracebackType]) -> None:
        previous(kind, error, trace)  # prints it, so it is in the log or the console
        # GUI toolkits also report errors in button clicks etc. here, and the program continues.
        if trace is None or not _in_main_script(trace):
            return
        if issubclass(kind, KeyboardInterrupt):
            if log is not None and getattr(sys, "frozen", False):
                _end_without_second_message()
            return
        details = "".join(traceback.format_exception(kind, error, trace))
        report = _printed(log, header)
        # Printed elsewhere or in another format? Line by line, because a log can have prefixes.
        if not all(line in report for line in details.splitlines()):
            report += details
        path = _save_crash_log(root, report, app.file_names[1])
        variables = _save_variables(app, path, error, details)
        summary = "".join(traceback.format_exception_only(kind, error)).strip()
        silent = app.on_crash is not None and app.on_crash(path, summary[-600:])
        if log is None and sys.stderr is not None:
            if path is not None:
                print(f"\nCrash log: {path}", file=sys.stderr)
            if variables is not None:
                print(f"Variable values: {variables}", file=sys.stderr)
        else:
            if not silent:
                text = f"{app.name} stopped because of an error:\n\n{summary[-600:]}"
                _show_message(app, text, path, details, variables)
            if getattr(sys, "frozen", False):
                _end_without_second_message()

    return hook


def _printed(log: Optional[Path], header: str) -> str:
    """What the program printed so far, with the header; only the header with a console."""
    if log is not None:
        with contextlib.suppress(OSError):
            return log.read_text(encoding="utf-8")
    return header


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


def native_fault_text(log: Path) -> str:
    """Return the native traceback of an interrupted run, if the log contains one."""
    with contextlib.suppress(OSError):
        with log.open("rb") as stream:
            stream.seek(max(0, log.stat().st_size - _TAIL_BYTES))
            text = stream.read().decode("utf-8", "replace").replace("\r\n", "\n")
        if _ENDED not in text[-100:]:
            start = max(text.rfind(sign) for sign in _FATAL)
            if start >= 0:
                return text[start:]
    return ""


def _report_last_crash(app: _App, root: Path, quiet: bool = False) -> None:
    """Move logs that end with an interpreter crash to the crash logs and tell about the newest one."""
    newest: Optional[Path] = None
    details = ""
    for log in _files(root / LOGS, app.file_names[0]):
        fault = native_fault_text(log)
        if not fault:
            continue
        with contextlib.suppress(OSError):
            target = _free_path(root / CRASH_LOGS, app.file_names[1])
            log.replace(target)  # fails while another running copy writes to it
            newest = target
            details = fault
    if newest is not None and not quiet:
        text = f"{app.name} stopped unexpectedly the last time: its Python interpreter crashed."
        arguments = (app, text, newest, details)
        threading.Thread(target=_show_message, args=arguments, name="crash message", daemon=True).start()


def _save_crash_log(root: Path, report: str, pattern: str) -> Optional[Path]:
    with contextlib.suppress(OSError):
        path = _free_path(root / CRASH_LOGS, pattern)
        path.write_text(report, encoding="utf-8", errors="backslashreplace")
        return path
    return None


def _save_variables(app: _App, crash_log: Optional[Path], error: BaseException, details: str) -> Optional[Path]:
    """Write the variable values beside the crash log; None without any or when they are too large."""
    if app.variables is None or crash_log is None:
        return None
    with contextlib.suppress(Exception):  # e.g. a variable that cannot be shown
        data = app.variables(error, details).encode("utf-8", "backslashreplace")
        if data and len(data) <= VARIABLES_MAX_BYTES:
            path = _variables_file(crash_log)
            path.write_bytes(data)
            return path
    return None


def _variables_file(crash_log: Path) -> Path:
    return crash_log.with_name(crash_log.stem + VARIABLES + crash_log.suffix)


def _show_message(app: _App, text: str, path: Optional[Path], details: str, variables: Optional[Path] = None) -> None:
    """Show the error and keep the dialog open until the user closes it."""
    from .clipboard import copy_to_clipboard

    choices: List[Tuple[str, Callable[[], object]]] = []
    if path is not None:
        text += f"\n\nThe report is saved in\n{path}"
        choices.append(("Open the crash log", lambda: os.startfile(path)))  # noqa: S606 - the file just written
    text += "\n\nIf you share the report, check it for passwords first."
    if variables is not None:
        text += f"\n\nThe values of its variables, which can contain passwords or personal data, are in\n{variables}"
    if app.report_url:
        choices.append(("Report the problem ...", lambda: webbrowser.open(_issue_address(app, details))))
    choices.append(("Copy traceback", lambda: copy_to_clipboard(_cleaned(details))))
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
    system = system_line(app.name, app.version, app.build)
    log = _cleaned(details.strip())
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


def _cleaned(text: str) -> str:
    """The text without secrets, personal data and what the app hides, to share it."""
    from .leak_patterns import clean_text

    return clean_text(text)


def _free_path(folder: Path, pattern: str) -> Path:
    """A new file name from the pattern; a number is added when it exists, e.g. two copies start together."""
    first = folder / time.strftime(pattern)
    path, number = first, 2
    while path.exists():
        path = first.with_name(f"{first.stem}_{number}{first.suffix}")
        number += 1
    return path


def _files(folder: Path, pattern: str) -> List[Path]:
    """The folder's own log files, oldest first: named like the pattern or like the default one."""

    def literal(text: str) -> str:
        # Strict about digits: a loose pattern could match, and later delete, files of the user.
        parts = re.split(r"(%[#-]?[a-zA-Z%])", text)
        codes = [
            r"\d+" if part[-1] in "YymdHIMSfjuwUWVG" else "%" if part[-1] == "%" else r"[\w ]+" for part in parts[1::2]
        ]
        return "".join(re.escape(plain) + code for plain, code in zip(parts[::2], [*codes, ""]))

    def expression(name: str) -> str:
        path = Path(name)
        return literal(path.stem) + r"(_\d+)?" + literal(path.suffix)

    default = LOG_NAME if folder.name == LOGS else CRASH_LOG_NAME
    own = re.compile("|".join(expression(name) for name in (pattern, default)))
    found = []
    for path in folder.iterdir():
        with contextlib.suppress(OSError):
            if own.fullmatch(path.name) and path.is_file():
                found.append((path.stat().st_mtime, path.name, path))
    return [path for _, _, path in sorted(found)]


def _delete_old(folder: Path, pattern: str) -> None:
    for path in _files(folder, pattern)[:-KEEP]:
        for file in (path, _variables_file(path)):
            with contextlib.suppress(OSError):  # still in use, or no variable values
                file.unlink()
