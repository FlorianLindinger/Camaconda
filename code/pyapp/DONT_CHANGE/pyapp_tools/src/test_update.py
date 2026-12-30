"""Update a working app from the last release to this commit, as update-launcher does for a user.

Installs the last released version (the newest vX.Y.Z tag; this commit while there is none) in a temporary
folder, runs Setup, starts the app, then runs that version's own update-launcher with a ZIP of the current
launcher. Afterwards the user's files must be unchanged, and Setup and the app must still work.
Then update-app installs a second version of the app itself and goes back to the first one.
check_candidate.py covers a blocked update and going back to the old version.

Only committed files are tested. Usage: test_update.bat [--keep]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path
from typing import Dict, List

import _git
import _ui
import test_fresh_clone as fresh
from _paths import CODE_DIR, PROJECT_ROOT

# Newer than any release, so the update is offered whatever version this commit has.
NEW_VERSION = "999.0.0"
VERSION_LINE = re.compile(rb'(?m)^LAUNCHER_VERSION = "[^"]+"')
LAUNCHER = "code/pyapp/DONT_CHANGE"
# The user's files an update must not touch.
USER_FILES = (
    "code/main.py",
    "code/pyapp/developer_settings.py",
    "code/pyapp/icons/icon.png",
)
# What an app folder collects: files of the app, portable settings and window layout, logs and exported data.
USER_DATA = {
    "code/notes.txt": "the user's own file\n",
    "code/settings.py": "from pyapp.default_settings import *\n\nmy_own_value = 1\n",
    "code/pyapp/generated/app-data/org.example/gui-state.json": "{}\n",
    "code/logs/earlier run.log": "a log\n",
    "code/exports/table.csv": "1,2\n",
}
# Runs the old version's real tool. Only the last step is kept back: it opens a window of its own, whose
# questions nobody could answer here, so the test runs the same command itself.
DRIVER = """import json, subprocess, sys
sys.path.insert(0, sys.argv[1])
from pyapp.DONT_CHANGE.scripts.dev_tools import update_launcher
subprocess.Popen = lambda command, **options: open(sys.argv[3], "w", encoding="utf-8").write(json.dumps(command))
update_launcher.cmd_update_launcher(["--allow-major", "--zip", sys.argv[2]])
"""
# The same for update-app.
APP_DRIVER = """import json, subprocess, sys
sys.path.insert(0, sys.argv[1])
from pyapp.DONT_CHANGE.scripts.dev_tools import update_app
subprocess.Popen = lambda command, **options: open(sys.argv[2], "w", encoding="utf-8").write(json.dumps(command))
update_app.cmd_update_app(sys.argv[3:])
"""
STEP_TIMEOUT_SECONDS = 900


def last_release(tags: List[str]) -> str:
    """The newest vX.Y.Z tag, or "" if nothing was released yet."""
    released = [tag for tag in tags if re.fullmatch(r"v\d+\.\d+\.\d+", tag) and tag != "v0.0.1"]
    return max(released, key=lambda tag: tuple(int(part) for part in tag[1:].split(".")), default="")


def build_candidate(target: Path, commit: str = "HEAD", version: str = NEW_VERSION) -> None:
    """The launcher of a commit as a release ZIP; by default the newest one, newer than every release.

    With ``version=""`` it keeps its own version.
    """
    source = target.with_name("launcher-source.zip")
    _git.output(PROJECT_ROOT, "archive", "--format=zip", "-o", str(source), commit, LAUNCHER, readable_paths=False)
    with zipfile.ZipFile(source) as old, zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as new:
        for name in old.namelist():
            data = old.read(name)
            if version and name == LAUNCHER + "/pyapp_settings.py":
                data = VERSION_LINE.sub(f'LAUNCHER_VERSION = "{version}"'.encode(), data)
            if not name.endswith("/"):
                new.writestr(name[len("code/pyapp/") :], data)


def check_update(app: Path, root: Path, marker: Path) -> None:
    env, log = fresh.clean_environment(), root / "log.txt"

    def start(name: str) -> None:
        _ui.step(f"Starting the app {name} ...")
        if marker.exists():
            marker.unlink()
        if not fresh.start_without_terminal(app, marker, env, log):
            raise RuntimeError(f"The app did not start {name}.\n{_tail(log)}")
        if not fresh.wait_until(lambda: fresh.no_instance_left(app), 60):
            raise RuntimeError(f"The app did not end {name}.")

    setup = next(app.glob("Setup*.cmd"))  # the app keeps its file, whatever this version calls it
    _ui.step("Running the old version's Setup ...")
    if not fresh.run_quietly(fresh.batch_command(setup), env, app, log, STEP_TIMEOUT_SECONDS):
        raise RuntimeError("The old version's Setup failed.\n" + _tail(log))
    start("before the update")
    before = _hashes(app)

    _ui.step("Running the old version's update-launcher ...")
    candidate, command_file = root / "candidate.zip", root / "command.json"
    build_candidate(candidate)
    result = subprocess.run(  # noqa: S603
        [sys.executable, "-B", "-X", "utf8", "-c", DRIVER, str(app / "code"), str(candidate), str(command_file)],
        cwd=str(root),
        env=env,
        input="y\n",
        text=True,
        encoding="utf-8",
        capture_output=True,
        timeout=STEP_TIMEOUT_SECONDS,
        check=False,
    )
    if result.returncode or not command_file.is_file():
        raise RuntimeError("update-launcher failed.\n" + (result.stdout + result.stderr)[-3000:])
    command = json.loads(command_file.read_text(encoding="utf-8"))
    # The window to wait for; here that would be this test itself.
    command[command.index("--versions") - 1] = "0"
    # Enter: run Setup with the new version, then close.
    swapped = subprocess.run(  # noqa: S603
        command,
        cwd=str(root),
        env=env,
        input="\n\n",
        text=True,
        encoding="utf-8",
        errors="replace",
        capture_output=True,
        timeout=STEP_TIMEOUT_SECONDS,
        check=False,
    )
    installed = (app / LAUNCHER / "pyapp_settings.py").read_bytes()
    if swapped.returncode or f'LAUNCHER_VERSION = "{NEW_VERSION}"'.encode() not in installed:
        raise RuntimeError("The new version was not installed.\n" + (swapped.stdout + swapped.stderr)[-3000:])
    if not any((app / "code/pyapp/generated/backups").glob("*/pyapp_settings.py")):
        raise RuntimeError("The old version was not kept in generated/backups.")
    changed = [name for name, digest in _hashes(app).items() if digest != before[name]]
    if changed:
        raise RuntimeError(f"The update changed the user's files: {', '.join(changed)}")
    _ui.step("Running the new version's Setup ...")
    if not fresh.run_quietly(fresh.batch_command(setup), env, app, log, STEP_TIMEOUT_SECONDS):
        raise RuntimeError("The new version's Setup failed.\n" + _tail(log))
    if not any(app.glob("*.lnk")):
        raise RuntimeError("The app has no shortcuts after the update.")
    start("after the update")
    # The app keeps its data in the installed folder now, with the settings the user had before.
    moved, project_settings = fresh.installed_data_root(marker) / "settings.py", app / "code/settings.py"
    if not moved.is_file() or moved.read_bytes() != project_settings.read_bytes():
        raise RuntimeError(f"The user's settings were not taken over to {moved}.")


def check_app_update(app: Path, root: Path, marker: Path, shipped: List[str]) -> None:
    """Version 1 to 2 of the app and back, with the real second window and Setup; data must stay.

    ``shipped`` are the files of the app's release.
    """
    sys.path.insert(0, str(CODE_DIR))
    from pyapp.DONT_CHANGE.scripts.standalone import app_files

    env, log = fresh.clean_environment(), root / "log.txt"
    settings = app / "code/pyapp/developer_settings.py"
    old_module, new_module = "code/part_of_version_1.py", "code/part_of_version_2.py"
    text = settings.read_text(encoding="utf-8")
    settings.write_text(text + 'app_version = "1.0.0"\n', encoding="utf-8")
    (app / old_module).write_bytes(b"VERSION = 1\n")
    present = [name for name in shipped if (app / name).is_file()]

    def release(name: str, own_module: str, settings_text: str) -> Path:
        with zipfile.ZipFile(root / name, "w", zipfile.ZIP_DEFLATED) as bundle:
            for file in present:
                if app / file != settings:
                    bundle.write(app / file, "app-release/" + file)
            bundle.writestr("app-release/code/pyapp/developer_settings.py", settings_text)
            bundle.writestr("app-release/" + own_module, "VERSION = 1\n")
        return root / name

    first = release("app-1.zip", old_module, settings.read_text(encoding="utf-8"))
    second = release("app-2.zip", new_module, text + 'app_version = "2.0.0"\n')
    # Known from GitHub's archive or from the previous update.
    record = {"version": "1.0.0", "files": app_files.Release(first).files}
    (app / "code/pyapp/generated/app_files.json").write_text(json.dumps(record), encoding="utf-8")
    before = {name: digest for name, digest in _hashes(app).items() if name in USER_DATA}
    for arguments, version in ((["--zip", str(second)], "2.0.0"), (["--undo"], "1.0.0")):
        _ui.step(f"Running update-app to version {version} ...")
        command_file = root / "app-command.json"
        command = [sys.executable, "-B", "-X", "utf8", "-c", APP_DRIVER, str(app / "code"), str(command_file)]
        shown = _run([*command, *arguments], root, env, "y\n")
        command = json.loads(command_file.read_text(encoding="utf-8"))
        command[-1] = "0"  # as above
        shown += _run(command, root, env, "\n")
        installed = f'app_version = "{version}"' in settings.read_text(encoding="utf-8").splitlines()[-1]
        modules = ((app / old_module).is_file(), (app / new_module).is_file())
        if not installed or modules != (version == "1.0.0", version == "2.0.0"):
            raise RuntimeError(f"Version {version} of the app was not installed.\n{shown[-3000:]}")
        changed = [name for name, digest in _hashes(app).items() if name in before and digest != before[name]]
        if changed:
            raise RuntimeError(f"update-app changed the user's files: {', '.join(changed)}")
        marker.unlink()
        if not fresh.start_without_terminal(app, marker, env, log):
            raise RuntimeError(f"Version {version} of the app did not start.\n{_tail(log)}")
        if not fresh.wait_until(lambda: fresh.no_instance_left(app), 60):
            raise RuntimeError(f"Version {version} of the app did not end.")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--keep", action="store_true", help="keep the temporary app")
    arguments = parser.parse_args()
    _ui.heading("Update from the last release")
    fresh.report_uncommitted()
    release = last_release(fresh.git("tag", "--list", "v*").split())
    if not release:
        _ui.info("No release yet: updating from this commit to a newer version number.")
    root = Path(tempfile.mkdtemp(prefix="pyapp update ")).resolve()
    _ui.fields([("From", release or "this commit"), ("To", "this commit"), ("Temporary folder", root)])
    try:
        app, marker = root / "my app", root / "marker.txt"
        source = root / "template.zip"
        _git.output(PROJECT_ROOT, "archive", "--format=zip", "-o", str(source), release or "HEAD", readable_paths=False)
        with zipfile.ZipFile(source) as bundle:
            bundle.extractall(app)
        fresh.prepare_clone(app, marker)
        for name, text in USER_DATA.items():
            (app / name).parent.mkdir(parents=True, exist_ok=True)
            (app / name).write_text(text, encoding="utf-8")
        check_update(app, root, marker)
        tracked = fresh.git("ls-tree", "-r", "-z", "--name-only", "HEAD").split("\0")
        check_app_update(app, root, marker, [name for name in tracked if name])
    finally:
        if not arguments.keep:
            fresh.remove_clone(root)
    _ui.success("An app from the last release still works after the update.")
    return 0


# --- Private helpers ---


def _run(command: List[str], folder: Path, env: Dict[str, str], answers: str) -> str:
    result = subprocess.run(  # noqa: S603
        command,
        cwd=str(folder),
        env=env,
        input=answers,
        text=True,
        encoding="utf-8",
        errors="replace",
        capture_output=True,
        timeout=STEP_TIMEOUT_SECONDS,
        check=False,
    )
    if result.returncode:
        raise RuntimeError("update-app failed.\n" + (result.stdout + result.stderr)[-3000:])
    return result.stdout + result.stderr


def _hashes(app: Path) -> Dict[str, str]:
    return {name: hashlib.sha256((app / name).read_bytes()).hexdigest() for name in (*USER_FILES, *USER_DATA)}


def _tail(log: Path) -> str:
    return log.read_text(encoding="utf-8", errors="replace")[-3000:] if log.is_file() else ""


if __name__ == "__main__":
    raise SystemExit(_ui.run(main))
