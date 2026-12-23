"""Route 'import settings' to the selected external file without changing sys.path.

Standalone: uses only the standard library.
"""

from __future__ import annotations

import importlib.util
import os
import sys
from importlib.machinery import ModuleSpec, SourceFileLoader
from pathlib import Path
from types import CodeType, ModuleType
from typing import List, Optional, Sequence, Union


def use_settings_file(path: Path, *, defaults: Union[Path, bytes, None] = None, spawn_workers: bool = False) -> None:
    """Load this Python file when the app or its spawned workers import settings.

    Parameters
    ----------
    path
        The settings file of the user. Other files than Python files are left to the app.
    defaults
        The shipped settings file or its content. It runs first, so the module also has the settings that
        an older file of the user does not name. Default: only the user's settings.
    spawn_workers
        Also prepare processes started by multiprocessing. Needs ``defaults`` as a path.
    """
    if path.suffix.lower() == ".py" and path.is_file():
        if isinstance(defaults, Path) and (not defaults.is_file() or defaults.resolve() == path.resolve()):
            defaults = None
        if spawn_workers:
            if isinstance(defaults, bytes):
                raise TypeError("Workers need the path of the default settings, not their content.")
            _use_for_spawn(path.absolute(), defaults.absolute() if defaults is not None else None)
        else:
            sys.meta_path.insert(0, _SettingsFinder(path, defaults))


def _use_for_spawn(path: Path, defaults: Optional[Path] = None) -> None:
    """Set up the import before multiprocessing re-runs main in a fresh interpreter."""
    from multiprocessing import spawn

    sys.meta_path.insert(0, _SettingsFinder(path, defaults))
    original = spawn.get_command_line
    loader = os.fsencode(__file__).hex()
    files = ", ".join(
        f"Path(os.fsdecode(bytes.fromhex('{os.fsencode(file).hex()}')))"
        for file in (path, defaults)
        if file is not None
    )
    # Windows multiprocessing quotes the whole -c argument. Hex paths avoid embedded quotes.
    bootstrap = (
        "import os, runpy; from pathlib import Path; "
        f"runpy.run_path(os.fsdecode(bytes.fromhex('{loader}')))['_use_for_spawn']({files}); "
    )

    def get_command_line(**kwargs: object) -> List[str]:
        command = original(**kwargs)
        if command[-3:-2] != ["-c"] or command[-1] != "--multiprocessing-fork" or not isinstance(command[-2], str):
            raise RuntimeError("The multiprocessing worker command cannot load the selected settings file.")
        command[-2] = bootstrap + command[-2]
        return command

    spawn.get_command_line = get_command_line


class _SettingsFinder:
    def __init__(self, path: Path, defaults: Union[Path, bytes, None]) -> None:
        self.path, self.defaults = path, defaults

    def find_spec(
        self, fullname: str, _path: Optional[Sequence[str]], _target: object = None, /
    ) -> Optional[ModuleSpec]:
        if fullname == "settings":
            path = str(self.path)
            return importlib.util.spec_from_file_location(
                fullname, path, loader=_SettingsLoader(fullname, path, self.defaults)
            )
        return None


class _SettingsLoader(SourceFileLoader):
    def __init__(self, fullname: str, path: str, defaults: Union[Path, bytes, None]) -> None:
        super().__init__(fullname, path)
        self.defaults = defaults

    def exec_module(self, module: ModuleType) -> None:  # pyrefly: ignore [missing-override-decorator]
        if self.defaults is not None:
            content = self.defaults if isinstance(self.defaults, bytes) else self.defaults.read_bytes()
            name = "default_settings.py" if isinstance(self.defaults, bytes) else str(self.defaults)
            exec(self.source_to_code(content, name), module.__dict__)  # noqa: S102 - the app's own settings
        super().exec_module(module)

    # The standard-library override decorator is unavailable on Python 3.8.
    def get_code(self, fullname: str) -> CodeType:  # pyrefly: ignore [missing-override-decorator]
        # Editable settings may change twice within the same timestamp tick of Python's bytecode cache.
        path = self.get_filename(fullname)
        return self.source_to_code(self.get_data(path), path)
