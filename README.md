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
  angle, center, fit error), ISO 11146 D4σ widths, D80, centroid and peak position.
- **Views:** full or zoomed image, ROI view, mean and maximum profiles, time-resolved
  metrics with up to 24 h of history, 3D surface, live difference against a reference,
  stability analysis and M² caustic measurement.
- **Capture:** snapshots (TIFF, PNG, NumPy or CSV) with raw data and metadata, raw TIFF
  recordings with an optional color MP4, annotated screenshots, and long-term runs and logs
  as CSV.
- **Safety aids:** high-power banner and notifications, saturated-pixel highlighting,
  optional automatic exposure reduction.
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
user without administrator rights. Later starts take about a second. Run Setup again after
moving the folder. If Camaconda is already running, the launcher offers to restart it.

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
2. Adjust exposure and gain under **Camera** (also available in **Important** at the top
   of the sidebar) until the peak stays below 100 %.
3. Block the beam and press **Ctrl+B** to take a background, then enable
   **Subtract Background**.
4. Read the fit results in the top bar and open the other tabs as needed.

## Supported cameras

| Camera | Requirements | Status and notes |
| --- | --- | --- |
| FLIR Boson | none | Tested. Commands (FFC, serial number) use Camaconda's own implementation of the Boson serial protocol; no FLIR SDK is needed. See `code/cameras/flir_boson/README.md`. |
| FLIR / Point Grey machine vision (Blackfly, Grasshopper, Chameleon, ...) | FlyCapture2, or Spinnaker SDK with PySpin | Tested with FlyCapture2. 8 or 16 bit; auto exposure, gain and gamma off; exposure in µs, gain in dB. |
| Generic Windows video devices (webcams, UVC cameras, capture cards) | none | Tested. OpenCV backend; color is converted to grayscale. Exposure and gain use OpenCV units (DirectShow: log2 of seconds, −13 = 1/8192 s). |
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

### Camera list and settings

- Integrated cameras are listed last; hide them with
  **Advanced → Camera list → Hide integrated cameras**. Other cameras are ordered by the
  most recent USB arrival, then by the last successful connection.
- Pixel size, exposure and gain are set in the GUI and remembered per camera unit. Units
  are identified by serial number when available, otherwise by device path or source key;
  without a serial number, verify the calibration after changing USB ports.
- Cameras start in 8 bit. **Bit depth** under **Camera** offers more where the camera has
  several mono formats. Every depth has its own background, dead pixels and limits.
- Without a saved exposure, a camera starts at its shortest exposure so that a strong
  beam cannot saturate the sensor immediately.
- Fixed properties of each camera type (raw values for 0 % and 100 %, resolution, default
  warning level) are in `code/cameras/<type>/settings.py`.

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

The full checklist (required and optional members, registration, testing) is in
[the template's README](code/cameras/template_company_series/README.md); the architecture
is in [code/cameras/README.md](code/cameras/README.md). In short:

1. Copy [the camera template](code/cameras/template_company_series/) to
   `code/cameras/<company>_<series>/` and adapt `settings.py` and `camera.py`. For vendor
   SDKs, subclass `SdkCamera` (`code/cameras/sdk_camera.py`; see `code/cameras/basler/`).
2. Optionally implement pixel size, exposure and gain control (`set_exposure`,
   `set_gain`, `minimum_exposure()`), `is_connected()`, `run_self_correction()` and
   `control_settling_frames`.
3. Register it: decorate the class with `@register_camera`, import it in the folder's
   `__init__.py` and add the folder to the list in `code/cameras/__init__.py`.
4. Keep `tested_on_hardware = False` until the type has run on real hardware.
5. Add a test to `code/tests/test_cameras.py`; a fake device is sufficient.

## User guide

Every setting has a tooltip. **Help** in the bottom bar lists all shortcuts.

| Shortcut | Action |
| --- | --- |
| Ctrl+S | Save snapshot |
| Ctrl+R | Start or stop recording |
| Ctrl+L | Start or stop long-term log |
| Ctrl+B | Take background |
| Ctrl+P | Reset the peak line of the power bar |
| Ctrl+Alt+click on the image | Mark or unmark a dead pixel |

### Workspace

- Tabs can be dragged to reorder them, split the workspace or group them with other
  tabs. Hover over a tab for a description. Right-click a tab to hide it; the
  hidden-tabs button next to the tabs restores it. The layout is remembered.
- The sidebar is organized into **Camera**, **Image**, **Display**, **Fit**, **Metrics**,
  **Long-term**, **Capture**, **Top & bottom bars** and **Advanced**. The search field
  shows only matching settings. Groups of up to three settings inside a section stay open.
  The mouse wheel only scrolls: it never changes a setting or zooms a line plot.
- **Important** at the top of the sidebar holds copies of frequently used settings
  (camera, exposure, gain, background, averaging, orientation, analyzed region, X and
  circle markers, peak crosshair, color map, visual gain); settings shown on a bar are left out. Choose its contents and order under
  **Advanced → Interface → Important settings…**. **Recently used** lists the last
  changed settings. Both can be moved with **Sidebar section order…**.
- The **Messages** area below the sidebar shows program output. When launched through PyApp,
  printed lines and Python log messages use `print_prefix` and `print_postfix` from the developer
  settings. It starts three lines high. Lines scroll sideways by default. **Wrap** enables wrapping and **Clear** empties the panel.
- Settings, layouts, ROI and marker positions and the camera selection are stored in
  `code/src/local_data/gui_state.ini`. **Advanced** offers export and import of settings
  profiles and a reset on the next start.

### Image and analyzed region

- **Analyzed region** selects what the fit, profiles and metrics use:
  **Zoomed** (default) uses the visible part of the image; **ROI** uses the red rectangle
  and adds the *ROI View* tab; **Full** uses the whole image. Zoom with the mouse wheel or a
  pinch gesture, pan by dragging, and double-click to show the whole image.
  When a camera starts zoomed in, a strip above the image offers to zoom out, once or
  always (**Zoomed in at start**, remembered per camera).
- **Coordinates on edges** labels the bottom and left image edges. Pixel coordinates are
  counted from the bottom-left corner with y increasing upward, in the image, the readouts
  and the metrics. With a pixel size set, edge labels are in µm or mm.
- **Beam contour 50 %** (FWHM) and **Beam contour 13.5 %** (1/e²) outline the beam
  relative to the peak of the whole image above the baseline (the 50 largest outlines per level);
  **Contours relative to ROI peak** uses the peak of the analyzed region instead. Crosshairs
  can mark the peak, centroid and fit center. **Show X**, **Show Circle** (drag its inside to
  move it, its edge to resize it), the ruler and grid lines are optional markers.
- **Highlight saturated pixels** paints pixels at or above the configured **Saturated at [%]**
  threshold white. The default threshold is 99% of the camera's configured range.
- **Color map** selects the palette, color range (*Image*, *100 %* or *Custom*),
  logarithmic scaling and visual gain. The default palette is called Default. These
  settings affect the display and color captures;
  measurements and raw data use the original camera values.
- **Power bar colors** fills the power bar either with the image color map or with a single
  color by level.

### Background, averaging and corrections

- **Background:** block the beam, click **Take Background** (Ctrl+B), then enable
  **Subtract Background**. Each camera unit stores its own `background.tiff` under
  `code/src/local_data/cameras/<type>/<device>/`.
- **Averaging:** **Camera → Average frames** applies a moving average before display,
  analysis and saving. The fit, metrics and profiles have additional averaging settings.
  Changes of exposure or gain reset the averages.
- **Dead pixels:** under **Advanced → Dead Pixels**, **Detect in Background** finds
  defective pixels and Ctrl+Alt+click marks or unmarks one. Marked pixels are replaced by
  the median of their neighbors. **Show Correction…** displays the current frame before and
  after correction and their difference.
- **Two-photon correction** takes the square root of the background-corrected signal for
  the image, profiles, fit and metrics. Active special modes are listed in
  **Active modes** at the top of the sidebar.

### Fit and measurements

- The Gaussian fit runs whenever a visible overlay, readout, plot, log or long-term run
  needs it. **Symmetric Gaussian** fits a circular spot. Width and center limits,
  intensity limits and the maximum fit rate are configurable under **Fit**.
- **D4σ** (ISO 11146 second moments) and **D80** (diameter enclosing 80 % of the
  background-corrected signal) are computed independently of the fit.
- *Which width to use:* the Gaussian fit is robust against noise and background offsets
  and is the natural choice for near-Gaussian beams. D4σ is the ISO 11146 standard for
  arbitrary beam shapes and M² measurements, but is sensitive to noise, background and a
  too small ROI. D80 is useful for flat-top, multimode or irregular beams where a Gaussian
  model does not apply.
- **Quality problems** in the top bar names the first problem the active checks found
  (clipping, background, calibration, fit error, fit limits, ROI size) in red. Hover
  over it for all of them and what to change. It is left out while there are none.
- Positions (fit center, peak pixel, markers) are shown in µm once a pixel size is set.

### Top and bottom bars

Each readout and button can be placed in the **Top** bar, the **Bottom** bar or turned
**Off** under **Top & bottom bars**. By default, the top bar shows the fit center, fit
widths and measurement quality, and the bottom bar shows the ROI peak, mean and integrated
power, the camera frame rate and the fit rate. Hover over a readout for its description.
The frame rate turns red when processing, not the camera, limits it; the reason and what
could make it faster are shown on hover. Further buttons: report a problem, average
frames and auto-lower exposure; recording shows a camera, and a red square while it runs. Font size (default 11 pt) and
update rate are adjustable. Right-click the readouts to copy them.

### Panels

- **Metrics** plots widths, power and positions over time. Choose the plots under
  **Metrics** in the sidebar, which also sets the maximum redraw rate (and shows the
  achieved rate), and the history length. The y-axis values are on the right. The tab header
  provides pinned values, maximum and minimum tracking (remembered for the next start;
  right-click a plot to switch or reset them only there),
  automatic or fixed y ranges, the x range, **Arrange** (always the same layout, related
  plots together) and **Reset**. Titles say "(ROI)" while only a part of the image
  is measured and "(sub BG)" while the background is subtracted; hover a title for how the value is measured. **Record while not shown** keeps collecting
  history while the tab is hidden or the window is minimized.
- **Profile Mean** and **Profile Max** show horizontal and vertical profiles with the
  fitted Gaussian, with similar axis controls in the tab header. **Keep as Reference**
  remembers the current profiles and draws them for comparison (**Show Reference**).
- **3D** shows the ROI as a rotatable OpenGL surface (requires PyOpenGL), optionally with
  the fitted Gaussian.
- **Long-term** records the quantities chosen under **Long-term → Run** for a set duration
  (empty: until stopped), optionally one sample per interval and with a video, and reports
  mean, standard deviation, peak-to-peak, drift and pointing; the samples (with date and
  time) and statistics are saved as CSV.
- **M²** measures a caustic. Enter each camera position and click **Capture Point**; the
  ISO 11146 hyperbola fit gives M², waist diameter and position, Rayleigh length,
  divergence and astigmatism, and reports how many more positions ISO 11146 requires.
  Sessions are saved in `captures/m2/<session>/`.
- **Diff** compares the live frame with a reference captured live or loaded from a TIFF.
  **Compare saved TIFFs…** compares two saved images, including D4σ widths, centroids and
  overlaid profiles, and can export an HTML report.

### Power warnings

- The banner appears when the peak exceeds **Advanced → Warnings → High power warning [%]**
  (default 99 %) and tints the background red. At 100 % the application also requests
  taskbar attention and shows a desktop notification.
- The output reports how long and how high the power exceeded the limit. Disable these
  messages with **Advanced → Warnings → Disable high power messages for this camera**.
- **Disable high power banner for this camera** turns off the banner, tint and
  notifications for the current camera. The warning level and both choices are stored in
  the camera's `limits.json`; `POWER_WARNING_ENABLED` in a camera type's `settings.py`
  and `POWER_MESSAGES_ENABLED` set the defaults.
- **Camera → Auto-lower exposure** (off by default) shortens the exposure when the peak
  exceeds a target level.

### Capture

All relative paths are saved under `captures/`, which Explorer shows with its own icon.
**Open Captures Folder** and the folder button on the bar open it. **Select Folder…**
changes where one kind of file goes and keeps its name; the folder is shown below.

- **Snapshot** (Ctrl+S) saves the image averaged over **Average over [s]** (default 1 s).
  TIFF files contain a color preview, the raw camera values, an optional
  background-subtracted page and the settings as metadata. Other formats: TIFF + PNG, PNG,
  raw-only TIFF, NumPy `.npz` and CSV; PNG, NumPy and CSV store the settings in a JSON
  file beside them. **Annotate Color Image** (on by default) adds a color bar with
  statistics and the measurement details to the color image, never to the raw data.
- **Screenshot** saves the visible panels with the measurement details below, by default
  together with a snapshot.
- **Recording** (Ctrl+R) saves a raw TIFF with all bits (by default with a color MP4
  beside it), a color MP4 or a color AVI, with optional averaging, maximum length (empty:
  until stopped) and frame decimation. Changes of camera, exposure, gain, orientation or
  frame format end the recording.
- Snapshot, screenshot, recording and long-term files each have their own path and
  **If the name is taken** choice.
- **Long-term → Log** (Ctrl+L) writes selected metrics to CSV every 0.1 s by default, until
  stopped or for a set time.
- On Windows, active captures keep the computer awake. Through the launcher, the taskbar
  button shows the progress of long measurements, and recordings, long-term runs and logs
  that end by themselves raise a notification (stopping one by hand does not).

### Troubleshooting

- **Advanced → Camera diagnostics** reports the camera, its serial number, the received
  format, value range, timing and whether the camera or the processing limits the frame
  rate, as text to select and copy.
- **Advanced → Report a Problem or Request a Feature** (also a bar button) opens a prefilled
  GitHub issue draft when Camaconda runs through the launcher. Review it for private
  information before submitting.
- Common messages:
  - *"OpenCV camera: no serial number"*: generic video devices do not report a serial
    number, so calibration is tied to the device path.
  - *"Couldn't draw the fit overlay"*: a plausible fit failed to draw; please report it.
    Without a clear beam the fit ellipse is simply not shown, without a message.
  - *"Power above 99 %"*: the peak exceeded the warning level; reduce exposure or gain.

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

### Logs

The bars and Metrics show **ROI sum** in k% (kilopercent). It is the sum of the
camera-range percentage for each pixel in the analyzed region. For example, 10
pixels at 100% sum to 1 k%, or one thousand percentage points.

Long-term logs and runs and M² sessions are CSV files with a header row, for example
`pandas.read_csv("captures/logs/log.csv", parse_dates=["time"])`. For compatibility, CSV
headings use the word *power* for camera power in percent; integrated ROI power is given in
%·px/1000.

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

Setup enables Git hooks configured by `git_hooks` in `code/pyapp/developer_settings.py`:

- **Commit:** scans staged changes for secrets and personal data, runs Ruff lint and format
  checks and Pyrefly type checking (strict preset in `pyproject.toml`).
- **Push:** runs the test suite.

Skip them once with `--no-verify`. The optional `pyrefly-baseline.json` in the repository
root is used only by the pre-commit hook.

GitHub workflows (`.github/`) run the same checks on pushes, pull requests and merge queues,
and scan the history for leaked credentials. Dependabot keeps the used actions up to date.
Protect `main` by requiring pull requests and the *PyApp app checks* and *leaks* jobs.

## License

Camaconda is released under the MIT License; see [LICENSE.md](LICENSE.md), which also
contains the libseek-thermal notice. The launcher in `code/pyapp/DONT_CHANGE` is
PyApp-Template's, under the MIT License in `code/pyapp/DONT_CHANGE/LICENSE.md`. FLIR
Spinnaker/PySpin and DataRay software are installed separately under their manufacturers'
licenses.
