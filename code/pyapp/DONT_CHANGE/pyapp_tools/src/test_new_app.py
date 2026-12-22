"""Do what the first push of a new app does on GitHub; the template itself never runs these workflows.

Makes an app from the last commit in a temporary folder, commits it and runs the commands of its GitHub
workflows in a fresh checkout, as GitHub would:

    on Windows  Setup, then the app checks workflow (environment, Ruff, Pyrefly, the example tests)
    on Linux    the leak check workflow, over the whole history as for a new branch

GitHub runs both (pyapp-template-launcher-tests.yml). On Windows --linux runs the second one in WSL.
Only committed files are tested.

Usage: test_new_app.bat [--keep] [--linux] [--distribution Ubuntu]
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path
from typing import Dict, List, NamedTuple

import _git
import _ui
import test_fresh_clone as fresh
import test_linux
from _paths import PROJECT_ROOT

APP_NAME = "New App"
SETTINGS = f"\n\n# Added by test_new_app.\nprogram_name = {APP_NAME!r}\n"
NEW_BRANCH = "0" * 40  # what GitHub gives as the commit before the first push
# The conditions used in data/workflows, and whether they hold in a first run.
CONDITIONS = {
    "": True,
    "steps.passed.outputs.cache-hit != 'true'": True,
    "steps.passed.outputs.cache-hit == 'true'": False,
    "${{ !cancelled() && steps.checkout.outcome == 'success' }}": True,
}
STEP_TIMEOUT_SECONDS = 900


class Step(NamedTuple):
    name: str
    condition: str
    shell: str
    env: Dict[str, str]
    run: str


def workflow_steps(text: str) -> List[Step]:
    """The steps with a command of a data/workflows file (one job, the indentation used there)."""
    steps: List[Step] = []
    for block in re.split(r"(?m)^      - ", text.replace("\r\n", "\n").split("\n    steps:\n", 1)[1])[1:]:
        # The first key follows the dash; the others are indented like it.
        lines = ("        " + block).split("\n")
        keys: Dict[str, str] = {}
        nested: Dict[str, List[str]] = {}
        key = ""
        for line in lines:
            match = re.match(r"^ {8}([\w-]+):(?: (.*))?$", line)
            if match:
                key = match.group(1)
                keys[key] = (match.group(2) or "").strip()
            elif key and not re.match(r"^ {0,8}#", line):
                nested.setdefault(key, []).append(line[10:])
        if "run" not in keys:
            continue  # an action ("uses")
        env = dict(re.findall(r"(?m)^(\w+): \"?(.*?)\"?$", "\n".join(nested.get("env", []))))
        command = "\n".join(nested.get("run", [])) if keys["run"] == "|" else keys["run"]
        steps.append(Step(keys.get("name", command), keys.get("if", ""), keys.get("shell", "bash"), env, command))
    return steps


def make_app(app: Path) -> None:
    """The template's committed files as a new app with its own name and repository."""
    with tempfile.TemporaryDirectory() as folder:
        archive = Path(folder) / "template.zip"
        _git.output(PROJECT_ROOT, "archive", "--format=zip", "-o", str(archive), "HEAD", readable_paths=False)
        with zipfile.ZipFile(archive) as bundle:
            bundle.extractall(app)
    settings = app / "code" / "pyapp" / "developer_settings.py"
    with settings.open("a", encoding="utf-8") as file:
        file.write(fresh.TEST_SETTINGS + SETTINGS)
    _app_git(app, "init", "--quiet", "--initial-branch=main")
    _app_git(app, "remote", "add", "origin", "https://github.com/example/New-App.git")


def run_workflow(workflow: Path, checkout: Path, temporary: Path) -> str:
    """Run the workflow's commands in the checkout; returns what they wrote to GitHub's summary page."""
    output, summary = temporary / "output", temporary / "summary.md"
    summary.touch()
    env = {
        **fresh.clean_environment(),
        "CI": "true",
        "GITHUB_ACTIONS": "true",
        "GITHUB_EVENT_NAME": "push",
        "GITHUB_OUTPUT": str(output),
        "GITHUB_RUN_ID": "1",
        "GITHUB_STEP_SUMMARY": str(summary),
        "RUNNER_TEMP": str(temporary),
    }
    ran = 0
    for number, step in enumerate(workflow_steps(workflow.read_text(encoding="utf-8"))):
        if step.condition not in CONDITIONS:
            raise RuntimeError(f"Add the condition of step {step.name!r} to CONDITIONS: {step.condition}")
        if not CONDITIONS[step.condition]:
            continue
        _ui.step(step.name)
        script = temporary / f"step{number}{'.cmd' if step.shell == 'cmd' else '.sh'}"
        script.write_bytes(_script(step).encode("utf-8"))
        command = (
            f'cmd.exe /D /E:ON /V:OFF /S /C "CALL "{script}""'
            if step.shell == "cmd"
            else [_bash(), "--noprofile", "--norc", "-e", "-o", "pipefail", str(script)]
        )
        # GitHub's own values, such as the commit before the push.
        values = {name: NEW_BRANCH if "${{" in value else value for name, value in step.env.items()}
        result = subprocess.run(  # noqa: S603
            command, cwd=str(checkout), env={**env, **values}, timeout=STEP_TIMEOUT_SECONDS, check=False
        )
        if result.returncode:
            raise RuntimeError(f"The first push of a new app fails at {step.name!r} ({workflow.name}).")
        ran += 1
    if ran < 2:
        raise RuntimeError(f"Found only {ran} commands in {workflow.name}. Has its layout changed?")
    return summary.read_text(encoding="utf-8")


def check_windows(app: Path, checkout: Path, temporary: Path) -> None:
    """Setup, the first commit with the app's own hooks, then the app checks workflow."""
    log = temporary / "setup.txt"
    _ui.step("Running Setup in the new app ...")
    if not fresh.run_quietly(
        fresh.batch_command(app / fresh.SETUP_FILE), fresh.clean_environment(), app, log, STEP_TIMEOUT_SECONDS
    ):
        _ui.info(log.read_text(encoding="utf-8", errors="replace")[-3000:])
        raise RuntimeError("Setup failed in the new app.")
    workflows = sorted(path.name for path in (app / ".github" / "workflows").glob("*.yml"))
    if workflows != ["pyapp-app-checks.yml", "pyapp-app-leaks.yml"]:
        raise RuntimeError(f"Setup left these workflows in the new app: {workflows}")
    _commit_and_clone(app, checkout)
    summary = run_workflow(checkout / ".github" / "workflows" / "pyapp-app-checks.yml", checkout, temporary)
    if not re.search(r"\*\*App tests: [1-9]\d* passed\*\*", summary):
        raise RuntimeError(f"The example tests are missing on the summary page: {summary!r}")


def check_linux(app: Path, checkout: Path, temporary: Path) -> None:
    """The leak check workflow. Setup needs Windows, so it comes from the launcher's folder."""
    _commit_and_clone(app, checkout)
    run_workflow(checkout / "code" / "pyapp" / "DONT_CHANGE" / "data" / "workflows" / "leaks.yml", checkout, temporary)


def check_in_wsl(distribution: str, keep: bool) -> None:
    """Run this file in WSL, which checks the Linux workflow of the same commit."""
    script = test_linux.linux_path(distribution, Path(__file__))
    command = ["env", "FORCE_COLOR=1", "python3", "-B", script, *(["--keep"] if keep else [])]
    _ui.info(test_linux.run_linux(distribution, command, timeout=STEP_TIMEOUT_SECONDS, include_stderr=True))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--keep", action="store_true", help="keep the temporary app")
    parser.add_argument("--linux", action="store_true", help="on Windows: run the Linux part in WSL")
    parser.add_argument("--distribution", default="Ubuntu", help="the WSL distribution (default Ubuntu)")
    arguments = parser.parse_args()
    if arguments.linux and os.name == "nt":
        check_in_wsl(arguments.distribution, arguments.keep)
        return 0
    _ui.heading("New app on GitHub")
    fresh.report_uncommitted()
    # Resolved: a short name such as RUNNER~1 would not match the paths the tools print.
    root = Path(tempfile.mkdtemp(prefix="pyapp new app ")).resolve()
    _ui.fields([("Commit", fresh.git("log", "-1", "--format=%h %s").strip()), ("Temporary folder", root)])
    try:
        app, checkout, temporary = root / "app", root / "checkout", root / "temp"
        app.mkdir()
        temporary.mkdir()
        make_app(app)
        (check_windows if os.name == "nt" else check_linux)(app, checkout, temporary)
    finally:
        if not arguments.keep:
            fresh.remove_clone(root)
    _ui.success("The first push of a new app passes its GitHub checks.")
    return 0


# --- Private helpers ---


def _app_git(app: Path, *arguments: str) -> None:
    identity = ["-c", "user.name=Test", "-c", "user.email=test@example.invalid", "-c", "commit.gpgsign=false"]
    executable = shutil.which("git")
    if not executable:
        raise FileNotFoundError("Git is missing.")
    # A hook that runs this tool points Git at the template's repository.
    env = {name: value for name, value in fresh.clean_environment().items() if not name.startswith("GIT_")}
    subprocess.run([executable, *identity, *arguments], cwd=str(app), env=env, check=True)  # noqa: S603


def _commit_and_clone(app: Path, checkout: Path) -> None:
    _app_git(app, "add", "--all")
    _app_git(app, "commit", "--quiet", "-m", "First commit")
    _app_git(app, "clone", "--quiet", "--no-local", str(app), str(checkout))


def _bash() -> str:
    if os.name != "nt":
        return "bash"
    # Not the bash on PATH, which may be WSL's: Git's, as on GitHub.
    # git.exe is in cmd, bin or mingw64/bin of Git's folder, depending on PATH.
    git = shutil.which("git")
    for folder in Path(git).parents if git else ():
        if (folder / "git-bash.exe").is_file():
            return str(folder / "bin" / "bash.exe")
    raise FileNotFoundError("Git Bash is missing. Install Git for Windows.")


def _script(step: Step) -> str:
    if step.shell == "cmd":
        return "@echo off\r\n" + step.run.replace("\n", "\r\n") + "\r\n"
    return step.run + "\n"


if __name__ == "__main__":
    if sys.platform not in ("win32", "linux"):
        raise SystemExit("Needs Windows or Linux.")
    raise SystemExit(_ui.run(main))
