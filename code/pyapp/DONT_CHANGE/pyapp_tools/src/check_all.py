"""Run a group of checks with a summary: leaks, changelog, repository, Ruff, Pyrefly, tests and more.

    check_all.py [full]       everything (checks/check_all.bat): quick, slow, clean Windows VM, compile
    check_all.py quick        static checks and all regular tests (about a minute)
    check_all.py static       no tests: leaks, changelog, repository, project files copy, Ruff and
                              Pyrefly (seconds)
    check_all.py slow         the slow tests, test_all_pythons, test_fresh_clone, check_path_lengths,
                              the browser page tests (Node.js), the toolkit's tests, the app's
                              tests and Linux in WSL (minutes)
    check_all.py compile      a build of every compilation preset (Nuitka: minutes each)
    check_all.py --failed     repeats what did not pass in the last report of "full" or "slow" (--failed FOLDER:
                              in that one) and takes the passed results over if the code is still the same
    check_all.py --pushing    development pushes use smoke tests by default, with the refs Git gives the hook on
                              stdin, stopping at the first failure

The leak and changelog checks look at the commits this branch has that its remote does not.
test_fresh_clone sees only committed files. A missing checker blocks a full run. Exit code 1 means failure,
2 means that checks were left out: Windows by request, or with --failed those that passed with other code. "full" and "slow" run the long checks side by side,
as many as the free memory and the processors allow (--one-at-a-time: one after the other).
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Callable, Dict, List, NamedTuple, Optional, Sequence, Tuple

import _background
import _durations
import _parallel
import _ui
import check_report
from _paths import DONT_CHANGE_DIR, PROJECT_ROOT, check_temp_dir
from check_repository import git

SOURCE = Path(__file__).resolve().parent
TEST_RUNNER = DONT_CHANGE_DIR / "pyapp_tools" / "tests" / "src" / "run_regressions.py"
NO_COMMIT = "0" * 40
FAILED_LINES = 15  # shown of a failed long step; its log has everything
SKIPPED = 2  # verify_launcher's exit code when Ruff is missing
EARLIER = "earlier run"  # beside the time of a result that --failed took over
NOT_REPEATED = "not repeated"  # passed earlier, but with other code


class Step(NamedTuple):
    label: str
    command: List[str]
    reads_refs: bool = False  # the leak check gets the refs being pushed on stdin
    can_skip: bool = False
    # Runs like release.py's slow checks: no PYAPP_* variables of this launcher (the tool starts its
    # own launchers, which must not inherit them) and no input (a question must not wait forever).
    standalone: bool = False
    env: Tuple[Tuple[str, str], ...] = ()  # set for this step after the above
    isolated_console: bool = False  # keep an invoked dev tool from renaming the checks window
    log: Optional[Path] = None
    quiet: bool = False  # output only into the log: other steps run at the same time
    # A long step that can run beside the others: (GB of memory, processors) it roughly needs. The
    # steps without it read the project folder or use every processor, so each runs alone.
    beside: Optional[Tuple[float, int]] = None


VERIFY_LAUNCHER = Step(
    "Verify launcher (Ruff, Pyrefly)", [sys.executable, "-B", str(SOURCE / "verify_launcher.py")], can_skip=True
)
STATIC_STEPS = (
    Step("Leak check", [sys.executable, "-B", str(SOURCE / "check_git_leaks.py"), "--pushing"], reads_refs=True),
    # Only for pushes to main (releases come from there); a no-op for other branches.
    Step("Changelog", [sys.executable, "-B", str(SOURCE / "check_changelog.py"), "--pushing"], reads_refs=True),
    Step("Repository check", [sys.executable, "-B", str(SOURCE / "check_repository.py")]),
    # data/project_files must match the files outside DONT_CHANGE (in the template only).
    Step("Project files copy", [sys.executable, "-B", str(SOURCE / "project_copy.py"), "--check"]),
    VERIFY_LAUNCHER,
)
# The pre-push hook's steps.
STEPS = (*STATIC_STEPS, Step("Tests", [sys.executable, "-B", "-X", "utf8", str(TEST_RUNNER), "-q", "-j", "0"]))
# Skipped by the hook when a push changes only Markdown files (e.g. README.md): neither reads them.
# The full check still runs them.
NOT_FOR_TEXT_ONLY_PUSHES = (VERIFY_LAUNCHER.label, "Tests")
APP_TESTS = Step(
    "App tests",
    [str(DONT_CHANGE_DIR / "B" / "run.bat"), "dev", "run-tests"],
    standalone=True,
    env=(("PYAPP_ENTRYPOINT_NO_PAUSE", "1"),),
    isolated_console=True,
)
APP_CHECKS = APP_TESTS._replace(
    label="App lint, format and types", command=[*APP_TESTS.command[:-1], "check-ruff-pyrefly"]
)
# Never in the hook: each takes minutes and needs internet, too slow for every push.
SLOW_STEPS = (
    Step(
        "Slow tests (real uv, PyPI, a second Python)",
        [sys.executable, "-B", "-X", "utf8", str(TEST_RUNNER), "-q", "slow"],
        standalone=True,
        beside=(0.8, 2),
        env=(("PYAPP_SLOW_TESTS", "1"),),
    ),
    Step(
        "Tests on Python 3.8, the configured Python and the newest Python",
        [sys.executable, "-B", "-X", "utf8", str(SOURCE / "test_all_pythons.py")],
        standalone=True,
        beside=(1.8, 8),
        # As on GitHub, where every output is colored; the step "Tests" runs without.
        env=(("FORCE_COLOR", "1"),),
    ),
    Step(
        "Fresh clone test",
        [sys.executable, "-B", "-X", "utf8", str(SOURCE / "test_fresh_clone.py")],
        standalone=True,
        beside=(0.8, 2),
    ),
    # Every path, also .venv and the files that appear later (bytecode, logs, updates, builds); the
    # repository check sees only tracked files. Not in the hook: its snapshot has no environment.
    Step(
        "Path lengths (also files that appear later)",
        [sys.executable, "-B", "-X", "utf8", str(SOURCE / "check_path_lengths.py"), "10"],
    ),
    # The regression tests skip it without Node.js; here a missing Node.js fails.
    Step("Browser page tests (Node.js)", [sys.executable, "-B", str(SOURCE / "test_browser_page.py")], standalone=True),
    Step(
        "Toolkit (PySide6) on two Pythons",
        [sys.executable, "-B", "-X", "utf8", str(SOURCE / "test_toolkit.py")],
        standalone=True,
        beside=(1.0, 2),
    ),
    APP_TESTS,
)
LINUX_STEP = Step(
    "Linux in WSL (shell tests, fallback start, build)",
    [sys.executable, "-B", "-X", "utf8", str(SOURCE / "test_linux.py")],
    beside=(3.0, 4),
)
LINUX_APP_STEP = Step(
    "First push of a new app on Linux (leak check in WSL)",
    [sys.executable, "-B", "-X", "utf8", str(SOURCE / "test_new_app.py"), "--linux"],
    beside=(1.0, 2),
)
# A build per preset: several minutes each with Nuitka, seconds with PyInstaller. Not standalone: the temporary Nuitka
# installation uses the uv this launcher chose.
COMPILE_STEPS = (
    Step(
        "Compilation presets (Nuitka, PyInstaller)",
        [sys.executable, "-B", "-X", "utf8", str(SOURCE / "test_compilation_presets.py")],
        beside=(3.0, 6),
    ),
    # Alone: it answers windows on this desktop.
    Step(
        "Compiled apps (logs, packages, uninstall)",
        [sys.executable, "-B", "-X", "utf8", str(SOURCE / "test_compiled_app.py")],
    ),
)
WINDOWS_STEP = Step(
    "Clean Windows 11 (VirtualBox)",
    [sys.executable, "-B", "-X", "utf8", str(SOURCE / "test_clean_windows.py")],
    standalone=True,
    beside=(4.5, 4),
)
LATEST = Step("Latest Ruff and Pyrefly", [*VERIFY_LAUNCHER.command, "--latest"])
# The quick leak check reads only the commits being pushed; a release publishes the whole history.
HISTORY = Step("Leak check (whole history)", [sys.executable, "-B", str(SOURCE / "check_git_leaks.py")])
CANDIDATE = Step(
    "ZIP contents, upgrade and rollback", [sys.executable, "-B", "-X", "utf8", str(SOURCE / "check_candidate.py")]
)
EXAMPLES = Step("README examples and commands", [sys.executable, "-B", "-X", "utf8", str(SOURCE / "check_examples.py")])
WORKFLOWS = Step(
    "GitHub workflow syntax (actionlint)",
    [sys.executable, "-B", "-X", "utf8", str(SOURCE / "check_workflows.py")],
    standalone=True,
)
# Not in "slow": both test what the template publishes, not the app an app developer has.
TEMPLATE_STEPS = (
    Step(
        "First push of a new app",
        [sys.executable, "-B", "-X", "utf8", str(SOURCE / "test_new_app.py")],
        standalone=True,
        beside=(0.8, 2),
    ),
    Step(
        "Update from the last release",
        [sys.executable, "-B", "-X", "utf8", str(SOURCE / "test_update.py")],
        standalone=True,
        beside=(0.8, 2),
    ),
)
# Each has a batch file in pyapp_tools/checks (check_<name>.bat; "full" is check_all.bat).
GROUPS = {
    # Boot the guest before WSL's build can leave a second VM holding host memory.
    "full": (
        *STEPS,
        HISTORY,
        LATEST,
        CANDIDATE,
        EXAMPLES,
        WORKFLOWS,
        APP_CHECKS,
        *SLOW_STEPS,
        *TEMPLATE_STEPS,
        WINDOWS_STEP,
        LINUX_STEP,
        LINUX_APP_STEP,
        *COMPILE_STEPS,
    ),
    "quick": STEPS,
    "static": STATIC_STEPS,
    "slow": (*SLOW_STEPS, LINUX_STEP),
    "compile": COMPILE_STEPS,
}


def refs_of_current_branch() -> str:
    """The line Git would give the pre-push hook for pushing this branch to its remote branch."""
    branch = git("rev-parse", "--abbrev-ref", "HEAD").strip() or "HEAD"
    local = git("rev-parse", "HEAD").strip()
    # Without a remote branch, the leak check compares with everything that is on any remote.
    remote = git("rev-parse", "@{upstream}").strip() or NO_COMMIT
    return f"refs/heads/{branch} {local} refs/heads/{branch} {remote}\n"


def development_push(refs: str) -> bool:
    """Only a single, well-formed development branch update qualifies for smoke tests."""
    fields = refs.split()
    if len(fields) != 4:
        return False
    _, local, target, remote = fields
    return (
        target.startswith("refs/heads/")
        and target not in ("refs/heads/main", "refs/heads/")
        and len(local) in (40, 64)
        and len(remote) == len(local)
        and local.strip("0") != ""
        and re.fullmatch("[0-9a-f]+", local + remote) is not None
    )


def only_markdown_pushed(refs: str) -> bool:
    """True when every file the pushed commits change is a .md file; False when unsure."""
    changed: List[str] = []
    for line in refs.splitlines():
        fields = line.split()
        if len(fields) != 4 or fields[1] == NO_COMMIT:
            continue  # a deleted branch changes no files
        local, remote = fields[1], fields[3]
        if remote == NO_COMMIT:
            # A new branch: the files of its commits that no remote has yet.
            names = git("log", "--name-only", "--format=", local, "--not", "--remotes")
        else:
            names = git("diff", "--name-only", remote, local)
        changed += [name for name in names.splitlines() if name.strip()]
    # Nothing found also means Git could not tell (e.g. an unknown remote commit): check everything.
    return bool(changed) and all(name.lower().endswith(".md") for name in changed)


# A traceback line (File "D:\x\test_a.py", line 12) or a diagnostic (app.py:12:5: ... / --> app.py:12:5).
TRACEBACK_LOCATION = re.compile(r'^\s*File "([^"]+)", line (\d+)')
DIAGNOSTIC_LOCATION = re.compile(r"^\s*(?:-->\s*)?([^\s:\"]+(?::[\\/][^\s:\"]+)?):(\d+):\d+")


def with_links(output: str) -> str:
    """The output with a file:/// link under each line that names an existing file and line.

    VS Code's "Show Command Output" shows a failed push as plain text, where only full links can
    be clicked; relative diagnostics are resolved from the launcher folder (where Ruff and
    Pyrefly run) or the repository.
    """
    lines: List[str] = []
    # A traceback's link waits until its source line and ~~~^^^ markers (indented deeper) are shown.
    pending, pending_indent = "", 0
    for line in output.splitlines():
        plain = _ui.strip_ansi(line)
        indent = len(plain) - len(plain.lstrip())
        if pending and (not plain.strip() or indent <= pending_indent):
            lines.append(pending)
            pending = ""
        lines.append(line)
        traceback = TRACEBACK_LOCATION.match(plain)
        match = traceback or DIAGNOSTIC_LOCATION.match(plain)
        if not match:
            continue
        for base in (Path(), DONT_CHANGE_DIR, PROJECT_ROOT):
            path = base / match.group(1)
            if path.is_file():
                link = " " * (indent + 4) + _ui.file_link(path, int(match.group(2)))
                if traceback:
                    pending, pending_indent = link, indent
                else:
                    lines.append(link)
                break
    if pending:
        lines.append(pending)
    return "\n".join(lines)


def test_failure_reason(output: str, code: int) -> str:
    """Translate common failed contracts into repairs; retain test names for unknown failures."""
    output = _ui.strip_ansi(output)
    mismatch = re.search(r"^AssertionError: (Settings mismatch: .+)$", output, re.MULTILINE)
    if mismatch:
        return mismatch.group(1) + " Review both settings files and commit the correction."
    names = list(dict.fromkeys(re.findall(r"^(?:FAIL|ERROR): (\w+)", output, re.MULTILINE)))
    known = {
        "test_batch_and_settings_files_use_crlf": "CRLF line endings",
        "test_the_file_tables_name_existing_files": "README file tables",
        "test_every_test_file_is_in_exactly_one_group": "test-group registration",
    }
    if len(names) > 1:
        labels = [known.get(name, (name[5:] if name.startswith("test_") else name).replace("_", " ")) for name in names]
        shown = "; ".join(labels[:3]) + (f"; +{len(names) - 3} more" if len(names) > 3 else "")
        return f"{len(names)} launcher checks failed: {shown}. Fix the failures listed in the details."
    if names == ["test_batch_and_settings_files_use_crlf"]:
        file = re.search(r"([^\r\n:]+) must use CRLF line endings", output)
        target = file.group(1).strip() if file else "Batch/settings files"
        return f"{target} needs Windows CRLF line endings. Save with CRLF, then commit the correction."
    if names == ["test_the_file_tables_name_existing_files"]:
        missing = re.findall(r"^'(test_\w+\.py)'", output, re.MULTILINE)
        if missing:
            return "tests/README.md is missing file-table entries for " + ", ".join(missing[:3]) + ". Add the entries."
        return "README file tables are missing or outdated. Update the listed file references."
    if names == ["test_every_test_file_is_in_exactly_one_group"]:
        return "Test files are missing from groups.py or listed twice. Register each test file in exactly one group."
    if names:
        name = names[0][5:] if names[0].startswith("test_") else names[0]
        return "Launcher test failed: " + name.replace("_", " ") + ". Fix the failure shown in the details."
    return f"Launcher tests could not complete (exit code {code}). Check the test runner error in the details."


def failure_reason(step: Step, code: int, output: str) -> str:
    """A short cause for the popup; keep full diagnostics in the expanded output."""
    output = _ui.strip_ansi(output)
    if step.label == "Tests":
        return test_failure_reason(output, code)
    if step.label.startswith("Verify launcher"):
        checks = re.findall(r"^\s*(Ruff lint|Ruff format|Pyrefly)\s+FAILED\s*$", output, re.MULTILINE)
        detail = ": " + ", ".join(dict.fromkeys(checks)) if checks else " (Ruff or Pyrefly)"
        return (
            "Launcher code checks failed"
            + detail
            + ". Run checks\\single\\verify_launcher.bat --fix; fix any remaining diagnostics."
        )
    if step.label == "Repository check":
        repairs = {
            "Tracked but ignored": "Files matched by .gitignore are still tracked. Remove them from Git tracking.",
            "Exception without effect": "A .gitignore exception does not work. Fix the reported ignore rules.",
            "Mixed line endings": "Files mix LF and CRLF line endings. Normalize the reported files.",
            "Case-only difference": "File names differ only by letter case. Rename them to work on Windows.",
            "Generated file tracked": "Generated files are tracked. Remove generated files from Git tracking.",
            "Nested Git repository": "A nested Git repository was found. Review the reported folder.",
            "Large file": "Tracked files exceed the size limit. Review the large files listed in the details.",
        }
        for category, repair in repairs.items():
            if re.search(re.escape(category) + r" \(\d+\)", output):
                return repair
        if any(
            label in output
            for label in ("Reserved Windows name", "Character Windows forbids", "Ends with a dot or space", "Long path")
        ):
            return "File paths are incompatible with Windows. Rename or shorten the reported paths."
        return "Repository file/path checks failed. Fix the reported repository issues."
    return f"{step.label} failed (exit code {code}). Fix the error shown in the details."


def run_step(step: Step, refs: str, *, hook: bool = False) -> int:
    """Stream manual checks; buffer hook checks so a later failure gets the first output line."""
    try:
        env = os.environ.copy()
        if hook and step.label == "Tests":
            env["PYAPP_SETTINGS_PUSH_REFS"] = refs
        else:
            env.pop("PYAPP_SETTINGS_PUSH_REFS", None)
        if step.standalone:
            env = {key: value for key, value in env.items() if not key.upper().startswith("PYAPP_")}
        if step.label == WINDOWS_STEP.label and "PYAPP_STARTUP_BASELINE" in os.environ:
            env["PYAPP_STARTUP_BASELINE"] = os.environ["PYAPP_STARTUP_BASELINE"]
        env.update(step.env)
        if step.label == COMPILE_STEPS[0].label:
            # Include compiler installs, compiler subprocesses and onefile extraction.
            scratch = str(check_temp_dir())
            env.update(TEMP=scratch, TMP=scratch, TMPDIR=scratch)
        if step.log is not None:
            env.update(PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1")
            # Only commands from the fixed groups above. Preserve live progress on long builds.
            with step.log.open("w", encoding="utf-8", buffering=1) as log, subprocess.Popen(  # noqa: S603
                step.command,
                stdin=subprocess.PIPE if step.reads_refs else subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                env=env,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if step.isolated_console else 0,
            ) as child:
                if child.stdin:
                    child.stdin.write(refs.encode("utf-8"))
                    child.stdin.close()
                if child.stdout:
                    for raw in child.stdout:
                        line = raw.decode("utf-8", "replace").rstrip("\r\n")
                        log.write(_ui.strip_ansi(line) + "\n")
                        if not step.quiet:
                            _ui.info(line)
                return child.wait()
        captured = hook or step.isolated_console
        completed = subprocess.run(  # noqa: S603
            step.command,
            input=refs.encode("utf-8") if step.reads_refs else None,
            stdin=subprocess.DEVNULL if step.standalone and not step.reads_refs else None,
            stdout=subprocess.PIPE if captured else None,
            stderr=subprocess.STDOUT if captured else None,
            check=False,
            env=env,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if captured else 0,
        )
    except OSError as error:
        if step.log is not None:
            step.log.write_text(str(error), encoding="utf-8")
            _ui.error(str(error))
            return 1
        if not hook:
            raise
        _ui.info(
            f'Push blocked: Cannot start {step.label}. Check Python/tool availability. Click "Show Command Output" for details.'
        )
        _ui.info(str(error))
        return 1
    if step.isolated_console and not hook:
        output = completed.stdout.decode("utf-8", "replace")
        _ui.info("\n".join(output.splitlines()))
    if hook and completed.returncode and not (step.can_skip and completed.returncode == SKIPPED):
        # Normalize captured Windows line endings before print() translates them again.
        output = "\n".join(completed.stdout.decode("utf-8", "replace").splitlines()).strip()
        if output.startswith("Push blocked:"):
            _ui.info(output)  # the leak check's own report, with its first line and sections
        else:
            reason = failure_reason(step, completed.returncode, output)
            _ui.info(f'Push blocked: {reason} Click "Show Command Output" for details.')
            if output:
                # Under its own heading, so it does not run into the summary of the checks below.
                _ui.heading(f"Output of {step.label}")
                _ui.info(with_links(output))
    return completed.returncode


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--pushing", action="store_true", help="for the pre-push hook: reads its input, stops early")
    parser.add_argument("group", nargs="?", choices=list(GROUPS), default="full", help="which checks (default full)")
    parser.add_argument("--quick", action="store_true", help='the same as the group "quick"')
    parser.add_argument("--allow-warnings", action="store_true", help="let Pyrefly pass with only warnings")
    parser.add_argument("--skip-clean-windows", action="store_true", help="omit the VirtualBox check from full")
    parser.add_argument("--one-at-a-time", action="store_true", help="never run long checks side by side (full, slow)")
    parser.add_argument("--report-dir", type=Path, help="empty folder for full check results")
    parser.add_argument(
        "--failed",
        nargs="?",
        type=Path,
        const=Path(),
        metavar="REPORT",
        help="only what did not pass in this report folder (default: the last one)",
    )
    arguments = parser.parse_args(argv)
    group = "quick" if arguments.pushing or arguments.quick else arguments.group
    if arguments.failed is not None and group not in ("full", "slow"):
        parser.error("--failed needs a run with a report: full or slow")
    steps = GROUPS[group]
    refs = sys.stdin.read() if arguments.pushing else refs_of_current_branch()
    results: List[List[str]] = []
    failed = False
    full = group == "full"
    report = (arguments.report_dir or check_report.new_report()) if group in ("full", "slow") else None
    conditions: Dict[str, str] = {}
    earlier: Dict[str, Tuple[int, str]] = {}  # with --failed: (number, time) of the checks that passed
    earlier_report: Optional[Path] = None
    same_code = True
    if report:
        conditions = _conditions(allow_warnings=arguments.allow_warnings)
        if arguments.failed is not None:
            earlier_report, earlier, same_code = _earlier_results(arguments.failed, conditions)
        report = report.resolve()
        report.mkdir(parents=True, exist_ok=True)
        if any(report.iterdir()):
            raise RuntimeError(f"Choose an empty report directory: {report}")
        _ui.info(f"Report: {report / 'index.html'}")
        check_report.save_conditions(report, conditions)
    revision = refs.strip()
    chosen = [
        step
        for step in steps
        if not (step is WINDOWS_STEP and arguments.skip_clean_windows) and step.label not in earlier
    ]
    if not arguments.pushing:
        together = _durations.describe(_durations.total(_durations.usual(step.command) for step in chosen))
        _ui.info(f"{len(chosen)} checks, usually {together} in total.")
    if report:  # the page lists the checks and their usual time from the start
        check_report.render(report, _not_run(steps), revision)
    # A push watched in a terminal shows each step as it finishes; editors (VS Code) get no extra
    # lines, so that a failure still starts with the "Push blocked: ..." line they display.
    live = arguments.pushing and _ui.interactive()
    text_only = arguments.pushing and only_markdown_pushed(refs)
    if (
        arguments.pushing
        and not text_only
        and os.environ.get("PYAPP_DEV_PUSH_TESTS", "smoke") == "smoke"
        and development_push(refs)
    ):
        steps = (*STATIC_STEPS, STEPS[-1]._replace(command=[*STEPS[-1].command, "--smoke"]))
        print(
            "Development push: launcher smoke tests only (entrypoint, settings, project files and wrapper).",
            file=sys.stderr,
        )
    if live:
        _ui.heading("Checks before the push")
    long_steps: Dict[int, Step] = {}  # position in steps and results
    for step in steps:
        started = time.monotonic()
        if step is WINDOWS_STEP and arguments.skip_clean_windows:
            results.append([step.label, "omitted by request", ""])
            continue
        if report and earlier_report and step.label in earlier:
            number, duration = earlier[step.label]
            if same_code:
                check_report.copy_evidence(
                    earlier_report, number, report, len(results) + 1, windows=step is WINDOWS_STEP
                )
            results.append([step.label, "passed" if same_code else NOT_REPEATED, duration])
            continue
        if text_only and step.label in NOT_FOR_TEXT_ONLY_PUSHES:
            results.append([step.label, "skipped (only .md files changed)", ""])
            if live:
                _ui.done(step.label, True, 0.0, "skipped: only .md files changed")
            continue
        if live:
            _ui.progress(f"  » {step.label} ...")
        selected = step
        if step in (VERIFY_LAUNCHER, LATEST) and arguments.allow_warnings:
            selected = step._replace(command=[*step.command, "--allow-warnings"])
        if report:
            selected = selected._replace(log=report / f"{len(results) + 1:02}.log")
            if step is WINDOWS_STEP:
                command = [*selected.command, "--evidence", str(report / "windows")]
                if earlier_report and same_code and (earlier_report / "windows").is_dir():
                    command += ["--repeat-failed", str(earlier_report / "windows")]
                selected = selected._replace(command=command)
            if step.beside:
                long_steps[len(results)] = selected
                results += _not_run([step])
                continue
            _ui.heading(step.label)
            note = _durations.announcement(step.command)
            if note:
                _ui.info(note)
        code = run_step(selected, refs, hook=arguments.pushing)
        status = _status(step, code)
        seconds = time.monotonic() - started
        results.append([step.label, status, f"{seconds:.1f} s"])
        if live:
            _ui.done(step.label, status != "FAILED", seconds, "skipped" if status == "skipped" else "")
        if report:
            check_report.render(report, results + _not_run(steps[len(results) :]), revision)
        if status == "FAILED" or (full and status == "skipped"):
            failed = True
            if arguments.pushing:
                break  # the push stops anyway; no need to wait for the rest
    if report and long_steps:
        _run_long_steps(long_steps, results, refs, report, one_at_a_time=arguments.one_at_a_time)
        failed = failed or any(results[position][1] == "FAILED" for position in long_steps)
    if not live:
        # A push stops at the first failure: the steps after it are listed as not run, so the
        # summary says what was and was not checked.
        results += [[step.label, "not run", ""] for step in steps[len(results) :]]
        _ui.heading("Checks before the push" if arguments.pushing else "All checks")
        # The table aligns all but the last column right: the names read best as that last one.
        _ui.table(
            ("result", "time", "check"),
            [(_ui.check_result(status), seconds, label) for label, status, seconds in results],
        )
    _ui.blank_line()
    if report:
        _ui.info(f"Report: {report / 'index.html'}")
        if conditions["code"] != check_report.code_state():
            check_report.save_conditions(report, {})
            _ui.warn("The code changed during the run, so --failed cannot take over these results.")
        if not same_code and not failed:
            _ui.warn(
                "Incomplete. The checks that passed before the code changed were not repeated: use --failed again."
            )
            return 2
        if arguments.skip_clean_windows and not failed:
            _ui.warn("Incomplete. Windows checks were omitted.")
            return 2
    if failed:
        how = "To push anyway, once: git push --no-verify" if arguments.pushing else "See the output above."
        _ui.error(f"A check failed. {how}")
        return 1
    if any(status == "skipped" for _, status, _ in results):
        _ui.warn("verify_launcher was skipped: put Ruff on PATH, or install uv for uvx.")
    _ui.success("Selected checks passed." if arguments.skip_clean_windows else "All checks passed.")
    return 0


# --- Private helpers ---


def _conditions(*, allow_warnings: bool) -> Dict[str, str]:
    """What a passed check of this run depends on, for a later --failed."""
    return {
        "code": check_report.code_state(),
        "allow_warnings": str(allow_warnings),
        "startup_baseline": os.environ.get("PYAPP_STARTUP_BASELINE", ""),
    }


def _earlier_results(folder: Path, conditions: Dict[str, str]) -> Tuple[Path, Dict[str, Tuple[int, str]], bool]:
    """The report to continue, its passed checks as {label: (number, time)}, and whether the code is the same."""
    found = check_report.latest_report() if folder == Path() else folder.resolve()
    if found is None:
        raise RuntimeError("There is no earlier report to continue. Name its folder: --failed FOLDER")
    report = check_report.read_report(found)
    before = report["conditions"]
    same_code = bool(conditions["code"]) and before.get("code") == conditions["code"]
    strict = conditions["allow_warnings"] == before.get("allow_warnings") or conditions["allow_warnings"] == "True"
    passed = {}
    for label, (number, status, duration) in report["results"].items():
        if status not in ("passed", NOT_REPEATED) or (status == NOT_REPEATED and same_code):
            continue
        if label in (VERIFY_LAUNCHER.label, LATEST.label) and not strict:
            continue  # it may have passed with warnings
        if label == WINDOWS_STEP.label and before.get("startup_baseline", "") != conditions["startup_baseline"]:
            continue
        passed[label] = (number, duration if EARLIER in duration else f"{duration} ({EARLIER})")
    _ui.info(f"Continues: {found}")
    if same_code:
        _ui.info(f"{len(passed)} passed results are taken over: the code is the same.")
    else:
        _ui.warn("The code is not the one of that report: its passed checks count as not repeated.")
    return found, passed, same_code


def _status(step: Step, code: int) -> str:
    return "skipped" if step.can_skip and code == SKIPPED else "passed" if code == 0 else "FAILED"


def _run_long_steps(
    steps: Dict[int, Step], results: List[List[str]], refs: str, report: Path, *, one_at_a_time: bool
) -> None:
    """Run the long steps side by side and put each result at its position in ``results``.

    Their output goes into their logs only; the window shows what starts and ends.
    """

    def needs(step: Step) -> Tuple[float, int]:
        memory, processors = step.beside or (0.0, 1)
        if step.label == WINDOWS_STEP.label and "PYAPP_STARTUP_BASELINE" in os.environ:
            # A release compares the guest's startup time with the previous one: nothing may disturb it.
            processors = _background.processors()
        return memory, processors

    def running(step: Step) -> Callable[[], int]:
        return lambda: run_step(step._replace(quiet=True), refs)

    # The longest first, so the short ones fill the gaps.
    order = sorted(steps, key=lambda position: _durations.usual(steps[position].command) or (0, 0), reverse=True)
    chosen = [steps[position] for position in order]

    def started(index: int) -> None:
        usual = _durations.describe(_durations.usual(chosen[index].command))
        _ui.step(f"{chosen[index].label} started (usually {usual}) ...")
        results[order[index]][1] = "running"
        check_report.render(report, results, refs.strip())

    def finished(index: int, code: int, seconds: float) -> None:
        step = chosen[index]
        status = _status(step, code)
        results[order[index]] = [step.label, status, f"{seconds:.1f} s"]
        check_report.render(report, results, refs.strip())
        _ui.done(step.label, code == 0, seconds)
        if code and step.log and step.log.is_file():
            lines = step.log.read_text(encoding="utf-8", errors="replace").splitlines()
            _ui.info("\n".join(f"      {line}" for line in lines[-FAILED_LINES:]))

    _ui.heading("Long checks" if one_at_a_time else "Long checks, side by side as far as memory allows")
    jobs = [_parallel.Job(step.label, running(step), *needs(step)) for step in chosen]
    _parallel.run_jobs(jobs, started=started, finished=finished, one_at_a_time=one_at_a_time)


def _not_run(steps: Sequence[Step]) -> List[List[str]]:
    """Report rows of the checks that did not run yet, with their usual time."""
    return [[step.label, "not run", f"usually {_durations.describe(_durations.usual(step.command))}"] for step in steps]


if __name__ == "__main__":
    context = (
        "Push blocked: Pre-push checks could not complete. Review the tool error." if "--pushing" in sys.argv else ""
    )
    if "--pushing" in sys.argv and not os.environ.get("PYAPP_CHECKING_GIT_SNAPSHOT"):
        from git_snapshot import push_checks

        raise SystemExit(_ui.run(lambda: push_checks(sys.stdin.read()), context))
    _background.stay_in_background()
    raise SystemExit(_ui.run(main, context))
