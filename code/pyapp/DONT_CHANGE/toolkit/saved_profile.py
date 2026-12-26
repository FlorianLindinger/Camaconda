"""The saved values behind ``GuiStateStore``, and how Qt values are stored in them."""

from __future__ import annotations

import base64
import json
import math
from pathlib import Path
from typing import Protocol

from PySide6.QtCore import QByteArray


class SavedProfile(Protocol):
    """Saved values by name, e.g. the result of ``pyapp_api.open_user_state()``."""

    path: Path
    values: dict[str, object]

    def save(self) -> None: ...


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
