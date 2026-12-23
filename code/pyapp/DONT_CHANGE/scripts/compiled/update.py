"""Install a newer release of a compiled app: download its .exe, check it and let it take over.

Windows does not replace a running .exe, and a hidden helper script looks like malware to virus
scanners. So the downloaded version does the work itself: install() starts it from
%LOCALAPPDATA%\\<name>\\update with a request, take_over() closes the running copies, copies itself over
the old .exe and starts that one. An update that does not even start therefore changes nothing.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import TYPE_CHECKING, Sequence

from ..standalone.app_update_hint import Release, newest_release, version_key

if TYPE_CHECKING:
    BinaryProcess = subprocess.Popen[bytes]
else:
    BinaryProcess = subprocess.Popen  # Python 3.8 cannot subscript it when annotations are evaluated

ARGUMENT = "--pyapp-update"  # first argument of a start from the taskbar menu's "Check for updates"
REQUEST = "PYAPP_COMPILED_UPDATE"  # set for the start of the downloaded version
_KEEP_SECONDS = 3600.0  # a download may still be in use by another copy
_TIMEOUT_SECONDS = 30
_RETRY_SECONDS = 10.0  # for an .exe that a virus scanner still reads


def install(name: str, program: Path, folder: Path, release: Release, arguments: Sequence[str], directory: str) -> bool:
    """Download the release, ask for the restart and start it; True when it takes over from here.

    Parameters
    ----------
    name
        The program's name, for the messages.
    program
        The .exe file to replace.
    folder
        Where the download goes; only for updates of this program.
    release
        The newer release; its ``file`` is the address of the .exe.
    arguments
        For the start of the new version.
    directory
        Its working directory.
    """
    from ..standalone.text_dialog import show

    version = release.tag.lstrip("v")
    try:
        _check_writable(program.parent)
        update = download(release, folder / _folder_name(release.tag) / program.name)
    except (OSError, ValueError) as error:
        _tell_problem(name, f"{name} {version} could not be installed:\n\n{error}", release.page)
        return False
    text = (
        f"{name} {version} is downloaded and checked.\n\n"
        f"To install it, {name} closes and starts again. Save your work first."
    )
    if show(name, text, ["&Restart now", "Not now"], default=1) != 0:
        return False
    try:
        start_update(update, program, arguments, directory)
    except OSError as error:  # a company may allow no programs there
        _tell_problem(name, f"{name} {version} could not be started:\n\n{error}", release.page)
        return False
    return True


def check_now(name: str, version: str, repository: str, preset: str, program: Path, folder: Path) -> None:
    """The taskbar menu's "Check for updates": tell the result and offer to install a newer release."""
    from ..standalone.app_update_hint import offer
    from ..standalone.text_dialog import show

    page = f"https://github.com/{repository}/releases"
    try:
        release = newest_release(repository, preset)
    except Exception as error:
        _tell_problem(name, f"Could not look for a newer version:\n\n{error}", page)
        return
    if version_key(release.tag) <= version_key(version):
        show(name, f"You have the newest version of {name}: {version}.", ["Close"])
        return

    def run() -> None:
        install(name, program, folder, release, (), str(program.parent))

    offer(name, version, release, run)


def download(release: Release, target: Path) -> Path:
    """Save the release's .exe as ``target``; ValueError when it is not the file that GitHub describes."""
    import urllib.request

    if target.is_file() and _digest(target) == release.sha256:
        return target
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_suffix(f".{os.getpid()}.part")
    request = urllib.request.Request(  # noqa: S310 - newest_release accepts only addresses of the repository
        release.file, headers={"User-Agent": "PyApp-Template-update-check"}
    )
    try:
        with urllib.request.urlopen(request, timeout=_TIMEOUT_SECONDS) as response, part.open("wb") as stream:  # noqa: S310
            shutil.copyfileobj(response, stream, 1024 * 1024)
        if _digest(part) != release.sha256:
            raise ValueError("The download is incomplete or was changed: its checksum differs from the one on GitHub.")
        part.replace(target)
    finally:
        with contextlib.suppress(OSError):
            part.unlink()
    return target


def start_update(update: Path, program: Path, arguments: Sequence[str], directory: str) -> BinaryProcess:
    """Start the downloaded version, which replaces ``program`` (take_over)."""
    from .lifecycle import _outer_environment

    env = _outer_environment()
    env[REQUEST] = json.dumps({"program": str(program), "arguments": list(arguments), "directory": directory})
    env["PYINSTALLER_SUPPRESS_SPLASH_SCREEN"] = "1"
    return subprocess.Popen([str(update)], cwd=str(update.parent), env=env, close_fds=True)  # noqa: S603


def take_over(name: str, own: Path, stop_timeout: float) -> None:
    """In the downloaded version: close the old one, replace its .exe with ``own`` and start it."""
    from ..runtime_state import ProcessRegistry
    from ..standalone.app_uninstall import _wait
    from .lifecycle import _outer_environment, instance_folder

    request = json.loads(os.environ.pop(REQUEST))
    program = Path(request["program"])
    ProcessRegistry(instance_folder(program)).stop(stop_timeout)
    if not _wait(program):
        _tell_problem(name, f"{name} is still running, so it was not updated. Close it and try again.", "")
        return
    try:
        _replace(program, own)
    except OSError as error:
        _tell_problem(name, f"{name} could not be updated, so the old version stays:\n\n{error}", "")
    directory = request["directory"] if Path(request["directory"]).is_dir() else str(program.parent)
    subprocess.Popen(  # noqa: S603 - this program's own file
        [str(program), *request["arguments"]], cwd=directory, env=_outer_environment(), close_fds=True
    )


def remove_old_downloads(folder: Path) -> None:
    """Delete the downloads of earlier updates."""
    for path in folder.glob("*"):
        with contextlib.suppress(OSError):
            if time.time() - path.stat().st_mtime > _KEEP_SECONDS:
                shutil.rmtree(path)


# --- Private helpers ---


def _replace(program: Path, new: Path) -> None:
    """Swap in one step, so that there is always a complete .exe; the old one stays when it fails."""
    staged = program.with_name(f"{program.stem}.new{program.suffix}")
    try:
        shutil.copyfile(new, staged)
        end = time.monotonic() + _RETRY_SECONDS
        while True:
            try:
                staged.replace(program)
                return
            except PermissionError:
                if time.monotonic() > end:
                    raise
                time.sleep(0.5)
    finally:
        with contextlib.suppress(OSError):
            staged.unlink()


def _check_writable(folder: Path) -> None:
    """OSError where the user may not change files, e.g. in Program Files; asked before the download."""
    try:
        with tempfile.TemporaryFile(dir=str(folder)):
            pass
    except OSError as error:
        raise PermissionError(f"You may not change files in {folder}.") from error


def _digest(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        chunk = stream.read(1024 * 1024)
        while chunk:
            digest.update(chunk)
            chunk = stream.read(1024 * 1024)
    return digest.hexdigest()


def _folder_name(tag: str) -> str:
    return "".join(letter if letter.isalnum() or letter in ".-_" else "_" for letter in tag).strip(".") or "new"


def _tell_problem(name: str, text: str, page: str) -> None:
    from ..standalone.text_dialog import show

    buttons = ["Open the download page", "Close"] if page else ["Close"]
    if show(name, text, buttons, default=len(buttons) - 1) == 0 and page:
        import webbrowser

        webbrowser.open(page)
