"""Measure in the disposable Windows guest how fast this launcher and the last release start an app."""

from __future__ import annotations

import json
import os
import time
import zipfile
from pathlib import Path
from typing import Dict, List

import test_fresh_clone as fresh

STARTS = 10  # of each version; test_clean_windows.compare_startup needs about this many
SHORTCUT = "PyApp-Template (No-Terminal).lnk"
# The time at which the window is on the screen, then it closes itself.
APP = """import time
import tkinter
from pathlib import Path

root = tkinter.Tk()
root.update()
ticket = Path(__file__).with_name("shown.tmp")
ticket.write_text(repr(time.time()), encoding="ascii")
ticket.replace(ticket.with_suffix(".txt"))
root.destroy()
"""


def measure(work: Path, package: Path, output: Path) -> None:
    """Start an app of each version in turn and save the seconds as startup.json.

    Parameters
    ----------
    work
        The guest's folder for new projects.
    package
        The launcher ZIP under test. Beside it can be previous.zip, the launcher of the last release.
    output
        The evidence folder.
    """
    packages = {"current": package, "previous": package.with_name("previous.zip")}
    projects = {
        name: _new_project(work / f"Startup {name}", archive, output / f"startup-{name}.log")
        for name, archive in packages.items()
        if archive.is_file()
    }
    seconds: Dict[str, List[float]] = {name: [] for name in projects}
    for start in range(STARTS + 1):
        # The other one first each time: whatever slows the PC down then hits both alike.
        for name in sorted(projects, reverse=start % 2 == 1):
            duration = _start(projects[name])
            if start:  # the first start of each fills Windows' caches
                seconds[name].append(duration)
    (output / "startup.json").write_text(json.dumps(seconds), encoding="utf-8")
    print("PASS Startup measured", seconds)


# --- Private helpers ---


def _new_project(project: Path, archive: Path, log: Path) -> Path:
    """An app as a new user makes it, with its environment."""
    with zipfile.ZipFile(archive) as bundle:
        bundle.extractall(project)
    env = fresh.clean_environment()
    create = fresh.batch_command(project / "DONT_CHANGE/Create missing project files.cmd")
    if not fresh.run_quietly(create, env, project, log, 300):
        raise RuntimeError(f"The project files were not created. See {log.name}.")
    fresh.prepare_clone(project, project.with_suffix(".marker"))
    (project / "code/main.py").write_text(APP, encoding="utf-8")
    if not fresh.run_quietly(fresh.batch_command(project / fresh.SETUP_FILE), env, project, log, 900):
        raise RuntimeError(f"Setup failed. See {log.name}.")
    return project


def _start(project: Path) -> float:
    """Seconds from the shortcut to the window."""
    shown = project / "code/shown.txt"
    shown.unlink(missing_ok=True)
    started = time.time()
    os.startfile(project / SHORTCUT)  # noqa: S606 - made in this guest by the tested Setup
    if not fresh.wait_until(shown.is_file, 90):
        raise RuntimeError(f"The app of {project.name} did not open its window.")
    if not fresh.wait_until(lambda: fresh.no_instance_left(project), 60):
        raise RuntimeError(f"The app of {project.name} did not end.")
    time.sleep(1)  # its last processes end
    return float(shown.read_text(encoding="ascii")) - started
