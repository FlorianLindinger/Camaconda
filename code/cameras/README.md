# Camera back ends

Each camera type Camaconda supports lives in its own folder here. Importing the package
(`import cameras`) registers all of them; the GUI then only talks to the `Camera` interface.
Which cameras need what from the user (drivers, vendor software) is in the main
README under [Supported cameras](../../README.md#supported-cameras) and
[Vendor SDKs and drivers](../../README.md#vendor-sdks-and-drivers).

## What is where

| Path | Purpose |
| --- | --- |
| `base.py` | The `Camera` base class, the dropdown entries (`Source`), the registry (`@register_camera`, `list_sources()`, `create_camera()`). |
| `sdk_camera.py` | `SdkCamera`: shared base for cameras reached through a vendor SDK. One dropdown entry per camera, keyed by serial number, and the "SDK missing" message. |
| `discovery.py` | Finding devices: video device names and paths (Windows DirectShow), USB vendor IDs and arrival order, FLIR COM ports. |
| `check.py` | The camera test, see [Test a camera](#test-a-camera). |
| `Test a camera.cmd` | Double-click: shows the connected cameras and tests the one you pick. |
| `Test performance.cmd` | Double-click: how many frames per second Camaconda reaches on this computer, without a camera. |
| `Test camera code without cameras.cmd` | Double-click: the automatic tests of the camera types. |
| `__init__.py` | Imports every type folder. A new folder must be added to its list. |
| `template_company_series/` | The folder to copy for a new camera, with the full list of what to implement ([its README](template_company_series/README.md)). |
| `<company>_<series>/` | One camera type: `camera.py` (the class) and `settings.py` (its fixed values: pixel values for 0/100 %, resolution, timeouts, SDK paths). |

## The camera types

| Folder | Type name | Reached through | Python packages (`pip_requirements`) |
| --- | --- | --- | --- |
| `flir_boson/` | FLIR Boson | Video device + its COM port (own serial protocol, [README](flir_boson/README.md)) | none (`pyserial` is in the app's packages) |
| `flir_pointgrey/` | FLIR / Point Grey | FlyCapture2 (C library) or Spinnaker/PySpin | PySpin: a wheel from FLIR's Spinnaker download, put into `not_synced_sdk/` (`not_synced_wheels`) |
| `hikmicro_mini2/` | HIKMICRO Mini2 | Video device (raw sensor counts in the UVC stream) | none |
| `seek_thermal_compactpro/` | Seek Thermal CompactPRO | USB with the WinUSB driver | `pyusb`, `libusb` |
| `dataray_wincam/` | DataRay WinCam | DataRay's ActiveX control | none (`comtypes` is in the app's packages) |
| `basler/` | Basler | `SdkCamera` | `pypylon` |
| `allied_vision/` | Allied Vision | `SdkCamera` + Vimba X | `vmbpy` |
| `ids_industrial/` | IDS peak | `SdkCamera` + IDS peak | `ids-peak`, `ids-peak-ipl` |
| `thorlabs_scientific/` | Thorlabs scientific | ThorCam's SDK (`DLL_DIR` in its settings) | ThorCam's `thorlabs_tsi_sdk` |
| `aravis/` | Aravis | Bundled native Windows Aravis runtime for GigE Vision and USB3 Vision | none |
| `genicam_gentl/` | GenICam | A vendor's GenTL producer (`.cti`) | `harvesters` |
| `pylablib_scientific/` | Thorlabs DCx / IDS uEye (and DCAM, PCO, Andor) | pylablib + the vendor driver | `pylablib` |
| `generic/` | generic camera | OpenCV, for every video device no other type claims (`is_fallback`) | none |
| `file_source/` | Offline | Saved Camaconda TIFFs, played back without a camera | none |
| `simulated/` | simulated beam | A generated test image (`is_simulated`: the GUI marks it as not real) | none |

Types with `tested_on_hardware = False` (every `SdkCamera` type unless it says otherwise, the
DataRay, HIKMICRO and Seek types) were written from the vendors' documentation and show as
*untested* in the dropdown.

## Test a camera

`check.py` tests any camera type the way Camaconda uses it. Close Camaconda and other programs that
use the camera, then double-click `Test a camera.cmd` and pick the camera by its number.
`Test this camera.cmd` in `template_company_series/` does the same for the cameras of the folder it is
in, also before the type is registered. Copied with the template, it tests your new type.

Or run it in the `code` folder:

```powershell
$python = ".\pyapp\generated\.venv\Scripts\python.exe"
& $python -m cameras.check --list
& $python -m cameras.check --camera "<key from the list>" --guided
```

| Step | What it checks |
| --- | --- |
| Search, connection, reopening | In the camera list, time to open and to the first frame, `close()` twice, a second `open()` |
| Frames | 2-D array, constant format, used bits, range on the 0 to 100 % scale, frame rate, missing and repeated frames, `read()` returning a reused buffer |
| Exposure and gain | The camera reports the set value, the brightness changes, and how many old frames follow. It names the `control_settling_frames` to set. |
| `--guided` | Darkness (`zero_level`), saturation (`full_scale`), unplugging and plugging in |

`--simulate` tries it without a camera. **Advanced → Debug → Test Camera…** runs the same test in
Camaconda. The report leaves out serial numbers and device paths. An exit code of 1 means that a step
failed.

## Test Aravis with a Point Grey camera on Windows

Close other programs using the camera. Run these in the `code` folder with Camaconda's
Python environment after Setup:

```powershell
$python = ".\pyapp\generated\.venv\Scripts\python.exe"
& $python -m cameras.aravis.check --list
& $python -m cameras.aravis.check --device "<serial or device ID>" --frames 60 --timeout 15
```

The probe lists the camera and its transport, starts acquisition with the current camera
settings, and prints the frame dimensions, dtype, range and measured FPS. Set the camera to
continuous acquisition with an unpacked monochrome format before streaming. Use
`--simulate` to exercise the runtime without a camera. To test Camaconda, select the camera's
**Aravis** entry, and check live frames, exposure, gain and bit depth.

## How a camera gets into the dropdown

1. **Video devices** (webcams, UVC, thermal cameras with a video stream): each type lists
   lower-case parts of device names in `device_name_hints`; the first matching type gets the
   device through `from_video_device()`. `generic` takes whatever is left.
2. **Own entries**: types with their own discovery (SDKs, COM ports, USB) return entries from
   `list_sources()` and open them again with `from_key()`.
3. **Install and set-up entries**: when a camera with one of a type's `usb_vendor_ids` is
   plugged in and its packages or vendor software are missing, the dropdown ends with
   *Install support: ...* or *Set up ...*. *Advanced → Camera list → List installs for all camera types*
   shows them for every type (network cameras have no USB ID).

## Python packages of a camera type

A type's packages are declared once, in its `camera.py`:

```python
# (module to import, package to install)
pip_requirements = (("usb", "pyusb==1.3.1"), ("libusb", "libusb==1.0.29.post7"))
```

Give each package a fixed version that runs on every Python version Camaconda supports (3.10 and
later). A new release of the package then reaches users only after someone has changed the number here.

They are not in `code/pyapp/developer_settings.py`, so users only get the packages of the
cameras they have. *Install support: ...* installs the missing ones into Camaconda's
environment: started through the launcher with `pyapp_api.add_packages` (not recorded in
`uv.lock`; the dev tool *sync* removes them again), otherwise with pip or `uv pip`
(`src/core/packages.py`). Put a package into `packages` in `developer_settings.py` only when
every user needs it. Import a camera's packages inside its methods, never at module level:
`import cameras` must work without any of them.

## Vendor software

Drivers, SDK installers and DLLs never go into the repository: their licences don't allow
passing them on, and each user installs them once. A type describes them with
`missing_software()` (what is missing, shown in the dropdown), `setup_url` and `setup_steps`
(the *Set up* entry). Paths that differ per PC (DLL folders, `.cti` files) are settings in
the type's `settings.py`.

A Python wheel that only the vendor's download has (PySpin) goes into the type's
`not_synced_sdk/` folder, which Git ignores (`/code/cameras/*/not_synced_sdk/`) and Ruff and
Pyrefly skip. The type names it in `camera.py`:

```python
# (module to import, wheel file name pattern)
not_synced_wheels = (("PySpin", "spinnaker_python-*.whl"),)
```

While the module is missing and no wheel is there, the *Set up* entry shows `setup_steps` and
an *Open SDK Folder* button. Once a wheel for Camaconda's Python version is in the folder (also
in a subfolder, e.g. the unzipped download), the entry becomes *Install support: ...* and
installs the wheel like any other package.

## Adding or changing a camera

- New type: copy `template_company_series/` and follow [its README](template_company_series/README.md):
  required and optional members, registration and how to test with and without hardware.
- A vendor SDK with serial numbers: subclass `SdkCamera` (see `basler/`).
- Tests are in `code/tests/test_cameras.py`; a fake SDK module or device is enough (see
  the Basler, pylablib and Seek tests). Set `tested_on_hardware = True` only after a real
  camera ran through the checks in the template's README.

## Device test record

Copy this table into the test notes for each model and acquisition mode. Record the date,
Camaconda revision, camera model, Windows version, driver, SDK and connection type. Use
pass, fail, skipped or unsupported for each result. Keep serial numbers and raw captures
in local lab records.

| Check | What to record | Result |
| --- | --- | --- |
| Discovery and connection | Device list entry, selected model, time to first frame | Pending |
| Image format | Width × height, dtype, bit depth, dark and full-scale values, observed FPS | Pending |
| Controls | Requested and reported exposure and gain with units, effect on image, any rejected writes | Pending |
| Calibration | Reference and active pixel sizes, background captured at known settings, response after changing exposure | Pending |
| Recording | Duration, frame count, drops, disk space used, comparison of first and last frames in Offline | Pending |
| Recovery | Disconnect message, time to reconnect, first resumed frame and Long-term interruption count | Pending |
| Shutdown | Camera released and available to a second application | Pending |
