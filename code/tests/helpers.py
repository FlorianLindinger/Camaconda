"""Small helpers shared by the tests."""

from collections.abc import Callable, Mapping
from pathlib import Path
from typing import TypeVar

from pyapp.DONT_CHANGE.scripts.standalone.user_state import (
    StatePaths,
    UserState,
    open_state,
)
from src.gui.widgets.saved_profile import encode_value

T = TypeVar("T")


def present(value: T | None) -> T:
    """``value``, failing the test if it is None (narrows optional results)."""
    assert value is not None
    return value


def returns(value: T) -> Callable[..., T]:
    """A stand-in function that ignores its arguments and returns ``value``."""

    def fake(*_args: object, **_kwargs: object) -> T:
        return value

    return fake


def records(calls: list[tuple[object, ...]]) -> Callable[..., None]:
    """A stand-in function that appends its positional arguments to ``calls``."""

    def fake(*args: object, **_kwargs: object) -> None:
        calls.append(args)

    return fake


def saved_in(folder: Path) -> Callable[[], UserState]:
    """Opens the real profile in ``folder`` instead of the user's, for ``MainWindow``."""

    def open_profile() -> UserState:
        paths = StatePaths(folder / "portable", folder, "installed")
        return open_state(paths, 1, "", None, None, None)

    return open_profile


def save_values(folder: Path, values: Mapping[str, object]) -> None:
    """Save these GUI values for the next ``saved_in(folder)``."""
    profile = saved_in(folder)()
    profile.values.update({key: encode_value(value) for key, value in values.items()})
    profile.save()
