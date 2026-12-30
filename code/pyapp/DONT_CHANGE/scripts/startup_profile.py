"""Opt-in timing of one ordinary terminal launch across the launcher and watchdog."""

from __future__ import annotations

import os
import subprocess
import tempfile
import time
from pathlib import Path
from typing import List, Tuple

from pyapp.DONT_CHANGE import pyapp_settings as paths

PROFILE = "PYAPP_STARTUP_PROFILE"
STAGES = (
    ("python", "Bootstrap and launcher Python"),
    ("environment", "Launcher setup and housekeeping"),
    ("prepared", "App environment"),
    ("watchdog", "Watchdog startup"),
    ("spawn", "Watchdog preparation"),
    ("ready", "App Python and wrapper ready"),
    ("window", "First app window observed"),
)


def lookup_ms(begin: str, end: str) -> int:
    """Elapsed cmd.exe TIME in milliseconds, including midnight rollover."""

    def ticks(value: str) -> int:
        hours, minutes, seconds, hundredths = map(int, value.replace(",", ":").replace(".", ":").split(":"))
        return ((hours * 60 + minutes) * 60 + seconds) * 100 + hundredths

    return (ticks(end) - ticks(begin)) % 8640000 * 10


def mark(stage: str) -> None:
    """Write one timestamp for this launch only. A closed profiler must never disturb the app."""
    token = os.environ.get(PROFILE, "")
    if not token.startswith("profile-") or not token.replace("-", "").replace("_", "").isalnum():
        return
    try:
        folder = Path(paths.DONT_CHANGE_DIR) / "tmp" / token
        (folder / stage).write_text(str(time.monotonic_ns()), encoding="ascii")
        if stage == "python":
            elapsed = lookup_ms(os.environ.get("PYAPP_LOOKUP_BEGIN", ""), os.environ.get("PYAPP_LOOKUP_END", ""))
            source = "resolved again" if os.environ.get("PYAPP_LOOKUP_RESOLVED") else "cached"
            (folder / "lookup").write_text(
                f"uv and Python lookup within bootstrap: ~{elapsed} ms ({source}).", encoding="ascii"
            )
    except (OSError, ValueError):
        pass


def timings(folder: Path, start: int) -> List[Tuple[str, str]]:
    """Report consecutive and cumulative durations for observed milestones."""
    events = []
    for key, label in STAGES:
        try:
            events.append((int((folder / key).read_text(encoding="ascii")), label))
        except (OSError, ValueError):
            continue
    rows = []
    previous = start
    for stamp, label in sorted(events):
        rows.append((label, f"{(stamp - previous) / 1e6:8.1f} ms    {(stamp - start) / 1e6:8.1f} ms total"))
        previous = stamp
    return rows


def cmd_startup_profile(_arguments: List[str]) -> None:
    """Launch the app once in terminal mode and measure startup."""
    from pyapp.DONT_CHANGE.scripts.console_tools import finish_tool, print_fields, print_heading, print_info
    from pyapp.DONT_CHANGE.scripts.desktop.shortcuts import project_app_id
    from pyapp.DONT_CHANGE.scripts.errors import SetupError
    from pyapp.DONT_CHANGE.scripts.settings.config import settings
    from pyapp.DONT_CHANGE.scripts.standalone.processes import batch_command

    root = Path(paths.DONT_CHANGE_DIR)
    (root / "tmp").mkdir(exist_ok=True)
    command = batch_command(str(root / "B/W.bat"), [project_app_id(settings().program_name)])
    with tempfile.TemporaryDirectory(prefix="profile-", dir=root / "tmp") as directory:
        folder = Path(directory)
        env = {**os.environ, PROFILE: folder.name, "PYAPP_ENTRYPOINT_NO_PAUSE": "1"}
        print_heading("Startup profile")
        print_info("Starting the app. Waiting up to 10 seconds after startup for the first app window.")
        start = time.monotonic_ns()
        code = subprocess.run(command, env=env, check=False).returncode  # noqa: S603
        deadline = time.monotonic() + 10
        while not code and (folder / "ready").exists() and time.monotonic() < deadline:
            if (folder / "window").exists() or (folder / "exit").exists():
                break
            time.sleep(0.05)
        print_fields(timings(folder, start))
        if (folder / "lookup").exists():
            print_info((folder / "lookup").read_text(encoding="ascii"))
        if (folder / "cached").exists():
            print_info("App environment reused the cached check.")
        elif (folder / "missing").exists():
            print_info("Full environment check: no previous successful check was recorded.")
        elif (folder / "changed").exists():
            print_info("Full environment check: interpreter, package files or environment settings changed.")
        if code:
            raise SetupError(f"Launch failed with exit code {code}. Timings are partial.")
        if not (folder / "ready").exists():
            finish_tool("CHECK OUTPUT")
            print_info("No new wrapper reported ready. The launch may have been cancelled or forwarded.")
        elif not (folder / "window").exists():
            print_info("No app window observed before exit or the observation timeout.")
