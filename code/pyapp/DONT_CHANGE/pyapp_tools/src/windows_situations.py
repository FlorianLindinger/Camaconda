"""More situations for the disposable Windows guest, after windows_desktop.py. Never drive the host desktop.

What a person would otherwise check by hand: the shortcuts that open files, every kind of crash, links in
Windows Terminal, the app's own update notification, another screen scaling, notifications turned off, a new
Python version and the pinned taskbar icon.
"""

from __future__ import annotations

import ctypes
import json
import os
import shutil
import subprocess
import sys
import time
from ctypes import wintypes
from pathlib import Path
from typing import Callable, List, Tuple
from urllib.parse import unquote

import test_fresh_clone as fresh
from windows_desktop import (
    FAILED,
    TITLE,
    USER,
    _bounds,
    _capture,
    _close,
    _close_reports,
    _registered,
    _request,
    _tray_window,
    _visible_windows,
    capture_notification,
    controlled_example,
)
from windows_steps import Steps, end_browser

# A public app made from the template, with releases: its version 0.0.1 always has an update.
APP_WITH_RELEASES = "FlorianLindinger/Camaconda"
OTHER_PYTHON = "3.13"
WINDOW = "import tkinter\nroot = tkinter.Tk()\nroot.update()\n"
CRASHES = {
    "error": ("raise RuntimeError('probe error')\n", "probe error"),
    "hard crash": ("import os\nos.abort()\n", ""),
    "silent exit": ("import os\nos._exit(3)\n", ""),
}
WAITS_THEN_CRASHES = """import time
from pathlib import Path
folder = Path(__file__).parent
(folder / "ready").touch()
while not (folder / "go").exists():
    time.sleep(0.1)
raise RuntimeError("probe error")
"""


def exercise(project: Path, output: Path, steps: Steps) -> None:
    """Run every check; the last one moves the project folder."""
    if output != Path(r"\\VBOXSVR\PyAppOutput") or not Path(r"\\VBOXSVR\PyAppInput\launcher.zip").is_file():
        raise RuntimeError("The desktop check requires a disposable VirtualBox guest.")
    settings = project / "code/pyapp/developer_settings.py"
    script = project / "code/main.py"

    def run(name: str, check: Callable[[], None], configuration: str = "") -> None:
        def configured() -> None:
            with settings.open("ab") as stream:
                stream.write(b"\n" + configuration.encode())
            check()

        steps.run(name, configured)

    def change_python() -> None:
        _change_python(project, script)
        steps.use(project)  # the next check keeps the new version

    to_front = 'on_failure = ["to_front"]\n'
    run("opening-shortcuts", lambda: _opening_shortcuts(project))
    run("crashes", lambda: _crashes(project, script), to_front)
    run("minimized-crash", lambda: _crash_while_minimized(project, output, script), to_front)
    run(
        "terminal-links",
        lambda: _terminal_links(project, output, script),
        'on_failure = []\nuse_classic_terminal = False\ntraceback_link_editor = "vscode"\n',
    )
    run(
        "update-notification",
        lambda: _app_update(project, output, script),
        f'app_version = "0.0.1"\ngithub_repository = "{APP_WITH_RELEASES}"\n',
    )
    run("scaling", lambda: _other_scaling(project, output, script))
    run("notifications-off", lambda: _notifications_off(project, script))
    run("change-python", change_python)
    run("pinned-icon", lambda: _pinned_icon(project, output, settings, script))


# --- Private helpers ---


def _start(project: Path, kind: str = "") -> None:
    # Only the named shortcuts created in this guest by the tested Setup.
    os.startfile(project / (f"{TITLE} ({kind}).lnk" if kind else f"{TITLE}.lnk"))  # noqa: S606


def _stop(project: Path) -> None:
    _start(project, "STOP")
    if not fresh.wait_until(lambda: fresh.no_instance_left(project), 60):
        raise RuntimeError("Stop did not end the app.")


def _titled(wanted: Callable[[str], bool]) -> List[int]:
    return [window for window, title in _visible_windows() if wanted(title)]


def _wait_for_title(what: str, wanted: Callable[[str], bool], seconds: int = 60) -> int:
    if not fresh.wait_until(lambda: bool(_titled(wanted)), seconds):
        titles = [title for _, title in _visible_windows()]
        raise RuntimeError(f"No window for {what} within {seconds} s; windows: {titles!a}")
    return _titled(wanted)[0]


def _crash_logs(project: Path) -> List[Path]:
    logs = (project / "crash logs").glob("*.txt")
    return sorted(
        (path for path in logs if not path.stem.endswith("_variables")), key=lambda path: path.stat().st_mtime
    )


def _opening_shortcuts(project: Path) -> None:
    (project / "logs").mkdir(exist_ok=True)
    for kind, name in (("Settings", "settings.py"), ("Edit-Code", "main.py"), ("Logs", "logs")):
        _start(project, kind)
        _close(_wait_for_title(f"the {kind} shortcut", lambda title, name=name: title.lower().startswith(name)))
    print("PASS The Settings, Edit-Code and Logs shortcuts open their file or folder")


def _crashes(project: Path, script: Path) -> None:
    """Every kind of crash, with and without a window of the app, always without a terminal."""
    cases: List[Tuple[str, str, str]] = [("syntax error", "def broken(:\n", "SyntaxError")]
    for name, (code, expected) in CRASHES.items():
        cases += [(name, code, expected), (f"{name} with a window", WINDOW + code, expected)]
    for name, code, expected in cases:
        before = len(_crash_logs(project))
        script.write_text(code, encoding="utf-8")
        _start(project, "No-Terminal")
        _wait_for_title(f"the report of: {name}", lambda title: title == FAILED, 90)
        if not fresh.wait_until(lambda before=before: len(_crash_logs(project)) == before + 1, 30):
            raise RuntimeError(f"Expected one new crash log after: {name}.")
        if expected not in _crash_logs(project)[-1].read_text(encoding="utf-8"):
            raise RuntimeError(f"The crash log does not say what happened: {name}.")
        _close_reports()
    print(f"PASS Report and crash log after {len(cases)} kinds of crashes without a terminal")


def _crash_while_minimized(project: Path, output: Path, script: Path) -> None:
    script.write_text(WAITS_THEN_CRASHES, encoding="utf-8")
    ready, go = script.with_name("ready"), script.with_name("go")
    _start(project)
    if not fresh.wait_until(ready.exists, 90):
        raise RuntimeError("The app for the minimized crash did not start.")
    window = _wait_for_title("the terminal", lambda title: title == TITLE)
    USER.ShowWindow(window, 6)
    if not fresh.wait_until(lambda: bool(USER.IsIconic(window)), 10):
        raise RuntimeError("The terminal did not minimize.")
    go.touch()
    _wait_for_title("the crash", lambda title: title == FAILED)
    if not fresh.wait_until(lambda: not USER.IsIconic(window), 30):
        raise RuntimeError("The minimized terminal did not come back after a crash without any print.")
    _capture(project, output, "minimized-crash")
    _close_reports()
    ready.unlink()
    go.unlink()
    print("PASS A crash without prints brings the minimized terminal back")


def _terminal_links(project: Path, output: Path, script: Path) -> None:
    """Ctrl+click the code line and the crash log of a report in Windows Terminal."""
    if not shutil.which("wt.exe"):
        print("SKIP Links in Windows Terminal: it is not part of this Windows")
        return
    import winreg

    # A stand-in for VS Code that writes down the address Windows gives it.
    opened = project.parent / "opened.txt"
    command = f'cmd.exe /d /s /c "echo %1> "{opened}""'
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\Classes\vscode") as key:
        winreg.SetValueEx(key, "URL Protocol", 0, winreg.REG_SZ, "")
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\Classes\vscode\shell\open\command") as key:
        winreg.SetValueEx(key, "", 0, winreg.REG_SZ, command)
    script.write_text("\nraise RuntimeError('probe error')\n", encoding="utf-8")
    before = len(_crash_logs(project))
    _start(project)
    _wait_for_title("the crash in Windows Terminal", lambda title: FAILED in title, 90)
    if not fresh.wait_until(lambda: len(_crash_logs(project)) > before, 30):
        raise RuntimeError("No crash log from Windows Terminal.")
    _capture(project, output, "terminal-link", PROBE_TEXT="main.py:2")
    if not fresh.wait_until(lambda: opened.is_file() and bool(opened.stat().st_size), 30):
        raise RuntimeError("Ctrl+click did not open the editor address. Check terminal-link.png.")
    address = unquote(opened.read_text(encoding="utf-8", errors="replace").strip().strip('"'))
    # The temporary folder can have a short name such as JRGENT~1; the address has the long one.
    expected = f"vscode://file/{script.resolve().as_posix()}:2"
    if address != expected:
        raise RuntimeError(f"Windows Terminal opened {address!a}, expected {expected!a}.")
    print("PASS Windows Terminal opened the linked source line")
    log = _crash_logs(project)[-1]
    # The variables link shares the same prefix; click the actual log's filename suffix.
    _capture(project, output, "terminal-link", image_name="terminal-crash-log-link", PROBE_TEXT=log.name[-12:])
    _close(_wait_for_title("the crash log", lambda title: log.stem in title))
    _close_reports()
    print("PASS Links in Windows Terminal open the code line and the crash log")


def _app_update(project: Path, output: Path, script: Path) -> None:
    """The real newest release of a public app, announced once; the click opens its page."""
    page = f"https://github.com/{APP_WITH_RELEASES}/releases/"
    powershell = Path(os.environ["SYSTEMROOT"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    query = "(Get-CimInstance Win32_Process -Filter \"Name='msedge.exe'\").CommandLine"

    def opened() -> bool:
        # A new Edge has the address in its command line and can show its first-run screens instead of the
        # page. One that was already running shows it only in the title of its window.
        if _titled(lambda title: APP_WITH_RELEASES.split("/")[1] in title):
            return True
        # A fixed Windows tool and command.
        commands = subprocess.run([str(powershell), "-NoProfile", "-Command", query], capture_output=True, check=False)  # noqa: S603
        return page.encode() in commands.stdout

    script.write_text("import time\ntime.sleep(300)\n", encoding="utf-8")
    end_browser()
    _start(project, "No-Terminal")
    toasts = capture_notification(project, output, "update-notification", "is available")
    announced = [toast for toast in toasts if "is available" in "".join(toast.itertext())]
    if not announced:
        raise RuntimeError("Windows does not list the notification about the new version.")
    if announced[0].get("activationType") != "protocol" or not announced[0].get("launch", "").startswith(page):
        raise RuntimeError(f"The notification opens {announced[0].get('launch')!a} instead of the release page.")
    if not fresh.wait_until(opened, 90):
        raise RuntimeError("The notification links to the release page, but the click did not open it.")
    end_browser()
    _stop(project)
    print("PASS A newer release of the app is announced and the click opens its page")


def _open_example(project: Path, script: Path) -> int:
    """Start the example app; returns its window, not the launcher's start picture with the same title."""
    code = project / "code"
    for ticket in code.glob("*.started"):
        ticket.unlink()
    script.write_text(controlled_example(project), encoding="utf-8")
    _start(project, "No-Terminal")

    def windows() -> List[int]:
        apps = {int(ticket.stem) for ticket in code.glob("*.started")}
        return [window for window in _titled(lambda title: title == TITLE) if _process(window) in apps]

    if not fresh.wait_until(lambda: bool(windows()), 60):
        raise RuntimeError("The example app did not open.")
    time.sleep(1)  # the launcher places the window
    return windows()[0]


def _process(window: int) -> int:
    owner = wintypes.DWORD()
    USER.GetWindowThreadProcessId(window, ctypes.byref(owner))
    return owner.value


def _through_the_tray(project: Path, window: int, situation: str) -> None:
    """Hide the window into the tray and click the tray icon: it comes back at the same place."""
    before = _edges(window)
    _request(project / "code", "tray")
    if not fresh.wait_until(
        lambda: not USER.IsWindowVisible(window) and bool(_tray_window()) and _registered(_tray_window()), 15
    ):
        raise RuntimeError(f"The tray did not take the window {situation}.")
    USER.PostMessageW(_tray_window(), 0x8001, 1, 0x202)
    if not fresh.wait_until(lambda: bool(USER.IsWindowVisible(window)), 15):
        raise RuntimeError(f"The window did not come back from the tray {situation}.")
    if not _similar(before, _edges(window)):
        raise RuntimeError(f"The tray moved the window {situation}: {before} -> {_edges(window)}")


def _edges(window: int) -> Tuple[int, int, int, int]:
    rect = _bounds(window)
    return rect.left, rect.top, rect.right, rect.bottom


def _similar(first: Tuple[int, ...], second: Tuple[int, ...]) -> bool:
    return all(abs(a - b) <= 12 for a, b in zip(first, second))


def _other_scaling(project: Path, output: Path, script: Path) -> None:
    """Change the scaling while the app runs, then start it again with the new scaling."""
    size = USER.GetSystemMetrics(0), USER.GetSystemMetrics(1)
    if not _set_resolution(1600, 1200):  # Windows offers 150 % only on a large screen
        raise RuntimeError("This virtual screen has no 1600 x 1200 mode for the scaling test.")
    try:
        window = _open_example(project, script)
        USER.MoveWindow(window, 100, 120, 520, 400, True)
        _set_scaling(150)
        time.sleep(3)  # Windows tells every window
        if not USER.IsWindowVisible(window):
            raise RuntimeError("The window disappeared with the new scaling.")
        _through_the_tray(project, window, "after the scaling changed")
        _capture(project, output, "scaling-changed", window)
        before = _edges(window)
        _stop(project)
        window = _open_example(project, script)
        if not fresh.wait_until(lambda: _similar(before, _edges(window)), 10):
            raise RuntimeError(f"Placement at 150 % was not restored: {before} -> {_edges(window)}")
        _through_the_tray(project, window, "at 150 %")
        _capture(project, output, "scaling-restarted", window)
        _stop(project)
    finally:
        _set_scaling(100)
        _set_resolution(*size)
        time.sleep(3)
    print("PASS Another screen scaling keeps the window, its place and the tray icon")


def _set_resolution(width: int, height: int) -> bool:
    class Mode(ctypes.Structure):  # DEVMODEW
        _fields_ = [
            ("name", wintypes.WCHAR * 32),
            ("versions", wintypes.WORD * 2),
            ("size", wintypes.WORD),
            ("extra", wintypes.WORD),
            ("fields", wintypes.DWORD),
            ("position", wintypes.LONG * 2),
            ("orientation", wintypes.DWORD * 2),
            ("printer", ctypes.c_short * 5),
            ("form", wintypes.WCHAR * 32),
            ("pixels", wintypes.WORD),
            ("bits", wintypes.DWORD),
            ("width", wintypes.DWORD),
            ("height", wintypes.DWORD),
            ("rest", wintypes.DWORD * 10),
        ]

    mode = Mode()
    mode.size = ctypes.sizeof(Mode)
    number = 0
    while USER.EnumDisplaySettingsW(None, number, ctypes.byref(mode)):
        if (mode.width, mode.height, mode.bits) == (width, height, 32):
            changed = USER.ChangeDisplaySettingsW(ctypes.byref(mode), 0) == 0
            time.sleep(2)
            return changed
        number += 1
    return False


def _set_scaling(percent: int) -> None:
    """Choose the scaling as Settings does: a number of steps from the one that Windows recommends."""

    class Scaling(ctypes.Structure):  # DISPLAYCONFIG_DEVICE_INFO_HEADER and its data
        _fields_ = [
            ("type", ctypes.c_int),
            ("size", wintypes.UINT),
            ("adapter", wintypes.DWORD * 2),
            ("source", wintypes.UINT),
            ("steps", ctypes.c_int * 3),  # get: lowest, current, highest; set: the new one
        ]

    paths, modes = wintypes.UINT(), wintypes.UINT()
    USER.GetDisplayConfigBufferSizes(2, ctypes.byref(paths), ctypes.byref(modes))
    path = (wintypes.DWORD * (18 * paths.value))()  # DISPLAYCONFIG_PATH_INFO starts with adapter and source
    if USER.QueryDisplayConfig(
        2, ctypes.byref(paths), path, ctypes.byref(modes), (ctypes.c_byte * (64 * modes.value))(), None
    ):
        raise RuntimeError("Cannot read the display configuration.")
    request = Scaling(-3, ctypes.sizeof(Scaling))
    request.adapter[0], request.adapter[1], request.source = path[0], path[1], path[2]
    if USER.DisplayConfigGetDeviceInfo(ctypes.byref(request)):
        raise RuntimeError("Cannot read the screen scaling.")
    lowest, current, highest = request.steps
    scales = (100, 125, 150, 175, 200, 225, 250, 300, 350, 400, 450, 500)
    steps = lowest + scales.index(percent)  # the lowest is always 100 %
    print(f"Scaling steps {lowest} to {highest}, now {current}, wanted {steps} ({percent} %)")
    if steps > highest:
        raise RuntimeError(f"This screen does not offer {percent} %.")
    request.type, request.size = -4, ctypes.sizeof(Scaling) - 8  # one step instead of three
    request.steps[0] = steps
    if USER.DisplayConfigSetDeviceInfo(ctypes.byref(request)):
        raise RuntimeError(f"Windows did not accept {percent} % scaling.")


def _notifications_off(project: Path, script: Path) -> None:
    """With the app's notifications turned off, its tray icon works and the launcher says what blocks them."""
    problem = _notify(project)
    if problem:
        raise RuntimeError(f"A notification failed before the test: {problem}")
    _allow_notifications(project, 0)
    try:
        window = _open_example(project, script)
        _through_the_tray(project, window, "without notifications")
        _stop(project)
        # Windows can need a few notifications until it notices the changed switch.
        if not fresh.wait_until(lambda: "notification blocked" in _notify(project), 120):
            raise RuntimeError("The launcher does not report the blocked notification.")
    finally:
        _allow_notifications(project, 1)
    print("PASS With notifications turned off, the tray works and the launcher reports the blocked one")


def _notify(project: Path) -> str:
    """Show a notification of the app; returns the launcher's explanation if Windows blocks it.

    Waits longer than the end of a run does: Windows PowerShell takes about 10 seconds in a virtual machine.
    """
    code = (
        "import sys\n"
        "from pyapp.DONT_CHANGE.scripts.desktop import win_notifications\n"
        "win_notifications.WAIT_SECONDS = 90\n"
        "sys.stdout.reconfigure(encoding='utf-8')\n"
        "print(win_notifications.show('Test', 'Notification', sys.argv[1]) or '')\n"
    )
    result = subprocess.run(  # noqa: S603
        [sys.executable, "-B", "-c", code, _app_ids(project)[0]],
        cwd=project / "code",
        env=fresh.clean_environment(),
        capture_output=True,
        encoding="utf-8",
        timeout=120,
        check=False,
    )
    if result.returncode:
        raise RuntimeError(f"The notification helper failed: {result.stderr[-2000:]}")
    return result.stdout.strip()


def _allow_notifications(project: Path, value: int) -> None:
    """Turn the app's own switch in Settings > System > Notifications on (1) or off (0).

    Windows reads the main switch above it only at the next sign-in.
    """
    import winreg

    for app_id in _app_ids(project):
        folder = r"Software\Microsoft\Windows\CurrentVersion\Notifications\Settings" + "\\" + app_id
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, folder) as key:
            winreg.SetValueEx(key, "Enabled", 0, winreg.REG_DWORD, value)


def _app_ids(project: Path) -> List[str]:
    """The app IDs that Setup registered for notifications."""
    return json.loads((project / "code/pyapp/generated/registered_app_ids.json").read_text(encoding="utf-8"))


def _change_python(project: Path, script: Path) -> None:
    menu = project / "code/pyapp/Open Developer Tools Menu.cmd"
    result = subprocess.run(  # noqa: S603
        fresh.batch_command(menu, "change-python", OTHER_PYTHON),
        cwd=project,
        env=fresh.clean_environment(),
        input=b"1\r\n",  # switch and keep the package versions
        capture_output=True,
        timeout=600,
        check=False,
    )
    if result.returncode:
        raise RuntimeError(
            "change-python failed.\n" + (result.stdout + result.stderr).decode("utf-8", "replace")[-2000:]
        )
    version = script.with_name("version")
    script.write_text(
        "import sys\nfrom pathlib import Path\nimport idna\n"
        "text = f'{sys.version_info[0]}.{sys.version_info[1]} {idna.__version__}'\n"
        "Path(__file__).with_name('version').write_text(text)\n",
        encoding="utf-8",
    )
    _start(project)
    if not fresh.wait_until(version.is_file, 90) or not fresh.wait_until(lambda: fresh.no_instance_left(project), 60):
        raise RuntimeError("The app did not start after change-python.")
    if version.read_text(encoding="ascii") != f"{OTHER_PYTHON} 3.10":
        raise RuntimeError(f"Wrong Python or package after change-python: {version.read_text(encoding='ascii')}")
    print("PASS change-python switches and keeps the package versions")


def _pinned_icon(project: Path, output: Path, settings: Path, script: Path) -> None:
    """Pin the running app, crash it, move the folder and pin it again."""
    pins = Path(os.environ["APPDATA"]) / "Microsoft/Internet Explorer/Quick Launch/User Pinned/TaskBar"
    with settings.open("a", encoding="utf-8") as stream:
        stream.write('\non_failure = ["to_front"]\n')
    script.write_text(WAITS_THEN_CRASHES, encoding="utf-8")

    def pin_and_crash(folder: Path) -> None:
        ready, go = (folder / "code" / name for name in ("ready", "go"))
        before = set(pins.glob("*.lnk"))
        _start(folder)
        if not fresh.wait_until(ready.exists, 90):
            raise RuntimeError("The app to pin did not start.")
        _capture(folder, output, "pin")
        if not fresh.wait_until(lambda: len(set(pins.glob("*.lnk")) - before) == 1, 20):
            raise RuntimeError("Windows did not pin the app to the taskbar.")
        go.touch()
        _wait_for_title("the crash of the pinned app", lambda title: title == FAILED)
        # Fails unless exactly one taskbar button has the shortcut's identity.
        _capture(folder, output, "pinned-crash")
        _close_reports()
        ready.unlink()
        go.unlink()

    pin_and_crash(project)
    moved = project.with_name("Moved again")
    if not fresh.move_when_free(project, moved):
        raise RuntimeError("The project folder is still in use.")
    setup = moved / fresh.SETUP_FILE
    if not fresh.run_quietly(
        fresh.batch_command(setup), fresh.clean_environment(), moved, output / "setup-after-move.log", 600
    ):
        raise RuntimeError("Setup failed after moving the folder. See setup-after-move.log.")
    pin_and_crash(moved)
    print("PASS A crash stays on the pinned icon, also when pinned again after a move")
