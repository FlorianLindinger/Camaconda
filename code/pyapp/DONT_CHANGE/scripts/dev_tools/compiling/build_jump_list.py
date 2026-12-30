"""Give a compiled app its own right-click menu in the taskbar ("jump_list" in compilation/modifiable_presets.json).

The launcher writes the menu of the shortcuts in Setup. A compiled app has no Setup, so it writes its
menu when it starts (scripts/standalone/app_jump_list.py, added by build_parts.py).
"""

from __future__ import annotations

import re
from types import ModuleType, SimpleNamespace
from typing import Dict, List, Union

from pyapp.DONT_CHANGE.scripts.compiled.lifecycle import RESTART_ARGUMENT
from pyapp.DONT_CHANGE.scripts.compiled.update import ARGUMENT as UPDATE_ARGUMENT
from pyapp.DONT_CHANGE.scripts.standalone.app_jump_list import Entry
from pyapp.DONT_CHANGE.scripts.standalone.app_logs import CRASH_LOGS, LOGS

LICENSES = "licenses.txt"
LICENSES_TARGET = "<licenses file>"  # resolved when the build registers its taskbar menu
# In the address of a new issue: filled in when the program runs, which knows its Windows and Python.
SETTINGS_TARGET = "<settings file>"
SYSTEM = "PYAPP_SYSTEM_LINE"
TRAY, ON_TOP, STOP = "<tray>", "<on top>", "<stop>"  # files that the running program watches
DATA_FOLDER = "<data folder>"  # in an address: only the running program knows where Documents is


def menu_entries(
    s: Union[ModuleType, SimpleNamespace],
    licenses: bool = False,
    logs: bool = False,
    crash_logs: bool = False,
    browser: bool = False,
) -> List[Entry]:
    """The entries of taskbar_jump_list that work without the launcher, in settings order.

    GitHub addresses need an explicit github_repository: a repository only found through the git
    remote may be private, and the build is given to others. ``licenses``, ``logs`` and ``crash_logs``
    say which files the program makes available. A ``browser`` terminal has no window to hide or
    keep on top. The app's GitHub page and the license texts come last.
    """
    from pyapp.DONT_CHANGE.scripts.github.issues import VERSION_FIELD, github_page, new_issue_url, update_repository
    from pyapp.DONT_CHANGE.scripts.settings.config import help_target, is_jump_list_separator, title_with_version

    labels: Dict[str, str] = getattr(s, "jump_list_labels", None) or {}
    modes: Dict[str, str] = s.taskbar_jump_list
    named = bool((s.github_repository or "").strip())
    repository = update_repository(s) if named else ""
    help_address = help_target(s)
    system = {VERSION_FIELD: SYSTEM}
    version = (getattr(s, "app_version", None) or "").strip()
    found: Dict[str, Entry] = {
        "logs": ("Logs", "folder", f"{DATA_FOLDER}\\{LOGS}" if logs else "", "logs"),
        "crash_logs": ("Crash Logs", "folder", f"{DATA_FOLDER}\\{CRASH_LOGS}" if crash_logs else "", "crash_logs"),
        "minimize_to_tray": ("Minimize to tray", "signal", "" if browser else TRAY, "minimize_to_tray"),
        "always_on_top": ("Always on top (on/off)", "signal", "" if browser else ON_TOP, "always_on_top"),
        "stop": ("Stop", "signal", STOP, "stop"),
        "restart": ("Restart", "start", RESTART_ARGUMENT, "restart"),
        "settings": (
            "Open Settings",
            "editor",
            SETTINGS_TARGET if getattr(s, "user_settings_path", "") else "",
            "settings",
        ),
        "project_folder": ("Open app folder", "folder", "", "project_folder"),
        # Only a web address: the project's files are not part of the build.
        "help": ("Help", "url", help_address if re.match(r"https?://", help_address) else "", "help"),
        "report_problem": (
            "Report a problem",
            "url",
            new_issue_url(s, "bug", fields=system) if named else "",
            "report_problem",
        ),
        "request_feature": (
            "Request a feature",
            "url",
            new_issue_url(s, "feature", fields=system) if named else "",
            "request_feature",
        ),
        "check_for_updates": (
            "Check for updates",
            # The program needs its version to compare and install one (compiled/update.py).
            "start" if repository and version else "url",
            ""
            if not repository
            else UPDATE_ARGUMENT
            if version
            else f"https://github.com/{repository}/releases/latest",
            "check_for_updates",
        ),
        # Only the newest release can be installed; the page has the downloads of every version.
        "change_version": (
            "Change version",
            "url",
            f"https://github.com/{repository}/releases" if repository else "",
            "change_version",
        ),
    }
    entries: List[Entry] = []
    for name, mode in modes.items():
        if mode == "off":
            continue
        if is_jump_list_separator(name):
            if entries and entries[-1][1] != "separator":
                entries.append(("", "separator", "", ""))
        elif name in found:
            title, kind, address, icon = found[name]
            if name == "project_folder" or address:
                title = labels.get(name) or title
                if name in ("check_for_updates", "change_version"):
                    title = title_with_version(title, s)
                entries.append((title, kind, address, icon))
    while entries and entries[-1][1] == "separator":
        entries.pop()
    if entries and licenses:
        entries.append(("", "separator", "", ""))
        address = github_page(s) if named else ""
        if address:
            entries.append((labels.get("github_page") or "GitHub page", "url", address, "open_code"))
        title = f"Version {version} and licenses" if version else "Licenses"
        entries.append((labels.get("licenses") or title, "folder", LICENSES_TARGET, ""))
    return entries
