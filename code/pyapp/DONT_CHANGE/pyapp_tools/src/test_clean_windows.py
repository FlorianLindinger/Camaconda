"""Test a launcher ZIP on disposable clones of powered-off Windows 11 and Windows 10 snapshots."""

from __future__ import annotations

import argparse
import hashlib
import itertools
import json
import os
import re
import shutil
import statistics
import subprocess
import tempfile
import time
import uuid
import zipfile
from functools import partial
from pathlib import Path
from typing import Callable, List, Optional, Sequence, Tuple, TypeVar

import _background
import _ui
from _paths import PROJECT_ROOT, check_temp_dir

T = TypeVar("T")
DEFAULT_VM = "PyApp-Windows11"
# Tested as well once it exists (setup_windows_vm.bat, choice 5).
WINDOWS_10_VM = "PyApp-Windows10"
SNAPSHOT = "Automated-Testing"
SCRIPT_REPORT_SECONDS = 300
# A live guest's taskbar clock changes the screen at least once a minute. A screen that stays the same
# for three minutes means the whole VM stopped (seen with VirtualBox on Hyper-V), not the launcher.
FREEZE_CHECK_SECONDS = 60
FREEZE_SECONDS = 180
# A guest that freezes before its tests begin says nothing about the launcher, so more new guests are allowed then.
TRIES_BEFORE_TESTS = 4
TRIES_DURING_TESTS = 2
# A new launcher counts as slower only if both are exceeded: the medians differ by this much ...
SLOWER_SECONDS, SLOWER_SHARE = 0.2, 0.1
# ... and its start is the slower one in this share of all pairs of starts. For 10 starts of each version, chance
# alone gets there about once in 100 tests (Mann-Whitney test).
SLOWER_PAIRS = 0.81
STARTUP_LIMIT_SECONDS = 30.0
GUEST_SCRIPTS = (
    "windows_probe.py",
    "windows_steps.py",
    "windows_startup.py",
    "windows_desktop.py",
    "windows_situations.py",
    "windows_ui.ps1",
    "windows_quiet.ps1",
)
# The checks of the online guest that --steps can select; the ones they need always run.
STEPS = (
    "interrupted-install",
    "package-recovery",
    "portable-copy",
    "startup-time",
    "window-and-tray",
    "instances",
    "download",
    "browser",
    "notification-buttons",
    "opening-shortcuts",
    "crashes",
    "minimized-crash",
    "terminal-links",
    "update-notification",
    "scaling",
    "notifications-off",
    "change-python",
    "pinned-icon",
)
PASSED_FILE = "guest-passed.txt"  # in the evidence of a VM whose checks all passed


class GuestFailure(RuntimeError):
    """The guest completed its script and reported a failure."""


class GuestFrozen(RuntimeError):
    """The guest's screen stopped changing: the VM hangs, whatever the launcher does."""


def vboxmanage() -> Path:
    """Locate the VirtualBox CLI only when the VM check is selected.

    Looks on PATH, then in the installer's folder (also when VirtualBox is not on drive C:).
    """
    found = shutil.which("VBoxManage.exe")
    if found:
        return Path(found)
    # The installer sets VBOX_MSI_INSTALL_PATH, which processes started earlier do not see yet;
    # its registry entry is always current.
    for folder in (os.environ.get("VBOX_MSI_INSTALL_PATH", ""), _registered_virtualbox_folder()):
        if folder and (Path(folder) / "VBoxManage.exe").is_file():
            return Path(folder) / "VBoxManage.exe"
    default = Path(r"C:\Program Files\Oracle\VirtualBox\VBoxManage.exe")
    if not default.is_file():
        raise RuntimeError("VBoxManage missing. See pyapp_tools/README.md, Clean Windows 11, for VM setup.")
    return default


def check_zip_on_every_windows(
    archive: Path, *, timeout: int = 1800, evidence: Optional[Path] = None, earlier: Optional[Path] = None
) -> None:
    """check_zip on Windows 11, then on Windows 10 and a PC with company policies if their VM exists.

    A failure does not stop the others. Their evidence goes to `evidence`/windows10 and `evidence`/company.
    With `earlier`, the evidence of a run with the same launcher files, a VM that passed there is not repeated.
    """
    import test_company_windows  # it uses this module

    problems: List[str] = []

    def check(name: str, folder: str, start: Callable[[Optional[Path]], None]) -> None:
        target = evidence / folder if evidence else None
        if earlier and target and (earlier / folder / PASSED_FILE).is_file():
            _take_over(earlier / folder, target)
            _ui.info(f"{name} passed in the earlier run.")
            return
        try:
            start(target)
        except RuntimeError as error:
            _ui.error(f"{name}: {error}")
            problems.append(f"{name}: {error}")
        else:
            if target and target.is_dir():  # not for a test that was left out, e.g. without the password file
                (target / PASSED_FILE).write_text(name, encoding="utf-8")

    check("Windows 11", "", lambda target: check_zip(archive, DEFAULT_VM, timeout=timeout, evidence=target))
    if vm_exists(WINDOWS_10_VM):
        check(
            "Windows 10",
            "windows10",
            lambda target: check_zip(archive, WINDOWS_10_VM, timeout=timeout, evidence=target),
        )
        check("Company policies", "company", lambda target: test_company_windows.check_zip(archive, evidence=target))
    else:
        _ui.warn(
            f"Windows 10 and company policies were not tested: no VM {WINDOWS_10_VM}. See pyapp_tools/README.md, Windows 10."
        )
    if problems:
        raise RuntimeError("Failed: " + "\n".join(problems))


def check_zip(
    archive: Path, vm: str, *, timeout: int = 1800, evidence: Optional[Path] = None, steps: Sequence[str] = ()
) -> None:
    """Boot a linked clone and require a successful report for this ZIP.

    Parameters
    ----------
    archive
        The launcher ZIP, including the project file templates.
    vm
        VirtualBox source VM with a prepared Automated-Testing snapshot.
    timeout
        Seconds allowed per boot.
    evidence
        New or empty output folder for the two guests.
    steps
        Only these checks (STEPS) of the online guest, for looking into a failure. Not a complete test.
    """
    if not vm.strip() or vm.startswith("-") or timeout <= 0:
        raise RuntimeError("Give a VirtualBox VM name and a positive timeout.")
    binary = vboxmanage()
    try:
        with zipfile.ZipFile(archive) as bundle:
            bundle.getinfo("DONT_CHANGE/Create missing project files.cmd")
            bundle.getinfo("DONT_CHANGE/pyapp_tools/src/test_fresh_clone.py")
    except (KeyError, zipfile.BadZipFile) as exc:
        raise RuntimeError(f"Expected a PyApp launcher release ZIP: {archive}") from exc
    folder = evidence or Path(tempfile.mkdtemp(prefix="pyapp-windows-", dir=check_temp_dir()))
    folder.mkdir(parents=True, exist_ok=True)
    if evidence and any(folder.iterdir()):
        raise RuntimeError("The Windows evidence directory must be empty.")
    _ui.fields([("Source VM", vm), ("Snapshot", SNAPSHOT), ("Evidence", folder)])
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    (folder / "sha256.txt").write_text(digest, encoding="ascii")
    desktop_failure = None
    for mode in ("online",) if steps else ("online", "offline"):
        output = folder / mode
        output.mkdir()
        package = archive if mode == "online" else folder / "online/offline.zip"
        if not package.is_file() or not package.stat().st_size:
            raise RuntimeError(f"Missing guest input: {package}")
        started = time.monotonic()
        try:
            boot_again_after_freeze(partial(_boot, binary, vm, package, output, timeout, steps), output)
        except GuestFailure as error:
            _show_results(output, vm)
            portable = output / "offline.zip"
            receipt = output / "portable.txt"
            if steps or mode != "online" or not receipt.is_file() or not portable.is_file():
                raise
            expected = f"{digest} {hashlib.sha256(portable.read_bytes()).hexdigest()}"
            if receipt.read_text(encoding="ascii") != expected:
                raise
            desktop_failure = error
            _ui.warn(f"{error} Continuing with the completed portable copy.")
            continue
        _ui.info(f"{mode.capitalize()} Windows passed in {time.monotonic() - started:.1f} s")
        if mode == "offline":
            package.unlink()  # large temporary payload, created inside this run's new directory
    if hashlib.sha256(archive.read_bytes()).hexdigest() != digest:
        raise RuntimeError("The ZIP changed during the Windows test.")
    if desktop_failure is not None:
        raise desktop_failure
    if not steps or "startup-time" in steps:
        compare_startup(folder / "online/startup.json")
    if steps:
        _ui.success(f"Passed, but only these checks ran: {', '.join(steps)}")
        return
    _ui.success(f"Clean Windows passed online and offline. SHA-256 {digest}")


def vbox_runner(binary: Path, clone: str) -> Callable[..., str]:
    """A function that runs VBoxManage with its arguments and returns the output; a failure raises."""

    def run(*args: str) -> str:
        # Only the read-only source selection uses a supplied name. All changes target our new UUID.
        try:
            # Direct argv to a resolved VBoxManage.exe, never a shell or guest-provided command.
            result = subprocess.run(  # noqa: S603
                [str(binary), *args], capture_output=True, timeout=120, check=False, encoding="utf-8", errors="replace"
            )
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError(f"VBoxManage {args[0]} timed out. Check clone {clone}.") from exc
        if result.returncode:
            raise RuntimeError(f"VBoxManage {args[0]} failed: {result.stderr.strip() or result.stdout.strip()}")
        return result.stdout

    return run


def clone_vm(run: Callable[..., str], vm: str, clone: str, base: Path) -> None:
    """Register the disposable linked clone `clone` (a new UUID) of the VM's snapshot, stored in `base`."""
    command = ["clonevm", vm, "--snapshot", SNAPSHOT, "--options", "link", "--basefolder", str(base)]
    run(*command, "--name", f"PyApp-{clone}", "--uuid", clone, "--register")


def delete_vm(run: Callable[..., str], clone: str, base: Path) -> None:
    """Delete the clone; VirtualBox leaves its Logs folder in `base`."""
    run("unregistervm", clone, "--delete")
    folder = base / f"PyApp-{clone}"
    for _ in range(10):
        shutil.rmtree(str(folder), ignore_errors=True)
        if not folder.exists():
            return
        time.sleep(0.5)  # VirtualBox may still write the last lines of its log


def share_folder(
    run: Callable[..., str], clone: str, name: str, folder: Path, drive: str, *, readonly: bool = False
) -> None:
    """Share a host folder with the clone; the guest opens it as \\\\VBOXSVR\\<name>."""
    command = ["sharedfolder", "add", clone, "--name", name, "--hostpath", str(folder)]
    if readonly:
        command.append("--readonly")
    run(*command, "--automount", "--auto-mount-point", drive)


def signed_in_user(run: Callable[..., str], clone: str) -> str:
    """Who is signed in, as the Guest Additions report it; "" until then."""
    value = run("guestproperty", "get", clone, "/VirtualBox/GuestInfo/OS/LoggedInUsersList")
    return value.strip()[len("Value:") :].strip() if value.startswith("Value:") else ""


def vm_exists(name: str) -> bool:
    """Whether VirtualBox has a VM with exactly this name."""
    # A fixed query to a resolved VBoxManage.exe.
    listed = subprocess.run(  # noqa: S603
        [str(vboxmanage()), "list", "vms"], capture_output=True, timeout=120, check=True, encoding="utf-8"
    ).stdout
    return any(line.startswith(f'"{name}" ') for line in listed.splitlines())


def compare_startup(measured: Path) -> None:
    """Raise if apps start clearly slower than with the last release, both measured in turn (windows_startup.py).

    The starts of one version differ by more than a second in a VM, so a slower median alone proves nothing.
    """
    seconds = json.loads(measured.read_text(encoding="utf-8"))
    current, previous = seconds["current"], seconds.get("previous", [])
    median = statistics.median(current)
    _ui.info(f"Startup {median:.2f} s (median of {len(current)})")
    if not 0 < median <= STARTUP_LIMIT_SECONDS:
        raise RuntimeError(f"Apps need {median:.2f} s to start, more than {STARTUP_LIMIT_SECONDS:.0f} s.")
    if not previous:
        _ui.warn("Not compared with the last release: this copy has no version tags. Get them with: git fetch --tags")
        return
    before = statistics.median(previous)
    slower = sum(new > old for new in current for old in previous) / (len(current) * len(previous))
    _ui.info(
        f"Last release {before:.2f} s (median of {len(previous)}); this one was slower in {slower:.0%} of all pairs"
    )
    if median - before > max(SLOWER_SECONDS, before * SLOWER_SHARE) and slower >= SLOWER_PAIRS:
        raise RuntimeError(
            f"Apps start clearly slower than with the last release: {median:.2f} s, before {before:.2f} s."
        )


def boot_again_after_freeze(boot: Callable[[], T], output: Path) -> T:
    """The result of ``boot``, which runs again in a new clone if the guest froze.

    Parameters
    ----------
    boot
        Runs one guest. It raises GuestFrozen for a frozen one.
    output
        Its evidence folder. The one of a frozen guest moves to <name>-froze, -froze-2 and so on.
        Once the tests begin it has a bootstrap.log; fewer new guests are allowed after such a freeze.
    """
    during_tests = 0
    for number in itertools.count(1):
        try:
            return boot()
        except GuestFrozen as error:
            during_tests += (output / "bootstrap.log").exists()
            if during_tests >= TRIES_DURING_TESTS or number >= TRIES_BEFORE_TESTS:
                raise
            _ui.warn(f"{error} Starting a new guest ({number + 1} of at most {TRIES_BEFORE_TESTS}).")
            output.rename(output.with_name(f"{output.name}-froze" + (f"-{number}" if number > 1 else "")))
            output.mkdir()
    raise AssertionError("unreachable")


class ScreenWatch:
    """Notices that a guest froze, from pictures of its screen."""

    def __init__(self, screen: Callable[[], bytes], output: Path) -> None:
        self._screen, self._output = screen, output
        self._picture, self._changed, self._next_look = b"", time.monotonic(), 0.0

    def look(self, now: float) -> None:
        """Take a picture if it is time for one; raises GuestFrozen after three minutes without a change."""
        if now < self._next_look:
            return
        picture = self._screen()
        if picture != self._picture:
            self._picture, self._changed = picture, now
        elif now - self._changed >= FREEZE_SECONDS:
            raise GuestFrozen(
                f"The guest froze: its screen has not changed for {FREEZE_SECONDS // 60} minutes "
                f"(see desktop.png and VBox.log in {self._output})."
            )
        self._next_look = now + FREEZE_CHECK_SECONDS


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("zip", nargs="?", type=Path, help="trusted launcher ZIP (default: build a temporary one)")
    parser.add_argument(
        "--vm", help=f"VirtualBox VM with the {SNAPSHOT} snapshot (default: Windows 11, and 10 if set up)"
    )
    parser.add_argument("--timeout", type=int, default=1800, help="guest timeout in seconds")
    parser.add_argument("--evidence", type=Path, help="empty evidence folder")
    parser.add_argument(
        "--steps", nargs="+", choices=STEPS, default=[], metavar="CHECK", help=f"only these: {', '.join(STEPS)}"
    )
    parser.add_argument(
        "--repeat-failed", type=Path, metavar="EVIDENCE", help="skip the VMs that passed there with the same files"
    )
    args = parser.parse_args()
    if args.steps and not args.vm:
        parser.error(f"--steps needs --vm, e.g. --vm {WINDOWS_10_VM}")

    def check(archive: Path) -> None:
        if args.vm is None:
            check_zip_on_every_windows(
                archive, timeout=args.timeout, evidence=args.evidence, earlier=args.repeat_failed
            )
        else:
            check_zip(archive, args.vm, timeout=args.timeout, evidence=args.evidence, steps=args.steps)

    if args.zip:
        check(args.zip)
    else:
        import release

        vboxmanage()
        version = release.current_version(release.read_text(release.SETTINGS_PATH)[0])
        with tempfile.TemporaryDirectory(prefix="pyapp-candidate-") as folder:
            candidate = release.build_zip(version, release.tracked_launcher_files(), destination=Path(folder))
            check(candidate)
    return 0


# --- Private helpers ---


def _write_template_zip(launcher: Path, target: Path) -> None:
    """The ZIP a new user downloads: the whole template, made from the launcher ZIP under test.

    data/files in the launcher holds every template file outside DONT_CHANGE but the icons.
    """
    root, copies = "PyApp-Template-main/", "DONT_CHANGE/data/files/"
    with zipfile.ZipFile(launcher) as source, zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as template:
        for name in source.namelist():
            if name.endswith("/"):
                continue
            template.writestr(root + "code/pyapp/" + name, source.read(name))
            if name.startswith(copies):
                template.writestr(root + name[len(copies) :], source.read(name))
        for icon in sorted((PROJECT_ROOT / "code/pyapp/icons").glob("*.ico")):
            template.write(icon, f"{root}code/pyapp/icons/{icon.name}")


def _write_last_release(target: Path) -> None:
    """The launcher of the last release, to compare the startup time with; nothing in a copy without tags."""
    import test_fresh_clone
    import test_update

    release = test_update.last_release(test_fresh_clone.git("tag", "--list", "v*").split())
    if release:
        _ui.info(f"Startup is compared with {release}")
        test_update.build_candidate(target, release, version="")


def _registered_virtualbox_folder() -> str:
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Oracle\VirtualBox") as key:
            return str(winreg.QueryValueEx(key, "InstallDir")[0])
    except OSError:
        return ""


def _take_over(earlier: Path, target: Path) -> None:
    """Copy the evidence of one VM; the folders of the other VMs can be inside the one of Windows 11."""
    target.mkdir(parents=True, exist_ok=True)
    for path in earlier.iterdir():
        if path.is_file():
            shutil.copyfile(path, target / path.name)
        elif path.name not in ("windows10", "company"):
            shutil.copytree(path, target / path.name)


def _results(output: Path) -> List[Tuple[str, str, str]]:
    """(check, result, problem) of each check that ended in the guest (windows_steps.py)."""
    file = output / "results.txt"
    lines = file.read_text(encoding="utf-8").splitlines() if file.is_file() else []
    return [(name, result, detail) for name, result, detail in (line.split("\t") for line in lines)]


def _show_results(output: Path, vm: str) -> None:
    """The checks of a failed guest, and how to repeat only the failed ones."""
    results = _results(output)
    if not results:
        return
    _ui.table(("result", "check"), [(_ui.check_result(_verdict(result)), name) for name, result, _ in results])
    failed = [row for row in results if row[1] != "passed"]
    for name, result, detail in failed:
        cause = "The guest was not ready (not the launcher)" if result == "not ready" else "Failed"
        _ui.error(f"{name}: {cause}. {detail}\n  Evidence: {output / ('failed-' + name)}.png, -later.png and .txt")
    names = [name for name, _, _ in failed if name in STEPS]
    if names:
        _ui.info(f"Repeat only these: test_clean_windows.bat --vm {vm} --steps {' '.join(names)}")


def _verdict(result: str) -> str:
    return "FAILED" if result == "failed" else result


def _quiet_guest(run: Callable[..., str], vm: str, clone: str, output: Path) -> None:
    """Switch off Edge's and OneDrive's background work in the clone, which needs its administrator.

    Without the password file (a VM installed by hand) or if it fails, the guest's own account does what it can.
    """
    import test_company_windows  # it uses this module

    password = test_company_windows.password_file(vboxmanage(), vm)
    if password is None:
        _ui.info(f"Edge can update itself during the test: no {test_company_windows.PASSWORD_FILE} beside {vm}.")
        return
    done = output / "quiet.txt"
    try:
        test_company_windows.run_as_administrator(
            run, clone, password, "windows_quiet.ps1", output / "quiet.started", (15, 20)
        )
        deadline = time.monotonic() + 60
        while not done.is_file() and time.monotonic() < deadline:
            time.sleep(1)
    except RuntimeError as error:
        _ui.warn(f"Edge and OneDrive stay active in the guest: {error}")
        return
    _ui.info(done.read_text(encoding="utf-8-sig").strip() if done.is_file() else "The guest did not get quiet.")


def _boot(binary: Path, vm: str, archive: Path, output: Path, timeout: int, steps: Sequence[str] = ()) -> None:
    clone = str(uuid.uuid4())
    _ui.fields([("Mode", output.name), ("Disposable VM", clone)])

    run = vbox_runner(binary, clone)
    base = check_temp_dir()
    _ui.info(f"Clone storage: {base} ({shutil.disk_usage(base).free / 1024**3:.1f} GiB free)")
    with tempfile.TemporaryDirectory(prefix="pyapp-input-", dir=base) as folder:
        source = Path(folder)
        # The guest starts its checks when launcher.zip appears, so it gets that name once the guest is quiet.
        package, waiting = source / "launcher.zip", source / "launcher.tmp"
        shutil.copyfile(archive, waiting)
        # Keep the harness on the read-only share so a standalone test can also probe older ZIPs.
        for name in GUEST_SCRIPTS:
            shutil.copyfile(Path(__file__).with_name(name), source / name)
        if steps:
            (source / "steps.txt").write_text(" ".join(steps), encoding="ascii")
        digest = hashlib.sha256(waiting.read_bytes()).hexdigest()
        if output.name == "offline":
            (source / "offline.txt").write_text(digest, encoding="ascii")
        else:
            _write_template_zip(waiting, source / "template.zip")
            if not steps or "startup-time" in steps:
                _write_last_release(source / "previous.zip")
        clone_vm(run, vm, clone, base)
        try:
            details = run("showvminfo", clone, "--machinereadable")
            if 'VMState="poweroff"' not in details.splitlines() or "SharedFolderPath" in details:
                raise RuntimeError("Use a powered-off snapshot without shared host folders.")
            if output.name == "offline":
                adapters = re.findall(r'(?m)^nic(\d+)="([^"]+)"', details)
                if not adapters:
                    raise RuntimeError("Cannot verify VirtualBox network adapters.")
                for number, mode in adapters:
                    if mode != "none":
                        run("modifyvm", clone, f"--nic{number}", "none")
                actual = dict(re.findall(r'(?m)^nic(\d+)="([^"]+)"', run("showvminfo", clone, "--machinereadable")))
                if set(actual) != {num for num, _ in adapters} or set(actual.values()) != {"none"}:
                    raise RuntimeError("An offline VM network adapter is still enabled.")
            # The Windows guest can resolve the UNC shares after Guest Additions mounts them.
            share_folder(run, clone, "PyAppInput", source, "Y:", readonly=True)
            share_folder(run, clone, "PyAppOutput", output, "Z:")

            def save_log() -> None:
                # Unregistering the disposable VM also deletes the log with the host's actual error.
                try:
                    log = run("showvminfo", clone, "--log", "0")
                    (output / "VBox.log").write_text(log, encoding="utf-8")
                except (OSError, RuntimeError) as error:
                    _ui.warn(f"Could not save VBox.log: {error}")

            def screen() -> bytes:
                picture = source / "screen.png"
                try:
                    run("controlvm", clone, "screenshotpng", str(picture))
                    return picture.read_bytes()
                except (OSError, RuntimeError):
                    return b""  # a VM that cannot even take a screenshot counts as unchanged

            def signed_in() -> str:
                users = signed_in_user(run, clone)
                if users and not package.exists():
                    _quiet_guest(run, vm, clone, output)
                    waiting.rename(package)
                return users

            run("modifyvm", clone, "--vm-process-priority", "low")  # whoever uses this PC goes first
            try:
                run("startvm", clone, "--type", "headless")
            except RuntimeError:
                save_log()
                raise
            try:
                _ui.step("Waiting for guest sign-in, project setup and launch tests ...")

                try:
                    _wait_for_guest(output, digest, timeout, signed_in, screen)
                except GuestFrozen:
                    save_log()
                    raise
            finally:
                try:
                    run("controlvm", clone, "screenshotpng", str(output / "desktop.png"))
                finally:
                    run("controlvm", clone, "poweroff")
        finally:
            delete_vm(run, clone, base)
        if hashlib.sha256(archive.read_bytes()).hexdigest() != digest:
            raise RuntimeError("The ZIP changed during the Windows test.")


def _wait_for_guest(
    output: Path,
    digest: str,
    timeout: int,
    signed_in: Callable[[], str],
    screen: Optional[Callable[[], bytes]] = None,
) -> None:
    deadline = time.monotonic() + timeout
    users = ""
    script_deadline = 0.0
    watch = ScreenWatch(screen, output) if screen is not None else None
    while not (output / "done").is_file():
        now = time.monotonic()
        if watch is not None:
            watch.look(now)
        if not users:
            users = signed_in()
            if users:
                # windows_guest.bat waits up to three minutes for the shares, then writes bootstrap.log.
                script_deadline = now + SCRIPT_REPORT_SECONDS
        elif now >= script_deadline and not (output / "bootstrap.log").exists():
            raise RuntimeError(
                f"{users} signed in, but windows_guest.bat did not report within {SCRIPT_REPORT_SECONDS // 60} "
                "minutes. Copy it into shell:common startup in the guest (pyapp_tools/README.md, step 5) "
                f"and check that the guest can open \\\\VBOXSVR\\PyAppOutput. See {output}."
            )
        if now >= deadline:
            if not users:
                raise RuntimeError(
                    "Guest timed out: nobody signed in. Check the automatic sign-in (pyapp_tools/README.md, "
                    f"step 4) and the Guest Additions. See {output}."
                )
            raise RuntimeError(f"Guest timed out. See {output / 'bootstrap.log'}.")
        time.sleep(2)
    passed = output / "passed.txt"
    if (output / "done").read_text(encoding="ascii").strip() != "0":
        raise GuestFailure(f"Clean Windows failed ({output.name}). See {output / 'bootstrap.log'}.")
    if not passed.is_file() or passed.read_text(encoding="ascii").strip() != digest:
        raise RuntimeError(f"Clean Windows did not confirm the expected ZIP. See {output}.")


if __name__ == "__main__":
    _background.keep_running()
    raise SystemExit(_ui.run(main))
