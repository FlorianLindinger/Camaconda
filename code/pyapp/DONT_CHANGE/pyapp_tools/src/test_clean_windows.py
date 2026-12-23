"""Test a launcher ZIP on disposable clones of powered-off Windows 11 and Windows 10 snapshots."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import uuid
import zipfile
from pathlib import Path
from typing import Callable, Optional

import _ui
from _paths import PROJECT_ROOT, check_temp_dir

DEFAULT_VM = "PyApp-Windows11"
# Tested as well once it exists (setup_windows_vm.bat, choice 5).
WINDOWS_10_VM = "PyApp-Windows10"
SNAPSHOT = "Automated-Testing"
SCRIPT_REPORT_SECONDS = 300
# A live guest's taskbar clock changes the screen at least once a minute. A screen that stays the same
# for three minutes means the whole VM stopped (seen with VirtualBox on Hyper-V), not the launcher.
FREEZE_CHECK_SECONDS = 60
FREEZE_SECONDS = 180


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


def check_zip_on_every_windows(archive: Path, *, timeout: int = 1800, evidence: Optional[Path] = None) -> None:
    """check_zip on Windows 11, then on Windows 10 and a PC with company policies if their VM exists.

    Their evidence goes to `evidence`/windows10 and `evidence`/company.
    """
    import test_company_windows  # it uses this module

    check_zip(archive, DEFAULT_VM, timeout=timeout, evidence=evidence)
    if not vm_exists(WINDOWS_10_VM):
        _ui.warn(
            f"Windows 10 and company policies were not tested: no VM {WINDOWS_10_VM}. See pyapp_tools/README.md, Windows 10."
        )
        return
    check_zip(archive, WINDOWS_10_VM, timeout=timeout, evidence=evidence / "windows10" if evidence else None)
    test_company_windows.check_zip(archive, evidence=evidence / "company" if evidence else None)


def check_zip(archive: Path, vm: str, *, timeout: int = 1800, evidence: Optional[Path] = None) -> None:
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
    for mode in ("online", "offline"):
        output = folder / mode
        output.mkdir()
        package = archive if mode == "online" else folder / "online/offline.zip"
        if not package.is_file() or not package.stat().st_size:
            raise RuntimeError(f"Missing guest input: {package}")
        started = time.monotonic()
        try:
            _boot_again_after_freeze(binary, vm, package, output, timeout)
        except GuestFailure as error:
            portable = output / "offline.zip"
            receipt = output / "portable.txt"
            if mode != "online" or not receipt.is_file() or not portable.is_file():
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
    # The baseline is a time measured on the Windows 11 VM.
    baseline = None if vm == WINDOWS_10_VM else os.environ.get("PYAPP_STARTUP_BASELINE")
    compare_startup(folder / "online/startup.json", baseline)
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


def compare_startup(current: Path, baseline: Optional[str]) -> None:
    """Compare median warm shortcut starts with the previous release on this VM."""
    seconds = float(json.loads(current.read_text(encoding="utf-8"))["median"])
    limit = 30.0
    if baseline:
        previous = float(json.loads(Path(baseline).read_text(encoding="utf-8"))["median"])
        if not 0 < previous <= limit:
            raise RuntimeError("Invalid previous release startup median.")
        limit = min(limit, previous + max(0.5, previous * 0.25))
        _ui.info(f"Previous release median {previous:.2f} s")
    else:
        _ui.warn("No previous release supplied. Only the absolute startup limit is checked.")
    _ui.info(f"Median shortcut startup {seconds:.2f} s, limit {limit:.2f} s")
    if not 0 < seconds <= limit:
        raise RuntimeError("Startup outside the allowed range.")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("zip", nargs="?", type=Path, help="trusted launcher ZIP (default: build a temporary one)")
    parser.add_argument(
        "--vm", help=f"VirtualBox VM with the {SNAPSHOT} snapshot (default: Windows 11, and 10 if set up)"
    )
    parser.add_argument("--timeout", type=int, default=1800, help="guest timeout in seconds")
    parser.add_argument("--evidence", type=Path, help="empty evidence folder")
    args = parser.parse_args()

    def check(archive: Path) -> None:
        if args.vm is None:
            check_zip_on_every_windows(archive, timeout=args.timeout, evidence=args.evidence)
        else:
            check_zip(archive, args.vm, timeout=args.timeout, evidence=args.evidence)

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

    data/project_files in the launcher holds every template file outside DONT_CHANGE but the icons.
    """
    root, copies = "PyApp-Template-main/", "DONT_CHANGE/data/project_files/"
    with zipfile.ZipFile(launcher) as source, zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as template:
        for name in source.namelist():
            if name.endswith("/"):
                continue
            template.writestr(root + "code/pyapp/" + name, source.read(name))
            if name.startswith(copies):
                template.writestr(root + name[len(copies) :], source.read(name))
        for icon in sorted((PROJECT_ROOT / "code/pyapp/icons").glob("*.ico")):
            template.write(icon, f"{root}code/pyapp/icons/{icon.name}")


def _registered_virtualbox_folder() -> str:
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Oracle\VirtualBox") as key:
            return str(winreg.QueryValueEx(key, "InstallDir")[0])
    except OSError:
        return ""


def _boot(binary: Path, vm: str, archive: Path, output: Path, timeout: int) -> None:
    clone = str(uuid.uuid4())
    _ui.fields([("Mode", output.name), ("Disposable VM", clone)])

    run = vbox_runner(binary, clone)
    base = check_temp_dir()
    _ui.info(f"Clone storage: {base} ({shutil.disk_usage(base).free / 1024**3:.1f} GiB free)")
    with tempfile.TemporaryDirectory(prefix="pyapp-input-", dir=base) as folder:
        source = Path(folder)
        package = source / "launcher.zip"
        shutil.copyfile(archive, package)
        # Keep the harness on the read-only share so a standalone test can also probe older ZIPs.
        for name in ("windows_probe.py", "windows_desktop.py", "windows_situations.py", "windows_ui.ps1"):
            shutil.copyfile(Path(__file__).with_name(name), source / name)
        digest = hashlib.sha256(package.read_bytes()).hexdigest()
        if output.name == "offline":
            (source / "offline.txt").write_text(digest, encoding="ascii")
        else:
            _write_template_zip(package, source / "template.zip")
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

            run("modifyvm", clone, "--vm-process-priority", "low")  # whoever uses this PC goes first
            try:
                run("startvm", clone, "--type", "headless")
            except RuntimeError:
                save_log()
                raise
            try:
                _ui.step("Waiting for guest sign-in, project setup and launch tests ...")

                try:
                    _wait_for_guest(output, digest, timeout, lambda: signed_in_user(run, clone), screen)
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


def _boot_again_after_freeze(binary: Path, vm: str, package: Path, output: Path, timeout: int) -> None:
    """_boot, and once more in a new clone when the first guest froze; its evidence moves to <mode>-froze."""
    try:
        _boot(binary, vm, package, output, timeout)
    except GuestFrozen as error:
        _ui.warn(f"{error} Starting a new guest once more.")
        output.rename(output.with_name(output.name + "-froze"))
        output.mkdir()
        _boot(binary, vm, package, output, timeout)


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
    picture, changed, next_look = b"", time.monotonic(), 0.0
    while not (output / "done").is_file():
        now = time.monotonic()
        if screen is not None and now >= next_look:
            current = screen()
            if current != picture:
                picture, changed = current, now
            elif now - changed >= FREEZE_SECONDS:
                raise GuestFrozen(
                    f"The guest froze: its screen has not changed for {FREEZE_SECONDS // 60} minutes "
                    f"(see desktop.png and VBox.log in {output})."
                )
            next_look = now + FREEZE_CHECK_SECONDS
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
    raise SystemExit(_ui.run(main))
