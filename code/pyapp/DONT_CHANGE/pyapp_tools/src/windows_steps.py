"""Run the checks of a disposable Windows guest one by one, whatever happened before. Never drive the host desktop.

Every check starts with the project's original settings and script. A failed one leaves two screenshots and
the running programs and windows as failed-<name>.* in the evidence folder, its programs are ended, and the
next check runs. Nothing is repeated on its own. results.txt lists every check with its result.
"""

from __future__ import annotations

import csv
import ctypes
import os
import subprocess
import traceback
from pathlib import Path
from typing import Callable, Dict, List, Optional, Set, Tuple

import test_fresh_clone as fresh
from windows_desktop import TITLE, USER, _capture, _visible_windows, restart_explorer

PASSED, FAILED, NOT_READY = "passed", "failed", "not ready"
SYSTEM = Path(os.environ["SYSTEMROOT"]) / "System32"
# What the checks start. Of these, the ones a failed check left behind are ended.
STARTED = {
    f"{TITLE}.exe".lower(),
    *("python.exe", "pythonw.exe", "uv.exe", "cmd.exe", "powershell.exe", "notepad.exe", "msedge.exe"),
    *("windowsterminal.exe", "openconsole.exe"),
}
# Files with which the checks talk to the app.
SIGNALS = ("*.started", "request", "command.tmp", "notification", "desktop probe.txt", "ready", "go", "reply")
PROGRAMS = """$ErrorActionPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
'PROGRAMS (started, process, parent, name, command)'
Get-CimInstance Win32_Process | Sort-Object CreationDate | ForEach-Object {
    $ending = if ((Get-Process -Id $_.ProcessId).HasExited) { 'ENDING ' }
    $command = "$($_.CommandLine)"
    if ($command.Length -gt 400) { $command = $command.Substring(0, 400) + ' ...' }
    "$($_.CreationDate.ToString('HH:mm:ss')) $($_.ProcessId) $($_.ParentProcessId) $ending$($_.Name)  $command"
}
''
'ERRORS IN THE EVENT LOG (last 10 minutes)'
Get-WinEvent -MaxEvents 20 -FilterHashtable @{
    LogName = 'Application', 'System'; Level = 1, 2; StartTime = (Get-Date).AddMinutes(-10)
} | ForEach-Object { "$($_.TimeCreated.ToString('HH:mm:ss')) $($_.ProviderName): $($_.Message)" }"""


class NotReady(RuntimeError):
    """The guest was not ready for a check, so it says nothing about the launcher."""


class Steps:
    """The checks of one guest.

    Parameters
    ----------
    output
        The evidence folder.
    chosen
        Run only the checks with these names, and the ones they all need. Empty: every check.
    """

    def __init__(self, output: Path, chosen: Set[str]) -> None:
        self._output = output
        self._chosen = chosen
        self._project: Optional[Path] = None
        self._originals: Dict[Path, bytes] = {}
        self.results: List[Tuple[str, str]] = []

    def use(self, project: Path) -> None:
        """From now on, every check starts with this project's settings and script as they are now."""
        self._project = project
        files = (project / "code/pyapp/developer_settings.py", project / "code/main.py")
        self._originals = {file: file.read_bytes() for file in files}

    def run(self, name: str, check: Callable[[], None], *, needed: bool = False) -> None:
        """Run a check and record its result; the failure of a ``needed`` one ends the test."""
        if self._chosen and name not in self._chosen and not needed:
            return
        print(f"CHECK {name}")
        before = set(_programs())
        try:
            self._reset()
            check()
        except Exception as error:
            traceback.print_exc()
            result = NOT_READY if isinstance(error, NotReady) else FAILED
            print(f"FAIL {name}: {error}" if result == FAILED else f"NOT READY {name}: {error}")
            self._record(name, result, str(error))
            self._keep_evidence(name)
            if needed:
                raise
            self._clean_up(before)
        else:
            self._record(name, PASSED)

    def finish(self) -> None:
        """Raise unless every check passed and every chosen one exists."""
        missing = self._chosen - {name for name, _ in self.results}
        if missing:
            raise RuntimeError(f"These checks did not run: {', '.join(sorted(missing))}")
        problems = [f"{name} ({result})" for name, result in self.results if result != PASSED]
        if problems:
            raise RuntimeError(f"{len(problems)} of {len(self.results)} checks: {', '.join(problems)}")

    def _record(self, name: str, result: str, detail: str = "") -> None:
        self.results.append((name, result))
        with (self._output / "results.txt").open("a", encoding="utf-8") as stream:
            stream.write("\t".join((name, result, " ".join(detail.split()))) + "\n")

    def _reset(self) -> None:
        if self._project is None:
            return
        project = self._project
        if not fresh.no_instance_left(project):
            os.startfile(project / f"{TITLE} (STOP).lnk")  # noqa: S606 - created in this guest by Setup
            if not fresh.wait_until(lambda: fresh.no_instance_left(project), 60):
                raise NotReady("The app of an earlier check is still running.")
        for file, content in self._originals.items():
            file.write_bytes(content)
        for pattern in SIGNALS:
            for file in (project / "code").glob(pattern):
                file.unlink()
        # The choice in the taskbar menu outlasts a run.
        (project / "code/pyapp/generated/always_on_top.json").unlink(missing_ok=True)

    def _keep_evidence(self, name: str) -> None:
        """Two screenshots, a few seconds apart, and in between the programs and windows."""
        try:
            _capture(self._output, self._output, f"failed-{name}")
            windows = [f"{window} {title}" for window, title in _visible_windows()]
            text = _run("WindowsPowerShell/v1.0/powershell.exe", "-NoProfile", "-NonInteractive", "-Command", PROGRAMS)
            (self._output / f"failed-{name}.txt").write_text(
                "\n".join(["WINDOWS", *windows, "", *text.splitlines()]), encoding="utf-8"
            )
            _capture(self._output, self._output, f"failed-{name}-later")
        except Exception as error:  # the check's own failure matters more
            print(f"Could not save all evidence of {name}: {error}")

    def _clean_up(self, before: Set[int]) -> None:
        left = [pid for pid, name in _programs().items() if pid not in before and name.lower() in STARTED]
        for pid in left:
            _run("taskkill.exe", "/f", "/pid", str(pid))
        if left:
            print(f"Ended {len(left)} programs of the failed check")
        if not USER.FindWindowW("Shell_TrayWnd", None):
            restart_explorer()


def quiet_account() -> None:
    """Keep OneDrive, Edge and battery warnings from disturbing the checks, and make the taskbar roomy.

    windows_quiet.ps1 does the same for the whole PC where the host knows the administrator's password.
    """
    import winreg

    current = r"Software\Microsoft\Windows\CurrentVersion"
    for folder, name in (
        # OneDrive asks to back up folders whenever Explorer starts; its notification would cover the checks.
        (current + r"\Notifications\Settings\Microsoft.SkyDrive.Desktop", "Enabled"),
        # Without the wide search box of Windows 10 every taskbar button fits into one row.
        (current + r"\Search", "SearchboxTaskbarMode"),
    ):
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, folder) as key:
            winreg.SetValueEx(key, name, 0, winreg.REG_DWORD, 0)
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, current + r"\Run", 0, winreg.KEY_ALL_ACCESS) as key:
        names = [winreg.EnumValue(key, index)[0] for index in range(winreg.QueryInfoKey(key)[1])]
        for name in names:
            if name.startswith(("OneDrive", "MicrosoftEdgeAutoLaunch")):
                winreg.DeleteValue(key, name)
    # A VM has this PC's battery: no warnings on the guest's screen and no hibernation when it runs low.
    for setting in ("BATFLAGSLOW", "BATFLAGSCRIT", "BATACTIONLOW", "BATACTIONCRIT"):
        for supply in ("/setacvalueindex", "/setdcvalueindex"):
            _run("powercfg.exe", supply, "SCHEME_CURRENT", "SUB_BATTERY", setting, "0")
    _run("powercfg.exe", "/setactive", "SCHEME_CURRENT")
    for program in ("OneDrive.exe", "OneDriveSetup.exe"):
        _run("taskkill.exe", "/f", "/im", program)
    restart_explorer()


def end_browser() -> None:
    """End Edge and wait until it is really gone; raises NotReady if it stays.

    taskkill returns while Edge is still closing. An address opened in those seconds goes to the closing
    Edge and is lost.
    """

    def gone() -> bool:
        if "msedge.exe" not in _programs().values():
            return True
        _run("taskkill.exe", "/f", "/im", "msedge.exe")
        return False

    # Twice in a row: its updater can start it again at once.
    if not fresh.wait_until(lambda: gone() and not ctypes.windll.kernel32.Sleep(2000) and gone(), 60):
        raise NotReady("Edge did not end within a minute.")


# --- Private helpers ---


def _run(tool: str, *arguments: str) -> str:
    # Windows tools with fixed arguments, only in the disposable guest.
    done = subprocess.run([str(SYSTEM / tool), *arguments], capture_output=True, check=False, timeout=60)  # noqa: S603
    return done.stdout.decode("utf-8", "replace")


def _programs() -> Dict[int, str]:
    """{process ID: name}, also of programs that are still closing."""
    rows = csv.reader(_run("tasklist.exe", "/fo", "csv", "/nh").splitlines())
    return {int(row[1]): row[0] for row in rows if len(row) > 1 and row[1].isdecimal()}
