"""Stage interface and registry."""

from typing import ClassVar


class Stage:
    """A linear stage that moves the camera (or a lens) along the beam.

    To add one (e.g. Thorlabs Kinesis, Newport, Zaber): subclass, set ``name``, implement
    ``connect``/``move_to``/``is_moving``/``position_mm``/``close`` and decorate the class
    with ``@register_stage``. ``move_to`` should return immediately; the M² scan polls
    ``is_moving``. All methods are called from the GUI thread.
    """

    name: ClassVar[str] = "stage"
    #: False for the manual stage: the user moves it and types the position in.
    motorized: ClassVar[bool] = True

    def connect(self) -> None:
        """Raise an exception (ideally ConnectionError) if the stage can't be used."""

    def move_to(self, position_mm: float) -> None:
        raise NotImplementedError

    def is_moving(self) -> bool:
        return False

    def position_mm(self) -> float:
        raise NotImplementedError

    def close(self) -> None:
        """Must be safe to call more than once."""


def register_stage(cls: type[Stage]) -> type[Stage]:
    if cls not in _stage_types:
        _stage_types.append(cls)
    return cls


def stage_types() -> list[type[Stage]]:
    return list(_stage_types)


# --- Private helpers ---

_stage_types: list[type[Stage]] = []
