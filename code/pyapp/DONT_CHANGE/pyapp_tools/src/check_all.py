"""Run a group of checks with a summary: leaks, changelog, repository, Ruff, Pyrefly, tests and more.

    check_all.py [full]       everything (checks/check_all.bat): quick, slow, then compile
    check_all.py quick        what the pre-push hook runs: static and the tests (about a minute)
    check_all.py static       no tests: leaks, changelog, repository, project files copy, Ruff and
                              Pyrefly (seconds)
    check_all.py slow         the slow tests, test_all_pythons, test_fresh_clone, check_path_lengths,
                              the browser page tests (Node.js) and the app's tests (minutes)
    check_all.py compile      a build of every compilation preset (Nuitka: minutes each)
    check_all.py --pushing    used by git_hooks/pre-push: quick, with the refs Git gives the hook on
                              stdin, stopping at the first failure

The leak and changelog checks look at the commits this branch has that its remote does not.
test_fresh_clone sees only committed files. Without Ruff or Pyrefly, verify_launcher is skipped
rather than failed. Exit code 1 means a check failed.
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import List, NamedTuple, Optional, Tuple

import _ui
from _paths import DONT_CHANGE_DIR, PROJECT_ROOT
from check_repository import git

SOURCE = Path(__file__).resolve().parent
TEST_RUNNER = DONT_CHANGE_DIR / "pyapp_tools" / "tests" / "src" / "run_regressions.py"
NO_COMMIT = "0" * 40
SKIPPED = 2  # verify_launcher's exit code when Ruff or Pyrefly is missing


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
# Skipped by the hook when a push changes only Markdown files (e.g. TODO.md): neither reads them.
# The full check still runs them.
NOT_FOR_TEXT_ONLY_PUSHES = (VERIFY_LAUNCHER.label, "Tests")
# Never in the hook: each takes minutes and needs internet, too slow for every push.
SLOW_STEPS = (
    Step(
        "Slow tests (real uv, PyPI, a second Python)",
        [sys.executable, "-B", "-X", "utf8", str(TEST_RUNNER), "-q", "slow"],
        standalone=True,
        env=(("PYAPP_SLOW_TESTS", "1"),),
    ),
    Step(
        "Tests on Python 3.8, the configured Python and the newest Python",
        [sys.executable, "-B", "-X", "utf8", str(SOURCE / "test_all_pythons.py")],
        standalone=True,
    ),
    Step(
        "Fresh clone test", [sys.executable, "-B", "-X", "utf8", str(SOURCE / "test_fresh_clone.py")], standalone=True
    ),
    # Every path, also .venv and the files that appear later (bytecode, logs, updates, builds); the
    # repository check sees only tracked files. Not in the hook: its snapshot has no environment.
    Step(
        "Path lengths (also files that appear later)",
        [sys.executable, "-B", "-X", "utf8", str(SOURCE / "check_path_lengths.py"), "10"],
    ),
    # The regression tests skip it without Node.js; here a missing Node.js fails.
    Step("Browser page tests (Node.js)", [sys.executable, "-B", str(SOURCE / "test_browser_page.py")], standalone=True),
    # The app's own tests in code/tests, the way the dev tool run-tests runs them.
    Step(
        "App tests",
        [str(DONT_CHANGE_DIR / "B" / "run.bat"), "dev", "run-tests"],
        standalone=True,
        env=(("PYAPP_ENTRYPOINT_NO_PAUSE", "1"),),
        isolated_console=True,
    ),
)
# A build per preset: several minutes each with Nuitka, seconds with PyInstaller. Not standalone: the temporary Nuitka
# installation uses the uv this launcher chose.
COMPILE_STEPS = (
    Step(
        "Compilation presets (Nuitka, PyInstaller)",
        [sys.executable, "-B", "-X", "utf8", str(SOURCE / "test_compilation_presets.py")],
    ),
)
# Each has a batch file in pyapp_tools/checks (check_<name>.bat; "full" is check_all.bat).
GROUPS = {
    "full": STEPS + SLOW_STEPS + COMPILE_STEPS,
    "quick": STEPS,
    "static": STATIC_STEPS,
    "slow": SLOW_STEPS,
    "compile": COMPILE_STEPS,
}


def refs_of_current_branch() -> str:
    """The line Git would give the pre-push hook for pushing this branch to its remote branch."""
    branch = git("rev-parse", "--abbrev-ref", "HEAD").strip() or "HEAD"
    local = git("rev-parse", "HEAD").strip()
    # Without a remote branch, the leak check compares with everything that is on any remote.
    remote = git("rev-parse", "@{upstream}").strip() or NO_COMMIT
    return f"refs/heads/{branch} {local} refs/heads/{branch} {remote}\n"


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
        env.update(step.env)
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
    arguments = parser.parse_args(argv)
    steps = GROUPS["quick" if arguments.pushing or arguments.quick else arguments.group]
    refs = sys.stdin.read() if arguments.pushing else refs_of_current_branch()
    results: List[List[str]] = []
    failed = False
    # A push watched in a terminal shows each step as it finishes; editors (VS Code) get no extra
    # lines, so that a failure still starts with the "Push blocked: ..." line they display.
    live = arguments.pushing and _ui.interactive()
    text_only = arguments.pushing and only_markdown_pushed(refs)
    if live:
        _ui.heading("Checks before the push")
    for step in steps:
        started = time.monotonic()
        if text_only and step.label in NOT_FOR_TEXT_ONLY_PUSHES:
            results.append([step.label, "skipped (only .md files changed)", ""])
            if live:
                _ui.done(step.label, True, 0.0, "skipped: only .md files changed")
            continue
        if live:
            _ui.progress(f"  » {step.label} ...")
        selected = step
        if step is VERIFY_LAUNCHER and arguments.allow_warnings:
            selected = step._replace(command=[*step.command, "--allow-warnings"])
        code = run_step(selected, refs, hook=arguments.pushing)
        status = "skipped" if step.can_skip and code == SKIPPED else "passed" if code == 0 else "FAILED"
        seconds = time.monotonic() - started
        results.append([step.label, status, f"{seconds:.1f} s"])
        if live:
            _ui.done(step.label, status != "FAILED", seconds, "skipped" if status == "skipped" else "")
        if status == "FAILED":
            failed = True
            if arguments.pushing:
                break  # the push stops anyway; no need to wait for the rest
    if not live:
        # A push stops at the first failure: the steps after it are listed as not run, so the
        # summary says what was and was not checked.
        results += [[step.label, "not run", ""] for step in steps[len(results) :]]
        _ui.heading("Checks before the push" if arguments.pushing else "All checks")
        # The table aligns all but the last column right: the names read best as that last one.
        _ui.table(("result", "time", "check"), [[status, seconds, label] for label, status, seconds in results])
    _ui.blank_line()
    if failed:
        how = "To push anyway, once: git push --no-verify" if arguments.pushing else "See the output above."
        _ui.error(f"A check failed. {how}")
        return 1
    if any(status == "skipped" for _, status, _ in results):
        _ui.warn("verify_launcher was skipped: put Ruff and Pyrefly on PATH, or install uv for uvx.")
    _ui.success("All checks passed.")
    return 0


if __name__ == "__main__":
    context = (
        "Push blocked: Pre-push checks could not complete. Review the tool error." if "--pushing" in sys.argv else ""
    )
    if "--pushing" in sys.argv and not os.environ.get("PYAPP_CHECKING_GIT_SNAPSHOT"):
        from git_snapshot import push_checks

        raise SystemExit(_ui.run(lambda: push_checks(sys.stdin.read()), context))
    raise SystemExit(_ui.run(main, context))
