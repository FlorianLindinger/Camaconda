"""Interactive checks for the disposable Windows guest. Never drive the host desktop."""

from __future__ import annotations

import ctypes
import http.server
import json
import os
import shutil
import statistics
import subprocess
import threading
import time
import zipfile
from ctypes import wintypes
from pathlib import Path
from typing import TYPE_CHECKING, Dict, List, Optional, Set, Tuple
from urllib.parse import urlsplit
from urllib.request import url2pathname
from xml.etree import ElementTree as ET

import test_fresh_clone as fresh

if TYPE_CHECKING:
    from windows_steps import Steps

TITLE = "PyApp-Template"
FAILED = f"[Failure] {TITLE}"
USER = ctypes.windll.user32
USER.FindWindowW.restype = wintypes.HWND
USER.FindWindowExW.argtypes = [wintypes.HWND, wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR]
USER.FindWindowExW.restype = wintypes.HWND
USER.WindowFromPoint.argtypes = [wintypes.POINT]
USER.WindowFromPoint.restype = wintypes.HWND
KERNEL = ctypes.WinDLL("kernel32", use_last_error=True)
KERNEL.OpenProcess.restype = ctypes.c_void_p
# Inject only the test controls. Leave the actual example buttons and launcher window hooks intact.
CONTROLS = """
    import os
    import subprocess
    import sys
    from pathlib import Path
    folder = Path(__file__).parent
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)"], creationflags=subprocess.CREATE_NO_WINDOW)
    ticket = folder / f"{os.getpid()}.started"
    ticket.with_suffix(".tmp").write_text(str(child.pid), encoding="ascii")
    ticket.with_suffix(".tmp").replace(ticket)
    def poll():
        request = folder / "request"
        action = ""
        try:
            if request.exists():
                action = request.read_text(encoding="ascii")
                request.unlink()
        except OSError as error:  # e.g. a virus scanner reads the new file: the next poll tries again
            action = ""
            with (folder / "desktop probe.txt").open("a", encoding="utf-8") as report:
                report.write(f"request: {error!r}\\n")
        if action:
            if action == "tray":
                done = pyapp_api.minimize_to_tray(False)
                with (folder / "desktop probe.txt").open("a", encoding="utf-8") as report:
                    report.write(f"minimize_to_tray: {done}\\n")
            if action == "notify":
                ok = pyapp_api.notify("PyApp desktop probe", "Notification check", via="tray")
                (folder / "notification").write_text(str(ok), encoding="ascii")
        root.after(100, poll)
    poll()
    root.mainloop()
"""


def exercise(project: Path, output: Path, steps: Steps) -> None:
    """Drive the example window, real shortcuts, instance dialogs and browser input."""
    if output != Path(r"\\VBOXSVR\PyAppOutput") or not Path(r"\\VBOXSVR\PyAppInput\launcher.zip").is_file():
        raise RuntimeError("The desktop check requires a disposable VirtualBox guest.")
    code = project / "code"
    settings = code / "pyapp/developer_settings.py"
    original = settings.read_text(encoding="utf-8")
    script = code / "main.py"

    def policy(name: str) -> None:
        script.write_text(controlled_example(project), encoding="utf-8")
        settings.write_text(
            original + f'\napp_window_always_on_top = True\ninstance_policy = "{name}"\n', encoding="utf-8"
        )

    def start(kind: str = "No-Terminal") -> None:
        # Only the named shortcuts created in this guest by the tested Setup.
        os.startfile(project / f"{TITLE} ({kind}).lnk")  # noqa: S606

    def tickets() -> List[Path]:
        return sorted(code.glob("*.started"))

    def wait_for_count(count: int) -> None:
        if not fresh.wait_until(lambda: len(tickets()) == count, 60):
            raise RuntimeError(f"Expected {count} starts, saw {len(tickets())}.")

    def stop() -> None:
        start("STOP")
        for ticket in tickets():
            for pid in (int(ticket.stem), int(ticket.read_text(encoding="ascii"))):
                _wait_for_exit(pid)
            ticket.unlink()
        if not fresh.wait_until(lambda: fresh.no_instance_left(project) and not _tray_window(), 30):
            raise RuntimeError("Orphan launcher registration or tray window.")

    def window_and_tray() -> None:
        samples: List[float] = []
        policy("allow")
        for run in range(4):
            started = time.monotonic()
            start()
            wait_for_count(1)
            pid = int(tickets()[0].stem)
            window = _wait_for_window(pid)
            if run:
                samples.append(time.monotonic() - started)
                if not fresh.wait_until(lambda window=window: _at_position(window, 100, 120), 5):
                    rect = _bounds(window)
                    saved = project / "code/pyapp/generated/app_window_placement.json"
                    placement = saved.read_text(encoding="utf-8") if saved.is_file() else "(missing)"
                    raise RuntimeError(f"Window placement was not restored: {rect.left}, {rect.top}; saved {placement}")
            if not USER.SendMessageW(window, 0x7F, 1, 0) or not USER.GetWindowLongW(window, -20) & 8:
                raise RuntimeError("Expected a window icon and WS_EX_TOPMOST.")
            USER.MoveWindow(window, 100, 120, 420, 300, True)
            if run == 0:
                _check_process_name(pid)
                _check_icon(project, window)
                _capture(project, output, "example", window)
                for topmost in (0, 8):  # off and on again, as the choice outlasts this run
                    _capture(project, output, "jump-list", window)
                    if not fresh.wait_until(
                        lambda window=window, topmost=topmost: USER.GetWindowLongW(window, -20) & 8 == topmost, 20
                    ):
                        raise RuntimeError("The jump list entry did not switch Always on top.")
                print("PASS Jump list entry clicked in the taskbar menu")
                USER.ShowWindow(window, 6)
                if not fresh.wait_until(lambda window=window: bool(USER.IsIconic(window)), 5):
                    raise RuntimeError("Minimize failed.")
                USER.ShowWindow(window, 9)
                if not fresh.wait_until(lambda window=window: not USER.IsIconic(window), 5):
                    raise RuntimeError("Restore failed.")
                _tray_cycles(project, output, window, pid)
                _restart_explorer(code, window)
                _request(code, "notify")
                response = code / "notification"
                if not fresh.wait_until(response.exists, 10) or response.read_text(encoding="ascii") != "True":
                    raise RuntimeError("Windows rejected the notification.")
                _capture(project, output, "notification", window)
            stop()
        metrics = {"median": statistics.median(samples), "seconds": samples}
        print("PASS Window title, icon, placement, topmost, tray, Stop and child cleanup", metrics)
        (output / "startup.json").write_text(json.dumps(metrics), encoding="utf-8")

    def instances() -> None:
        policy("allow")
        start()
        start()
        wait_for_count(2)
        stop()
        start()
        wait_for_count(1)
        first = tickets()[0]
        hwnd = _wait_for_window(int(first.stem))
        for mode in ("prevent", "ask"):
            policy(mode)
            start()
            dialog, buttons = _wait_for_dialog_buttons(mode)
            _capture(project, output, mode, dialog)
            if mode == "prevent":
                _click_dialog_button(buttons[-1])  # one real click, on Close
            else:
                _press_dialog_button(buttons[-1])  # Cancel
            if not fresh.wait_until(lambda dialog=dialog: not USER.IsWindow(dialog), 10):
                raise RuntimeError(f"The {mode} dialog did not close.")
            if len(tickets()) != 1 or not USER.IsWindow(hwnd):
                raise RuntimeError(f"{mode} did not keep the original instance.")
            _request(code, "tray")
            if not fresh.wait_until(lambda: not USER.IsWindowVisible(hwnd), 10):
                raise RuntimeError("The tray did not hide the window.")
            start()
            _, buttons = _wait_for_dialog_buttons(mode)
            _press_dialog_button(buttons[0])  # Show the running app
            if not fresh.wait_until(lambda: bool(USER.IsWindowVisible(hwnd)), 10) or len(tickets()) != 1:
                raise RuntimeError(f"{mode} did not bring the window back from the system tray.")
        policy("focus")
        USER.ShowWindow(hwnd, 6)
        start()
        if not fresh.wait_until(lambda: not USER.IsIconic(hwnd), 30) or len(tickets()) != 1:
            raise RuntimeError("Focus did not restore the running instance.")
        policy("replace")
        start()
        wait_for_count(2)
        _wait_for_exit(int(first.stem))
        _wait_for_exit(int(first.read_text(encoding="ascii")))
        first.unlink()
        stop()
        print("PASS Concurrent starts and allow, prevent, ask, focus, replace")

    def browser() -> None:
        policy("allow")
        exercise_browser(project, output)

    def notification_buttons() -> None:
        script.write_text('print("probe log")\nraise RuntimeError("probe crash")\n', encoding="utf-8")
        settings.write_text(original + '\non_failure = ["sound", "to_front", "notify"]\n', encoding="utf-8")
        # Starts the app, saves what Windows got from it and clicks "Open log" in its notification.
        toasts = capture_notification(project, output, "log-button")
        links = {
            action.get("content"): action.get("arguments", "") for toast in toasts for action in toast.iter("action")
        }
        newest: Dict[str, Path] = {}
        for label, folder in (("Open crash log", "crash logs"), ("Open log", "logs")):
            logs = [path for path in (project / folder).glob("*.txt") if not path.stem.endswith("_variables")]
            newest[label] = max(logs, key=lambda path: path.stat().st_mtime)
            target = Path(url2pathname(urlsplit(links.get(label, "")).path))
            if not target.is_file() or not target.samefile(newest[label]):
                raise RuntimeError(f"{label} links to {links.get(label)!a}, expected {newest[label].name!a}.")
        name = newest["Open log"].stem
        if not fresh.wait_until(lambda: any(name in title for title in _window_titles()), 30):
            raise RuntimeError(f"The click did not open {name!a}, but its link is right; windows: {_window_titles()!a}")
        _close_reports()
        print("PASS Notification buttons link to the crash log and the log; a click opens the log")

    steps.run("window-and-tray", window_and_tray)
    steps.run("instances", instances)
    # Before the browser terminal, whose start has a time limit: Edge's first start on a PC can be slow.
    steps.run("download", lambda: _downloaded_template(project.parent.resolve(), output))
    steps.run("browser", browser)
    steps.run("notification-buttons", notification_buttons)


def _check_process_name(pid: int) -> None:
    """Task Manager's Details tab must show the app's name; tasklist reads the same one."""
    tasklist = Path(os.environ["SYSTEMROOT"], "System32", "tasklist.exe")
    # A fixed Windows tool, asked about the app's own process.
    listed = subprocess.run(  # noqa: S603
        [str(tasklist), "/fi", f"PID eq {pid}", "/fo", "csv", "/nh"], capture_output=True, text=True, check=True
    ).stdout
    if not listed.lstrip().startswith(f'"{TITLE}.exe"'):
        raise RuntimeError(f"The app's process does not have its name: {listed.strip()!a}")
    print("PASS Task Manager shows the app's name")


def controlled_example(project: Path) -> str:
    """The template's example app, which also does what _request asks for."""
    demo = (project / "code/pyapp/DONT_CHANGE/data/project_files/code/main.py").read_text(encoding="utf-8")
    if demo.count("    root.mainloop()") != 1:
        raise RuntimeError("Update the guest probe for the example's new event loop.")
    return demo.replace("    root.mainloop()", CONTROLS)


def exercise_browser(project: Path, output: Path, *, stop: bool = False) -> None:
    """Send keyboard input through the Browser shortcut, optionally ending a live run with Stop."""
    from pyapp.DONT_CHANGE import pyapp_settings as paths

    code = project / "code"
    script = code / "main.py"
    reply = code / "reply"
    original_script = script.read_bytes()
    script.write_text(
        'import json, os, time\nfrom pathlib import Path\nanswer = input("Enter test number: ")\n'
        'reply = Path(__file__).with_name("reply")\n'
        'reply.with_suffix(".tmp").write_text(json.dumps({"answer": answer, "pid": os.getpid()}), encoding="ascii")\n'
        'reply.with_suffix(".tmp").replace(reply)\n' + ("time.sleep(300)\n" if stop else ""),
        encoding="utf-8",
    )
    runs = Path(paths.RUNS_DIR)
    runs.mkdir(parents=True, exist_ok=True)
    previous = set(runs.iterdir())
    reply.unlink(missing_ok=True)
    # Edge's first-run overlay accepts the keystrokes while the terminal behind it is already connected.
    browser = guest_browser()
    if browser:
        print("Using a disposable Edge profile for the browser shortcut")
        os.environ["BROWSER"] = browser
    try:
        os.startfile(project / f"{TITLE} (Browser).lnk")  # noqa: S606 - guest fixture shortcut
    finally:
        if browser:
            del os.environ["BROWSER"]
    # The watchdog can wait up to 120 s for the browser before registering the instance.
    # Wait for the wrapper's input() event so keystrokes cannot precede the prompt.
    try:
        if not fresh.wait_until(lambda: browser_waiting(runs, previous, paths.BROWSER_UI_FILE_NAME), 150):
            raise RuntimeError("Browser terminal did not reach input(). Check the guest desktop and browser-runs.")
        _capture(project, output, "browser")
        if not fresh.wait_until(reply.is_file, 30):
            raise RuntimeError("Browser input did not reach Python. Check browser.png for first-run or focus prompts.")
        answer = json.loads(reply.read_text(encoding="ascii"))
        if answer["answer"] != "4826":
            raise RuntimeError(f"The app received {answer['answer']!r} from the browser, expected '4826'.")
        if stop:
            (run,) = set(runs.iterdir()) - previous
            config = json.loads((run / paths.BROWSER_CONFIG_FILE_NAME).read_text(encoding="utf-8"))
            host_pid = _browser_host_pid(int(config["port"]))
            os.startfile(project / f"{TITLE} (STOP).lnk")  # noqa: S606 - guest fixture shortcut
            _wait_for_exit(int(answer["pid"]))
            _wait_for_exit(host_pid)
        if not fresh.wait_until(lambda: fresh.no_instance_left(project), 30):
            raise RuntimeError("Browser launcher did not exit.")
    except Exception:
        _keep_runs(runs, previous, output)
        raise
    finally:
        script.write_bytes(original_script)
    outcome = "Stop closed the app and browser host" if stop else "app exited normally"
    print(f"PASS Browser shortcut, keyboard input, {outcome}")


def _browser_host_pid(port: int) -> int:
    """Read the PID serving the browser run on its loopback port before Stop."""
    powershell = Path(os.environ["SYSTEMROOT"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    command = (
        f"(Get-NetTCPConnection -LocalAddress 127.0.0.1 -LocalPort {port} "
        "-State Listen -ErrorAction Stop).OwningProcess"
    )
    result = subprocess.run(  # noqa: S603 - fixed Windows command and an integer port
        [str(powershell), "-NoProfile", "-NonInteractive", "-Command", command],
        capture_output=True,
        text=True,
        timeout=30,
        check=True,
    )
    return int(result.stdout.strip())


def guest_browser() -> str:
    """Select a fresh profile only for Edge in the disposable Windows guest."""
    import winreg

    if os.environ.get("BROWSER"):
        return ""
    choice = r"Software\Microsoft\Windows\Shell\Associations\UrlAssociations\http\UserChoice"
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, choice) as key:
            if winreg.QueryValueEx(key, "ProgId")[0] != "MSEdgeHTM":
                return ""
    except FileNotFoundError:
        pass  # A fresh Windows 11 account defaults to Edge.
    edge = _edge()
    if not edge:
        return ""
    profile = Path(os.environ["TEMP"]) / "PyApp test/Edge"
    # webbrowser.get splits the command with shlex. A trailing & launches asynchronously.
    return (
        f'"{edge.as_posix()}" --no-first-run --no-default-browser-check '
        f'--user-data-dir="{profile.as_posix()}" --app=%s &'
    )


def browser_waiting(runs: Path, previous: Set[Path], filename: str) -> bool:
    """Check only the new browser run, ignoring incomplete writes to its UI stream."""
    for folder in set(runs.iterdir()) - previous:
        try:
            lines = (folder / filename).read_bytes().splitlines()
        except OSError:
            continue
        for line in lines:
            try:
                request = json.loads(line)
            except ValueError:
                continue
            if isinstance(request, dict) and request.get("input") is True:
                return True
    return False


def capture_notification(project: Path, output: Path, action: str, text: str = "") -> List[ET.Element]:
    """Save a screenshot of the app's notification and what Windows got for it, then click it; returns the latter."""
    # SPI_SETMESSAGEDURATION: finding a notification can take longer than the 5 s it usually stays.
    if not USER.SystemParametersInfoW(0x2017, 0, ctypes.c_void_p(30), 3):
        raise ctypes.WinError()
    app_ids = json.loads((project / "code/pyapp/generated/registered_app_ids.json").read_text(encoding="utf-8"))
    saved = output / f"{action}.xml"
    values = {"PROBE_NOTIFICATIONS": str(saved), "PROBE_APP_IDS": "|".join(app_ids), "PROBE_TEXT": text}
    _capture(project, output, action, 0, image_name="", **values)
    return list(ET.fromstring(saved.read_text(encoding="utf-8")))  # noqa: S314 - the launcher's own notification


def restart_explorer() -> None:
    """End Windows Explorer and wait for the new taskbar."""
    taskbar = USER.FindWindowW("Shell_TrayWnd", None)
    system = Path(os.environ["SYSTEMROOT"])
    subprocess.run([str(system / "System32/taskkill.exe"), "/f", "/im", "explorer.exe"], check=False)  # noqa: S603

    def restarted() -> bool:
        return USER.FindWindowW("Shell_TrayWnd", None) not in (None, taskbar)

    if not fresh.wait_until(restarted, 10):  # Windows often starts it again by itself
        subprocess.Popen([str(system / "explorer.exe")])  # noqa: S603
    if not fresh.wait_until(restarted, 60):
        raise RuntimeError("Explorer did not restart.")


def answer_package_recovery(project: Path, output: Path) -> None:
    """Answer the failure console in the disposable guest and capture the recovery menu."""
    _capture(project, output, "package-recovery")


# --- Private helpers ---


def _edge() -> Optional[Path]:
    for variable in ("ProgramFiles(x86)", "ProgramFiles"):
        if variable in os.environ:
            edge = Path(os.environ[variable]) / "Microsoft/Edge/Application/msedge.exe"
            if edge.is_file():
                return edge
    return None


def _downloaded_template(work: Path, output: Path) -> None:
    """A new user's first steps: download the template in Edge, extract it, double-click Setup, start the app."""
    from pyapp.DONT_CHANGE.scripts.desktop.download_mark import STREAM, marked_candidates

    def marked(path: object) -> bool:
        return Path(f"{path}{STREAM}").is_file()

    edge = _edge()
    if not edge:
        raise RuntimeError("Microsoft Edge is missing in the guest.")
    served = Path(__file__).with_name("template.zip")
    archive = Path.home() / "Downloads/PyApp-Template-main.zip"
    archive.unlink(missing_ok=True)

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.send_response(200)
            self.send_header("Content-Type", "application/zip")
            self.send_header("Content-Length", str(served.stat().st_size))
            self.end_headers()
            self.wfile.write(served.read_bytes())

    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        # A new profile in the disposable guest; Edge downloads the ZIP from this test's own local server.
        browser = subprocess.Popen(  # noqa: S603
            [
                str(edge),
                "--no-first-run",
                "--no-default-browser-check",
                f"--user-data-dir={work / 'Edge download'}",
                f"http://127.0.0.1:{server.server_port}/{archive.name}",
            ]
        )
        # Edge adds the mark about a second after the file has its final name.
        arrived = fresh.wait_until(lambda: archive.is_file() and marked(archive), 90)
        _capture(work, output, "download")
        server.shutdown()
        browser.terminate()
    if not arrived:
        raise RuntimeError("Edge did not save the template ZIP with a download mark. Check download.png.")
    if archive.read_bytes() != served.read_bytes():
        raise RuntimeError("The downloaded ZIP differs.")
    target = work / "Download"
    target.mkdir()
    _capture(target, output, "extract", PROBE_ARCHIVE=str(archive))
    with zipfile.ZipFile(archive) as bundle:
        names = bundle.namelist()
    if not fresh.wait_until(lambda: all((target / name).is_file() for name in names), 60):
        raise RuntimeError("Explorer did not extract every file.")
    project = target / "PyApp-Template-main"
    setup = project / fresh.SETUP_FILE
    if not marked(setup):
        raise RuntimeError("Explorer did not pass the download mark on to Setup.")
    print("PASS Edge download and Explorer extraction keep the download mark")
    before = _dialogs()
    # Opens like a double-click, including Windows' warning for a marked script.
    subprocess.Popen([str(Path(os.environ["SYSTEMROOT"]) / "explorer.exe"), str(setup)])  # noqa: S603
    if not fresh.wait_until(lambda: bool(_dialogs() - before), 30):
        raise RuntimeError("Windows did not ask before running the downloaded Setup.")
    (warning,) = _dialogs() - before
    _capture(work, output, "security-warning")
    _click_dialog_button(min(_visible_buttons(warning), key=lambda button: _bounds(button).left))  # Run
    shortcut = project / f"{TITLE} (No-Terminal).lnk"
    if not fresh.wait_until(
        lambda: shortcut.is_file() and not any(marked(path) for path in marked_candidates(project)), 600
    ):
        raise RuntimeError("Setup from the downloaded ZIP did not finish or left download marks.")
    if (project / ".github/CONTRIBUTING.md").exists():
        raise RuntimeError("Setup kept the template's own CONTRIBUTING.md.")
    _capture(work, output, "downloaded-setup")
    # The shortcut that Setup has just created in this guest.
    os.startfile(shortcut)  # noqa: S606
    if not fresh.wait_until(lambda: bool(USER.FindWindowW("TkTopLevel", TITLE)), 120):
        raise RuntimeError("The downloaded template did not start.")
    _capture(work, output, "downloaded-app")
    os.startfile(project / f"{TITLE} (STOP).lnk")  # noqa: S606
    if not fresh.wait_until(lambda: fresh.no_instance_left(project), 60):
        raise RuntimeError("The downloaded template did not stop.")
    print("PASS Setup by double-click removes the download marks; the app starts and stops")


def _restart_explorer(code: Path, window: int) -> None:
    """End Explorer while the app is only in the tray: the window must come back, as its icon is lost."""

    def hide() -> None:
        _request(code, "tray")
        if not fresh.wait_until(
            lambda: not USER.IsWindowVisible(window) and bool(_tray_window()) and _registered(_tray_window()), 10
        ):
            raise RuntimeError("The tray did not hide the window.")

    hide()
    restart_explorer()
    if not fresh.wait_until(lambda: bool(USER.IsWindowVisible(window)), 30):
        raise RuntimeError("The window stayed hidden after Explorer restarted.")
    if _tray_window() and _registered(_tray_window()):
        raise RuntimeError("The visible window still has a tray icon after Explorer restarted.")
    hide()  # the new taskbar takes the icon too
    USER.PostMessageW(_tray_window(), 0x8001, 1, 0x202)
    if not fresh.wait_until(lambda: bool(USER.IsWindowVisible(window)), 10):
        raise RuntimeError("Tray restore failed after Explorer restarted.")
    print("PASS Explorer restart brings a hidden window back")


def _window_titles() -> List[str]:
    return [title for _, title in _visible_windows()]


def _close(window: int) -> None:
    USER.PostMessageW(window, 0x10, 0, 0)
    if not fresh.wait_until(lambda: not USER.IsWindow(window) or not USER.IsWindowVisible(window), 20):
        raise RuntimeError("A window opened by a check did not close.")


def _close_reports() -> None:
    # Not with Stop: the crashed app has already ended, so a slow Stop would end the next one instead.
    for window, title in _visible_windows():
        if FAILED in title:
            _close(window)


def _visible_windows() -> List[Tuple[int, str]]:
    found: List[Tuple[int, str]] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def visit(hwnd: int, _param: int) -> bool:
        title = ctypes.create_unicode_buffer(512)
        if USER.IsWindowVisible(hwnd) and USER.GetWindowTextW(hwnd, title, len(title)):
            found.append((hwnd, title.value))
        return True

    USER.EnumWindows(visit, 0)
    return found


def _dialogs() -> Set[int]:
    """Visible dialogs with at least two buttons."""
    found: Set[int] = set()
    dialog = USER.FindWindowExW(None, None, "#32770", None)
    while dialog:
        if USER.IsWindowVisible(dialog) and len(_visible_buttons(dialog)) >= 2:
            found.add(dialog)
        dialog = USER.FindWindowExW(None, dialog, "#32770", None)
    return found


def _check_icon(project: Path, window: int) -> None:
    from pyapp.DONT_CHANGE.scripts.desktop import app_window_settings as icons

    expected = icons._load_icon(str(project / "code/pyapp/icons/icon.ico"), 11, 12)
    try:
        pixels = icons._render(expected)
        if not pixels or not fresh.wait_until(lambda: icons._render(icons._window_icon(window)) == pixels, 5):
            raise RuntimeError("The live window icon differs from icon.ico.")
    finally:
        USER.DestroyIcon(expected)


def _keep_runs(runs: Path, previous: Set[Path], output: Path) -> None:
    """Copy the runs a failed check started (UI stream, logs) to output/browser-runs as evidence."""
    for folder in set(runs.iterdir()) - previous:
        try:
            shutil.copytree(folder, output / "browser-runs" / folder.name)
        except OSError as error:  # files still open in the guest; keep what could be copied
            print(f"Could not copy all of {folder.name}: {error}")


def _capture(project: Path, output: Path, action: str, window: int = 0, *, image_name: str = "", **values: str) -> None:
    env = dict(
        os.environ,
        PROBE_PROJECT=str(project),
        PROBE_IMAGE=str(output / ((image_name or action) + ".png")),
        PROBE_WINDOW=str(window),
        PROBE_ACTION=action,
        PROBE_TASKBAR=str(USER.FindWindowW("Shell_TrayWnd", None)),
        **values,
    )
    script = Path(__file__).with_name("windows_ui.ps1").read_text(encoding="utf-8")
    # The recovery menu and browser can each take 90 s to appear, plus PowerShell startup and capture.
    slow = ("package-recovery", "browser", "extract", "log-button", "update-notification")
    timeout = 150 if action in slow else 60
    print(f"Waiting for {image_name or action} in the guest (up to {timeout} s)")
    try:
        # Trusted guest-side script and fixed actions. No project paths interpolated as commands.
        subprocess.run(  # noqa: S603
            [
                str(Path(os.environ["SYSTEMROOT"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"),
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                script,
            ],
            env=env,
            timeout=timeout,
            check=True,
        )
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"Guest UI check {action} timed out after {timeout} s.") from None
    except subprocess.CalledProcessError as error:
        raise RuntimeError(f"Guest UI check {action} failed (PowerShell exit {error.returncode}).") from None


def _request(code: Path, action: str) -> None:
    temporary = code / "command.tmp"
    temporary.write_text(action, encoding="ascii")
    temporary.replace(code / "request")


def _wait_for_exit(pid: int) -> None:
    handle = KERNEL.OpenProcess(0x100000, False, pid)
    if not handle and ctypes.get_last_error() != 87:  # ERROR_INVALID_PARAMETER means the PID has gone
        raise ctypes.WinError(ctypes.get_last_error())
    if handle:
        try:
            if KERNEL.WaitForSingleObject(ctypes.c_void_p(handle), 30000) != 0:
                raise RuntimeError(f"Process {pid} survived Stop.")
        finally:
            KERNEL.CloseHandle(ctypes.c_void_p(handle))


def _bounds(window: int) -> wintypes.RECT:
    rect = wintypes.RECT()
    if not USER.GetWindowRect(window, ctypes.byref(rect)):
        raise ctypes.WinError()
    return rect


def _wait_for_dialog_buttons(mode: str) -> Tuple[int, List[int]]:
    """The instance dialog and its buttons from top to bottom."""
    # Prevent offers Show and Close; ask offers Show, Open another, Restart and Cancel. Look for actual
    # visible controls because the desktop can expose multiple native dialogs with the same title.
    expected = 2 if mode == "prevent" else 4
    deadline = time.monotonic() + 30
    seen = "no dialog"
    while time.monotonic() < deadline:
        dialog = USER.FindWindowExW(None, None, "#32770", TITLE)
        while dialog:
            buttons = _visible_buttons(dialog)
            if USER.IsWindowVisible(dialog) and len(buttons) == expected:
                return dialog, sorted(buttons, key=lambda hwnd: _bounds(hwnd).top)
            if USER.IsWindowVisible(dialog):
                seen = f"a dialog with {len(buttons)} buttons"
            dialog = USER.FindWindowExW(None, dialog, "#32770", TITLE)
        time.sleep(0.1)
    # Which of the two it was tells a slow start from a policy offering other choices.
    raise RuntimeError(f"Missing visible buttons in the {mode} dialog: found {seen}, expected {expected} buttons.")


def _visible_buttons(dialog: int) -> List[int]:
    # A task dialog nests its buttons several windows deep.
    found: List[int] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def visit(hwnd: int, _param: int) -> bool:
        name = ctypes.create_unicode_buffer(16)
        USER.GetClassNameW(hwnd, name, len(name))
        if name.value == "Button" and USER.IsWindowVisible(hwnd):
            found.append(hwnd)
        return True

    USER.EnumChildWindows(wintypes.HWND(dialog), visit, 0)
    return found


def _click_dialog_button(button: int) -> None:
    rect = _bounds(button)
    point = wintypes.POINT((rect.left + rect.right) // 2, (rect.top + rect.bottom) // 2)
    # A notification of Windows itself can cover it for some seconds.
    if not fresh.wait_until(lambda: USER.WindowFromPoint(point) == button, 30) or not USER.SetCursorPos(
        point.x, point.y
    ):
        raise RuntimeError("The expected dialog button is obscured.")
    time.sleep(0.5)  # a dialog that is just opening can ignore the click
    USER.mouse_event(0x0002, 0, 0, 0, 0)  # left button down
    USER.mouse_event(0x0004, 0, 0, 0, 0)  # left button up


def _press_dialog_button(button: int) -> None:
    """Press it with a message instead of the mouse, so that nothing on the screen can be in the way."""
    USER.PostMessageW(button, 0xF5, 0, 0)  # BM_CLICK


def _at_position(window: int, left: int, top: int) -> bool:
    rect = _bounds(window)
    return abs(rect.left - left) <= 12 and abs(rect.top - top) <= 12


def _wait_for_window(pid: int) -> int:
    def ready() -> bool:
        window = USER.FindWindowW("TkTopLevel", TITLE)
        owner = wintypes.DWORD()
        USER.GetWindowThreadProcessId(window, ctypes.byref(owner))
        return owner.value == pid and bool(USER.IsWindowVisible(window)) and bool(USER.GetWindowLongW(window, -20) & 8)

    if not fresh.wait_until(ready, 30):
        raise RuntimeError(f"Missing topmost Tk window for PID {pid}.")
    return USER.FindWindowW("TkTopLevel", TITLE)


def _tray_window() -> int:
    found = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def visit(hwnd: int, _param: int) -> bool:
        name = ctypes.create_unicode_buffer(128)
        USER.GetClassNameW(hwnd, name, len(name))
        if name.value.startswith("PyAppTray_"):
            found.append(hwnd)
            return False
        return True

    USER.EnumWindows(visit, 0)
    return found[0] if found else 0


def _resources(pid: int) -> Tuple[int, int]:
    # Query working set and live handles of this example PID only.
    report = subprocess.check_output(  # noqa: S603
        [
            str(Path(os.environ["SYSTEMROOT"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"),
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            f"$p=Get-Process -Id {pid} -ErrorAction Stop; Write-Output $p.HandleCount $p.WorkingSet64",
        ],
        timeout=20,
    )
    handles, memory = report.split()
    return int(handles), int(memory)


def _registered(window: int) -> bool:
    class Identifier(ctypes.Structure):
        _fields_ = [
            ("size", wintypes.DWORD),
            ("window", wintypes.HWND),
            ("icon", wintypes.UINT),
            ("guid", ctypes.c_byte * 16),
        ]

    identity = Identifier(ctypes.sizeof(Identifier), window, 1)
    rect = wintypes.RECT()
    return ctypes.windll.shell32.Shell_NotifyIconGetRect(ctypes.byref(identity), ctypes.byref(rect)) >= 0


def _probe_report(project: Path) -> List[str]:
    """What the test controls in the example app noted."""
    report = project / "code" / "desktop probe.txt"
    return report.read_text(encoding="utf-8").splitlines() if report.exists() else []


def _tray_cycles(project: Path, output: Path, window: int, pid: int) -> None:
    before = (0, 0)
    for count in range(6):
        _request(project / "code", "tray")
        if not fresh.wait_until(lambda: not USER.IsWindowVisible(window) and bool(_tray_window()), 10):
            report = _probe_report(project)
            raise RuntimeError(
                f"The tray did not hide the window in cycle {count + 1}: "
                f"visible {USER.IsWindowVisible(window)}, minimized {USER.IsIconic(window)}, "
                f"tray window {_tray_window()}, request waiting {(project / 'code' / 'request').exists()}, "
                f"{len(report)} reports, the last: {report[-3:]}"
            )
        tray = _tray_window()
        if not fresh.wait_until(lambda tray=tray: _registered(tray), 5):
            raise RuntimeError("Shell did not register the tray icon.")
        if not count:
            _capture(project, output, "tray")
        USER.PostMessageW(_tray_window(), 0x8001, 1, 0x202)
        if not fresh.wait_until(lambda: bool(USER.IsWindowVisible(window)), 10):
            raise RuntimeError("Tray restore failed.")
        if not fresh.wait_until(lambda tray=tray: not _registered(tray), 5):
            raise RuntimeError("The tray icon remained after restore.")
        if not count:
            before = _resources(pid)
    blocked = [line for line in _probe_report(project) if line.startswith("request: ")]
    if blocked:
        print(f"Requests that were blocked for a moment: {len(blocked)}, e.g. {blocked[0]}")
    after = _resources(pid)
    print("Tray cycles, handles and working set", before, after)
    if after[0] - before[0] > 20 or after[1] - before[1] > 32 * 1024 * 1024:
        raise RuntimeError("Excessive handle or memory growth across tray cycles.")
