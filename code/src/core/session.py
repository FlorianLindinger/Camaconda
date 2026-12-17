"""Measurement sessions: one folder for everything saved during an experiment."""

import json
import os
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path

from src import config

SESSION_FILE = "session.json"
NOTES_FILE = "notes.txt"


def captures_folder() -> Path:
    """Where relative save paths go: the active session, else the captures folder."""
    return _active or config.CAPTURES_DIR


def active_session() -> Path | None:
    """Folder of the active session."""
    return _active


def start_session(name: str) -> Path:
    """Make a new dated folder in captures and use it for all files saved from now on.

    Parameters
    ----------
    name
        What is measured; must be usable in a file name. "" uses the date and time.
    """
    now = datetime.now()
    base = f"{now:%Y-%m-%d}_{name or f'{now:%H-%M-%S}'}"
    folder, number = config.CAPTURES_DIR / base, 2
    while folder.exists():
        folder = config.CAPTURES_DIR / f"{base}_{number}"
        number += 1
    folder.mkdir(parents=True)
    _write(folder, {"session": folder.name, "started": _now(), "cameras": {}})
    _activate(folder)
    return folder


def open_session(folder: Path) -> None:
    """Save into the folder of an earlier session again.

    Raises
    ------
    ValueError
        If ``folder`` holds no readable session.
    """
    _read(folder)
    _activate(folder)


def end_session() -> None:
    """Save into the captures folder again."""
    _activate(None)


def update_session(camera: str | None, info: Mapping[str, object]) -> None:
    """Write what is in use now to the active session's file.

    Parameters
    ----------
    camera
        Its details replace those saved before for the same camera. None: none is
        connected.
    info
        Calibration and settings with ``camera``, else general entries.
    """
    if _active is None:
        return
    document = _read(_active)
    document["last_used"] = _now()
    if camera is None:
        document.update(info)
    else:
        cameras = document.get("cameras")
        cameras = dict(cameras) if isinstance(cameras, dict) else {}
        document["cameras"] = {**cameras, camera: dict(info)}
    _write(_active, document)


# --- Private helpers ---

_active: Path | None = None


def _activate(folder: Path | None) -> None:
    global _active
    _active = folder


def _now() -> str:
    return datetime.now().isoformat(sep=" ", timespec="seconds")


def _read(folder: Path) -> dict[str, object]:
    try:
        document: object = json.loads((folder / SESSION_FILE).read_text("utf-8"))
    except FileNotFoundError:
        raise ValueError(f"{folder.name} has no {SESSION_FILE}") from None
    if not isinstance(document, dict) or "session" not in document:
        raise ValueError(f"{folder.name} holds no Camaconda session")
    return document


def _write(folder: Path, document: Mapping[str, object]) -> None:
    text = json.dumps(document, default=str, ensure_ascii=False, indent=2)
    draft = folder / (SESSION_FILE + ".tmp")  # a crash never leaves half a file
    draft.write_text(text + "\n", encoding="utf-8")
    os.replace(draft, folder / SESSION_FILE)
