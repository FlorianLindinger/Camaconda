"""Give a compiled app its own right-click menu in the taskbar ("jump_list" in compilation/modifiable_presets.json).

The launcher writes the menu of the shortcuts in Setup. A compiled app has no Setup, so it writes its
menu when it starts (scripts/standalone/app_jump_list.py, added by build_parts.py).
"""

from __future__ import annotations

import re
from types import ModuleType, SimpleNamespace
from typing import Dict, List, Union

from pyapp.DONT_CHANGE.scripts.standalone.app_jump_list import Entry
from pyapp.DONT_CHANGE.scripts.standalone.app_logs import CRASH_LOGS, LOGS

LICENSES = "licenses.txt"  # the program's copy of the license texts, in its data folder
# In the address of a new issue: filled in when the program runs, which knows its Windows and Python.
SYSTEM = "PYAPP_SYSTEM_LINE"
DATA_FOLDER = "<data folder>"  # in an address: only the running program knows where Documents is


def menu_entries(
    s: Union[ModuleType, SimpleNamespace], licenses: bool = False, logs: bool = False, crash_logs: bool = False
) -> List[Entry]:
    """The entries of taskbar_jump_list that work without the launcher, in settings order.

    GitHub addresses need an explicit github_repository: a repository only found through the git
    remote may be private, and the build is given to others. ``licenses``, ``logs`` and ``crash_logs``
    say what the program writes into its data folder; the app's GitHub page and
    the license texts come last.
    """
    from pyapp.DONT_CHANGE.scripts.config import help_target, is_jump_list_separator
    from pyapp.DONT_CHANGE.scripts.github.issues import VERSION_FIELD, github_page, new_issue_url, update_repository

    labels: Dict[str, str] = getattr(s, "jump_list_labels", None) or {}
    modes: Dict[str, str] = s.taskbar_jump_list
    named = bool((s.github_repository or "").strip())
    repository = update_repository(s) if named else ""
    help_address = help_target(s)
    system = {VERSION_FIELD: SYSTEM}
    found: Dict[str, Entry] = {
        "logs": ("Logs", "folder", f"{DATA_FOLDER}\\{LOGS}" if logs else "", "logs"),
        "crash_logs": ("Crash Logs", "folder", f"{DATA_FOLDER}\\{CRASH_LOGS}" if crash_logs else "", "crash_logs"),
        "project_folder": ("Open program folder", "folder", "", "project_folder"),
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
            "url",
            f"https://github.com/{repository}/releases/latest" if repository else "",
            "check_for_updates",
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
                entries.append((labels.get(name) or title, kind, address, icon))
    while entries and entries[-1][1] == "separator":
        entries.pop()
    if entries and licenses:
        entries.append(("", "separator", "", ""))
        address = github_page(s) if named else ""
        if address:
            entries.append((labels.get("github_page") or "GitHub page", "url", address, "open_code"))
        version = (getattr(s, "app_version", None) or "").strip()
        title = f"Version {version} and licenses" if version else "Licenses"
        entries.append((labels.get("licenses") or title, "folder", f"{DATA_FOLDER}\\{LICENSES}", ""))
    return entries
