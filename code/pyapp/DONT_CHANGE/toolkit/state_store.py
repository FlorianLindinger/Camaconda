"""Saves what the user set in the window and restores it at the next start."""

from __future__ import annotations

import builtins
import json
import logging
from collections import Counter
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol, TypeVar, runtime_checkable

from PySide6.QtCore import QByteArray, QIODevice, QObject, QSaveFile, QTimer
from PySide6.QtWidgets import QSplitter, QWidget

from .base import ValueWidget
from .saved_profile import (
    SavedProfile,
    decode_object,
    decode_value,
    encode_value,
)

if TYPE_CHECKING:
    from .windows import SidebarWindow

log = logging.getLogger(__name__)


Q = TypeVar("Q", bound=QObject)  # a Qt class looked up by GuiStateStore._named


class GuiStateStore(QObject):
    """Saves widget states on close and restores them on the next start.

    Only widgets with an ``objectName`` are saved, so that every value has a stable key.
    ValueWidgets (``get``/``set``), QSplitters, the sidebar and widgets with
    ``get_saved_state``/``restore_saved_state`` are supported.

    Parameters
    ----------
    open_profile
        Opens the saved profile; again if another instance changed it. None from it:
        nothing is saved.
    window
        The window whose widgets are saved.
    """

    APP_NAME = "app"  # in messages about files that do not fit
    PROFILE_FORMAT = "gui-settings"  # marks exported files; use your app's name

    _PENDING_PROFILE = "profile/pending"
    _SAVE_DELAY_MS = 500  # collects the changes made together, e.g. while dragging

    def __init__(
        self, open_profile: Callable[[], SavedProfile | None], window: SidebarWindow
    ) -> None:
        super().__init__(window)
        self._window = window
        self._open_profile = open_profile
        self._profile = open_profile()
        self._values = dict(self._profile.values) if self._profile else {}
        # keys changed since the last save (None: removed), applied again if another
        # instance saved in between
        self._changes: dict[str, object] = {}
        self._cleared = False
        self._save_failed = False
        self._save_timer = QTimer(self, singleShot=True, interval=self._SAVE_DELAY_MS)
        self._save_timer.timeout.connect(self.sync)
        self.do_not_save_on_next_close = False
        self._restored = False
        pending = self.value(self._PENDING_PROFILE, "", type=str)
        if isinstance(pending, str) and pending:
            try:
                values = self._decode_profile(pending)
            except (TypeError, ValueError) as error:
                log.warning(f"Could not load GUI settings: {error}")
                self.remove(self._PENDING_PROFILE)
            else:
                self.clear()
                for key, value in values.items():
                    self.setValue(key, value)
            self.sync()

    @property
    def path(self) -> Path | None:
        """The profile's file; None if nothing is saved."""
        return self._profile.path if self._profile else None

    def allKeys(self) -> list[str]:
        return sorted(self._values)

    def contains(self, key: str) -> bool:
        return key in self._values

    def value(
        self, key: str, default: object = None, type: builtins.type | None = None
    ) -> Any:  # what a widget or the app saved under this key
        """A copy of a saved value; ``type`` also converts the text of imported INI files."""
        if key not in self._values:
            return default
        value = decode_value(self._values[key])
        if type is None or isinstance(value, type):
            return value
        if type is bool:
            return str(value).lower() in ("true", "1")
        if type is list:
            return [value]
        return type(value)

    def setValue(self, key: str, value: object) -> None:
        """Save a copy of ``value`` within a second; None removes the key."""
        if value is None:
            self.remove(key)
            return
        encoded = encode_value(value)
        if key in self._values and self._values[key] == encoded:
            return
        self._values[key] = self._changes[key] = encoded
        self._save_timer.start()

    def remove(self, key: str) -> None:
        if self._values.pop(key, None) is not None:
            self._changes[key] = None
            self._save_timer.start()

    def clear(self) -> None:
        self._values.clear()
        self._changes.clear()
        self._cleared = True
        self._save_timer.start()

    def sync(self) -> bool:
        """Write the changes; False if that failed (also logged, once)."""
        self._save_timer.stop()
        if self._profile is None:
            return False
        if not self._changes and not self._cleared:
            return True
        try:
            self._replace_profile_values(self._profile)
            try:
                self._profile.save()
            except RuntimeError:  # another instance saved: keep its other changes
                profile = self._open_profile()
                if profile is None:
                    return False
                if not self._cleared:
                    self._values = dict(profile.values)
                    for key, value in self._changes.items():
                        if value is None:
                            self._values.pop(key, None)
                        else:
                            self._values[key] = value
                self._profile = profile
                self._replace_profile_values(profile)
                profile.save()
        except (OSError, RuntimeError, ValueError) as error:
            if not self._save_failed:
                log.warning(f"Could not save the GUI settings: {error}")
            self._save_failed = True
            return False
        self._changes.clear()
        self._cleared = self._save_failed = False
        return True

    def reset(self) -> None:
        """Forget the saved state; the next start uses the defaults."""
        self.do_not_save_on_next_close = True
        self.clear()
        log.info("The GUI starts with default settings next time.")

    def string_list(self, key: str, default: Sequence[str] = ()) -> list[str]:
        """A saved list of strings; ``default`` if it is missing or not a list."""
        value = self.value(key, list(default))
        if isinstance(value, str):  # an imported INI file has a one-item list as text
            return [value]
        return [str(item) for item in value] if isinstance(value, list) else [*default]

    def save_state(self) -> None:
        if self.do_not_save_on_next_close:
            # Device settings and reminders can be written directly after Reset.
            pending = self.value(self._PENDING_PROFILE)
            self.clear()
            if pending:
                self.setValue(self._PENDING_PROFILE, pending)
            self.sync()
            return
        if self._restored:  # else the window was closed at once, and has only defaults
            for key, value in self._widget_state().items():
                self.setValue(key, value)
        self.sync()

    def export_profile(self, path: Path) -> None:
        """Write the current GUI preferences and layouts as a portable JSON profile."""
        values = {
            key: value
            for key, value in self._values.items()
            if key != self._PENDING_PROFILE
        }
        for key, value in self._widget_state().items():
            values[key] = encode_value(value)
        document = {"format": self.PROFILE_FORMAT, "version": 1, "settings": values}
        encoded = (
            json.dumps(
                document,
                ensure_ascii=False,
                indent=2,
            ).encode("utf-8")
            + b"\n"
        )
        file = QSaveFile(str(path))
        if (
            not file.open(QIODevice.OpenModeFlag.WriteOnly)
            or file.write(encoded) != len(encoded)
            or not file.commit()
        ):
            raise OSError(f"Could not save {path.name}: {file.errorString()}")

    def load_profile(self, path: Path) -> None:
        """Validate and queue a portable GUI profile for the next start."""
        self.queue_profile(path.read_text(encoding="utf-8-sig"))

    def queue_profile(self, document: str) -> None:
        """Validate the text of a GUI profile and queue it for the next start."""
        self._decode_profile(document)
        self.setValue(self._PENDING_PROFILE, document)
        if not self.sync():
            raise OSError("Could not queue GUI settings for the next start.")

    @classmethod
    def check_values(cls, values: dict[str, object]) -> None:
        """Override to raise ValueError for values that the app cannot load."""

    def _widget_state(self) -> dict[str, object]:
        values: dict[str, object] = {
            "window/geometry": self._window.saveGeometry(),
            "window/state": self._window.saveState(),
        }
        for widget in self._named(QSplitter):
            values[f"splitter/{widget.objectName()}"] = widget.saveState()
        # One value that cannot be saved must not cost the others.
        for widget in self._named(ValueWidget):
            if widget.restore_closed_state:
                try:
                    values[f"value/{widget.objectName()}"] = encode_value(widget.get())
                except Exception as error:
                    log.warning(_failed("save", widget, error), exc_info=True)
        for widget in self._named(QWidget):
            if isinstance(widget, _SavesState):
                try:
                    state = encode_value(widget.get_saved_state())
                    values[f"custom/{widget.objectName()}"] = state
                except Exception as error:
                    log.warning(_failed("save", widget, error), exc_info=True)
        sidebar = self._window.sidebar
        values["sidebar/expanded"] = sidebar.is_expanded()
        values["sidebar/width"] = sidebar.get_expanded_width()
        return values

    @classmethod
    def _decode_profile(cls, document: str) -> dict[str, object]:
        profile: object = json.loads(document, object_hook=decode_object)
        if (
            not isinstance(profile, dict)
            or profile.get("format") != cls.PROFILE_FORMAT
            or profile.get("version") != 1
            or not isinstance(values := profile.get("settings"), dict)
        ):
            raise ValueError(f"Choose a {cls.APP_NAME} GUI settings JSON file.")
        if not {"window/geometry", "window/state"} <= values.keys():
            raise ValueError("The GUI profile is missing its window layout.")
        if cls._PENDING_PROFILE in values or any(
            not isinstance(value, QByteArray)
            for key, value in values.items()
            if key in {"window/geometry", "window/state"} or key.startswith("splitter/")
        ):
            raise ValueError(f"Invalid {cls.APP_NAME} GUI settings.")
        cls.check_values(values)
        return values

    def restore_state(self) -> None:
        self._restored = True
        self._warn_about_equal_names()
        if (geometry := self.value("window/geometry")) is not None:
            self._window.restoreGeometry(geometry)
        if (state := self.value("window/state")) is not None:
            self._window.restoreState(state)
        for widget in self._named(QSplitter):
            if (state := self.value(f"splitter/{widget.objectName()}")) is not None:
                widget.restoreState(state)
        for widget in self._named(ValueWidget):
            value = self.value(f"value/{widget.objectName()}")
            if value is None or not widget.restore_closed_state:
                continue
            try:
                if widget.trigger_on_restored_state:
                    widget.set_and_trigger(value)
                else:
                    widget.set(value)
            except Exception as error:
                # also of the app's on_change, e.g. because a device is off
                log.warning(_failed("restore", widget, error), exc_info=True)
        for widget in self._named(QWidget):
            if isinstance(widget, _RestoresState):
                value = self.value(f"custom/{widget.objectName()}")
                if value is not None:
                    try:
                        widget.restore_saved_state(value)
                    except Exception as error:
                        log.warning(_failed("restore", widget, error), exc_info=True)
        sidebar = self._window.sidebar
        if (expanded := self.value("sidebar/expanded")) is not None:
            sidebar.set_expanded_state(str(expanded).lower() in ("true", "1"))
        if (width := self.value("sidebar/width")) is not None:
            sidebar.set_width(int(width))

    def _replace_profile_values(self, profile: SavedProfile) -> None:
        profile.values.clear()
        profile.values.update(self._values)

    def _warn_about_equal_names(self) -> None:
        # One key per name: the last widget overwrites the values of the others.
        kinds: tuple[tuple[str, list[str]], ...] = (
            ("splitters", [w.objectName() for w in self._named(QSplitter)]),
            (
                "settings",
                [
                    w.objectName()
                    for w in self._named(ValueWidget)
                    if w.restore_closed_state
                ],
            ),
            (
                "widgets with their own saved state",
                [
                    w.objectName()
                    for w in self._named(QWidget)
                    if isinstance(w, _SavesState)
                ],
            ),
        )
        for kind, names in kinds:
            for name, count in Counter(names).items():
                if count > 1:
                    log.warning(
                        f'{count} {kind} have the object name "{name}": only the value of one '
                        "is saved. Give each its own name with setObjectName()."
                    )

    def _named(self, cls: type[Q]) -> list[Q]:
        return [w for w in self._window.findChildren(cls) if w.objectName()]


# --- Private helpers ---


def _failed(action: str, widget: QWidget, error: Exception) -> str:
    return f"Could not {action} {widget.objectName()}: {error}"


@runtime_checkable
class _SavesState(Protocol):
    """A widget with its own saved state (``custom/<objectName>`` in the store)."""

    def get_saved_state(self) -> object: ...


@runtime_checkable
class _RestoresState(Protocol):
    def restore_saved_state(self, state: object) -> None: ...
