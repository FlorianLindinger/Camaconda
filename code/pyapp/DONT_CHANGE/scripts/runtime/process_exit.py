# Step 6, the last one (see B/W.bat for the first steps). The watchdog starts this file after the app
# has ended. It reads how the run ended from the run folder (result.json, traceback.json), then does
# what developer_settings.py asks for that outcome: print the readable report, write the crash log,
# change the window's title, color and icon, play a sound, send a Windows notification, and close the
# window or keep it open. main() decides the outcome; complete() carries out the actions.
"""Apply the configured completion behavior after the application (or the watchdog) ended.

Arguments: exit_mode app_id new_terminal_was_created log_path script_path
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path
from typing import Any, Dict, List, NoReturn, Optional, Tuple

fail_message = "Failed while processing program exit: {e}"


def _fail_while_loading(error: BaseException) -> NoReturn:
    """This window may be the only place the problem is visible: show it and wait."""
    import traceback

    print()
    print("ERROR  " + fail_message.format(e=error))
    print(traceback.format_exc())
    import contextlib

    # EOFError: started without a usable stdin (the watchdog's hidden run); nothing to wait for.
    with contextlib.suppress(EOFError, KeyboardInterrupt):
        input("Press Enter to close this window.")
    os._exit(1)


# Last, so app modules named like standard-library modules (code/random.py, ...) cannot shadow them.
sys.path.append(os.path.normpath(str((Path(__file__).parent / ".." / ".." / ".." / "..").absolute())))
try:
    from pyapp.DONT_CHANGE import pyapp_settings as paths
    from pyapp.DONT_CHANGE.scripts.app_api.app_data import installed_data
    from pyapp.DONT_CHANGE.scripts.console_tools import (
        ANSI_BOLD,
        ask,
        browser_terminal_ui,
        enable_ansi,
        foreground_terminal,
        in_browser_terminal,
        print_choices,
        print_error,
        print_heading,
        print_info,
        print_success,
        print_warn,
        set_terminal_app_id,
        set_terminal_colors,
        set_terminal_icon,
        set_terminal_title,
        styled,
        unminimize_terminal,
        wait_for_enter,
    )
    from pyapp.DONT_CHANGE.scripts.diagnostics import note_ignored
    from pyapp.DONT_CHANGE.scripts.launcher_ui import (
        get_log_path,
        print_traceback,
    )
    from pyapp.DONT_CHANGE.scripts.runtime._pyapp import (
        ExitMode,
        exit_code_is_success,
        variable_dump,
    )
    from pyapp.DONT_CHANGE.scripts.runtime_state import unique_log_path
    from pyapp.DONT_CHANGE.scripts.settings.config import main_script_path, settings
    from pyapp.DONT_CHANGE.scripts.standalone.clipboard import copy_to_clipboard
    from pyapp.DONT_CHANGE.scripts.standalone.processes import exit_code_looks_like_interpreter_crash
    from pyapp.DONT_CHANGE.scripts.traceback_render import clickable_uri, editor_linker, hyperlink, render, rule_line
except Exception as import_error:
    _fail_while_loading(import_error)

REPORT_PATH = str(Path(os.environ.get("PYAPP_RUN_DIR", paths.TEMPORARY_DIR)) / "traceback.json")

# Failures and Ctrl+C: black background (bright white text) so the colored traceback stays readable.
FAILURE_COLORS = "0F"
# How many crash restarts happened in a row since the app was started by hand (restart_after_crash).
# Each restart inherits it, raised by one; a new start from a shortcut begins at 0.
CRASH_RESTARTS_ENV = "PYAPP_CRASH_RESTARTS"
RESTART_DELAY_SECONDS = 3
# Variable values up to this size are saved beside the crash log right away; larger ones only when
# asked, since they can be slow to open (a big array or a long text in a variable).
VARIABLES_AUTO_SAVE_BYTES = 1_000_000
# How this run was started, for a crash restart: (launch mode, app ID); set by main().
_launch: Tuple[str, str] = ("conhost", "")

OUTCOMES = {
    "success": {
        "icon": paths.SUCCESS_ICON_PATH,
    },
    "failure": {
        "icon": paths.FAILURE_ICON_PATH,
    },
    # Ctrl+C shows the failure icon too and has no sound.
    "keyboard_interrupt": {
        "icon": paths.FAILURE_ICON_PATH,
    },
}

# ------------------------------------------------------------ reports


def load_report() -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    """Return (report, problem description)."""
    try:
        with Path(REPORT_PATH).open(encoding="utf-8") as stream:
            report = json.load(stream)
    except FileNotFoundError:
        return None, f'The traceback report was not created at "{REPORT_PATH}".'
    except (OSError, UnicodeError, ValueError) as error:
        return None, f'Could not read the traceback report "{REPORT_PATH}": {error}'
    if not isinstance(report, dict) or "chain" not in report:
        return None, f'The traceback report "{REPORT_PATH}" has an unknown format.'
    return report, None


def _report_style() -> Tuple[bool, int]:
    """(colors, width) for tracebacks in this window."""
    colors = sys.stdout is not None and sys.stdout.isatty()
    if colors:
        enable_ansi()
    return colors, max(40, min(120, shutil.get_terminal_size((100, 30)).columns - 1))


def error_summary(report: Dict[str, Any], limit: int = 200) -> str:
    """The last exception's own line, e.g. "ZeroDivisionError: division by zero" (shortened)."""
    chain = report.get("chain") or []
    lines = (chain[-1].get("exception_only") or []) if chain else []
    text = next((line for line in lines if line and not line.startswith(" ")), "") or str(
        report.get("exception_type") or "Exception"
    )
    return text if len(text) <= limit else text[: limit - 3] + "..."


def _links_work() -> bool:
    """Windows Terminal opens OSC 8 hyperlinks; the classic console and the browser terminal would show text."""
    return (
        bool(os.environ.get("WT_SESSION"))
        and sys.stdout is not None
        and sys.stdout.isatty()
        and not in_browser_terminal()
    )


def print_report(report: Optional[Dict[str, Any]]) -> None:
    if report:
        colors, width = _report_style()
        s = settings()
        link = editor_linker(getattr(s, "traceback_link_editor", "")) if _links_work() else None
        print(
            "\n".join(render(report, colors=colors, date_format=paths.CRASH_REPORT_DATE_FORMAT, width=width, link=link))
        )


def append_printed_output(crash_log: str, log_path: Optional[str]) -> None:
    """Add what the app printed below the report, so that one file tells the whole story."""
    if not log_path or not Path(log_path).is_file():
        return  # logging is off for this kind of start, so the prints were not recorded
    title = os.linesep + "Everything the program printed before this (from the normal log):" + os.linesep * 2
    try:
        with Path(crash_log).open("ab") as target, Path(log_path).open("rb") as source:
            target.write(title.encode("utf-8"))
            shutil.copyfileobj(source, target)
    except OSError:
        note_ignored("append the printed output to the crash log")  # the report itself is already saved


def print_crash_log_path(path: str) -> None:
    print_labeled_path("Crash log:", path)


def print_labeled_path(title: str, path: str) -> None:
    """Show a saved file, with an OSC 8 file link in Windows Terminal; other output stays plain."""
    target = Path(path).absolute()
    label = str(target)
    if _links_work():
        enable_ansi()
        label = hyperlink(label, clickable_uri(target))
    # The browser terminal recognizes this labeled path and opens it through its local host.
    print(styled(title, ANSI_BOLD) + " " + label)


def package_lines(report: Optional[Dict[str, Any]]) -> List[str]:
    """The crash log's list of the app's packages and versions ([] when the report has none)."""
    packages = [entry for entry in (report or {}).get("packages") or () if isinstance(entry, list) and len(entry) == 2]
    if not packages:
        return []
    width = max(len(str(name)) for name, _version in packages)
    return [
        "",
        f"Installed packages ({len(packages)}):",
        *(f"  {str(name).ljust(width)}  {version}" for name, version in packages),
    ]


def write_crash_log(
    report: Optional[Dict[str, Any]], message: Optional[str], log_path: Optional[str] = None
) -> Optional[str]:
    """Write a uniquely named plain-text crash report and return its path (None if none was written)."""
    s = settings()
    if not s.enable_crash_log:
        return None
    installed = installed_data(s)
    path = get_log_path(
        s.crash_log_path,
        s.crash_log_path_is_relative_to_start_folder_if_relative,
        folder=installed / "crash logs" if installed is not None else None,
    )
    if not path or (report is None and message is None):
        return None
    path = unique_log_path(path, Path(os.environ.get("PYAPP_RUN_DIR", "")).name or None)
    lines: List[str] = ["=" * 30]
    if message:
        lines.append(message)
    if report:
        lines += render(report, colors=False, date_format=paths.CRASH_REPORT_DATE_FORMAT)
    lines.append("=" * 30)
    lines += package_lines(report)
    (Path(path).parent).mkdir(parents=True, exist_ok=True)
    with Path(path).open("w", encoding="utf-8") as stream:
        stream.write("\n".join(lines) + "\n")
    append_printed_output(path, log_path)
    return path


# ------------------------------------------------------------ recovery


def restart_program(app_id: str, new_terminal_was_created: bool) -> None:
    """Start the program again with the same terminal behavior."""
    env = os.environ.copy()
    env["PYAPP_LAUNCH_MODE"] = "no_terminal" if new_terminal_was_created else "terminal"
    if env.get(paths.BROWSER_UI_ENV_VAR):  # started by the browser terminal shortcut: stay in the browser
        env["PYAPP_LAUNCH_MODE"] = "browser"
    # Run the launcher restart helper or open the configured local log file.
    subprocess.Popen(  # noqa: S603
        [
            sys.executable,
            "-I",
            "-S",
            "-X",
            "utf8",
            paths.ENTRYPOINT_PATH,
            paths.START_PROGRAM_PATH,
            app_id,
        ],
        env=env,
    )


def local_module_exists(name: str) -> bool:
    """True when the missing import is a module/package of the project itself (do not install)."""
    roots = (paths.PYTHON_SCRIPTS_DIR, str(Path(main_script_path()).parent))
    return any((Path(root) / (name + ".py")).is_file() or (Path(root) / name).is_dir() for root in roots)


def variables_file(crash_log: str) -> Path:
    """Where the variable values go: beside the crash log, e.g. crash_log_..._variables.txt."""
    path = Path(crash_log)
    return path.with_name(path.stem + "_variables" + path.suffix)


def save_variables(report: Dict[str, Any], crash_log: Optional[str] = None, *, auto: bool = False) -> Optional[str]:
    """Write the variable values to their own file and return its path (None: not written).

    auto: the automatic save after a crash, only beside a crash log and up to VARIABLES_AUTO_SAVE_BYTES;
    a larger one is left for the menu, which shows its size.
    """
    saved = report.get("variables_saved_path")
    if saved and Path(saved).is_file():
        return str(saved)
    if not report.get("variables") or (auto and not crash_log):
        return None
    data = variable_dump(report).encode("utf-8", "backslashreplace")
    report["variables_size"] = len(data)
    if auto and report["variables_size"] > VARIABLES_AUTO_SAVE_BYTES:
        return None
    # Without crash logging, system temp rather than the launcher's short-lived run folder.
    destination = (
        variables_file(crash_log)
        if crash_log
        else Path(tempfile.gettempdir()) / f"pyapp-variables-{uuid.uuid4().hex}.txt"
    )
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(data)
    report["variables_saved_path"] = str(destination)
    return str(destination)


def save_and_open_variables(report: Dict[str, Any], crash_log: Optional[str] = None) -> None:
    """Open the variables file, deferring opening a newly saved oversized file to the next menu."""
    if not report.get("variables"):
        print_info("No variable values are available for this error.")
        return
    already_saved = bool(report.get("variables_saved_path"))
    try:
        destination = save_variables(report, crash_log)
    except OSError as error:
        print_error(f"Could not save the variable values: {error}")
        return
    if not destination:
        return
    print_labeled_path("Variable values:", destination)
    if not already_saved and report["variables_size"] > VARIABLES_AUTO_SAVE_BYTES:
        return  # The next menu offers Open. Large files can hang a text editor.
    try:
        os.startfile(destination)  # noqa: S606 - explicitly requested local diagnostic text file
    except OSError as error:
        print_error(f"The variable values were saved, but could not be opened: {error}")


def shareable_report(report: Dict[str, Any]) -> str:
    """The report as plain text for sending to the developer: no variable values, no colors.

    With the versions, and cleaned of recognized secrets, personal data and what the app hides, like pyapp_api.report_issue's text.
    """
    from pyapp.DONT_CHANGE.scripts.standalone.leak_patterns import clean_text

    s = settings()
    lines = render({**report, "variables": []}, colors=False, date_format=paths.CRASH_REPORT_DATE_FORMAT)
    system = "\n".join(f"{label}: {value}" for label, value in _crash_system_lines(s, report).items())
    return clean_text(
        f"{s.program_name} crashed.\n\n" + "\n".join(lines).strip() + "\n\n" + system + "\n", report.get("hidden") or ()
    )


def issue_form_url(s: Any, report: Dict[str, Any], template: bool = False) -> str:
    """The new-issue address for this crash, with the report filled in; "" when there is nowhere to report.

    Parameters
    ----------
    s
        The developer settings; github_repository says where the app's reports go.
    report
        The crash report (scripts/runtime/_pyapp.py build_report).
    template
        Report to PyApp-Template itself instead, for an error in the launcher's own code.
    """
    from pyapp.DONT_CHANGE.scripts.github import issues
    from pyapp.DONT_CHANGE.scripts.standalone.leak_patterns import clean_text

    fields = {
        issues.VERSION_FIELD: issues.version_line(_crash_system_lines(s, report)),
        "log": shareable_report(report),  # last: shortened first when the address gets too long
    }
    title = clean_text(error_summary(report, limit=1000), report.get("hidden") or ())  # before it is shortened
    return (
        issues.template_issue_url("bug", title, fields) if template else issues.new_issue_url(s, "bug", title, fields)
    )


def variables_label(report: Dict[str, Any]) -> str:
    """The menu line for the variable values; names their size when they were too large to save at once."""
    if "variables_size" not in report:
        report["variables_size"] = len(variable_dump(report).encode("utf-8", "backslashreplace"))
    size = report["variables_size"]
    if report.get("variables_saved_path") or size <= VARIABLES_AUTO_SAVE_BYTES:
        return "Open the variables file (may contain passwords or personal data)"
    return (
        f"Save the variables file anyway ({size / 1_000_000:.2f} MB, too large to save automatically, "
        "may contain passwords or personal data)"
    )


def crash_options(report: Optional[Dict[str, Any]], crash_log: Optional[str] = None) -> List[Tuple[str, str]]:
    """(action, menu line) of everything the crash window can do for this report, in menu order."""
    s = settings()
    options: List[Tuple[str, str]] = []
    if crash_log and Path(crash_log).is_file():
        options.append(("open_log", "Open the crash log"))
    if report and report.get("variables"):
        options.append(("open_variables", variables_label(report)))
        options.append(("copy_variables", "Copy the variable values to the clipboard"))
    has_error = bool(report and report.get("chain"))  # something worth sending
    if has_error:
        options.append(
            ("copy_report", "Copy the report for the developer (without variable values; check the text for passwords)")
        )
    if has_error and report and issue_form_url(s, report):
        options.append(("issue", "Report the problem on the issue page (check the text for passwords before sending)"))
    if has_error and report:
        from pyapp.DONT_CHANGE.scripts.github.issues import is_launcher_error

        if is_launcher_error(report):
            options.append(
                (
                    "template_issue",
                    "Report it to PyApp-Template (the error is in the launcher, not the app; check the text for passwords)",
                )
            )
    if _launch[1]:  # started from a shortcut: it can be started the same way again
        options.append(("restart", f"Restart {s.program_name}"))
    return options


def print_crash_choices(options: List[Tuple[str, str]], report: Optional[Dict[str, Any]]) -> None:
    """Refresh Save to Open after the user creates a large variables file."""
    print_choices(
        variables_label(report) if action == "open_variables" and report else label for action, label in options
    )


def wait_for_report(report: Optional[Dict[str, Any]], crash_log: Optional[str] = None) -> None:
    """Keep the window open with a numbered menu of what applies (crash_options); Enter closes it."""
    options = crash_options(report, crash_log)
    if not options:
        wait_for_enter()
        return
    while True:
        print_heading("What now?")
        print_crash_choices(options, report)
        try:
            answer = ask("Choose a number (Enter = close):").strip()
        except (EOFError, KeyboardInterrupt):
            return
        if not answer:
            return
        if not (answer.isdecimal() and 1 <= int(answer) <= len(options)):
            print_warn(f"Type a number from 1 to {len(options)}, or press Enter to close.")
            continue
        if run_crash_option(options[int(answer) - 1][0], report or {}, crash_log):
            return


def run_crash_option(action: str, report: Dict[str, Any], crash_log: Optional[str]) -> bool:
    """Carry out one crash menu action; True when the window should close afterwards."""
    s = settings()
    if action == "open_log" and crash_log:
        try:
            os.startfile(crash_log)  # noqa: S606 - the crash log this window just wrote
        except OSError as error:
            print_error(f"Could not open the crash log: {error}")
    elif action == "open_variables":
        save_and_open_variables(report, crash_log)
    elif action == "copy_variables":
        if copy_to_clipboard(variable_dump(report)):
            print_success("The variable values are on the clipboard.")
        else:
            print_error("Could not copy the variable values.")
    elif action == "copy_report":
        if copy_to_clipboard(shareable_report(report)):
            print_success(
                "The report is on the clipboard: check it for passwords, then paste it into an email or message."
            )
        else:
            print_error("Could not copy the report; the crash log has the same text.")
    elif action in ("issue", "template_issue"):
        import webbrowser

        webbrowser.open(issue_form_url(s, report, template=action == "template_issue"))
        print_info("The issue form opened in the browser. Check the text for passwords, then submit it there.")
    elif action == "restart":
        from pyapp.DONT_CHANGE.scripts.app_api.app_api_support import start_after_exit

        print_info(f"Restarting {s.program_name} ...")
        start_after_exit(*_launch)
        return True
    return False


def handle_missing_module(
    missing: str,
    app_id: str,
    new_terminal_was_created: bool,
    report: Optional[Dict[str, Any]] = None,
    crash_log: Optional[str] = None,
) -> None:
    """Offer to install the distribution behind a ModuleNotFoundError, then restart."""
    from pyapp.DONT_CHANGE.scripts.env import venv
    from pyapp.DONT_CHANGE.scripts.errors import SetupError
    from pyapp.DONT_CHANGE.scripts.import_finder import distribution_for_import
    from pyapp.DONT_CHANGE.scripts.settings.config import project_source

    top = missing.split(".", maxsplit=1)[0]
    if local_module_exists(top):
        print_warn(
            f'"{top}" is part of your project, not a package to install. Check the file/folder name and the import.'
        )
        wait_for_report(report, crash_log)
        return
    distribution = distribution_for_import(top)
    if distribution != top:
        print_info(f'The import "{top}" is provided by the package "{distribution}".')
    # Asked before the menu: a package that cannot be installed here gets one plain sentence
    # instead of an "Add" choice that ends in uv's long resolver error. Offline or with an unclear
    # answer this is None and the menu offers everything.
    try:
        problem = venv.install_problem(distribution)
    except Exception:
        note_ignored("checking whether the missing package can be installed")
        problem = None
    if problem:
        advice = (
            "Check the import in your code."
            if problem.startswith("there is no package")
            else "Use another package (often a newer major version of it) or an older python_version."
        )
        headline = f'"{distribution}" is not installed and cannot be: {problem}\n{advice}'
        options: List[Tuple[str, str]] = []
    else:
        headline = f'The package for "{top}" is not installed.'
        options = [
            ("add", f'Add "{distribution}" to the packages in developer_settings.py and restart'),
            ("install", f'Install "{distribution}" without recording it and restart'),
        ]
    options += [
        ("find", "Find all imports of the project, review them, add the missing ones and restart"),
        ("terminal", "Open a package terminal, then restart"),
    ]
    source = project_source(settings())
    if source:
        headline += f" Edit {source} to add project dependencies."
        options = [item for item in options if item[0] not in ("add", "find")]
    # The crash window's own choices (open the crash log, the variable values, ...); restarting is above.
    extras = [item for item in crash_options(report, crash_log) if item[0] != "restart"]
    crash_actions = {action for action, _ in extras}
    options += [*extras, ("quit", "Quit")]
    first_round = True
    while True:
        print()
        if not first_round:
            # After a failed choice: separates its output (uv's error) from the menu shown again.
            colors, width = _report_style()
            print(rule_line(width, colors))
            print()
        first_round = False
        print_warn(headline)
        print_crash_choices(options, report)
        # Enter: the last option, quit.
        answer = ask("Choose a number (Enter = quit):").strip() or str(len(options))
        if not answer.isdecimal() or not 1 <= int(answer) <= len(options):
            continue
        action = options[int(answer) - 1][0]
        if action == "quit":
            return
        if action in crash_actions:
            run_crash_option(action, report or {}, crash_log)
            first_round = True  # nothing failed: no separator line before the menu
            continue
        # Separates the menu from the output of what was chosen (uv, the import finder, ...).
        colors, width = _report_style()
        print(rule_line(width, colors))
        try:
            if action == "add":
                venv.add_packages([distribution])
            elif action == "install":
                venv.install_without_recording([distribution], paths.VENV_PYTHON_EXE)
            elif action == "find":
                from pyapp.DONT_CHANGE.scripts.dev_tools.packages import (
                    find_imports_and_add,
                )

                find_imports_and_add()
            else:
                venv.open_package_terminal()
        except SetupError as error:
            # An expected failure (e.g. a version conflict with other packages): uv has already
            # printed why, so a launcher traceback would only bury that reason.
            print()
            print_error(f"{error}\nuv's message above says why.")
            continue
        except Exception as error:
            print_traceback(f"Package recovery failed: {error}")
            continue
        print_success("Restarting the program ...")
        restart_program(app_id, new_terminal_was_created)
        return


# ------------------------------------------------------------ completion


def play_sound(wav: str, wait: bool = True) -> None:
    try:
        import winsound

        flags = winsound.SND_FILENAME | winsound.SND_NODEFAULT | (0 if wait else winsound.SND_ASYNC)
        winsound.PlaySound(wav, flags)
    except Exception as error:
        print_error(f"Failed to play .wav file: {error}")


def complete(
    outcome: str,
    log_path: Optional[str],
    report: Optional[Dict[str, Any]] = None,
    message: Optional[str] = None,
    keep_open: bool = False,
    restartable: bool = False,
    exit_code: Optional[int] = None,
) -> Optional[str]:
    """Run the configured actions for success/failure/crash/keyboard_interrupt.

    restartable: a failure of the app itself (not of the launcher), which restart_after_crash may restart.
    exit_code: fills {exit_code} in titles and notifications; None if unknown.
    """
    from pyapp.DONT_CHANGE.scripts.desktop import taskbar_status, win_notifications

    # outcome is "success", "failure" or "keyboard_interrupt" (Ctrl+C). Each setting exists once per
    # outcome, e.g. close_after_success; getattr(s, "close_after_" + outcome) reads the matching one.
    s = settings()
    close = getattr(s, "close_after_" + outcome)
    if log_path and getattr(s, "open_log_file_after_" + outcome):
        try:
            # Run the launcher restart helper or open the configured local log file.
            os.startfile(log_path)  # noqa: S606
        except Exception as error:
            print_error(f"Failed to open log: {error}")
    stays_open = close is False or keep_open
    if stays_open or in_browser_terminal():
        # First: changing the window colors repaints everything already printed.
        title = getattr(s, "terminal_title_after_" + outcome)
        set_terminal_title(win_notifications.render_title(title, outcome, message, exit_code, log_path or ""))
        if stays_open and outcome in ("failure", "keyboard_interrupt"):  # both show a traceback
            set_terminal_colors(FAILURE_COLORS)
        set_terminal_icon(OUTCOMES[outcome]["icon"])
    if message and in_browser_terminal():
        # A desktop notification in the browser terminal, if switched on there.
        browser_terminal_ui(notify=message, failed=outcome != "success", status=outcome)
    if message:
        print()
        if outcome != "success":
            colors, width = _report_style()
            print(rule_line(width, colors))
        {"success": print_success, "keyboard_interrupt": print_warn}.get(outcome, print_error)(message)
    # The report first: it is what this window is for, and writing the crash log can fail
    # (missing drive, full disk, a date code that makes an invalid file name).
    print_report(report)
    crash_log = None
    if outcome != "success":
        try:
            crash_log = write_crash_log(report, message, log_path)
        except OSError as error:
            print_error(f"Failed to write the crash log: {error}")
            crash_log = None
        if crash_log:
            print_crash_log_path(crash_log)
            # Kept out of the crash log, which people send to the developer: values can be secret.
            try:
                variables = save_variables(report, crash_log, auto=True) if report else None
            except OSError as error:
                print_error(f"Could not save the variable values: {error}")
                variables = None
            if variables:
                print_labeled_path("Variable values:", variables)
            elif report and report.get("variables_size", 0) > VARIABLES_AUTO_SAVE_BYTES:
                print_info(
                    f"Variables file not created ({report['variables_size']:,} bytes exceed "
                    f"the {VARIABLES_AUTO_SAVE_BYTES:,}-byte automatic limit)."
                )
        if crash_log and outcome == "failure" and s.open_crash_log_after_failure:
            try:
                # Run the launcher restart helper or open the configured local log file.
                os.startfile(crash_log)  # noqa: S606
            except Exception as error:
                print_error(f"Failed to open crash log: {error}")
    if outcome in ("success", "failure") and getattr(s, "play_sound_after_" + outcome):
        wav = getattr(s, "sound_after_" + outcome)
        if wav:
            from pyapp.DONT_CHANGE.scripts.standalone.file_tools import make_abs_path_relative_to_file

            play_sound(
                make_abs_path_relative_to_file(os.path.expandvars(wav), paths.DEV_SETTINGS_PATH), wait=not keep_open
            )
    win_notifications.complete(s, outcome, message, log_path, crash_log, exit_code)
    if stays_open and outcome in ("success", "failure") and getattr(s, "bring_to_front_after_" + outcome, False):
        try:
            if in_browser_terminal():
                browser_terminal_ui(foreground=True)
            else:
                unminimize_terminal()
                foreground_terminal()
        except Exception:
            # Attention is cosmetic; reporting and recovery must still run if Windows denies it.
            note_ignored("foreground after " + outcome)
    taskbar_status.finish(s, outcome, stays_open)
    if restartable and outcome == "failure" and restart_after_crash(s, log_path):
        return crash_log  # the report stayed on screen for a moment; the new start follows
    if stays_open and not keep_open:
        wait_for_report(report, crash_log)
    return crash_log


def restart_after_crash(s: Any, log_path: Optional[str]) -> bool:
    """Start the app again after its crash, up to restart_after_crash times in a row; whether it does.

    Not after a hard crash that after_interpreter_crash_script already handled, so the app does not
    run twice. The new start waits until this window has closed.
    """
    done = int(os.environ.get(CRASH_RESTARTS_ENV, "0") or 0)
    limit = s.restart_after_crash
    if done >= limit or os.environ.get("PYAPP_CRASH_RECOVERY_NOTICE"):
        if limit and done >= limit:
            print_warn(
                f"Not restarted again: {done} restart(s) after crashes in a row (restart_after_crash = {limit})."
            )
        return False
    note = f"Restarting {s.program_name} after the crash ({done + 1} of {limit}) in {RESTART_DELAY_SECONDS} s ..."
    print_info(note)
    if log_path:
        try:
            with Path(log_path).open("a", encoding="utf-8") as log:
                log.write(note + "\n")
        except OSError:
            note_ignored("note the crash restart in the log")
    from pyapp.DONT_CHANGE.scripts.app_api.app_api_support import start_after_exit

    os.environ[CRASH_RESTARTS_ENV] = str(done + 1)  # inherited by the new start
    start_after_exit(*_launch)
    import time

    time.sleep(RESTART_DELAY_SECONDS)
    return True


def main() -> None:
    settings()  # a broken settings file fails here, first; later calls reuse the import
    _, exit_mode, app_id, new_terminal_was_created, log_path, script_path = sys.argv
    exit_mode = int(exit_mode)
    new_terminal_was_created = new_terminal_was_created.lower() == "true"
    suffix = (
        paths.BROWSER_APP_ID_SUFFIX
        if in_browser_terminal()
        else (paths.NO_TERMINAL_APP_ID_SUFFIX if new_terminal_was_created else "")
    )
    os.environ["PYAPP_NOTIFICATION_APP_ID"] = app_id + suffix if app_id else ""
    global _launch
    _launch = ("browser" if in_browser_terminal() else "no_terminal" if new_terminal_was_created else "conhost", app_id)
    script_name = Path(script_path).name
    recovery_notice = os.environ.get("PYAPP_CRASH_RECOVERY_NOTICE", "")
    if recovery_notice:
        print_info(recovery_notice)
    if new_terminal_was_created and app_id:
        # Started by the "(no Terminal)" shortcut: group this window with that shortcut.
        set_terminal_app_id(app_id + paths.NO_TERMINAL_APP_ID_SUFFIX)

    if "PYAPP_EXECUTION_TIMEOUT" in os.environ:
        # Ended by execution_timeout_seconds: whatever the app reported while it was being stopped
        # (Ctrl+C, a forced end), the reason is the time limit. No restart: it would likely hang again.
        complete(
            "failure",
            log_path,
            None,
            f'"{script_name}" was stopped because it ran longer than execution_timeout_seconds '
            f"({os.environ['PYAPP_EXECUTION_TIMEOUT']} s).",
        )
        return

    if "PYAPP_UNEXPECTED_EXIT" in os.environ:
        native = int(os.environ["PYAPP_UNEXPECTED_EXIT"])
        crashed = exit_code_looks_like_interpreter_crash(native)
        hint = " See the .output.log next to the log file for the interpreter's last output." if log_path else ""
        if not crashed:
            # e.g. os._exit(1), or a library ending Python itself; os._exit(0) counts as a success
            hint = " You may have force-stopped the app, or it may have called os._exit() with a non-zero code." + hint
        hint += " No variable values were captured."
        complete(
            "failure",
            log_path,
            None,
            f'"{script_name}" {"crashed" if crashed else "ended unexpectedly"} without a completion report (exit status {native}, 0x{native & 0xFFFFFFFF:08X}).{hint}',
            restartable=True,
            exit_code=native,
        )
        return

    if exit_mode == ExitMode.SUCCESS:
        complete("success", log_path, None, f'"{script_name}" finished successfully.', exit_code=0)
        return

    report, problem = load_report()
    if exit_mode == ExitMode.WATCHDOG_ERROR:
        complete(
            "failure",
            log_path,
            report,
            "The launcher's background watchdog failed (see below)." + ("" if report else f" {problem}"),
        )
        return
    if exit_mode == ExitMode.WRAPPER_ERROR:
        complete(
            "failure",
            log_path,
            report,
            "The launcher's script wrapper failed (see below)." + ("" if report else f" {problem}"),
        )
        return
    if exit_mode != ExitMode.APP_EXIT:
        raise ValueError(f"Unknown exit mode {exit_mode} from the watchdog.")
    if report is None:
        complete(
            "failure",
            log_path,
            None,
            f'"{script_name}" failed, but its traceback could not be loaded. {problem}',
            restartable=True,
            exit_code=1,
        )
        return

    kind = report.get("kind", report.get("exception_type")) or "Exception"
    if kind == "SystemExit":
        code = report.get("system_exit_code")
        if exit_code_is_success(code):
            complete("success", log_path, None, f'"{script_name}" finished successfully.', exit_code=0)
        elif exit_code_looks_like_interpreter_crash(code):
            complete(
                "failure",
                log_path,
                report,
                f'The Python interpreter crashed while running "{script_name}" (exit code {code}).',
                restartable=True,
                exit_code=code,
            )
        else:
            complete(
                "failure",
                log_path,
                report,
                f'"{script_name}" exited with error code {code}.',
                restartable=True,
                exit_code=code if isinstance(code, int) else 1,  # sys.exit("text") ends with 1
            )
    elif kind == "ModuleNotFoundError" and report.get("missing_module"):
        missing = report["missing_module"]
        crash_log = complete(
            "failure",
            log_path,
            report,
            f'"{script_name}" failed: {error_summary(report)}',
            keep_open=True,
            exit_code=1,
        )
        handle_missing_module(missing, app_id, new_terminal_was_created, report, crash_log)
    elif kind == "KeyboardInterrupt":
        complete(
            "keyboard_interrupt",
            log_path,
            report,
            f'"{script_name}" was stopped with Ctrl+C.',
        )
    else:
        # SyntaxError and every other exception: the error itself on the first line.
        message = f'"{script_name}" failed: {error_summary(report)}'
        complete("failure", log_path, report, message, restartable=True, exit_code=1)


# --- Private helpers ---


def _crash_system_lines(s: Any, report: Dict[str, Any]) -> Dict[str, str]:
    """The versions for a crash report: the app's Python is the one the report was made in."""
    from pyapp.DONT_CHANGE.scripts.github.issues import system_lines

    return system_lines(s, os.environ.get("PYAPP_LAUNCH_MODE", ""), str(report.get("python_version") or ""))


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print_traceback(fail_message.format(e=error))
        wait_for_enter()
        sys.exit(1)
    sys.exit(0)
