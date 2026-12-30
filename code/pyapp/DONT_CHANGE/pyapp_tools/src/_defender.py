"""Whether Windows Defender blocked a test program, so that this is not reported as a failure of the launcher."""

from __future__ import annotations

import os
import subprocess
import time
from pathlib import Path
from typing import List, Optional
from xml.etree import ElementTree as ET

BLOCKED = "blocked by Windows Defender"
EXPLANATION = (
    "Windows Defender blocked a test program. This is often a false alarm for unsigned programs, and it says nothing "
    "about the launcher. The blocked checks did not run to the end: run them again."
)
LOG = "Microsoft-Windows-Windows Defender/Operational"
# Windows' own errors for a file with a virus, ERROR_VIRUS_INFECTED and ERROR_VIRUS_DELETED.
VIRUS_ERRORS = (225, 226)
# Defender ends the program first and writes its event a moment later.
EVENT_SECONDS = 10


def describe(problem: str, folder: Path, error: Optional[BaseException] = None) -> str:
    """The result of a failed check: ``problem``, or that Defender blocked a program.

    Parameters
    ----------
    problem
        What to report if Defender did not block anything.
    folder
        The new folder of this test. Only alarms about files in it count.
    error
        The error that ended the check. Windows names a virus in some of them.
    """
    deadline = time.monotonic() + EVENT_SECONDS
    names = threats(folder)
    while not names and time.monotonic() < deadline:
        time.sleep(1)
        names = threats(folder)
    if names:
        return f"{BLOCKED}: {', '.join(names)} ({problem})"
    if getattr(error, "winerror", None) in VIRUS_ERRORS:
        return f"{BLOCKED}: {problem}"
    return problem


def threats(folder: Path) -> List[str]:
    """The names Defender gave to files in this folder; [] also if its log cannot be read."""
    tool = Path(os.environ["SYSTEMROOT"], "System32", "wevtutil.exe")
    query = "/q:*[System[(EventID=1116 or EventID=1117)]]"
    try:
        # A fixed Windows tool that only reads; newest first.
        done = subprocess.run(  # noqa: S603
            [str(tool), "qe", LOG, query, "/c:50", "/rd:true", "/f:xml", "/uni:true"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return []
    return threats_in(done.stdout.decode("utf-16", "replace"), folder.resolve()) if done.returncode == 0 else []


def threats_in(events: str, folder: Path) -> List[str]:
    """The names in the XML events that are about files in this folder."""
    try:
        root = ET.fromstring(f"<events>{events}</events>")  # noqa: S314 - Windows' own event log
    except ET.ParseError:
        return []
    inside = str(folder).lower().rstrip("\\") + "\\"
    found = []
    for event in root:
        data = {item.get("Name"): item.text or "" for item in event.iter() if item.get("Name")}
        name = data.get("Threat Name", "")
        if inside in data.get("Path", "").lower() and name not in found:
            found.append(name)
    return found
