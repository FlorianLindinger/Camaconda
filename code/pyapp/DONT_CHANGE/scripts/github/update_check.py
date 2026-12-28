"""Tell the developer when a newer launcher (PyApp-Template release) exists; never updates anything.

Opt-in with check_for_launcher_updates in developer_settings.py, because it contacts GitHub. Runs
in Setup and when the developer menu opens, at most once a day:

1. DONT_CHANGE/tmp/update_check.json remembers the last check, its answer and the developer's
   choices ("skip this version", "don't check again"). The settings file is never written.
2. Less than a day since the last check: the remembered answer is used, nothing is downloaded.
3. Otherwise one small request to GitHub's "latest release" address, with a short timeout. No
   connection, a proxy or any other problem: nothing is shown, and the next day tries again.

Updating stays a deliberate step: the dev tool update-launcher, or replacing code/pyapp/DONT_CHANGE
by hand (see "Update PyApp-Template itself" in code/pyapp/MANUAL.md).
"""

from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from pyapp.DONT_CHANGE import pyapp_settings as paths
from pyapp.DONT_CHANGE.scripts.diagnostics import note_ignored
from pyapp.DONT_CHANGE.scripts.standalone.app_update_hint import version_key

STATE_PATH = Path(paths.TEMPORARY_DIR) / "update_check.json"
LATEST_RELEASE_URL = "https://api.github.com/repos/{repository}/releases/latest"
RELEASES_URL = "https://api.github.com/repos/{repository}/releases?per_page=100&page={page}"
_RELEASES_PER_PAGE, _RELEASE_PAGES = 100, 10  # GitHub shows no more than 1000 releases
CHECK_INTERVAL_SECONDS = 24 * 3600
TIMEOUT_SECONDS = 4


def read_state() -> Dict[str, Any]:
    try:
        state = json.loads(STATE_PATH.read_text(encoding="utf-8"))
        return state if isinstance(state, dict) else {}
    except (OSError, ValueError):
        return {}


def write_state(state: Dict[str, Any]) -> None:
    try:
        STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
        STATE_PATH.write_text(json.dumps(state, indent=2), encoding="utf-8")
    except OSError:
        note_ignored("write the update check state")


def fetch_latest(repository: str = paths.TEMPLATE_REPOSITORY) -> Optional[Dict[str, str]]:
    """The newest release of a GitHub repository ("owner/name") as {"version", "date", "url"}; None on any problem.

    Also behind pyapp_api.check_for_update(), for the app's own releases.
    """
    return fetch_release(repository)[0]


def fetch_release(repository: str) -> Tuple[Optional[Dict[str, str]], str]:
    """Like fetch_latest, plus why there is no release: (release, "") or (None, a sentence for people).

    The release also has "notes": the text written on GitHub when it was published ("" for none), "zip": the
    address of its archive, and "sha256": the checksum GitHub reports for that file ("" when it has none).
    """
    import urllib.request

    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repository):
        # Not "owner/name": the address must stay a GitHub API URL.
        return None, f'"{repository}" is not a GitHub repository such as "owner/name".'
    # A fixed https address; only the validated repository part varies.
    request = urllib.request.Request(  # noqa: S310
        LATEST_RELEASE_URL.format(repository=repository),
        headers={"Accept": "application/vnd.github+json", "User-Agent": "PyApp-Template-update-check"},
    )
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:  # noqa: S310
            data = json.loads(response.read().decode("utf-8"))
    except Exception as error:
        return None, _request_problem(error, repository)
    if not isinstance(data, dict):
        return None, "GitHub's answer could not be read. Try again later."
    version = str(data.get("tag_name") or "")
    if not version_key(version):
        return None, f'The newest release of {repository} is tagged "{version}", which is not a version such as v1.2.0.'
    # The release's own .zip (release.py's DONT_CHANGE zip), else GitHub's archive of the tagged repository.
    assets = [item for item in data.get("assets") or [] if isinstance(item, dict)]
    archive: Dict[str, Any] = next((item for item in assets if str(item.get("name", "")).endswith(".zip")), {})
    digest = str(archive.get("digest") or "")
    return {
        "version": version.lstrip("v"),
        "date": str(data.get("published_at") or "")[:10],
        "url": str(data.get("html_url") or f"https://github.com/{repository}/releases"),
        "zip": str(archive.get("browser_download_url") or data.get("zipball_url") or ""),
        "sha256": digest[len("sha256:") :] if digest.startswith("sha256:") else "",
        "notes": str(data.get("body") or ""),
    }, ""


def fetch_releases(repository: str) -> Tuple[List[Dict[str, Any]], str]:
    """The published releases, newest version first, and why there are none: (releases, "") or ([], a sentence).

    Each has "version", "tag", "date", "url", "notes" and "prerelease". Tags that are no version are left out.
    """
    import urllib.request

    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repository):
        return [], f'"{repository}" is not a GitHub repository such as "owner/name".'
    found: List[Any] = []
    for page in range(1, _RELEASE_PAGES + 1):
        request = urllib.request.Request(  # noqa: S310 - a fixed https address, as in fetch_release
            RELEASES_URL.format(repository=repository, page=page),
            headers={"Accept": "application/vnd.github+json", "User-Agent": "PyApp-Template-update-check"},
        )
        try:
            with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:  # noqa: S310
                data = json.loads(response.read().decode("utf-8"))
        except Exception as error:
            return [], _request_problem(error, repository)
        if not isinstance(data, list):
            break
        found += data
        if len(data) < _RELEASES_PER_PAGE:
            break
    releases = [
        {
            "version": str(item["tag_name"]).lstrip("v"),
            "tag": str(item["tag_name"]),
            "date": str(item.get("published_at") or "")[:10],
            "url": str(item.get("html_url") or f"https://github.com/{repository}/releases"),
            "notes": str(item.get("body") or ""),
            "prerelease": bool(item.get("prerelease")),
        }
        for item in found
        if isinstance(item, dict) and not item.get("draft") and version_key(str(item.get("tag_name") or ""))
    ]
    if not releases:
        return [], f"{repository} has no published release with a version such as v1.2.0."
    return sorted(releases, key=lambda release: version_key(release["version"]), reverse=True), ""


def current_release_date() -> str:
    """The date of the installed launcher version from CHANGELOG.md ("## 1.2.3 - 2026-11-20"), else ""."""
    try:
        text = (Path(paths.DONT_CHANGE_DIR) / "CHANGELOG.md").read_text(encoding="utf-8")
    except OSError:
        return ""
    match = re.search(rf"(?m)^## {re.escape(paths.LAUNCHER_VERSION)} - (\d{{4}}-\d{{2}}-\d{{2}})", text)
    return match.group(1) if match else ""


def available_update(
    enabled: bool, now: Optional[float] = None, fetch: Callable[[], Optional[Dict[str, str]]] = fetch_latest
) -> Optional[Dict[str, str]]:
    """The newer release to tell about, or None. Downloads at most once per CHECK_INTERVAL_SECONDS."""
    if not enabled:
        return None
    state = read_state()
    if state.get("never"):
        return None
    now = time.time() if now is None else now
    latest = state.get("latest")
    checked = state.get("checked")
    if not isinstance(checked, (int, float)) or not 0 <= now - checked < CHECK_INTERVAL_SECONDS:
        latest = fetch()
        # Stored even after a failed request: an offline PC does not wait for the timeout on every start.
        state.update(checked=now, latest=latest)
        write_state(state)
    if not isinstance(latest, dict) or not version_key(latest.get("version", "")):
        return None
    if version_key(latest["version"]) <= version_key(paths.LAUNCHER_VERSION):
        return None
    if state.get("skip_version") == latest["version"]:
        return None
    return latest


def remember_choice(answer: str, version: str) -> Optional[str]:
    """Store "s" (skip this version) or "n" (don't check again); returns what was stored, if anything."""
    state = read_state()
    if answer == "s":
        state["skip_version"] = version
    elif answer == "n":
        state["never"] = True
    else:
        return None
    write_state(state)
    return "skip_version" if answer == "s" else "never"


def tell_about_update(enabled: bool, interactive: bool = True) -> None:
    """Show a newer launcher release, if any, and ask what to do about the reminder. Never raises."""
    try:
        update = available_update(enabled)
        if update is None:
            return
        from pyapp.DONT_CHANGE.scripts.console_tools import ANSI_DIM, ask, print_heading, print_info, styled

        print_heading("Launcher update available")
        installed = paths.LAUNCHER_VERSION + (f" ({current_release_date()})" if current_release_date() else "")
        newest = update["version"] + (f" ({update['date']})" if update.get("date") else "")
        print(f"  Installed  {installed}")
        print(f"  Newest     {newest}")
        print(f"  Changes    {styled(update['url'], ANSI_DIM)}")
        print_info(
            'To update, run the dev tool update-launcher (code/pyapp/MANUAL.md: "Update PyApp-Template itself").'
        )
        if not interactive:
            return
        try:
            answer = ask("Enter = remind me later, s = skip this version, n = don't check again:").strip().lower()
        except (EOFError, KeyboardInterrupt):
            return
        stored = remember_choice(answer, update["version"])
        if stored == "skip_version":
            print_info(f"Version {update['version']} will not be shown again.")
        elif stored == "never":
            print_info("No more update checks. Delete code/pyapp/DONT_CHANGE/tmp/update_check.json to undo.")
    except Exception:
        note_ignored("launcher update check")


# --- Private helpers ---


def _request_problem(error: BaseException, repository: str) -> str:
    """Why the request to GitHub failed, in words for the people using the app."""
    import socket
    import ssl
    import urllib.error

    if isinstance(error, urllib.error.HTTPError):
        if error.code == 404:
            return (
                f"{repository} has no published release on GitHub yet, or the repository does not exist or is private."
            )
        if error.code in (403, 429) and error.headers.get("X-RateLimit-Remaining") == "0":
            return (
                "GitHub allows 60 checks an hour from one internet connection, and they are used up. Try again later."
            )
        return f"GitHub answered with an error (HTTP {error.code} {error.reason}). Try again later."
    reason = error.reason if isinstance(error, urllib.error.URLError) else error
    if isinstance(reason, socket.gaierror):
        return "No internet connection: api.github.com could not be found."
    if isinstance(reason, (socket.timeout, TimeoutError)):
        return (
            f"GitHub did not answer within {TIMEOUT_SECONDS} seconds: the connection is slow or a firewall blocks it."
        )
    if isinstance(reason, ssl.SSLError):
        return (
            f"The secure connection to GitHub failed ({reason}). A company network, proxy or antivirus that "
            "inspects web traffic can cause this."
        )
    if isinstance(reason, ValueError):  # JSON: a proxy or Wi-Fi login page answered instead of GitHub
        return "The answer did not come from GitHub; a Wi-Fi login page or a proxy may be in the way."
    if isinstance(reason, OSError):
        return f"Could not connect to GitHub ({reason}). A firewall or proxy may block it."
    return f"Could not check GitHub ({type(error).__name__}: {error})."
