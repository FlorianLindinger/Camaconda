"""Installing what a camera needs: Python packages, USB drivers, vendor software."""

import html
import logging
import re
import sys
import threading
import time
from collections.abc import Iterable
from pathlib import Path
from typing import TYPE_CHECKING

from cameras import Source, camera_types, usb_camera_name, usb_driver
from cameras.base import VIDEO_DEVICE_PREFIX, package_name
from cameras.file_source import FILE_PREFIX
from cameras.simulated import SIMULATED_KEY
from pyapp.DONT_CHANGE.toolkit.log import PROBLEM
from PySide6.QtCore import QObject, QUrl, Signal, Slot
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QMessageBox
from src import config
from src.core.packages import install_description
from src.gui.sidebar.advanced import UNDO_USB_DRIVER_TEXT

if TYPE_CHECKING:
    from src.gui.main_window import MainWindow

log = logging.getLogger(__name__)

# Windows doesn't let programs explain themselves in its own prompt
_ADMIN_PROMPT_TEXT = (
    "Next, Windows asks if an app from an unknown publisher may make changes to your "
    f'device. It shows "{Path(sys.executable).name}", the program that runs Camaconda, '
    "and not the reason: it is for this camera driver. Only an administrator can "
    "confirm it."
)


class CameraInstaller(QObject):
    """Asks before each installation, runs it in the background and reports the result."""

    #: from the driver thread: action, what went wrong (else "")
    _driver_changed = Signal(str, str)

    def __init__(self, window: "MainWindow") -> None:
        super().__init__()
        self.window = window
        self._driver_change_running = False
        self._driver_changed.connect(self._on_driver_changed)

    def open_entry(self, source: Source) -> None:
        """Offer what an "Install …" or "Set up …" entry of the camera list is for."""
        if source.driver_for:
            if source.replaces_driver:
                self.switch_usb_driver(instance=source.driver_for)
            else:
                self._install_usb_driver(source)
        elif source.install_packages:
            self.install_packages(source.install_packages, _camera_install_note(source))
        elif source.setup_for:
            self._show_camera_setup(source.setup_for)

    def switch_usb_driver(
        self, vendor_ids: tuple[int, ...] | None = None, *, instance: str = ""
    ) -> None:
        """Ask, then replace the vendor's driver of a connected camera by WinUSB.

        ``vendor_ids`` limits it to the cameras of these USB vendors, ``instance`` to
        the camera with this Windows device ID.
        """
        devices = [
            device
            for device in usb_driver.cameras_to_switch()
            if (vendor_ids is None or device.vendor_id in vendor_ids)
            and instance in ("", device.instance)
        ]
        if not devices:
            QMessageBox.information(
                self.window,
                "Switch to WinUSB",
                "No connected USB3 Vision camera uses a manufacturer's driver. A camera "
                "without any driver has the entry 'Install USB driver' in the camera "
                "dropdown.",
            )
            return
        for device in devices:
            answer = QMessageBox.warning(
                self.window,
                "Switch to WinUSB",
                f"Replace the driver of this camera?\n{usb_camera_name(device)}, driver "
                f"{device.service}\n\n"
                "The manufacturer's programs (such as FlyCapture2, Spinnaker or pylon) "
                "will no longer find this camera. Camaconda then uses it without them, "
                "through Aravis. It counts as a new camera there: its calibration and "
                "settings start with the defaults.\n\n"
                f"Advanced → Camera list → {UNDO_USB_DRIVER_TEXT} brings the "
                f"manufacturer's driver back.\n\n{_ADMIN_PROMPT_TEXT}",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer == QMessageBox.StandardButton.Yes:
                self._change_usb_driver(usb_driver.SWITCH, device.instance)
                return

    def undo_usb_driver(self) -> None:
        """Ask, then remove the WinUSB driver that Camaconda gave a connected camera."""
        devices = usb_driver.cameras_to_undo()
        if not devices:
            QMessageBox.information(
                self.window,
                "Undo USB driver",
                "No connected camera uses a USB driver installed by Camaconda.",
            )
            return
        for device in devices:
            answer = QMessageBox.question(
                self.window,
                "Undo USB driver",
                f"Remove the USB driver that Camaconda installed for this camera?\n"
                f"{device.instance}\n\n"
                "Windows then uses the manufacturer's driver if it is installed. "
                f"Otherwise the camera has no driver again.\n\n{_ADMIN_PROMPT_TEXT}",
            )
            if answer == QMessageBox.StandardButton.Yes:
                self._change_usb_driver(usb_driver.UNDO, device.instance)
                return

    def install_packages(self, packages: Iterable[str], note: str) -> None:
        """Ask, then pip-install ``packages`` into this Python in the background."""
        if self.window.package_installer.running:
            log.log(PROBLEM, "Another package installation is still running")
            return
        command = install_description(tuple(packages))
        answer = QMessageBox.question(
            self.window,
            "Install Python packages",
            _with_links(
                f"Install {', '.join(packages)} for {note}\n\n"
                f"This runs (needs internet access):\n{command}"
            ),
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self._start_package_install(tuple(packages))

    def on_packages_installed(
        self, packages: tuple[str, ...], ok: bool, output: str
    ) -> None:
        names = " ".join(packages)
        if not ok:
            tail = "\n".join(output.strip().splitlines()[-6:])
            log.log(PROBLEM, f"Installing {names} failed:\n{tail}")
            return
        if any(package.startswith("PyOpenGL") for package in packages):
            log.info(f"Installed {names}. Restart Camaconda to use the 3D tab.")
        else:
            log.info(f"Installed {names}. Pick the camera in the camera dropdown.")

    def _install_usb_driver(self, source: Source) -> None:
        """Ask, then give a camera without a driver the WinUSB driver of Windows."""
        answer = QMessageBox.question(
            self.window,
            "Install USB driver",
            f"{source.description}?\n\n"
            "Windows has no driver for this camera. Camaconda can assign the WinUSB "
            "driver that is part of Windows. Nothing is downloaded and only this camera "
            f"changes.\n\n{_ADMIN_PROMPT_TEXT}\n\n"
            + (
                f"Camaconda also installs {', '.join(source.install_packages)} from the "
                "internet, which the camera needs.\n\n"
                if source.install_packages
                else ""
            )
            + "The manufacturer's programs (such as FlyCapture2, Spinnaker or pylon) don't "
            "find the camera while it uses this driver. If you want to use them, choose No "
            "and install the manufacturer's driver instead. You can undo this with "
            f"Advanced → Camera list → {UNDO_USB_DRIVER_TEXT}",
        )
        if answer == QMessageBox.StandardButton.Yes:
            self._change_usb_driver(usb_driver.INSTALL, source.driver_for)
            if source.install_packages:
                self._start_package_install(source.install_packages)

    def _change_usb_driver(self, action: str, instance: str) -> None:
        if self._driver_change_running:
            log.log(PROBLEM, "Another USB driver change is still running")
            return
        self._driver_change_running = True
        source = self.window.settings.source
        if source and not source.startswith(
            (VIDEO_DEVICE_PREFIX, FILE_PREFIX, SIMULATED_KEY)
        ):
            self.window.camera_manager.toggle_connection()  # Windows can't change the driver of an open camera

        def change() -> None:
            deadline = time.monotonic() + 5
            while self.window.state.camera is not None and time.monotonic() < deadline:
                time.sleep(0.05)  # until it is closed
            try:
                problem = usb_driver.change_driver(action, instance)
            except OSError as error:
                problem = str(error)
            self._driver_changed.emit(action, problem)

        log.info(
            f"Changing the camera's USB driver. Confirm the Windows prompt for "
            f"{Path(sys.executable).name}..."
        )
        threading.Thread(target=change, daemon=True).start()

    @Slot(str, str)
    def _on_driver_changed(self, action: str, problem: str) -> None:
        self._driver_change_running = False
        if problem:
            log.log(PROBLEM, f"USB driver: {problem}")
            QMessageBox.warning(self.window, "USB driver", problem)
            return
        self.window.state.paused_source = ""  # has another entry with the other driver
        self.window.camera_manager.update_connect_button()
        done = "removed" if action == usb_driver.UNDO else "installed"
        log.info(f"USB driver {done}. Pick the camera in the camera dropdown.")

    def _show_camera_setup(self, type_name: str) -> None:
        """Explain the vendor software a connected camera needs and where it goes."""
        cls = next((c for c in camera_types() if c.type_name == type_name), None)
        if cls is None:
            return
        folder = Path(sys.modules[cls.__module__].__file__ or "").parent
        box = QMessageBox(self.window)
        box.setWindowTitle(f"Set up {type_name}")
        box.setText(
            f"{type_name} cameras need software that can't be installed from here: "
            f"{cls.missing_software()}."
        )
        python = f"{sys.version_info.major}.{sys.version_info.minor}"
        box.setInformativeText(
            _with_links(
                (cls.setup_steps or "Install it from the manufacturer's website.")
                + (
                    f"\n\nCamaconda runs Python {python} (cp{python.replace('.', '')})."
                    if cls.not_synced_wheels
                    else "\n\nThen restart Camaconda; the camera appears in the dropdown."
                )
            )
        )
        download = (
            box.addButton("Open Download Page", QMessageBox.ButtonRole.ActionRole)
            if cls.setup_url
            else None
        )
        sdk_button = (
            box.addButton("Open SDK Folder", QMessageBox.ButtonRole.ActionRole)
            if cls.not_synced_wheels and not config.COMPILED
            else None
        )
        # the single .exe has its files in a temporary folder
        settings_button = (
            None
            if config.COMPILED
            else box.addButton(
                "Open Settings Folder", QMessageBox.ButtonRole.ActionRole
            )
        )
        switch_button = (
            box.addButton("Use Without It…", QMessageBox.ButtonRole.ActionRole)
            if any(
                device.vendor_id in cls.usb_vendor_ids
                for device in usb_driver.cameras_to_switch()
            )
            else None
        )
        box.addButton(QMessageBox.StandardButton.Close)
        box.exec()
        clicked = box.clickedButton()
        if switch_button is not None and clicked is switch_button:
            self.switch_usb_driver(cls.usb_vendor_ids)
        elif download is not None and clicked is download:
            QDesktopServices.openUrl(QUrl(cls.setup_url))
        elif sdk_button is not None and clicked is sdk_button:
            sdk_folder = cls.not_synced_sdk_folder()
            # git-ignored, so a fresh checkout doesn't have it
            sdk_folder.mkdir(exist_ok=True)
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(sdk_folder)))
        elif settings_button is not None and clicked is settings_button:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    def _start_package_install(self, packages: tuple[str, ...]) -> None:
        if self.window.package_installer.install(packages):
            log.info(f"Installing {' '.join(packages)} in the background...")


# --- Private helpers ---


def _with_links(text: str) -> str:
    """Plain text as HTML, with its web addresses as links."""
    shown = html.escape(text, quote=False).replace("\n", "<br>")
    return re.sub(r"https://[^\s<]+", r'<a href="\g<0>">\g<0></a>', shown)


def _camera_install_note(source: Source) -> str:
    """Which camera types the install is for and what vendor software they also need."""
    packages = set(source.install_packages)
    types = [
        cls
        for cls in camera_types()
        if packages
        & {package for _module, package in cls.pip_requirements}.union(
            cls.missing_packages()  # includes wheels from not_synced_sdk
        )
    ]
    note = ", ".join(cls.type_name for cls in types) or "cameras"
    vendor = [
        f"{cls.type_name}: {getattr(cls, 'install_hint', '') or 'driver'}"
        + (f" ({cls.setup_url})" if cls.setup_url else "")
        + (f"\n{cls.setup_steps}" if cls.setup_steps else "")
        for cls in types
        if cls.setup_steps
        or getattr(cls, "install_hint", "")
        not in ("", f"pip install {' '.join(map(package_name, packages))}")
    ]
    if vendor:
        note += ".\n\nThe vendor software must be installed too:\n\n" + "\n\n".join(
            vendor
        )
    else:
        note += "."
    return note
