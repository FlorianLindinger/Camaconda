"""Tells the people using a program without a launcher, e.g. a compiled one, about a newer GitHub release.

start(name, version, repository, state_file) returns at once and never raises. A background thread asks
GitHub at most once a day and shows each newer version once, in a message that offers to open its
release page. Offline or with any other problem it shows nothing.

Standalone: copy this file anywhere. Standard library only (ctypes); the message is Windows only.
"""

from __future__ import annotations

import json
import os
import re
import sys
import threading
import time
import webbrowser
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

DELAY_SECONDS = 10.0  # the program's window comes first
CHECK_INTERVAL_SECONDS = 24 * 3600
TIMEOUT_SECONDS = 4
# version_key: "v1.2.3", then an optional pre-release such as "rc1", "-beta.2" or "a"; the rest is ignored.
_VERSION = re.compile(
    r"v?(\d+(?:\.\d+)*)(?:[-._]?(alpha|beta|preview|pre|rc|a|b|c)(?![a-z])[-._]?(\d*))?", re.IGNORECASE
)
_PRE_RELEASE_RANK = {"a": -4, "alpha": -4, "b": -3, "beta": -3, "c": -2, "rc": -2, "pre": -2, "preview": -2}


def start(
    name: str, version: str, repository: str, state_file: str, delay: float = DELAY_SECONDS
) -> Optional[threading.Thread]:
    """Look for a newer release in the background; returns the thread, None where nothing can be checked.

    Parameters
    ----------
    name
        The program's name in the message.
    version
        The running version, e.g. "1.2.0".
    repository
        The public GitHub repository, "owner/name".
    state_file
        A JSON file that remembers the last check and the version already shown.
    delay
        Seconds to wait first.
    """
    valid = re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repository)
    if os.name != "nt" or not valid or not version_key(version) or "--multiprocessing-fork" in sys.argv:
        return None
    thread = threading.Thread(
        target=_check, args=(name, version, repository, Path(state_file), delay), name="update hint", daemon=True
    )
    thread.start()
    return thread


def version_key(text: str) -> Tuple[int, ...]:
    """A sortable key for "v1.2.3", "1.2" or "2.0rc1"; () when it is not a version number.

    The first item is the major version. Trailing zeros do not count ("1.0.0" equals "1.0"), and
    a pre-release (a, b, rc, also alpha, beta, c, pre, preview) sorts before its final release.
    Any other suffix ("1.2.3-hotfix", "+build") is ignored.
    """
    match = _VERSION.match((text or "").strip())
    if not match:
        return ()
    release = [int(part) for part in match.group(1).split(".")]
    while len(release) > 1 and release[-1] == 0:
        release.pop()
    # Release parts are >= 0, so the negative marker sorts a release before any longer one
    # ("2.0" < "2.0.1"), and a pre-release marker (-4 to -2) before the final release (-1).
    kind = (match.group(2) or "").lower()
    if not kind:
        return (*release, -1)
    return (*release, _PRE_RELEASE_RANK[kind], int(match.group(3) or 0))


# --- Private helpers ---


def _check(name: str, version: str, repository: str, state_file: Path, delay: float) -> None:
    time.sleep(delay)
    try:
        state = _read(state_file)
        now = time.time()
        if 0 <= now - float(state.get("checked") or 0) < CHECK_INTERVAL_SECONDS:
            return
        state["checked"] = now
        # Stored before asking: an offline PC does not try again at every start.
        _write(state_file, state)
        newest, address = _newest_release(repository)
        if version_key(newest) <= version_key(version) or state.get("shown") == newest:
            return
        state["shown"] = newest
        _write(state_file, state)
        if _ask(
            name, f"{name} {newest.lstrip('v')} is available. You have version {version}.\n\nOpen the download page?"
        ):
            webbrowser.open(address)
    except Exception:  # noqa: S110 - only a hint; the next day tries again
        pass


def _newest_release(repository: str) -> Tuple[str, str]:
    """The tag and the page of the newest published release."""
    import urllib.request

    request = urllib.request.Request(
        f"https://api.github.com/repos/{repository}/releases/latest",
        headers={"Accept": "application/vnd.github+json", "User-Agent": "PyApp-Template-update-check"},
    )
    with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:  # noqa: S310
        data = json.loads(response.read().decode("utf-8"))
    return str(data["tag_name"]), f"https://github.com/{repository}/releases/latest"


def _ask(title: str, text: str) -> bool:
    """A Yes/No message; True for Yes."""
    import ctypes

    yes_no, information, yes = 0x4, 0x40, 6
    return ctypes.WinDLL("user32").MessageBoxW(None, text, title, yes_no | information) == yes


def _read(path: Path) -> Dict[str, Any]:
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return state if isinstance(state, dict) else {}


def _write(path: Path, state: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state), encoding="utf-8")
