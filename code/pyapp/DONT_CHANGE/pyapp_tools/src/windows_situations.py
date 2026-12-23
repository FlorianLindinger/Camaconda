"""More situations for the disposable Windows guest, after windows_desktop.py. Never drive the host desktop.

What a person would otherwise check by hand: the shortcuts that open files, every kind of crash, links in
Windows Terminal, the app's own update notification, a new Python version and the pinned taskbar icon.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from typing import Callable, List, Tuple
from urllib.parse import unquote

import test_fresh_clone as fresh
from windows_desktop import FAILED, TITLE, USER, _capture, _close, _close_reports, _visible_windows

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


def exercise(project: Path, output: Path) -> None:
    """Run every check; the last one moves the project folder."""
    if output != Path(r"\\VBOXSVR\PyAppOutput") or not Path(r"\\VBOXSVR\PyAppInput\launcher.zip").is_file():
        raise RuntimeError("The desktop check requires a disposable VirtualBox guest.")
    settings = project / "code/pyapp/developer_settings.py"
    script = project / "code/main.py"
    original, original_script = settings.read_bytes(), script.read_bytes()

    def configure(text: str) -> None:
        settings.write_bytes(original + b"\n" + text.encode())

    try:
        _opening_shortcuts(project)
        configure('on_failure = ["to_front"]\n')
        _crashes(project, script)
        _crash_while_minimized(project, output, script)
        configure('on_failure = []\nuse_classic_terminal = False\ntraceback_link_editor = "vscode"\n')
        _terminal_links(project, output, script)
        configure(f'app_version = "0.0.1"\ngithub_repository = "{APP_WITH_RELEASES}"\n')
        _app_update(project, output, script)
    finally:
        settings.write_bytes(original)
        script.write_bytes(original_script)
    _change_python(project, script)
    _pinned_icon(project, output, settings, script)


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
    system = Path(os.environ["SYSTEMROOT"]) / "System32"
    # The browser's command line, not its title: Edge can show its first-run screens instead of the page.
    query = "(Get-CimInstance Win32_Process -Filter \"Name='msedge.exe'\").CommandLine"

    def run(tool: str, *args: str) -> bytes:
        # Windows tools with fixed arguments, only in the disposable guest.
        return subprocess.run([str(system / tool), *args], capture_output=True, check=False).stdout  # noqa: S603

    def opened() -> bool:
        commands = run("WindowsPowerShell/v1.0/powershell.exe", "-NoProfile", "-Command", query)
        return f"https://github.com/{APP_WITH_RELEASES}/releases/".encode() in commands

    script.write_text("import time\ntime.sleep(300)\n", encoding="utf-8")
    run("taskkill.exe", "/f", "/im", "msedge.exe")  # a running Edge would take the address without keeping it
    _start(project, "No-Terminal")
    _capture(project, output, "update-notification", PROBE_TEXT="is available")
    if not fresh.wait_until(opened, 90):
        raise RuntimeError("The click on the notification did not open the release page.")
    run("taskkill.exe", "/f", "/im", "msedge.exe")
    _stop(project)
    print("PASS A newer release of the app is announced and the click opens its page")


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
