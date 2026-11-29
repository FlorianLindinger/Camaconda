"""Naming new files whose name is already taken (Snapshot section setting)."""

from datetime import datetime
from pathlib import Path

from PySide6.QtWidgets import QFileDialog, QWidget

#: how saved files are named when the name is taken (Snapshot section)
FILE_NAMING = {
    "number": "Add a number (_0, _1, …)",
    "time": "Add date and time",
    "replace": "Replace the file",
    "ask": "Ask for a name each time",
}


def output_target(
    parent: QWidget, naming: str, base: Path, ending: str, title: str = "Save"
) -> tuple[Path, bool] | None:
    """(path without ending, overwrite) for a new file; None if the user cancelled.

    Parameters
    ----------
    parent
        Parent of the file dialog ("ask").
    naming
        One of the `FILE_NAMING` labels.
    base
        The wanted path without ``ending``.
    ending
        File ending, e.g. ".tif".
    title
        Title of the file dialog.
    """
    if naming == FILE_NAMING["replace"]:
        return base, True
    if naming == FILE_NAMING["time"]:
        stamped = f"{base.name}_{datetime.now():%Y-%m-%d_%H-%M-%S}"
        return base.with_name(stamped), False
    if naming == FILE_NAMING["ask"]:
        base.parent.mkdir(parents=True, exist_ok=True)
        selected, _ = QFileDialog.getSaveFileName(
            parent, title, str(base.with_name(base.name + ending)), f"*{ending}"
        )
        if not selected:
            return None
        path = Path(selected)
        if path.suffix.lower() == ending.lower():
            path = path.with_suffix("")
        return path, True  # the dialog already asked before replacing
    return base, False
