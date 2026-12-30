# Camaconda

[![App checks](https://github.com/FlorianLindinger/Camaconda/actions/workflows/pyapp-app-checks.yml/badge.svg?branch=main)](https://github.com/FlorianLindinger/Camaconda/actions/workflows/pyapp-app-checks.yml?query=branch%3Amain)
[![Release](https://img.shields.io/github/v/release/FlorianLindinger/Camaconda)](https://github.com/FlorianLindinger/Camaconda/releases)
[![Python 3.12](https://img.shields.io/badge/python-3.12-3776AB?logo=python&logoColor=white)](#vendor-sdks-and-drivers)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)
[![DOI](https://img.shields.io/badge/DOI-10.5281%2Fzenodo.25640732-blue)](https://doi.org/10.5281/zenodo.25640732)
[![uv](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/uv/main/assets/badge/v0.json)](https://github.com/astral-sh/uv)
[![Ruff](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json)](https://github.com/astral-sh/ruff)
[![Pyrefly](https://img.shields.io/endpoint?url=https://pyrefly.org/badge.json)](https://github.com/facebook/pyrefly)

Camaconda is a live laser beam profiler for Windows. It displays a camera image in false
color, fits a rotated two-dimensional Gaussian, measures ISO 11146 second-moment widths
(D4σ) and D80, plots profiles and trends over time, warns when the camera approaches
saturation, and saves snapshots, recordings and long-term measurements.

![Camaconda showing a tilted Gaussian fit and beam contours beside three live Metrics plots](https://raw.githubusercontent.com/FlorianLindinger/Camaconda/media/camaconda.png)

*Simulated beam with live history in the Metrics tab.* **1** Camera or simulator selection.
**2** Peak camera power as a percentage of the configured camera range.
**3** Dashed 1/e² ellipse from the Gaussian fit. **4** Measured contours: white marks 50 % of
peak power and orange marks 13.5 %. **5** Live plots of power and beam width; more can be added.

![Camaconda showing a 3D view of a beam beside its horizontal and vertical profiles](https://raw.githubusercontent.com/FlorianLindinger/Camaconda/media/camaconda_3d_profile.png)

*Simulated beam with a weaker second spot: the 3D tab beside Profile Mean. The grid in the 3D view is
the Gaussian fit, white above and black below the measured surface. The dashed lines are the same
fit.*

## Contents

- [Features](#features)
- [Demos](#demos)
- [Installation](#installation)
- [Supported cameras](#supported-cameras)
- [User guide](#user-guide)
- [Saved data](#saved-data)
- [Development](#development)
- [Citing Camaconda](#citing-camaconda)
- [Unsigned .exe](#unsigned-exe)
- [Privacy](#privacy)
- [License](#license)

## Features

- **Beam measurements:** rotated or symmetric Gaussian fit (1/e² diameters, ellipticity,
  angle, center, fit error), ISO 11146 D4σ widths, D80, centroid, peak position and M².
- **Views:** full image and region of interest, profiles, metrics over time, 3D surface and
  live difference against a reference.
- **Alignment:** distance of the beam from a target position, also full screen.
- **Capture:** snapshots with raw data and metadata, raw TIFF and video recordings, annotated
  screenshots, long-term measurements as CSV, and session folders with labeled files.
- **Power warnings:** high-power banner, saturated-pixel highlighting and optional automatic
  exposure reduction.
- **Cameras:** FLIR Boson, FLIR/Point Grey machine-vision cameras, generic Windows video
  devices and several vendor SDKs, plus a simulated beam for testing.

Camera power in Camaconda is always a percentage of the configured camera range,
`100 × (counts − zero) / (full scale − zero)`. It depends on exposure, gain, detector
response and beam area. It is not optical power in watts and does not establish a safe
exposure limit.

## Demos

Both recordings use Camaconda's simulated camera.

### Moving beam and live Metrics

![Moving simulated beam beside the live Metrics plots as the image zooms and camera gain changes](https://raw.githubusercontent.com/FlorianLindinger/Camaconda/media/camaconda_live_demo.webp)

The beam moves across the image and changes its shape as the **Metrics** tab tracks its power
and width. Zoom changes the part of the image being analyzed. Increasing camera gain
raises the peak on both the power bar and the Peak power plot.

### 3D surface and beam profiles

![Rotating 3D beam surface beside horizontal and vertical peak profiles in Camaconda](https://raw.githubusercontent.com/FlorianLindinger/Camaconda/media/camaconda_3d_demo.webp)

Rotate the 3D surface to see the main beam and its weaker reflection. **Profile Max** shows
the peak signal along both axes beside the surface.

## Installation

### Launcher (recommended, no installation required)

1. Download `Camaconda-<version>.zip` from the
   [latest release](https://github.com/FlorianLindinger/Camaconda/releases/latest). To avoid a
   Windows warning, right-click the ZIP, choose **Properties** and tick **Unblock**. Extract it to
   the folder where Camaconda should stay.
2. Run `Setup - run first and after folder move.cmd` once.
3. Start Camaconda with the **Camaconda** shortcut. **Camaconda (with
   Terminal)** keeps a terminal open for troubleshooting.

The first start installs uv, Python 3.12 and the required packages for the current Windows
user without administrator rights. Run Setup again after moving the folder.

### Single .exe (quick try without Setup)

When available as a release asset, `Camaconda-<version>-windows.exe` is an optional download
that runs without Setup. We attach it after testing that build with a real camera. The ZIP above
is the recommended download. The executable takes about 10 seconds to start because it unpacks
itself each time. Windows may warn about it
because it is [not signed](#unsigned-exe). Captures, settings and camera calibration go to
`Documents\Camaconda`, so you can move the `.exe` or replace it with a newer one.

It supports FLIR Boson, generic Windows video devices and, with FlyCapture2 installed, FLIR / Point
Grey cameras. For cameras that need an extra Python package, choose **Install support** in the camera
dropdown: it downloads the package once (needs internet access). Cameras that need a wheel file from
the manufacturer (Spinnaker) work only with the launcher version above.

#### Uninstall the single .exe

Close Camaconda and delete:

1. the `.exe`
2. `Documents\Camaconda` (**Advanced → Open Data Folder**): settings (`gui-state.json`), camera
   calibrations (`cameras`), captures and logs. Keep what you still need
3. `%LOCALAPPDATA%\Camaconda`: icons, installed camera packages and the unpacked Aravis camera driver

### Existing Python environment

Python 3.10 or newer with:

```
pip install PySide6 pyqtgraph "PyOpenGL<4" numpy opencv-python tifffile pyserial comtypes
# optional, Seek Thermal: pip install pyusb==1.3.1 libusb==1.0.29.post7
```

Start with `python code/main.py`.

### First steps

1. Select a camera with **Choose camera…** on the image or in the source list at the top of the
   sidebar. To try the application without hardware, enable
   **Advanced → Debug → Debug: Simulated beam**.
2. Adjust exposure and gain until the peak stays below 100 %.
3. Block the beam, take a background (**Ctrl+B**) and enable **Subtract Background**.
4. Set the pixel size under **Camera** to obtain widths and positions in µm.
5. Read the fit results in the bottom bar and open the other tabs as needed.

## Supported cameras

| Camera | Requirements | Status and notes |
| --- | --- | --- |
| FLIR Boson | none | Tested. Commands (FFC, serial number) use Camaconda's own implementation of the Boson serial protocol; no FLIR SDK is needed. See `code/cameras/flir_boson/README.md`. |
| FLIR / Point Grey machine vision (Blackfly, Grasshopper, Chameleon, ...) | FlyCapture2, or Spinnaker SDK with PySpin | Tested with FlyCapture2. 8 or 16 bit; auto exposure, gain and gamma off; exposure in µs, gain in dB. |
| Generic Windows video devices (webcams, UVC cameras, capture cards) | none | Tested. OpenCV backend; color is converted to grayscale. Exposure in ms, in DirectShow's steps of a factor of 2 (1/8192 s to 1 s); gain in OpenCV units. |
| HIKMICRO pocket thermal cameras (Mini2 family) | none | Untested. Raw 16-bit sensor counts from the UVC stream. |
| Seek Thermal CompactPRO | `pyusb`, `libusb` and the WinUSB driver | Untested. Includes flat-field and dead-pixel correction. |
| DataRay WinCam | DataRay software with a 64-bit ActiveX control | Untested, experimental. |
| Basler | `pypylon` | Untested. Exposure in µs, gain in dB. |
| Allied Vision | Vimba X and `vmbpy` | Untested. |
| IDS (uEye+, IDS peak) | IDS peak, `ids_peak`, `ids_peak_ipl` | Untested. Gain is the linear IDS factor. |
| Thorlabs scientific (Zelux, Kiralux, Quantalux) | ThorCam and `thorlabs_tsi_sdk` | Untested. Set `DLL_DIR` in the camera's `settings.py` if the DLLs are not found. |
| GenICam (USB3 Vision, GigE Vision) | `harvesters` and the vendor's GenTL producer | Untested. Producers on `GENICAM_GENTL64_PATH` are found automatically. |
| GigE Vision and USB3 Vision through Aravis | none; USB needs the WinUSB driver | Tested with a Point Grey Blackfly (USB3) and the WinUSB driver. Monochrome, 8 or 16 bit. |
| Thorlabs DCx, Hamamatsu (DCAM), PCO, Andor (SDK3) | `pylablib` and the vendor driver | Untested. Exposure in ms, no gain control. |

Camera types marked *untested* were implemented from vendor documentation or community
work and have not run on real hardware. They are labeled `[untested]` in the camera list
and print a warning on connection. Reports are welcome.

### Camera settings

- A small camera symbol marks the settings that are saved for each camera, such as exposure, gain,
  pixel size, averaging, two-photon correction and some fit limits. The background, ROI, zoom and
  markers are saved for each camera too. Units are identified by serial
  number when available, otherwise by device path; in that case, verify the calibration after
  changing USB ports.
- Cameras start in 8 bit. **Camera → Bit depth** offers higher depths where available
  and is remembered per camera.
- Without a saved exposure, a camera starts at its shortest exposure to avoid saturating the
  sensor.
- Fixed properties of each camera type, such as the raw values for 0 % and 100 %, are defined
  in `code/cameras/<type>/settings.py`.

### Installing camera support

Open the source dropdown in the **Camera** sidebar. When Camaconda detects a matching USB
vendor ID, it offers **Install support: ...** if a Python package is missing or **Set up ...**
if the package check passes but vendor software is missing. **Set up ...** opens the
instructions and offers **Open Download Page** when a link is available.

For network cameras or to see the available setup entries before connecting a camera,
enable **Advanced → Camera list → List installs for all camera types**, then reopen the
source dropdown. Entries appear only for software Camaconda reports as missing.
[Vendor SDKs and drivers](#vendor-sdks-and-drivers) lists the manual steps.

### Vendor SDKs and drivers

Vendor software is not included in this repository because its licenses do not permit
redistribution. What you install yourself on Windows:

| Camera | Driver or software to install |
| --- | --- |
| FLIR Boson, webcams and other video devices, HIKMICRO Mini2 | none |
| GigE Vision through Aravis | none |
| USB3 Vision through Aravis, including Point Grey | **Install USB driver** in the camera list (no download) |
| Seek Thermal CompactPRO | **Install USB driver and Python packages** in the camera list |
| FLIR / Point Grey through their SDK | FlyCapture2 or Spinnaker |
| Basler | pylon Software Suite (driver for USB cameras) |
| Allied Vision | Vimba X |
| IDS uEye+ | IDS peak |
| IDS uEye (older) | IDS Software Suite |
| Thorlabs scientific and DCx | ThorCam |
| Hamamatsu | DCAM-API |
| PCO | pco.sdk and the interface driver |
| Andor sCMOS | Andor SDK3 or Solis (free account) |
| DataRay WinCam | DataRay software |
| Other GenICam | the manufacturer's software |

Some types also need a Python package. Camaconda offers it as **Install support: ...** in the
camera list where it can. The details:

**FLIR Boson.** No additional software is required. With several Bosons, select a
**Pair Boson** entry and confirm which COM port and video stream belong together.

**FLIR / Point Grey.** Install one of FLIR's SDKs. `BACKEND` in
`code/cameras/flir_pointgrey/settings.py` selects it (`"auto"` prefers PySpin).

- *FlyCapture2* (older cameras such as Blackfly, Flea3, Grasshopper3, Chameleon3): install
  FlyCapture2 2.x (64-bit) with its driver from
  [Teledyne](https://www.teledynevisionsolutions.com/products/flycapture-sdk/) (needs a free
  account). It also works with the single `.exe`. For USB cameras, follow the
  [FlyCapture2 setup and checks](#flycapture2-usb-on-windows) below.
- *Spinnaker with PySpin* (newer cameras such as Blackfly S):
  1. Install Spinnaker from
     [Teledyne](https://www.teledynevisionsolutions.com/products/spinnaker-sdk/).
  2. Download the matching Python package
     (`spinnaker_python-<version>-cp3XX-cp3XX-win_amd64.zip`) for the Python version shown
     in the **Set up** dialog.
  3. Place the `.whl` file in `code/cameras/flir_pointgrey/not_synced_sdk/` (the dialog's
     **Open SDK Folder** button creates it), then select **Install support: FLIR / Point
     Grey**. Do not install the unrelated PyPI packages `pyspin` or `spinnaker-python`.

Each SDK installs its own driver; use only one per camera.

**Basler.** Install the [pylon Software Suite](https://www.baslerweb.com/en/software/pylon/) and
include USB support if your camera uses USB: it brings the driver.

**Allied Vision.** Install
[Vimba X](https://www.alliedvision.com/en/products/software/vimba-x-sdk/). It brings the driver.

**IDS uEye+.** Install [IDS peak](https://en.ids-imaging.com/download-peak.html). It brings the
driver.

**Thorlabs scientific (Zelux, Kiralux, Quantalux).** Install
[ThorCam](https://www.thorlabs.com/software-pages/ThorCam), which brings the driver and the SDK. In
its install folder, unzip *Scientific Camera Interfaces* and install the package from
*SDK/Python Toolkit* into Camaconda's Python. The **Set up** dialog shows the command.

**Hamamatsu.** Install the [DCAM-API](https://dcam-api.com/). It brings the driver.

**Seek Thermal CompactPRO.** Choose **Install USB driver and Python packages: Seek Thermal
CompactPRO** in the camera list. If the entry is missing, choose **Install support: Seek Thermal
CompactPRO** (`pyusb`, `libusb`) and use
[Zadig](https://zadig.akeo.ie/) (**Options → List All Devices**, USB ID 289D:0011) to install
WinUSB. Both ways are untested with this camera.

**Thorlabs DCx / IDS uEye.** For Thorlabs DCx cameras install
[ThorCam](https://www.thorlabs.com/software-pages/ThorCam). For IDS uEye cameras install
[IDS Software Suite](https://en.ids-imaging.com/download-ueye.html) (not IDS peak) and set
`UC480_BACKEND = "ueye"` in `code/cameras/pylablib_scientific/settings.py`.

**PCO.** Install [pco.sdk](https://www.excelitas.com/product/pco-software-development-kits) and
the [driver for the camera's interface](https://www.excelitas.com/product/pco-interface-drivers).

**Andor sCMOS (Zyla, Neo, ...).** Install SDK3 from
[Andor](https://andor.oxinst.com/downloads/) (needs a free account).

**Aravis (GigE Vision and USB3 Vision).** The Windows release includes the runtime.
Select the camera entry marked **Aravis**. It needs no vendor software or account.
GigE cameras need no driver: opening the camera list searches the wired network and adds them
after about a second. Windows may ask once whether Python may use the network.
USB3 cameras need the WinUSB driver, which is part of Windows:

- **No driver installed yet:** plug in the camera and choose **Install USB driver: ...** in the
  camera list. Camaconda assigns the driver to this camera only. The administrator prompt of
  Windows shows `python.exe` or `Camaconda.exe` from an unknown publisher and no reason.
  **Advanced → Camera list → Undo USB Driver Install…** removes the driver again. Windows then
  uses the manufacturer's driver if it is installed. Tested with a Point Grey Blackfly.
- **No administrator rights:** nothing changes if the prompt is refused. Ask whoever manages the
  computer to do this step once with the camera plugged in. Camaconda then uses the camera
  without administrator rights. Zadig and the manufacturers' drivers need an administrator too.
- **Manufacturer's driver installed:** Camaconda leaves it alone unless you ask. If the
  manufacturer's software is missing, the camera list offers **Use without the manufacturer's
  software: ...**. Otherwise use **Advanced → Camera list → Switch Camera to WinUSB…**. Both
  replace the driver after a warning. The manufacturer's programs then no longer find the
  camera, and Camaconda treats it as a new camera with default settings. **Undo USB Driver
  Install…** brings the manufacturer's driver back.
- **Other cases:** use Zadig instead:

1. Close all programs that use the camera and start [Zadig](https://zadig.akeo.ie/) (free,
   needs administrator rights).
2. Tick **Options → List All Devices** and select the camera. Check its name and USB ID (Point Grey: 1E10),
   because a wrong choice can disable another device.
3. Choose **WinUSB**, click **Replace Driver** and reconnect the camera.

FlyCapture2 and Spinnaker don't find the camera while it uses WinUSB. To switch back, choose
the manufacturer's driver in Device Manager under **Update driver → Browse my computer → Let me
pick from a list**. The Windows runtime, its license notices and matching package sources are
documented in [Aravis runtime notices](code/src/licenses/Aravis-runtime.txt).

**Other GenICam cameras.** Install the manufacturer's software; it brings the driver and a GenTL
producer (`.cti` file). If the camera isn't found, add that file to `CTI_FILES` in
`code/cameras/genicam_gentl/settings.py`.

**DataRay WinCam.** Install [DataRay's](https://dataray.com/) software as administrator before
plugging in the camera, and close it before connecting in Camaconda. The ActiveX control must match the bitness
of Python (normally 64-bit); request the 64-bit control from DataRay if necessary.

### FlyCapture2 USB on Windows

For older Point Grey USB models using FlyCapture2, including supported Blackfly,
Grasshopper3 and Flea3 cameras. Spinnaker and Aravis use different drivers.

1. **Install FlyCapture2 x64** with its tools and runtime prerequisites. Camaconda loads
   `FlyCapture2_C_v100.dll`, which requires the **Visual C++ 2010 x64 runtime**.
   If `MSVCR100.dll` or `MSVCP100.dll` is missing, repair the SDK installation or install
   [Microsoft's Visual C++ 2010 SP1 Redistributable](https://www.microsoft.com/en-us/download/details.aspx?id=26999)
   (`vcredist_x64.exe`). A newer v14 runtime does not replace this dependency.
2. **Choose the USB camera driver (PGRUSBCam)** if prompted. Keep the existing USB
   host controller driver. Leave **PGRxHCI (USBPro)** unchecked on a shared controller.
   It can prevent other USB devices on that bus from working.
   [Teledyne explains the two USB configurations](https://www.teledynevisionsolutions.com/support/support-center/system-requirements/iis/how-does-my-usb-3.1-camera-appear-in-device-manager).
3. **Check Device Manager** with the camera plugged in. Identify the camera by unplugging
   and reconnecting it if needed. Under **Properties → General**, check for a problem
   code. Under **Details → Service**, look for `PGRUSBCam` on the camera itself.
4. **Test acquisition in Point Grey FlyCap2.** Close Camaconda and other camera apps.
   Select the correct serial number, start live acquisition and confirm the image updates
   when the scene changes. Stop acquisition and exit FlyCap2 before opening Camaconda.
5. **Check Camaconda.** Open **Advanced → Debug → Camera diagnostics**, even if the
   camera list is empty. The Windows check runs when the panel opens. Click
   **Refresh USB** after reconnecting a device. Compare USB entries with the
   serials reported by FlyCapture2 across all interfaces. This check does not try to open
   cameras or change drivers. Review device IDs and serial numbers before sharing a report.

| Symptom | Next step |
| --- | --- |
| No matching Windows USB entry | Check the cable, power and USB port. A dedicated PGRxHCI controller can hide individual camera entries. |
| SDK missing or cannot load | Install or repair FlyCapture2 x64 and its runtime, then restart Camaconda. Windows can detect a USB device without the SDK. |
| [Device Manager Code 28](https://learn.microsoft.com/en-us/windows-hardware/drivers/install/cm-prob-failed-install) or wrong camera driver | Close all camera apps. In **FlyCapture2 SDK → Utilities → Driver Control GUI** (`DriverControlGUI.exe`), select the camera, check its current driver and choose PGRUSBCam for FlyCapture2 if offered. Leave the host controller alone. Reconnect and verify in Device Manager. |
| Windows lists the device but the SDK does not | Check the driver binding and model support. Try FlyCap2. A camera set up for another backend may need its own driver. |
| SDK lists the serial but Camaconda cannot open it | Read the connection error. Close other camera applications, retry and test in FlyCap2. If PySpin is also installed, check which backend Camaconda selected. |

### Adding a camera type

Copy [the camera template](code/cameras/template_company_series/) and follow
[its README](code/cameras/template_company_series/README.md). The architecture is described in
[code/cameras/README.md](code/cameras/README.md).

## User guide

Hover over a setting for help. The sidebar search matches setting names and tooltip text.
**Help** in the bottom bar lists all shortcuts.

| Shortcut | Action |
| --- | --- |
| Ctrl+S | Save snapshot |
| Ctrl+R | Start or stop recording |
| Ctrl+B | Take background |
| Ctrl+P | Reset the peak line of the power bar |
| Ctrl+Alt+click on the image | Mark or unmark a dead pixel |

Tabs can be rearranged, split and hidden. The readouts and buttons of the top and bottom bars
are chosen under **Top & bottom bars**. To copy readouts, drag over them or double-click a
number and press Ctrl+C; they stand still for up to 10 s while selected. The optional readout
**Missed camera frames** counts gaps between the camera's frames. It is an estimate and hidden while
**Camera → Max framerate** leaves out frames on purpose. Settings and layout are remembered; **Advanced**
exports and imports them as profiles. Right-click the image for overlays, measurement
and snapshots. Right-click a plot for its axes and local controls. The sidebar holds
shared settings such as the background, fit limits and image colors.

### Analyzed region

**Analyzed region** selects what the fit, profiles and metrics use:

- **Zoomed** (default): the visible part of the image. Zoom with the mouse wheel, pan by
  dragging and double-click to show the whole image.
- **ROI**: the red rectangle, also shown enlarged in the *ROI View* tab.
- **Full**: the whole image.

Coordinates are counted from the bottom-left corner of the image, with y increasing upward.

**Camera → Max framerate** limits how many frames per second Camaconda reads from each live
camera. The limit is saved per camera. Enter 0 for unlimited (the default). Exposure and the
camera's hardware rate stay unchanged. At lower rates, measurements, recordings and power
warnings can miss short peaks. Saved TIFFs have their own playback speed.

On a slow computer, choose a preset under **Advanced → Performance**. **Maximum FPS** leaves more
time for camera frames and recording, **Low power** does the least work. **Low power on battery**
switches to that preset on battery and back when plugged in, except for rates you changed
meanwhile. To switch with one click, put **Performance preset** on a bar under **Top & bottom
bars → Buttons**. The presets limit the image on screen, the plots and the measurement rates, not the
camera or recordings.

**Advanced → Performance → Performance Test…** sends artificial frames through Camaconda with your
present settings and tabs, then with each preset. It takes about 20 seconds, names what limits the frame
rate on your computer and suggests a preset. If the window reacts slowly, first close Metrics plots
you don't need or lower the redraw rate under **Metrics**.

### Background and corrections

- **Background:** block the beam, click **Take Background**, then enable **Subtract
  Background**. A background is only valid for the exposure and gain it was taken with.
- **Averaging:** **Camera → Average frames** applies a moving average before display, analysis
  and saving. The fit, metrics and profiles have additional averaging settings.
- **Dead pixels:** **Advanced → Dead Pixels → Detect in Background** finds defective pixels,
  which are replaced by the median of their neighbors.
- **Two-photon correction** takes the square root of the background-corrected signal for the
  image, profiles, fit and metrics.

Color map, visual gain and overlays affect only the display and color images, never
measurements or raw data.

The combined live camera, Metrics and fit averaging budget is 256 MiB, allowing for a
full-frame fit. An oversized selection is rejected. If a camera or resolution change
puts saved settings over budget, all three averages reset to one frame with a message.

### Choosing a beam width

| Width | Definition | Suited for |
| --- | --- | --- |
| Gaussian fit | 1/e² diameters of a fitted Gaussian | Near-Gaussian beams; robust against noise and background offsets |
| D4σ | ISO 11146 second moments | Arbitrary beam shapes and M²; sensitive to noise, background and a region that is too small. No value if noise hides the beam: use a smaller region or average frames |
| D80 | Diameter enclosing 80 % of the background-corrected signal | Flat-top, multimode or irregular beams |

The fit shrinks large images to 160 pixels on the long side. A beam that is narrower than 16 of these pixels
is fitted again in a crop around it, so small beams keep their size without zooming in. The hover text of the fit
error shows how many fitted pixels the beam covers.

**Metrics → Fast D4σ (2 × 2 binning)** measures the live D4σ on averages of 2 × 2 pixels. It is about
6 times faster, and widths change by up to about 0.5 %. It is off by default. M² and the widths in
saved images always use every pixel.

**Peak/noise**, an optional readout and part of the hover text of D4σ, is the brightest pixel above the
background divided by the noise. If it is low, D4σ depends on the noise.

The 50 % and 13.5 % contours outline the measured beam without a model. The marks 1/2 and 1/e² on the
power bar show their signal levels in the same colors. **Quality problems**
appears beside the fit values at the bottom by default when clipping, a missing background or a large fit
error could make a measurement unreliable. The fit error is the difference between the shape of
the beam and the Gaussian: 0 % is a perfect Gaussian, and two separate beams give 40 % or more. Hover over the warning for details. Click it, or
**Capture → Check Conditions**, for a list of everything that is fine or needs attention.
The pixel size row compares the scale in use with the camera or file value, when available.
An override can be intentional, for example when using magnification. This comparison cannot
verify the optics. The background row shows the exposure and gain used for comparison.
If a value is missing, set that control and take a new background to check the match.

### Tabs

- **Metrics** plots widths, power and positions over time, with up to 24 h of history.
  A second line shows the average over 1 s around each time, without delay (**Metrics →
  Average line** in the sidebar).
  Vertical dashed lines mark changes of the exposure (orange) and, for mean power and ROI sum,
  of the ROI size (gray).
- **Profile Mean** and **Profile Max** show horizontal and vertical profiles with the fitted
  Gaussian and an optional reference.
- **Long-term** records measured quantities for a set duration or until stopped, by
  default all of them every 0.1 s, and reports mean, standard deviation, peak-to-peak, drift
  and pointing stability. The sidebar chooses what is recorded and what the tab plots. D4σ and
  D80 have separate rate limits and achieved rates under **Metrics**. **Reduce analysis load**
  under **Advanced → Performance** caps them at 2 Hz and 1 Hz and limits Metrics redraw to 5 FPS.
  A saved row uses the newest size measurement since the previous row, or `nan` if none arrived.
  Frame numbers and ages in seconds identify the source of each measurement. Online Gaussian
  fits older than 0.75 s are excluded. Angle means use the 180° axis period. An ambiguous
  mean is blank in the display. Spread, range and drift follow the shortest steps between
  consecutive axis angles. Changing the camera or pixel size
  stops the run and saves the samples collected so far. During the run, a CSV file ending in
  `_unfinished.csv` receives the samples every 5 s. It is deleted once the run is saved, so one
  that is still there after a crash holds the samples of the interrupted run.
  **Background subtracted** is 1 for a corrected sample and 0 otherwise. For live cameras,
  subtract the first row's counters from a later row's to count **Clipped frames**,
  **Background rejections** and **Acquisition interruptions** between the two samples.
  The counters include events between saved rows and can start above zero. Interruptions
  count reconnects to the same camera and gaps beyond its warning interval when frames
  resume. Offline playback leaves these three counters unavailable (`nan`).
- **3D** shows the analyzed region as a rotatable surface with the beam contours of the image. The
  lines of the Gaussian fit through its center are magenta. Turn both on or off under **Options**.
- **M²** fits a caustic to widths captured at several positions and gives M², waist, Rayleigh
  length, divergence and astigmatism. It reports how many more positions ISO 11146 requires.
  Opening a session restores the saved axis mode. Edits update the selected CSV, its
  `_fit.csv` and `_plot.png`. Use **Save As** before editing to keep a separate copy.
  **Apply pixel size** fills missing calibration only after you confirm the scale.
- **Diff** compares the live image with a reference, or two saved TIFF files with each other.
- **Alignment** shows how far the beam is from a target, with an arrow for the way to move it
  and a circle that turns green within the tolerance. The target is remembered for each camera
  and image orientation. **Full Screen** makes it readable from afar.

### Power warnings

A banner over the top of the panels appears when the peak exceeds the warning level of the camera (**Advanced → Warnings**,
99 % by default). At 100 %, the taskbar button also flashes, and **Advanced → Warnings** can
add a Windows notification. **Camera → Auto-lower
exposure** shortens the exposure when the peak exceeds a target level.

### Capture

Files are saved in `Documents\Camaconda` unless another folder is selected. **Open Captures Folder**
in the sidebar opens it. Logs and crash logs are in its `logs` and `crash logs` folders. Settings and
camera calibrations are there too, in `gui-state.json` and `cameras`.

- **Snapshot** (Ctrl+S) averages the image over a set time. The default TIFF contains a color
  preview, the raw camera values, an optional background-subtracted image and the settings as
  metadata. PNG, NumPy and CSV are also available. The color preview shows the overlays of the
  live image, such as fit and contours.
- **Screenshot** saves the visible panels with the measurement details.
- **Recording** (Ctrl+R) saves a raw TIFF at full bit depth, a color video or both.
  Raw recordings use BigTIFF. Color videos omit overlays and saturation highlighting.
  A black edge pads odd dimensions to even sizes. Both outputs keep the same frames.
  A `.frames.csv` beside the main file lists the saved index, input frame number,
  elapsed capture time in seconds and cumulative queue drops. The video plays at a fixed
  rate. Use the timestamps for measurements. The recording status estimates free space
  and remaining minutes from observed writes. The recording average has a separate 256 MiB
  budget for buffered frames and running sums. A message warns if the recording lost frames, from
  slow saving or on the way from the camera. If the requested interval is too long,
  reduce **Average over [s]** using the frame limit in the message and the camera FPS.
  If the disk is almost full, the recording ends and is saved. After an error, the frames written so far
  are kept as `…_incomplete.tif` with their timing file. If only the MP4 fails, the raw TIFF is complete.
  If Camaconda itself crashes, its next start saves the raw frames the same way. A color video is then
  usually unreadable and is kept as `…_damaged.mp4`.
  **Keep every n-th frame** changes the saved rate. It does not shorten the averaging window.

**Label** beside the snapshot button is added to the names and metadata of the files saved from
then on, also after a restart. Enter saves a snapshot, and the list offers recent labels.
It replaces default names such as `snapshot` and is added to the end of names you choose.

File names may contain placeholders, which the **{ }** button inserts: `{date}`, `{time}`,
`{label}`, `{camera}`, `{exposure}` and `{num}`, a number that counts up in the folder. For
example, `{date}_{label}_{num}` gives `2026-12-17_GaSe_001`. The line below the field shows the
next name.

**Session → New Session** saves everything with a relative path in one new folder in
`Documents\Camaconda`
until the session ends or Camaconda closes: snapshots, screenshots, recordings, long-term runs
and M² measurements. The folder also gets `session.json` with the cameras and their calibration,
`settings.json`, which **Advanced** can import, and `notes.txt` once **Notes** is opened.

### Troubleshooting

- **Advanced → Debug → Camera diagnostics** reports the received format, value range, timing and
  whether the camera or the processing limits the frame rate. On Windows it also checks
  [Point Grey USB drivers and FlyCapture2](#flycapture2-usb-on-windows) without a live image. If an
  SDK could not look for its cameras, for example because of a missing DLL, it shows the error.
- **Advanced → Debug → Test Camera…** tests the selected camera: how it connects and opens again,
  the frame format and rate, missing frames, and whether exposure and gain take effect. With the
  option for guided steps it also checks darkness, saturation and unplugging. **Copy Report** copies
  the result without the serial number, for a bug report.
- If the window does not respond for 2 seconds, the log lists what each part of the program was
  doing. Attach that log to a report about a freeze.
- **Advanced → Report a Problem or Request a Feature** opens a prefilled GitHub issue. Review
  it for private information before submitting.

## Saved data

### Snapshots

| Snapshot format | Files and image data | Metadata |
| --- | --- | --- |
| TIFF — color + raw data | `.tif` pages in order: RGB preview, raw camera values, background-subtracted values if available | First TIFF page |
| TIFF + PNG | Same TIFF pages, plus the RGB preview as a separate `.png` | First TIFF page |
| TIFF — raw data only | `.tif` pages in order: raw camera values, background-subtracted values if available | First TIFF page |
| PNG — color image only | `.png` with the RGB preview | `.png.json` |
| NumPy — raw data | `.npz` with `raw` and, if available, `raw_minus_background` | `.npz.json` |
| CSV — data as analyzed | `.csv` with the 2D numeric image used for analysis, including any background subtraction and two-photon correction | `.csv.json` |

TIFF descriptions and JSON sidecars use the `camaconda_snapshot` key for capture details.
New TIFFs also list page names under `planes`. **Offline** and **Diff** use the numeric TIFF
pages. The RGB preview is for viewing.

```python
import json
import tifffile

with tifffile.TiffFile("snapshots/snapshot.tif") as tif:
    info = json.loads(tif.pages[0].description)["camaconda_snapshot"]
    preview = tif.pages.first.photometric == tifffile.PHOTOMETRIC.RGB
    color = tif.pages.first.asarray() if preview else None
    i = int(preview)  # raw-only files start at page zero
    raw = tif.pages[i].asarray()
    minus_bg = tif.pages[i + 1].asarray() if len(tif.pages) > i + 1 else None

pixel_um = info["pixel_size_um"]  # None if unset
x, y, w, h = info["roi_rect"] or (0, 0, raw.shape[1], raw.shape[0])
percent = (
    (raw.astype(float) - info["power_zero_level"])
    / (info["power_full_scale"] - info["power_zero_level"])
    * 100
)
fit = info.get("fit")  # diameters, angle and center if the fit was on and worked
```

For live snapshots, `verified_controls` lists properties with camera readback.
Other accepted values can be estimates. Rejected controls have no applied value.
An Offline re-export retains `original_capture` separately from the export settings.

Images are stored rotated and mirrored as displayed (`rotation_deg`, `mirror`). Array
indices count rows from the top; Camaconda's displayed y coordinate is
`height − 1 − row`. The fit, D4σ and D80 stored or written on an image are measured on that
image.

### Raw recordings

| Recording format | Files |
| --- | --- |
| Raw TIFF + color MP4 | `.tif`, `.mp4`, `.tif.frames.csv` |
| Raw TIFF | `.tif`, `.tif.frames.csv` |
| Color MP4 | `.mp4`, `.mp4.frames.csv` |
| Color AVI | `.avi`, `.avi.frames.csv` |

Raw recordings store one original-depth frame per BigTIFF page. The first page carries
`camaconda_video` metadata with the signal scale, saved frame rate and, when available,
the settings at the start. All recording formats write a timing CSV with
`saved_frame`, `camera_frame`, `elapsed_s` and `dropped_total`.

```python
with tifffile.TiffFile("recordings/recording.tif") as tif:
    video = json.loads(tif.pages[0].description)["camaconda_video"]
    frames = tif.asarray()  # (frames, height, width), raw values
fps = video["fps"]  # as saved, after frame decimation
settings = video["settings"]  # camera settings at the start
```

### Converting a raw TIFF recording to MP4

Choose **Capture → Recording → Raw TIFF + color MP4** to obtain an MP4 automatically. To convert an
existing recording:

```python
import json

import cv2
import numpy as np
import tifffile

source = "recordings/recording.tif"
with tifffile.TiffFile(source) as tif:
    video = json.loads(tif.pages[0].description)["camaconda_video"]
    frames = tif.asarray()
frames = frames.reshape(-1, *frames.shape[-2:])  # also for a single frame
zero, full = video["zero_level"], video["full_scale"]
levels = (np.clip((frames - zero) / (full - zero), 0, 1) * 255).astype(np.uint8)

height, width = levels.shape[1:]
writer = cv2.VideoWriter(
    source.replace(".tif", ".mp4"),
    cv2.VideoWriter_fourcc(*"mp4v"),
    video["fps"],
    (width, height),
)
for frame in levels:
    writer.write(cv2.applyColorMap(frame, cv2.COLORMAP_INFERNO))
writer.release()
```

The color scale spans the camera range from 0 % to 100 %. Use `cv2.cvtColor(frame,
cv2.COLOR_GRAY2BGR)` instead of `applyColorMap` for grayscale video.

### CSV files

Long-term runs and M² sessions are CSV files with a header row, for example
`pandas.read_csv("long-term/long_term.csv", parse_dates=["date and time"])`. The powers
`max`, `mean` and `frame_max_percent` are camera power in percent. The ROI `sum` is the sum of the
percentages of all pixels in the analyzed region, given in k% (1000 percentage points;
*%·px/1000* in CSV headings).

## Development

See [Contributing to Camaconda](.github/CONTRIBUTING.md) to report a problem, test a camera
or submit a pull request. The [development guide](code/README.md) covers the code layout,
packages and tests. To add a camera, follow [Adding a camera type](#adding-a-camera-type).

## Citing Camaconda

Cite the release used to produce your measurements and include its version number.
DOI for all versions: [10.5281/zenodo.25640732](https://doi.org/10.5281/zenodo.25640732). Its page lists the DOI of each release; cite the
one that you used. See [citation metadata](CITATION.cff) and [released versions](https://github.com/FlorianLindinger/Camaconda/releases).

## Unsigned .exe

The single `.exe` has no code signing certificate. Windows may therefore show "Windows protected your PC" at
the first start. Download it only from the
[releases of this repository](https://github.com/FlorianLindinger/Camaconda/releases), then choose
**More info → Run anyway**.

GitHub builds the `.exe` from the source code here and records where it came from. To check your
download with the [GitHub CLI](https://cli.github.com):

```
gh attestation verify Camaconda-<version>-windows.exe --repo FlorianLindinger/Camaconda
```

## Privacy

Camaconda does not collect or send usage data, images or measurements. It connects to other
systems only for:

- **Update check:** at most once a day, it asks GitHub for the newest Camaconda release. The request
  contains no data about you or your measurements, but GitHub sees your IP address, as with any
  visit. An update is downloaded only when you agree to it.
- **Installation:** Setup and **Install support** download Python and packages from GitHub and the
  Python Package Index (PyPI).
- **Problem reports:** a report opens in your browser as a GitHub form. Nothing is sent until you
  submit it.
- **Network cameras:** Camaconda searches your local network for cameras and connects to the one you
  select.

[GitHub's](https://docs.github.com/en/site-policy/privacy-policies/github-general-privacy-statement)
and [PyPI's](https://policies.python.org/pypi.org/Privacy-Notice/) privacy policies apply to their
services.

## License

**What you may do:** use, change and share Camaconda for free, also commercially. Keep the license notices.

- **This repository:** Camaconda's own code is under the [MIT License](LICENSE). A few included parts have
  other licenses, listed in [Third-party notices](THIRD_PARTY_NOTICES.md).
- **The `.exe`, and the folder after Setup:** they also contain Python, Qt/PySide6, FFmpeg and Aravis (LGPL)
  and other packages under their own licenses. If you share them, follow those licenses too.
  **Advanced → Licenses…** shows all texts.

Camera manufacturers' software, such as FLIR Spinnaker/PySpin and DataRay, is not included and has its own terms.
