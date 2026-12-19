"""check_for_app_updates: tell the people using the app about a newer release of it; never updates anything.

Runs in the app's own process, on a background thread started by script_wrapper.py, so the app
starts without waiting for GitHub:

1. DONT_CHANGE/tmp/app_update_check.json remembers the last check, its answer and the version
   already announced. A changed github_repository starts over.
2. Less than a day since the last check: the remembered answer is used, nothing is downloaded.
3. Otherwise one small request to GitHub's "latest release" address (update_check.fetch_latest).
   Offline, a proxy or any other problem: nothing is shown, the next day tries again.
4. A release newer than app_version that was not announced yet: one Windows notification under the
   app's name; a click opens the release page. Each version is announced once.
"""

from __future__ import annotations

import json
import os
import threading
import time
from contextlib import nullcontext
from pathlib import Path
from typing import Any, Callable, Dict, Optional

from pyapp.DONT_CHANGE import pyapp_settings as paths
from pyapp.DONT_CHANGE.scripts.github.update_check import CHECK_INTERVAL_SECONDS, fetch_latest, version_key
from pyapp.DONT_CHANGE.scripts.standalone.file_tools import FileLock, atomic_json

_announcement_lock = threading.Lock()
STATE_PATH = Path(paths.TEMPORARY_DIR) / "app_update_check.json"


def read_state() -> Dict[str, Any]:
    try:
        state = json.loads(STATE_PATH.read_text(encoding="utf-8"))
        return state if isinstance(state, dict) else {}
    except (OSError, ValueError):
        return {}


def write_state(state: Dict[str, Any]) -> None:
    try:
        atomic_json(STATE_PATH, state)
    except OSError:
        from pyapp.DONT_CHANGE.scripts.diagnostics import note_ignored

        note_ignored("write the app update check state")


def release_to_announce(
    repository: str,
    current_version: str,
    now: Optional[float] = None,
    fetch: Optional[Callable[[str], Optional[Dict[str, str]]]] = None,
) -> Optional[Dict[str, str]]:
    """The newer, not yet announced release of ``repository``, or None. Asks GitHub at most once a day."""
    current = version_key(current_version)
    if not repository or not current:
        return None
    state: Dict[str, Any] = read_state()
    if state.get("repository") != repository:
        state = {"repository": repository}
    now = time.time() if now is None else now
    latest = state.get("latest")
    checked = state.get("checked")
    if not isinstance(checked, (int, float)) or not 0 <= now - checked < CHECK_INTERVAL_SECONDS:
        latest = (fetch or fetch_latest)(repository)
        # Stored even after a failed request: an offline PC does not wait for the timeout on every start.
        state.update(checked=now, latest=latest)
        write_state(state)
    if not isinstance(latest, dict) or version_key(latest.get("version", "")) <= current:
        return None
    if state.get("announced") == latest["version"]:
        return None
    return latest


def mark_announced(version: str) -> None:
    state = read_state()
    state["announced"] = version
    write_state(state)


def announce(repository: str, current_version: str, program_name: str) -> None:
    """Show a notification for a newer release, if there is one. Never raises."""
    try:
        # Windows releases the file lock if the app dies before notification completes.
        with _announcement_lock, (
            FileLock(STATE_PATH.with_suffix(".lock"), timeout=15) if os.name == "nt" else nullcontext()
        ):
            release = release_to_announce(repository, current_version)
            if release is None:
                return
            from pyapp.DONT_CHANGE import app_api

            title = f"{program_name} {release['version']} is available"
            message = f"You have version {current_version.lstrip('v')}. Click to open the release page."
            print(f"{title}: {release['url']}")
            if app_api.notify(title, message, open_path=release["url"]):
                mark_announced(release["version"])
    except Exception:
        from pyapp.DONT_CHANGE.scripts.diagnostics import note_ignored

        note_ignored("app update check")


def announce_in_background(repository: str, current_version: str, program_name: str) -> None:
    """Start announce() on a daemon thread: the app neither waits for it nor is kept alive by it."""
    threading.Thread(
        target=announce, args=(repository, current_version, program_name), name="PyApp update check", daemon=True
    ).start()
