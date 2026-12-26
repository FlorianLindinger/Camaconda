"""Versioned JSON settings shared by launcher runs and compiled apps.

Standalone: uses the standard library and file_tools.py, app_logs.py and text_dialog.py.
"""

from __future__ import annotations

import base64
import ctypes
import hashlib
import json
import os
import stat
import sys
import tempfile
import uuid
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, ContextManager, Dict, Mapping, Optional, Protocol, Sequence, Tuple

from .file_tools import FileLock, atomic_json, sanitize_filename

Values = Dict[str, object]
Migration = Callable[[Values], Values]
Choose = Callable[[str, Sequence[str]], int]

PROMPT_MODES = ("prompt_installed", "prompt_portable")
PREFERRED_MODES = ("prefer_installed", "prefer_portable")
STATE_MODES = (*PROMPT_MODES, "installed", "portable", *PREFERRED_MODES)
_PROMPT_RESOLVED = "prompt:"
_GUI_STATE_FILENAME = "gui-state.json"
_LOCK_FOLDER = ".pyapp-locks"
_DEFAULT_FOLDER = "{documents}/{program_name}"


@dataclass(frozen=True)
class StatePaths:
    """The two profile directories and the requested storage mode."""

    portable: Path
    installed: Path
    mode: str
    legacy_installed: Optional[Path] = None
    prompt_selected: bool = False
    optional_alternate: bool = False
    app_name: str = ""

    @property
    def portable_file(self) -> Path:
        return self.portable / _GUI_STATE_FILENAME

    @property
    def installed_file(self) -> Path:
        return self.installed / _GUI_STATE_FILENAME

    @property
    def active_file(self) -> Path:
        return self.installed_file if self.mode == "installed" else self.portable_file

    @property
    def alternate_file(self) -> Path:
        return self.portable_file if self.mode == "installed" else self.installed_file

    @property
    def active(self) -> Path:
        if self.mode == "installed":
            return self.installed
        if self.mode == "portable":
            return self.portable
        raise ValueError("Open the profile to select a location for this mode.")

    @property
    def alternate(self) -> Path:
        return self.portable if self.active == self.installed else self.installed


class _QtMainWindow(Protocol):
    # Positional only, as in PySide6: with names, a type checker refuses a real QMainWindow.
    def saveGeometry(self) -> Any: ...
    def restoreGeometry(self, geometry: Any, /) -> bool: ...
    def saveState(self, version: int, /) -> Any: ...
    def restoreState(self, state: Any, version: int, /) -> bool: ...


@dataclass(frozen=True)
class _Profile:
    schema: int
    values: Values
    revision: str
    saved_at: str
    app_version: str
    seen_alternate: str = ""


class UserStateCancelled(RuntimeError):
    """The user closed a profile selection dialog without choosing an action."""


class UserState:
    """An open profile. Edit values and call save() once the app is ready to persist them."""

    def __init__(
        self, path: Path, values: Values, schema: int, app_version: str, current: Optional[_Profile], seen: str
    ) -> None:
        self.path = path
        self.values = values
        self._schema = schema
        self._version = app_version
        self._current = current
        self._seen = seen

    def save(self) -> None:
        """Save atomically, raising if another instance changed the profile since it was opened."""
        with _lock(self.path):
            self._check_current()
            profile = _Profile(
                self._schema,
                self.values,
                uuid.uuid4().hex,
                datetime.now(timezone.utc).isoformat(timespec="seconds"),
                self._version,
                self._seen,
            )
            # Validate and detach from the app's mutable values before replacing anything.
            profile = _decode(json.loads(json.dumps(profile.__dict__, allow_nan=False)))
            current = self._current
            if (
                current is not None
                and current.schema == profile.schema
                and current.values == profile.values
                and current.seen_alternate == profile.seen_alternate
            ):
                return
            _write(self.path, profile)
            self._current = profile

    def backup(self) -> Optional[Path]:
        """Keep the saved profile before replacing an incompatible window layout."""
        with _lock(self.path):
            self._check_current()
            return _backup(self.path, self._current)

    def save_qt_window(self, window: _QtMainWindow, layout_version: int = 1, *, key: str = "window") -> None:
        """Put a QMainWindow's geometry and dock layout in values. Call save() to write them."""
        geometry = _encode(window.saveGeometry())
        layout = _encode(window.saveState(layout_version))
        self.values[key] = {"geometry": geometry, "layout": layout}

    def restore_qt_window(
        self, window: _QtMainWindow, layout_version: int = 1, *, key: str = "window"
    ) -> Optional[bool]:
        """Restore geometry and layout independently. None means this window has no saved layout."""
        if key not in self.values:
            return None
        value = self.values[key]
        restored = False
        if isinstance(value, dict):
            geometry = window.saveGeometry()
            layout = window.saveState(layout_version)
            geometry_ok = _restore(value.get("geometry"), geometry, window.restoreGeometry)
            layout_ok = _restore(value.get("layout"), layout, lambda data: window.restoreState(data, layout_version))
            restored = geometry_ok and layout_ok
        if not restored:
            self.backup()
        return restored

    def _check_current(self) -> None:
        if _read(self.path) != self._current:
            raise RuntimeError(f"User state changed in another instance. Reopen it before saving: {self.path}")


def valid_id(value: object) -> bool:
    """Whether a setting can identify an app or explicitly disable user state."""
    return isinstance(value, str) and (value == "" or bool(value.strip()))


def installed_directory(program_name: str, configured: str = "") -> Path:
    """Resolve the installed data folder relative to Documents.

    Outside Windows, the default is the folder that system uses for app data.
    """
    from .app_logs import documents_folder

    configured = configured or _DEFAULT_FOLDER
    if os.name != "nt" and configured == _DEFAULT_FOLDER:
        name = sanitize_filename(program_name, max_length=100)
        previous = documents_folder() / name
        # XDG: a relative value must be ignored.
        base = os.environ.get("XDG_DATA_HOME", "")
        folder = (Path(base) if base.startswith("/") else Path.home() / ".local" / "share") / name
        return previous if previous.is_dir() and not folder.exists() else folder
    folder = Path(os.path.expandvars(configured))
    if folder.parts[:1] == ("{documents}",):
        folder = Path(*folder.parts[1:])
    name = sanitize_filename(program_name, max_length=100)
    folder = Path(str(folder).replace("{program_name}", name)).expanduser()
    return folder if folder.is_absolute() else documents_folder() / folder


def locations(
    app_id: str, mode: str, generated_dir: Path, installed_dir: Optional[Path] = None, *, app_name: str = ""
) -> StatePaths:
    """Resolve the portable and per-user profile roots for an app."""
    if not app_id or not valid_id(app_id):
        raise ValueError("Set user_state_id to a stable app ID before using user state.")
    if mode not in STATE_MODES:
        raise ValueError("user_state_mode must be " + ", ".join(STATE_MODES) + ".")
    folder = _folder_id(app_id)
    local = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    return StatePaths(
        generated_dir / "app-data" / folder,
        installed_dir if installed_dir is not None else installed_directory(app_id),
        mode,
        local / "PyApp" / "app-data" / folder / "state.json",
        app_name=app_name or app_id,
    )


def data_storage(
    paths: StatePaths,
    *,
    interactive: bool = False,
    choose: Optional[Choose] = None,
    settings_files: Optional[Tuple[Path, Path]] = None,
    compare_profiles: bool = True,
    log_folders: Tuple[Sequence[Path], Sequence[Path]] = ((), ()),
    default_settings: Optional[bytes] = None,
) -> StatePaths:
    """Select storage, prompting only when both copies of a file disagree.

    Parameters
    ----------
    paths
        The two locations and the requested mode.
    interactive
        Whether a dialog may ask, and a changed location is reported on stderr.
    choose
        Replaces the dialog.
    settings_files
        The portable and the installed settings file.
    compare_profiles
        Whether differing GUI profiles are a conflict.
    log_folders
        The portable and the installed log folders, checked by the "prefer" modes.
    default_settings
        The shipped settings. A copy that still equals them in the location not preferred is no conflict.
    """
    if paths.mode in PREFERRED_MODES:
        return _prefer_writable(paths, settings_files, log_folders, check_profile=compare_profiles)
    if paths.mode not in PROMPT_MODES:
        return paths

    fallback = _fallback_mode(paths, settings_files)
    if fallback is not None:
        mode, problem = fallback
        selected = replace(paths, mode=mode)
        if interactive:
            print(f"Data folder not writable ({problem}). Using {selected.active} for this run.", file=sys.stderr)
        return selected

    conflicts = []
    if settings_files is not None:
        portable, installed = settings_files
        if portable.is_file() and installed.is_file():
            contents = [file.read_bytes().replace(b"\r\n", b"\n") for file in settings_files]
            other = contents[0 if _preferred_mode(paths) == "installed" else 1]
            unchanged = default_settings is not None and other == default_settings.replace(b"\r\n", b"\n")
            if not unchanged and contents[0] != contents[1]:
                conflicts.append(f"Python settings:\nInstalled: {installed}\nPortable: {portable}")
    if compare_profiles:
        portable_file, installed_file = _profile_sources(paths)
        if portable_file.is_file() and installed_file.is_file():
            local = _profile_version(portable_file)
            installed_profile = _profile_version(installed_file)
            if local != installed_profile:
                conflicts.append(f"GUI state:\nInstalled: {installed_file}\nPortable: {portable_file}")
    if not conflicts:
        return replace(paths, mode="portable" if paths.mode == "prompt_portable" else "installed")
    if not interactive:
        return paths

    text = "Installed and portable copies differ. Choose which location to use this time.\n\n"
    option = _ask(paths, text + "\n\n".join(conflicts), ("Use installed", "Use portable"), choose)
    return replace(paths, mode=("installed", "portable")[option])


def active_storage(paths: StatePaths) -> StatePaths:
    """Resolve the storage mode to "installed" or "portable" without asking anything."""
    selected = data_storage(paths)
    if selected.mode in PROMPT_MODES:
        return replace(selected, mode=_preferred_mode(selected))
    return selected


def seed_file(path: Path, contents: bytes) -> None:
    """Create a file atomically, preserving a copy that already exists."""
    with _lock(path):
        if path.exists():
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        descriptor, name = tempfile.mkstemp(dir=path.parent)
        temporary = Path(name)
        try:
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(contents)
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def open_state(
    paths: StatePaths,
    schema_version: int,
    app_version: str,
    defaults: Optional[Mapping[str, object]],
    migrations: Optional[Mapping[int, Migration]],
    choose: Optional[Choose],
) -> UserState:
    """Open the configured profile, prompting for an import, reset or conflict when needed.

    Where no dialog can be shown, a conflict keeps the profile of the preferred location.
    """
    if type(schema_version) is not int or schema_version < 1:
        raise ValueError("schema_version must be a positive integer.")
    if paths.mode in PREFERRED_MODES:
        paths = _prefer_writable(paths)
    optional_alternate = paths.optional_alternate
    portable_source, installed_source = _profile_sources(paths)
    if paths.mode in PROMPT_MODES:
        local = _read(portable_source)
        same_path = portable_source.resolve() == installed_source.resolve()
        installed = local if same_path else _read(installed_source)
        mode, selected, remember = (
            ("installed", installed, False) if same_path else _prompt_mode(paths, local, installed, choose)
        )
        paths = replace(paths, mode=mode)
        current, alternate = (installed, local) if mode == "installed" else (local, installed)
        current_path, alternate_path = (
            (installed_source, portable_source) if mode == "installed" else (portable_source, installed_source)
        )
        seen = (
            _PROMPT_RESOLVED + alternate.revision
            if remember and alternate is not None
            else (current.seen_alternate if current else "")
        )
    else:
        current_path, alternate_path = (
            (installed_source, portable_source) if paths.mode == "installed" else (portable_source, installed_source)
        )
        try:
            same_path = current_path.resolve() == alternate_path.resolve()
        except OSError:
            if not optional_alternate:
                raise
            same_path = False
        current = _read(current_path)
        if paths.prompt_selected and current is not None:
            alternate = None
            selected, seen = current, current.seen_alternate
        else:
            alternate = None if same_path else _read_alternate(alternate_path, optional_alternate)
            if paths.prompt_selected:
                selected, seen = alternate, alternate.revision if alternate else ""
            else:
                selected, seen = _select(paths, current, alternate, alternate_path, choose)
    path = paths.active_file
    if current is not None and current_path != path:
        seed_file(path, current_path.read_bytes())
        if _read(path) != current:
            raise RuntimeError(f"User state changed while copying the previous profile: {path}")
    values: Values = dict(defaults or {})
    if selected is not None:
        try:
            values.update(_migrate(selected, schema_version, migrations or {}))
        except (TypeError, ValueError, KeyError) as error:
            _ask(paths, f"The saved settings cannot be restored.\n\n{error}", ("Start fresh",), choose)
            selected = None

    state = UserState(path, values, schema_version, app_version, current, seen)
    # Persist decisions and migrated data before the app uses them. A blank new profile can wait
    # until the app has something to save.
    changed = selected is not current or (current is not None and current.schema != schema_version)
    if changed or seen != (current.seen_alternate if current else ""):
        with _lock(path):
            state._check_current()
            compare_alternate = not same_path and not (paths.prompt_selected and current is not None)
            if compare_alternate and _read_alternate(alternate_path, optional_alternate) != alternate:
                raise RuntimeError(
                    f"Alternate user state changed. Reopen the profile to choose again: {alternate_path}"
                )
            if changed:
                _backup(path, current)
            state.save()
    return state


# --- Private helpers ---


def _folder_id(app_id: str) -> str:
    name = app_id.strip().lower()
    safe = sanitize_filename(name, max_length=80)
    if safe == name:
        return safe
    # Keep names such as "A/B" distinct from a literal "A_B" and avoid truncation collisions.
    suffix = hashlib.sha256(name.encode("utf-8", errors="surrogatepass")).hexdigest()[:10]
    return f"{sanitize_filename(name, max_length=69)}-{suffix}"


def _prefer_writable(
    paths: StatePaths,
    settings_files: Optional[Tuple[Path, Path]] = None,
    log_folders: Tuple[Sequence[Path], Sequence[Path]] = ((), ()),
    *,
    check_profile: bool = True,
) -> StatePaths:
    first = ("installed", "portable") if paths.mode == "prefer_installed" else ("portable", "installed")
    problems = []
    for mode in first:
        selected = replace(paths, mode=mode, optional_alternate=True)
        index = 0 if mode == "portable" else 1
        try:
            if check_profile:
                _check_writable(selected.active_file)
            if settings_files is not None:
                _check_writable(settings_files[index])
            for folder in dict.fromkeys(log_folders[index]):
                _check_directory_writable(folder)
        except OSError as error:
            problems.append(f"{selected.active}: {error}")
        else:
            return selected
    raise OSError("Neither user data location is writable.\n" + "\n".join(problems))


def _fallback_mode(paths: StatePaths, settings_files: Optional[Tuple[Path, Path]]) -> Optional[Tuple[str, OSError]]:
    """The other location and the problem when only the preferred one of a prompt mode cannot be written."""
    folders = {"installed": [paths.installed], "portable": [paths.portable]}
    if settings_files is not None:
        folders["portable"].append(settings_files[0].parent)
    preferred = _preferred_mode(paths)
    other = "portable" if preferred == "installed" else "installed"
    try:
        for folder in folders[preferred]:
            _check_creatable(folder)
        return None
    except OSError as error:
        problem = error
    try:
        for folder in folders[other]:
            _check_creatable(folder)
    except OSError:
        return None  # the error names the preferred location
    return other, problem


def _profile_sources(paths: StatePaths) -> Tuple[Path, Path]:
    portable = _profile_source(
        paths.portable_file,
        paths.portable / "state.json",
        optional=paths.optional_alternate and paths.mode == "installed",
    )
    installed = _profile_source(
        paths.installed_file,
        paths.installed / "gui-profile.json",
        paths.legacy_installed,
        optional=paths.optional_alternate and paths.mode == "portable",
    )
    return portable, installed


def _profile_source(current: Path, *previous: Optional[Path], optional: bool) -> Path:
    try:
        if not current.exists():
            return next((candidate for candidate in previous if candidate is not None and candidate.is_file()), current)
    except OSError:
        if not optional:
            raise
    return current


def _profile_version(path: Path) -> object:
    try:
        profile = _read(path)
    except ValueError:
        # A corrupt file still conflicts with a valid copy. Let the user pick the other location.
        return path.read_bytes()
    return (profile.schema, profile.values) if profile is not None else None


def _check_directory_writable(folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    _check_creatable(folder)


def _check_creatable(folder: Path) -> None:
    """Raise OSError when nothing can be written to a folder; a missing one is not created."""
    # tempfile retries a denied folder about two billion times before Python 3.13.
    name = f".pyapp-{uuid.uuid4().hex}"
    for candidate in (folder, *folder.parents):
        if not candidate.is_dir():
            if candidate.exists():
                raise NotADirectoryError(f"{candidate} is not a folder")
            continue
        probe = candidate / name
        if candidate == folder:
            with probe.open("xb"):
                pass
            probe.unlink()
        else:
            probe.mkdir()
            probe.rmdir()
        return
    raise FileNotFoundError(f"{folder} cannot be reached")


def _check_writable(path: Path) -> None:
    for file in (path, _lock_path(path)):
        _check_directory_writable(file.parent)
        try:
            with file.open("r+b"):
                pass
        except FileNotFoundError:
            pass


def _read_alternate(path: Path, optional: bool) -> Optional[_Profile]:
    try:
        return _read(path)
    except OSError:
        if not optional:
            raise
        return None


def _lock_path(path: Path) -> Path:
    return path.parent / _LOCK_FOLDER / (path.name + ".lock")


def _lock(path: Path) -> ContextManager[object]:
    file = _lock_path(path)
    file.parent.mkdir(parents=True, exist_ok=True)
    if sys.platform == "win32":
        # The user opens this folder for the settings and logs: the locks only raise questions there.
        attributes = file.parent.stat().st_file_attributes
        if not attributes & stat.FILE_ATTRIBUTE_HIDDEN:
            ctypes.windll.kernel32.SetFileAttributesW(str(file.parent), attributes | stat.FILE_ATTRIBUTE_HIDDEN)
    return FileLock(file, timeout=5)


def _decode(data: object) -> _Profile:
    if not isinstance(data, dict):
        raise TypeError("expected a JSON object")
    schema, values = data.get("schema"), data.get("values")
    if type(schema) is not int or schema < 1 or not isinstance(values, dict):
        raise ValueError("missing profile schema or values")
    revision = data.get("revision")
    saved_at = data.get("saved_at")
    version = data.get("app_version")
    seen = data.get("seen_alternate", "")
    if not (
        isinstance(revision, str)
        and revision
        and isinstance(saved_at, str)
        and isinstance(version, str)
        and isinstance(seen, str)
    ):
        raise ValueError("invalid profile metadata")
    return _Profile(schema, values, revision, saved_at, version, seen)


def _read(path: Path) -> Optional[_Profile]:
    try:
        return _decode(json.loads(path.read_text(encoding="utf-8")))
    except FileNotFoundError:
        return None
    except (TypeError, ValueError) as error:
        raise ValueError(f"Cannot read user state in {path}: {error}") from error


def _write(path: Path, profile: _Profile) -> None:
    atomic_json(path, profile.__dict__)


def _backup(path: Path, profile: Optional[_Profile]) -> Optional[Path]:
    if profile is None:
        return None
    backup = path.parent / "backups" / f"{uuid.uuid4().hex}.json"
    _write(backup, profile)
    return backup


def _select(
    paths: StatePaths,
    current: Optional[_Profile],
    alternate: Optional[_Profile],
    alternate_path: Path,
    choose: Optional[Choose],
) -> Tuple[Optional[_Profile], str]:
    seen = current.seen_alternate if current is not None else ""
    if alternate is None or seen in (alternate.revision, _PROMPT_RESOLVED + alternate.revision):
        return current, seen

    if choose is None and os.name != "nt":
        # Nobody can be asked. Neither choice changes the other profile.
        if current is None:
            print(f"Copied the previous settings from {alternate_path}.", file=sys.stderr)
            return alternate, alternate.revision
        if (current.schema, current.values) != (alternate.schema, alternate.values):
            print(f"Two settings profiles differ. Using {paths.active}, not {alternate_path}.", file=sys.stderr)
        return current, alternate.revision

    if current is None:
        description = _describe(alternate_path, alternate)
        choice = _ask(
            paths,
            f"Previous settings are available.\n\n{description}",
            ("Import previous settings", "Start fresh"),
            choose,
        )
        return (alternate if choice == 0 else None), alternate.revision

    if current.schema == alternate.schema and current.values == alternate.values:
        return current, alternate.revision

    local, per_user = (current, alternate) if paths.mode == "portable" else (alternate, current)
    description = _conflict_text(paths, local, per_user) + f"\n\nYour choice will be saved in\n{paths.active_file}"
    choice = _ask(paths, description, ("Use local", "Use per-user", "Start fresh"), choose)
    return (local, per_user, None)[choice], alternate.revision


def _prompt_mode(
    paths: StatePaths, local: Optional[_Profile], installed: Optional[_Profile], choose: Optional[Choose]
) -> Tuple[str, Optional[_Profile], bool]:
    """Return the destination, initial profile and whether to acknowledge the other revision."""
    preferred = _preferred_mode(paths)
    if local is None or installed is None:
        return preferred, installed if local is None else local, False
    if local.schema == installed.schema and local.values == installed.values:
        return preferred, local if preferred == "portable" else installed, False
    local_resolved = local.seen_alternate == _PROMPT_RESOLVED + installed.revision
    installed_resolved = installed.seen_alternate == _PROMPT_RESOLVED + local.revision
    if local_resolved != installed_resolved:
        return ("portable", local, False) if local_resolved else ("installed", installed, False)

    if choose is None and os.name != "nt":
        active, other = replace(paths, mode=preferred).active, replace(paths, mode=preferred).alternate
        print(f"Two settings profiles differ. Using {active}, not {other}.", file=sys.stderr)
        return preferred, local if preferred == "portable" else installed, False

    details = _conflict_text(paths, local, installed)
    choice = _ask(paths, details, ("Use local once", "Use per-user once", "Overwrite...", "Start fresh..."), choose)
    if choice == 0:
        return "portable", local, False
    if choice == 1:
        return "installed", installed, False
    if choice == 2:
        direction = _ask(
            paths,
            details + "\n\nChoose which profile to replace. The replaced profile will be backed up.",
            ("Local overwrites per-user", "Per-user overwrites local"),
            choose,
        )
        return ("installed", local, True) if direction == 0 else ("portable", installed, True)
    reset = _ask(
        paths,
        details + "\n\nChoose which profile to reset. The old profile will be backed up.",
        ("Reset local", "Reset per-user"),
        choose,
    )
    return ("portable" if reset == 0 else "installed"), None, True


def _preferred_mode(paths: StatePaths) -> str:
    return "portable" if paths.mode == "prompt_portable" else "installed"


def _conflict_text(paths: StatePaths, local: _Profile, per_user: _Profile) -> str:
    portable_source, installed_source = _profile_sources(paths)
    difference = _differences(local.values, per_user.values)
    return (
        f"Local settings\n{_describe(portable_source, local)}\n\n"
        f"Per-user settings\n{_describe(installed_source, per_user)}\n\n"
        f"Different settings (local / per-user)\n{difference}"
    )


def _describe(path: Path, profile: _Profile) -> str:
    version = profile.app_version or "unknown"
    return f"{path}\nSaved {profile.saved_at}\nApp version {version}, settings schema {profile.schema}"


def _differences(local: Values, installed: Values) -> str:
    absent = object()
    lines = []
    for key in sorted(local.keys() | installed.keys()):
        left, right = local.get(key, absent), installed.get(key, absent)
        if left != right:
            lhs = "(unset)" if left is absent else json.dumps(left, ensure_ascii=False)[:120]
            rhs = "(unset)" if right is absent else json.dumps(right, ensure_ascii=False)[:120]
            lines.append(f"{key}: {lhs} / {rhs}")
    return "\n".join(lines) or "(schema versions differ)"


def _ask(paths: StatePaths, text: str, buttons: Sequence[str], choose: Optional[Choose]) -> int:
    if choose is None:
        from .text_dialog import show

        if os.name != "nt":
            raise RuntimeError(text)
        title = f"{paths.app_name} — Settings" if paths.app_name else "App settings"
        answer = show(title, text, buttons)
    else:
        answer = choose(text, buttons)
    if not 0 <= answer < len(buttons):
        raise UserStateCancelled("The user-state choice was cancelled. No settings were changed.")
    return answer


def _encode(data: Any) -> str:
    return base64.b64encode(bytes(data)).decode("ascii")


def _restore(value: object, default: Any, restore: Callable[[Any], bool]) -> bool:
    if isinstance(value, str):
        try:
            # Qt returns a QByteArray. Build the same type without importing a Qt binding.
            saved = type(default)(base64.b64decode(value, validate=True))
        except ValueError:
            return False
        if restore(saved):
            return True
        restore(default)
    return False


def _migrate(profile: _Profile, schema: int, migrations: Mapping[int, Migration]) -> Values:
    if profile.schema > schema:
        raise ValueError(f"Settings schema {profile.schema} is newer than this app supports ({schema}).")
    values = json.loads(json.dumps(profile.values))
    for version in range(profile.schema, schema):
        migrate = migrations.get(version)
        if migrate is None:
            raise ValueError(f"No settings migration from schema {version} to {version + 1}.")
        values = migrate(values)
        if not isinstance(values, dict):
            raise TypeError(f"The migration from schema {version} did not return a settings dictionary.")
    return values
