"""Find, choose or install uv for resolve_runtime.py."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import time
import uuid
import winreg
import zipfile
from pathlib import Path
from typing import Optional

from runtime_base import (
    GENERATED_DIR,
    USER_DATA_DIR,
    BootstrapError,
    Settings,
    assert_choice,
    download,
    exact_version,
    file_lock,
    run_captured,
    setting,
    start_problems,
    step,
    version_satisfies,
    version_tuple,
)

LOCAL_UV_DIR = GENERATED_DIR / "uv"
LOCAL_UV_EXE = LOCAL_UV_DIR / "uv.exe"
# A per-user uv shared by projects, never on PATH: used when the usual uv is too old for a Python.
SHARED_UV_DIR = USER_DATA_DIR / "PyApp-Template" / "uv"
SHARED_UV_EXE = SHARED_UV_DIR / "uv.exe"
# resolve_runtime.bat downloads uv into a folder of its own, uv-bootstrap-<random>, so that two
# first starts at the same time (two projects, or one started twice) never share one; each run
# removes its own folder when done.
BOOTSTRAP_UV_PARENT = USER_DATA_DIR / "PyApp-Template"
BOOTSTRAP_UV_PREFIX = "uv-bootstrap"
# Held while the uv shared by all projects of this user (SHARED_UV_DIR, or the global one in
# ~/.local/bin) is installed: the per-project bootstrap.lock does not protect them.
SHARED_UV_LOCK = USER_DATA_DIR / "PyApp-Template" / "uv.lock"
STALE_BOOTSTRAP_SECONDS = 3600


# ---------------------------------------------------------------- uv


def uv_version_of(executable: object) -> Optional[str]:
    code, lines = run_captured(executable, ["--version"])
    fields = lines[0].split() if code == 0 and lines else []
    return fields[1] if len(fields) > 1 else None


def is_inside(path: Path, folder: Path) -> bool:
    return os.path.normcase(str(path)).startswith(os.path.normcase(str(folder)) + os.sep)


def find_global_uv() -> Optional[Path]:
    candidates = [Path(folder) / "uv.exe" for folder in os.environ.get("PATH", "").split(os.pathsep) if folder]
    home = Path(os.environ.get("USERPROFILE", "~"))
    install_dirs = [
        os.environ.get("UV_INSTALL_DIR"),
        os.environ.get("XDG_BIN_HOME"),
        home / ".local" / "bin",
        home / ".cargo" / "bin",
    ]
    candidates += [Path(folder) / "uv.exe" for folder in install_dirs if folder]
    for candidate in candidates:
        if candidate.is_file() and not is_inside(candidate.absolute(), LOCAL_UV_DIR):
            return candidate.absolute()
    return None


def uv_release_target() -> str:
    architecture = os.environ.get("PROCESSOR_ARCHITEW6432") or os.environ.get("PROCESSOR_ARCHITECTURE", "")
    targets = {"AMD64": "x86_64-pc-windows-msvc", "ARM64": "aarch64-pc-windows-msvc", "x86": "i686-pc-windows-msvc"}
    if architecture not in targets:
        raise BootstrapError(f"Unsupported Windows architecture '{architecture}' for uv.")
    return targets[architecture]


def own_bootstrap_folder() -> Optional[Path]:
    """The folder resolve_runtime.bat downloaded uv into for this run (None if it found a uv)."""
    bootstrap_uv = os.environ.get("PYAPP_BOOT_UV", "")
    folder = Path(bootstrap_uv).parent if bootstrap_uv else None
    if (
        folder is None
        or os.path.normcase(str(folder.parent)) != os.path.normcase(str(BOOTSTRAP_UV_PARENT))
        or not folder.name.lower().startswith(BOOTSTRAP_UV_PREFIX + "-")
    ):
        return None
    return folder


def remove_bootstrap_folders() -> None:
    """This run's download folder, and ones that crashed runs left behind (never a recent one in use)."""
    own = own_bootstrap_folder()
    if own is not None:
        shutil.rmtree(own, ignore_errors=True)
    try:
        leftovers = list(BOOTSTRAP_UV_PARENT.glob(BOOTSTRAP_UV_PREFIX + "-*"))
    except OSError:
        return
    for folder in leftovers:
        try:
            if folder.is_dir() and time.time() - folder.stat().st_mtime > STALE_BOOTSTRAP_SECONDS:
                shutil.rmtree(folder, ignore_errors=True)
        except OSError:
            pass


def matching_uv_release(spec: str, file_name: str, stage: Path) -> str:
    """Newest stable release satisfying spec with an archive and checksum for this architecture."""
    best: Optional[str] = None
    page = 1
    metadata = stage / "uv-releases.json"
    while True:
        download(f"https://api.github.com/repos/astral-sh/uv/releases?per_page=100&page={page}", metadata)
        try:
            releases = json.loads(metadata.read_text(encoding="utf-8"))
        except (ValueError, OSError) as error:
            raise BootstrapError(f"Could not read uv's GitHub release list: {error}") from error
        if not isinstance(releases, list) or any(not isinstance(release, dict) for release in releases):
            raise BootstrapError("GitHub returned an invalid uv release list.")
        for release in releases:
            tag = release.get("tag_name")
            if (
                release.get("draft")
                or release.get("prerelease")
                or not isinstance(tag, str)
                or re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", tag) is None
                or not version_satisfies(tag, spec)
            ):
                continue
            assets = release.get("assets", [])
            names = {asset.get("name") for asset in assets if isinstance(asset, dict)}
            if (
                file_name in names
                and file_name + ".sha256" in names
                and (best is None or (version_tuple(tag) or ()) > (version_tuple(best) or ()))
            ):
                best = tag
        # GitHub does not guarantee semantic-version ordering; inspect every page, including backports.
        if len(releases) < 100:
            break
        page += 1
    if best is None:
        raise BootstrapError(
            f"No stable uv release satisfies uv_version '{spec}' with a Windows archive and checksum for {file_name}."
        )
    step(f"Selected uv {best} for uv_version '{spec}'.")
    return best


def fetch_uv_folder(spec: str, stage: Path) -> Path:
    """A folder with a checked uv.exe: the one the batch stage already fetched if it fits, else a verified download."""
    extracted = stage / "extracted"
    bootstrap_uv = os.environ.get("PYAPP_BOOT_UV", "")
    if own_bootstrap_folder() is not None and version_satisfies(uv_version_of(bootstrap_uv), spec):
        # Only the programs (uv.exe, uvx.exe, uvw.exe): an older batch stage left the downloaded
        # archive and its checksum in that folder, about 20 MB a local uv folder does not need.
        shutil.copytree(
            str(Path(bootstrap_uv).parent),
            str(extracted),
            ignore=lambda _folder, names: [name for name in names if not name.lower().endswith(".exe")],
        )
        return extracted
    exact = exact_version(spec)
    file_name = f"uv-{uv_release_target()}.zip"
    if spec.strip() and exact is None:
        exact = matching_uv_release(spec, file_name, stage)
    base = (
        f"https://github.com/astral-sh/uv/releases/download/{exact}"
        if exact
        else "https://github.com/astral-sh/uv/releases/latest/download"
    )
    archive = stage / file_name
    checksum = stage / (file_name + ".sha256")
    download(f"{base}/{file_name}", archive)
    download(f"{base}/{file_name}.sha256", checksum)
    expected = checksum.read_text(encoding="utf-8").split()[0].lower()
    if hashlib.sha256(archive.read_bytes()).hexdigest() != expected:
        raise BootstrapError("The downloaded uv archive does not match its published SHA-256 checksum.")
    with zipfile.ZipFile(archive) as stream:
        stream.extractall(extracted)
    return extracted


def install_uv(spec: str, destination: Path) -> Path:
    """Put uv into its own folder (replacing an earlier one) and return uv.exe."""
    exact = exact_version(spec)
    step(f"Getting uv {exact or spec.strip() or '(latest)'} for {destination} ...")
    destination.parent.mkdir(parents=True, exist_ok=True)
    # Next to the destination: a rename cannot cross drives.
    stage = destination.parent / ("uv-download-" + uuid.uuid4().hex)
    stage.mkdir()
    try:
        extracted = fetch_uv_folder(spec, stage)
        found = next(extracted.rglob("uv.exe"), None)
        if found is None:
            raise BootstrapError("The uv archive did not contain uv.exe.")
        version = uv_version_of(found)
        if not version_satisfies(version, spec):
            raise BootstrapError(
                f"The downloaded uv ({version}) does not satisfy uv_version '{spec}'. The installed uv was kept."
            )
        previous = Path(str(destination) + ".previous")
        shutil.rmtree(previous, ignore_errors=True)
        if destination.exists():
            destination.rename(previous)
        found.parent.rename(destination)
        shutil.rmtree(previous, ignore_errors=True)
        step(f"uv {version} installed in {destination}")
        return destination / "uv.exe"
    finally:
        shutil.rmtree(stage, ignore_errors=True)


def user_bin_folder() -> Path:
    """The folders Astral's own installer uses, in the same order."""
    for variable in ("UV_INSTALL_DIR", "XDG_BIN_HOME"):
        if os.environ.get(variable):
            return Path(os.environ[variable])
    return Path(os.environ.get("USERPROFILE", "~")) / ".local" / "bin"


def add_to_user_path(folder: Path, key_path: str = "Environment") -> None:
    """Works on the stored value, so that entries such as %USERPROFILE% stay as they are."""
    access = winreg.KEY_READ | winreg.KEY_SET_VALUE
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, key_path, 0, access) as key:
        # The value's own type is kept: REG_SZ stays REG_SZ (a new value expands variables).
        try:
            stored, value_type = winreg.QueryValueEx(key, "Path")
            current = str(stored)
        except FileNotFoundError:
            current, value_type = "", winreg.REG_EXPAND_SZ
        entries = [entry for entry in current.split(";") if entry]
        if same_folder_key(str(folder)) not in {same_folder_key(entry) for entry in entries}:
            winreg.SetValueEx(key, "Path", 0, value_type, ";".join([*entries, str(folder)]))


def same_folder_key(entry: str) -> str:
    """PATH entries name the same folder despite %VARIABLES%, letter case or a trailing backslash."""
    return os.path.normcase(os.path.normpath(os.path.expandvars(entry.strip().strip('"'))))


def announce_environment_change() -> None:
    """Tell running programs such as Explorer that the user's PATH changed."""
    try:
        import ctypes

        result = ctypes.c_size_t()
        ctypes.windll.user32.SendMessageTimeoutW(0xFFFF, 0x001A, 0, "Environment", 0x0002, 1000, ctypes.byref(result))
    except (AttributeError, OSError):
        pass  # new windows after the next sign-in have it anyway


def install_global_uv(spec: str) -> Path:
    with file_lock(SHARED_UV_LOCK, "Another launcher is still installing uv."):
        # Another project may have installed it while this one waited: then the copy below
        # would fail on its uv.exe, which may be running.
        found = find_global_uv()
        if found is not None and version_satisfies(uv_version_of(found), spec):
            return found
        return _install_global_uv(spec)


def _install_global_uv(spec: str) -> Path:
    folder = user_bin_folder()
    folder.mkdir(parents=True, exist_ok=True)
    # Unpacked into a folder of its own: other programs can live in the destination.
    stage = folder / ("uv-install-" + uuid.uuid4().hex)
    try:
        install_uv(spec, stage)
        for executable in stage.glob("*.exe"):
            shutil.copy2(str(executable), str(folder))
    finally:
        shutil.rmtree(stage, ignore_errors=True)
    if not os.environ.get("UV_NO_MODIFY_PATH"):
        add_to_user_path(folder)
        announce_environment_change()
    uv = find_global_uv()
    if uv is None:
        raise BootstrapError(f"uv was installed in {folder} but could not be found there.")
    step(f"uv is installed for your Windows user in {folder}")
    return uv


def resolve_uv(settings: Settings) -> Path:
    prefer = setting(settings, "uv_prefer", "global")
    install = setting(settings, "uv_install_if_missing", "global")
    spec = str(setting(settings, "uv_version", ""))
    assert_choice("uv_prefer", prefer, ("global", "local"))
    assert_choice("uv_install_if_missing", install, ("global", "local", "never"))
    global_uv = find_global_uv()
    local_uv = LOCAL_UV_EXE if LOCAL_UV_EXE.is_file() else None
    unusable = None  # why the global uv is not used
    for candidate in [local_uv, global_uv] if prefer == "local" else [global_uv, local_uv]:
        if candidate is None:
            continue
        version = uv_version_of(candidate)
        if version and version_satisfies(version, spec):
            return candidate
        if candidate == global_uv:
            # No version: it did not start (e.g. refused by a policy), which is not "outdated".
            unusable = (
                f"global uv {candidate} ({version}) does not satisfy uv_version '{spec}'"
                if version
                else f"global uv {candidate} could not be started"
                + (f" ({start_problems[-1]})" if start_problems else "")
            )
    if install == "never":
        detail = f" ({unusable})" if unusable else ""
        raise BootstrapError(
            f"No usable uv found{detail} and uv_install_if_missing = 'never'. Install uv "
            "(winget install --id astral-sh.uv) and start again, or change the uv settings in developer_settings.py."
        )
    if unusable:
        step(f"The {unusable}; it is left unchanged and a local uv is installed instead.")
        return install_uv(spec, LOCAL_UV_DIR)
    if install == "global":
        return install_global_uv(spec)
    return install_uv(spec, LOCAL_UV_DIR)


def shared_uv_allowed(settings: Settings) -> bool:
    """An exact uv_version is a deliberate pin, and "never" means the launcher must not fetch uv."""
    return setting(settings, "uv_install_if_missing", "global") != "never" and not exact_version(
        str(setting(settings, "uv_version", ""))
    )


def select_newest_uv(settings: Settings, uv: Path) -> Path:
    """The shared uv exists because an older one could not provide a Python: keep using it."""
    if not shared_uv_allowed(settings) or not SHARED_UV_EXE.is_file():
        return uv
    shared = uv_version_of(SHARED_UV_EXE)
    if not shared or not version_satisfies(shared, str(setting(settings, "uv_version", ""))):
        return uv
    return SHARED_UV_EXE if (version_tuple(shared) or ()) > (version_tuple(uv_version_of(uv) or "") or ()) else uv


def install_newer_shared_uv(settings: Settings, current_uv: object) -> Optional[Path]:
    """The shared uv when it is newer than current_uv, otherwise None; never fails the launch."""
    if not shared_uv_allowed(settings):
        return None
    current = uv_version_of(current_uv)
    step(f"uv {current} cannot provide this Python. Getting the newest uv; the uv on PATH stays as it is.")
    try:
        with file_lock(SHARED_UV_LOCK, "Another launcher is still installing uv."):
            installed = uv_version_of(SHARED_UV_EXE) if SHARED_UV_EXE.is_file() else None
            if (version_tuple(installed or "") or ()) > (version_tuple(current or "") or ()):
                new = SHARED_UV_EXE  # another project got it while this one waited
            else:
                new = install_uv(str(setting(settings, "uv_version", "")), SHARED_UV_DIR)
    except BootstrapError as error:
        step(f"Could not get a newer uv: {error}")
        return None
    return new if (version_tuple(uv_version_of(new) or "") or ()) > (version_tuple(current or "") or ()) else None
