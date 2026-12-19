"""Update a working app from the last release to this commit, as update-launcher does for a user.

Installs the last released version (the newest vX.Y.Z tag; this commit while there is none) in a temporary
folder, runs Setup, starts the app, then runs that version's own update-launcher with a ZIP of the current
launcher. Afterwards the user's files must be unchanged, and Setup and the app must still work.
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
from _paths import PROJECT_ROOT

# Newer than any release, so the update is offered whatever version this commit has.
NEW_VERSION = "999.0.0"
VERSION_LINE = re.compile(rb'(?m)^LAUNCHER_VERSION = "[^"]+"')
LAUNCHER = "code/pyapp/DONT_CHANGE"
# The user's files an update must not touch.
USER_FILES = ("code/main.py", "code/notes.txt", "code/pyapp/developer_settings.py", "code/pyapp/icons/icon.png")
# Runs the old version's real tool. Only the last step is kept back: it opens a window of its own, whose
# questions nobody could answer here, so the test runs the same command itself.
DRIVER = """import json, subprocess, sys
sys.path.insert(0, sys.argv[1])
from pyapp.DONT_CHANGE.scripts.dev_tools import update_launcher
subprocess.Popen = lambda command, **options: open(sys.argv[3], "w", encoding="utf-8").write(json.dumps(command))
update_launcher.cmd_update_launcher(["--allow-major", "--zip", sys.argv[2]])
"""
STEP_TIMEOUT_SECONDS = 900


def last_release(tags: List[str]) -> str:
    """The newest vX.Y.Z tag, or "" if nothing was released yet."""
    released = [tag for tag in tags if re.fullmatch(r"v\d+\.\d+\.\d+", tag) and tag != "v0.0.1"]
    return max(released, key=lambda tag: tuple(int(part) for part in tag[1:].split(".")), default="")


def build_candidate(target: Path) -> None:
    """The committed launcher as a release ZIP with a version newer than every release."""
    source = target.with_name("launcher-source.zip")
    _git.output(PROJECT_ROOT, "archive", "--format=zip", "-o", str(source), "HEAD", LAUNCHER, readable_paths=False)
    with zipfile.ZipFile(source) as old, zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as new:
        for name in old.namelist():
            data = old.read(name)
            if name == LAUNCHER + "/pyapp_settings.py":
                data = VERSION_LINE.sub(f'LAUNCHER_VERSION = "{NEW_VERSION}"'.encode(), data)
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
    command[6] = "0"  # the window to wait for; here that would be this test itself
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
        (app / "code" / "notes.txt").write_text("the user's own file\n", encoding="utf-8")
        check_update(app, root, marker)
    finally:
        if not arguments.keep:
            fresh.remove_clone(root)
    _ui.success("An app from the last release still works after the update.")
    return 0


# --- Private helpers ---


def _hashes(app: Path) -> Dict[str, str]:
    return {name: hashlib.sha256((app / name).read_bytes()).hexdigest() for name in USER_FILES}


def _tail(log: Path) -> str:
    return log.read_text(encoding="utf-8", errors="replace")[-3000:] if log.is_file() else ""


if __name__ == "__main__":
    raise SystemExit(_ui.run(main))
