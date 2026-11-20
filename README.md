# Camaconda

Live beam profiler for Windows: shows a camera image with a color map, fits a rotated 2-D
Gaussian (1/e² diameters, ellipticity, angle, center), plots profiles and power over time,
warns about too much power, and saves snapshots and videos.

Works with a FLIR Boson thermal camera, PointGrey/FLIR machine vision cameras, any webcam or
USB camera that Windows sees, video files, and a built-in simulated beam for testing without
a camera.

## Start

Needs Python 3.10 or newer and these packages:

```
pip install PySide6 numpy scipy numba opencv-python matplotlib tifffile pyserial comtypes
# optional, Seek Thermal: pip install pyusb libusb
```

Then run `python code/main.py`.

Pick the camera in the dropdown at the top of the sidebar. **Test video** runs a simulated
beam, so everything can be tried without hardware. The image, the title and the power bar
are marked "SIMULATED" whenever a test source runs.

## Cameras

The dropdown lists every video device by name, the COM ports, Spinnaker cameras and the other
sources below. The camera type is detected from the device. Each type lives in its own folder
`code/cameras/<type>/` with `camera.py` and a `settings.py` for its fixed settings (pixel
values for 0/100 %, resolution, ...). Pixel size, exposure and gain are set in the GUI and
remembered per camera type, like the dead pixel list.

| Camera | Needs | Notes |
| --- | --- | --- |
| FLIR Boson | nothing for the image; FLIR's Boson SDK for camera commands | Pick the video device or the COM port, the other is found. The SDK (FFC, serial number) must be downloaded by you, see `code/cameras/boson/README.md`. |
| PointGrey / FLIR machine vision (Blackfly, Grasshopper, Chameleon, ...) | FLIR Spinnaker SDK + PySpin | See *PointGrey setup* below. 16 bit, auto exposure/gain/gamma off, real exposure (µs) and gain (dB). |
| HIKMICRO pocket thermal cameras (Mini2 family, e.g. Mini2Plus V2) | nothing | Reads the raw 16-bit sensor counts from the camera's UVC stream (256 x 392 YUYV). Layout from community work on related models, not yet checked on a Mini2Plus V2. |
| Seek Thermal CompactPRO | `pip install pyusb libusb` and the WinUSB driver (Zadig, device 289D:0011) | USB protocol ported from libseek-thermal; flat field and dead pixel correction included. Untested on hardware. |
| DataRay WinCam (WinCamD, ...) | DataRay software; its ActiveX control must be 64-bit (ask DataRay) | Experimental. Only offered if the control is installed. |
| Any other camera Windows sees (webcams, UVC cameras, capture cards) | nothing | OpenCV. Color is converted to grayscale. |
| Video file | nothing | Plays `VIDEO_FILE_PATH` (`code/cameras/video_file/settings.py`): multi-page TIFF (raw values), mp4/avi, or a Camaconda recording/snapshot. |
| Test video | nothing | Simulated beam with known ground truth; settings in `code/cameras/simulated/settings.py`. |

The "% power" scale: each camera says which raw value is 0 % and which is 100 %. For the Boson
0 % is about the background and 100 % the maximum allowed power. *Camera exposure/gain* change
the camera itself (if it supports it); *Digital exposure ×* only brightens the displayed image,
measurements keep the real values.

### PointGrey setup

1. Install the Spinnaker SDK from Teledyne FLIR (free download, needs an account).
2. From the same download, install the PySpin wheel that matches your Python version
   (`pip install spinnaker_python-<version>-cp3XX-....whl`). PySpin is only built for some
   Python versions (usually a few behind the newest), so you may need e.g. Python 3.10-3.12.
3. Without PySpin, a PointGrey camera with the DirectShow driver still works as a generic
   camera (8 bit, OpenCV exposure units).

Spinnaker and PySpin are FLIR's proprietary software under FLIR's licence: free to use, but
users install them themselves; they are not part of this repository. Camaconda only imports
PySpin when it is installed.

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
   `set_exposure`/`set_gain`), `is_connected()`, `run_self_correction()` (set
   `supports_self_correction`), `description`, `is_simulated = True` for test sources.
4. Add a test in `code/tests/test_cameras.py` (a fake device is enough, see the Seek test).

## Using it

Hover over any setting for a tooltip; right-click a plot for its Y limits.

* **Background:** block the beam, click *Take Background* (averages *Average over* seconds),
  then tick *Subtract Background*.
* **ROI:** drag/resize the red rectangle; with *Use ROI* the fit, profile and metrics only use
  it. Arrow keys move the selected ROI or X marker.
* **Averaging:** *Avgs. (shown image)* smooths only the display; *Avgs. (fit and plots)* is
  the separate average used for the measurement.
* **Power bar:** the number and bar show the brightest pixel (the number also above 100 %);
  the white line is the median of all pixels, the cyan line the level 5 % of the pixels are
  below (background and noise).
* **Plot panel tabs:** *Profile* (mean/max along x and y, dashed: the fitted Gaussian),
  *Metrics* (width and power over time; 📌 pins values, *Max*/*Min* track extremes),
  *Stability* (records for N minutes, then mean, std, peak-to-peak, drift and pointing; saves
  CSV), *M²* (see below). Only the visible tab is updated.
* **Reference / Fiber:** *Set Reference at Fit Center* drops a crosshair; the title shows the
  beam offset from it. With the fiber's mode field diameter, the title also estimates the
  coupling efficiency (Gaussian overlap; camera at the fiber plane, flat wavefronts).
* **Dead pixels:** *Detect in Background* finds hot/dead pixels; Ctrl+click the image marks or
  unmarks one. Marked pixels are replaced by the median of their neighbors (per camera type).
* **Snapshot:** TIFF (color preview for Explorer + raw data), PNG or NumPy. Fit results and
  settings are stored in the file. *Also Save Annotated Screenshot* saves a PNG of the window
  with the results written below. Relative paths go to `captures/`.
* **Recording:** raw TIFF (replayable with the *Video file* source) or color MP4, with a
  maximum length and "keep every n-th frame".
* **Power warning:** above `MAX_POWER_ALLOWED_PERCENT` a red banner shows; the terminal prints
  (with date and time) how long and how high the power was above the limit.
* Widget states are remembered between runs (`code/camaconda_gui_state.ini`);
  *Advanced → Reset GUI on Next Start* forgets them.

### M² measurement

The *M²* tab steps a stage along the beam, averages a few fits per position and fits the
caustic d(z)² = a + bz + cz² (ISO 11146) for the short and long beam axis: M², waist
diameter and position, Rayleigh length, divergence. It warns when the positions don't follow
ISO 11146 (≥ 10 points, about half within one Rayleigh length of the waist). Without a
motorized stage choose *Manual*, move by hand, type the position and click *Add Point*.
*Simulated stage* together with the *Test video* camera runs a full scan without hardware.

### Adding a stage

Create `code/stages/my_stage.py` with a `Stage` subclass (`name`, `connect`, `move_to`
returning immediately, `is_moving`, `position_mm`, `close`), decorate it with
`@register_stage` and import it in `code/stages/__init__.py`. Thorlabs (Kinesis), Newport
and Zaber stages all have Python interfaces that fit this.

## Code layout

```
code/
  main.py              start: splash screen, then the window
  config.py            settings (paths, colors, power limit, update rates)
  cameras/             one folder per camera type: camera.py + settings.py (see "Adding a
                       camera"); boson/flir_sdk/ is where you put FLIR's SDK
  stages/              translation stages for M² (see "Adding a stage")
  core/                state.py (GUI <-> worker data), acquisition.py (camera, fit and
                       metrics threads), saving.py (snapshots, background, recordings),
                       utils.py
  analysis/            fitting.py (Gaussian fit), processing.py (power scale, color map,
                       overlays, fiber coupling), stability.py, m2.py
  gui/                 main_window.py, panels.py (stability, M²), plots.py, image_view.py,
                       qt_helpers.py (reusable widgets), splash.py (Qt),
                       splash_tk.py (generic tkinter-only splash), icon.png
  tests/
```

## Tests

```
python -m pytest
```

The tests use the simulated beam (known ground truth), so no camera is needed.

## License

MIT, see [LICENSE](LICENSE). The FLIR Boson SDK and FLIR Spinnaker/PySpin are not included;
they are FLIR's software under FLIR's licences and installed by each user.
