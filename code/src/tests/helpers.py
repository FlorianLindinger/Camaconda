"""Small helpers shared by the tests."""

from collections.abc import Callable
from typing import TypeVar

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
