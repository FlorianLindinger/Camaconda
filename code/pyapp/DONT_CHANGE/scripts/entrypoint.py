"""Runs every launcher tool with one error, exit-code and acknowledgement policy.

scripts/bootstrap/run.bat starts `python -I -S -X utf8 entrypoint.py <tool.py> [arguments]`. The tool
is a plain module with a main() function; the optional module variables `fail_message` (text
with {e}) and `pause_on_success` (keep the window open after success) customize the policy.
"""

from __future__ import annotations

import contextlib
import os
import runpy
import sys
from pathlib import Path
from typing import Optional, Sequence, Union

if __name__ == "__main__":
    # -I leaves the script folder off sys.path; make "pyapp...." importable (the code folder).
    # Appended, not inserted first: most standard-library imports happen later and lazily, and an
    # app module such as code/random.py or code/signal.py must not replace them in the launcher.
    sys.path.append(os.path.normpath(str((Path(__file__).parent / ".." / ".." / "..").absolute())))

from pyapp.DONT_CHANGE.scripts.diagnostics import note_ignored
from pyapp.DONT_CHANGE.scripts.errors import LaunchCancelled, NeedsVisibleConsole, SettingsError, SetupError

if __name__ == "__main__" and os.environ.get("PYAPP_STARTUP_PROFILE"):
    from pyapp.DONT_CHANGE.scripts.startup_profile import mark

    mark("python")


INTERRUPTED = 130  # the conventional exit code after Ctrl+C; run.bat knows it too


def normalize_exit_code(value: object) -> int:
    """Convert a return or SystemExit value to a process code, printing nonnumeric errors."""
    if value is None:
        return 0
    if isinstance(value, int):
        return value
    print(value, file=sys.stderr)
    return 1


def acknowledge(message: str) -> None:
    """Wait for interactive acknowledgement unless an outer launcher owns the prompt."""
    # An outer launcher can own the final prompt and preserve native-crash output.
    if os.environ.get("PYAPP_ENTRYPOINT_NO_PAUSE") == "1":
        return
    _wait_for_enter(message)


def acknowledge_failure() -> None:
    """Wait after a failure, unless scripts/bootstrap/run.bat does that itself once this process has ended.

    run.bat waits after any failure (also when Python cannot even start this file), so asking here
    as well would make the user press a key twice.
    """
    if os.environ.get("PYAPP_BATCH_PAUSES_ON_FAILURE") == "1":
        return
    acknowledge("Press Enter to close this window.")


def acknowledge_interrupt() -> None:
    """Wait after Ctrl+C, so that the output stays readable.

    Always here, never in the calling batch file: after Ctrl+C, cmd first asks "Terminate batch job (Y/N)?",
    and "Y" closes the window at once. Batch files that set PYAPP_ENTRYPOINT_NO_PAUSE=1 because they wait
    themselves need this too; they set PYAPP_PAUSE_AFTER_CTRL_C=1.
    """
    if os.environ.get("PYAPP_HIDDEN_START") == "1":
        return
    if os.environ.get("PYAPP_ENTRYPOINT_NO_PAUSE") == "1" and os.environ.get("PYAPP_PAUSE_AFTER_CTRL_C") != "1":
        return
    _wait_for_enter("Press Enter to close this window.")


def run_file(path: Union[str, Path], arguments: Sequence[str] = ()) -> int:
    """Load the tool, run its main() under the shared failure policy, with at most one prompt."""
    namespace = {}
    sys.argv = [str(path), *arguments]
    try:
        namespace = runpy.run_path(str(path), run_name="_pyapp_entry")
        tool_main = namespace["main"]
        result = tool_main()
        code = normalize_exit_code(result)
        # run_path returns a copy of the module globals; read the live ones, which main() may
        # have changed (e.g. "global pause_on_success").
        namespace = getattr(tool_main, "__globals__", namespace)
        pause_on_success = namespace.get("pause_on_success", False)
        if code != 0:
            _show_console()  # a minimized start window must not wait unseen
            _acknowledge_code(code)
        elif pause_on_success:
            acknowledge("Press Enter to close this window.")
        return code
    except SystemExit as error:
        code = normalize_exit_code(error.code)
        if code != 0:
            _show_console()
            _acknowledge_code(code)
        return code
    except KeyboardInterrupt:
        print("\nStopped with Ctrl+C.", file=sys.stderr)
        _show_console()
        acknowledge_interrupt()
        return INTERRUPTED
    except Exception as error:
        if isinstance(error, LaunchCancelled):
            print("Launch cancelled.")
            return 0
        if isinstance(error, NeedsVisibleConsole):
            # Nobody sees this console; run.bat starts again in a visible one on any failure code.
            return 1
        problem = expected_problem(error)
        if problem is not None:
            _show_console()
            print(file=sys.stderr)
            _print_error(problem)
            acknowledge_failure()
            return 1
        _show_console()
        description = namespace.get("fail_message", "Tool failed: {e}")
        report_unexpected_problem(error, description)
        acknowledge_failure()
        return 1


def report_unexpected_problem(error: Exception, description: str) -> None:
    """Show an unexpected tool failure with its traceback and report link."""
    import traceback

    print(file=sys.stderr)
    _print_error(description.format(e=error))
    traceback.print_exception(type(error), error, error.__traceback__)
    _print_template_report_link(error)


def expected_problem(error: BaseException) -> Optional[str]:
    """Return a message for user-fixable errors (no traceback needed), else None."""
    if isinstance(error, (SettingsError, SetupError)):
        return str(error)
    return settings_file_problem(error)


SETTINGS_FILE_NAME = "developer_settings.py"


def settings_file_problem(error: BaseException) -> Optional[str]:
    """A short message if the error comes from running developer_settings.py itself, else None.

    Catches syntax errors and mistakes such as `Ture` (NameError) or `"a" + 1` (TypeError).
    """
    if isinstance(error, SyntaxError):
        # A manually raised SyntaxError can carry a Path or another non-string filename.
        raw_filename: object = getattr(error, "filename", None)
        filename = str(raw_filename or "")
        if not filename.endswith(SETTINGS_FILE_NAME):
            return None
        return f'{SETTINGS_FILE_NAME} has a syntax error in line {error.lineno}: {error.msg}\n  "{filename}"'
    line = filename = None
    tb = error.__traceback__
    while tb is not None:
        if tb.tb_frame.f_code.co_filename.endswith(SETTINGS_FILE_NAME):
            filename, line = tb.tb_frame.f_code.co_filename, tb.tb_lineno
        tb = tb.tb_next
    if filename is None:
        return None
    hint = ""
    if isinstance(error, NameError):
        hint = "\n  Check the spelling: True, False and None start with a capital letter, and text needs quotes."
    return f'{SETTINGS_FILE_NAME} line {line}: {type(error).__name__}: {error}{hint}\n  "{filename}"'


# --- Private helpers ---


def _wait_for_enter(message: str) -> None:
    if sys.stdin is not None and sys.stdin.isatty():
        with contextlib.suppress(EOFError, KeyboardInterrupt):
            input(message)


def _acknowledge_code(code: int) -> None:
    if code == INTERRUPTED:
        acknowledge_interrupt()
    else:
        acknowledge_failure()


def _print_error(message: str) -> None:
    try:
        from pyapp.DONT_CHANGE.scripts.console_tools import print_error

        print_error(message, file=sys.stderr)
    except Exception:
        print("ERROR  " + message, file=sys.stderr)


def _print_template_report_link(error: BaseException) -> None:
    """Point to a prefilled PyApp-Template issue: an unexpected error in a launcher tool is a launcher bug.

    Only the title and the versions go into the address; the traceback above is too long for it,
    so the user pastes it into the form.
    """
    try:
        from pyapp.DONT_CHANGE.scripts.github import issues
        from pyapp.DONT_CHANGE.scripts.settings.config import settings

        fields = {}
        with contextlib.suppress(Exception):  # broken settings must not cost the link
            system = issues.system_lines(settings(), python_version=issues.app_python_version())
            fields[issues.VERSION_FIELD] = issues.version_line(system)
        url = issues.template_issue_url("bug", f"{type(error).__name__}: {error}", fields)
        print(
            "\nThis is an error of the launcher (PyApp-Template), not of the app. To report it, open\n"
            f"{url}\nand paste the error text above into the form (check it for private data first).",
            file=sys.stderr,
        )
    except Exception:
        note_ignored("template issue link")


def _show_console() -> None:
    try:
        from pyapp.DONT_CHANGE.scripts.console_tools import show_console

        show_console()
    except Exception:
        note_ignored("_show_console")


if __name__ == "__main__":
    raise SystemExit(run_file(sys.argv[1], sys.argv[2:]))
