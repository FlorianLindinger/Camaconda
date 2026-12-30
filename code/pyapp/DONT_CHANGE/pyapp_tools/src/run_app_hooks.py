"""The launcher's checks in the app's Git hooks: git_hooks in developer_settings.py chooses them.

    pre-commit  "leaks"  secrets and personal data in the staged changes (check_git_leaks.py)
                "ruff"   Ruff lint and format check of the staged app files (check_staged_ruff.py --app)
                "pyrefly" Pyrefly diagnostics (only errors block), with the app's environment and its
                         pyrefly-baseline.json if there is one (check_app.py --app-hook; staged files)
    pre-push    "tests"  legacy project test run per submitted tip
    test_runs selects suites by commit branch or push destination in a temporary Git checkout.

DONT_CHANGE/data/git_hooks/run_hook.sh runs this; Setup points Git there (scripts/github/app_hooks.py).

Usage: run_app_hooks.py pre-commit|pre-push   (exit code 1: a check failed)
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Dict, List, Mapping, Optional, Sequence, Tuple

import _ui
import git_snapshot
from _paths import CODE_DIR, DONT_CHANGE_DIR, PROJECT_ROOT, VENV_PYTHON
from check_repository import git

sys.path.insert(0, str(CODE_DIR))

SOURCE = Path(__file__).resolve().parent
TEST_COMMAND = ("cmd", "/d", "/c", str(DONT_CHANGE_DIR / "B" / "run.bat"), "dev", "run-tests")
DEFAULT = ("leaks",)  # when developer_settings.py cannot be read: never skip the leak check


def wanted_checks() -> Sequence[str]:
    """git_hooks from developer_settings.py."""
    try:
        from pyapp.DONT_CHANGE.scripts.settings.config import settings

        value = getattr(settings(), "git_hooks", DEFAULT)
        return [name for name in value if isinstance(name, str)] if isinstance(value, (list, tuple)) else DEFAULT
    except Exception as error:  # a broken settings file must not let a secret through
        _ui.warn(f"git_hooks not read from developer_settings.py ({error}); running the leak check only.")
        return DEFAULT


def commands(hook: str, wanted: Sequence[str]) -> List[List[str]]:
    """The commands of one hook, in order."""
    python = [sys.executable, "-B"]
    result: List[List[str]] = []
    if hook == "pre-commit":
        if "leaks" in wanted:
            result.append([*python, str(SOURCE / "check_git_leaks.py"), "--committing"])
        if "ruff" in wanted:
            result.append([*python, str(SOURCE / "check_staged_ruff.py"), "--app"])
        if "pyrefly" in wanted:
            # Warnings show in the editor; only errors block a commit.
            checker = [str(SOURCE / "check_app.py"), str(VENV_PYTHON), "False", "project"]
            result.append([*python, *checker, "--app-hook"])
    elif hook == "pre-push" and "tests" in wanted:
        result.append(list(TEST_COMMAND))
    return result


def launcher_uv() -> str:
    """The uv the launcher last used (tmp/runtime.cmd); "" if unknown."""
    try:
        lines = (DONT_CHANGE_DIR / "tmp" / "runtime.cmd").read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return ""
    for line in lines:
        if line.startswith('set "PYAPP_UV=') and line.rstrip().endswith('"'):
            path = line.rstrip()[len('set "PYAPP_UV=') : -1]
            return path if Path(path).is_file() else ""
    return ""


def test_plan(hook: str, runs: Mapping[str, Optional[str]], refs: str) -> Tuple[Optional[str], str]:
    """Choose one suite for the submitted destinations, regardless of the checked-out branch."""
    from pyapp.DONT_CHANGE.scripts.settings.config import event_suite

    if hook == "pre-commit":
        if not (runs.get("commit") or runs.get("commit_main")):
            return None, ""
        branch = git("symbolic-ref", "--quiet", "HEAD").strip()
        key = "commit_main" if branch == "refs/heads/main" and "commit_main" in runs else "commit"
        return event_suite(runs, key), f"{key} on {branch or 'detached HEAD'}"

    if not (runs.get("push") or runs.get("push_main")):
        return None, ""
    updates = []
    for line in refs.splitlines():
        if not line.strip():
            continue
        fields = line.split()
        if len(fields) != 4:
            raise ValueError("Invalid pre-push input: expected four fields per ref.")
        _, local, destination, remote = fields
        if set(local) == {"0"}:
            continue
        updates.append((local, destination, remote))
    if not updates:
        return None, "no updates or deletions only"

    suites = set()
    for _, destination, _ in updates:
        release = destination == "refs/heads/main" or destination.startswith("refs/tags/")
        suite = event_suite(runs, "push_main" if release else "push")
        if suite:
            suites.add(suite)
    reason = "push to " + ", ".join(ref for _, ref, _ in updates)
    if not suites:
        return None, reason + " (disabled)"
    if all(_documentation_only(local, remote) for local, _, remote in updates):
        return None, reason + " (documentation only)"
    return ("all" if len(suites) > 1 else suites.pop()), reason


def _documentation_only(local: str, remote: str) -> bool:
    # Disable renames so renaming code to README.md cannot hide the deleted source.
    if set(remote) == {"0"}:
        names = git("log", "--name-only", "--no-renames", "-m", "-z", "--format=", local, "--not", "--remotes", "--")
    else:
        names = git("diff", "--name-only", "--no-renames", "-z", remote, local, "--")
    paths = [name for name in names.split("\0") if name]
    return bool(paths) and all(path.lower().endswith((".md", ".rst")) for path in paths)


def submitted_tips(root: Path, refs: str) -> Dict[str, str]:
    """Group destinations by peeled commit so tags and branches sharing a tip run once."""
    tips: Dict[str, str] = {}
    for line in refs.splitlines():
        if not line.strip():
            continue
        fields = line.split()
        if len(fields) != 4:
            raise ValueError("Invalid pre-push input: expected four fields per ref.")
        revision = fields[1]
        if not revision.strip("0"):
            continue
        commit = (
            git_snapshot.git(root, "rev-parse", "--verify", "--end-of-options", revision + "^{commit}").decode().strip()
        )
        tips[commit] = tips.get(commit, "") + line + "\n"
    return tips


def run_submitted(root: Path, revision: Optional[str], command: List[str], uv: str) -> int:
    """Use only the staged or pushed app files, including its launcher and test configuration."""
    env = git_snapshot.clean_environment()
    env["PYAPP_ENTRYPOINT_NO_PAUSE"] = "1"
    if uv:
        env["PYAPP_UV"] = uv
    env["PYTEST_ADDOPTS"] = (env.get("PYTEST_ADDOPTS", "") + " -p no:cacheprovider").strip()
    for key in ("PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV", "UV_PROJECT_ENVIRONMENT"):
        env.pop(key, None)
    with git_snapshot.checkout(root, revision) as snapshot:
        source = TEST_COMMAND[3] if "run-tests" in command else str(SOURCE / "check_app.py")
        tool = snapshot / Path(source).relative_to(PROJECT_ROOT)
        if not tool.is_file():
            raise RuntimeError(f"Missing submitted launcher tool: {tool.relative_to(snapshot)}")
        submitted = command.copy()
        submitted[submitted.index(source)] = str(tool)
        return subprocess.run(  # noqa: S603
            submitted, cwd=snapshot, stdin=subprocess.DEVNULL, env=env, check=False
        ).returncode


def main(arguments: Sequence[str]) -> int:
    if len(arguments) != 1 or arguments[0] not in ("pre-commit", "pre-push"):
        _ui.error("Usage: run_app_hooks.py pre-commit|pre-push")
        return 2
    hook = arguments[0]
    action = "Commit" if hook == "pre-commit" else "Push"
    environment = {**os.environ, "PYAPP_ENTRYPOINT_NO_PAUSE": "1"}
    # Hooks start outside the launcher: the uv it found lets the checkers fetch Ruff and Pyrefly.
    uv = environment.get("PYAPP_UV") or launcher_uv()
    if uv:
        environment["PYAPP_UV"] = uv
    from pyapp.DONT_CHANGE.scripts.settings.config import settings, valid_test_runs

    wanted = wanted_checks()
    queue = commands(hook, wanted)
    try:
        runs: Mapping[str, Optional[str]] = getattr(settings(), "test_runs", {})
    except Exception:
        runs = {}  # wanted_checks already reported the fallback
    if not valid_test_runs(runs):
        _ui.error("Invalid test_runs in developer_settings.py. Check the event and automatic suite names.")
        return 1
    checks: List[Tuple[List[str], Optional[str], str]] = []
    if hook == "pre-commit":
        checks.extend((command, None, "") for command in queue)
        suite, reason = test_plan(hook, runs, "")
        if suite:
            checks.append(([*TEST_COMMAND, "--suite", suite, "-q"], None, reason))
    elif queue or runs.get("push") or runs.get("push_main"):
        explicit = "push" in runs or "push_main" in runs
        if queue and explicit:
            runs = {"push": "all", **runs}
        for revision, refs in submitted_tips(PROJECT_ROOT, sys.stdin.read()).items():
            if not explicit:
                checks.append(
                    (
                        list(TEST_COMMAND),
                        revision,
                        "git_hooks tests for " + ", ".join(line.split()[2] for line in refs.splitlines()),
                    )
                )
                continue
            suite, reason = test_plan(hook, runs, refs)
            if suite:
                checks.append(([*TEST_COMMAND, "--suite", suite, "-q"], revision, reason))
            else:
                print(f"Skipping app tests: {reason}.", file=sys.stderr)
    for command, revision, reason in checks:
        started = time.monotonic()
        testing = "run-tests" in command
        if testing or "--app-hook" in command:
            scope = f"commit {revision[:12]}" if revision else "staged index"
            if testing:
                print(f"App tests on {scope}: {reason}.", file=sys.stderr)
            else:
                print("Checking staged files with Pyrefly.", file=sys.stderr)
            code = run_submitted(PROJECT_ROOT, revision, command, uv)
        else:
            code = subprocess.run(command, stdin=subprocess.DEVNULL, env=environment, check=False).returncode  # noqa: S603
        if testing:
            print(f"App test hook took {time.monotonic() - started:.1f} s.", file=sys.stderr)
        if code:
            option = "git commit --no-verify" if hook == "pre-commit" else "git push --no-verify"
            print(
                f"{action} blocked by the app's Git hook ({hook}). To skip the hooks once: {option}. "
                "See git_hooks and test_runs in developer_settings.py.",
                file=sys.stderr,
            )
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(_ui.run(lambda: main(sys.argv[1:]), "The app's Git hook could not complete."))
