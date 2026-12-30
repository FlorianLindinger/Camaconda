"""Sidebar "Capture → Session" part: one folder for the files of an experiment."""

from __future__ import annotations  # MainWindow only in annotations: see TYPE_CHECKING

import logging
from pathlib import Path
from typing import TYPE_CHECKING

import pyapp_api
from pyapp.DONT_CHANGE.toolkit.buttons import Button
from pyapp.DONT_CHANGE.toolkit.log import PROBLEM
from pyapp.DONT_CHANGE.toolkit.sidebar import CollapsibleSection
from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QFileDialog, QInputDialog, QLabel
from src import config
from src.core import session
from src.gui.file_naming import file_name_text

if TYPE_CHECKING:
    from src.gui.main_window import MainWindow

log = logging.getLogger(__name__)


class SessionControls:
    """Starts, continues and ends the session that new files are saved in."""

    def __init__(self, window: MainWindow) -> None:
        self._window = window
        self.status_label = QLabel()
        self.status_label.setWordWrap(True)
        self.start_button = Button(
            self._on_start_or_end,
            _START_TEXT,
            tooltip="Save all files with relative paths in a new folder of their own: "
            "snapshots, screenshots, recordings, long-term runs and M² measurements, "
            "with the camera, its calibration and the settings in session.json",
        )
        self.open_button = Button(
            self._on_open,
            "Continue Session…",
            tooltip="Save into the folder of an earlier session again",
        )
        self.notes_button = Button(
            self._open_notes, "Notes", tooltip="Open the session's notes.txt"
        )
        self._show()

    def section(self) -> CollapsibleSection:
        return CollapsibleSection(
            "Session",
            self.status_label,
            self.start_button,
            self.open_button,
            self.notes_button,
            foldable=True,
            tooltip="One folder for all files of an experiment",
        )

    def start(self, name: str) -> None:
        """Begin a session in a new folder named after the date and ``name``."""
        try:
            folder = session.start_session(file_name_text(name))
            self._window.gui_state.export_profile(folder / "settings.json")
        except OSError as error:
            session.end_session()
            log.error(f"Could not start the session: {error}")
            return
        self._begin()

    def open(self, folder: Path) -> None:
        """Continue the session in ``folder``."""
        try:
            session.open_session(folder)
        except (OSError, ValueError) as error:
            log.log(PROBLEM, f"Could not open the session: {error}")
            return
        self._begin()

    def end(self) -> None:
        """Save into the captures folder again."""
        folder = session.active_session()
        if folder is None:
            return
        self.save_details()
        session.end_session()
        log.info(f"Session ended: {folder.name}")
        self._show()
        self._window.captures.on_session_changed()

    def save_details(self) -> None:
        """Write the camera in use and its settings to session.json."""
        if session.active_session() is None:
            return
        window = self._window
        camera = window.state.camera
        version = pyapp_api.runtime_info().app_version
        try:
            session.update_session(None, {"camaconda_version": version})
            if camera is not None:
                info = window.acquisition.snapshot_info()
                info["camera_id"] = camera.calibration_key
                for key in ("quality_flags", "fit", "label"):  # of one moment
                    info.pop(key, None)
                session.update_session(camera.description, info)
        except (OSError, ValueError) as error:
            log.error(f"Could not update session.json: {error}")

    def _begin(self) -> None:
        self.save_details()
        folder = session.captures_folder()
        log.info(f"Session: new files are saved in {folder.name}")
        self._show()
        self._window.captures.on_session_changed()

    def _on_start_or_end(self) -> None:
        if session.active_session() is not None:
            self.end()
            return
        name, confirmed = QInputDialog.getText(
            self._window, "New Session", "Name, such as the sample or experiment:"
        )
        if confirmed:
            self.start(name)

    def _on_open(self) -> None:
        folder = QFileDialog.getExistingDirectory(
            self._window, "Select a session folder", str(config.CAPTURES_DIR)
        )
        if folder:  # empty if the dialog was cancelled
            self.open(Path(folder))

    def _open_notes(self) -> None:
        folder = session.active_session()
        if folder is None:
            return
        path = folder / session.NOTES_FILE
        try:
            path.touch()
        except OSError as error:  # the folder was deleted or its drive is gone
            log.log(PROBLEM, f"Could not open the notes: {error}")
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    def _show(self) -> None:
        folder = session.active_session()
        self.status_label.setText(
            "No session: files go to the captures folder"
            if folder is None
            else f"Saving in: {folder.name}"
        )
        self.status_label.setStyleSheet(
            "" if folder is None else "color: #30a46c; font-weight: 700;"
        )
        self.start_button.widget.setText(_START_TEXT if folder is None else _END_TEXT)
        self.open_button.setEnabled(folder is None)
        self.notes_button.setEnabled(folder is not None)


# --- Private helpers ---

_START_TEXT = "New Session…"
_END_TEXT = "End Session"
