# Camaconda

Camaconda is a live laser beam profiler for Windows. It displays a camera image in false
color, fits a rotated two-dimensional Gaussian, measures ISO 11146 second-moment widths
(D4σ) and D80, plots profiles and trends over time, warns when the camera approaches
saturation, and saves snapshots, recordings and CSV logs.

![Camaconda showing a tilted Gaussian fit and beam contours beside four live Metrics plots](code/src/docs/camaconda.png)

*Simulated beam with live history in the Metrics tab.* **1** Camera or simulator selection.
**2** Peak camera power as a percentage of the configured camera range.
**3** Dashed 1/e² ellipse from the Gaussian fit. **4** Measurement quality status.
**5** Measured contours over a noisy pedestal. White marks 50% of peak power and orange marks 13.5%.

## Contents

- [Features](#features)
- [Installation](#installation)
- [Supported cameras](#supported-cameras)
- [User guide](#user-guide)
- [Saved data](#saved-data)
- [Development](#development)
- [License](#license)

## Features

- **Beam measurements:** rotated or symmetric Gaussian fit (1/e² diameters, ellipticity,
  angle, center, fit error), ISO 11146 D4σ widths, D80, centroid, peak position and M².
- **Views:** full image and region of interest, profiles, metrics over time, 3D surface and
  live difference against a reference.
- **Capture:** snapshots with raw data and metadata, raw TIFF and video recordings, annotated
  screenshots, and CSV logs of long-term measurements.
- **Power warnings:** high-power banner, saturated-pixel highlighting and optional automatic
  exposure reduction.
- **Cameras:** FLIR Boson, FLIR/Point Grey machine-vision cameras, generic Windows video
  devices and several vendor SDKs, plus a simulated beam for testing.

Camera power in Camaconda is always a percentage of the configured camera range,
`100 × (counts − zero) / (full scale − zero)`. It depends on exposure, gain, detector
response and beam area. It is not optical power in watts and does not establish a safe
exposure limit.

## Installation

### Launcher (recommended, no installation required)

1. Run `Setup - run first and after moving folder.cmd` once.
2. Start Camaconda with the **Camaconda** shortcut. **Camaconda (Debug)** keeps a terminal
   open for troubleshooting.

The first start installs uv, Python 3.12 and the required packages for the current Windows
user without administrator rights. Run Setup again after moving the folder.

The launcher is [PyApp-Template](https://github.com/FlorianLindinger/PyApp-Template)
(`code/pyapp`). The Python version and packages are defined in
`code/pyapp/developer_settings.py` and locked in `code/pyapp/generated/uv.lock`.

### Existing Python environment

Python 3.10 or newer with:

```
pip install PySide6 pyqtgraph PyOpenGL numpy scipy numba opencv-python matplotlib tifffile pyserial comtypes
# optional, Seek Thermal: pip install pyusb libusb
```

Start with `python code/main.py`.

### First steps

1. Select a camera in the source list at the top of the sidebar. To try the application
   without hardware, enable **Advanced → Debug: Simulated Beam Instead of Camera**.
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
| Thorlabs DCx, Hamamatsu (DCAM), PCO, Andor (SDK3) | `pylablib` and the vendor driver | Untested. Exposure in ms, no gain control. |

Camera types marked *untested* were implemented from vendor documentation or community
work and have not run on real hardware. They are labeled `[untested]` in the camera list
and print a warning on connection. Reports are welcome.

### Camera settings

- Pixel size, exposure, gain and background are stored per camera unit. Units are identified
  by serial number when available, otherwise by device path; in that case, verify the
  calibration after changing USB ports.
- Cameras start in 8 bit. **Camera → Bit depth** offers higher depths where available.
- Without a saved exposure, a camera starts at its shortest exposure to avoid saturating the
  sensor.
- Fixed properties of each camera type, such as the raw values for 0 % and 100 %, are defined
  in `code/cameras/<type>/settings.py`.

### Installing camera support

When a supported camera is connected over USB and its Python package is missing, the camera
list offers **Install support: ...**, which installs the package into Camaconda's
environment. Cameras that need vendor software offer **Set up ...**, which explains the steps
and opens the download page. Network cameras cannot be detected this way; use
**Advanced → Camera list → List installs for all camera types**.

### Vendor SDKs and drivers

Vendor software is not included in this repository because its licenses do not permit
redistribution.

**FLIR Boson.** No additional software is required. With several Bosons, select a
**Pair Boson** entry and confirm which COM port and video stream belong together.

**FLIR / Point Grey.** Install one of FLIR's SDKs. `BACKEND` in
`code/cameras/flir_pointgrey/settings.py` selects it (`"auto"` prefers PySpin).

- *FlyCapture2* (older cameras such as Blackfly, Flea3, Grasshopper3, Chameleon3): install
  FlyCapture2 2.x with its driver. Camaconda calls the C library directly.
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

**Seek Thermal CompactPRO.** Run `pip install pyusb libusb`, then use
[Zadig](https://zadig.akeo.ie/) (**Options → List All Devices**, USB ID 289D:0011) to install
the WinUSB driver.

**DataRay WinCam.** Install DataRay's software. The ActiveX control must match the bitness
of Python (normally 64-bit); request the 64-bit control from DataRay if necessary.

### Adding a camera type

Copy [the camera template](code/cameras/template_company_series/) and follow
[its README](code/cameras/template_company_series/README.md). The architecture is described in
[code/cameras/README.md](code/cameras/README.md).

## User guide

Every setting has a tooltip, and the search field above the sidebar finds settings by name.
**Help** in the bottom bar lists all shortcuts.

| Shortcut | Action |
| --- | --- |
| Ctrl+S | Save snapshot |
| Ctrl+R | Start or stop recording |
| Ctrl+L | Start or stop long-term log |
| Ctrl+B | Take background |
| Ctrl+P | Reset the peak line of the power bar |
| Ctrl+Alt+click on the image | Mark or unmark a dead pixel |

Tabs can be rearranged, split and hidden. The readouts and buttons of the top and bottom bars
are chosen under **Top & bottom bars**. Settings and layout are remembered; **Advanced**
exports and imports them as profiles.

### Analyzed region

**Analyzed region** selects what the fit, profiles and metrics use:

- **Zoomed** (default): the visible part of the image. Zoom with the mouse wheel, pan by
  dragging and double-click to show the whole image.
- **ROI**: the red rectangle, also shown enlarged in the *ROI View* tab.
- **Full**: the whole image.

Coordinates are counted from the bottom-left corner of the image, with y increasing upward.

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

### Choosing a beam width

| Width | Definition | Suited for |
| --- | --- | --- |
| Gaussian fit | 1/e² diameters of a fitted Gaussian | Near-Gaussian beams; robust against noise and background offsets |
| D4σ | ISO 11146 second moments | Arbitrary beam shapes and M²; sensitive to noise, background and a region that is too small |
| D80 | Diameter enclosing 80 % of the background-corrected signal | Flat-top, multimode or irregular beams |

The 50 % and 13.5 % contours outline the measured beam without a model. **Quality problems** in
the top bar reports conditions that make a measurement unreliable, such as clipping, a missing
background or a large fit error.

### Tabs

- **Metrics** plots widths, power and positions over time, with up to 24 h of history.
- **Profile Mean** and **Profile Max** show horizontal and vertical profiles with the fitted
  Gaussian and an optional reference.
- **Long-term** records selected quantities for a set duration and reports mean, standard
  deviation, peak-to-peak, drift and pointing stability. Changing the camera or pixel size
  stops the run and saves the samples collected so far.
- **3D** shows the analyzed region as a rotatable surface.
- **M²** fits a caustic to widths captured at several positions and gives M², waist, Rayleigh
  length, divergence and astigmatism. It reports how many more positions ISO 11146 requires.
- **Diff** compares the live image with a reference, or two saved TIFF files with each other.

### Power warnings

A banner appears when the peak exceeds the warning level of the camera (**Advanced → Warnings**,
99 % by default). At 100 %, Camaconda also shows a desktop notification. **Camera → Auto-lower
exposure** shortens the exposure when the peak exceeds a target level.

### Capture

Files are saved under `captures/` unless another folder is selected.

- **Snapshot** (Ctrl+S) averages the image over a set time. The default TIFF contains a color
  preview, the raw camera values, an optional background-subtracted image and the settings as
  metadata. PNG, NumPy and CSV are also available.
- **Screenshot** saves the visible panels with the measurement details.
- **Recording** (Ctrl+R) saves a raw TIFF at full bit depth, a color video or both.
  The two outputs keep the same frames. The recording average has a separate 256 MiB
  budget for buffered frames and running sums. If the requested interval is too long,
  reduce **Average over [s]** using the frame limit in the message and the camera FPS.
  **Keep every n-th frame** changes the saved rate. It does not shorten the averaging window.
- **Log** (Ctrl+L) writes selected metrics to CSV.

### Troubleshooting

- **Advanced → Camera diagnostics** reports the received format, value range, timing and
  whether the camera or the processing limits the frame rate.
- **Advanced → Report a Problem or Request a Feature** opens a prefilled GitHub issue. Review
  it for private information before submitting.

## Saved data

### Snapshots

```python
import json
import tifffile

with tifffile.TiffFile("captures/snapshots/snapshot.tif") as tif:
    info = json.loads(tif.pages[0].description)["camaconda_snapshot"]
    color = tif.pages[0].asarray()  # the image as displayed (RGB)
    raw = tif.pages[1].asarray()  # raw camera values (averaged if configured)
    minus_bg = tif.pages[2].asarray() if len(tif.pages) > 2 else None

pixel_um = info["pixel_size_um"]  # None if unset
x, y, w, h = info["roi_rect"] or (0, 0, raw.shape[1], raw.shape[0])
percent = (
    (raw - info["power_zero_level"])
    / (info["power_full_scale"] - info["power_zero_level"])
    * 100
)
fit = info.get("fit")  # diameters, angle and center if a fit was available
```

Images are stored rotated and mirrored as displayed (`rotation_deg`, `mirror`). Array
indices count rows from the top; Camaconda's displayed y coordinate is
`height − 1 − row`. PNG snapshots store the same metadata in `snapshot.png.json`.

### Raw recordings

```python
with tifffile.TiffFile("captures/recordings/recording.tif") as tif:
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

source = "captures/recordings/recording.tif"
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

Logs, long-term runs and M² sessions are CSV files with a header row, for example
`pandas.read_csv("captures/logs/log.csv", parse_dates=["time"])`. Columns named *power* contain
camera power in percent. The ROI sum is the sum of the percentages of all pixels in the analyzed
region, given in k% (1000 percentage points; *%·px/1000* in CSV headings).

## Development

### Code layout

```
code/
  main.py              application entry point
  cameras/             one folder per camera type (camera.py, settings.py);
                       simulated/ provides the test beam
  src/
    config.py          developer settings (paths, colors, update rates)
    core/              state, acquisition threads, saving, data log, utilities
    analysis/          Gaussian fit, ISO 11146 moments, processing, stability, comparison
    gui/               main window, panels, plots, image and ROI views, docks, bars,
                       sidebar/ (one module per sidebar section), reusable Qt widgets
    local_data/        per-computer GUI state and camera calibration (not in Git)
  tests/               pytest suite and run_all_tests.cmd
  pyapp/               PyApp-Template launcher; DONT_CHANGE/ is replaced on launcher updates
  pyapp_api.py         launcher API for installation, notifications and feedback
```

### Tests

Run `code/tests/run_all_tests.cmd`, or `python -m pytest` from the repository root with
the development environment active. The tests use the simulated beam and need no camera.

### Checks

Setup enables Git hooks: a commit runs a scan for secrets and personal data, Ruff and Pyrefly;
a push runs the test suite. GitHub workflows run the same checks on pushes and pull requests.

## License

Camaconda is released under the MIT License; see [LICENSE.md](LICENSE.md), which also
contains the libseek-thermal notice. The launcher in `code/pyapp/DONT_CHANGE` is
PyApp-Template's, under the MIT License in `code/pyapp/DONT_CHANGE/LICENSE.md`. FLIR
Spinnaker/PySpin and DataRay software are installed separately under their manufacturers'
licenses.
