"""The file behind ``GuiStateStore``, and how Qt values are written to it."""

import base64
import json
import math
from collections.abc import Callable
from pathlib import Path
from typing import Protocol

from PySide6.QtCore import QByteArray, QIODevice, QSaveFile


class SavedProfile(Protocol):
    """Saved values by name, e.g. the result of ``pyapp_api.open_user_state()``."""

    path: Path
    values: dict[str, object]

    def save(self) -> None: ...


def json_file_profile(path: Path) -> Callable[[], SavedProfile]:
    """An ``open_profile`` function for apps that save in one JSON file of their own.

    Of two running copies of the app, the one that saves last wins.
    ``pyapp_api.open_user_state`` also handles that case.
    """
    return lambda: _JsonFile(path)


def encode_value(value: object) -> object:
    """A copy of ``value`` made of JSON types.

    Raises
    ------
    TypeError
        ``value`` holds something that JSON and Qt layouts do not cover.
    """
    if isinstance(value, QByteArray):
        return {"$qt_bytes": base64.b64encode(value.data()).decode("ascii")}
    if isinstance(value, float) and not math.isfinite(value):
        return {"$float": str(float(value))}  # not in JSON, refused by the profile
    if isinstance(value, dict):
        return {str(key): encode_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [encode_value(item) for item in value]
    return json.loads(json.dumps(value))


def decode_value(value: object) -> object:
    """The original of an ``encode_value`` result, as a new object."""
    if isinstance(value, dict):
        return decode_object({key: decode_value(item) for key, item in value.items()})
    if isinstance(value, list):
        return [decode_value(item) for item in value]
    return value


def decode_object(value: dict[str, object]) -> object:
    """Restore one JSON object whose items are decoded already.

    Raises
    ------
    ValueError
        It is marked as Qt data or a number but holds something else.
    """
    if value.keys() == {"$qt_bytes"}:
        payload = value["$qt_bytes"]
        if not isinstance(payload, str):
            raise ValueError("Invalid Qt layout data.")
        return QByteArray(base64.b64decode(payload, validate=True))
    if value.keys() == {"$float"}:
        return float(str(value["$float"]))
    return value


# --- Private helpers ---


class _JsonFile:
    """See ``json_file_profile``."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.values: dict[str, object] = {}
        if path.exists():
            values: object = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(values, dict):
                raise ValueError(f"{path} does not hold saved settings.")
            self.values.update(values)

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        content = json.dumps(self.values, ensure_ascii=False, indent=2).encode("utf-8")
        file = QSaveFile(str(self.path))  # an interrupted save keeps the old file
        if (
            not file.open(QIODevice.OpenModeFlag.WriteOnly)
            or file.write(content) != len(content)
            or not file.commit()
        ):
            raise OSError(f"Could not save {self.path.name}: {file.errorString()}")
