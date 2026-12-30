"""Finding cameras: the entries of the camera list and the searches behind them."""

import logging
import threading
import time
from pathlib import Path
from typing import TYPE_CHECKING

from cameras import Camera, Source, list_network_sources, list_sources
from cameras.file_source import FILE_PREFIX
from cameras.simulated import SIMULATED_KEY
from cameras.simulated.benchmark import BENCHMARK_PREFIX
from pyapp.DONT_CHANGE.toolkit.choices import SourceDropdown
from PySide6.QtCore import QObject, Signal, Slot
from PySide6.QtNetwork import QNetworkInterface
from shiboken6 import isValid
from src.gui.sidebar.advanced import SIMULATED_LABEL

if TYPE_CHECKING:
    from src.gui.main_window import MainWindow

log = logging.getLogger(__name__)

NETWORK_SEARCH_PAUSE_S = 10  # opening the camera list sooner doesn't search again


def is_install_entry(source: Source) -> bool:
    """Whether choosing ``source`` installs or explains something, not a camera."""
    return bool(source.install_packages or source.setup_for or source.driver_for)


class CameraSearch(QObject):
    """Looks for cameras, in the background where it takes long, and lists them."""

    #: from the search thread: what list_network_sources() found
    _network_searched = Signal(object)
    #: from the search thread: what list_sources() found, None after an error
    _sources_searched = Signal(object)
    #: after the search for the selected camera, also if it found nothing
    search_finished = Signal()

    def __init__(self, window: "MainWindow") -> None:
        super().__init__()
        self.window = window
        self._network_sources: dict[type[Camera], list[Source]] = {}
        self._network_search_running = False
        self._next_network_search = 0.0  # time.monotonic()
        self._network_searched.connect(self._on_network_searched)
        self.searching = False  # for the selected camera, in the background
        self._sources_searched.connect(self._on_sources_searched)

    def load_state(self) -> None:
        """Read the cameras used last, once the window has its settings."""
        self.window.state.recent_cameras = self.window.gui_state.string_list(
            "camera/recent_successes", []
        )

    def source_entries(self) -> list[tuple[str, str]]:
        """(key, description) of each entry of the camera list, looking for cameras."""
        if self.searching:  # one search at a time: the list updates when it is done
            sources = list(self.window.state.camera_sources.values())
        else:
            sources = list_sources(
                all_installs=self.window.advanced_controls.offer_package_installs.get(),
                network=self._network_sources,
            )
            self.window.state.camera_sources = {
                source.key: source for source in sources
            }
        recency = {
            key: index for index, key in enumerate(self.window.state.recent_cameras)
        }
        sources.sort(
            key=lambda source: (
                # after real cameras
                is_install_entry(source),
                source.integrated,
                -source.usb_arrival,
                recency.get(source.history_key, len(recency)),
            )
        )
        entries = [
            (source.key, source.description)
            for source in sources
            if not (
                self.window.advanced_controls.hide_integrated_camera.get()
                and source.integrated
            )
        ]
        selected = self.window.settings.source
        if selected.startswith(FILE_PREFIX):
            entries.insert(0, (selected, self.source_text(selected)))
        if self.window.advanced_controls.simulated_beam_checkbox.get():
            entries.insert(0, (SIMULATED_KEY, SIMULATED_LABEL))
        return entries

    def source_text(self, key: str) -> str:
        """What the dropdown shows for a source, without looking for cameras."""
        if key.startswith(FILE_PREFIX):
            return "Offline — " + Path(key[len(FILE_PREFIX) :]).name
        if key == SIMULATED_KEY:
            return SIMULATED_LABEL
        if key.startswith(BENCHMARK_PREFIX):
            return "Performance test"
        source = self.window.state.camera_sources.get(key)
        if source is not None:
            return source.description
        return "Looking for the camera…" if self.searching else f"{key} (not found)"

    def search_network_cameras(self) -> None:
        """Look for network cameras in the background and add them to the open list."""
        now = time.monotonic()
        if self._network_search_running or now < self._next_network_search:
            return
        # GigE cameras are wired: don't send searches into other networks
        if not (
            _has_wired_network()
            or self.window.advanced_controls.offer_package_installs.get()
        ):
            self._network_sources = {}
            return
        self._network_search_running = True

        def search() -> None:
            found = list_network_sources()
            if isValid(self):  # else the window was closed meanwhile
                self._network_searched.emit(found)

        threading.Thread(target=search, daemon=True).start()

    def search(self) -> None:
        """Look for cameras in the background, for the name of the selected one."""
        if self.searching:
            return
        self.searching = True
        all_installs = self.window.advanced_controls.offer_package_installs.get()
        network = self._network_sources

        def search() -> None:
            found = None
            try:
                found = list_sources(all_installs=all_installs, network=network)
            except Exception:
                log.exception("Could not look for cameras")
            if isValid(self):  # else the window was closed meanwhile
                self._sources_searched.emit(found)

        threading.Thread(target=search, name="camera-search", daemon=True).start()

    @Slot(object)
    def _on_network_searched(self, found: dict[type[Camera], list[Source]]) -> None:
        self._network_search_running = False
        self._next_network_search = time.monotonic() + NETWORK_SEARCH_PAUSE_S
        # an open list drops down again for new entries: not for "nothing found"
        found = {cls: sources for cls, sources in found.items() if sources}
        if found == self._network_sources:
            return
        self._network_sources = found
        for dropdown in self.window.findChildren(SourceDropdown):
            dropdown.refresh_if_open()

    @Slot(object)
    def _on_sources_searched(self, found: list[Source] | None) -> None:
        self.searching = False
        before = self.window.state.camera_sources
        if found is not None:
            self.window.state.camera_sources = {source.key: source for source in found}
        for dropdown in self.window.findChildren(SourceDropdown):
            dropdown.update_text()
            if self.window.state.camera_sources != before:  # it drops down again
                dropdown.refresh_if_open()
        self.search_finished.emit()


# --- Private helpers ---


def _has_wired_network() -> bool:
    active = (
        QNetworkInterface.InterfaceFlag.IsUp | QNetworkInterface.InterfaceFlag.IsRunning
    )
    return any(
        interface.type() == QNetworkInterface.InterfaceType.Ethernet
        and interface.flags() & active == active
        for interface in QNetworkInterface.allInterfaces()
    )
