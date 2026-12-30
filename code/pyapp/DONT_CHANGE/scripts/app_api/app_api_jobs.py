"""The longer jobs behind app_api.py: notifications, crash logs of caught errors and the places of saved files.

They get what they need to know about the run as arguments: app_api.py alone keeps its state.
``compiled`` is the package of a program made with compile-app, None in a run from the project folder.
``launch`` is what the wrapper told app_api.py about the run, empty without the launcher.
"""

from __future__ import annotations

import contextlib
import json
import os
import sys
import time
from dataclasses import replace
from pathlib import Path
from typing import Any, Callable, Dict, Optional, Tuple, Union

from pyapp.DONT_CHANGE.scripts.app_api import app_api_support as support
from pyapp.DONT_CHANGE.scripts.standalone.user_state import StatePaths


def notify(compiled: Any, title: str, message: str, open_path: Optional[str], via: str) -> bool:
    """Show the notification of app_api.notify(); False when Windows refused it."""
    try:
        name = support.program_name() if compiled is None else compiled.NAME
        if via == "tray":
            from pyapp.DONT_CHANGE import pyapp_settings as paths
            from pyapp.DONT_CHANGE.scripts.standalone.system_tray import show_balloon

            def open_it() -> None:
                if open_path:
                    os.startfile(open_path)  # noqa: S606 - the app's own file, opened as the user clicked it

            icon = paths.ICON_PATH if compiled is None else str(compiled.program_file())
            return show_balloon(name, title, message, icon, open_it if open_path else None)
        from pyapp.DONT_CHANGE.scripts.desktop import win_notifications

        if compiled is None:
            app_id = os.environ.get("APP_ID", "")
            problem = win_notifications.show(title, message, app_id, open_path=open_path, display_name=name)
        else:
            problem = win_notifications.show(
                title,
                message,
                compiled_notification_id(compiled),
                open_path=open_path,
                display_name=name,
                compiled=True,
            )
        if problem is not None:
            support.note_failure(f"notify: {problem}")
        return problem is None
    except Exception:
        support.note_failure("notify")
        return False


def compiled_notification_id(compiled: Any) -> str:
    """The identity under which Windows shows the notifications of a compiled program."""
    from uuid import NAMESPACE_URL, uuid5

    identity = compiled.INFO.get("user_state_id") or compiled.NAME.casefold()
    return f"PyApp.Compiled.{uuid5(NAMESPACE_URL, identity).hex}"


def save_handled_error(error: BaseException, note: str, launch: Dict[str, Any]) -> Optional[str]:
    """Write a crash log for an error that the app caught in a launcher run; its path, None if that failed."""
    try:
        from pyapp.DONT_CHANGE.scripts.runtime import _pyapp as protocol
        from pyapp.DONT_CHANGE.scripts.runtime import process_exit

        report_file = support.FORWARD_DIR.parent / f"handled-{os.urandom(6).hex()}.json"
        report_file.parent.mkdir(parents=True, exist_ok=True)
        try:
            protocol.save_report(
                error,
                str(launch.get("script") or sys.argv[0]),
                str(report_file),
                launch.get("app_root"),
                _context_lines(launch),
            )
            report = json.loads(report_file.read_text(encoding="utf-8"))
        finally:
            with contextlib.suppress(OSError):
                report_file.unlink()
        message = "Handled error (the app kept running)" + (f": {note}" if note else "")
        path = process_exit.write_crash_log(report, message, os.environ.get("LOG_PATH") or None)
        if path:
            print(f"Crash log written: {path}", file=sys.stderr)
        return path
    except Exception:
        support.note_failure("report_error")
        return None


def user_state_settings(
    compiled: Any, launch: Dict[str, Any], mode: Optional[str], *, need_id: bool = True
) -> Tuple[Optional[StatePaths], str]:
    """The profile locations and app version; no locations without user_state_id, unless ``need_id`` is off."""
    from pyapp.DONT_CHANGE.scripts.standalone.user_state import (
        PREFERRED_MODES,
        PROMPT_MODES,
        installed_directory,
        locations,
    )

    if compiled is not None:
        info = compiled.INFO
        app_id = info.get("user_state_id", "") or ("" if need_id else info.get("name", ""))
        if not app_id:
            return None, ""
        storage = (getattr(compiled, "DATA_MODE", "") or info["user_state_mode"]) if mode is None else mode
        folder = installed_directory(info.get("name", app_id), info.get("user_data_folder", ""))
        paths = locations(
            app_id, storage, Path(compiled.user_state_root()) / "generated", folder, app_name=info.get("name", app_id)
        )
        return replace(
            paths,
            prompt_selected=mode is None and info["user_state_mode"] in PROMPT_MODES and storage not in PROMPT_MODES,
            optional_alternate=mode is None and info["user_state_mode"] in PREFERRED_MODES,
        ), info["version"]

    from pyapp.DONT_CHANGE.pyapp_settings import GENERATED_DIR
    from pyapp.DONT_CHANGE.scripts.settings.config import app_version_text, settings

    s = settings()
    storage = (launch.get("data_mode") or s.user_state_mode) if mode is None else mode
    pinned = launch.get("data_folder")
    app_id = s.user_state_id or ("" if need_id else s.program_name)
    if not app_id:
        return None, app_version_text(s)
    folder = (
        Path(pinned)
        if pinned
        else installed_directory(getattr(s, "program_name", app_id), getattr(s, "user_data_folder", ""))
    )
    paths = locations(app_id, storage, Path(GENERATED_DIR), folder, app_name=getattr(s, "program_name", ""))
    return replace(
        paths,
        prompt_selected=mode is None and s.user_state_mode in PROMPT_MODES and storage not in PROMPT_MODES,
        optional_alternate=mode is None and s.user_state_mode in PREFERRED_MODES,
    ), app_version_text(s)


def restore_default_settings(path: Path, defaults: Union[Path, bytes], backup_folder: Callable[[str], Path]) -> bool:
    """Back up the settings file and give it the content of ``defaults``; False if the app has no separate defaults.

    ``backup_folder`` creates and returns the named folder for the backup. Raises OSError; the
    settings file is then unchanged.
    """
    if isinstance(defaults, Path):
        # Without default_settings.py the project's settings file is its own default.
        if not defaults.is_file() or defaults.resolve() == path.resolve():
            return False
        defaults = defaults.read_bytes()
    try:
        current = path.read_bytes()
    except FileNotFoundError:
        current = None
    if current == defaults:
        return True
    if current is not None:
        name = f"{path.stem} {time.strftime('%Y-%m-%d %H-%M-%S')}"
        folder, number = backup_folder("settings backups"), 1
        backup = folder / f"{name}{path.suffix}"
        while backup.exists():
            number += 1
            backup = folder / f"{name} ({number}){path.suffix}"
        backup.write_bytes(current)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f"{path.name}.{os.urandom(8).hex()}.tmp")
    try:
        temporary.write_bytes(defaults)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)
    return True


# --- Private helpers ---


def _context_lines(launch: Dict[str, Any]) -> Tuple[int, int]:
    """Source lines shown before and after the failing line in a crash report (from the launcher)."""
    before, after = [*list(launch.get("context_lines") or []), 3, 3][:2]
    return int(before), int(after)
