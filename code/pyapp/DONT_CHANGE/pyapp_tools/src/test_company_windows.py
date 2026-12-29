"""Use a launcher ZIP on a PC managed by a company: a disposable clone of the Windows 10 VM with its policies.

    test_company_windows.bat          the tracked launcher files
    test_company_windows.bat ZIP      a launcher ZIP

The guest trusts a company certificate, reaches the internet only through a proxy that opens HTTPS
connections with it, and restricts scripts and Windows PowerShell with AppLocker. There the test makes an
app, runs Setup, starts the app, lets it fail and makes a portable copy. Then programs may run only in one
folder: the app elsewhere must say so, the portable copy there must work.

Needs the VM PyApp-Windows10 with its tester-password.txt (setup_windows_vm.bat, choice 5), Git and the
internet. See pyapp_tools/README.md, Company policies.
"""

from __future__ import annotations

import argparse
import hashlib
import re
import shutil
import tempfile
import threading
import time
import uuid
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

import _background
import _ui
import test_clean_windows as windows
from _company_proxy import CompanyProxy
from _paths import check_temp_dir

PASSWORD_FILE = "tester-password.txt"  # noqa: S105 - a file name; setup_windows_vm.ps1 writes it beside the VM
APP = '''"""Says that it runs, or fails when COMPANY_TEST_ERROR is set."""
import os
from pathlib import Path

import iniconfig

if os.environ.get("COMPANY_TEST_ERROR"):
    raise RuntimeError("an error on purpose")
Path(r"\\\\VBOXSVR\\PyAppOutput\\app.txt").write_text(f"{iniconfig.__name__} {__file__}", encoding="utf-8")
'''
SCRIPTS = ("windows_company_admin.ps1", "windows_company_user.cmd")
HOST = "10.0.2.2"  # this PC, seen from a VirtualBox guest with NAT
# Downloads that must have gone through the proxy: uv, Python and the package.
HOSTS = ("github.com", "pypi.org", "files.pythonhosted.org")
# Keyboard scan codes; a key is released with its code plus 0x80.
WINDOWS_R = ("e0", "5b", "13", "93", "e0", "db")
ENTER = ("1c", "9c")
CTRL_SHIFT_ENTER = ("1d", "2a", "1c", "9c", "aa", "9d")  # in the Run window: as administrator
ESCAPE = ("01", "81")
RESTRICTED = "company policy restricts Windows PowerShell"
REFUSED = "Windows refused to start"
# Step of windows_company_user.cmd: (what it shows, whether it succeeds, texts its output must have).
EXPECTED: Dict[str, Tuple[str, bool, Tuple[str, ...]]] = {
    "policy": ("policies are in force", True, ()),
    "create": ("new app without icons", True, (RESTRICTED,)),
    "setup": ("Setup through the proxy", True, ("Setup completed", "iniconfig")),
    "start": ("app starts", True, ("iniconfig ", "Company app")),
    "crash": ("error in the app", True, ("an error on purpose", "crash_log")),
    "portable": ("portable copy", True, ("self-contained",)),
    "blocked": ("programs blocked: clear message", False, (REFUSED, "make_self_contained")),
    "allowed": ("portable copy in the allowed folder", True, ("iniconfig ", "Portable app")),
}


def check_zip(archive: Path, *, timeout: int = 1800, evidence: Optional[Path] = None) -> None:
    """Use this launcher ZIP in a clone with company policies; raises if something does not work as documented.

    Parameters
    ----------
    archive
        The launcher ZIP, including the project file templates.
    timeout
        Seconds allowed for the guest.
    evidence
        New or empty output folder; a temporary one by default.
    """
    binary = windows.vboxmanage()
    password = password_file(binary)
    if password is None:
        _ui.warn(
            f"Company policies were not tested: no {PASSWORD_FILE} beside the VM {windows.WINDOWS_10_VM}. "
            "See pyapp_tools/README.md, Company policies."
        )
        return
    folder = evidence or Path(tempfile.mkdtemp(prefix="pyapp-company-", dir=check_temp_dir()))
    folder.mkdir(parents=True, exist_ok=True)
    if any(folder.iterdir()):
        raise RuntimeError("The evidence folder must be empty.")
    _ui.heading("PC with company policies")
    _ui.fields([("Source VM", windows.WINDOWS_10_VM), ("Evidence", folder)])
    started = time.monotonic()
    output = folder / "guest"
    output.mkdir()
    try:
        hosts = _boot(binary, password, archive, output, timeout)
    except windows.GuestFrozen as error:
        _ui.warn(f"{error} Starting a new guest once more.")
        output.rename(folder / "guest-froze")
        output.mkdir()
        hosts = _boot(binary, password, archive, output, timeout)
    results = evaluate(output, hosts)
    _ui.table(("check", "result"), [(title, _ui.check_result(result)) for title, result in results])
    _ui.blank_line()
    if any(result != "passed" for _, result in results):
        raise RuntimeError(f"The launcher does not work as documented with company policies. See {output}.")
    _ui.success(f"Works with company policies ({time.monotonic() - started:.0f} s).")


def evaluate(output: Path, hosts: List[str]) -> List[Tuple[str, str]]:
    """(check, "passed" or the problem) from the guest's files and the hosts reached through the proxy."""
    file = output / "results.txt"
    lines = file.read_text(encoding="utf-8").split("\n") if file.is_file() else []
    codes = {name: code for name, _, code in (line.strip().partition(" ") for line in lines)}
    results = []
    for step, (title, succeeds, texts) in EXPECTED.items():
        log = output / f"{step}.txt"
        # Messages of Windows itself in between come in the console's code page.
        text = " ".join(log.read_text(encoding="utf-8", errors="replace").split()) if log.is_file() else ""
        missing = [part for part in texts if part not in text]
        problem = "passed"
        if step not in codes:
            problem = "failed: did not run"
        elif (codes[step] == "0") != succeeds:
            problem = f"failed: exit code {codes[step]}, see {log.name}"
        elif missing:
            problem = f'failed: no "{missing[0]}" in {log.name}'
        elif "Traceback (most recent call last)" in text:
            problem = f"failed: a traceback in {log.name}"
        results.append((title, problem))
    direct = [host for host in HOSTS if host not in hosts]
    results.append(("downloads used the proxy", f"failed: not {', '.join(direct)}" if direct else "passed"))
    return results


def password_file(binary: Path, vm: str = windows.WINDOWS_10_VM) -> Optional[Path]:
    """The administrator password that the unattended setup saved beside the VM."""
    if not windows.vm_exists(vm):
        return None
    details = windows.vbox_runner(binary, "")("showvminfo", vm, "--machinereadable")
    found = re.search(r'(?m)^CfgFile="(.+)"', details)
    file = Path(found.group(1).replace("\\\\", "\\")).with_name(PASSWORD_FILE) if found else None
    return file if file is not None and file.is_file() else None


def run_as_administrator(
    run: Callable[..., str],
    clone: str,
    password: Path,
    script: str,
    started: Path,
    pauses: Tuple[int, ...] = (10, 20, 30),
) -> None:
    """Start a script the way a person does: Run window, then the password in Windows' question.

    Parameters
    ----------
    run, clone
        VBoxManage and the disposable VM.
    password
        The file with the administrator's password.
    script
        The PowerShell script in the guest's input folder, with its arguments.
    started
        The file that the script creates first.
    pauses
        Seconds to wait before each attempt and for Windows' question: both take longer while Windows starts.
    """
    command = rf"powershell -ExecutionPolicy Bypass -File \\VBOXSVR\PyAppInput\{script}"
    for pause in pauses:
        time.sleep(pause)
        _press(run, clone, WINDOWS_R)
        time.sleep(3)
        run("controlvm", clone, "keyboardputstring", command)
        _press(run, clone, CTRL_SHIFT_ENTER)
        time.sleep(pause)
        run("controlvm", clone, "keyboardputfile", str(password))
        _press(run, clone, ENTER)
        end = time.monotonic() + 45
        while time.monotonic() < end:
            if started.is_file():
                return
            time.sleep(1)
        _press(run, clone, ESCAPE)
        time.sleep(2)
        _press(run, clone, ESCAPE)
    raise RuntimeError(f"The administrator's script did not start in the guest. See desktop.png in {started.parent}.")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("zip", nargs="?", type=Path, help="trusted launcher ZIP (default: build a temporary one)")
    parser.add_argument("--timeout", type=int, default=1800, help="guest timeout in seconds")
    parser.add_argument("--evidence", type=Path, help="empty evidence folder")
    args = parser.parse_args()
    if args.zip:
        check_zip(args.zip, timeout=args.timeout, evidence=args.evidence)
        return 0
    import release

    version = release.current_version(release.read_text(release.SETTINGS_PATH)[0])
    with tempfile.TemporaryDirectory(prefix="pyapp-candidate-") as folder:
        candidate = release.build_zip(version, release.tracked_launcher_files(), destination=Path(folder))
        check_zip(candidate, timeout=args.timeout, evidence=args.evidence)
    return 0


# --- Private helpers ---


def _boot(binary: Path, password: Path, archive: Path, output: Path, timeout: int) -> List[str]:
    """Run the guest until it is done; returns the hosts it reached through the proxy."""
    clone = str(uuid.uuid4())
    run = windows.vbox_runner(binary, clone)
    base = check_temp_dir()
    with tempfile.TemporaryDirectory(prefix="pyapp-company-", dir=base) as folder:
        source, certificates = Path(folder, "input"), Path(folder, "certificates")
        source.mkdir()
        certificates.mkdir()
        # Not launcher.zip: the guest's own startup script would start the clean Windows test with it.
        shutil.copyfile(str(archive), str(source / "package.zip"))
        digest = hashlib.sha256(archive.read_bytes()).hexdigest()
        (source / "digest.txt").write_text(digest, encoding="ascii")
        (source / "app.py").write_text(APP, encoding="utf-8")
        for name in SCRIPTS:
            shutil.copyfile(str(Path(__file__).with_name(name)), str(source / name))
        with CompanyProxy(certificates) as proxy:
            # Give the guest clock time to move past the certificates' start times.
            # Include the download redirects so new certificates are not needed during Setup.
            for host in (*HOSTS, "release-assets.githubusercontent.com", "releases.astral.sh"):
                proxy.context(host)
            shutil.copyfile(str(certificates / "ca.crt"), str(source / "ca.crt"))
            threading.Thread(target=proxy.serve_forever, daemon=True).start()
            _ui.fields([("Disposable VM", clone), ("Proxy", f"127.0.0.1:{proxy.port}")])
            windows.clone_vm(run, windows.WINDOWS_10_VM, clone, base)
            try:
                run("modifyvm", clone, "--nat-localhostreachable1", "on")  # the proxy listens only on this PC
                windows.share_folder(run, clone, "PyAppInput", source, "Y:", readonly=True)
                windows.share_folder(run, clone, "PyAppOutput", output, "Z:")
                run("modifyvm", clone, "--vm-process-priority", "low")  # whoever uses this PC goes first
                run("startvm", clone, "--type", "headless")
                try:
                    _use_guest(run, clone, password, proxy.port, output, digest, timeout)
                finally:
                    try:
                        run("controlvm", clone, "screenshotpng", str(output / "desktop.png"))
                    finally:
                        run("controlvm", clone, "poweroff")
            finally:
                windows.delete_vm(run, clone, base)
                proxy.shutdown()
            if proxy.refused:
                (output / "refused_by_guest.txt").write_text("\n".join(proxy.refused), encoding="utf-8")
            return sorted(proxy.hosts)


def _use_guest(
    run: Callable[..., str], clone: str, password: Path, port: int, output: Path, digest: str, timeout: int
) -> None:
    _ui.step("Waiting for the guest's desktop ...")
    _wait(lambda: windows.signed_in_user(run, clone) != "", 600, "Nobody signed in")
    _ui.step("Setting the company policies ...")
    run_as_administrator(run, clone, password, f"{SCRIPTS[0]} {HOST}:{port}", output / "admin.started")
    done = output / "managed.done"
    _wait(lambda: done.is_file() or (output / "managed-failed.done").is_file(), 300, "The policies were not set")
    if not done.is_file():
        raise RuntimeError(f"The policies could not be set. See {output / 'managed.log'}.")
    _ui.step("Using the launcher there: app, Setup, error, portable copy, blocked programs ...")
    _press(run, clone, WINDOWS_R)
    time.sleep(2)
    run("controlvm", clone, "keyboardputstring", rf"cmd /c \\VBOXSVR\PyAppInput\{SCRIPTS[1]}")
    _press(run, clone, ENTER)

    def screen() -> bytes:
        with tempfile.TemporaryDirectory() as folder:
            picture = Path(folder, "screen.png")
            try:
                run("controlvm", clone, "screenshotpng", str(picture))
                return picture.read_bytes()
            except (OSError, RuntimeError):
                return b""  # a VM that cannot even take a screenshot counts as unchanged

    windows._wait_for_guest(output, digest, timeout, lambda: windows.signed_in_user(run, clone), screen)


def _press(run: Callable[..., str], clone: str, codes: Tuple[str, ...]) -> None:
    run("controlvm", clone, "keyboardputscancode", *codes)


def _wait(finished: Callable[[], bool], seconds: int, problem: str) -> None:
    end = time.monotonic() + seconds
    while not finished():
        if time.monotonic() > end:
            raise RuntimeError(f"{problem} within {seconds // 60} minutes.")
        time.sleep(2)


if __name__ == "__main__":
    _background.keep_running()
    raise SystemExit(_ui.run(main))
