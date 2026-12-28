"""How a run ended, and what stays of it in the log folder: notes, the exit mode and the app's raw output."""

from __future__ import annotations

import contextlib
import json
import re
import time
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from pyapp.DONT_CHANGE import pyapp_settings as paths
from pyapp.DONT_CHANGE.scripts.diagnostics import note_ignored
from pyapp.DONT_CHANGE.scripts.launcher_ui import OUTPUT_LOG_SUFFIX
from pyapp.DONT_CHANGE.scripts.runtime._pyapp_exit import (
    EXIT_MODE_FOR_WRAPPER_EXIT,
    ExitMode,
    exit_code_is_success,
)


def log_note(log_path: str, text: str) -> None:
    """Append one marked line about the run to the log, e.g. how it ended; never raises.

    The lines start with "----" and the time, so they stand out from the app's own prints.
    """
    if not log_path:
        return
    try:
        Path(log_path).parent.mkdir(parents=True, exist_ok=True)
        with Path(log_path).open("a", encoding="utf-8") as stream:
            stream.write(f"---- {time.strftime('%Y-%m-%d %H:%M:%S')}  {text}\n")
    except OSError:
        note_ignored("write a run note into the log")


LOG_NOTE = re.compile(r"---- \d{4}-\d\d-\d\d \d\d:\d\d:\d\d  ")


def remove_log_without_prints(log_path: str) -> bool:
    """Delete the log if it holds nothing but the launcher's own notes (log_note); True if it did."""
    try:
        with Path(log_path).open(encoding="utf-8", errors="replace") as stream:
            if not all(LOG_NOTE.match(line) for line in stream):
                return False
        Path(log_path).unlink()
        return True
    except OSError:
        note_ignored("remove a log without prints")
        return False


def duration_text(seconds: float) -> str:
    """3.2 s, 2 min 10 s, 1 h 5 min."""
    if seconds < 60:
        return f"{seconds:.1f} s"
    minutes, seconds = divmod(int(seconds), 60)
    if minutes < 60:
        return f"{minutes} min {seconds} s"
    hours, minutes = divmod(minutes, 60)
    return f"{hours} h {minutes} min"


def exit_mode_for(run_dir: Path, code: int) -> Tuple[int, Optional[int], bool]:
    """How the app ended, from its exit code and the wrapper's result.json: (mode, native, hard_exit).

    native is the exit code for NO_REPORT, else None. hard_exit: exit code 0 without a report.
    """
    try:
        result = json.loads((run_dir / "result.json").read_text(encoding="utf-8"))
        if result["wrapper_exit_code"] != code:
            raise ValueError("Abrupt exit during shutdown")
        return EXIT_MODE_FOR_WRAPPER_EXIT[code], None, False
    except FileNotFoundError:
        if code == 0:
            # main.py ended Python itself with exit code 0, e.g. os._exit(0) past hanging threads:
            # a normal end, only without the report (and without atexit handlers).
            return ExitMode.SUCCESS, None, True
        return ExitMode.NO_REPORT, code, False  # native crash, os._exit(1), killed, ...
    except (OSError, ValueError, KeyError):
        # No matching completion report: e.g. ended abruptly while shutting down.
        return ExitMode.NO_REPORT, code, False


def successful_application_exit(mode: int, run_dir: Path) -> bool:
    """Normal return, or SystemExit with None/integer zero."""
    if mode == ExitMode.SUCCESS:
        return True
    if mode == ExitMode.APP_EXIT:
        report = exit_summary(run_dir, mode)
        return report.get("kind", report.get("exception_type")) == "SystemExit" and exit_code_is_success(
            report.get("system_exit_code")
        )
    return False


def exit_summary(run_dir: Path, mode: int) -> Dict[str, Any]:
    """Read the small outcome first, falling back for late background errors and old wrappers."""
    with contextlib.suppress(OSError, ValueError):
        result = json.loads((run_dir / "result.json").read_text(encoding="utf-8"))
        if (
            isinstance(result, dict)
            and result.get("kind")
            and EXIT_MODE_FOR_WRAPPER_EXIT.get(result.get("wrapper_exit_code", -1)) == mode
        ):
            return result
    if mode != ExitMode.SUCCESS:
        with contextlib.suppress(OSError, ValueError):
            report = json.loads((run_dir / "traceback.json").read_text(encoding="utf-8"))
            if isinstance(report, dict):
                return report
    return {}


def end_note(mode: int, run_dir: Path, native: Optional[int], seconds: float, hard_exit: bool = False) -> str:
    """How the run ended, in words, for the log: normal end, exit code, error, Ctrl+C, Stop, crash.

    ``hard_exit``: a success with exit code 0 but without the wrapper's report, e.g. os._exit(0).
    """
    after = f"after {duration_text(seconds)}"
    if (run_dir / paths.STOP_REQUEST_FILE_NAME).exists():
        return f"Stopped by the Stop shortcut (or a replacing start) {after}."
    if (run_dir / paths.TIMEOUT_FILE_NAME).exists():
        return f"Stopped by execution_timeout_seconds {after}."
    if mode == ExitMode.SUCCESS:
        if hard_exit:
            return f"Ended with exit code 0 {after} but without the launcher's report, e.g. os._exit(0): counted as a normal end."
        outcome = exit_summary(run_dir, mode)
        if outcome.get("kind") == "SystemExit":
            return f"Ended with sys.exit({outcome.get('system_exit_code')!r}) {after}."
        return f"Ended normally {after} (exit code 0)."
    if mode == ExitMode.NO_REPORT:
        code = (native or 0) & 0xFFFFFFFF
        return f"Python ended without finishing its report {after}: exit code {code} ({code:#010x}), e.g. a hard crash, a forced end or os._exit()."
    report = exit_summary(run_dir, mode)
    kind = report.get("kind", report.get("exception_type", ""))
    if kind == "KeyboardInterrupt":
        return f"Stopped with Ctrl+C {after}."
    if kind == "SystemExit":
        return f"Ended with sys.exit({report.get('system_exit_code')!r}) {after}."
    if report.get("summary"):
        return f"Ended with an error {after}: {report['summary']}"
    if kind:
        chain = report.get("chain") or [{}]
        lines = [line for line in (chain[-1].get("exception_only") or []) if line.strip()]
        return f"Ended with an error {after}: " + (lines[-1].strip() if lines else kind)
    return f"Ended with a problem in the launcher {after}; see the crash log."


# The last part of what the app printed before its wrapper took over the output (see save_early_output).
EARLY_OUTPUT_LIMIT = 1_048_576


def save_early_output(raw_path: str, early_output: bytes) -> None:
    """Keep what the app printed if its wrapper never set up the raw output file.

    That happens when the interpreter or the wrapper fails right at the start; the wrapper then
    cannot merge the output into the log, and the console may be gone (no terminal).
    """
    if raw_path and early_output and not Path(raw_path).exists():
        try:
            Path(raw_path).write_bytes(early_output)
        except OSError:
            note_ignored("save the early output")


def keep_raw_output(raw_path: str, log_path: str, mode: int, run_dir: Path) -> None:
    """Move the raw output next to the log as evidence of a failure, or delete it.

    While the app runs it lives in the run folder (tmp/runs/<id>), out of the log folder. After a
    normal end the log contains all of it, and an empty one is evidence of nothing (Ctrl+C, a
    closed window); only a failure with output leaves <log>.output.log next to the log.
    """
    if not raw_path:
        return
    raw = Path(raw_path)
    try:
        if not raw.is_file():
            return
        if successful_application_exit(mode, run_dir) or raw.stat().st_size == 0 or not log_path:
            raw.unlink()
            return
        target = Path(log_path + OUTPUT_LOG_SUFFIX)
        try:
            raw.replace(target)
        except OSError:
            # A child program of the app may still have it open, which forbids moving it on
            # Windows: keep a copy as evidence; the run folder is deleted with the next launch.
            import shutil

            shutil.copyfile(raw, target)
    except OSError:
        note_ignored("keep or remove the raw output")
