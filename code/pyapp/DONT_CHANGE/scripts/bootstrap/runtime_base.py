"""What the bootstrap's modules share: folders, messages, settings, version rules, running programs, downloads.

Standard library only, and no import from this folder: the launcher uses parts of it too.
"""

from __future__ import annotations

import contextlib
import msvcrt
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from http.client import HTTPException
from pathlib import Path
from typing import Dict, Generator, List, Optional, Tuple

BOOTSTRAP_DIR = Path(__file__).resolve().parent
DONT_CHANGE_DIR = BOOTSTRAP_DIR.parents[1]
BACKEND_DIR = DONT_CHANGE_DIR.parent
TEMPORARY_DIR = DONT_CHANGE_DIR / "tmp"
GENERATED_DIR = BACKEND_DIR / "generated"
USER_DATA_DIR = Path(os.environ.get("LOCALAPPDATA") or Path(os.environ.get("USERPROFILE", "~")) / "AppData" / "Local")
DOWNLOAD_TIMEOUT_SECONDS = 300  # without any data
DOWNLOAD_DEADLINE_SECONDS = 900  # in all: a download that keeps trickling must end, too
# uv --version, uv python find/list and Python probes answer in seconds; a hung one must not stall the start.
CAPTURE_TIMEOUT_SECONDS = 300
# Windows error codes of a program that was refused rather than broken.
POLICY_ERRORS = {5, 225, 1260, 4551}
Settings = Dict[str, object]

start_problems: List[str] = []


class BootstrapError(Exception):
    """A problem with a message for the user; no traceback needed."""


# ---------------------------------------------------------------- output


def enable_colors() -> None:
    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32
        handle = kernel32.GetStdHandle(-11)
        mode = ctypes.c_uint32()
        if kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
            kernel32.SetConsoleMode(handle, mode.value | 0x0004)
    except (AttributeError, OSError):
        pass  # plain escape codes are only a cosmetic problem


def console_cursor() -> Optional[Tuple[int, int]]:
    """Column and row of the cursor; None without a console or in its last row, where output scrolls instead."""
    try:
        import ctypes
        from ctypes import wintypes

        class ScreenBufferInfo(ctypes.Structure):
            _fields_ = (
                ("size", wintypes._COORD),
                ("cursor", wintypes._COORD),
                ("attributes", wintypes.WORD),
                ("window", wintypes.SMALL_RECT),
                ("maximum_window", wintypes._COORD),
            )

        kernel32 = ctypes.WinDLL("kernel32")
        kernel32.GetStdHandle.restype = wintypes.HANDLE
        kernel32.GetConsoleScreenBufferInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(ScreenBufferInfo)]
        info = ScreenBufferInfo()
        if not kernel32.GetConsoleScreenBufferInfo(kernel32.GetStdHandle(-11), ctypes.byref(info)):
            return None
        return None if info.cursor.Y >= info.size.Y - 1 else (info.cursor.X, info.cursor.Y)
    except (AttributeError, OSError):
        return None


def clear_checking_line(before: Optional[Tuple[int, int]]) -> None:
    """Remove "Checking uv and Python ..." (resolve_runtime.bat) if nothing, e.g. uv, printed after it.

    before is console_cursor() from the start. In a log, the line stays.
    """
    if before is not None and before[0] == 0 and before[1] > 0 and console_cursor() == before:
        print("\x1b[1A\x1b[2K", end="", flush=True)


def step(message: str) -> None:
    """Same look as the Python side (scripts/console_tools.py)."""
    marker = "\x1b[1;36m»\x1b[0m" if sys.stdout.isatty() else "»"
    print(f"{marker} {message}", flush=True)


def show_error(message: str) -> None:
    badge = "\x1b[1;37;41m ERROR \x1b[0m" if sys.stdout.isatty() else " ERROR "
    print(f"\n{badge} {message}\n", flush=True)
    show_failure_dialog(message)


def show_failure_dialog(message: str) -> None:
    """Shortcuts start this window minimized, where an error could go unnoticed."""
    if os.environ.get("PYAPP_ENTRYPOINT_NO_PAUSE") == "1":
        return  # Setup's window is visible
    try:
        import ctypes

        ctypes.windll.user32.MessageBoxW(None, message, "PyApp launcher", 0x10 | 0x10000)
    except (AttributeError, OSError):
        pass  # the window has the message too


def explain_start_failure(path: object, error: OSError) -> str:
    """Why a program would not start, in words that tell the user what to do."""
    if getattr(error, "winerror", None) in POLICY_ERRORS:
        return (
            f'Windows refused to start "{path}". A company policy (AppLocker, Windows Defender Application Control) '
            "or an antivirus program may block programs in this folder. Ask your IT department to allow it or to name "
            "a folder where programs may run: a copy of the project made with the make_self_contained dev tool works "
            "there with its own uv and Python."
        )
    return f'"{path}" could not be started: {error}'


# ---------------------------------------------------------------- settings


def read_settings(text: str) -> Settings:
    """The [bootstrap] settings: top-level, one-line plain literals only. Like Python, the last definition wins."""
    result: Settings = {}
    for line in text.splitlines():
        match = re.match(r"^([A-Za-z_][A-Za-z0-9_]*)\s*(?::[^=]*)?=\s*(.*)$", line)
        if not match:
            continue
        name, raw = match.group(1), match.group(2).strip()
        if raw[:1] in ('"', "'"):
            end = raw.find(raw[0], 1)
            if end < 0:
                result.pop(name, None)
            else:
                result[name] = raw[1:end]
        else:
            token = re.split(r"[\s#]", raw, maxsplit=1)[0]
            if token in ("True", "False", "None"):
                result[name] = {"True": True, "False": False, "None": None}[token]
            else:
                result.pop(name, None)  # not a plain literal: use the default
    return result


def setting(settings: Settings, name: str, default: object) -> object:
    return settings.get(name, default)


def assert_choice(name: str, value: object, choices: Tuple[str, ...]) -> None:
    if value not in choices:
        raise BootstrapError(
            f"developer_settings.py: {name} = '{value}' is not valid. Use one of: {', '.join(choices)}."
        )


# ---------------------------------------------------------------- versions


def version_tuple(text: str) -> Optional[Tuple[int, ...]]:
    """Numbers of a version, padded to four, so that 0.11 and 0.11.0 are equal; None if there are none."""
    clean = re.sub(r"[^0-9.].*$", "", text).strip(".")
    if not clean:
        return None
    parts = [int(part) for part in clean.split(".")[:4]]
    return tuple(parts + [0] * (4 - len(parts)))


def version_satisfies(version: Optional[str], spec: str) -> bool:
    """ "" = any; "0.11.32" = exact; ">=0.9,<1" etc.; "~=0.11" = compatible release."""
    if not spec.strip():
        return True
    actual = version_tuple(version or "")
    if actual is None:
        return False
    for raw_clause in spec.split(","):
        clause = raw_clause.strip()
        if not clause:
            continue
        # Dot-separated whole numbers only: "0..9" or "1." would reach int("") below.
        # scripts/settings/settings_validation.py UV_VERSION_CLAUSE validates with the same pattern.
        match = re.fullmatch(r"(>=|<=|==|!=|~=|>|<)?\s*([0-9]+(?:\.[0-9]+)*)", clause)
        if not match:
            raise BootstrapError(f"developer_settings.py: uv_version clause '{clause}' is not understood.")
        operator, text = match.group(1), match.group(2)
        wanted = version_tuple(text) or ()
        if operator == "~=":
            prefix = text.split(".")[:-1]
            if actual < wanted or list(map(str, actual[: len(prefix)])) != prefix:
                return False
        elif not {
            ">=": actual >= wanted,
            "<=": actual <= wanted,
            ">": actual > wanted,
            "<": actual < wanted,
            "!=": actual != wanted,
        }.get(operator or "==", actual == wanted):
            return False
    return True


def exact_version(spec: str) -> Optional[str]:
    match = re.fullmatch(r"\s*(?:==)?\s*([0-9]+\.[0-9]+\.[0-9]+)\s*", spec)
    return match.group(1) if match else None


# ---------------------------------------------------------------- running programs


def run_captured(executable: object, arguments: List[str]) -> Tuple[int, List[str]]:
    """(exit code, non-empty output lines). A program that cannot start counts as failed and is remembered."""
    try:
        # The uv and Python chosen by this bootstrap, with fixed arguments.
        completed = subprocess.run(  # noqa: S603
            [str(executable), *arguments], capture_output=True, check=False, timeout=CAPTURE_TIMEOUT_SECONDS
        )
    except OSError as error:
        start_problems.append(explain_start_failure(executable, error))
        return 1, []
    except subprocess.TimeoutExpired:
        start_problems.append(f"{executable} {' '.join(arguments)} did not finish within {CAPTURE_TIMEOUT_SECONDS} s.")
        return 1, []
    output = completed.stdout.decode("utf-8", "replace").splitlines()
    return completed.returncode, [line for line in output if line.strip()]


def run_live(executable: object, arguments: List[str]) -> int:
    try:
        # The uv chosen by this bootstrap, with fixed arguments.
        return subprocess.run([str(executable), *arguments], check=False).returncode  # noqa: S603
    except OSError as error:
        raise BootstrapError(explain_start_failure(executable, error)) from error


def download(url: str, target: Path) -> None:
    """Uses Windows' proxy settings and certificate store, which also suits company networks."""
    try:
        # Fixed HTTPS addresses for uv's releases and GitHub's release API.
        request = urllib.request.Request(url, headers={"User-Agent": "PyApp-Template"})  # noqa: S310
        deadline = time.monotonic() + DOWNLOAD_DEADLINE_SECONDS
        with urllib.request.urlopen(request, timeout=DOWNLOAD_TIMEOUT_SECONDS) as response, target.open("wb") as stream:  # noqa: S310
            while True:
                chunk = response.read(1 << 16)
                if not chunk:
                    break
                stream.write(chunk)
                if time.monotonic() > deadline:
                    raise OSError(f"it took longer than {DOWNLOAD_DEADLINE_SECONDS // 60} minutes")
    except (OSError, HTTPException) as error:  # HTTPException: the connection ended early
        raise BootstrapError(
            f"Could not download {url}: {error}. A firewall or proxy may block it. Ask your IT department to allow "
            "github.com and api.github.com, or copy a folder made with the make_self_contained dev tool to this PC."
        ) from error


def range_specifier(value: str) -> Optional[str]:
    """Mirrors range_specifier in scripts/standalone/python_request.py: ">=3.12,<3.15" for "3.12-3.14"."""
    match = re.fullmatch(r"\s*(\d+(?:\.\d+){0,2})\s*-\s*(\d+(?:\.\d+){0,2})\s*", value)
    if not match:
        return None
    low, high = (tuple(int(part) for part in end.split(".")) for end in match.groups())
    if high + (0,) * (3 - len(high)) < low + (0,) * (3 - len(low)):
        low, high = high, low
    upper = "<=" + ".".join(map(str, high)) if len(high) == 3 else "<" + ".".join(map(str, (*high[:-1], high[-1] + 1)))
    return ">=" + ".".join(map(str, low)) + "," + upper


@contextlib.contextmanager
def file_lock(path: Path, busy_message: str) -> Generator[None, None, None]:
    """An exclusive lock on path, waiting up to 10 minutes; Windows releases it after a crash."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as stream:
        deadline = time.monotonic() + 600
        waiting = False
        while True:
            try:
                stream.seek(0)
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
                break
            except OSError as error:
                if time.monotonic() > deadline:
                    raise BootstrapError(busy_message) from error
                if not waiting:
                    step(f"{busy_message} Waiting up to 10 minutes ...")
                    waiting = True
                time.sleep(0.1)
        try:
            yield
        finally:
            stream.seek(0)
            msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
