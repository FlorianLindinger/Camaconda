"""Dev tool update-app: install another release of the app itself, newer or older, or undo that.

For a downloaded copy of the app (a ZIP of the repository). The files come from GitHub's source archive of
the release tag. What the installed release shipped is known from generated/app_files.json, or from
the archive of that release, so only the app's own files change (scripts/standalone/app_files.py).

The files are changed in a new window after this one has closed: cmd.exe reads its batch file while it
runs, and that file is replaced too. The new version's Setup runs afterwards.
"""

from __future__ import annotations

import argparse
import ast
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any, Callable, Dict, List, Optional, Union
from urllib.parse import quote

from pyapp.DONT_CHANGE import pyapp_settings as paths
from pyapp.DONT_CHANGE.scripts.console_tools import (
    ANSI_CAUTION,
    ask,
    finish_tool,
    print_choices,
    print_fields,
    print_heading,
    print_info,
    print_success,
    print_warn,
    styled,
)
from pyapp.DONT_CHANGE.scripts.dev_tools.common import confirm
from pyapp.DONT_CHANGE.scripts.env.venv import refuse_mutation_while_running
from pyapp.DONT_CHANGE.scripts.errors import SettingsError, SetupError
from pyapp.DONT_CHANGE.scripts.github.downloads import open_download
from pyapp.DONT_CHANGE.scripts.github.issues import update_repository
from pyapp.DONT_CHANGE.scripts.github.update_check import fetch_releases, version_key
from pyapp.DONT_CHANGE.scripts.settings.config import app_version_text, settings
from pyapp.DONT_CHANGE.scripts.settings.settings_edit import edit_settings
from pyapp.DONT_CHANGE.scripts.standalone import app_files, launcher_swap
from pyapp.DONT_CHANGE.scripts.standalone.file_tools import atomic_json

PROJECT_ROOT = Path(paths.BACKEND_DIR).parents[1]
UPDATE_DIR = Path(paths.GENERATED_DIR) / "update"
BACKUP_DIR = Path(paths.GENERATED_DIR) / "backups"
SHIPPED_PATH = Path(paths.GENERATED_DIR) / "app_files.json"
# A release without this file cannot go forward again by itself.
OWN_FILE = "code/pyapp/DONT_CHANGE/scripts/dev_tools/update_app.py"
SHOWN = 15
NOTES_LINES = 30
RELEASES_SHOWN = 20
# Never replaced, also when a release contains such a file.
USER_DATA = ("code/pyapp/generated/app-data",)

Settings = Union[ModuleType, SimpleNamespace]


def cmd_update_app(arguments: List[str], *, window_closes: bool = False) -> bool:
    """Install another release of the app, newer or older, or undo the last update.

    Parameters
    ----------
    arguments
        The command line.
    window_closes
        The caller's window closes by itself when this returns True, so nobody is asked to close it.

    Returns
    -------
    bool
        Whether a new window has taken over and waits for this one to close.
    """
    parser = argparse.ArgumentParser(prog="update-app", description=(cmd_update_app.__doc__ or "").split("\n")[0])
    parser.add_argument("version", nargs="?", help="a release such as 1.2.0 (default: the newest)")
    parser.add_argument("--choose", action="store_true", help="choose from a list of all releases")
    parser.add_argument("--list", action="store_true", help="only list the releases")
    parser.add_argument("--check", action="store_true", help="only show what would change")
    parser.add_argument("--zip", help="a downloaded source ZIP of the app instead of a GitHub release")
    parser.add_argument("--undo", action="store_true", help="go back to the version before the last update")
    options = parser.parse_args(arguments)
    s = settings()
    print_heading("Update the app")
    if not (options.list or options.check):
        problem = install_problem()
        if problem:
            raise SetupError(problem)
    if options.undo:
        return _undo(s, window_closes)
    current = app_version_text(s).lstrip("v")
    if options.zip:
        return _install(s, current, None, Path(options.zip), options.check, window_closes=window_closes)
    repository = update_repository(s)
    if not repository:
        raise SetupError(
            "Releases cannot be found: set app_version and github_repository, and keep check_for_app_updates on, "
            "in developer_settings.py. A downloaded ZIP works with --zip PATH."
        )
    releases, problem = fetch_releases(repository)
    if problem:
        raise SetupError(problem)
    if options.list:
        print_choices(_release_lines(releases, current))
        return False
    release = _choose(releases, current) if options.choose else _find(releases, current, options.version)
    if release is None:
        return False
    return _install(s, current, release, None, options.check, repository, window_closes=window_closes)


def install_problem() -> str:
    """Why this copy of the app cannot replace its own files; "" when it can."""
    if (PROJECT_ROOT / ".git").exists():
        return (
            "This folder is a Git checkout. Update it with git pull, or git switch --detach v1.2.0 for another version."
        )
    return ""


def run_job(job_path: Path, wait_pid: int, status: Callable[[str, str], None]) -> int:
    """In the new window: change the files, then run the Setup of the version now installed."""
    title = "Update app"
    job = json.loads(job_path.read_text(encoding="utf-8"))
    backup = Path(job["backup"])
    status(title, "RUNNING")
    print("Waiting for the other window to close ...")

    def change() -> str:
        print("Changing the files ...")
        if job["action"] == "undo":
            record = app_files.restore(backup)
            _record_shipped(record.get("from", ""), record.get("shipped_before"))
            return f"Version {record.get('from') or 'before the update'} is back."
        _apply(job, backup)
        return f"Version {job['to']} is installed. The previous one is kept in\n{backup}"

    try:
        done = launcher_swap.change_when_closed(wait_pid, change, refuse_mutation_while_running)
    except (OSError, SetupError) as error:
        print(f"\nThe update did not finish: {error}")
        state = _state(backup)
        if state == "applying":
            print(f"Some files could not be put back. Run this file:\n{backup / app_files.RESTORE_FILE}")
        else:
            print("The previous version is in place." if state == "restored" else "Nothing was changed.")
        print("Close the app and editors, then try again.")
        status(title, "FAILED")
        input("\nPress Enter to close this window.")
        return 1
    finally:
        shutil.rmtree(job_path.parent, ignore_errors=True)
    print_success(done)
    print("\nRunning Setup ...", flush=True)
    status("Setup", "RUNNING")
    code = subprocess.run(  # noqa: S603 - the installed version's own Setup, relative as in update-launcher
        [os.environ.get("COMSPEC", "cmd.exe"), "/c", "DONT_CHANGE\\B\\run.bat", "setup"],
        cwd=paths.BACKEND_DIR,
        env={**os.environ, "PYAPP_TERMINAL_TITLE": title, "PYAPP_ENTRYPOINT_NO_PAUSE": "1"},
        check=False,
    ).returncode
    if code:
        print_warn("Setup did not finish. Run the Setup file in the app's folder.")
    elif job["action"] == "install":
        _tidy(backup.parent)
    status(title, "CHECK OUTPUT" if code else "DONE")
    input("\nPress Enter to close this window.")
    return 0


# --- Private helpers ---


def _state(backup: Path) -> str:
    """The state of an update's record, "" if it stopped before any file was changed."""
    try:
        return str(app_files.read_record(backup).get("state", ""))
    except OSError:
        return ""


def _tidy(backups: Path) -> None:
    try:
        removed = launcher_swap.remove_old_backups(backups, r"app-\d{12}", _state)
    except OSError as error:  # the update itself worked
        print_warn(f"Old backups could not be deleted: {error}")
    else:
        if removed:
            print_info(f"Deleted {removed} older app backup(s); the newest {launcher_swap.KEPT_BACKUPS} stay.")


def _find(releases: List[Dict[str, Any]], current: str, version: Optional[str]) -> Optional[Dict[str, Any]]:
    if version:
        for release in releases:
            if version_key(release["version"]) == version_key(version):
                return release
        raise SetupError(f"There is no release {version}. update-app --list shows all of them.")
    stable = [release for release in releases if not release["prerelease"]]
    newest = max(stable, key=lambda release: version_key(release["version"]), default=None)
    if newest is None or version_key(newest["version"]) <= version_key(current):
        print_success(f"You have the latest version ({current}).")
        print_info("For another version: update-app --choose")
        finish_tool("CANCELLED")
        return None
    return newest


def _choose(releases: List[Dict[str, Any]], current: str) -> Optional[Dict[str, Any]]:
    shown = releases[:RELEASES_SHOWN]
    print_choices(_release_lines(shown, current))
    if len(releases) > len(shown):
        print_info(f"{len(releases) - len(shown)} older ones are not shown; type the version of one, such as 1.2.0.")
    answer = ask("Choose a number or type a version (Enter = cancel):").strip()
    if answer.isdecimal() and 1 <= int(answer) <= len(shown):
        return shown[int(answer) - 1]
    if answer and answer.lower() != "q":
        return _find(releases, current, answer)
    finish_tool("CANCELLED")
    print_info("Nothing was changed.")
    return None


def _release_lines(releases: List[Dict[str, Any]], current: str) -> List[str]:
    notes = {True: "  (test version)", False: ""}
    return [
        f"{release['version'].ljust(14)}{release['date']}{notes[release['prerelease']]}"
        + ("  <- installed" if version_key(release["version"]) == version_key(current) else "")
        for release in releases
    ]


def _install(
    s: Settings,
    current: str,
    release: Optional[Dict[str, Any]],
    archive: Optional[Path],
    check: bool,
    repository: str = "",
    *,
    window_closes: bool = False,
) -> bool:
    if any(_state(folder) == "applying" for folder in BACKUP_DIR.glob("app-*")):
        raise SetupError("The last update was interrupted. Put the files back first: update-app --undo")
    if not check:
        _tell_if_running(s)
    UPDATE_DIR.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(dir=UPDATE_DIR, prefix=""))
    handed_off = False
    try:
        copy = stage / "new.zip"
        if archive is not None:
            try:
                shutil.copyfile(archive, copy)
            except OSError as error:
                raise SetupError(f"Cannot read {archive}: {error}") from error
        elif release is not None:
            print_info(f"Downloading version {release['version']} ...")
            _download(repository, release["tag"], copy)
        target = _open_release(copy)
        if release is not None:
            _check_download(repository, release["tag"], target)
        values = _literals(target.read(app_files.MARKER))
        version = release["version"] if release else str(values.get("app_version") or "unknown")
        shipped = _shipped_files(current, repository, stage)
        plan = app_files.plan_update(PROJECT_ROOT, shipped, target.files, _kept_paths(s))
        _show(s, current, version, values, release, plan, shipped is not None, OWN_FILE in target.files)
        if not plan.steps:
            print_success("All files already match this version.")
            return False
        if check:
            print_info("Nothing was changed.")
            return False
        if not _confirm_and_close(s, f"install version {version}"):
            return False
        _start_window(
            stage,
            {
                "action": "install",
                "archive": str(copy),
                "steps": plan.steps,
                "from": current,
                "to": version,
                "files": target.files,
                "backup": str(BACKUP_DIR / time.strftime("app-%y%m%d%H%M%S")),
            },
            window_closes,
        )
        handed_off = True
        return True
    finally:
        if not handed_off:
            shutil.rmtree(stage, ignore_errors=True)


def _undo(s: Settings, window_closes: bool) -> bool:
    records = []
    for folder in sorted(BACKUP_DIR.glob("app-*"), reverse=True):
        try:
            record = app_files.read_record(folder)
        except OSError:
            continue
        if record["state"] != "restored":
            records.append((folder, record))
    if not records:
        raise SetupError("There is no update to undo.")
    folder, record = records[0]
    print_fields([("Installed", record.get("to")), ("Back to", record.get("from")), ("Backup", folder)])
    print_info("Your settings and files stay as they are now.")
    _tell_if_running(s)
    if not _confirm_and_close(s, f"go back to version {record.get('from')}"):
        return False
    UPDATE_DIR.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(dir=UPDATE_DIR, prefix=""))
    _start_window(stage, {"action": "undo", "backup": str(folder)}, window_closes)
    return True


def _running() -> bool:
    from pyapp.DONT_CHANGE.scripts.runtime_state import ProcessRegistry

    return bool(ProcessRegistry(paths.PROCESS_REGISTRY_DIR).records()[0])


def _tell_if_running(s: Settings) -> None:
    """Before a download: the taskbar menu of the running app is where most users come from."""
    if _running():
        print_warn(f"{s.program_name} is running. It will be closed once you confirm. Save your work first.")


def _confirm_and_close(s: Settings, action: str) -> bool:
    """Ask, then close the running app; False when the user declined."""
    running = _running()
    question = f"close {s.program_name} and {action}" if running else action
    if not confirm(f"\n{question[0].upper()}{question[1:]}?"):
        finish_tool("CANCELLED")
        print_info("Nothing was changed.")
        return False
    if running:
        from pyapp.DONT_CHANGE.scripts.launcher_ui import stop_running_instances

        _, _, problems = stop_running_instances(s.stop_timeout_seconds, report=print_info)
        if problems:
            raise SetupError("The app could not be closed. Nothing was changed.\n" + "\n".join(problems))
    refuse_mutation_while_running()
    return True


def _apply(job: Dict[str, Any], backup: Path) -> None:
    # make-self-contained changed these settings on this PC; without them the app would need internet.
    local = _self_contained_settings()
    before = _read_shipped()
    # Found with the code of the installed version; after the change, imports would load the other one.
    user_files = _user_files()
    app_files.apply_update(
        PROJECT_ROOT,
        app_files.Release(Path(job["archive"])),
        [app_files.Step(*step) for step in job["steps"]],
        backup,
        {"from": job["from"], "to": job["to"], "shipped_before": before.get("files")},
        user_files,
    )
    # The new version is installed from here on: a problem is a warning, not a failed update.
    _record_shipped(job["to"], job["files"])
    if local:
        try:
            edit_settings(local)
        except (OSError, SettingsError, SetupError) as error:
            print_warn(f"This copy may need internet at its next start; run make-self-contained again ({error}).")


def _show(
    s: Settings,
    current: str,
    version: str,
    values: Dict[str, object],
    release: Optional[Dict[str, Any]],
    plan: app_files.Plan,
    known: bool,
    can_update: bool,
) -> None:
    older = bool(version_key(version)) and version_key(version) < version_key(current)
    print_fields([("Installed", current or "unknown"), ("New", version + (" (older)" if older else ""))])
    name = values.get("program_name")
    if isinstance(name, str) and name != s.program_name:
        print_warn(f'This release belongs to an app named "{name}", not "{s.program_name}".')
    notes = str(release.get("notes") or "").strip().replace("\r\n", "\n").split("\n") if release else []
    if any(notes):
        print_heading("Release notes")
        print("\n".join(notes[:NOTES_LINES]))
        if len(notes) > NOTES_LINES and release:
            print_info(f"... {len(notes) - NOTES_LINES} more lines: {release['url']}")
    print_heading("Files")
    counts = {action: sum(step.action == action for step in plan.steps) for action in ("add", "replace", "remove")}
    print_fields([("New", counts["add"]), ("Changed", counts["replace"]), ("Removed", counts["remove"])])
    _show_names("You changed these files. They are replaced; the backup keeps your version:", plan.modified, True)
    _show_names("Left as they are:", plan.kept, False)
    print_info("Everything else in the folder stays, such as your settings, data and logs.")
    if not known:
        print_warn("The files of the installed version are unknown, so files the new version dropped stay too.")
    if older:
        print_warn("An older version may not read settings or data saved by a newer one. A copy of them is kept.")
    if not can_update:
        print_warn(
            f'This version cannot update itself. To return, use "{app_files.RESTORE_FILE}" in the backup folder.'
        )


def _show_names(title: str, names: List[str], caution: bool) -> None:
    if not names:
        return
    print("  " + (styled(title, ANSI_CAUTION) if caution else title))
    for name in names[:SHOWN]:
        print(f"    {name}")
    if len(names) > SHOWN:
        print(f"    ... and {len(names) - SHOWN} more")


def _kept_paths(s: Settings) -> List[str]:
    """keep_on_update and the user's settings file, relative to the project folder."""
    kept = [*USER_DATA, *getattr(s, "keep_on_update", [])]
    configured = getattr(s, "user_settings_path", "")
    if configured:
        path = Path(os.path.normpath(Path(paths.BACKEND_DIR) / configured))
        if PROJECT_ROOT in path.parents:
            kept.append(path.relative_to(PROJECT_ROOT).as_posix())
    return kept


def _open_release(archive: Path) -> app_files.Release:
    import zipfile

    try:
        return app_files.Release(archive)
    except (OSError, zipfile.BadZipFile) as error:
        raise SetupError(f"The release cannot be used: {error}") from error


def _shipped_files(current: str, repository: str, stage: Path) -> Optional[Dict[str, str]]:
    """The files of the installed release: recorded by the last update, else from its archive on GitHub."""
    recorded = _read_shipped()
    if current and recorded.get("version") == current and isinstance(recorded.get("files"), dict):
        return recorded["files"]
    if not repository or not version_key(current):
        return None
    for tag in (f"v{current}", current):
        try:
            _download(repository, tag, stage / "installed.zip")
            return _open_release(stage / "installed.zip").files
        except SetupError:
            continue
    return None


def _download(repository: str, tag: str, target: Path) -> None:
    # The source archive, not an attached file: those can be compiled programs.
    address = f"https://api.github.com/repos/{repository}/zipball/{quote(tag, safe='')}"
    with open_download(address, f"The download of {tag} failed") as response, target.open("wb") as stream:
        shutil.copyfileobj(response, stream)


def _check_download(repository: str, tag: str, release: app_files.Release) -> None:
    """Compare the archive with the checksums of the tag's files in Git; GitHub has none for the archive itself."""
    entries = _git_files(repository, tag)
    if entries is None:
        print_warn("The release has too many files for GitHub's list, so the download was not compared with it.")
        return
    problems = app_files.differing_from_git(release, entries)
    if problems:
        raise SetupError(
            f"The download of {tag} does not match the files in {repository}, e.g. {problems[0]}. "
            "Nothing was changed. Try again."
        )
    print_info("The download matches the checksums of the files on GitHub.")


def _git_files(repository: str, tag: str) -> Optional[Dict[str, str]]:
    """Every file of the tag with its Git object ID (SHA-1); None if GitHub's answer leaves some out."""
    address = f"https://api.github.com/repos/{repository}/git/trees/{quote(tag, safe='')}?recursive=1"
    failure = f"The download of {tag} could not be checked, so nothing was changed"
    with open_download(address, failure) as response:
        answer = response.read()
    try:
        data = json.loads(answer.decode("utf-8"))
        if data["truncated"]:
            return None
        return {item["path"]: item["sha"] for item in data["tree"] if item["type"] == "blob"}
    except (ValueError, KeyError, TypeError) as error:
        raise SetupError(f"{failure}: {error}") from error


def _literals(source: bytes) -> Dict[str, object]:
    """The plain values in a developer_settings.py, without running it."""
    values: Dict[str, object] = {}
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError) as error:
        raise SetupError(f"The release has a broken developer_settings.py: {error}") from error
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            try:
                values[node.targets[0].id] = ast.literal_eval(node.value)
            except ValueError:
                continue
    return values


def _read_shipped() -> Dict[str, Any]:
    try:
        recorded = json.loads(SHIPPED_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return recorded if isinstance(recorded, dict) else {}


def _write_shipped(version: str, files: Optional[Dict[str, str]]) -> None:
    if files is None:
        SHIPPED_PATH.unlink(missing_ok=True)
    else:
        atomic_json(SHIPPED_PATH, {"version": version, "files": files})


def _record_shipped(version: str, files: Optional[Dict[str, str]]) -> None:
    """_write_shipped after the files have changed. Without the record, the next update asks GitHub."""
    try:
        _write_shipped(version, files)
    except OSError as error:
        print_warn(f"The list of the app's files could not be saved ({error}).")


def _self_contained_settings() -> Dict[str, object]:
    if not Path(paths.SELF_CONTAINED_UNDO_PATH).is_file():
        return {}
    from pyapp.DONT_CHANGE.scripts.dev_tools.self_contained import SELF_CONTAINED_SETTINGS

    s = settings()
    return {name: value for name, value in SELF_CONTAINED_SETTINGS.items() if getattr(s, name) == value}


def _user_files() -> List[Path]:
    """The user's settings and saved state. A copy goes to the backup: the other version may convert them."""
    from pyapp.DONT_CHANGE.scripts.app_api.app_data import select_storage, settings_file
    from pyapp.DONT_CHANGE.scripts.standalone.user_state import active_storage

    s = settings()
    storage = active_storage(select_storage(s))
    installed = storage.installed if storage.mode == "installed" else None
    candidates = (Path(settings_file(s.user_settings_path, installed)), storage.active_file)
    return [file for file in candidates if file.is_file()]


def _start_window(stage: Path, job: Dict[str, Any], window_closes: bool) -> None:
    job_path = stage / "job.json"
    atomic_json(job_path, job)
    # As in update-launcher: import before the files change, and pass paths as arguments, never as code.
    start = (
        "import sys; from pathlib import Path; sys.path.insert(0, sys.argv[1]); "
        "from pyapp.DONT_CHANGE.scripts.console_tools import enable_ansi, show_tool_result; "
        "from pyapp.DONT_CHANGE.scripts.dev_tools.update_app import run_job; "
        "enable_ansi(); sys.exit(run_job(Path(sys.argv[2]), int(sys.argv[3]), show_tool_result))"
    )
    subprocess.Popen(  # noqa: S603
        [sys.executable, "-I", "-B", "-c", start, paths.PYTHON_SCRIPTS_DIR, str(job_path), str(os.getppid())],
        cwd=paths.BACKEND_DIR,
        creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0),
        close_fds=True,
    )
    if window_closes:
        print_success("Ready. A new window changes the files and runs Setup.")
        return
    finish_tool("INPUT REQUIRED")
    print_success("Ready.")
    print_info(
        "Close this window (and the developer menu, if it is open): a new window then changes the files and runs Setup."
    )
