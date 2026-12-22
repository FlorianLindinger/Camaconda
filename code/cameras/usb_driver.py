"""Give a USB camera without a driver the WinUSB driver that is part of Windows.

Aravis (USB3 Vision cameras) and the Seek camera work with this driver. Changing a driver
needs an administrator, so Camaconda starts itself again with one of ``ACTIONS`` and
the device as arguments (see ``main.py``) and Windows asks for permission.
"""

import os
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path

from cameras.discovery import UsbDriver, windows_usb_drivers

INSTALL = "--install-usb-driver"
SWITCH = "--switch-usb-driver"
UNDO = "--undo-usb-driver"
ACTIONS = (INSTALL, SWITCH, UNDO)
NO_PERMISSION_TEXT = (
    "Windows did not allow it. Only an administrator can change a driver. If you are "
    "not one, ask whoever manages this computer to do this step once with the camera "
    "plugged in: here in Camaconda or with Zadig (see 'Aravis' in the README). "
    "Afterwards the camera works without administrator rights."
)
RESTART_TEXT = "Restart Windows to finish the driver change."

_USB3_VISION = (
    r"USB\CLASS_EF&SUBCLASS_05"  # compatible ID, from the USB3 Vision standard
)
_SEEK = r"USB\VID_289D&PID_0011"
_WINUSB = "winusb"
_NO_DRIVER = 28  # Device Manager problem code
_MARK = "CamacondaInstalledWinUsb"  # in the device's registry key, so undo finds it
_USB_DEVICE_CLASS = "{88bae032-5a81-49f0-bc3d-a4ff138216d6}"  # the class of winusb.inf

_RESTART_NEEDED = 3010
_NOT_FOUND = 1168
_NO_PERMISSION = {
    5,  # access denied
    740,  # elevation required
    1223,  # "No" in the administrator prompt
    1260,  # blocked by a group policy
    0xE0000248,  # installing devices is blocked by a group policy
}


def cameras_without_driver() -> list[UsbDriver]:
    """Connected cameras that would work with WinUSB and have no driver at all."""
    return [
        device
        for device in _supported_cameras()
        if device.problem == _NO_DRIVER and not device.service
    ]


def cameras_to_switch() -> list[UsbDriver]:
    """Connected cameras that would work with WinUSB but have the vendor's driver."""
    return [
        device
        for device in _supported_cameras()
        if device.service and not _uses_winusb(device)
    ]


def cameras_to_undo() -> list[UsbDriver]:
    """Connected cameras whose WinUSB driver was installed by Camaconda."""
    return [
        device
        for device in _supported_cameras()
        if _uses_winusb(device) and _is_marked(device.instance)
    ]


def aravis_ready_vendor_ids() -> set[int]:
    """USB vendor IDs of connected USB3 Vision cameras that use WinUSB."""
    return {
        device.vendor_id
        for device in _supported_cameras()
        if _uses_winusb(device) and is_usb3_vision(device)
    }


def is_usb3_vision(device: UsbDriver) -> bool:
    """Whether the camera follows the USB3 Vision standard, which Aravis needs."""
    return any(name.upper() == _USB3_VISION for name in device.compatible_ids)


def change_driver(action: str, instance: str) -> str:
    """Install, switch or undo the driver of one camera; returns what went wrong, else "".

    Shows the Windows administrator prompt and blocks until done: not for the GUI thread.

    Parameters
    ----------
    action
        ``INSTALL`` (only without a driver), ``SWITCH`` (replaces the vendor's driver)
        or ``UNDO``.
    instance
        Windows device instance ID, e.g. from ``cameras_without_driver``.
    """
    code = _run_as_administrator(action, instance)
    if code == _RESTART_NEEDED:
        return RESTART_TEXT
    if code in _NO_PERMISSION:
        return NO_PERMISSION_TEXT
    if code:
        return f"Windows could not change the driver ({_error_text(code)})."

    def finished() -> bool:
        device = next((d for d in _supported_cameras() if d.instance == instance), None)
        if device is None:
            return False
        if action == UNDO:
            return not _is_marked(instance)
        return _uses_winusb(device) and device.problem == 0

    if not _wait_for(finished):
        return "The camera did not come back. Unplug it and plug it in again."
    return ""


def run_as_administrator_part(action: str, instance: str) -> int:
    """Change the driver of one camera in this (elevated) process; returns an exit code.

    Checks the camera again, so that no other device is touched and only ``SWITCH``
    replaces a driver.
    """
    find = {
        INSTALL: cameras_without_driver,
        SWITCH: cameras_to_switch,
        UNDO: cameras_to_undo,
    }[action]
    if instance not in [device.instance for device in find()]:
        return _NOT_FOUND
    try:
        restart = (_remove if action == UNDO else _install_winusb)(instance)
    except OSError as error:
        code = getattr(error, "winerror", None) or 1
        # sys.exit() takes only signed numbers
        return code - 2**32 if code >= 2**31 else code
    return _RESTART_NEEDED if restart else 0


# --- Private helpers ---


def _supported_cameras() -> list[UsbDriver]:
    if sys.platform != "win32":
        return []
    return [
        device
        for device in windows_usb_drivers()
        if is_usb3_vision(device) or _is_seek(device)
    ]


def _is_seek(device: UsbDriver) -> bool:
    name = device.instance.upper()
    # the camera data is on its first interface
    return name.startswith((_SEEK + "\\", _SEEK + "&MI_00\\"))


def _uses_winusb(device: UsbDriver) -> bool:
    return (device.service or "").casefold() == _WINUSB


def _is_marked(instance: str) -> bool:
    if sys.platform != "win32":
        return False
    import winreg

    path = rf"SYSTEM\CurrentControlSet\Enum\{instance}\Device Parameters"
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path) as key:
            winreg.QueryValueEx(key, _MARK)
    except OSError:
        return False
    return True


def _wait_for(condition: Callable[[], bool], timeout_s: float = 15) -> bool:
    deadline = time.monotonic() + timeout_s
    while not condition():
        if time.monotonic() > deadline:
            return False
        time.sleep(0.3)
    return True


def _error_text(code: int) -> str:
    from ctypes import FormatError, c_int32

    # SetupAPI errors 0xE000.... have their texts under 0x800F....
    known = 0x800F0000 | (code & 0xFFFF) if code >> 28 == 0xE else code
    return f"{FormatError(c_int32(known).value).strip()} 0x{code:X}"


def _run_as_administrator(action: str, instance: str) -> int:
    """Start this program elevated for one driver change and wait for its exit code."""
    from ctypes import Structure, WinDLL, byref, c_int, c_void_p, get_last_error, sizeof
    from ctypes.wintypes import DWORD, HANDLE, LPCWSTR, ULONG

    class ExecuteInfo(Structure):  # SHELLEXECUTEINFOW
        _fields_ = [
            ("size", DWORD),
            ("mask", ULONG),
            ("window", HANDLE),
            ("verb", LPCWSTR),
            ("file", LPCWSTR),
            ("parameters", LPCWSTR),
            ("directory", LPCWSTR),
            ("show", c_int),
            ("instance", HANDLE),
            ("id_list", c_void_p),
            ("class_name", LPCWSTR),
            ("class_key", HANDLE),
            ("hot_key", DWORD),
            ("icon", HANDLE),
            ("process", HANDLE),
        ]

    arguments = [action, instance]
    main = Path(__file__).resolve().parents[1] / "main.py"
    if not getattr(sys, "frozen", False):  # the single .exe is the program itself
        arguments.insert(0, str(main))
    info = ExecuteInfo(
        size=sizeof(ExecuteInfo),
        mask=0x40,  # SEE_MASK_NOCLOSEPROCESS: gives the process to wait for
        verb="runas",
        file=sys.executable,
        parameters=subprocess.list2cmdline(arguments),
        show=0,
    )
    if not WinDLL("shell32", use_last_error=True).ShellExecuteExW(byref(info)):
        return get_last_error() & 0xFFFFFFFF
    kernel = WinDLL("kernel32", use_last_error=True)
    kernel.WaitForSingleObject.argtypes = [HANDLE, DWORD]
    kernel.GetExitCodeProcess.argtypes = [HANDLE, c_void_p]
    kernel.CloseHandle.argtypes = [HANDLE]
    try:
        kernel.WaitForSingleObject(info.process, 0xFFFFFFFF)
        code = DWORD()
        if not kernel.GetExitCodeProcess(info.process, byref(code)):
            return get_last_error()
        return code.value
    finally:
        kernel.CloseHandle(info.process)


def _remove(instance: str) -> bool:
    """Forget the device and let Windows find it again with its best matching driver."""
    pnputil = _windows_folder() / "System32" / "pnputil.exe"
    restart = False
    for arguments in (["/remove-device", instance], ["/scan-devices"]):
        code = subprocess.run([pnputil, *arguments], check=False).returncode
        if code == _RESTART_NEEDED:
            restart = True
        elif code:
            raise OSError(None, "pnputil failed", None, code)
    return restart


def _windows_folder() -> Path:
    return Path(os.environ.get("SystemRoot", r"C:\Windows"))


def _install_winusb(instance: str) -> bool:
    """Assign Windows' own WinUSB driver to one device; True if a restart is needed."""
    import winreg
    from ctypes import (
        Structure,
        WinDLL,
        WinError,
        byref,
        c_longlong,
        c_size_t,
        c_ubyte,
        c_ulonglong,
        c_void_p,
        c_wchar,
        create_unicode_buffer,
        get_last_error,
        sizeof,
    )
    from ctypes.wintypes import BOOL, DWORD, HANDLE, LPCWSTR
    from uuid import UUID, uuid4

    class DeviceInfo(Structure):  # SP_DEVINFO_DATA
        _fields_ = [
            ("size", DWORD),
            ("class_guid", c_ubyte * 16),
            ("node", DWORD),
            ("reserved", c_size_t),
        ]

    class InstallParams(Structure):  # SP_DEVINSTALL_PARAMS_W
        _fields_ = [
            ("size", DWORD),
            ("flags", DWORD),
            ("flags_ex", DWORD),
            ("window", HANDLE),
            ("handler", c_void_p),
            ("context", c_void_p),
            ("queue", c_void_p),
            ("class_reserved", c_size_t),
            ("reserved", DWORD),
            ("driver_path", c_wchar * 260),
        ]

    class DriverInfo(Structure):  # SP_DRVINFO_DATA_W
        _fields_ = [
            ("size", DWORD),
            ("type", DWORD),
            ("reserved", c_size_t),
            ("description", c_wchar * 256),
            ("manufacturer", c_wchar * 256),
            ("provider", c_wchar * 256),
            ("date", c_longlong),
            ("version", c_ulonglong),
        ]

    setup = WinDLL("setupapi", use_last_error=True)
    newdev = WinDLL("newdev", use_last_error=True)
    setup.SetupDiCreateDeviceInfoList.argtypes = [c_void_p, HANDLE]
    setup.SetupDiCreateDeviceInfoList.restype = HANDLE
    setup.SetupDiOpenDeviceInfoW.argtypes = [HANDLE, LPCWSTR, HANDLE, DWORD, c_void_p]
    setup.SetupDiSetDeviceRegistryPropertyW.argtypes = [
        HANDLE,
        c_void_p,
        DWORD,
        c_void_p,
        DWORD,
    ]
    setup.SetupDiGetDeviceInstallParamsW.argtypes = [HANDLE, c_void_p, c_void_p]
    setup.SetupDiSetDeviceInstallParamsW.argtypes = [HANDLE, c_void_p, c_void_p]
    setup.SetupDiBuildDriverInfoList.argtypes = [HANDLE, c_void_p, DWORD]
    setup.SetupDiEnumDriverInfoW.argtypes = [HANDLE, c_void_p, DWORD, DWORD, c_void_p]
    setup.SetupDiCreateDevRegKeyW.argtypes = [
        HANDLE,
        c_void_p,
        DWORD,
        DWORD,
        DWORD,
        HANDLE,
        LPCWSTR,
    ]
    setup.SetupDiCreateDevRegKeyW.restype = HANDLE
    setup.SetupDiDestroyDeviceInfoList.argtypes = [HANDLE]
    newdev.DiInstallDevice.argtypes = [
        HANDLE,
        HANDLE,
        c_void_p,
        c_void_p,
        DWORD,
        c_void_p,
    ]

    def check(ok: object) -> None:
        if not ok:
            raise WinError(get_last_error())

    invalid = HANDLE(-1).value
    devices = setup.SetupDiCreateDeviceInfoList(None, None)
    check(devices != invalid)
    device = DeviceInfo(size=sizeof(DeviceInfo))

    def set_class(guid: str | None) -> None:
        text = create_unicode_buffer(guid) if guid else None
        check(
            setup.SetupDiSetDeviceRegistryPropertyW(
                devices,
                byref(device),
                8,  # SPDRP_CLASSGUID
                text,
                sizeof(text) if text else 0,
            )
        )

    try:
        check(setup.SetupDiOpenDeviceInfoW(devices, instance, None, 0, byref(device)))
        old_class = UUID(bytes_le=bytes(device.class_guid))
        # Windows lists only the drivers of the device's class
        set_class(_USB_DEVICE_CLASS)
        try:
            params = InstallParams(size=sizeof(InstallParams))
            check(
                setup.SetupDiGetDeviceInstallParamsW(
                    devices, byref(device), byref(params)
                )
            )
            params.flags |= 0x10000  # DI_ENUMSINGLEINF: only driver_path
            params.flags_ex |= 0x800  # DI_FLAGSEX_ALLOWEXCLUDEDDRVS
            params.driver_path = str(_windows_folder() / "INF" / "winusb.inf")
            check(
                setup.SetupDiSetDeviceInstallParamsW(
                    devices, byref(device), byref(params)
                )
            )
            class_drivers = 1  # SPDIT_CLASSDRIVER: also those without a matching ID
            check(
                setup.SetupDiBuildDriverInfoList(devices, byref(device), class_drivers)
            )
            drivers = []
            while True:
                driver = DriverInfo(size=sizeof(DriverInfo))
                if not setup.SetupDiEnumDriverInfoW(
                    devices, byref(device), class_drivers, len(drivers), byref(driver)
                ):
                    break
                drivers.append(driver)
            # the rest of the name is translated, e.g. "WinUsb-Gerät"
            matches = [
                d for d in drivers if d.description.casefold().startswith(_WINUSB)
            ]
            if len(matches) != 1:
                raise WinError(_NOT_FOUND)
            handle = setup.SetupDiCreateDevRegKeyW(
                devices, byref(device), 1, 0, 1, None, None
            )  # DICS_FLAG_GLOBAL, DIREG_DEV: the "Device Parameters" key
            check(handle != invalid)
            try:
                # libusb finds WinUSB devices by such a GUID
                winreg.SetValueEx(
                    handle,
                    "DeviceInterfaceGUIDs",
                    0,
                    winreg.REG_MULTI_SZ,
                    [f"{{{uuid4()}}}"],
                )
                winreg.SetValueEx(handle, _MARK, 0, winreg.REG_DWORD, 1)
            finally:
                winreg.CloseKey(handle)
            restart = BOOL()
            check(
                newdev.DiInstallDevice(
                    None, devices, byref(device), byref(matches[0]), 0, byref(restart)
                )
            )
            return bool(restart.value)
        except OSError:
            set_class(f"{{{old_class}}}" if old_class.int else None)
            raise
    finally:
        setup.SetupDiDestroyDeviceInfoList(devices)
