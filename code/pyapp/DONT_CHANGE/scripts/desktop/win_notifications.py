"""Windows toast notifications using the installed Windows PowerShell WinRT bridge.

No Python packages are needed. Windows shows a toast only for an app it knows: Setup registers the
app's AppUserModelIDs with a name and icon in the user's registry (register_app_ids), so this works
without Start Menu shortcuts. Where Setup has not run (a copied or moved folder, another PC),
show() registers the ID itself first. Windows/Do not disturb retain control over delivery.

Clicking the notification opens the crash log (or the log); its buttons open either one. Each is
a file:/// link that Windows opens with the file's default program, so nothing has to be
registered. Every notification of the app has the same tag, so a new one replaces the previous
one in the notification center instead of piling up.
"""

from __future__ import annotations

import base64
import contextlib
import os
import re
import subprocess
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Dict, List, Optional, Union
from xml.etree import ElementTree as ET

from pyapp.DONT_CHANGE import pyapp_settings as paths
from pyapp.DONT_CHANGE.scripts.console_tools import print_warn
from pyapp.DONT_CHANGE.scripts.diagnostics import note_ignored
from pyapp.DONT_CHANGE.scripts.traceback_render import clickable_uri

# All executable PowerShell text is fixed. User text travels as XML in environment variables,
# never as script source. In particular $(), quotes and XML metacharacters cannot execute code.
TOAST_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
if ($ExecutionContext.SessionState.LanguageMode -ne 'FullLanguage') {
    'No Windows notification: a company policy restricts Windows PowerShell on this PC, which shows them.'
    exit 2
}
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
try {
    [Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType=WindowsRuntime] > $null
    [Windows.UI.Notifications.ToastNotification, Windows.UI.Notifications, ContentType=WindowsRuntime] > $null
    [Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType=WindowsRuntime] > $null
    $xml = [Windows.Data.Xml.Dom.XmlDocument]::new()
    $xml.LoadXml([Environment]::GetEnvironmentVariable('PYAPP_TOAST_XML'))
    $notifier = [Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier(
        [Environment]::GetEnvironmentVariable('PYAPP_TOAST_APP_ID'))
    # Windows PowerShell can project the Enabled enum (zero) as null; compare its numeric value.
    $setting = [int]$notifier.Setting
    if ($setting -ne 0) {
        [Console]::WriteLine('Windows notification blocked (NotificationSetting code ' + $setting + ')' +
            '. Check Settings > System > Notifications (including this app), and Do not disturb.')
        exit 2
    }
    $toast = [Windows.UI.Notifications.ToastNotification]::new($xml)
    # The same tag and group replace the previous notification of this app instead of adding one.
    $toast.Tag = 'completion'
    $toast.Group = 'pyapp'
    # Removed from the notification center after a day, so old results do not linger.
    $toast.ExpirationTime = [DateTimeOffset]::Now.AddDays(1)
    $notifier.Show($toast)
} catch {
    [Console]::WriteLine('Windows notification failed: ' + $_.Exception.Message +
        '. Run Setup (it registers the app with Windows); check Windows notification settings.')
    exit 1
}
"""


# How long the end of a run waits for the helper's answer (usually well under a second).
WAIT_SECONDS = 3
TITLE_LIMIT = 200  # characters of a terminal title (render_title); an error message can be long


def notification_image() -> Optional[str]:
    """The app's icon.png; while it is still the shipped placeholder, the bundled default icon."""
    try:
        from pyapp.DONT_CHANGE.scripts.standalone.image_tools import get_png_image_id

        if (
            Path(paths.ICON_PNG_PATH).is_file()
            and get_png_image_id(paths.ICON_PNG_PATH) not in paths.ICON_PLACEHOLDER_IDS
        ):
            return paths.ICON_PNG_PATH
    except Exception:
        note_ignored("read icon.png for the notification")
    default = Path(paths.DEFAULT_ICON_DIR) / "default_icon.png"
    return str(default) if default.is_file() else None


# Where Windows looks up an unpackaged app's name and icon for its notifications (per user).
APP_ID_REGISTRY_KEY = "Software\\Classes\\AppUserModelId\\"


def register_app_ids(app_ids: List[str], display_name: str, *, use_project_icon: bool = True) -> None:
    """Let Windows show notifications for these AppUserModelIDs, under ``display_name`` and the app's icon.

    Without this (or a Start Menu shortcut carrying the ID), Windows accepts a toast and drops it.
    """
    import winreg

    icon = notification_image() if use_project_icon else None
    for app_id in app_ids:
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, APP_ID_REGISTRY_KEY + app_id) as key:
            winreg.SetValueEx(key, "DisplayName", 0, winreg.REG_SZ, display_name)
            if icon:
                winreg.SetValueEx(key, "IconUri", 0, winreg.REG_SZ, icon)


def unregister_app_ids(app_ids: List[str]) -> None:
    """Remove what register_app_ids wrote; IDs that are not registered are skipped."""
    import winreg

    for app_id in app_ids:
        with contextlib.suppress(FileNotFoundError):
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, APP_ID_REGISTRY_KEY + app_id)


def sync_app_ids(app_ids: List[str], display_name: str) -> None:
    """Register these IDs, unregister the ones registered before that are no longer used, and record them."""
    import json

    previous = _recorded_app_ids()
    register_app_ids(app_ids, display_name)
    unregister_app_ids([app_id for app_id in previous if app_id not in app_ids])
    Path(paths.REGISTERED_APP_IDS_PATH).write_text(json.dumps(sorted(app_ids)), encoding="utf-8")


def ensure_registered(app_id: str, display_name: str) -> None:
    """Register ``app_id`` unless it already is, and record it so remove-shortcuts removes it again.

    Setup normally does this; this covers a folder that was copied or moved, or a PC where Setup
    never ran, so the first notification is not silently dropped.
    """
    import json

    if _is_registered(app_id):
        return
    register_app_ids([app_id], display_name)
    recorded = _recorded_app_ids()
    try:
        record = Path(paths.REGISTERED_APP_IDS_PATH)
        record.parent.mkdir(parents=True, exist_ok=True)
        record.write_text(json.dumps(sorted({*recorded, app_id})), encoding="utf-8")
    except OSError:
        note_ignored("record the registered notification app ID")


def unregister_recorded_app_ids() -> List[str]:
    """Remove every registration Setup recorded (dev tool remove-shortcuts); the IDs removed."""
    previous = _recorded_app_ids()
    unregister_app_ids(previous)
    Path(paths.REGISTERED_APP_IDS_PATH).unlink(missing_ok=True)
    return previous


def _file_link(path: Optional[str]) -> Optional[str]:
    """A file:/// link to an existing file, or None (a link to nothing would open an error)."""
    if not path:
        return None
    try:
        file = Path(path).resolve()
        return clickable_uri(file) if file.is_file() else None
    except (OSError, ValueError):
        return None


def toast_xml(
    title: str,
    message: str,
    *,
    log_path: Optional[str] = None,
    crash_log_path: Optional[str] = None,
    image_path: Optional[str] = None,
    open_path: Optional[str] = None,
) -> str:
    """Build plain-text XML, including a silent audio node so play_sound_after_* remains authoritative.

    Clicking opens the crash log, else the log; a button opens each that exists. image_path (a
    PNG) is shown as the notification's large icon.
    """
    log_link, crash_link = _file_link(log_path), _file_link(crash_log_path)
    # open_path (pyapp_api.notify): what a click opens; it can also be a folder or an https:// address.
    if open_path and open_path.startswith("https://"):
        open_link: Optional[str] = open_path
    else:
        open_link = clickable_uri(Path(open_path).resolve()) if open_path and Path(open_path).exists() else None
    attributes: Dict[str, str] = {}
    if open_link or crash_link or log_link:
        attributes = {"activationType": "protocol", "launch": open_link or crash_link or log_link or ""}
    toast = ET.Element("toast", attributes)
    visual = ET.SubElement(toast, "visual")
    binding = ET.SubElement(visual, "binding", {"template": "ToastGeneric"})
    ET.SubElement(binding, "text").text = title
    ET.SubElement(binding, "text").text = message
    image_link = _file_link(image_path)
    if image_link:
        ET.SubElement(binding, "image", {"placement": "appLogoOverride", "src": image_link})
    buttons = [(label, link) for label, link in (("Open crash log", crash_link), ("Open log", log_link)) if link]
    if buttons:
        actions = ET.SubElement(toast, "actions")
        for label, link in buttons:
            ET.SubElement(actions, "action", {"content": label, "activationType": "protocol", "arguments": link})
    ET.SubElement(toast, "audio", {"silent": "true"})
    return ET.tostring(toast, encoding="unicode")


def show(
    title: str,
    message: str,
    app_id: str,
    *,
    log_path: Optional[str] = None,
    crash_log_path: Optional[str] = None,
    open_path: Optional[str] = None,
    display_name: str = "",
    compiled: bool = False,
    wait: bool = True,
) -> Optional[str]:
    """Return an actionable problem, or None when Windows accepted the request (not proof of delivery).

    With ``display_name``, an app ID Windows does not know yet is registered under that name first.
    ``wait=False`` does not wait for the answer and returns None, for a program that is ending.
    """
    if not app_id:
        return "Windows notification needs an app ID. Run Setup and start using a generated shortcut."
    if display_name:
        try:
            if compiled:
                register_app_ids([app_id], display_name, use_project_icon=False)
            else:
                ensure_registered(app_id, display_name)
        except OSError:
            # The registry may be locked down; the toast is still tried (a Start Menu shortcut may carry the ID).
            note_ignored("register the notification app ID")
    xml = toast_xml(
        title,
        message,
        log_path=log_path,
        crash_log_path=crash_log_path,
        image_path=None if compiled else notification_image(),
        open_path=open_path,
    )
    env = os.environ.copy()
    env.update(PYAPP_TOAST_XML=xml, PYAPP_TOAST_APP_ID=app_id)
    encoded = base64.b64encode(TOAST_SCRIPT.encode("utf-16-le")).decode("ascii")
    # The system Windows PowerShell executable runs a fixed script; all configured text is data.
    output = subprocess.PIPE if wait else subprocess.DEVNULL
    process = subprocess.Popen(  # noqa: S603
        [paths.POWERSHELL_EXE, "-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden", "-EncodedCommand", encoded],
        env=env,
        stdout=output,
        stderr=output,
        encoding="utf-8",
        errors="replace",
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    if not wait:  # reading the answer needs threads, which some Pythons refuse to start at their end
        return None
    try:
        stdout, stderr = process.communicate(timeout=WAIT_SECONDS)
    except subprocess.TimeoutExpired:
        # A slow PowerShell start (antivirus scan, busy PC) must not hold up the end of the run. It
        # keeps running and still shows the notification; only a "blocked" message would be missed.
        return None
    if process.returncode:
        return (stdout or stderr or "").strip() or f"Windows notification helper exited with {process.returncode}."
    return None


def complete(
    s: Union[ModuleType, SimpleNamespace],
    outcome: str,
    message: Optional[str],
    log_path: Optional[str],
    crash_log_path: Optional[str],
    exit_code: Optional[int] = None,
) -> None:
    """Apply per-outcome notification switches/templates even when the terminal closes immediately."""
    if not getattr(s, "windows_notification_on_" + outcome, False):
        return
    values = {
        "outcome": outcome,
        "message": message or outcome.replace("_", " "),
        "exit_code": exit_code_text(exit_code),
        "log_path": log_path or "",
        "crash_log_path": crash_log_path or "",
    }
    try:
        title = render_text(s.windows_notification_title, values)
        text = render_text(getattr(s, "windows_notification_message_on_" + outcome), values)
        problem = show(
            title,
            text,
            os.environ.get("PYAPP_NOTIFICATION_APP_ID", ""),
            log_path=log_path,
            crash_log_path=crash_log_path,
            display_name=s.program_name,
        )
        if problem:
            print_warn(problem)
    except Exception:
        # A blocked/missing PowerShell or toast service must not interrupt reporting/recovery.
        note_ignored("Windows completion notification")
        print_warn(
            "Windows notification failed. Check Windows PowerShell, Setup and Settings > System > Notifications."
        )


def render_text(text: str, values: Dict[str, str]) -> str:
    """Replace exit-time fields once; keep other braces and braces inside substituted values literal.

    program_name and other static expressions are already evaluated by the settings file's
    f-strings. A general str.format() here would reinterpret literal braces in those values.
    A field without a value stays as it is.
    """
    fields = r"(?<!\{)\{(outcome|message|exit_code|log_path|crash_log_path)\}(?!\})"
    return re.sub(fields, lambda match: values.get(match[1], match[0]), text)


def exit_code_text(exit_code: Optional[int]) -> str:
    """What {exit_code} becomes: the number (sys.exit(True) ends with 1), "" if unknown."""
    return "" if exit_code is None else f"{exit_code:d}"


def render_title(text: str, outcome: str, message: Optional[str], exit_code: Optional[int], log_path: str) -> str:
    """A terminal title for after the end, as one line of at most TITLE_LIMIT characters.

    Without crash_log_path: the title is set before the crash log is written.
    """
    values = {
        "outcome": outcome,
        "message": message or outcome.replace("_", " "),
        "exit_code": exit_code_text(exit_code),
        "log_path": log_path,
    }
    title = " ".join(render_text(text, values).split())
    return title if len(title) <= TITLE_LIMIT else title[: TITLE_LIMIT - 3] + "..."


def _is_registered(app_id: str) -> bool:
    """Whether Windows knows ``app_id`` from register_app_ids (by Setup or an earlier notification)."""
    import winreg

    try:
        winreg.CloseKey(winreg.OpenKey(winreg.HKEY_CURRENT_USER, APP_ID_REGISTRY_KEY + app_id))
    except OSError:
        return False
    return True


def _recorded_app_ids() -> List[str]:
    """The IDs sync_app_ids registered last time ([] if none are recorded)."""
    import json

    try:
        return [str(item) for item in json.loads(Path(paths.REGISTERED_APP_IDS_PATH).read_text(encoding="utf-8"))]
    except (OSError, ValueError, TypeError):
        return []
