"""Console output of the development tools, with the same look as the launcher's own windows.

Launcher status indicators are optional. Verification must still work when launcher imports fail.
"""

from __future__ import annotations

import contextlib
import os
import re
import sys
from pathlib import Path
from typing import Callable, Iterable, Optional, Sequence, Tuple

HEADING = "\x1b[1;36m"  # bold cyan
GOOD = "\x1b[1;37;42m"  # white on green
WARNING = "\x1b[1;30;43m"  # black on yellow
ERROR = "\x1b[1;37;41m"  # white on red
DIM = "\x1b[90m"  # grey
RESET = "\x1b[0m"


def strip_ansi(text: str) -> str:
    """Remove terminal CSI sequences when parsing colored diagnostics; retain original display text."""
    return re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", text)


def use_utf8(stream: object) -> None:
    """The rules and markers below do not exist in the legacy code pages used for redirected output.

    Decided by the encoding, not isatty(): Windows reports the NUL device as a terminal, but Python
    only uses UTF-8 for real consoles, so "> nul" (or /dev/null) would otherwise crash.
    """
    reconfigure = getattr(stream, "reconfigure", None)
    if reconfigure is not None and (getattr(stream, "encoding", "") or "").lower().replace("-", "") != "utf8":
        reconfigure(encoding="utf-8", errors="replace")


for _stream in (sys.stdout, sys.stderr):
    use_utf8(_stream)

_console_prepared = False
_progress_shown = False


def run(main: Callable[[], Optional[int]], failure_context: str = "") -> Optional[int]:
    """Run a tool: problems it expects become a short message, programming errors keep their traceback.

    In a terminal, a check that takes a while first says how long it usually does.
    """
    inner = False
    if interactive():
        import _hidden_desktop  # only the tools, which have this folder on their import path, get here

        # A run on the hidden desktop belongs to the same tool outside it, which prints and waits for both.
        inner = _hidden_desktop.is_hidden()
    if interactive() and not inner:
        import _durations

        note = _durations.announcement(sys.argv)
        if note:
            info(note)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        import _github_summary  # like _durations

        main = _github_summary.reporting(main, Path(sys.argv[0]).stem)
    try:
        if interactive() and not inner and os.environ.get("PYAPP_TOOL") == Path(sys.argv[0]).name:
            return _run_interactive(main)
        return main()
    except KeyboardInterrupt:
        warn("Stopped with Ctrl+C.")
        if not inner:
            _wait_after_interrupt()
        return 130
    except (OSError, RuntimeError) as problem:  # includes timeouts and missing files
        if failure_context:
            info(f'{failure_context} Click "Show Command Output" for details.')
        error(problem)
        return 1


def _run_interactive(main: Callable[[], Optional[int]]) -> Optional[int]:
    """Only the tool named by the batch wrapper owns the window, not its child checks."""
    from _paths import CODE_DIR

    sys.path.insert(0, str(CODE_DIR))
    try:
        from pyapp.DONT_CHANGE.scripts import console_tools
    except Exception:
        # Keep the checker usable even if the launcher being checked has a syntax error.
        console_tools = None
    finally:
        sys.path.pop(0)
    if console_tools is None:
        return main()

    name = Path(sys.argv[0]).stem
    title = Path(os.environ.get("PYAPP_TERMINAL_TITLE") or name).stem
    with console_tools.tool_progress(title.replace("_", " ")):
        code = main()
        if code == 130:
            console_tools.finish_tool("CANCELLED")
        elif code == 2 and name in ("check_all", "verify_launcher"):
            console_tools.finish_tool("CHECK OUTPUT")
        elif code:
            console_tools.finish_tool("FAILED")
        elif name == "release" and ("--quick" in sys.argv or "--skip-tests" in sys.argv):
            console_tools.finish_tool("CHECK OUTPUT")
        elif name.startswith(("check_", "test_", "verify_")):
            console_tools.finish_tool("PASSED")
        return code


def _wait_after_interrupt() -> None:
    """Keep the output readable: cmd's "Terminate batch job (Y/N)?" comes next, and "Y" closes the window."""
    owns_window = os.environ.get("PYAPP_TOOL") == Path(sys.argv[0]).name
    if not owns_window or os.environ.get("PYAPP_ENTRYPOINT_NO_PAUSE") == "1" or not interactive():
        return
    if sys.stdin is not None and sys.stdin.isatty():
        with contextlib.suppress(EOFError, KeyboardInterrupt):
            input("Press Enter to continue.")


def _interactive() -> bool:
    return bool(sys.stdout is not None and sys.stdout.isatty())


def interactive() -> bool:
    """A person watches in a terminal (not an editor's Git output or a redirected file)."""
    return _interactive()


def done(label: str, ok: bool, seconds: float, note: str = "") -> None:
    """One finished step: "  ✓ label   1.2 s" (✗ in red when it failed)."""
    mark = styled("✓", "\x1b[32m") if ok else styled("✗", "\x1b[31m")
    _say(f"  {mark} {label.ljust(34)} {styled(f'{seconds:4.1f} s', DIM)}" + (f"  {styled(note, DIM)}" if note else ""))


def _prepare_console() -> None:
    """The classic Windows console only understands colors after this switch."""
    global _console_prepared
    if _console_prepared or os.name != "nt":
        return
    _console_prepared = True
    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32
        for handle_id in (-11, -12):  # stdout, stderr
            handle = kernel32.GetStdHandle(handle_id)
            mode = ctypes.c_uint32()
            if kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
                kernel32.SetConsoleMode(handle, mode.value | 0x0004)  # ENABLE_VIRTUAL_TERMINAL_PROCESSING
    except (AttributeError, OSError):
        pass  # plain escape codes are only a cosmetic problem


def styled(text: object, style: str) -> str:
    """Color terminals and opted-in CI logs; respect NO_COLOR and FORCE_COLOR=0."""
    forced = os.environ.get("FORCE_COLOR", "")
    color = _interactive() or forced not in ("", "0") or os.environ.get("GITHUB_ACTIONS") == "true"
    if "NO_COLOR" in os.environ or forced == "0" or not color:
        return str(text)
    _prepare_console()
    return f"{style}{text}{RESET}"


def _say(text: str = "") -> None:
    global _progress_shown
    if _progress_shown:
        print("\r\x1b[K", end="")
        _progress_shown = False
    print(text, flush=True)


def _badge(label: str, style: str, message: object) -> None:
    lines = str(message).split("\n")
    indent = " " * (len(label) + 3)
    _say("\n".join([styled(f" {label} ", style) + " " + lines[0]] + [indent + line for line in lines[1:]]))


def blank_line() -> None:
    _say()


def heading(title: str, width: int = 72) -> None:
    """A section: a blank line, then "── title ───"."""
    _say()
    _say(styled(f"── {title} " + "─" * max(3, width - len(title) - 4), HEADING))


def step(message: object) -> None:
    """Something that may take a while."""
    _say(styled("»", HEADING) + " " + str(message))


def info(message: object) -> None:
    _say(styled(message, DIM))


def success(message: object) -> None:
    _badge("OK", GOOD, message)


def warn(message: object) -> None:
    _badge("!", WARNING, message)


def error(message: object) -> None:
    _badge("ERROR", ERROR, message)


def progress(message: object) -> None:
    """Replace the previous progress text; nothing is printed when the output is redirected."""
    global _progress_shown
    if _interactive():
        _prepare_console()
        print("\r\x1b[K" + styled(message, DIM), end="", flush=True)
        _progress_shown = True


def file_link(path: Path, line: Optional[int] = None) -> str:
    """A link that opens the file, at the line if given: "file:///D:/x/app.py#L12".

    VS Code makes these clickable (Ctrl+click) in "Show Command Output", where a plain
    "app.py:12" is only text; its terminal, Windows Terminal and browsers open them too.
    """
    return path.resolve().as_uri() + (f"#L{line}" if line else "")


def fields(rows: Iterable[Tuple[str, object]], indent: int = 2) -> None:
    """Aligned "label   value" rows."""
    rows = list(rows)
    width = max((len(label) for label, _ in rows), default=0)
    for label, value in rows:
        _say(" " * indent + styled(label.ljust(width), DIM) + "  " + str(value))


def table(headers: Sequence[str], rows: Iterable[Sequence[object]], indent: int = 2) -> None:
    """Columns as wide as their content; every column but the last is aligned right."""
    text_rows = [[str(cell) for cell in row] for row in rows]
    widths = [max([len(header)] + [len(strip_ansi(row[i])) for row in text_rows]) for i, header in enumerate(headers)]

    def line(cells: Sequence[str]) -> str:
        parts = [" " * (width - len(strip_ansi(cell))) + cell for cell, width in zip(cells[:-1], widths)]
        return " " * indent + "  ".join([*parts, cells[-1]])

    _say(styled(line(headers), DIM))
    for row in text_rows:
        _say(line(row))


def check_result(result: str) -> str:
    """Highlight a check outcome and keep any explanation readable."""
    if result == "passed":
        return styled(result, GOOD)
    status, separator, detail = result.partition(":")
    if status.lower() == "failed":
        return styled(status, ERROR) + separator + detail
    return result
