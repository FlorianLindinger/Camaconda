r"""pyapp_api: things main.py can use from the launcher. Import it with ``import pyapp_api``.

Only the standard library, Python 3.8+. Every function is safe to call when the app runs without
the launcher (``python main.py``): launcher features then do nothing and return a neutral value,
so the same code runs both ways. The dialogs need no launcher and always work on Windows.

Function overview (see each function's docstring for details)

    App lifecycle and settings
        runtime_info(include_packages=False)  Get a JSON-ready snapshot of this run.
        launched()                          Check whether the app started through the launcher.
        instance_count()                    Count running instances of this app.
        on_new_start(callback)              Handle the arguments and folder of later starts.
        on_stop(callback)                   Run cleanup on external stop, sign-out or shutdown.
        on_settings_changed(callback)       React when the user saves code/settings.py.
        restart()                           End this run and relaunch the app.
        keep_awake(display=False)           Prevent sleep within a with block.
        on_battery()                        Check whether the computer runs on its battery.
        install_packages(*names, scope="project")  Choose project, local or temporary.
        add_packages(*names, permanent=True)
                                            Install packages while the app runs.
        remove_packages(*names, permanent=True)
                                            Uninstall packages while the app runs.

    Windows and the taskbar
        bring_to_front()                    Bring the app window forward or flash its button.
        flash()                             Flash the taskbar button until the user switches to it.
        set_title(text)                     Set the console window or browser terminal tab title.
        set_progress(fraction, state="normal")
                                            Set taskbar progress. None clears it.
        set_overlay(icon_path, description="")
                                            Set a taskbar icon badge. None clears it.
        highlight(color="normal")           Colour the taskbar button. None clears it.
        minimize_to_tray(notify=True)       Hide the window in the tray when minimized.
        close_to_tray(notify=True)          Hide the window in the tray when closed.
        confirm_close(question="Do you really want to close {app}?")
                                            Ask before closing. None stops asking.
        on_close(callback)                  Let a callback decide whether the window may close.
        close_behavior()                    Read the current window and terminal closing settings.
        reset_window_placement()            Forget the remembered window position for the next start.

    Notifications and dialogs
        notify(title, message="", *, open_path=None, via="toast")
                                            Show a Windows toast or tray notification.
        message_box(text, title=None, *, kind="info")
                                            Show an OK dialog.
        ask_yes_no(question, title=None)    Show a Yes/No dialog and return True for Yes.

    Saved files
        data_folder(subfolder="")           Get the folder for files the app saves. App updates keep it.
        open_user_state(...)                Load and save preferences such as the window layout.

    Logs, issue reports and updates
        report_error(error=None, note="")   Write a crash report for a caught error.
        open_settings()                      Open this run's editable settings file.
        open_log()                          Open this run's log in Explorer.
        open_crash_logs()                   Open the crash log folder in Explorer.
        report_issue(kind="either", *, title="", description="", include_log=True,
                     attach="clipboard", extra=None)
                                            Open a prefilled bug report or feature request.
        check_for_update(repository, current_version)
                                            Return the GitHub release if newer, otherwise None.
        open_help()                         Open the app's help (help_url_or_path).
        open_github_page()                  Open the app's GitHub page, e.g. for an "Open source" button.

    Compiled apps (made with compile-app)
        can_add_packages()                  Check whether add_packages can work here.
        added_packages_size()               Get the bytes used by packages added later.
        delete_added_packages()             Delete the packages added later.
        can_uninstall()                     Check whether uninstall can work here.
        uninstall(also=())                  Ask, then delete the program and its files.

Example:

    import pyapp_api

    pyapp_api.notify("Export finished", "12 files written", open_path=r"C:\out\report.txt")
    pyapp_api.on_stop(save_everything)          # runs when the app is ended from outside
    with pyapp_api.keep_awake():                # the PC does not go to sleep meanwhile
        for done in range(100):
            pyapp_api.set_progress(done / 100)  # progress on the taskbar button
    pyapp_api.set_progress(None)

The names in ``__all__`` are a stable contract (PROTECTED_APP_API_NAMES in pyapp_settings.py):
they are never removed or renamed within a major version. The machinery behind them is in
scripts/app_api_support.py.

How it gets there: scripts/runtime/script_wrapper.py registers this module as ``pyapp_api`` before it
runs main.py, and code/pyapp_api.py forwards to it when main.py runs without the launcher.
"""

from __future__ import annotations

import contextlib
import json
import os
import sys
import threading
import traceback
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Any, Callable, Dict, Generator, List, Mapping, Optional, Sequence, Tuple, Union

from pyapp.DONT_CHANGE.scripts import app_api_support as support
from pyapp.DONT_CHANGE.scripts.standalone.user_state import Choose, Migration, StatePaths, UserState, UserStateCancelled

__all__ = [
    "RuntimeInfo",
    "StatePaths",
    "UserState",
    "UserStateCancelled",
    "add_packages",
    "added_packages_size",
    "ask_yes_no",
    "bring_to_front",
    "can_add_packages",
    "can_uninstall",
    "check_for_update",
    "close_behavior",
    "close_to_tray",
    "confirm_close",
    "data_folder",
    "delete_added_packages",
    "flash",
    "highlight",
    "install_packages",
    "instance_count",
    "keep_awake",
    "launched",
    "message_box",
    "minimize_to_tray",
    "notify",
    "on_battery",
    "on_close",
    "on_new_start",
    "on_settings_changed",
    "on_shutdown_requested",
    "on_stop",
    "open_crash_logs",
    "open_github_page",
    "open_help",
    "open_log",
    "open_settings",
    "open_user_state",
    "remove_packages",
    "report_error",
    "report_issue",
    "reset_window_placement",
    "restart",
    "runtime_info",
    "set_overlay",
    "set_progress",
    "set_shutdown_status",
    "set_title",
    "shutdown_complete",
    "uninstall",
    "user_state_paths",
]


@dataclass(frozen=True)
class RuntimeInfo:
    """Snapshot of one app run. Unavailable values are None and paths are strings."""

    app_name: str
    app_version: Optional[str]
    launcher_version: Optional[str]
    python_version: str
    python_executable: str
    launch_mode: str
    log_path: Optional[str]
    project_dir: str
    app_dir: str
    environment_dir: str
    crash_log_dir: Optional[str]
    start_directory: Optional[str]
    instance_id: Optional[str]
    started_at: Optional[str]
    launched: bool
    packages: Optional[Dict[str, str]]
    build: Optional[str] = None  # how compile-app built the program, e.g. "PyInstaller, single file, no console"

    def as_dict(self) -> Dict[str, object]:
        """Return an independent JSON-serializable copy, including the package map."""
        return asdict(self)


def runtime_info(*, include_packages: bool = False) -> RuntimeInfo:
    """Describe this app run for diagnostics or measurement metadata.

    Parameters
    ----------
    include_packages
        Collect installed distribution names and versions. By default packages is None.

    Notes
    -----
    app_dir is the code folder. environment_dir is sys.prefix. started_at is the
    wrapper's UTC start time in ISO 8601. Direct runs use developer settings and
    launch_mode="direct", with None for unavailable launcher details.
    """
    import platform

    from pyapp.DONT_CHANGE import pyapp_settings

    launch = _launch if _launched else {}
    compiled = _compiled_program()
    if _launched:
        name, version = launch.get("app_name"), launch.get("app_version")
    elif compiled is not None:
        name, version = compiled.NAME, compiled.INFO["version"]
    else:
        name, version = support.direct_app_identity()
    app_dir = Path(launch.get("app_root") or pyapp_settings.PYTHON_SCRIPTS_DIR)
    return RuntimeInfo(
        app_name=name or app_dir.name,
        app_version=version or None,
        launcher_version=pyapp_settings.LAUNCHER_VERSION if _launched else None,
        python_version=platform.python_version(),
        python_executable=sys.executable,
        launch_mode=launch.get("launch_mode") or "direct",
        log_path=launch.get("log_path") or None,
        project_dir=launch.get("project_dir") or str(app_dir.parent),
        app_dir=str(app_dir),
        environment_dir=sys.prefix,
        crash_log_dir=launch.get("crash_log_dir") or None,
        start_directory=launch.get("start_directory") or None,
        instance_id=launch.get("instance_id") or None,
        started_at=launch.get("started_at"),
        launched=_launched,
        packages=support.installed_packages() if include_packages else None,
        build=None if compiled is None else compiled.INFO["build"],
    )


def launched() -> bool:
    """True when the app was started by the launcher (a shortcut), False for ``python main.py``."""
    return _launched


def notify(title: str, message: str = "", *, open_path: Optional[str] = None, via: str = "toast") -> bool:
    """Show a Windows notification under the app's name and icon; whether Windows accepted it.

    Parameters
    ----------
    title, message
        The notification's text.
    open_path
        A file, folder or https:// address that a click opens with its default program; None: a
        click does nothing.
    via
        "toast" (default) or "tray", see below.

    Notes
    -----
    "toast": a regular Windows notification. It stays in the notification center until the user
    clears it, so use it for results worth finding later ("Export finished", a failure). Where
    Setup has not registered the app with Windows on this PC, the first call does so itself. It
    takes about a second, so call it from a background thread in a GUI.

    "tray": a notification from a small icon the app shows in the notification area for as long
    as the notification is on screen. Instant and needs no registration; but it disappears with
    the icon instead of staying in the notification center. Use it for short-lived news
    ("Connected", "Copied to clipboard").

    Works in Windows launcher runs and compiled EXEs. Windows settings can hide either.
    """
    if via not in ("toast", "tray"):
        raise ValueError('via must be "toast" or "tray"')
    compiled = _compiled_program()
    if os.name != "nt" or (not _launched and compiled is None):
        return False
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
                _compiled_notification_id(compiled),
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


def on_stop(callback: Callable[[], None]) -> None:
    """Run ``callback()`` when the app is ended from outside: save data, release hardware.

    Covers the Stop shortcut and a replacing start (a console app gets a KeyboardInterrupt, a GUI a
    request to close its windows), Ctrl+C, closing the window with X, and Windows signing out or
    shutting down. The callbacks run once, in the order registered, after main.py has ended (for X
    and sign-out/shutdown: right away, on another thread). Keep them short: Stop ends the app by
    force after stop_timeout_seconds, and Windows ends the process about five seconds after the X
    or the end of the session. A normal end runs nothing.
    """
    _stop_callbacks.append(callback)


def on_shutdown_requested(callback: Callable[[], None]) -> None:
    """Prepare for Stop, tray Stop or replacement before the normal close request.

    Parameters
    ----------
    callback
        One callback per run, called once on a background thread. Dispatch GUI
        work to the UI thread and call shutdown_complete() when finished.

    Notes
    -----
    The listener must respond within stop_timeout_seconds to get up to 30 seconds
    for cleanup. Zero skips cleanup. Windows session end and Ctrl+C use on_stop.
    Compiled Windows apps also call it when replacing a running instance.
    """
    compiled = _compiled_program()
    request = _launch.get("stop_request") if _launched else getattr(compiled, "STOP_REQUEST", "")
    if request:
        support.listen_for_shutdown(request, callback)


def set_shutdown_status(message: str) -> None:
    """Report cleanup progress without extending the deadline.

    Parameters
    ----------
    message
        A short description for the Stop command.
    """
    support.shutdown_status(message)


def shutdown_complete() -> None:
    """Allow the launcher to send its normal close request after cleanup."""
    support.finish_shutdown()


def set_progress(fraction: Optional[float], state: str = "normal") -> bool:
    """Show progress on the app's taskbar button: ``fraction`` from 0.0 to 1.0, None to remove it.

    ``state``: "normal" (green), "paused" (yellow), "error" (red) or "indeterminate" (moving, no
    value). Works for the app's own window (Tkinter, Qt, ...) and the classic console; Windows
    Terminal shows its own indicator instead. Works in folder launches and compiled Windows apps.
    """
    if not _launched and _compiled_program() is None:
        return False
    if state not in support.PROGRESS_STATES or state == "none":
        raise ValueError('state must be "normal", "paused", "error" or "indeterminate"')

    def apply(taskbar: Any, interface: Any, hwnd: int) -> None:
        if fraction is None:
            interface.SetProgressState(taskbar, hwnd, support.PROGRESS_STATES["none"])
            return
        if state != "indeterminate":
            done = int(max(0.0, min(1.0, float(fraction))) * 1000)
            interface.SetProgressValue(taskbar, hwnd, done, 1000)
        interface.SetProgressState(taskbar, hwnd, support.PROGRESS_STATES[state])

    return support.with_taskbar(apply)


def set_overlay(icon_path: Optional[str], description: str = "") -> bool:
    """Show a small badge (an .ico file) on the app's taskbar button; None removes it.

    ``description`` is read out by screen readers. Same windows as set_progress.
    """
    if not _launched and _compiled_program() is None:
        return False

    def apply(taskbar: Any, interface: Any, hwnd: int) -> None:
        interface.SetOverlayIcon(taskbar, hwnd, support.load_icon(icon_path) if icon_path else 0, description)

    return support.with_taskbar(apply)


def highlight(color: Optional[str] = "normal") -> bool:
    """Colour the app's whole taskbar button: "normal" (green), "error" (red), "paused" (yellow).

    None removes the colour. A full progress bar is what Windows draws, so this replaces any
    set_progress value. Same windows as set_progress.
    """
    if color is None:
        return set_progress(None)
    if color not in ("normal", "error", "paused"):
        raise ValueError('color must be "normal", "error", "paused" or None')
    return set_progress(1.0, state=color)


def flash() -> bool:
    """Flash the app's taskbar button until the user switches to the app (without taking focus).

    Good for "your attention is needed" moments, e.g. a long job is done or a question waits.
    Returns False when there is no supported window.
    """
    hwnd = support.own_window() if _launched or _compiled_program() is not None else 0
    if not hwnd:
        return False
    try:
        from pyapp.DONT_CHANGE.scripts.standalone.taskbar import flash as flash_window

        flash_window(hwnd)
        return True
    except Exception:
        support.note_failure("flash")
        return False


def bring_to_front() -> bool:
    """Restore the app's window if minimized and bring it to the front.

    Windows lets a program take the focus only in certain situations (e.g. right after the user
    clicked it); otherwise it flashes the taskbar button instead. True when the window is in front.
    """
    hwnd = support.own_window() if _launched or _compiled_program() is not None else 0
    if not hwnd:
        return False
    try:
        from pyapp.DONT_CHANGE.scripts.desktop.windows_focus import focus_window

        return focus_window(hwnd)
    except Exception:
        support.note_failure("bring_to_front")
        return False


def minimize_to_tray(notify: bool = True) -> bool:
    """Hide the app's window into the system tray (beside the clock); clicking its icon restores it.

    From then on, minimizing the window also moves it to the tray. Right-click on the icon offers
    Restore and Stop (Stop closes the window as its X would). Works for the app's own window and the
    classic console. ``notify=False`` hides it without the Windows notification that explains the
    tray icon. Works in Windows launcher runs and compiled EXEs with a window.
    """
    compiled = _compiled_program()
    hwnd = support.own_window() if _launched or compiled is not None else 0
    if not hwnd:
        return False
    try:
        import ctypes

        from pyapp.DONT_CHANGE import pyapp_settings as paths

        if compiled is None:
            name, icon = support.program_name(), paths.ICON_PATH
        else:
            from pyapp.DONT_CHANGE.scripts.desktop.windows_focus import mark_shown

            mark_shown(hwnd)
            name, icon = compiled.NAME, str(compiled.program_file())
        support.tray_controller(hwnd, name, icon, notify)
        ctypes.windll.user32.ShowWindow(hwnd, 6)  # SW_MINIMIZE: the controller then moves it to the tray
        return True
    except Exception:
        support.note_failure("minimize_to_tray")
        return False


def close_to_tray(notify: bool = True) -> bool:
    """From now on, the window's X (and Alt+F4) hide it into the system tray instead of closing it.

    For the app's own GUI window, any framework (call it once the window is shown). The tray icon
    restores it; its Stop, and the Stop shortcut, still close the app. ``notify=False`` hides it
    without the Windows notification that explains the tray icon. The setting
    close_app_window_to_tray does the same without code. Works in Windows launcher runs and
    compiled EXEs with a GUI window; otherwise False.
    """
    compiled = _compiled_program()
    hwnd = support.own_gui_window() if _launched or compiled is not None else 0
    if not hwnd:
        return False
    try:
        from pyapp.DONT_CHANGE import pyapp_settings as paths

        if compiled is None:
            name, icon, request = support.program_name(), paths.ICON_PATH, str(_launch.get("stop_request", ""))
        else:
            name, icon, request = compiled.NAME, str(compiled.program_file()), str(compiled.STOP_REQUEST)
        support.close_to_tray(hwnd, name, icon, request, notify)
        return True
    except Exception:
        support.note_failure("close_to_tray")
        return False


def confirm_close(question: Optional[str] = "Do you really want to close {app}?") -> bool:
    """Ask before the app's window closes with its X (or Alt+F4); ``None`` asks no more.

    E.g. while there is unsaved work: confirm_close() after a change, confirm_close(None) after
    saving. ``{app}`` in the question becomes the program name. For the app's own GUI window, any
    framework; the Stop shortcut never asks. With close_to_tray on, the X hides the window and
    nothing is asked. Works in Windows launcher runs and compiled EXEs with a GUI window.
    """
    compiled = _compiled_program()
    hwnd = support.own_gui_window() if _launched or compiled is not None else 0
    if not hwnd:
        return False
    name = support.program_name() if compiled is None else compiled.NAME
    text = question.replace("{app}", name) if question else None
    try:
        request = _launch.get("stop_request", "") if compiled is None else getattr(compiled, "STOP_REQUEST", "")
        support.confirm_close(hwnd, text, name, str(request))
        return True
    except Exception:
        support.note_failure("confirm_close")
        return False


def on_close(callback: Optional[Callable[[], bool]]) -> bool:
    """Let ``callback()`` decide whether the app's window may close with its X (or Alt+F4).

    Return False from it to keep the window open, e.g. after showing your own "Save changes?"
    dialog; anything else lets it close. ``None`` removes the callback. It runs on the window's
    own thread before confirm_close's question; a failing callback lets the window close. Any GUI
    framework; the Stop shortcut never asks. Works in Windows launcher runs and compiled EXEs.
    """
    compiled = _compiled_program()
    hwnd = support.own_gui_window() if _launched or compiled is not None else 0
    if not hwnd:
        return False
    try:
        request = _launch.get("stop_request", "") if compiled is None else getattr(compiled, "STOP_REQUEST", "")
        support.on_close(hwnd, callback, str(request))
        return True
    except Exception:
        support.note_failure("on_close")
        return False


def open_log() -> bool:
    """Open the log folder in Explorer with this run's log file selected, like the Logs shortcut.

    False when logging is disabled. A compiled console opens the folder without selecting a file.
    """
    compiled = _compiled_program()
    if compiled is None and not _launched:
        return False
    try:
        if compiled is not None:
            return support.show_in_explorer(compiled.LOG_DIR, compiled.LOG_FILE)
        return support.show_in_explorer(os.environ.get("LOG_DIR", ""), os.environ.get("LOG_PATH", ""))
    except Exception:
        support.note_failure("open_log")
        return False


def open_crash_logs() -> bool:
    """Open the crash log folder in Explorer, like the Crash-Logs shortcut (created if missing).

    False when crash logs are disabled.
    """
    compiled = _compiled_program()
    if compiled is None and not _launched:
        return False
    try:
        folder = os.environ.get("CRASH_LOG_DIR", "") if compiled is None else compiled.CRASH_LOG_DIR
        return support.show_in_explorer(folder)
    except Exception:
        support.note_failure("open_crash_logs")
        return False


def open_settings() -> bool:
    """Open the editable settings file selected for this run in an editor.

    Returns False when the file is unavailable or the editor could not start.
    """
    if os.name != "nt":
        return False
    path = _active_settings_path()
    try:
        if not path or not Path(path).is_file():
            return False
        from pyapp.DONT_CHANGE.scripts.console_tools import open_in_editor

        open_in_editor(path)
    except OSError:
        return False
    return True


def open_help() -> bool:
    """Open the app's help: help_url_or_path of developer_settings.py, like the Help shortcut.

    Works with and without the launcher and in compiled apps. False without a help; in a compiled
    app also when it is a file, because only a web address is built in.
    """
    return _open_page("help")


def open_github_page() -> bool:
    """Open the app's page on GitHub in the browser, e.g. behind an "Open source" button.

    It shows the source code, the README and the license. Works with and without the launcher and in
    compiled apps. False when github_repository names none; a compiled app ignores the git remote.
    """
    return _open_page("github")


def report_issue(
    kind: str = "either",
    *,
    title: str = "",
    description: str = "",
    include_log: bool = True,
    attach: Optional[str] = "clipboard",
    extra: Optional[Dict[str, str]] = None,
) -> bool:
    """Open a prefilled problem report or feature request for the app in the browser.

    E.g. behind a "Report a problem" or "Request a feature" menu entry. Goes to github_repository
    (by default the GitHub repository of the project's git remote); the user sees and can edit
    everything there before submitting. Nothing is sent by itself.

    Parameters
    ----------
    kind
        "bug" (report a problem), "feature" (request a feature) or "either" (the user says which).
    title, description
        Prefill the issue's title and the user's own description; "" leaves them empty.
    include_log
        Add the app's last printed lines (issue_log_lines, also when logs are off), cleaned of
        secrets and personal data; not for "feature".
    attach
        The full cleaned report, for problems: "clipboard" (paste it into the issue), "folder"
        (a file shown in Explorer, to drag into the issue) or None.
    extra
        App-specific lines for the system section, e.g. {"Version": "1.2.0", "Camera": "XY-1"}.

    Returns False when there is nowhere to report (no repository found), no browser, or without
    the launcher. A compiled app needs github_repository in the settings: it does not use the git
    remote. "folder" is then "reports" in its data folder.
    """
    if kind not in ("bug", "feature", "either"):
        raise ValueError('kind must be "bug", "feature" or "either"')
    if attach not in ("clipboard", "folder", None):
        raise ValueError('attach must be "clipboard", "folder" or None')
    compiled = _compiled_program()
    if not _launched and compiled is None:
        return False
    try:
        mode = str(_launch.get("launch_mode", "")) if _launched else ""
        return support.report_issue(kind, title, description, include_log, attach, dict(extra or {}), mode, compiled)
    except Exception:
        support.note_failure("report_issue")
        return False


def instance_count() -> int:
    """How many copies of this app are running now, this one included (0 without the launcher).

    Counts the runs the launcher started from this project folder, whatever their window kind, or in
    a compiled app the running copies of this .exe; useful e.g. to open a read-only view in a second copy. instance_policy decides whether a second
    start runs at all.
    """
    compiled = _compiled_program()
    if not _launched and compiled is None:
        return 0
    try:
        if compiled is not None:
            from pyapp.DONT_CHANGE.scripts.compiled import lifecycle

            return lifecycle.instance_count()
        return support.instance_count()
    except Exception:
        support.note_failure("instance_count")
        return 0


def close_behavior() -> Dict[str, Any]:
    """What closing does now: ``{"question", "on_close", "to_tray", "confirm_on_close"}``.

    question: what confirm_close() asks (None: nothing); on_close: whether an on_close() callback
    decides; to_tray: whether the X hides the window into the tray (close_to_tray,
    close_app_window_to_tray); confirm_on_close: the launcher setting for the terminal or browser
    tab ("close", "block", "prompt", "hide"; "" without the launcher).
    """
    behavior = support.close_behavior()
    behavior["confirm_on_close"] = str(_launch.get("confirm_on_close", "")) if _launched else ""
    return behavior


def reset_window_placement() -> bool:
    """Forget where the app's window was: the next start opens it where the app or Windows places it.

    For remember_app_window_placement, e.g. behind a "Reset window position" menu entry. The
    window of this run stays where it is, and its position is not saved when the app ends.
    Returns True when the reset is stored; without the launcher: False.
    """
    compiled = _compiled_program()
    if not _launched and compiled is None:
        return False
    import json
    from pathlib import Path

    from pyapp.DONT_CHANGE.pyapp_settings import APP_WINDOW_PLACEMENT_PATH

    # The watchdog saves the placement when the app ends; this marker tells it to delete the file instead.
    try:
        path = Path(APP_WINDOW_PLACEMENT_PATH) if compiled is None else compiled.FOLDER / "window-placement.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"reset": True}), encoding="utf-8")
    except OSError:
        return False
    return True


def open_user_state(
    schema_version: int = 1,
    *,
    defaults: Optional[Mapping[str, object]] = None,
    migrations: Optional[Mapping[int, Migration]] = None,
    choose: Optional[Choose] = None,
    mode: Optional[str] = None,
) -> Optional[UserState]:
    """Open the app's versioned settings, or return None if user_state_id is empty.

    Parameters
    ----------
    schema_version
        Schema supported by the app. Increase only when the saved structure changes.
    defaults
        Settings to use for a fresh profile or for keys absent from the saved profile.
    migrations
        Functions keyed by the schema they convert to the next version.
    choose
        Optional callback receiving prompt text and button labels, returning a zero-based choice.
        By default, Windows displays a dialog. Call from the GUI thread if it shows a UI.
    mode
        Override user_state_mode for this call.

    Raises
    ------
    ValueError
        A profile is unreadable or the schema version is invalid.
    UserStateCancelled
        A pending choice was cancelled.
    RuntimeError
        The profile changed concurrently, or the choice needs a callback on this platform.
    """
    from pyapp.DONT_CHANGE.scripts.standalone.user_state import open_state

    paths, version = _user_state_settings(mode)
    return open_state(paths, schema_version, version, defaults, migrations, choose) if paths else None


def data_folder(subfolder: Union[str, Path] = "") -> Path:
    """The folder for files the app saves, created if missing. App updates keep it.

    Parameters
    ----------
    subfolder
        A folder inside it, such as "exports". The default is the data folder itself.

    Raises
    ------
    ValueError
        ``subfolder`` is outside the data folder.
    OSError
        The folder cannot be created.

    Notes
    -----
    It follows user_state_mode: user_data_folder when installed, the app's own data folder in
    code/pyapp/generated/app-data when portable. It never asks which one to use.
    """
    from pyapp.DONT_CHANGE.scripts.standalone.user_state import active_storage

    paths, _ = _user_state_settings(None, need_id=False)
    assert paths is not None  # noqa: S101 - only a missing ID gives None
    root = active_storage(paths).active
    folder = root / subfolder
    if ".." in Path(subfolder).parts or not (folder == root or root in folder.parents):
        raise ValueError(f"The subfolder must be inside the data folder: {subfolder}")
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def user_state_paths(*, mode: Optional[str] = None) -> Optional[StatePaths]:
    """Get the per-user and portable profile directories without creating them."""
    paths, _ = _user_state_settings(mode)
    return paths


def check_for_update(repository: str, current_version: str) -> Optional[Dict[str, str]]:
    """The newest release of a GitHub repository, if it is newer than ``current_version``; else None.

    Parameters
    ----------
    repository
        "owner/name" of the app's GitHub repository, e.g. "you/your-app".
    current_version
        The running version, e.g. "1.2.0" (a leading "v" is fine).

    Returns {"version", "date", "url", "zip"} (url: the release page to open; zip: a download of
    the release's first .zip file, else of its source code). Asks GitHub on each call,
    with a 4 s timeout, so call it in a background thread; None also when offline or the
    repository has no release. Works without the launcher.
    """
    from pyapp.DONT_CHANGE.scripts.github.update_check import fetch_latest, version_key

    latest = fetch_latest(repository)
    current = version_key(current_version)
    if latest and current and version_key(latest["version"]) > current:
        return latest
    return None


def set_title(text: str) -> bool:
    """Set the title of the app's console window, or of the browser terminal's tab.

    For your own GUI window, set its title with the GUI toolkit (Tkinter: root.title(...)). Useful
    for progress in a console app, e.g. set_title("Processing 3 of 10"). False without the launcher
    and in a compiled app without a console.
    """
    if not _launched and _compiled_program() is None:
        return False
    from pyapp.DONT_CHANGE.scripts.console_tools import set_terminal_title

    if not _launched:
        import ctypes

        if not ctypes.windll.kernel32.GetConsoleWindow():
            return False

    set_terminal_title(text)
    return True


def message_box(text: str, title: Optional[str] = None, *, kind: str = "info") -> None:
    """A Windows message box with an OK button; useful for apps without a terminal or GUI.

    ``kind``: "info", "warning" or "error" (the icon). Works with and without the launcher;
    elsewhere than Windows it prints the text instead.
    """
    icons = {"info": 0x40, "warning": 0x30, "error": 0x10}
    if kind not in icons:
        raise ValueError('kind must be "info", "warning" or "error"')
    if os.name != "nt":
        print(f"{title or support.program_name()}: {text}")
        return
    import ctypes

    ctypes.windll.user32.MessageBoxW(None, text, title or support.program_name(), icons[kind] | 0x10000)


def ask_yes_no(question: str, title: Optional[str] = None) -> bool:
    """A Windows Yes/No question; True for Yes. Works with and without the launcher.

    Elsewhere than Windows it asks in the terminal; without one the answer is False.
    """
    if os.name != "nt":
        try:
            return input(f"{question} [y/N] ").strip().lower() in ("y", "yes")
        except (EOFError, RuntimeError):  # no input, or no stdin at all
            print()
            return False
    import ctypes

    answer = ctypes.windll.user32.MessageBoxW(None, question, title or support.program_name(), 0x04 | 0x20 | 0x10000)
    return answer == 6  # IDYES


@contextlib.contextmanager
def keep_awake(display: bool = False) -> Generator[None, None, None]:
    """Prevent automatic sleep during a block in a launched or compiled Windows app.

    Parameters
    ----------
    display
        Also keep the display on. By default only the system stays awake.

    Notes
    -----
    Enter and exit each block on the same thread. Overlapping blocks keep their
    combined requests until each ends. Without the launcher this has no effect.
    """
    if os.name != "nt" or (not _launched and _compiled_program() is None):
        yield
        return
    from pyapp.DONT_CHANGE.scripts.standalone.power import set_awake

    # Windows replaces the calling thread's flags. Count only successful requests.
    display_count = 1 if display else 0
    set_awake(True, _awake.display + display_count > 0)
    _awake.system += 1
    _awake.display += display_count
    try:
        yield
    finally:
        _awake.system -= 1
        _awake.display -= display_count
        set_awake(_awake.system > 0, _awake.display > 0)


def on_battery() -> bool:
    """Whether the computer runs on its battery now, e.g. to update a display less often.

    False without a battery, if Windows does not know, and elsewhere than Windows. Works with and
    without the launcher. It does not wait, so a timer can call it every few seconds.
    """
    from pyapp.DONT_CHANGE.scripts.standalone.power import on_battery as read_state

    return read_state()


def on_settings_changed(callback: Callable[[], None]) -> bool:
    """Run ``callback()`` (on a background thread) after the user saved the app's settings file.

    Watches the editable settings path selected at startup. If main.py imported settings, the
    module is reloaded first, so settings.x already has the new value. A
    file saved with a mistake prints the error and skips the callback. A GUI should hand the work to
    its own thread (Tkinter: root.after, Qt: a signal). False without a configured settings path.
    """
    path = _active_settings_path()
    if not path:
        return False

    def changed() -> None:
        try:
            support.reload_settings_module(Path(path))
        except Exception:
            traceback.print_exc()  # e.g. a syntax error while the file is being edited
            return
        callback()

    support.watch_file(Path(path), changed)
    return True


def report_error(error: Optional[BaseException] = None, note: str = "") -> Optional[str]:
    """Write a crash log for an error the app caught, and keep running; returns the file's path.

    Call it in an ``except`` block (``error`` defaults to the error being handled). The crash log
    looks like the launcher's own, with source lines and values, and lands in the crash log folder.
    In a compiled app the values are in a second file beside it. Without the launcher (or with crash
    logs turned off): None, nothing is written.
    """
    compiled = _compiled_program()
    if not _launched and compiled is None:
        return None
    if error is None:
        error = sys.exc_info()[1]
        if error is None:
            raise ValueError("report_error() needs an error, or must be called in an except block")
    if compiled is not None:
        import importlib

        # By name: only a compiled program has this package.
        saved = importlib.import_module("pyapp_build.app_logs").save_error(error, note)
        return str(saved) if saved is not None else None
    try:
        from pyapp.DONT_CHANGE.scripts.runtime import _pyapp as protocol
        from pyapp.DONT_CHANGE.scripts.runtime import process_exit

        report_file = support.FORWARD_DIR.parent / f"handled-{os.urandom(6).hex()}.json"
        report_file.parent.mkdir(parents=True, exist_ok=True)
        try:
            protocol.save_report(
                error,
                str(_launch.get("script") or sys.argv[0]),
                str(report_file),
                _launch.get("app_root"),
                _context_lines(),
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


def restart() -> None:
    """End this run and start the app again the same way (same shortcut, same kind of window).

    The new run keeps the caller's original launch arguments. Call from the main thread.
    Raises SystemExit(0) in Windows launcher runs and compiled EXEs.
    """
    if os.name != "nt":
        return
    if _launched:
        support.start_after_exit(
            str(_launch.get("launch_mode", "")), str(_launch.get("app_id", "")), _launch.get("extra_args", ())
        )
    else:
        compiled = _compiled_program()
        if compiled is None:
            return
        compiled.restart()
    raise SystemExit(0)


def install_packages(*names: str, scope: str = "project") -> bool:
    """Install requirements while the app runs. Return False without the launcher.

    Parameters
    ----------
    *names
        Requirements like "requests>=2". Local installs also accept wheel paths.
    scope
        "project" (default) changes developer_settings.py and uv.lock. "local"
        remembers requirements here only. "temporary" lasts until exact sync.

    Notes
    -----
    Run on a worker thread in a GUI. Local installs respect the project lock.
    With a read-only pyproject.toml source, project changes return False.
    Keep vendor wheels at their original paths for future environment rebuilds.
    """
    return _change_packages(names, add=True, scope=scope)


def add_packages(*names: str, permanent: bool = True, scope: Optional[str] = None) -> bool:
    """Install packages into the app's environment while it runs; True when they can be imported now.

    E.g. an optional feature that needs a large package: ``add_packages("torch")`` on first use.
    ``names`` are requirements like for the add dev tool: "requests", "numpy>=2".

    Alternatively, pass scope as for install_packages().

    permanent=True (default): recorded like the add dev tool does it, in developer_settings.py
    ("packages") and uv.lock, so every later start and sync keeps them. This changes the project's
    files, also on the PCs of the people using the app. If installing fails while recording worked
    (e.g. a dependency in use would need an upgrade), the next start installs them.

    permanent=False: installed into the environment only (uv pip install), not recorded. The next
    exact sync (the "sync" dev tool, a Python change, a rebuilt environment) removes them again.

    Runs uv, which can take a while and downloads from the package index: call it from a
    background thread in a GUI. uv's messages go to the log. Without the launcher: False.

    A program made with compile-app installs into %LOCALAPPDATA%\\<program_name>\\packages instead,
    whatever ``permanent`` and ``scope`` say, until delete_added_packages().
    """
    return _change_packages(names, add=True, scope=_package_scope(permanent, scope))


def can_add_packages() -> bool:
    """Whether add_packages() can work: under the launcher and in a program made with compile-app."""
    compiled = _compiled_packages()
    return _launched or (compiled is not None and compiled.available())


def added_packages_size() -> int:
    """Bytes used by the packages that a compiled program installed. Otherwise 0.

    For the text of a button that calls delete_added_packages().
    """
    compiled = _compiled_packages()
    return 0 if compiled is None else compiled.size()


def delete_added_packages() -> str:
    """Delete every package that a compiled program installed with add_packages().

    Returns
    -------
    str
        "deleted", or "next_start" when some are in use: the next start deletes them.
        "" when there are none, and always outside a compiled program.
    """
    compiled = _compiled_packages()
    return "" if compiled is None else compiled.delete()


def can_uninstall() -> bool:
    """Whether uninstall() can work: only in a Windows program made with compile-app."""
    return os.name == "nt" and _compiled_program() is not None


def uninstall(also: Sequence[Union[str, Path]] = ()) -> bool:
    """Ask whether to delete this compiled program, with a list of everything that goes.

    Parameters
    ----------
    also
        Files and folders of the app's own, such as its settings. Leave out what people created:
        only the launcher's files (packages, logs, licenses) are known to it.

    Returns
    -------
    bool
        True when the user agreed: close the app now. The files are deleted after it has ended.

    Raises
    ------
    ValueError
        When ``also`` names a folder that other programs use, such as Documents.

    Notes
    -----
    Everything goes to the Recycle Bin. A program in a folder stays: the user gets it shown.
    """
    compiled = _compiled_program()
    if compiled is None or os.name != "nt":
        return False
    if not compiled.uninstall([Path(place) for place in also]):
        return False
    from pyapp.DONT_CHANGE.scripts.desktop.win_notifications import unregister_app_ids

    with contextlib.suppress(OSError):
        unregister_app_ids([_compiled_notification_id(compiled)])
    return True


def remove_packages(*names: str, permanent: bool = True, scope: Optional[str] = None) -> bool:
    """Uninstall packages from the app's environment while it runs; True when it worked.

    Project removal returns False with a read-only pyproject.toml source.
    scope="local" forgets the requirement. The next exact sync removes unused
    packages safely, including dependencies. "project" and "temporary" correspond
    to permanent=True and False.

    permanent=True (default): also removed from developer_settings.py and uv.lock, like the remove
    dev tool. A package this run has imported stays installed (Windows keeps its files open) until
    the "sync" dev tool runs; the removal is still recorded and True is returned.

    permanent=False: only uninstalled (uv pip uninstall). A package recorded in uv.lock comes back
    with the next start. Refused (False) for a package this run has imported.

    Dependencies of a removed package stay installed until the next exact sync. Call it from a
    background thread in a GUI. Without the launcher: False.
    """
    return _change_packages(names, add=False, scope=_package_scope(permanent, scope))


def on_new_start(callback: Callable[[List[str], str], None]) -> bool:
    """Receive later starts of the app while it runs: ``callback(arguments, start_folder)``.

    With instance_policy = "focus" or "prevent", starting the app again (a shortcut, a batch entry
    point, a file opened with it) does not start a second copy: its arguments are passed to this
    one instead, e.g. a file to open. Works in folder launches and compiled Windows apps.
    The callback runs on a background thread; a GUI should hand the work to its own thread.
    """
    compiled = _compiled_program()
    folder = getattr(compiled, "FORWARD_FOLDER", None)
    if not _launched and folder is None:
        return False
    if folder is None:
        support.listen_for_starts(callback)
    else:
        support.listen_for_starts(callback, folder)
    return True


# ------------------------------------------------------------------ internal (used by the launcher)

# Set by scripts/runtime/script_wrapper.py before main.py runs; stays False/empty for ``python main.py``.
_launched = False
_launch: Dict[str, Any] = {}
_stop_callbacks: List[Callable[[], None]] = []
_stop_callback_lock = threading.RLock()


# --- Private helpers ---


class _AwakeRequests(threading.local):
    system: int = 0
    display: int = 0


_awake = _AwakeRequests()


def _context_lines() -> Tuple[int, int]:
    """Source lines shown before and after the failing line in a crash report (from the launcher)."""
    before, after = [*list(_launch.get("context_lines") or []), 3, 3][:2]
    return int(before), int(after)


def _package_scope(permanent: bool, scope: Optional[str]) -> str:
    if scope is None:
        return "project" if permanent else "temporary"
    if not permanent and scope != "temporary":
        raise ValueError("permanent=False conflicts with the requested package scope")
    return scope


def _change_packages(names: Tuple[str, ...], *, add: bool, scope: str) -> bool:
    """add_packages / remove_packages: check the names, then let the support module run uv."""
    if scope not in ("project", "local", "temporary"):
        raise ValueError("scope must be 'project', 'local' or 'temporary'")
    if not names or not all(isinstance(name, str) and name.strip() for name in names):
        raise ValueError("pass one or more package names, e.g. add_packages('requests')")
    if any(name.strip().startswith("-") for name in names):
        raise ValueError("package names cannot start with '-' (uv options are not accepted)")
    if not _launched:
        compiled = _compiled_packages()
        if compiled is None or not add:
            return False
        result = compiled.install([name.strip() for name in names])
        if result.output:
            print(result.output)
        return result.ok
    try:
        done = support.change_packages([name.strip() for name in names], add, scope)
    except Exception as error:
        print(f"pyapp_api: changing packages failed: {error}", file=sys.stderr)
        return False
    import importlib

    importlib.invalidate_caches()  # new packages can be imported right away
    return done


def _user_state_settings(mode: Optional[str], *, need_id: bool = True) -> Tuple[Optional[StatePaths], str]:
    """The profile locations and app version; no locations without user_state_id, unless ``need_id`` is off."""
    from pyapp.DONT_CHANGE.scripts.standalone.user_state import (
        PREFERRED_MODES,
        PROMPT_MODES,
        installed_directory,
        locations,
    )

    compiled = _compiled_program()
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
    from pyapp.DONT_CHANGE.scripts.config import app_version_text, settings

    s = settings()
    storage = ((_launch.get("data_mode") if _launched else "") or s.user_state_mode) if mode is None else mode
    pinned = _launch.get("data_folder") if _launched else ""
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


def _active_settings_path() -> str:
    compiled = _compiled_program()
    if compiled is not None:
        return str(compiled.SETTINGS_PATH)
    return os.environ.get("USER_SETTINGS_PATH", "") if _launched else ""


def _compiled_notification_id(compiled: Any) -> str:
    from uuid import NAMESPACE_URL, uuid5

    identity = compiled.INFO.get("user_state_id") or compiled.NAME.casefold()
    return f"PyApp.Compiled.{uuid5(NAMESPACE_URL, identity).hex}"


def _compiled_packages() -> Any:  # the module app_packages of this program's build
    """What installs packages in a program made with compile-app; None anywhere else."""
    if _compiled_program() is None:
        return None
    import importlib

    return importlib.import_module("pyapp_build.app_packages")


def _compiled_program() -> Any:  # the package of this program's build
    """The launcher's part of a program made with compile-app (build_parts.py); None anywhere else."""
    if _launched or not (getattr(sys, "frozen", False) or "__compiled__" in globals()):
        return None
    import importlib

    try:
        # By name: only a compiled program has this package.
        return importlib.import_module("pyapp_build")
    except ImportError:
        return None


def _open_page(page: str) -> bool:
    compiled = _compiled_program()
    try:
        return support.open_page(page) if compiled is None else support.open_address(compiled.INFO[page])
    except Exception:
        support.note_failure("open the page " + page)
        return False


def _run_stop_callbacks() -> None:
    """Called by the wrapper when the app was ended from outside; one failing callback does not skip the rest."""
    with _stop_callback_lock:
        while _stop_callbacks:
            callback = _stop_callbacks.pop(0)
            try:
                callback()
            except Exception:
                traceback.print_exc()
