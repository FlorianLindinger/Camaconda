"""Camera interface and registry. See README.md "Adding a camera"."""

import importlib.util
import logging
import sys
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from hashlib import sha256
from pathlib import Path
from typing import ClassVar, TypeVar, overload

import cv2
import numpy as np

from cameras import usb_driver
from cameras.discovery import (
    UsbDriver,
    connected_usb_vendor_ids,
    list_video_device_paths,
    list_video_devices,
    usb_arrival_order,
)

log = logging.getLogger(__name__)

VIDEO_DEVICE_PREFIX = "video:"  # source key of a video device, e.g. "video:1"
UNTESTED_NOTE = "untested"  # dropdown mark of camera types not yet tried on hardware
INSTALL_PREFIX = "install:"  # source key of an "install the Python packages" entry
DRIVER_PREFIX = "driver:"  # source key of an "install the USB driver" entry
SETUP_PREFIX = "setup:"  # source key of a "how to install the vendor software" entry
_DRIVER_TESTED_VENDOR_IDS = {0x1E10}  # Point Grey: worked with WinUSB and Aravis
# A type's folder for vendor files that stay on this PC (git-ignored), e.g. a downloaded wheel.
NOT_SYNCED_SDK_FOLDER = "not_synced_sdk"


@dataclass(frozen=True)
class Source:
    """One entry of the camera dropdown."""

    key: (
        str  # what create_camera() gets and the GUI remembers, e.g. "COM5" or "video:1"
    )
    description: str  # what the dropdown shows
    device_path: str = ""
    usb_arrival: int = 0
    integrated: bool = False
    install_packages: tuple[
        str, ...
    ] = ()  # pip packages to install instead of connecting
    setup_for: str = ""  # type_name whose vendor software is missing (shows the steps)
    driver_for: str = ""  # Windows device ID of a camera that needs the WinUSB driver
    replaces_driver: bool = False  # driver_for has the manufacturer's driver so far

    confirm_pairing: bool = False

    @property
    def history_key(self) -> str:
        """Prefer a hardware identity because DirectShow indices can move."""
        if self.device_path:
            return self.device_path.casefold()
        if self.key.startswith(VIDEO_DEVICE_PREFIX) and ": " in self.description:
            return VIDEO_DEVICE_PREFIX + self.description.split(": ", 1)[1].casefold()
        return self.key


class Camera:
    """Base class of all camera back ends.

    A back end converts its raw pixel values to the "% signal" scale with ``zero_level``
    (raw value shown as 0 %) and ``full_scale`` (raw value shown as 100 %).

    To add a camera type, subclass this, decorate it with ``@register_camera`` and import its
    module in ``cameras/__init__.py``. Implement ``open``/``read``/``close`` and at least one
    way to be found: ``list_sources`` + ``from_key`` (own entries in the dropdown) and/or
    ``device_name_hints`` + ``from_video_device`` (claims matching video devices).
    """

    #: Short name shown in the dropdown, e.g. "FLIR Boson".
    type_name: ClassVar[str] = "camera"
    #: Lower-case parts of video device names that belong to this type, e.g. ("boson",).
    device_name_hints: ClassVar[tuple[str, ...]] = ()
    #: True for test sources: the GUI then marks the image clearly as not real.
    is_simulated: ClassVar[bool] = False
    #: True for the type that takes every video device no other type claims (generic).
    is_fallback: ClassVar[bool] = False
    #: True for a type that also finds cameras of other types: the dropdown leaves out
    #: those that another type lists with the same serial number.
    finds_other_types: ClassVar[bool] = False
    #: False until someone checked the type on a real camera; the dropdown then says so.
    tested_on_hardware: ClassVar[bool] = True
    #: (Python module the type imports, pip package that provides it) pairs, each with its
    #: version, e.g. "pyusb==1.3.1": a new release reaches users only with a new Camaconda.
    #: Missing ones get an "Install ..." entry in the dropdown.
    pip_requirements: ClassVar[tuple[tuple[str, str], ...]] = ()
    #: (Python module, wheel file pattern) pairs for wheels only the vendor's download has
    #: (e.g. PySpin): the user puts the wheel into the type's not_synced_sdk folder, then
    #: the dropdown's "Install ..." entry installs it from there.
    not_synced_wheels: ClassVar[tuple[tuple[str, str], ...]] = ()
    #: USB vendor IDs of this type's cameras: a connected one makes the dropdown offer
    #: the missing packages or the setup steps.
    usb_vendor_ids: ClassVar[tuple[int, ...]] = ()
    #: Download page of the vendor software pip can't install, and where its files go.
    setup_url: ClassVar[str] = ""
    setup_steps: ClassVar[str] = ""

    #: Pixel pitch in µm if known (the GUI remembers a value per camera unit).
    pixel_size_um: float | None = None
    #: Frames after an exposure or gain change that can still have the old value (the
    #: camera had already taken or queued them): the app discards them.
    control_settling_frames: ClassVar[int] = 0
    #: Read the next frame on a helper thread while the current one is processed.
    #: Turn off for SDKs that must be called from the thread that opened the camera.
    read_ahead: ClassVar[bool] = True
    #: Unit of ``set_exposure``/``set_gain`` values, e.g. "µs" / "dB"; None = no control.
    exposure_unit: str | None = None
    gain_unit: ClassVar[str | None] = None
    #: Steps between the exposure limits, all by the same factor; None = any exposure.
    exposure_steps: int | None = None

    #: Raw value shown as 0 % and as 100 % (users can override both per camera).
    zero_level: float = 0.0
    full_scale: float = 255.0
    #: (zero_level, full_scale) as the camera reported them, before user overrides.
    default_power_scale: tuple[float, float] | None = None
    #: Seconds to wait after ``open()`` before checking that the camera works.
    wait_after_open_s: ClassVar[float] = 0.1
    #: Seconds without a frame before a warning (raise it for cameras that pause,
    #: e.g. during a flat-field correction), and before reconnecting.
    warn_after_no_frames_s: ClassVar[float] = 1.0
    reconnect_after_no_frames_s: ClassVar[float] = 5.0
    max_power_allowed_percent: float = 99.0
    power_warning_enabled: bool = True  # banner, red window and system alert
    power_messages_enabled: bool = True  # "Power above ... %" messages in the output
    run_self_correction_every_s: float = 0.0
    prefer_device_path: ClassVar[bool] = False
    source_identity: str = ""
    raw_calibration_suffix: str = ""
    #: Bit depth to open the camera with: the deepest offered one up to this is used,
    #: else the lowest. Set before ``open``.
    requested_bit_depth: int = 8
    #: Bit depths the camera can switch between, known after ``open``. The GUI offers
    #: the choice if there are several.
    bit_depths: tuple[int, ...] = ()
    serial_number: int | str | None = None
    dead_pixels: tuple[tuple[int, int], ...] = ()

    @property
    def supports_self_correction(self) -> bool:
        """Whether ``run_self_correction`` does anything (e.g. a Boson's FFC)."""
        return False

    @property
    def calibration_key(self) -> str:
        """Filesystem-safe key for this camera within its back end."""
        serial = self.serial_number
        identity = f"serial:{serial}" if serial is not None else self.source_identity
        return sha256(identity.encode("utf-8")).hexdigest()[:20]

    @classmethod
    def list_sources(cls) -> list[Source]:
        """Dropdown entries this type offers itself (besides claimed video devices)."""
        return []

    @classmethod
    def list_network_sources(cls) -> list[Source]:
        """Entries that need a slow network search, which runs in the background."""
        return []

    @classmethod
    def missing_packages(cls) -> tuple[str, ...]:
        """Packages from ``pip_requirements`` and found ``not_synced_wheels`` that are not installed.

        A wheel is given as its file path; a missing wheel file is not listed.
        """
        packages = [
            package
            for module, package in cls.pip_requirements
            if not module_available(module)
        ]
        for module, pattern in cls.not_synced_wheels:
            if not module_available(module):
                wheel = _compatible_wheel(cls.not_synced_sdk_folder(), pattern)
                if wheel is not None:
                    packages.append(str(wheel))
        return tuple(dict.fromkeys(packages))

    @classmethod
    def not_synced_sdk_folder(cls) -> Path:
        """This type's folder for vendor files that stay on this PC (git-ignored)."""
        module_file = sys.modules[cls.__module__].__file__ or ""
        return Path(module_file).parent / NOT_SYNCED_SDK_FOLDER

    @classmethod
    def missing_software(cls) -> str | None:
        """What must be installed before this type can work (shown in the dropdown)."""
        return None

    @classmethod
    def has_camera(cls) -> bool:
        """Whether a camera may be behind a video device without a device path.

        Such devices are drivers, which Windows also lists while no camera is
        connected. Override it if the SDK can tell.
        """
        return True

    @classmethod
    def from_key(cls, key: str) -> "Camera | None":
        """The camera for one of this type's own source keys, else ``None``."""
        return None

    @classmethod
    def from_video_device(cls, index: int, name: str) -> "Camera | None":
        """The camera for video device ``index`` named ``name``, or ``None`` to pass."""
        return None

    def open(self) -> None:
        """Connect. Raise an exception (ideally ``ConnectionError``) if that fails."""
        raise NotImplementedError

    def read(self) -> np.ndarray | None:
        """The next 2-D frame, or ``None`` if there is none right now."""
        raise NotImplementedError

    def is_connected(self) -> bool:
        return True

    def set_exposure(self, value: float) -> None:
        """Only called if ``exposure_unit`` is set (from the camera thread)."""
        raise NotImplementedError

    def set_gain(self, value: float) -> None:
        """Only called if ``gain_unit`` is set (from the camera thread)."""
        raise NotImplementedError

    def actual_exposure(self) -> float | None:
        """The exposure in use as the camera reports it; None = it can't tell."""
        return None

    def actual_gain(self) -> float | None:
        """The gain in use as the camera reports it; None = it can't tell."""
        return None

    def exposure_limits(self) -> tuple[float, float] | None:
        """(shortest, longest) exposure in ``exposure_unit``, known after ``open``.

        Sets the range of the GUI's exposure slider. The GUI also starts a camera type it
        has never seen with the shortest exposure, so a strong beam can't saturate (or
        damage) the sensor before anyone touched the setting. None = unknown.
        """
        return None

    def nearest_exposure(self, value: float) -> float:
        """The exposure the camera really uses for ``value`` (see ``exposure_steps``)."""
        return value

    def gain_limits(self) -> tuple[float, float] | None:
        """(lowest, highest) gain in ``gain_unit``, known after ``open``; None = unknown."""
        return None

    def minimum_exposure(self) -> float | None:
        limits = self.exposure_limits()
        return limits[0] if limits is not None else None

    def choose_bit_depth(self, offered: Iterable[int]) -> int | None:
        """Note the ``offered`` depths and pick the one for ``requested_bit_depth``."""
        self.bit_depths = tuple(sorted(set(offered)))
        if not self.bit_depths:
            return None
        return max(
            (bits for bits in self.bit_depths if bits <= self.requested_bit_depth),
            default=self.bit_depths[0],
        )

    def run_self_correction(self) -> None:
        """Camera-internal background correction (e.g. a flat field correction)."""

    def close(self) -> None:
        """Release the camera. Must be safe to call more than once and after a failed open."""

    @property
    def description(self) -> str:
        return self.type_name


def register_camera(cls: type[Camera]) -> type[Camera]:
    """Class decorator: make a camera type known to the dropdown and ``create_camera``."""
    if cls not in _camera_types:
        _camera_types.append(cls)
    return cls


def camera_types() -> list[type[Camera]]:
    """Registered types in registration order, the fallback type last."""
    return sorted(_camera_types, key=lambda cls: cls.is_fallback)


def camera_type_for_device(name: str) -> type[Camera] | None:
    """The registered type whose ``device_name_hints`` match a video device name."""
    lowered = name.casefold()
    for cls in camera_types():
        if any(hint in lowered for hint in cls.device_name_hints):
            return cls
    return None


def list_network_sources() -> "dict[type[Camera], list[Source]]":
    """The network cameras of each type, for ``list_sources``. Takes about a second."""
    return {cls: _own_sources(cls, cls.list_network_sources) for cls in camera_types()}


def list_sources(
    all_installs: bool = False,
    *,
    network: "Mapping[type[Camera], Sequence[Source]] | None" = None,
) -> list[Source]:
    """All dropdown entries: video devices (with detected type), then each type's own.

    Entries for cameras that need another USB driver follow, then install and setup entries for
    camera types with a connected USB camera, or for every type missing software if
    ``all_installs``. An error in one type is
    logged and leaves the entries of the others, see also ``discovery_errors``.
    ``network`` adds the network cameras found by ``list_network_sources``.
    """
    sources = []
    devices = list_video_device_paths()
    arrivals = usb_arrival_order([path for _, path in devices if path])
    own_sources: dict[type[Camera], list[Source]] = {
        cls: [*_own_sources(cls, cls.list_sources), *(network or {}).get(cls, ())]
        for cls in camera_types()
    }
    serials = {
        _key_serial(source)
        for cls, own in own_sources.items()
        if not cls.finds_other_types
        for source in own
    }
    for index, (name, path) in enumerate(devices):
        cls = camera_type_for_device(name)
        type_text = ""
        if cls is not None:
            # without a path it is only a driver: skip it if the type lists the camera
            # itself, by serial number, or if no camera is behind it
            if not path and (
                own_sources[cls] or not _ask_type(cls, cls.has_camera, True)
            ):
                continue
            missing = _ask_type(cls, cls.missing_software, None)
            notes = [cls.type_name]
            if not cls.tested_on_hardware:
                notes.append(UNTESTED_NOTE)
            if missing:
                notes.append(f"needs {missing}")
            type_text = f" ({', '.join(notes)})"
        elif path.casefold().startswith(_SOFTWARE_DEVICE_PATH):
            type_text = " (virtual)"
        integrated = any(
            hint in name.casefold()
            for hint in (
                "integrated",
                "built-in",
                "builtin",
                "internal camera",
                "internal webcam",
            )
        )
        sources.append(
            Source(
                _video_key(path)
                if path and cls and cls.prefer_device_path
                else f"{VIDEO_DEVICE_PREFIX}{index}",
                f"{index}: {name}{type_text}",
                path,
                arrivals.get(path, 0),
                integrated,
            )
        )
    if not devices:
        for node in sorted(Path("/dev").glob("video[0-9]*")):
            index = node.name.removeprefix("video")
            if index.isdecimal():
                sources.append(
                    Source(f"{VIDEO_DEVICE_PREFIX}{index}", f"Camera {index}")
                )
    for cls in camera_types():
        own = own_sources[cls]
        if cls.finds_other_types:
            own = [source for source in own if _key_serial(source) not in serials]
        if not cls.tested_on_hardware:
            own = [
                replace(source, description=f"{source.description} [{UNTESTED_NOTE}]")
                for source in own
            ]
        sources += own
    drivers = _driver_sources()
    offered = {source.install_packages for source in drivers}
    installs = [
        source
        for source in _install_sources(all_installs)
        if not source.install_packages or source.install_packages not in offered
    ]
    return sources + drivers + installs


def usb_camera_name(device: UsbDriver) -> str:
    """What to call a camera of which only the USB driver is known."""
    cls = _type_of_vendor(device.vendor_id)
    name = cls.type_name if cls is not None else "USB3 Vision camera"
    tested = device.vendor_id in _DRIVER_TESTED_VENDOR_IDS
    return name if tested else f"{name} [{UNTESTED_NOTE}]"


def discovery_errors() -> dict[str, str]:
    """Why the last ``list_sources`` could not look for cameras, by type name."""
    return dict(_discovery_errors)


def create_camera(key: str) -> Camera:
    """The (not yet opened) camera for a source key. The camera type is detected."""
    if key.startswith(VIDEO_DEVICE_PREFIX):
        devices = list_video_device_paths()
        if key.startswith("video:path:"):
            matches = [
                i
                for i, (_, path) in enumerate(devices)
                if path and _video_key(path) == key
            ]
            if len(matches) != 1:
                raise ConnectionError("Selected video path is unavailable or ambiguous")
            index = matches[0]
            name = devices[index][0]
        else:
            index = int(key[len(VIDEO_DEVICE_PREFIX) :])
            names = list_video_devices()
            name = names[index] if 0 <= index < len(names) else ""
        matching = camera_type_for_device(name)
        candidates = [matching] if matching is not None else []
        candidates += [cls for cls in camera_types() if cls is not matching]
        for cls in candidates:
            camera = cls.from_video_device(index, name)
            if camera is not None:
                path = devices[index][1] if 0 <= index < len(devices) else ""
                camera.source_identity = path.casefold() or key
                return camera
    for cls in camera_types():
        camera = cls.from_key(key)
        if camera is not None:
            camera.source_identity = key
            return camera
    raise ValueError(f'Unknown camera source "{key}"')


def package_name(package: str) -> str:
    """The name in a requirement such as "pyusb==1.3.1"."""
    return package.partition("==")[0]


def module_available(name: str) -> bool:
    """True if ``import name`` would find the module (without importing it)."""
    if name in sys.modules:
        return True
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ValueError):
        return False


def to_grayscale(frame: np.ndarray) -> np.ndarray:
    """Return a 2-D frame. Color (BGR/BGRA) frames are converted with OpenCV."""
    frame = np.asarray(frame)
    if frame.ndim == 2:
        return frame
    if frame.ndim == 3 and frame.shape[2] == 1:
        return frame[:, :, 0]
    if frame.ndim == 3 and frame.shape[2] == 3:
        return cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    if frame.ndim == 3 and frame.shape[2] == 4:
        return cv2.cvtColor(frame, cv2.COLOR_BGRA2GRAY)
    raise ValueError(f"Unsupported frame shape {frame.shape}")


T = TypeVar("T")
D = TypeVar("D")


@overload
def try_call(function: Callable[[], T]) -> T | None: ...
@overload
def try_call(function: Callable[[], T], default: D) -> T | D: ...
def try_call(function: Callable[[], T], default: D | None = None) -> T | D | None:
    """Call ``function`` and return ``default`` if it raises (for optional camera features)."""
    try:
        return function()
    except Exception:  # noqa: BLE001
        return default


# --- Private helpers ---

_camera_types: list[type[Camera]] = []
#: errors of camera types already logged: the dropdown lists the cameras often
_logged_errors: set[tuple[str, str]] = set()
#: errors of the last search, by type name; none for types that were searched
_discovery_errors: dict[str, str] = {}
#: device paths of cameras that a program provides, e.g. for a phone's camera
_SOFTWARE_DEVICE_PATH = "\\\\?\\root#"


def _own_sources(
    cls: type[Camera], list_function: Callable[[], list[Source]]
) -> list[Source]:
    def search() -> list[Source]:
        try:
            sources = list_function()
        except Exception as error:
            _discovery_errors[cls.type_name] = f"{type(error).__name__}: {error}"
            raise
        _discovery_errors.pop(cls.type_name, None)
        return sources

    return _ask_type(cls, search, [])


def _ask_type(cls: type[Camera], function: Callable[[], T], default: D) -> T | D:
    """``function()`` of a camera type; ``default`` and a log entry if it raises."""
    try:
        return function()
    except Exception as error:  # must not hide the other cameras
        problem = (cls.type_name, repr(error))
        if problem not in _logged_errors:
            _logged_errors.add(problem)
            message = f"Could not look for {cls.type_name} cameras"
            if isinstance(error, (ImportError, OSError)):
                # a missing DLL or driver, not a bug: a traceback would not help
                log.warning(f"{message}: {error}")
            else:
                log.exception(message)
        return default


def _driver_sources() -> list[Source]:
    """An entry for each connected camera that needs the WinUSB driver of Windows."""
    sources = []
    for device in try_call(usb_driver.cameras_without_driver, []):
        cls = _type_of_vendor(device.vendor_id)
        packages = ()
        if cls is not None and not usb_driver.is_usb3_vision(device):
            packages = _ask_type(cls, cls.missing_packages, ())  # Aravis needs none
        what = "USB driver and Python packages" if packages else "USB driver"
        sources.append(
            Source(
                DRIVER_PREFIX + device.instance,
                f"Install {what}: {usb_camera_name(device)}",
                driver_for=device.instance,
                install_packages=packages,
            )
        )
    for device in try_call(usb_driver.cameras_to_switch, []):
        if _needs_vendor_software(device.vendor_id):
            sources.append(
                Source(
                    DRIVER_PREFIX + device.instance,
                    "Use without the manufacturer's software: "
                    f"{usb_camera_name(device)} (changes its USB driver)",
                    driver_for=device.instance,
                    replaces_driver=True,
                )
            )
    return sources


def _needs_vendor_software(vendor_id: int) -> bool:
    """Whether no camera type can use this vendor's cameras until the user gets software.

    False if a type is ready or only lacks packages that Camaconda can install itself.
    """
    return all(
        not _ask_type(cls, cls.missing_packages, ())
        and _ask_type(cls, cls.missing_software, None)
        for cls in camera_types()
        if vendor_id in cls.usb_vendor_ids
    )


def _type_of_vendor(vendor_id: int) -> type[Camera] | None:
    types = (cls for cls in camera_types() if vendor_id in cls.usb_vendor_ids)
    return next(types, None)


def _install_sources(all_installs: bool) -> list[Source]:
    """Install entries (one per missing pip package set) and vendor-software setup entries."""
    connected = connected_usb_vendor_ids()
    # these work through Aravis without the vendor software
    ready = try_call(usb_driver.aravis_ready_vendor_ids, set())
    groups: dict[tuple[str, ...], list[type[Camera]]] = {}
    setups = []
    for cls in camera_types():
        seen = bool(connected.intersection(cls.usb_vendor_ids))
        packages = _ask_type(cls, cls.missing_packages, ())
        if packages and (all_installs or seen):
            groups.setdefault(packages, []).append(cls)
        elif (all_installs or seen) and not packages:
            missing = _ask_type(cls, cls.missing_software, None)
            if not all_installs and ready.intersection(cls.usb_vendor_ids):
                continue
            if missing:
                found = "matching USB device found, " if seen else ""
                setups.append(
                    Source(
                        SETUP_PREFIX + cls.type_name,
                        f"Set up {cls.type_name} ({found}needs {missing})",
                        setup_for=cls.type_name,
                    )
                )
    sources = []
    for packages, types in groups.items():
        names = ", ".join(cls.type_name for cls in types)
        if any(connected.intersection(cls.usb_vendor_ids) for cls in types):
            names += " (matching USB device found)"
        untested = (
            f" [{UNTESTED_NOTE}]"
            if not all(cls.tested_on_hardware for cls in types)
            else ""
        )
        sources.append(
            Source(
                INSTALL_PREFIX + "+".join(package_name(p) for p in packages),
                f"Install support: {names} (pip install {' '.join(_shown_package(p) for p in packages)}){untested}",
                install_packages=packages,
            )
        )
    return sources + setups


def _compatible_wheel(folder: Path, pattern: str) -> Path | None:
    """The newest wheel below ``folder`` matching ``pattern`` that fits this Python, else None."""
    python = {
        f"cp{sys.version_info.major}{sys.version_info.minor}",
        f"py{sys.version_info.major}{sys.version_info.minor}",
        f"py{sys.version_info.major}",
    }
    # Wheel names end with -<python tag>-<abi tag>-<platform tag>.whl; a vendor zip
    # often holds wheels for several Python versions.
    wheels = [
        path
        for path in folder.rglob(pattern)
        if path.suffix == ".whl"
        and python.intersection(path.stem.split("-")[-3].split("."))
    ]
    return max(wheels, key=lambda path: path.name, default=None)


def _shown_package(package: str) -> str:
    """A package as the dropdown shows it: a wheel by its file name, not its full path."""
    return Path(package).name if package.endswith(".whl") else package_name(package)


def _key_serial(source: Source) -> str:
    """The end of the source key: the serial number for types that know it."""
    return source.key.rpartition(":")[2].casefold()


def _video_key(path: str) -> str:
    return "video:path:" + sha256(path.casefold().encode()).hexdigest()[:20]
