"""Run in the guest after the release ZIP has bootstrapped its own Python and uv."""

from __future__ import annotations

import hashlib
import os
import subprocess
import sys
import time
import zipfile
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path.cwd() / "First run/code/pyapp/DONT_CHANGE/pyapp_tools/src"))

import test_fresh_clone as fresh


def main() -> int:
    work = Path.cwd()
    project = work / "First run"
    moved = work / "Moved \u00e4 \u00df \u4e2d\u6587 \U0001f600 & % ! ()"
    output = Path(r"\\VBOXSVR\PyAppOutput")
    marker = work / "started.txt"
    if not output.is_dir() or Path(__file__).parent != Path(r"\\VBOXSVR\PyAppInput"):
        raise RuntimeError("Only run this probe in the disposable guest.")
    sys.path.insert(0, str(Path(__file__).parent))
    print("Bootstrap Python", sys.version, sys.executable)
    check_account()
    from windows_steps import Steps, quiet_account

    log = output / "launcher.log"
    package = Path(__file__).with_name("launcher.zip")
    chosen = package.with_name("steps.txt")
    steps = Steps(output, set(chosen.read_text(encoding="ascii").split()) if chosen.is_file() else set())
    steps.run("quiet-account", quiet_account, needed=True)
    if package.with_name("offline.txt").exists():
        generated = project / "code/pyapp/generated"
        for key in ("PYAPP_PYTHON", "PYAPP_UV"):
            if generated.resolve() not in Path(os.environ[key]).resolve().parents:
                raise RuntimeError(f"Expected bundled {key}")

        def offline_setup() -> None:
            if not fresh.run_quietly(
                fresh.batch_command(project / fresh.SETUP_FILE), fresh.clean_environment(), project, log, 600
            ):
                raise RuntimeError("Offline Setup failed.")
            clear_bootstrap()
            launch(project, marker)
            print("PASS Offline Setup and launch with bundled Python, uv and idna")

        steps.run("offline-setup", offline_setup, needed=True)
        sys.path.insert(0, str(project / "code"))
        import windows_desktop

        steps.use(project)
        steps.run("offline-browser", lambda: windows_desktop.exercise_browser(project, output, stop=True))
    else:
        steps.run("setup-and-move", lambda: setup_and_move(project, marker, log, moved), needed=True)
        steps.use(moved)
        steps.run("interrupted-install", lambda: interrupted_install(moved, marker))
        steps.run("package-recovery", lambda: package_recovery(moved, marker, output))
        # The offline copy must work even when its temporary folder differs.
        (moved / "code/main.py").write_text(
            'from pathlib import Path\nimport idna\nif idna.__version__ != "3.10":\n'
            '    raise RuntimeError("Wrong package version")\n'
            'Path(__file__).resolve().parents[2].joinpath("started.txt").write_text("ok", encoding="ascii")\n',
            encoding="utf-8",
        )
        steps.use(moved)

        def portable_copy() -> None:
            make_portable(moved, output)
            # Bind the finished portable copy to the input before the independent desktop checks.
            source = hashlib.sha256(package.read_bytes()).hexdigest()
            portable = hashlib.sha256((output / "offline.zip").read_bytes()).hexdigest()
            (output / "portable.txt").write_text(f"{source} {portable}", encoding="ascii")

        steps.run("portable-copy", portable_copy)
        import windows_startup

        steps.run("startup-time", lambda: windows_startup.measure(moved.parent, package, output))
        steps.use(moved)  # make-self-contained changed the settings
        sys.path.insert(0, str(moved / "code"))
        import windows_desktop
        import windows_situations

        windows_desktop.exercise(moved, output, steps)
        windows_situations.exercise(moved, output, steps)
    steps.finish()
    (output / "passed.txt").write_text(hashlib.sha256(package.read_bytes()).hexdigest(), encoding="ascii")
    return 0


def setup_and_move(project: Path, marker: Path, log: Path, moved: Path) -> None:
    """Make the project, run Setup and the first starts, and move the folder: every other check needs it."""
    fresh.prepare_clone(project, marker)
    settings = project / "code/pyapp/developer_settings.py"
    with settings.open("a", encoding="utf-8") as stream:
        stream.write('packages = "idna==3.10"\n')
        # prepare_clone turns it off for the user's PC; this guest has no other copies.
        stream.write('browser_terminal_shortcut_name = f"{program_name} (Browser)"\n')
    script = project / "code/main.py"
    script.write_text(
        'import idna\nif idna.__version__ != "3.10":\n    raise RuntimeError("Wrong package version")\n'
        + script.read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    checks = fresh.run_checks(project, marker, log, 900, moved)
    for name, ok in checks:
        print("PASS" if ok else "FAIL", name)
    failed = [name for name, ok in checks if not ok]
    if not checks or failed:
        raise RuntimeError(f"Failed: {', '.join(failed) or 'no checks ran'}. See launcher.log.")
    for name in ("PyApp-Template.lnk", "PyApp-Template (No-Terminal).lnk", "code/pyapp/icons/icon.ico"):
        if not (moved / name).stat().st_size:
            raise RuntimeError(f"Empty shortcut or icon: {name}")
    clear_bootstrap()
    launch(moved, marker, "PyApp-Template.lnk")


def check_account() -> None:
    """Require the guest account of the README: a standard user, profile path with a space and a non-ASCII letter.

    Also reports the display language and code pages, for a guest set up in another language.
    """
    import ctypes
    import locale

    # The Administrators group by its SID, which is the same in every Windows language. A standard
    # user's token does not list it; an administrator's lists it even when not elevated.
    whoami = Path(os.environ["SYSTEMROOT"]) / "System32" / "whoami.exe"
    # A fixed Windows tool and fixed arguments.
    groups = subprocess.run(  # noqa: S603
        [str(whoami), "/groups", "/fo", "csv", "/nh"], capture_output=True, text=True, errors="replace", check=True
    ).stdout
    profile = os.environ["USERPROFILE"]
    kernel = ctypes.windll.kernel32
    print("Profile", ascii(profile))
    print("Language", locale.getlocale()[0], "UI", hex(kernel.GetUserDefaultUILanguage()))
    runtime = Path(os.environ["SYSTEMROOT"], "System32", "vcruntime140.dll").is_file()
    print("Visual C++ runtime", "installed" if runtime else "missing, as on a new PC")
    print("Code pages: ANSI", kernel.GetACP(), "OEM", kernel.GetOEMCP(), "Python", locale.getpreferredencoding(False))
    if "S-1-5-32-544" in groups:
        raise RuntimeError("The guest account is an administrator. See pyapp_tools/README.md: a standard user.")
    if " " not in Path(profile).name or Path(profile).name.isascii():
        raise RuntimeError("The guest profile folder needs a space and a non-ASCII letter (pyapp_tools/README.md).")
    print("PASS Standard user with a space and a non-ASCII letter in the profile path")


def clear_bootstrap() -> None:
    for key in list(os.environ):
        if key.startswith("PYAPP_"):
            del os.environ[key]


def launch(project: Path, marker: Path, name: str = "PyApp-Template (No-Terminal).lnk") -> None:
    marker.unlink(missing_ok=True)
    # A specific shortcut created by Setup in this disposable guest.
    os.startfile(project / name)  # noqa: S606
    if not fresh.wait_until(marker.is_file, 90) or not fresh.wait_until(lambda: fresh.no_instance_left(project), 60):
        raise RuntimeError(f"Shortcut did not complete: {name}")
    print("PASS", name)


def interrupted_install(project: Path, marker: Path) -> None:
    """Recreate the disk state left by interruption between the two environment renames."""
    generated = project / "code/pyapp/generated"
    previous = generated / ".venv.previous-12345678"
    staging = generated / ".venv.staging-12345678"
    staging.mkdir()
    (staging / "incomplete").touch()
    if not fresh.move_when_free(generated / ".venv", previous):
        raise RuntimeError("The previous launch still holds the environment.")
    expired = time.time() - 7200
    for folder in (previous, staging):
        os.utime(folder, (expired, expired))
    launch(project, marker)
    if previous.exists() or staging.exists() or not (generated / ".venv/Scripts/python.exe").is_file():
        raise RuntimeError("The next launch failed to recover the interrupted environment update.")
    print("PASS Recovery after interrupted environment swap")


def package_recovery(project: Path, marker: Path, output: Path) -> None:
    """Choose temporary installation in the separate console opened by a real shortcut."""
    from windows_desktop import answer_package_recovery

    script = project / "code/main.py"
    settings = project / "code/pyapp/developer_settings.py"
    original_script = script.read_bytes()
    original_settings = settings.read_bytes()
    marker.unlink(missing_ok=True)
    script.write_bytes(b"import colorama\n" + original_script)
    settings.write_bytes(
        original_settings
        + b'\nuse_classic_terminal = True\nterminal_title_after_failure = "PyApp missing package probe"\n'
    )
    try:
        # The first run fails on import and cannot write the existing probe's marker.
        # Only a successfully restarted run with colorama can write it.
        os.startfile(project / "PyApp-Template.lnk")  # noqa: S606
        answer_package_recovery(project, output)
        if not fresh.wait_until(marker.is_file, 120) or not fresh.wait_until(
            lambda: fresh.no_instance_left(project), 60
        ):
            raise RuntimeError("Installing the missing module did not restart the app.")
        if settings.read_bytes().count(b"colorama") != original_settings.count(b"colorama"):
            raise RuntimeError("The temporary install changed the project's package list.")
    finally:
        script.write_bytes(original_script)
        settings.write_bytes(original_settings)
    print("PASS Missing package installation and restart")


def make_portable(project: Path, output: Path) -> None:
    menu = project / "code/pyapp/Open Developer Tools Menu.cmd"
    with (output / "portable.log").open("wb") as stream:
        # The confirmation applies only to this disposable copy.
        subprocess.run(  # noqa: S603
            fresh.batch_command(menu, "make-self-contained"),
            cwd=project,
            env=fresh.clean_environment(),
            input=b"y\r\n",
            stdout=stream,
            stderr=subprocess.STDOUT,
            timeout=600,
            check=True,
        )
    if not (project / "code/pyapp/generated/uv/uv.exe").is_file():
        raise RuntimeError("The portable project has no bundled uv.")
    with zipfile.ZipFile(output / "offline.zip", "w", zipfile.ZIP_DEFLATED) as archive:
        for path in project.rglob("*"):
            relative = path.relative_to(project)
            if relative.parts[0] in ("logs", "crash logs") or "tmp" in relative.parts or "uv-cache" in relative.parts:
                continue
            if path.is_file() and path.suffix != ".lnk":
                archive.write(path, relative.as_posix())


if __name__ == "__main__":
    raise SystemExit(main())
