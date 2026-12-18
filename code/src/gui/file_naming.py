"""Names of saved files: placeholders like {date} and what to do if a name is taken."""

import os
import re
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path

from PySide6.QtWidgets import QFileDialog, QMessageBox, QWidget
from src.core.saving import resolve_save_path
from src.outputs import Overwrite

#: how saved files are named when the name is taken (Snapshot section)
FILE_NAMING = {
    "number": "Add a number (_0, _1, …)",
    "time": "Add date and time",
    "replace": "Replace the file",
    "ask": "Ask for a name each time",
}
#: what can be written in a file name, in the order offered
PLACEHOLDERS = {
    "date": "Date",
    "time": "Time",
    "label": "Label",
    "camera": "Camera type",
    "exposure": "Camera exposure",
    "num": "Number, one more than the highest in the folder",
}


def placeholder_values(label: str, camera: str, exposure: str) -> dict[str, str]:
    """Text for each of `PLACEHOLDERS` now, except the number (it needs the folder)."""
    now = datetime.now()
    return {
        "date": f"{now:%Y-%m-%d}",
        "time": f"{now:%H-%M-%S}",
        "label": file_name_text(label),
        "camera": file_name_text(camera),
        "exposure": file_name_text(exposure),
    }


def file_name_text(text: str) -> str:
    """``text`` without the characters that Windows forbids in file names."""
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", text).strip(" .")


def expand_save_path(
    text: str, group: str, values: Mapping[str, str], default_name: str = ""
) -> Path:
    """The path to save to for a typed name with placeholders.

    Parameters
    ----------
    text
        Name or path as typed, without a file ending.
    group
        Folder in captures or the session for relative paths.
    values
        From `placeholder_values`. The label is added at the end unless ``text``
        has its placeholder; an empty value also removes the separator before it.
    default_name
        Name that the label replaces instead, such as "snapshot".
    """
    typed = Path(text.strip() or "capture")
    name = typed.name or "capture"
    if values["label"] and "{label}" not in text:
        replaced = name in (default_name, "capture")
        name = "{label}" if replaced else f"{name}_{{label}}"
    folder = resolve_save_path(
        Path(*(_fill(part, values) for part in typed.parent.parts)), group
    )
    if "{num}" in name:
        number = _highest_number(folder, name) + 1
        values = {**values, "num": f"{number:03d}"}
    return folder / (_fill(name, values).rstrip(" .") or "capture")


def output_target(
    parent: QWidget,
    naming: str,
    base: Path,
    ending: str,
    title: str = "Save",
    *,
    also: tuple[str, ...] = (),
) -> tuple[Path, Overwrite] | None:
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
    also
        Companion files to include in the overwrite confirmation.
    """
    if naming == FILE_NAMING["replace"]:
        return base, True
    if naming == FILE_NAMING["time"]:
        stamped = f"{base.name}_{datetime.now():%Y-%m-%d_%H-%M-%S}"
        return base.with_name(stamped), False
    if naming == FILE_NAMING["ask"]:
        base.parent.mkdir(parents=True, exist_ok=True)
        selected, _ = QFileDialog.getSaveFileName(
            parent,
            title,
            str(base.with_name(base.name + ending)),
            f"*{ending}",
            options=QFileDialog.Option.DontConfirmOverwrite,
        )
        if not selected:
            return None
        path = Path(selected)
        if path.suffix.lower() == ending.lower():
            path = path.with_suffix("")
        # Confirm the actual output names together, including any added extension.
        existing: dict[Path, os.stat_result] = {}
        for suffix in (ending, *also):
            output = path.with_name(path.name + suffix)
            try:
                existing[output] = output.stat()
            except FileNotFoundError:
                continue
            except OSError as error:
                QMessageBox.warning(
                    parent, title, f"Could not check {output.name}.\n{error}"
                )
                return None
        if not existing:
            return path, False
        names = "\n".join(output.name for output in existing)
        if (
            QMessageBox.question(
                parent,
                title,
                f"Replace the following files?\n\n{names}",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            != QMessageBox.StandardButton.Yes
        ):
            return None
        return path, existing
    return base, False


# --- Private helpers ---

_PLACEHOLDER = re.compile(r"\{(" + "|".join(PLACEHOLDERS) + r")\}")
_SEPARATORS = " _-"
_ALWAYS_FILLED = {
    "num": r"(\d+)",
    "date": r"\d{4}-\d\d-\d\d",
    "time": r"\d\d-\d\d-\d\d",
}


def _fill(text: str, values: Mapping[str, str]) -> str:
    filled, after_empty_start = "", False
    for index, part in enumerate(_PLACEHOLDER.split(text)):
        if index % 2 == 0:
            filled += part.lstrip(_SEPARATORS) if after_empty_start else part
            after_empty_start = False
            continue
        value = values.get(part, "")
        if not value:
            after_empty_start = not filled
            if filled and filled[-1] in _SEPARATORS:
                filled = filled[:-1]
        filled += value
    return filled


def _highest_number(folder: Path, name: str) -> int:
    """Highest {num} of the files in ``folder`` named after the pattern ``name``."""
    parts = _PLACEHOLDER.split(name)  # text and placeholders in turn
    for index in range(1, len(parts), 2):
        before, after = parts[index - 1], parts[index + 1]
        if parts[index] in _ALWAYS_FILLED:
            parts[index] = _ALWAYS_FILLED[parts[index]]
        elif before[-1:] in _SEPARATORS and before:  # left out with an empty value
            parts[index - 1] = before[:-1]
            parts[index] = f"(?:{re.escape(before[-1])}.+?)?"
        elif after[:1] in _SEPARATORS and after:
            parts[index + 1] = after[1:]
            parts[index] = f"(?:.+?{re.escape(after[0])})?"
        else:
            parts[index] = ".*?"
    parts[::2] = map(re.escape, parts[::2])
    pattern = re.compile("".join(parts), re.IGNORECASE)
    try:
        stems = [
            re.sub(
                r"(_stats|_unfinished)?\.(?:tiff?|png|csv|npz|mp4|avi)(?:\.json|\.frames\.csv)?$",
                "",
                path.name,
                flags=re.IGNORECASE,
            )
            for path in folder.iterdir()
        ]
    except OSError:  # not there yet
        return 0
    found = (pattern.fullmatch(stem) for stem in stems)
    return max((int(match[1]) for match in found if match), default=0)
