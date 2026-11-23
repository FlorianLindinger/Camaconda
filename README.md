# Camaconda

Live beam profiler for Windows: shows a camera image with a color map, fits a rotated 2-D
Gaussian (1/e² diameters, ellipticity, angle, center), measures ISO 11146 second-moment
widths (D4σ), plots profiles and power over time, warns about too much power, and saves
snapshots, videos and CSV logs.

Works with a FLIR Boson thermal camera, PointGrey/FLIR machine vision cameras, HIKMICRO and
Seek Thermal pocket cameras, DataRay WinCam (experimental) and any webcam or USB camera that
Windows sees. A simulated beam can be switched on for testing without a camera.

## Start

Needs Python 3.10 or newer and these packages:

```
pip install PySide6 pyqtgraph numpy scipy numba opencv-python matplotlib tifffile pyserial comtypes
# optional, Seek Thermal: pip install pyusb libusb
```

Then run `python code/main.py`.

Pick the camera in the dropdown at the top of the sidebar. Without a camera, tick
*Advanced → Debug: Simulated Beam Instead of Camera*. The image, the title and the power bar
are marked "SIMULATED" while it runs.

## Cameras

The dropdown lists every video device by name, the COM ports and the other sources below. The
camera type is detected from the device. Each type lives in its own folder
`code/cameras/<type>/` with `camera.py` and a `settings.py` for its fixed settings (pixel
values for 0/100 %, resolution, ...). Pixel size, exposure and gain are set in the GUI and
remembered per camera type, like the background and the dead pixel list. The first time a
camera type is used, its exposure starts at the shortest value the camera allows (if the
camera reports it), so a strong beam can't saturate the sensor right away.

| Camera | Needs | Notes |
| --- | --- | --- |
| FLIR Boson | nothing | Pick the video device or the COM port, the other is found. Camera commands (FFC, serial number) over the COM port with Camaconda's own implementation of FLIR's serial protocol, no FLIR SDK needed. Optional manual FFC, see `code/cameras/boson/README.md`. |
| PointGrey / FLIR machine vision (Blackfly, Grasshopper, Chameleon, ...) | FLIR FlyCapture2, or Spinnaker SDK + PySpin | See *SDKs and drivers* below. 16 bit, auto exposure/gain/gamma off, real exposure (µs) and gain (dB). |
| HIKMICRO pocket thermal cameras (Mini2 family, e.g. Mini2Plus V2) | nothing | Reads the raw 16-bit sensor counts from the camera's UVC stream (256 x 392 YUYV). Layout from community work on related models, not yet checked on a Mini2Plus V2. |
| Seek Thermal CompactPRO | `pip install pyusb libusb` and the WinUSB driver (see *SDKs and drivers*) | USB protocol ported from libseek-thermal; flat field and dead pixel correction included. Untested on hardware. |
| DataRay WinCam (WinCamD, ...) | DataRay software; its ActiveX control must be 64-bit (ask DataRay) | Experimental. Only offered if the control is installed. |
| Any other camera Windows sees (webcams, UVC cameras, capture cards) | nothing | OpenCV. Color is converted to grayscale. Exposure/gain in OpenCV's units (DirectShow: log2 of seconds, -13 = 1/8192 s). |

The "% power" scale: each camera says which raw value is 0 % and which is 100 %. For the Boson
0 % is about the background and 100 % the maximum allowed power. *Camera exposure/gain* change
the camera itself (if it supports it). The color range (*Rel.* = automatic, *Abs.*, *Custom*)
only changes the display; measurements always use the real values.

### SDKs and drivers

Only some cameras need extra software from the manufacturer. None of it is in this
repository (the licences don't allow passing it on), so each user downloads it once.

**FLIR Boson:** nothing to install. Camaconda sends the camera commands (FFC, serial number)
itself over the Boson's COM port (`pyserial`); FLIR's Boson SDK is not needed.

**PointGrey / FLIR machine vision cameras** need one of FLIR's two SDKs (`BACKEND` in
`code/cameras/pointgrey/settings.py`; "auto" takes PySpin if installed, else FlyCapture2):

* **FlyCapture2** (older SDK, many PointGrey cameras such as Blackfly, Flea3, Grasshopper3,
  Chameleon3): install FlyCapture2 2.x with its driver. Nothing else: Camaconda calls its C
  library directly, so any Python version works. Tested with a Blackfly BFLY-U3-23S6M
  (1920 x 1200, 16 bit, ~35 fps).
* **Spinnaker + PySpin** (newer SDK, needed for newer cameras such as Blackfly S):
  1. Install Spinnaker from Teledyne
     (<https://www.teledynevisionsolutions.com/products/spinnaker-sdk/>, free account).
  2. From the same download page get the *Python* package for your Python version
     (`spinnaker_python-<version>-cp3XX-cp3XX-win_amd64.zip`), unzip it and install the
     wheel inside: `pip install spinnaker_python-<version>-cp3XX-cp3XX-win_amd64.whl`.
     It must match the Spinnaker version and your Python version (PySpin lags a few
     Python versions behind). Don't `pip install pyspin` (an unrelated package) or
     `pip install spinnaker-python` (PyPI only has an old build for Python 3.8).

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

1. Create a folder `code/cameras/my_camera/` with `settings.py`, `camera.py` and an
   `__init__.py` that imports the class:

   ```python
   # camera.py
   from cameras.base import Camera, Source, register_camera
   from cameras.my_camera import settings


   @register_camera
   class MyCamera(Camera):
       type_name = "My camera"
       device_name_hints = settings.DEVICE_NAME_HINTS  # claims matching video devices
       zero_level = settings.ZERO_LEVEL  # raw value shown as 0 %
       full_scale = settings.FULL_SCALE  # raw value shown as 100 %

       def __init__(self, index=0):
           self.index = index

       @classmethod
       def from_video_device(cls, index, name):  # a matching video device was picked
           return cls(index)

       @classmethod
       def list_sources(cls):  # optional: own dropdown entries ...
           return [Source("mycam:0", "My camera 0")]

       @classmethod
       def from_key(cls, key):  # ... and how to create the camera for them
           return cls(int(key.split(":")[1])) if key.startswith("mycam:") else None

       def open(self):  # raise ConnectionError if the camera is not there
           ...

       def read(self):  # 2-D numpy array, or None if no new frame yet
           ...

       def close(self):  # must be safe to call twice
           ...
   ```

2. Add the folder to the import list in `code/cameras/__init__.py`.
3. Optional: `pixel_size_um`, real exposure/gain (`exposure_unit`/`gain_unit` plus
   `set_exposure`/`set_gain`, and `minimum_exposure()` for a safe first exposure),
   `is_connected()`, `run_self_correction()` (set `supports_self_correction`),
   `description`.
4. Add a test in `code/tests/test_cameras.py` (a fake device is enough, see the Seek test).

## Using it

Hover over any setting for a tooltip. *Help → Keyboard Shortcuts* (F1) lists all shortcuts.

* **Window:** the sidebar holds the settings (Ctrl+H hides it). The plots are dock panels:
  drag a panel's title to rearrange, stack or undock it; *View* switches panels on and off
  and *View → Reset Panel Layout* restores the default. The layout is remembered. Hidden
  panels aren't redrawn. The status bar shows the camera, frame and fit rates, and ● REC /
  ● LOG while recording or logging.
* **Plots** (pyqtgraph): mouse wheel zooms (over an axis: only that axis), dragging moves,
  right click → *Y axis* sets exact limits, double click or the small "A" button in the
  corner goes back to automatic limits.
* **Background:** block the beam, click *Take Background* (Ctrl+B, averages *Average over*
  seconds), then tick *Subtract Background*. One background is stored per camera type in
  `code/local_data/backgrounds/` as 32-bit float TIFF (keeps the sub-count precision of the
  average).
* **ROI:** drag/resize the red rectangle; with *Use ROI* the fit, profile and metrics only use
  it. Arrow keys move the selected ROI or X marker.
* **Averaging:** *Avgs. (shown image)* smooths only the display; *Avgs. (fit and plots)* is
  the separate average used for the measurement.
* **Colors:** *Colors* picks the color map (Jet, Turbo, Inferno, Magma, Plasma, Viridis, Hot,
  Rainbow, Bone, Gray); the *Color Range* sets which values its ends mean.
* **Power bar:** the number and bar show the brightest pixel (the number also above 100 %);
  the white line is the median of all pixels, the cyan line the level 5 % of the pixels are
  below (background and noise), the red line the highest pixel seen so far (peak hold).
  Double-click the bar, use its right-click menu or press Ctrl+P to reset the peak line.
* **Fit and widths:** the Gaussian fit gives 1/e² diameters, ellipticity, angle and fit error.
  *ISO 11146 D4σ widths* adds the second-moment diameters (4 × standard deviation along the
  principal axes, background from the border, iterated in an aperture of 3 × the diameter).
  For a Gaussian beam D4σ equals the 1/e² diameter, so the two can be compared directly;
  D4σ also works for beams that are not Gaussian (it includes power in the wings, the fit
  doesn't).
* **Panels:** *Profile* (mean/max along x and y, dashed: the fitted Gaussian), *Metrics*
  (width and power over time, up to 999 s; 📌 pins values, *Max*/*Min* track extremes),
  *Stability* (records for N minutes, then mean, std, peak-to-peak, drift and pointing; saves
  CSV), *3D Height Map* (the ROI as a rotatable surface in the same colors) and *ROI View*.
* **Dead pixels:** *Detect in Background* finds hot/dead pixels; Ctrl+click the image marks or
  unmarks one. Marked pixels are replaced by the median of their neighbors (per camera type).
* **Snapshot** (Ctrl+S): TIFF (color preview for Explorer + raw data) or PNG. Fit results and
  settings are stored in the file. *Also Save Annotated Screenshot* saves a PNG of the window
  with the results written below. Relative paths go to `captures/`.
* **Recording** (Ctrl+R): raw TIFF (all bits) or color MP4, with a maximum length and "keep
  every n-th frame".
* **Data log** (Ctrl+L): tick the metrics, set *Every [s]* and *For [min]* (0 = until
  stopped); writes one CSV row per sample with date/time and elapsed seconds.
* **Power warning:** above `MAX_POWER_ALLOWED_PERCENT` a red banner shows; the terminal prints
  (with date and time) how long and how high the power was above the limit.
* Widget states are remembered between runs (`code/local_data/gui_state.ini`);
  *Advanced → Reset GUI on Next Start* forgets them. `code/local_data/` holds everything that
  belongs to this computer and is not in git.

## Code layout

```
code/
  main.py              start: splash screen, then the window
  config.py            settings (paths, colors, power limit, update rates)
  cameras/             one folder per camera type: camera.py + settings.py (see "Adding a
                       camera"); boson/control.py: Boson serial commands;
                       pointgrey/: PySpin and FlyCapture2 backends; simulated/ is the debug beam
  core/                state.py (GUI <-> worker data), acquisition.py (camera, fit and
                       metrics threads), saving.py (snapshots, backgrounds, recordings),
                       data_log.py (CSV log), utils.py
  analysis/            fitting.py (Gaussian fit), second_moments.py (ISO 11146 D4σ),
                       processing.py (power scale, color maps, overlays), stability.py
  gui/                 main_window.py, panels.py (stability, 3D height map), plots.py
                       (pyqtgraph), image_view.py, qt_helpers.py (reusable widgets),
                       splash.py (Qt), splash_tk.py (generic tkinter-only splash), icon.png
  tools/               preview_splash_qt.cmd / preview_splash_tk.cmd show the splash screens
  tests/
  local_data/          this computer's GUI state, backgrounds, dead pixels (not in git)
```

## Tests

```
cd code
python -m pytest
```

The tests use the simulated beam (known ground truth), so no camera is needed.

## License

MIT, see [LICENSE](LICENSE). FLIR's Spinnaker/PySpin and DataRay's
software are not included; they are the manufacturers' software under their licences and
installed by each user.
