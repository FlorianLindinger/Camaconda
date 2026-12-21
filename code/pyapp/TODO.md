# App TODO

update tempalte

does it save camera settings in the new state meory system. does it have enpought api stuff for that? is it a good system?


i guess i should save it under documents by default. do i have a sxstem to hav eshortcut to that 
i guess i never should have output in app folder and alwaxys under documents?

does it now work that it rembers setztings over updaet. inclduing camera?
does the new temaplte thing for that work here?

i guess add test that print is quite bc nothing shpould print? or use tempalte one i guess

think if that work in dev settings """# --- Saved settings and captures ---
  # Stable lowercase ID shared by all releases of this app. Empty disables the user-state API.
  user_state_id = ""
  # "installed" stores profiles and data under the current user. "portable" stores them in
  # app-data beside the app. Keep the same ID across versions and copies that share a profile.
  user_state_mode = "installed"
  # Named data directories inside the active app-data folder, e.g. {"captures": "captures"}.
  user_data_dirs = {}"""

why is it still in draft? release it if no problem

explain "
- The standalone Windows EXE runs without Setup. Cameras requiring extra Python packages still use the ZIP version.
"

enable smoke test for pritns on start. how does it differentitate from wanted prints ?


QEventDispatcherWin32Private::registerTimer: Failed to create a precise timer with interval 16 ms, downgrading to a coarse one... (20.12. 23:24:06)
QEventDispatcherWin32Private::registerTimer: Failed to create a precise timer with interval 20 ms, downgrading to a coarse one... (20.12. 23:24:07)
QEventDispatcherWin32Private::registerTimer: Failed to create a precise timer with interval 20 ms, downgrading to a coarse one... (20.12. 23:24:07)
QEventDispatcherWin32Private::registerTimer: Failed to create a precise timer with interval 20 ms, downgrading to a coarse one... (20.12. 23:24:07)
QEventDispatcherWin32Private::registerTimer: Failed to create a precise timer with interval 20 ms, downgrading to a coarse one... (20.12. 23:24:07)
QEventDispatcherWin32Private::registerTimer: Failed to create a precise timer with interval 20 ms, downgrading to a coarse one... (20.12. 23:24:07)
QEventDispatcherWin32Private::registerTimer: Failed to create a precise timer with interval 20 ms, downgrading to a coarse one... (20.12. 23:24:07)
QEventDispatcherWin32Private::registerTimer: Failed to create a precise timer with interval 20 ms, downgrading to a coarse one... (20.12. 23:24:07)
QEventDispatcherWin32Private::registerTimer: Failed to create a precise timer with interval 20 ms, downgrading to a coarse one... (20.12. 23:24:07)
QEventDispatcherWin32Private::registerTimer: Failed to create a precise timer with interval 20 ms, downgrading to a coarse one... (20.12. 23:24:07)
QEventDispatcherWin32Private::registerTimer: Failed to create a precise timer with interval 20 ms, downgrading to a coarse one... (20.12. 23:24:07)
QEventDispatcherWin32Private::registerTimer: Failed to create a precise timer with interval 20 ms, downgrading to a coarse one... (20.12. 23:24:07)
QEventDispatcherWin32Private::registerTimer: Failed to create a precise timer with interval 20 ms, downgrading to a coarse one... (20.12. 23:24:07)
QEventDispatcherWin32Private::registerTimer: Failed to create a precise timer with interval 20 ms, downgrading to a coarse one... (20.12. 23:24:07)
QEventDispatcherWin32Private::registerTimer: Failed to create a precise timer with interval 20 ms, downgrading to a coarse one... (20.12. 23:24:07)
QEventDispatcherWin32Private::registerTimer: Failed to create a precise timer with interval 20 ms, downgrading to a coarse one... (20.12. 23:24:07)
QEventDispatcherWin32Private::registerTimer: Failed to create a precise timer with interval 20 ms, downgrading to a coarse one... (20.12. 23:24:07)
QEventDispatcherWin32Private::registerTimer: Failed to create a precise timer with interval 20 ms, downgrading to a coarse one... (20.12. 23:24:07)



does save gui settings include camera ones?

cheklc if it prompts to updaett


is it meanmt to be that large actuaöly?

test the avaris thing

does it also compile to folder? i guess i dont need?

is there anything in camaconda that could be done via the template instead?

is the repo well strcutued as a good example for using the template and a GUI. with somewaht easy adaptation for different GUI project?

- [ ] **Florian ? AI** ? Supply the institute and ORCID for Camaconda's Zenodo DOI and approve
      publication. AI can prepare the remaining metadata in the tracked `CITATION.cff`.

improve readme

i wnat videos to be default cmap and not vids+still image

do full ai check again

SignPath
This is for Camaconda, because the template has no .exe to sign.
Publish an unsigned .exe first. SignPath requires a release "in the form that should be signed", and Camaconda 1.0.0 only has a ZIP.
Turn on two-factor login for GitHub, and later for SignPath.
Add a "Code signing policy" section to the README and release page. It needs their credit line, who reviews and approves, and a privacy statement. Uninstall instructions are also required; the README already has them.
Apply at signpath.org/apply. I couldn't read the form, so I don't know what it asks. They check reputation without giving a minimum, and Camaconda is two days old with 0 stars, so I'd wait until it has some users.
If accepted, install their GitHub App and add the API token as a GitHub secret. The build workflow then needs a signing step, which I can add.
Approve each release by hand in SignPath.

Update github title "Live beam profiler for FLIR Boson, PointGrey and other cameras" when more cams tested

## Release and sharing

- [ ] Run the exact Windows executable from the build artifact with a real camera. Verify that it
  opens the camera, shows a live image, and captures a frame. Attach the tested executable as an
  optional release asset and keep the ZIP as the recommended download.

- [ ] Verify interactive Windows Setup, desktop integration and the remaining native dialogs.
- [ ] Send to KL.
- [ ] Add an Among Us beam profile example to the README.

## Measurement integrity

- [ ] Keep each measurement linked to its source frame and capture time as it passes between threads. Include ROI, exposure, gain, calibration and processing settings so a later settings change cannot alter the recorded context.

## Manual validation

- [ ] Test Aravis with a physical GigE Vision or USB3 Vision camera. The Windows probe received
  60/60 simulated frames with the bundled runtime. No physical device was discovered here.
- [ ] Test adding a camera manually and review the camera implementations.
- [ ] Fill in the [device test record](../cameras/README.md#device-test-record) for each camera.
- [ ] Test disconnect and reconnect on Boson, WinCam and Point Grey. Check the warning, the first resumed frame and the interruption count on each device.
- [ ] Check how to switch between low and high gain.
- [ ] Verify dead-pixel correction on real images.
- [ ] Test camera performance on a slow PC and in battery-saving mode.
- [ ] Test video encoder failures on target PCs. Verify that existing files survive, the error is clear and recording works with an alternative format.
- [ ] Run an overnight recording and test sustained disk pressure.
- [ ] Reset the GUI and check every tab, setting and default in a typical session.
- [ ] Inspect an annotated snapshot and check the annotation numbers in Settings.

## Interface and defaults

- [ ] Compare Full Image and 100% manually. Check whether the zoom warning works well as a top banner.
- [ ] Check bar sizing at half a laptop screen. Choose default readouts and which Metrics buttons should stay visible first.
- [ ] Decide whether to default to numbering or date and time when a filename is taken.
- [ ] Decide whether Check for Updates belongs in the jump list when automatic checks are opt-in.
- [ ] Review right-click and double-click actions, especially in Metrics and Full Image.
- [ ] Check scrolling, zooming and tooltip placement on the desktop.
- [ ] Review sidebar order and grouping. Move frequently used settings into tab headers where practical.

## Automated tests and maintainability

- [ ] Extend tooltip coverage to controls created after selecting a camera or opening a dialog.
- [ ] Define measurement keys, labels, units, help text and required calculations together. Reuse the definitions in the sidebar, plots, readouts and CSV exports.
- [ ] Separate camera connection, frame processing, capture requests and analysis workers in `acquisition.py` as those areas change.
- [ ] Separate camera controls, capture management and window lifecycle in `main_window.py`. Group selectors, persistence and responsive layouts in `qt_widgets.py` by responsibility.
- [ ] Separate plot rendering from dashboard layout and statistics in `plots.py`. Move the M², Long-term and 3D panels in `panels.py` into their own modules.
- [ ] Test coordinate conversion independently of gestures in `image_view.py` and numerical processing independently of overlay drawing in `processing.py`.

## Optional improvements

- [ ] Add named camera settings profiles.
- [ ] Decide which fit parameters, such as offset, to remember per camera or interface.
- [ ] Reopen unfinished CSVs, summarize valid samples and flag incomplete rows.
- [ ] Select a timestamp in a measurement and open the matching recording frame in Offline.
- [ ] Add balanced, maximum FPS and low-power presets alongside Reduce analysis load.
- [ ] Extend contextual help.
- [ ] Revisit bugs and performance with 6.3.
