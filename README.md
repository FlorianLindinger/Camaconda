# Camaconda

Live beam profiler for Windows: shows a camera image with a color map, fits a rotated 2-D
Gaussian (1/e² diameters, ellipticity, angle, center), measures ISO 11146 second-moment
widths (D4σ), plots profiles and signal over time, warns about high signal, and saves
snapshots, videos and CSV logs.

The project marks FLIR Boson, PointGrey/FLIR machine vision and generic Windows
video capture as hardware-tested. Individual models and drivers can differ.
HIKMICRO, Seek Thermal, DataRay WinCam and several vendor SDK integrations were
implemented from documentation or community work and are marked *untested*.
See the [camera table](#cameras) for requirements and hardware status.

![Camaconda displaying a simulated beam with a Gaussian fit and four numbered callouts](docs/camaconda.png)

**Simulated beam in the running app.** **1** selects the camera or simulator.
**2** shows the peak camera signal as a percentage of the configured scale.
**3** marks the fitted 1/e² beam outline in the zoomed image.
**4** opens the measurement quality checks.

## Start

**With the launcher (Windows, nothing to install):** double-click
`Setup - run first and after moving folder.cmd` once, then start Camaconda with the
*Camaconda* shortcut. Use *Camaconda (Debug)* to keep a terminal open.
The first start installs uv, Python 3.12 and the
packages for the current Windows user (no admin rights); later starts take about a second.
Run Setup again after moving the folder. The launcher is
[PyApp-Template](https://github.com/FlorianLindinger/PyApp-Template) (`code/pyapp`): Python
version and packages are set in `code/pyapp/developer_settings.py` and locked in
`code/pyapp/generated/uv.lock`. Camera SDK bindings installed from Camaconda's own install
entries stay until the developer tool *sync* (`code/pyapp/Open Developer Tools Menu.cmd`)
makes the environment match the lock file again.

If Camaconda is already running, the launcher asks whether to close it and start
again. Choose **No** to leave the current session running and cancel the new start.

**With your own Python:** needs Python 3.10 or newer and these packages:

```
pip install PySide6 pyqtgraph PyOpenGL numpy scipy numba opencv-python matplotlib tifffile pyserial comtypes
# optional, Seek Thermal: pip install pyusb libusb
```

Then run `python code/main.py`.

Pick a camera in the source dropdown at the top of the sidebar. Enable *Debug: Simulated
Beam Instead of Camera* in *Advanced* to use the test video. Its entry disappears when
you select another source or turn the toggle off. Turning it off restores the last
camera selection.

## Cameras

The dropdown lists video devices by name, detected FLIR COM ports, and the other sources
below. Integrated cameras are listed last; hide them with *Advanced → Camera list → Hide
integrated cameras*. Other cameras are ordered by the most recent
USB arrival when Windows provides it, then by the last successful connection in the app.
The camera type is detected from the device. Each type lives in its own folder
`code/cameras/<type>/` with `camera.py` and a `settings.py` for its fixed settings (pixel
values for 0/100 %, resolution, ...). Pixel size, exposure and gain are set in the GUI and
remembered per camera unit. Serial numbers take priority over device paths or source keys.
Without a serial number, check calibration after switching USB ports. A saved unit value
takes priority over the camera's pixel pitch. Legacy type values are used as a fallback
with a warning when no unit value or camera default is available. Supported self-correction intervals can be set for each
connected camera in *Advanced*. Set the warning level in *Advanced → Warnings → High signal warning [%]*
(not remembered: each connection starts at the camera's own level). Their defaults are
in each camera type’s settings file. Pixel size uses
the camera's value when available and otherwise starts unset. Enter 0 to clear it.
Exposure and gain have sliders when their ranges are known. Hold Shift while pressing an
arrow key on a focused slider to move ten steps. For generic OpenCV cameras,
set `GAIN_LIMITS` in `code/cameras/generic/settings.py` to enable a gain slider.
Without a saved exposure, a camera starts at the shortest value the camera allows (if the
camera reports it), so a strong beam can't saturate the sensor right away.

The Colors menu always starts with *Default*. Use the arrow keys in the open menu to
preview colors. Other palettes move up after ten continuous minutes of use.

| Camera | Needs | Notes |
| --- | --- | --- |
| FLIR Boson | nothing | With one camera, pick its video device or COM port. Camera commands (FFC, serial number) over the COM port with Camaconda's own implementation of FLIR's serial protocol, no FLIR SDK needed. Optional manual FFC, see `code/cameras/flir_boson/README.md`. |
| PointGrey / FLIR machine vision (Blackfly, Grasshopper, Chameleon, ...) | FLIR FlyCapture2, or Spinnaker SDK + PySpin | See *SDKs and drivers* below. 16 bit, auto exposure/gain/gamma off, real exposure (µs) and gain (dB). |
| HIKMICRO pocket thermal cameras (Mini2 family, e.g. Mini2Plus V2) | nothing | Reads the raw 16-bit sensor counts from the camera's UVC stream (256 x 392 YUYV). Layout from community work on related models. Untested on a Mini2Plus V2. |
| Seek Thermal CompactPRO | `pip install pyusb libusb` and the WinUSB driver (see *SDKs and drivers*) | USB protocol ported from libseek-thermal; flat field and dead pixel correction included. Untested. |
| DataRay WinCam (WinCamD, ...) | DataRay software; its ActiveX control must be 64-bit (ask DataRay) | Untested (experimental). Only offered if the control is installed. |
| Basler (ace, dart, boost, ...) | `pip install pypylon` | Untested. Deepest mono format (e.g. Mono12), auto exposure/gain off, exposure µs, gain dB. Listed by serial number. |
| Allied Vision (Alvium, Mako, Manta, ...) | Vimba X + `pip install vmbpy` | Untested. Same defaults as Basler. |
| IDS (uEye+, U3/GV series with IDS peak) | IDS peak + `pip install ids_peak ids_peak_ipl` | Untested. Gain is IDS's linear factor. |
| Thorlabs scientific (Zelux, Kiralux, Quantalux) | ThorCam + its `thorlabs_tsi_sdk` package | Untested. Bit depth and pixel size come from the camera. Set `DLL_DIR` in its settings.py if the SDK DLLs aren't found. |
| Any GenICam camera (USB3 Vision, GigE Vision: Baumer, JAI, Teledyne, FLIR, ...) | `pip install harvesters` + the vendor's GenTL producer (.cti) | Untested. Producers on `GENICAM_GENTL64_PATH` are found; others go in `CTI_FILES`. |
| Thorlabs DCx / IDS uEye, Hamamatsu (DCAM), PCO, Andor (SDK3) | `pip install pylablib` + the vendor driver/SDK | Untested. Exposure in ms, no gain control. `BIT_DEPTH` in settings.py sets 100 %. |
| Any other camera Windows sees (webcams, UVC cameras, capture cards) | nothing | OpenCV. Color is converted to grayscale. Exposure/gain in OpenCV's units (DirectShow: log2 of seconds, -13 = 1/8192 s). |

Types marked *untested* (in this table and as `[untested]` in the camera dropdown) were
written from the vendors' documentation but never run on a real camera; connecting one
prints a warning. Please report what works.

Missing Python packages are installed from the app. When a camera of a supported make is
plugged in over USB (recognized by its USB vendor ID) and its package is missing, the camera
dropdown ends with an *Install support: ...* entry (e.g. `pypylon`). Picking it asks, then
installs it into Camaconda's environment in the background (started through the launcher:
with the launcher's uv; otherwise `pip install`, or `uv pip install` in an environment made
by uv); afterwards the camera shows up in the dropdown. If the camera
needs vendor software pip can't install (ThorCam, Vimba X, IDS peak, DCAM, ...), a *Set up
...* entry shows the steps, opens the download page and the camera's settings folder (for
paths such as `DLL_DIR`). Network (GigE) cameras can't be recognized this way:
*Advanced → Camera list → List installs for all camera types* lists the installs for every type. The 3D tab offers *Install PyOpenGL* the same way (restart afterwards).

**Camera signal** is the percentage of the configured range, computed as
`100 × (counts − zero) / (full scale − zero)`. After background subtraction,
Camaconda divides the signed residual by the same span and multiplies by 100.
These readings depend on exposure, gain, detector response and beam area.
They do not measure optical power in watts or establish a safe exposure limit.

*Camera exposure/gain* change
the camera itself (if it supports it). The color range (*Image*, *100%*, or *Custom*)
and *Visual gain* control the displayed colors and color captures. The linked Visual
gain sliders in Image → Colors and the bottom bar multiply brightness above the selected
color range's lower bound. At 1× the color range is used as set. Measurements, signal
warnings, and raw captures use the original camera values.

### SDKs and drivers

Only some cameras need extra software from the manufacturer. None of it is in this
repository (the licences don't allow passing it on), so each user downloads it once.

**FLIR Boson:** nothing to install. Camaconda sends the camera commands (FFC, serial number)
itself over the Boson's COM port (`pyserial`); FLIR's Boson SDK is not needed.

With multiple Bosons, select a *Pair Boson* entry in Camera and confirm that the COM
port and video path belong together. A paired entry is remembered when the port reports
a USB serial number. Selecting an ambiguous video stream alone disables serial commands.
For multiple PointGrey cameras, select the SDK entry by serial number. If the SDK cannot
identify a unique camera, disconnect the other cameras before selecting it.

**PointGrey / FLIR machine vision cameras** need one of FLIR's two SDKs (`BACKEND` in
`code/cameras/flir_pointgrey/settings.py`; "auto" takes PySpin if installed, else FlyCapture2):

* **FlyCapture2** (older SDK, many PointGrey cameras such as Blackfly, Flea3, Grasshopper3,
  Chameleon3): install FlyCapture2 2.x with its driver. Nothing else: Camaconda calls its C
  library directly, so any Python version works. Tested with a Blackfly BFLY-U3-23S6M
  (1920 x 1200, 16 bit, ~35 fps).
* **Spinnaker + PySpin** (newer SDK, needed for newer cameras such as Blackfly S):
  1. Install Spinnaker from Teledyne
     (<https://www.teledynevisionsolutions.com/products/spinnaker-sdk/>, free account).
  2. From the same download page get the *Python* package for your Python version
     (`spinnaker_python-<version>-cp3XX-cp3XX-win_amd64.zip`; the *Set up* dialog says
     which Python Camaconda runs). It must match the Spinnaker version and your Python
     version (PySpin lags a few Python versions behind).
  3. Unzip it and put the `.whl` file (or the whole unzipped folder) into
     `code/cameras/flir_pointgrey/not_synced_sdk/` (the *Set up* dialog's *Open SDK
     Folder* button creates and opens it; Git ignores it). The camera dropdown then shows
     *Install support: FLIR / Point Grey*, which installs the wheel.
     Don't `pip install pyspin` (an unrelated package) or `pip install spinnaker-python`
     (PyPI only has an old build for Python 3.8).

Each SDK installs its own driver and a camera works with the SDK whose driver it uses, so
install only one of them for a camera (uninstall FlyCapture2 before switching to
Spinnaker).

**Seek Thermal CompactPRO**

1. `pip install pyusb libusb` (the `libusb` package brings the DLL).
2. Plug the camera in, start Zadig (<https://zadig.akeo.ie/>), *Options → List All
   Devices*, pick the Seek device (USB ID 289D:0011) and install the *WinUSB* driver.

**DataRay WinCam**: install DataRay's own software (from DataRay, with the camera). There is
no other way: DataRay's only programming interface is its ActiveX control, and the camera
works as the licence key for it. The control must have the same bitness as Python (normally
64-bit). If only the 32-bit control is installed, the dropdown entry says
"32-bit control!": ask DataRay for the 64-bit OCX. (Without it, a small 32-bit helper process
would be needed, as msl-loadlib or the nanosquared project do; not built in yet.)

Spinnaker and PySpin are FLIR's proprietary software under FLIR's licence: free to use, but users install them themselves.

### Adding a camera

How the camera folders fit together (discovery, packages, vendor software) is in
[code/cameras/README.md](code/cameras/README.md).

1. Copy [the camera template](code/cameras/template_company_series/) to
   `code/cameras/<company>_<series>/` and adapt its `settings.py` and `camera.py`.
   Use a manufacturer-only name for a backend shared by several product series.
2. Follow the template's registration steps after testing the new camera.
   For a vendor SDK, subclass `SdkCamera` (`code/cameras/sdk_camera.py`, see
   `code/cameras/basler/`); it lists cameras by serial number and explains missing software.
   Keep `tested_on_hardware = False` until the type has run on a real camera.
3. Optional: `pixel_size_um`, real exposure/gain (`exposure_unit`/`gain_unit` plus
   `set_exposure`/`set_gain`, and `minimum_exposure()` for a safe first exposure),
   `is_connected()`, `run_self_correction()` (set `supports_self_correction`),
   `description`. Set `control_settling_frames` if the camera delivers buffered frames
   after an exposure or gain write. The default is zero.
4. Add a test in `code/tests/test_cameras.py` (a fake device is enough, see the Seek test).

## Using it

Hover over any setting for a tooltip. Click *Help* in the bottom bar for keyboard
shortcuts and mouse controls.

Use **Advanced → Troubleshooting → Report a Problem or Request a Feature** to open a GitHub draft.
With the launcher, the draft link includes versions, the camera description, backend
and recent cleaned output. Review it for private information before submitting.
The feedback button is disabled when you run Camaconda directly with Python.

* **Window** — The views sit beside the sidebar. Drag a tab out of its strip or drag a
  panel by its title bar to split the workspace or tab it with another panel. Drag along
  the strip to reorder tabs. The minus button returns a split panel to the main tab strip.
  Right-click a tab (or a split panel's title bar) to hide it; *Hidden tabs* in the same
  menu shows it again. One panel stays visible. The layout is remembered.
  Expand *Camera*, *Image*, *Measurement*, *Capture* or *Advanced* for the
  corresponding task. *Top & bottom bars* controls shared readouts and shortcuts.
  Drag the divider above Messages to resize the output area. Messages stays on the
  latest lines when it was already at the bottom. Wheel scrolling over sidebar controls
  scrolls the sidebar. Ctrl+H toggles it. The bottom bar includes *BG*, a camera icon, fit widths, and the latest
  message (up to 24 characters, with the full text on hover) while the sidebar, which
  shows the messages itself, is closed. Camaconda uses a period as the decimal separator.
* **Plots:** right-click or double-click any plot for its settings. The *Plot settings*
  submenu in 2D plots edits the same controls as the sidebar. Use *Y axis* for exact
  limits and the small *A* button for automatic limits. A range typed there stays while
  the data changes. Mouse wheel zoom is available outside Metrics and the profiles; the
  profiles can't be zoomed or moved with the mouse or touchpad at all. In the 3D Height Map, right-drag or the wheel zooms, middle or Ctrl+left drag moves.
* **Background:** block the beam, click *Take Background* (Ctrl+B, averages *Average over*
  seconds), then tick *Subtract Background* in the sidebar or *Sub. BG* on the bottom
  bar. With the beam blocked, you can also tick either checkbox directly to capture a
  missing background and enable subtraction after saving. Each camera has its own
  `background.tiff` and `dead_pixels.json` under `code/src/local_data/cameras/<type>/<device>/`.
  Background capture starts a new camera averaging window so earlier exposures
  cannot affect the result. Background, snapshot, M² and Diff reference captures
  cancel if the frame format or camera averaging setting changes during collection.
  Background files are 32-bit float TIFFs. Camaconda identifies a camera by serial
  number when available, then by device path or source key. Calibration files from earlier versions
  were shared by camera type. Retake backgrounds and mark or detect pixels after upgrading.
* **ROI:** *Analyzed region (for all)* in the ROI group picks what the fit, profiles and
  metrics use. *ROI*: the red rectangle (drag/resize it). *Full*: the whole image.
  *Zoomed*: the visible part of the full image. It starts at the red rectangle; the mouse
  wheel, Ctrl+wheel or a touchpad pinch zooms, dragging or two-finger scrolling moves, and
  a double-click shows the whole image. The *ROI View* tab is only shown in the *ROI* mode.
  *Display → Show ROI outline* toggles the rectangle
  independently of analysis.
  *Show X* and *Show Circle* enable independent markers. Drag from inside the circle
  or move the selected ROI or marker with the arrow keys. The X takes priority where the
  markers overlap. The X keeps a minimum on-screen size when zoomed far out.
  *Display → Show Ruler* and *Coordinates on edges* apply to the full
  image and the ROI View. Edge coordinates are in µm or mm when the pixel size is set. Rulers show µm (and the length in pixels), or image pixels
  while the pixel size is unset. The distance is measured
  from the center of one end tick to the center of the other. Right-click the image for
  display options, *Measure distance*, snapshot and screenshot.
* **Image annotations** (*Display*): *Highlight saturated pixels* (on by default) paints
  pixels at or above 100 % of the camera's full scale pink. *Beam contour 50 %* (FWHM, white) and
  *Beam contour 13.5 %* (1/e², orange) each outline the measured beam in the analyzed
  region at that fraction of its peak above the baseline (the median of the region's edge; nothing is drawn while
  no beam stands out of the noise). Three crosshairs span the image: *at peak* (red,
  solid), *at centroid* (D4σ, cyan, dashed) and *at fit center* (white, dotted).
* **Averaging:** *Camera → Average frames* applies a moving average before display,
  analysis and saving. Fit, Metrics, Profile Mean and Profile Max each have their own
  additional frame-average setting (default 1 frame); the fit's averages only the fitted
  region (ROI and margin). Fit-derived Metrics use the fit result. ROI signal,
  peak position, D4σ and D80 in Metrics use its own frame average.
  Exposure and gain writes reset the averages. Auto exposure pauses during snapshot,
  background, reference and M² collection. A control change mid-average cancels the capture.
  Snapshot metadata records applied controls, with separate `requested_exposure` or
  `requested_gain` when different. An unconfirmed value is null.
  The signal bar's fill and warning use the brightest pixel in the current full camera frame.
* **Colors:** open *Image → Colors* for the colormap, display gain,
  range and signal-bar coloring. *Default* goes from black through dark
  gray, blue, cyan, green, yellow, orange, red and purple to white.
  *Gray 64*, *Gray 8*, and *Green Scale* use discrete levels. *White Hot* and *Black Hot*
  use standard and inverted grayscale. *Beam Rainbow*, *Thermal Rainbow*, *Ironbow*,
  *Fire*, and *Ice* are gradients inspired by camera and beam-profiler palettes.
  *Color Range* sets the palette endpoints. *Current full range* and *Current ROI range*
  report averaged minima and maxima before color clipping, at up to 5 Hz.
  *Use current full range* copies the full-image
  values into *Custom* and selects it. *Use current ROI range* copies the active
  ROI's minimum and maximum instead. *Logarithmic colors* spreads the palette over
  three decades below the color maximum (1000:1) to show faint wings; it applies to
  the image, ROI view, signal bar and saved color images, not to measurements or the
  3D height map.
* **Two-photon correction:** under *Background*, enable *Two-photon correction
  (square root)* if the unsaturated camera signal is proportional to excitation
  squared. Camaconda removes the baseline, clips negative values and takes the
  square root in full-scale-normalized units for the image, profiles, fit and Metrics.
  While it or *Logarithmic colors* is on, a purple strip above the panels says so and
  a copy of the setting appears in *Active modes* at the top of the sidebar.
  The option starts off. The signal bar uses camera signal. Raw recordings and
  TIFF sensor channels retain sensor values.
* **Signal bar:** the number and bar show the brightest pixel (the number also above 100 %);
  cyan, white, and yellow mark the 5th, 50th, and 95th percentiles of the averaged ROI.
  Violet marks its mean. Red holds the highest reading shown by the full-frame bar.
  In the *Full* region mode, the other lines use the full averaged image.
  The gold arrow is only a mark to remember a level (drag it by its grip); it changes
  nothing. The warning threshold is *Advanced → Warnings → High signal warning [%]* (default 99 %).
  The black arrow is where *Camera → Auto-lower exposure* (off by default, for cameras with an
  exposure control) shortens the exposure so the peak drops to the target (default
  90 % → 70 %); a message says each time it happens.
  *Colors → Match signal bar to image colors* (on by default) applies the image palette
  and range along the bar while keeping its fill on the camera signal scale.
  Double-click the bar, use its right-click menu or press Ctrl+P to reset the red MAX line
  (the highest value since the last reset).
* **Fit and measurements:** the Gaussian fit gives 1/e² diameters, ellipticity, angle and
  fit error. It runs automatically for visible fit overlays, selected fit readouts or
  active Metrics plots, CSV logs that include fit results, and stability runs. Fit FPS
  alone leaves it off. Enable *Symmetric Gaussian* to fit a circular spot with a shared diameter.
  The Fit controls allow the center anywhere in the image and widths larger than the ROI
  by default. Turn either option off to constrain the center or the horizontal and vertical diameters to
  the ROI. The minimum and maximum width fields apply to both 1/e² diameters in pixels,
  even when the ROI is off. Choose µm in *Width limit units* when the camera has a pixel
  size set. Pixel and micrometer values are saved separately. Physical limits pause
  when pixel size is unset. Leave a field blank to omit that limit.
  Toggle the ellipse, minor and major diameter lines, and hollow center circle independently.
  Image overlay lines (fit, contours, crosshairs) share one thickness that scales with the
  shorter image side. The fit ellipse is an anti-aliased dark rim with light dashes.
  *Gaussian fit error* in Metrics plots the RMS residual as a percentage of the fitted
  frame's intensity range. Its plot appears only when ticked under *Measurement → Metrics*. Set the yellow, orange, and red thresholds under *Fit → Fit error colors*.
  Below the first threshold the error is white. The bottom bar marks fit values in red
  within 0.5 px of a center bound or 1% of a width bound. Hover over *Near fit limit*
  to see whether the ROI, camera edge, or a numeric bound is involved and where to
  change it. ISO 11146 D4σ and D80 are calculated automatically when a selected
  top or bottom bar readout, active *Metrics* plot, or running CSV log needs them.
  D4σ gives the minor and major second-moment widths. The average width is their
  arithmetic mean. D80 is the
  diameter enclosing 80% of the background-corrected signal around its centroid, using
  the ROI border median as the baseline and positive residuals as signal. Both work
  independently of the Gaussian fit. In *Metrics*, *D80 as 1/e² diameter* scales the readout and plot by
  √(2 / ln 5) for comparison with a circular Gaussian. CSV keeps the original D80.
  D4σ and the fitted diameters already match the 1/e² convention for a Gaussian.
  Sizes, including the average fit width, appear in pixels until a pixel size is set.
* **Panels:** *Profile Mean* and *Profile Max* (horizontal and vertical, dashed: the fitted Gaussian), *Metrics*
  (width, signal and position over time, with up to 24 h of history. 📌 pins values, *Max*/*Min* track extremes
  with labeled reference lines). Use the *Measurement → Metrics* sidebar group to show or hide each
  metric independently. Drag plot title bars inside the *Metrics* tab to rearrange or tab
  plots, and drag the dividers to resize them. Scroll vertically if the plots exceed
  the available space. Camaconda remembers the plot layout.
  Horizontal and vertical fit center and peak pixel positions each have their own dockable plot. Positions use
  full-image pixels measured from the upper-left corner. The fitted minor and major
  diameters, D4σ minor, major and average widths, and D80 also have individual plots.
  Profile and Metrics navigation stays within the available X data and the Y
  data range plus 5% padding on each side. Metrics also respects its history window,
  and its y range always includes the 📌, *Max* and *Min* lines.
  In *Axes & layout*, **Auto Y** autoscales each plot independently, and **Fix Y** fits
  each y axis to the current data once and keeps it there. **Reset all** clears every
  plot; right-click a plot for *Reset this plot's data*. **Auto X** fits the shared time
  axis to the data, and **X range…** sets its minimum and maximum relative to now.
  **Arrange** tiles the enabled plots. **Plot order…** sets their saved arrangement order.
  *Show X axis* toggles the label and numbers while keeping the tick marks. It starts
  off. *Record while minimized* continues collecting plot history while the tab is
  hidden or Camaconda is minimized. It starts off. Pauses leave gaps between retained
  samples, and older samples age out of the history window.
  The Profile fit overlays, Metrics history, and ROI color matching controls sit in their
  respective tab headers.
* **Top & bottom bars:** for each live reading, button and the messages, choose
  *Top* (a full-width bar above the sidebar and panels, hidden while it has nothing to
  show), *Bottom* (the
  status bar) or *Off*. Set the maximum update rate (default 2 Hz) and each bar's font
  size; its buttons and fields grow with the font.
  *Exp.* is an exposure slider on supported cameras. *Measure* (or M) measures a
  distance: click two points; it shows the length, Δx and Δy (µm with a pixel size).
  *Screen* saves an annotated
  PNG and also saves a snapshot when a camera is connected. Recording is an optional
  shortcut. The default layout puts fit values on the left and general readings,
  including optional X and circle marker coordinates, on the right.
  Use **Readout order…** to change the order across the bottom bar.
  Help and FPS readings hide first as space runs out, followed
  by the latest message.
  Fit error uses two significant digits. Other readings use three significant digits
  while decimals are needed, then round to a whole number. The latest
  message sits on the right when *Messages* is enabled, with the full summary on hover.
  *Stability* records for N minutes, reports mean, std, peak-to-peak, drift and pointing,
  and saves CSV. The sidebar section *Measurement → Stability* chooses what is recorded (default: max
  signal, fit center x/y and fit diameter; also mean/sum signal, fit minor/major diameter
  and ellipticity, centroid, peak pixel, D4σ and D80). Lengths are in µm with a pixel
  size, else in pixels. *M²* measures a caustic: enter the camera position, click *Capture Point*
  or press Enter (averages *Frames* frames, D4σ diameters inside the ROI), wait until the
  button is free, move the camera and repeat. *Step* advances the position after each
  point; double-click a position to correct it. Saturated points are refused, a repeated
  position asks first; the *Notes* column flags a ROI narrower than 3 beam diameters, a
  missing background and repeated positions. It fits the ISO 11146 hyperbola per axis and
  shows M² ± σ, waist diameter and position, Rayleigh length, divergence, the waist
  difference between the axes (astigmatism), points far off the curve, and how many
  more positions ISO wants within zR and beyond 2 zR (needs the pixel size and wavelength).
  Repeated measurements contribute to the fit. Coverage counts each position once.
  The plot marks each waist and its ±zR range; the residual plot below shows bad points.
  *Beam axes* measures tilted elliptical beams along their own principal axes (one
  common angle). A point is rejected if any contributing frame reaches 99% in the ROI
  after dead pixel correction and before averaging. Points (with raw peak percentage,
  exposure, gain, ROI, rotation and background state), fit,
  a PNG of the plot and one TIFF of the measured frames per point go to
  `captures/m2/<session>/`; *Open…* continues a session.
  *Calc* is a thin-lens calculator for single-lens imaging. Pick what you know under *Known*
  (focal length with lens → object, lens → image, object → image or magnification; or both
  distances) and it gives the rest: focal length, both distances, object → image distance,
  magnification and the size of one camera pixel in the object plane (enter that as the pixel
  size to measure in the object plane). An object → image distance has two lens positions.
  The tab strip also includes *3D Height Map* (the ROI as a rotatable
  surface in the same colors, drawn with OpenGL; needs PyOpenGL) and *ROI View*. The height map has *Front* and *Back*
  views along the y axis, *Left* and *Right* along the x axis, and *Top* along the z axis.
  Check *Fix min* or *Fix max* to hold that height-axis limit. Edit its value for a
  custom limit or uncheck it to resume automatic scaling.
* **Diff:** Compare the full live frame with a reference in camera counts. **Use Live**
  captures the next frames using *Capture → Snapshot → Avgs. for Snapshot*. **Load TIFF**
  accepts a Camaconda snapshot or a single grayscale TIFF. For a grayscale TIFF that
  already had its background removed, check *TIFF already background-subtracted*.
  Diff uses background-subtracted pixels when both images have them and raw pixels
  when both have raw data. It matches the orientation of Camaconda snapshots to the
  live frame. For a grayscale TIFF, use the same orientation as the live frame.
  *Signed* shows increases in red and decreases in blue. *Absolute* shows the magnitude
  in grayscale. Set a fixed *Color span* to compare changes over time.
  The local TIFF copy restores the reference on restart and updates when the original
  TIFF changes. **Reload** forces a reread. If the original
  is missing or unreadable, Diff warns and keeps using the last readable copy.
* **Diff → Compare saved TIFFs…** opens a separate comparison window. Select a
  reference and a current Camaconda snapshot or single grayscale TIFF, then click
  *Compare*. This leaves the live source and active Diff reference unchanged.
  The two images must have matching dimensions after orientation. Both use the
  corrected plane when available in both files. Otherwise both use raw counts.
  Plain grayscale TIFFs are treated as raw, regardless of the live Diff checkbox.
  * **Peak-normalized** removes the configured zero from raw counts (defaults to
    zero) and divides each image by its own positive peak. **Absolute counts**
    preserves levels. Check the exposure, gain, calibration and magnification
    warnings before interpreting the shared-scale images or signed difference.
  * **Align centroids for plots** translates the current image with bilinear
    interpolation. Only overlapping pixels enter the difference and the overlaid
    horizontal and vertical mean profiles. No magnification correction is applied.
  * The table uses full stored frames before translation, ignoring saved ROIs
    and display transforms. It compares D4σ diameters, minor/major ellipticity
    and centroids. Matching pixel sizes give µm. Other comparisons use pixels.
  * **Save HTML…** exports the displayed result with embedded plots, analysis
    settings, saved metadata and SHA-256 file hashes. Review the report for device
    identifiers before sharing. Keep the two original TIFFs to repeat the analysis.
* **Camera:** *Disconnect*/*Connect* releases the camera and takes it back.
  *Advanced → Camera → Camera signal scale* changes the raw values shown as 0 % and 100 % for this
  camera and opens its folder (background, dead pixels, limits).
* **Display:** *Peak blur* smooths the image before the brightest pixel is searched
  (peak markers and peak metrics); *Coordinates on edges* labels the image edges.
  *Grid Lines* splits the image into that many cells; each cell is halved again for every
  doubling of zoom.
  *Fit → Max fit rate* limits how many fits run per second (lower it to save CPU).
* **Dead pixels:** Under *Advanced → Camera → Dead Pixels*, *Detect in Background* finds hot/dead
  pixels. Ctrl+click the image marks or
  unmarks one. Camaconda replaces marked pixels with the median of their neighbors.
  It saves the map in the individual camera’s `dead_pixels.json`, using its serial
  number when available and otherwise its device path or source key.
* **Snapshot** (Ctrl+S) saves the averaged camera image. TIFF stores a color preview, raw
  pixel values (averaged if configured), and a background-subtracted page when applicable. Its metadata is embedded.
  *If the name is taken* adds a number or the date and time, replaces the file, or asks
  for a name (snapshots, screenshots, recordings and logs).
  PNG stores the color image and writes metadata to a separate JSON file. *Also Save
  Annotated Screenshot* saves an extra PNG of the visible main panel and signal bar with
  measurement details below. The **Screen** button saves that PNG and starts a
  normal snapshot using the configured format and frame averaging when a camera
  is connected and no snapshot is in progress. With no camera, **Screen** saves
  the annotated PNG on its own. Relative paths use `captures/snapshots/` and
  `captures/screenshots/`. An absolute snapshot path saves the screenshot beside it.
* **Measurement quality** appears in the bottom bar. Hover for details or click
  to open *Measurement*. General checks cover acquisition, camera writes, clipping
  before averaging, background, averaging and calibration. Gaussian checks use
  the yellow error threshold, fit age, parameter limits and ellipse extent.
  D4σ and D80 have separate ROI warnings when those measurements are active.
  “No detected issues” only covers active checks. Snapshot metadata includes
  `quality_flags` at capture time, including clipping across contributing frames.
* **Alignment** stores one target per center method. Select *Gaussian*, *Centroid*
  (above the ROI median) or *Peak* and click *Set current beam as target*.
  The cyan crosshair marks the target and the yellow circle marks the live center.
  Positive X points right and positive Y points down. Displacements and radial
  tolerance use µm with a calibrated pixel size and pixels otherwise. Gaussian
  alignment also compares mean diameters. Restore the original camera, dimensions,
  orientation and pixel size before comparing, or set a new target. For a live
  camera without a serial number, confirm its identity after reconnecting.
* **Advanced → Troubleshooting → Camera diagnostics** starts collapsed. Check the received frame
  format, signal range, timing, write results and recording drops. *Limited by* says
  whether the camera or Camaconda's processing sets the frame rate (from the time spent
  waiting for each frame); the FPS readout's hover text says the same. Frames are read
  on a helper thread while the previous one is processed (`read_ahead` per camera type,
  `CAMERA_READ_AHEAD` in `config.py`). The image is colored only while a panel shows it
  or a video is recorded. *Run acquisition
  check* observes frames for three seconds without writing camera settings.
  *Disconnect and reconnect* is a separate action. *Copy diagnostics* includes
  the serial number only when selected.
* **Offline** → *Open TIFF…* temporarily replaces the live camera with a Camaconda
  snapshot or raw TIFF recording. *Close file* returns to the previous source.
  Drag the shared ROI and compare Gaussian and D4σ diameters (short × long), or
  switch to the usual profiles, metrics and difference views. The saved pixel size
  and signal scale are restored. Live rotation, mirroring, dead pixel correction,
  background subtraction and rolling averages are bypassed. For snapshots with a
  signed third page, toggle *Use saved background-subtracted image* to compare it
  with raw counts. The two-photon display option still applies to the selected plane.
  Recordings open paused. Step, seek or play at 0.25× to 4×. The time beside the
  slider comes from the saved frame rate. Playback reads one page at a time and
  slows down if processing cannot keep up. Metrics and logs use playback wall time.
  Paused redraws do not add samples. PNG previews and MP4 videos lack raw planes.
* **Recording** (Ctrl+R): raw TIFF (all bits) or color MP4, with a maximum length and "keep
  every n-th frame". Relative paths use `captures/recordings/`. A raw TIFF's first page
  holds the signal scale, frame rate and the camera settings at the start (as snapshots).
  A disconnect or change in camera, exposure, gain, orientation, camera averaging, frame
  format or signal scale ends the recording and saves queued frames. Start a new file to
  continue. The time limit also applies when the camera stops delivering frames.
  The bottom bar shows elapsed time, average written FPS, buffer use and dropped
  frames. The queue holds up to 300 frames or 256 MiB of image data, whichever
  comes first, with space for at least one frame. A full queue drops incoming
  frames. A warning appears after two seconds at or above 90% occupancy.
* **Data log** (Ctrl+L): tick the metrics, set *Every [s]* and *For [min]* (0 = until
  stopped). Intervals without a new sample are skipped. The CSV records frame arrival
  time, elapsed logging seconds, frame sequence, measurement time, control state number
  and fit completion time when available. A repeated fit timestamp identifies a reused fit.
  For script compatibility, CSV headings and stability statistics retain the legacy
  word “power” for camera signal. Integrated ROI signal is the sum of pixel signals
  in percent divided by 1000 (%·px/1000). Snapshot keys `power_zero_level` and
  `power_full_scale` still store the camera counts at 0% and 100%.
  Relative paths use `captures/logs/`. Stability runs save data and statistics in
  `captures/stability/`.
  On Windows, recording, data logging, stability runs, snapshots, and background
  captures keep the computer and display awake until their work finishes.
* **Windows notifications** appear when the launcher is used and a recording,
  stability run or timed data log finishes saving data. Click the notification to
  open the saved file. Windows notification settings can suppress these alerts.
* **High signal warning:** a red banner appears above the connected camera’s *High signal warning [%]*
  threshold. The warning and bar use the peak of each received full frame before
  dead-pixel replacement, averaging, background subtraction or display corrections.
  At 100% of the camera's configured scale the app also tints the background red
  and requests Windows taskbar attention and a desktop notification. The notification
  re-arms below 99%. The blue line on the signal bar marks the current ROI minimum.
  Each camera backend defines the raw values assigned to 0% and 100%. Camaconda
  requires finite, increasing endpoints. The percentage is a camera-signal scale.
  The terminal prints how long and how high the signal was above the limit, with date and time.
  In *Advanced*, select *Disable high signal warning for this camera* and confirm to turn
  off the high-signal banner, red tint, notifications and warning logs. The strip
  above the image displays **HIGH SIGNAL WARNING DISABLED** until you re-enable the warning
  or switch cameras. The choice is saved in the camera's `limits.json` as `"power_warning_enabled": false`.
  Open the file's folder with *Advanced → Camera → Camera signal scale → Open Camera Folder*. Set
  `POWER_WARNING_ENABLED = False` in the backend's `settings.py` to change the default
  for that camera type. A Boolean in `limits.json` overrides the backend default.
  An amber banner in the same position indicates that a previously connected camera has
  stopped responding. It clears on reconnection or when you choose another source.
  A banner stays until its cause has been gone for 0.5 s (`BANNER_HOLD_S`), so it doesn't
  flicker. Without frames, the image says why (no camera selected, can't open the camera
  with the reason and what to try, or camera disconnected and reconnecting).
  Reconnecting starts after 5 s without frames, after 2 s of read errors, or at once when
  the camera reports it is gone. Connection retries slow down from every 0.1 s to every 2 s.
  While minimized without reading, the camera connection is still checked every 5 s.
* **Continuous acquisition:** Windows shows a reminder after 24 hours. Minimizing
  pauses acquisition when *Record while minimized* is off and no capture, stability run,
  or data log is active.
* Right-click the bottom-bar readouts to copy them. Use *Advanced → Interface → Sidebar section
  order* to move sidebar sections. The search box above the sidebar shows only the
  settings whose name or tooltip contains all typed words. *Recently used* at the top of
  the sidebar copies the last changed settings; *Advanced → Interface → Recently used entries* sets
  how many (default 5).
* GUI preferences, window and dock layouts, ROI and marker positions, camera
  selection, and selected CSV columns are remembered in `code/src/local_data/gui_state.ini`.
  Under *Advanced*, use **Save GUI Settings…** to export a JSON profile and
  **Load GUI Settings…** to apply a profile on the next start. Profiles replace
  the saved GUI preferences. Camera calibration files, captured data, and active
  acquisitions are separate. **Reset GUI on Next Start** clears saved GUI preferences.

The 3D Height Map uses a decimated ROI mesh with up to 70 samples per axis, including
the last row and column. Use **Options** or the plot menu for 3D color and fit controls
and *Max redraw FPS* (default 15; lower it if the window feels slow, e.g. on a laptop on
battery, where graphics drivers often cap OpenGL at 30 FPS).
*Gaussian fit* draws a grid over the whole ROI, clipped at the height limits; fixed
limits also cut the surface flat. *Distinguish below surface* draws white lines above the
measured surface and black lines below it, visible through the surface.

Profile Mean and Profile Max each have a redraw limit and a moving average over
acquired profiles. Metrics history samples up to 30 times per second (longer histories
than 20 min keep 36 000 points, e.g. one every 2.4 s for 24 h); fit-based metrics update
at most at *Fit → Max fit rate*. The Metrics tab history starts at 60 s and the tab
defaults to at most 30 redraws per second, and the bottom bar can show the measured
redraw rate. Set *Max FPS* to *Unlimited* to remove a tab’s redraw cap.

In *Fit → Gaussian intensity limits*, each of amplitude, offset, and peak can be fixed
or bounded in camera counts. Leave an endpoint blank for an open bound, or enter
equal endpoints to fix the value. Offset is the model baseline, and peak is offset plus
amplitude. A fit near an active bound raises a bottom-bar warning.

## Reading saved files in Python

Snapshots and raw recordings are TIFF files with the settings stored as JSON in the
first page's description (needs `pip install tifffile`):

```python
import json
import tifffile

with tifffile.TiffFile("captures/snapshots/snapshot.tif") as tif:
    info = json.loads(tif.pages[0].description)["camaconda_snapshot"]
    color = tif.pages[0].asarray()  # the image as shown (RGB)
    raw = tif.pages[1].asarray()  # raw camera values (averaged if set)
    minus_bg = tif.pages[2].asarray() if len(tif.pages) > 2 else None

pixel_um = info["pixel_size_um"]  # None if unset
exposure = (info["exposure"], info["exposure_unit"])
x, y, w, h = info["roi_rect"] or (0, 0, raw.shape[1], raw.shape[0])
roi = raw[y : y + h, x : x + w]
# raw values -> the app's "% signal" scale
percent = (
    (raw - info["power_zero_level"])
    / (info["power_full_scale"] - info["power_zero_level"])
    * 100
)
fit = info.get("fit")  # d_short_um, d_long_um, angle_deg, center_x_px, ... if fitted
```

The image in the file is already rotated and mirrored as set (`rotation_deg`, `mirror`).
PNG snapshots keep the same JSON next to the image (`snapshot.png.json`).

A raw TIFF recording has one page per frame:

```python
with tifffile.TiffFile("captures/recordings/recording.tif") as tif:
    video = json.loads(tif.pages[0].description)["camaconda_video"]
    frames = tif.asarray()  # shape (frames, height, width), raw values
fps = video["fps"]  # frames per second as saved (after "keep every n-th")
settings = video["settings"]  # same keys as a snapshot's info, at the start
```

Data logs, stability runs and M² sessions are CSV files with a header row, for example
`pandas.read_csv("captures/logs/log.csv", parse_dates=["time"])`. M² sessions also keep
`m2_fit.csv` (the fit per axis) and the images of each point.

## Code layout

```
code/
  main.py              application entry point
  cameras/             one folder per camera type: camera.py + settings.py (see "Adding a
                       camera"); flir_boson/control.py: Boson serial commands;
                       flir_pointgrey/: PySpin and FlyCapture2 backends; simulated/ is the debug beam
  src/
    config.py            developer settings (paths, colors, update rates)
    core/                state.py (GUI <-> worker data), acquisition.py (camera, fit and
                       metrics threads), saving.py (snapshots, backgrounds, recordings),
                       data_log.py (CSV log), utils.py
    analysis/            fitting.py (Gaussian fit), second_moments.py (ISO 11146 D4σ),
                       optics.py (thin-lens imaging),
                       processing.py (frame accumulation, signal scale, color maps, overlays),
                       stability.py
    gui/                 main_window.py, panels.py (stability, M², OpenGL 3D height map), plots.py
                       (pyqtgraph), image_view.py, roi_view.py, docks.py, bottom_bar.py,
                       recent_settings.py, screenshot.py, camera_preferences.py,
                       file_naming.py, power_column.py, profile_panel.py,
                       calculator.py (Calc tab: thin-lens imaging),
                       plot_menus.py (right-click settings menus),
                       sidebar/ (one module per sidebar section: its controls),
                       qt_helpers.py (reusable widgets), icon.png
    local_data/          this computer's GUI state, backgrounds, dead pixels (not in git)
  tests/               pytest suite and run_all_tests.cmd
  pyapp/               the PyApp-Template launcher: developer_settings.py (name, Python,
                       packages), icons/, generated/uv.lock; DONT_CHANGE/ is replaced as a
                       whole on launcher updates and has its own checks (Ruff and Pyrefly skip it)
  pyapp_api.py         launcher API for package installation, notifications and feedback
```

## Tests

Double-click `code/tests/run_all_tests.cmd` to run the suite with the app's Python.
With the development environment active, run `python -m pytest` from the repository root.

The tests use the simulated beam (known ground truth), so no camera is needed.

## Development

**Checks before a commit and a push** (Git hooks). Setup turns them on; nothing to install.
`git_hooks` in `code/pyapp/developer_settings.py` picks the launcher's checks:

* each commit: secrets and personal data in the staged changes (*leaks*), Ruff lint and
  format check of the staged files (*ruff*), and Pyrefly type checking of the working
  files in the app environment (*pyrefly*).
* each push: the app's tests (*tests*, like `run-tests` in the developer tools).

Skip them once with `git commit --no-verify` or `git push --no-verify`.

**Type checking** uses the *strict* Pyrefly preset in `pyproject.toml`. Manual app checks, the
pre-commit hook and GitHub Actions show warnings and continue. Errors and tool failures block
the check. Use `--fail-on-warnings` with `check-pyrefly` or `check-ruff-pyrefly` to block on warnings too.
If the app environment lacks pytest, uv supplies it temporarily for Pyrefly and the test suite.

Only the pre-commit hook uses `pyrefly-baseline.json`, and only if that file exists
in the repository root. No baseline is required. Manual checks and the *App checks*
workflow run without one. The workflow calls PyApp’s `check_app.py` with `--ci`.
Setup points Git at `code/pyapp/DONT_CHANGE/data/git_hooks/`.

**GitHub workflows** (`.github/`):

With `github_actions = ["leaks-all", "checks-all"]`, both PyApp workflows run on branch pushes,
pull requests and merge queues across all branches.

* *App checks*: PyApp syncs the locked Windows environment, runs Ruff lint and format checks
  and Pyrefly, then runs the full pytest suite with offscreen Qt.
* *Leak check*: PyApp scans current tracked files and Git history for secrets and personal data.
  Gitleaks also scans for credentials and uploads a redacted SARIF report as `gitleaks-results`.
  Reviewed Gitleaks fingerprints live in `.github/.gitleaksignore`.
* Dependabot opens a pull request when a used GitHub Action has a new version.

For `main`, protect the branch on GitHub (*Settings → Branches*: require a pull request
and the *PyApp app checks* and *leaks* jobs) and work on feature branches.

## License

MIT, see [LICENSE.md](LICENSE.md) for Camaconda and the libseek-thermal notice. The
launcher in `code/pyapp/DONT_CHANGE` is PyApp-Template's, under the MIT License in
`code/pyapp/DONT_CHANGE/LICENSE.md`.
Users install FLIR's Spinnaker/PySpin and DataRay's software separately under the
manufacturers' licences.
