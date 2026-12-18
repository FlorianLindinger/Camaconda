"""Give a compiled app its own right-click menu in the taskbar ("jump_list" in compilation/settings.json).

The launcher writes the menu of the shortcuts in Setup. A compiled app has no Setup, so the build
gets a small package that writes it when the app starts (scripts/standalone/app_jump_list.py).
"""

from __future__ import annotations

import os
import re
import shutil
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Dict, List, Union

from pyapp.DONT_CHANGE import pyapp_settings as paths
from pyapp.DONT_CHANGE.scripts.standalone.app_jump_list import Entry

PACKAGE = "pyapp_jump_list"
START_CODE = f"""try:
    import {PACKAGE}
    {PACKAGE}.start()
except Exception:
    pass
"""
NUITKA_PLUGIN = f"""from nuitka.plugins.PluginBase import NuitkaPluginBase


class PyAppJumpList(NuitkaPluginBase):
    plugin_name = "pyapp-jump-list"
    plugin_desc = "Writes the taskbar menu when the program starts."

    @staticmethod
    def createPreModuleLoadCode(module):
        if module.getFullName() == "__main__":
            return {START_CODE!r}, "Write the taskbar menu in the background."
"""


def menu_entries(s: Union[ModuleType, SimpleNamespace]) -> List[Entry]:
    """The entries of taskbar_jump_list that work without the launcher, in settings order.

    GitHub addresses need an explicit github_repository: a repository only found through the git
    remote may be private, and the build is given to others.
    """
    from pyapp.DONT_CHANGE.scripts.config import help_target, is_jump_list_separator
    from pyapp.DONT_CHANGE.scripts.github.issues import new_issue_url, update_repository

    labels: Dict[str, str] = getattr(s, "jump_list_labels", None) or {}
    modes: Dict[str, str] = s.taskbar_jump_list
    named = bool((s.github_repository or "").strip())
    repository = update_repository(s) if named else ""
    help_address = help_target(s)
    found: Dict[str, Entry] = {
        "project_folder": ("Open program folder", "folder", "", "project_folder"),
        # Only a web address: the project's files are not part of the build.
        "help": ("Help", "url", help_address if re.match(r"https?://", help_address) else "", "help"),
        "report_problem": ("Report a problem", "url", new_issue_url(s, "bug") if named else "", "report_problem"),
        "request_feature": (
            "Request a feature",
            "url",
            new_issue_url(s, "feature") if named else "",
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
            if kind == "folder" or address:
                entries.append((labels.get(name) or title, kind, address, icon))
    while entries and entries[-1][1] == "separator":
        entries.pop()
    return entries


def add_to_build(entries: List[Entry], folder: Path, backend: str, mode: str, env: Dict[str, str]) -> List[str]:
    """Write the package into ``folder``, put it on the compiler's import path; returns the compiler options.

    Parameters
    ----------
    entries
        The menu, from menu_entries.
    folder
        An existing folder that stays until the compiler finished.
    backend
        "nuitka" or "pyinstaller".
    mode
        "standalone" or "onefile". A single file unpacks into a temporary folder, so its menu has
        the program's icon instead of separate ones.
    env
        The compiler's environment; changed here.
    """
    package = folder / PACKAGE
    package.mkdir()
    for name in ("app_jump_list.py", "jump_list.py", "com_tools.py"):
        shutil.copyfile(Path(paths.SCRIPTS_DIR) / "standalone" / name, package / name)
    (package / "__init__.py").write_text(
        "from pathlib import Path\n\nfrom .app_jump_list import start as _start\n\n\n"
        f"def start():\n    _start({entries!r}, str(Path(__file__).parent))\n",
        encoding="utf-8",
    )
    env["PYTHONPATH"] = str(folder) + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    icons: List[Path] = []
    if mode == "standalone":
        from pyapp.DONT_CHANGE.scripts.desktop.shortcuts import jump_list_icon

        for name in (icon for _, _, _, icon in entries if icon):
            picture = jump_list_icon(name, "")  # the app's own one when there is one
            if picture:
                icons.append(folder / f"{name}.ico")
                shutil.copyfile(picture, icons[-1])
    if backend == "pyinstaller":
        hook = folder / "start_jump_list.py"
        hook.write_text(START_CODE, encoding="utf-8")
        return [
            f"--runtime-hook={hook}",
            f"--hidden-import={PACKAGE}",
            *(f"--add-data={icon}{os.pathsep}{PACKAGE}" for icon in icons),
        ]
    plugin = folder / "nuitka_plugin.py"
    plugin.write_text(NUITKA_PLUGIN, encoding="utf-8")
    return [
        f"--user-plugin={plugin}",
        f"--include-package={PACKAGE}",
        *(f"--include-data-files={icon}={PACKAGE}/{icon.name}" for icon in icons),
    ]
