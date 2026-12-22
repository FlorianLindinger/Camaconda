"""Tells the people using a program without a launcher, e.g. a compiled one, about a newer GitHub release.

start(name, version, repository, state_file) returns at once and never raises. A background thread asks
GitHub at most once a day and shows each newer version once, in a message that offers to open its
release page, or to install it with an ``install`` function. Offline or with any other problem it shows nothing.

Standalone: copy this file anywhere, with text_dialog.py for ``install``. Standard library only (ctypes); the
message is Windows only.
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
from typing import Any, Callable, Dict, NamedTuple, Optional, Sequence, Tuple

DELAY_SECONDS = 10.0  # the program's window comes first
CHECK_INTERVAL_SECONDS = 24 * 3600
TIMEOUT_SECONDS = 4
# version_key: "v1.2.3", then an optional pre-release such as "rc1", "-beta.2" or "a"; the rest is ignored.
_VERSION = re.compile(
    r"v?(\d+(?:\.\d+)*)(?:[-._]?(alpha|beta|preview|pre|rc|a|b|c)(?![a-z])[-._]?(\d*))?", re.IGNORECASE
)
_REPOSITORY = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")
_PRE_RELEASE_RANK = {"a": -4, "alpha": -4, "b": -3, "beta": -3, "c": -2, "rc": -2, "pre": -2, "preview": -2}


class Release(NamedTuple):
    """The newest published release."""

    tag: str
    page: str
    file: str = ""  # address of the .exe to install; "" when it is not clear which one, or it has no checksum
    sha256: str = ""


def start(
    name: str,
    version: str,
    repository: str,
    state_file: str,
    delay: float = DELAY_SECONDS,
    *,
    preset: str = "",
    install: Optional[Callable[[Release], object]] = None,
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
    preset
        The build preset of this program, to find its file in a release with several.
    install
        Called on the thread when the person wants to install the release. Default: only the page is offered.
    """
    if (
        os.name != "nt"
        or not _REPOSITORY.fullmatch(repository)
        or not version_key(version)
        or "--multiprocessing-fork" in sys.argv
    ):
        return None
    thread = threading.Thread(
        target=_check,
        args=(name, version, repository, Path(state_file), delay, preset, install),
        name="update hint",
        daemon=True,
    )
    thread.start()
    return thread


def newest_release(repository: str, preset: str = "") -> Release:
    """Ask GitHub for the newest release of "owner/name" and its .exe for ``preset``; raises without an answer."""
    import urllib.request

    if not _REPOSITORY.fullmatch(repository):
        raise ValueError(f'"{repository}" is not a GitHub repository such as "owner/name".')
    request = urllib.request.Request(
        f"https://api.github.com/repos/{repository}/releases/latest",
        headers={"Accept": "application/vnd.github+json", "User-Agent": "PyApp-Template-update-check"},
    )
    with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:  # noqa: S310
        data = json.loads(response.read().decode("utf-8"))
    address, digest = program_file(data.get("assets") or [], preset)
    if not address.startswith(f"https://github.com/{repository}/releases/download/"):
        address = digest = ""
    return Release(str(data["tag_name"]), f"https://github.com/{repository}/releases/latest", address, digest)


def program_file(assets: Sequence[Dict[str, Any]], preset: str = "") -> Tuple[str, str]:
    """(address, sha256) of the .exe among a release's files; ("", "") when none or several fit.

    The compile workflow names the files of several presets "...-windows-<number>-<preset>.exe". Installers
    do not count: they are no replacement for the program's own file.
    """
    programs = [
        each
        for each in assets
        if str(each.get("name")).lower().endswith(".exe") and not re.search(r"(?i)setup|install", str(each["name"]))
    ]
    if len(programs) > 1:
        label = re.sub(r"[^a-zA-Z0-9._-]", "-", preset).rstrip(".")
        own = re.compile(rf"(?i)-windows-\d+-{re.escape(label)}\.exe$")
        programs = [each for each in programs if label and own.search(str(each["name"]))]
    if len(programs) != 1:
        return "", ""
    kind, _, digest = str(programs[0].get("digest") or "").partition(":")
    if kind != "sha256" or not re.fullmatch(r"[0-9a-f]{64}", digest):
        return "", ""
    return str(programs[0].get("browser_download_url") or ""), digest


def offer(name: str, version: str, release: Release, install: Optional[Callable[[], object]] = None) -> None:
    """Tell about the newer release; install it or open its page, as the person chooses."""
    newest = release.tag.lstrip("v")
    text = f"{name} {newest} is available. You have version {version}."
    if install is None or not release.file:
        if _ask(name, f"{text}\n\nOpen the download page?"):
            webbrowser.open(release.page)
        return
    from .text_dialog import show

    text += f"\n\nIt is downloaded in the background. You are asked again before {name} closes."
    answer = show(name, text, ["&Install", "Open the download page", "Not now"], default=0)
    if answer == 0:
        install()
    elif answer == 1:
        webbrowser.open(release.page)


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


def _check(
    name: str,
    version: str,
    repository: str,
    state_file: Path,
    delay: float,
    preset: str = "",
    install: Optional[Callable[[Release], object]] = None,
) -> None:
    time.sleep(delay)
    try:
        state = _read(state_file)
        now = time.time()
        if 0 <= now - float(state.get("checked") or 0) < CHECK_INTERVAL_SECONDS:
            return
        state["checked"] = now
        # Stored before asking: an offline PC does not try again at every start.
        _write(state_file, state)
        release = newest_release(repository, preset)
        if version_key(release.tag) <= version_key(version) or state.get("shown") == release.tag:
            return
        state["shown"] = release.tag
        _write(state_file, state)
        if install is None:
            offer(name, version, release)
        else:
            offer(name, version, release, lambda run=install: run(release))
    except Exception:  # noqa: S110 - only a hint; the next day tries again
        pass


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
