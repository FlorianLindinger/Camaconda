# App changelog

## 1.4.0 - 2026-12-30

- Camaconda is smaller: it no longer needs the packages Numba, Matplotlib and SciPy. Fits are as fast as before.
- A first fit reports the angle of the beam axis closest to horizontal more often. Diameters stay the same,
  apart from a few hard cases that now fit better.
- The comparison report draws its plots with Qt and looks slightly different.
- The power bar takes less width. Its number has no decimal from 100 % on.
- The top bar shows the zoom buttons, now magnifiers, and **Center on peak** by default, except in **Full** mode.
- The screenshot button in the bar shows a window icon instead of **Screen**. The background button says
  **Take BG**, without the camera icon of the snapshot button.
- **Choose camera…** on the image opens the camera list while no camera is selected.
- **Advanced → Licenses…** also says where to get the source code of FFmpeg, which is part of OpenCV.
- The release ZIP is about 6 MB smaller: the README loads its pictures and videos from GitHub.
- The dashed and dotted lines in the plots, such as the fits in the profiles, have wider gaps.
- The image border lights up for a moment when a snapshot is saved.
- The zoom buttons and **Center on peak** glide to the new view in **Zoomed** mode. The new region is analyzed at once.
  Without animations in Windows, the image jumps there as before.
- Lists fade in. Before, their entries disappeared for a moment after sliding in, and the camera
  list could slide in a second time.
- The image grid has a line through the center in both directions, for every camera. The default is 9
  lines instead of 10.
- The **Camera** section of the sidebar starts folded: **Important** shows its most used settings. If you had it
  open, it stays open.
- **Metrics** starts beside the image, each with half of the width. A saved layout is kept.
- Messages like "No Camera Selected" are shown whole, without zooming. A new camera starts with the whole
  image. Known cameras keep their zoom, also after an interruption.
- A camera that starts zoomed in no longer asks what to do. It keeps its zoom, and the image says **Zoomed**.
  Choose **Zoom out** under **Display → Zoomed in at start** to always start with the whole image.
- The high power and disconnected warnings are drawn over the top of the panels. The panels no longer move,
  and clicks reach the controls below the warning.
- **The Gaussian fit measures small beams in large images correctly.** Before, it reported them too wide without
  a warning: 22 % for a beam of 20 pixels in a 1920 × 1200 image. Tilted beams in long, thin regions are correct too.
- **A recording that ends with an error keeps its raw frames**, as `…_incomplete.tif`. If only the MP4 fails, the raw
  TIFF stays complete. A recording ends by itself while there is still disk space to save it.
- **If Camaconda crashes during a recording, the next start saves its raw frames** the same way and shows a link.
- The fit is faster while a small beam stays in place. The hover text of the fit error shows how many pixels the beam
  covers in the fitted image.
- Extra Python packages for cameras are installed in fixed versions, so a new release of theirs cannot break Camaconda.
- Changed files of the bundled Aravis runtime are replaced, also if their size is the same.
- If the separate process for the fit ends, Camaconda starts it again. Before, fits stayed slow until a restart.
- The comparison report describes the D4σ method correctly. The numbers were right.
- **M²** opens its files after Excel has saved them, also with semicolons and decimal commas.
- Fixed a possible, very rare freeze of the window while a measurement runs.
- A change of the PC clock no longer causes a reconnect or delays the self-correction of thermal cameras.
- **Alignment**, **Diff**, **Long-term** and **M²** say what to do first while they are empty, most with a button for it.
- Update the bundled PyApp-Template launcher to 2.6.0. Run Setup once after updating.

## 1.3.0 - 2026-12-29

- **Camaconda opens about 0.4 s faster.**
- The single `.exe` can install the Python packages that some cameras need, and shows Windows
  notifications like the normal Camaconda.
- IDS cameras: a failed connection no longer leaves the manufacturer's library open.
- The record and folder icons stay visible after a change between light and dark.
- Thin lines show where tabs that are beside or above each other meet. Drag them to resize the tabs.
- **Important** and **Recently used** can also show the camera choice, the folders for saved files and
  where bar items are placed.
- Task Manager shows `Camaconda.exe` instead of `python.exe` on its **Details** tab.
- Update the bundled PyApp-Template launcher to 2.5.0. Run Setup once after updating.

## 1.2.0 - 2026-12-25

- Captures, logs and crash logs go to `Documents\Camaconda`, like those of the single `.exe`.
  Existing files stay in the Camaconda folder.
- Settings, window layout and camera calibrations are saved in `Documents\Camaconda` too, so they
  are kept when you update, move or replace Camaconda. Those of 1.1.1 and older are not taken over.
  To keep them, copy the `cameras` folder from `code\src\local_data` to `Documents\Camaconda`.
- D4σ, D80 and M² are no longer far too large with camera noise. A small beam in a large region could
  measure several times too wide. Expect smaller values than in earlier versions. Beams that are
  too weak to measure give no value.
- **Peak/noise** is a new readout beside D4σ. When noise hides the size of a visible beam, **Quality
  problems** suggests a smaller region or frame averaging. It no longer asks to enlarge the region
  around a weak beam.
- More settings are saved for each camera: average frames, two-photon correction, **Auto-lower
  exposure** with its two levels, and the fit limits for width in px, amplitude, offset and peak. The
  first camera you connect keeps your present values. Others start with the defaults.
- A small camera symbol and the hover text mark every setting that is saved for each camera.
- The first start says where Camaconda saves your data.
- Exposure, gain, signal scale and orientation saved with an image are those of its own frame, also
  if you change them while it arrives.
- A snapshot that fails, for example because the disk is full, no longer leaves a broken file or
  destroys the file it should replace.
- Long-term runs keep only the quantities you record in memory. The start of a large run says how
  much memory it can need.
- **Camera diagnostics** and the terminal say why an SDK could not look for its cameras, for example
  because of a missing DLL. The camera list only stayed empty before.
- A FLIR Boson keeps its calibrations and reconnects when it does not answer on its COM port, if it
  answered there before and its USB connection reports a serial number.
- Aravis works with Point Grey USB cameras, so they can run without FlyCapture2, Spinnaker or an
  account. Before, Camaconda refused to open them. It also turns gamma
  off, knows the pixel size of common models and skips frames with the old exposure or gain.
- **Install USB driver** in the camera list gives a USB3 Vision camera (such as Point Grey) or Seek
  Thermal camera without a driver the WinUSB driver of Windows. It needs no download, only an
  administrator's confirmation. **Advanced → Camera list → Undo USB Driver Install…** removes it.
  Tested with a Point Grey Blackfly only.
- **Use without the manufacturer's software** in the camera list replaces the manufacturer's driver of
  such a camera, so it works without that software. The entry appears if the software is missing.
  **Advanced → Camera list → Switch Camera to WinUSB…** does the same at any time. The same undo
  button brings the driver back.
- Seek Thermal cameras get one entry that installs the driver and the Python packages.
- The camera list always shows USB cameras found through Aravis, and looks for GigE cameras in the
  background if a wired network is connected. **Show Aravis cameras** is gone.
- The settings glide when you scroll with the mouse wheel, and the plots update less often meanwhile.
- The reference image of the **Diff** tab is `cameras\diff-reference.tiff` in `Documents\Camaconda`.
  **Licenses** opens a temporary file.
- A damaged copy of the Aravis camera driver is repaired at the next start.
- In your own Python 3.10 environment, a damaged background file no longer stops the live image.
- PNG snapshots work in folders and with labels that contain characters such as `ü` or `µ`.
- Two running copies of Camaconda no longer overwrite each other's saved settings.
- The start no longer prints "Failed to create a precise timer".
- After closing a maximized window, the dividers between the image, Metrics and the other panels
  come back exactly where they were.
- Recording raw TIFF and color MP4 together is faster: about 65 instead of 43 frames per second with
  1920 × 1200 pixels, so fewer frames are dropped.
- Snapshot TIFFs are compressed without loss. They are often many times smaller.
- After a camera reconnects, the first frames taken before your exposure and gain are restored no
  longer count in Metrics, the peak line and recordings. FLIR/Point Grey cameras also skip the
  3 frames after each exposure or gain change, also while you drag the slider.
- The max and min lines in Metrics take every sample. They missed samples between two redraws, so a
  sample could lie above the max line.
- Moving and zooming the image is smoother. The other panels update once per second meanwhile.
- The power bar and saved color images mark the levels of the beam contours (1/2 and 1/e²) in the
  colors of the contours. The median mark is now pink instead of white.
- The 3D view shows the beam contours. The lines of the Gaussian fit through its center are magenta.
- The Peak power plot shades 95 to 100 %, where the signal is close to clipping.
- Screenshots show the exposure below the image.
- The label field in the bar grows when there is free space.
- **Check for updates** in the taskbar menu can install a newer Camaconda release. **Change version**
  lists all releases, also older ones. Settings, camera calibrations and captures stay.
- The single `.exe` can download a newer release and replace itself after asking.
- **Advanced → Performance** has presets for the update rates of the image, contours, fit, beam sizes
  and plots: **Balanced**, **Maximum FPS** and **Low power**. **Low power on battery** switches to
  that preset on battery and back when plugged in. Rates that you change meanwhile stay. **Reduce
  analysis load** moved there from **Metrics**, and **Max screen FPS** is new. A **⚡** button for
  the bars switches to the next preset. It is off by default (**Top & bottom bars → Buttons**).
- Camaconda needs less CPU time, with 1920 × 1200 pixels at 40 FPS about a third less. Images are no
  longer drawn twice and OpenCV uses at most 4 threads.
- A **⌖** button centers the ROI or the zoomed view on the brightest pixel of the image. It is off
  by default. Turn it on under **Top & bottom bars → Buttons**.
- Webcams and all SDK cameras (Basler, Allied Vision, IDS, Thorlabs, GenTL and pylablib cameras) also
  skip the 3 frames after an exposure or gain change. A frame with the old exposure could bring the
  old peak line and maximum back.
- **Advanced → Debug → Test Camera…** checks the connection, frames, exposure and gain of a camera and
  gives a report to copy into a bug report. Guided steps also check darkness, saturation and
  unplugging. The command is `python -m cameras.check`.
- **Advanced → Performance → Performance Test…** shows what limits the frame rate on your computer and
  suggests a preset. The command is `python -m src.performance_test`.
- If the window does not respond for 2 seconds, the log lists what each part of the program was
  doing.
- The window opens without waiting for the search for cameras. A slow camera SDK no longer delays it.
- **Metrics → Fast D4σ (2 × 2 binning)** measures the live D4σ about 6 times faster. Widths change by up
  to about 0.5 %, so it is off by default.
- Camaconda needs less time for each camera image. With 1920 × 1200 pixels, it can keep up with
  cameras about a third faster at 8 bit and two thirds faster at 16 bit. The frame rate of your
  camera stays the same, and so do colors and measured values.
- After you connect a camera, Metrics and the fit wait until the analyzed region is that of its own
  image. The first values came from a dark corner of the image before, for as long as the image tab
  was hidden.
- A message warns when a recording lost frames: from slow saving, on the way from the camera, or because
  Camaconda was slower than the camera.
- The new readout **Missed camera frames** estimates how many frames did not arrive since you connected
  the camera. It is off by default. Turn it on under **Top & bottom bars**.
- The average line in **Metrics** starts with a window of 1 s instead of 0.5 s: 0.5 s before and
  after each time. A window that you saved stays.
- The plots in **Metrics** are drawn about three times faster when they show a long, noisy history. The
  window reacts faster while a camera runs.
- **For developers**, `code/cameras` has files to double-click: `Test a camera.cmd`,
  `Test performance.cmd` and `Test camera code without cameras.cmd`. The template folder has
  `Test this camera.cmd`, which tests a new camera type before it is registered.
- **Metrics** starts with three plots instead of six, so the window reacts faster: peak power in the
  upper half, ROI sum and average fit width below. Your own choice of plots stays. Turn the others on
  under **Metrics → Plots**.
- When a video encoder fails, the message names recording formats that do not need it.
- Update the bundled PyApp-Template launcher to 2.2.0. Run Setup once after updating.

## 1.1.1 - 2026-12-20

- Camera controls explain when pixel size, exposure, gain and the frame-rate limit can be edited.
- The README explains where camera setup appears and lists the files and metadata for each snapshot and recording format.

## 1.1.0 - 2026-12-20

- Windows **Camera diagnostics** checks Point Grey USB drivers and FlyCapture2 detection
  even when no camera opens. The README includes setup and troubleshooting steps.

- The exposure control in either bar highlights when the signal peak is below 5% or above 95%
  and the camera's exposure range allows a correction in the needed direction.

- Update the bundled PyApp-Template launcher to 1.2.0.
- GitHub builds the Windows executable with Nuitka and a console by default.
- Windows builds include Aravis for GigE Vision and USB3 Vision cameras. Enable
  **Show Aravis cameras** under **Advanced → Camera list** to find them.
- **Camera → Max framerate** limits live frames used for display, measurements and recording.
  The limit is saved per camera. Enter 0 for unlimited.
- Camaconda recognizes the pixel pitch of the Grasshopper3 GS3-U3-41C6M (5.5 µm)
  and Flea3 FL3-U3-32S2M (2.5 µm) and FL3-U3-13E4M (5.3 µm).
- The first color map is called **Default**. Its colors are unchanged.
- Camaconda can be built as a single `.exe` that starts without Setup. Captures go to
  `Documents\Camaconda`, settings to `%LOCALAPPDATA%\Camaconda`. Cameras that need an extra Python
  package still need the normal version.
- **Advanced → Open Data Folder** opens the settings and camera calibrations. The README says what
  to delete when you uninstall the `.exe`.
- **Advanced → Licenses…** shows the license texts of Camaconda, Qt, Python and all packages.
- Camera setup explains which driver to install, with links, for Point Grey (FlyCapture2), Seek
  Thermal, DataRay, PCO, Andor, Thorlabs DCx, IDS uEye and other GenICam cameras.
- The window no longer freezes when the message list is full. An error that repeats with every
  fit is shown once.

## 1.0.0 - 2026-12-19

First public release. The entries below, sorted by date, list what changed during development.

- PyApp-Template launcher 1.1.0: clearer Setup messages, colored symbols in the taskbar menu, a
  sharper icon on the start screen, and shortcut icons that share one style.
- A log file is deleted after a successful run that printed nothing. Logs of runs that failed or
  were stopped are always kept.
- The camera on the Captures icon is centered in the folder.
- Problem reports and feature requests open their own form on GitHub, with the report filled in.

## 2026-12-18

- Check Conditions shows the pixel size alongside the camera or file reference
  and flags missing background settings. A background taken at 100 ms is
  rejected at 100 µs even though both controls display the number 100.
- Long-term records whether each sample used background subtraction. Live
  counters retain clipped frames, rejected backgrounds and interruptions
  between saved samples.
- Metrics and Long-term draw dense histories with a one-pixel line to keep the
  window responsive. Zooming in restores the normal line width.
- The leak check recognizes four reviewed test and library matches from the
  original launcher import. Future changes to those files are still scanned.

- Offline and Diff read raw-only TIFF snapshots with or without a background. Earlier
  versions could mistake the background-subtracted image for the raw counts. Re-exporting
  a snapshot keeps the original camera, exposure, gain and averaging details.
- M² edits update the CSV you opened and its matching fit and plot. Save As lets you work
  on a copy. Removing the last point also clears it from the saved measurement.
- M² measurements started in the same second get separate folders so each keeps its
  own points, images and fit results.
- M² restores the selected fit axes when reopening a measurement. Imported points without
  a pixel size stay in pixels until you confirm the scale with Apply pixel size.
- Generic cameras report rejected exposure and gain settings. Snapshot metadata identifies
  which settings the camera confirmed. Auto-lower exposure keeps Lower to below Lower above.
- Raw recordings use BigTIFF so they can grow beyond 4 GiB. The recording status estimates
  free space and remaining time. A failed replacement keeps the previous recording.
- With automatic numbering or timestamps, if a recording name becomes unavailable
  during capture, Camaconda saves the recording and its companion files under the
  next available number. The completion link opens the saved recording.
- Ask for a name each time lists existing files in one replacement prompt. If a
  recording or long-term file appears or changes after confirmation, Camaconda
  keeps it and saves the new set under a numbered name. This includes timing and
  statistics files.
- A .frames.csv file beside each recording lists frame numbers, capture times and dropped
  frame counts. MP4 recording handles fractional frame rates more reliably. Color videos
  pad odd image dimensions with a black edge to keep the last row or column.
- Long-term records source frame numbers and measurement ages for fits, D4σ and D80.
  Fit and D4σ angle statistics account for the 180° wraparound. Radial pointing counts
  only samples with both coordinates.
- Retrying an interrupted Long-term backup avoids duplicate rows. Replacing a run with
  a single sample clears the old statistics. Ending a run leaves an independently
  started recording running.
- Metrics shows the measured D4σ and D80 rates. Reduce analysis load lowers their rate
  limits and the plot redraw rate. Long-term skips hidden plots and runs the Gaussian
  fit only when a recorded quantity or another part of the app needs it.
- D4σ and D80 use less memory on large images. Camera, Metrics and fit averaging share
  a 256 MiB budget. If a change of resolution puts them over budget, all three reset
  to one frame and the app reports the reset.
- File numbering handles dots in labels. The name preview accounts for existing files
  and the selected naming rule.
- Added and clarified tooltips for measurement settings, image annotations, recording
  and comparison controls. Narrow toolbars collapse button groups one at a time and
  keep the tooltips in their menus.
- Reset GUI on Next Start also clears preferences changed after the reset. The dead
  pixel preview reports zero change for identical images.
- Fixed an intermittent failure in the Check Conditions GUI test when the dialog
  rebuilt its buttons between clicks.

## 2026-12-17

- Long-term combines the former Run and Log. One run records every quantity by default,
  now including full image peak power, fit angle and error, D4σ minor and major width and
  camera FPS. The sidebar chooses separately what is recorded and what the tab plots. Samples
  are kept every 0.1 s, and files are called long_term by default. The log's columns for frame
  number, measurement state and measurement times no longer exist, nor does its Ctrl+L shortcut.
- A Label field beside the snapshot button adds a label to the names and metadata of saved
  files. Enter saves a snapshot, recent labels are offered, and the label is kept after a
  restart. It replaces default names such as snapshot and is added to other names.
- File names can contain {date}, {time}, {label}, {camera}, {exposure} and {num}. The next name
  is shown below the field.
- Capture → Session saves all files of an experiment in one folder with camera, calibration,
  settings and notes.
- Capture → Check Conditions, or a click on the quality warning, lists what could spoil a
  measurement.
- The Alignment tab shows the distance and direction from the beam to a target position,
  also full screen.
- Metrics has maximum rates for D4σ (10 Hz) and D80 (5 Hz). Long-term statistics are updated
  with the new samples only. Unchanged images from files are not measured and fitted again.
- DataRay WinCam accepts identical consecutive images if the camera reports a new frame.
- Point Grey cameras report the exposure and gain in use, which saved files now contain.
- Long-term runs write their samples to a file ending in _unfinished.csv every 5 s. It is
  deleted once the run is saved and stays after a crash or if saving fails.
- The fit, D4σ and D80 stored with or written on a saved image are measured on that image,
  instead of taken from the live view.
- The horizontal position shown for the X and circle markers was 0.5 px larger than measured
  beam positions at the same place.
- CSV snapshots include the two-photon correction, like the analysis.
- M² fits give the same results and uncertainties wherever z is zero. Far from zero, such as
  at 5000 mm, they could fail or report a wrong uncertainty.
- Exposure and visual gain are to the right of the saving buttons in the top bar, and the gain
  slider there is 50 % longer. The gain field has no ×; its hover text says what it does.
  Its slider covers 1 to 5 instead of 10, and the field takes any positive value.
- Fixed: Metrics lost its plot layout, such as the taller top row, and showed plots of equal
  height if another tab was in front when the app started.
- The message about a missing camera serial number is an [Info] instead of a warning.
- The screenshot button saves only the screenshot, no snapshot. Its message links to the file
  and folder.
- The 3D tab shows the Gaussian fit by default, and its redraw rate, Max FPS and Detail above
  the view. In a narrow tab these two are only in Options. It draws up to 500 × 500
  points by default, in about the time that 200 × 200 took before, and reaches the set Max FPS.
- In a narrow tab, controls that don't fit move into a **More** menu at the end of the row, the
  least used first.
- Opening a sidebar section at the lower edge scrolls down a little to show its settings.
- Messages in the terminal end with the date and the time with seconds: (17.12. 14:46:12).
- The button for reporting a problem is a flag, and the BG button has a camera symbol.
- The camera list shows a connected Point Grey camera once, with its serial number, and no
  longer also the driver's video device. A single FLIR Boson has only its video entry, not
  also one for its COM port, and GenICam leaves out cameras that another type lists with the
  same serial number. Cameras that a program provides are marked as virtual.
- Basler, Allied Vision, IDS, GenICam, uEye, Hamamatsu and Andor cameras are asked for their
  pixel size. A size set in the app still wins. Not tested on these cameras.
- An error while looking for one type of camera no longer empties the whole camera list: it is
  logged, and the other cameras are still listed.
- The template for new cameras works when it is registered as its README says, and marks a new
  camera as untested.
- The app starts faster: the 3D view and matplotlib are loaded when they are first needed, and
  the plots of Metrics, Long-term and the profiles when their tab is first shown.
- The fit values in the bars form one group, such as
  Fit: Err: 5 % · Diam: 550 · H-pos: 612 · V-pos: 488 [px]. Diam was called Avg before.
  Without a fit they show -- instead of disappearing.
  The ROI values look the same: ROI: max: 60 · mean: 12 [%] · sum: 3690 k%.
  Each of the two groups stands in its own box.
- The quality note in the bars changes at most every 2 s and gives the fit error in whole
  percent.
- The 50 % outlines leave out islands below 4 pixels and the 13.5 % outlines those below
  12 pixels, instead of all below 1 % of the largest. At most 50 are drawn per level, as before.
- The fit error compares the shape of the beam with the Gaussian: noise and background hardly
  count, and two beams fitted as one give 40 % or more instead of a few percent. Values are not
  comparable with earlier ones. The colors still start at 5, 10 and 15 %.
- The Gaussian fit follows a narrow peak instead of the broad background around it. From
  a fit error of 5 % on, the surroundings of the highest peak are also fitted alone, and the
  better of the two results is kept. Better fits are unchanged.
- The Windows notification at 100 % power is off by default. Advanced → Warnings switches it on.
- The fit's limits for amplitude, offset and peak are in % of the camera range by default;
  Limit units switches to counts. Limits set before are not taken over.
- The text below a screenshot has the positions of the shown X and circle markers and the
  circle's diameter.
- The y axis of the profile plots keeps still for small changes, like in Metrics.
- An exposure change restarts the red maximum line of the power bar and the max lines in
  Metrics. With background subtraction, the max lines of peak power, mean power and ROI sum are
  scaled with the exposure time instead and marked ≈ MAX until a measured value is higher. A new
  ROI size restarts the max line of mean power, and that of ROI sum only without background
  subtraction. This can be changed under Color map and under Metrics. Vertical dashed lines in
  the Metrics plots mark the changes: orange for the exposure, gray for the ROI size.
- Annotated color images show the overlays of the live image: fit, contours, D4σ, D80,
  crosshairs and saturated pixels, measured on the saved image. Capture → Snapshot →
  Annotations can leave them out. The raw data is unchanged.
- The ROI View draws the Gaussian fit over the contours, like the full image.
- The circle marker shows its center while it is dragged, and its diameter while it is resized.
- The Metrics plots have an average line by default: the mean over 0.5 s around each time,
  without delay. It does not mix the values before and after an exposure change. Metrics →
  Average line switches it off or sets the window.
- The Important section starts with the camera and its pixel size and has Show fit ellipse.
  Rotation, mirroring and the peak crosshair are no longer in it by default. A list chosen
  before is kept.
- The bit depth is remembered per camera. Each camera starts in 8 bit until another depth is
  chosen for it; the former choice for all cameras no longer applies.
- Rotation, mirroring and color range are remembered per camera. A camera without its own
  starts with 0°, not mirrored and 100 %; the first one connected takes over the settings
  used so far.
- Colors show 0–100 % power by default instead of the range of the current image. A choice
  made before is kept.
- A zoomed image says "Zoomed" in its top right corner, in the inverted color of the image.
- Numbers in the top and bottom bars, beside the power bar, and in the Long-term, M², Diff and
  Metrics tabs can be selected and copied. They stand still for up to 10 s while selected.
  Right-click copies the Alignment values.
- Fit FPS is off by default in the bars. Camera FPS stays in the bottom bar.
- Changing digits no longer move the neighboring readouts in the bars. Camera FPS is to the
  right of Fit FPS, and the quality note is right of the fit values and gets shorter if
  there is no room.
- The folder of saved files is chosen with a small **…** button beside the file name.
- README.md is for users and for adding cameras. Code layout, tests and checks moved to
  code/README.md.
- pyproject.toml only holds the Ruff, pytest and Pyrefly settings. Version and packages are
  defined once, in code/pyapp/developer_settings.py.
- src/gui/qt_helpers.py is called qt_widgets.py.

## 2026-12-16

- PyApp runs smoke tests on development pushes and skips documentation-only updates.
  Main, tags and GitHub Actions retain the full automatic suite.
- Settings search waits for a pause in typing and updates only changed rows. Narrow
  status bars avoid repeatedly showing and hiding controls that do not fit.
- Advanced → Debug groups the simulated beam, warning test, camera diagnostics and
  camera types folder. Quality warnings appear at the bottom right by default.
- Shortened image and plot menus. Shared fit, background and color controls remain
  in the sidebar.
- Changing the analyzed region clears old Gaussian fits. Changes to dead-pixel correction
  reset rolling averages and cancel incompatible captures. Changing camera or pixel size
  stops and saves the current long-term run.
- Recordings keep fractional frame rates after skipping frames. Pausing acquisition while
  minimized no longer lowers the measured frame rate on resume.
- Raw recording skips unused color work. Paired TIFF and MP4 files share one queue and
  report completion after both close. Recording averages have a 256 MiB memory budget.
- Snapshot naming protects accompanying JSON files, and long-term runs protect existing
  statistics files. Save dialogs ask before replacing an additional file.
- Invalid camera frames are rejected before analysis, including unexpected Boson, Point Grey
  and HIKMICRO video formats.
- Zoom, ROI, X and circle positions and the Metrics max, min and pin lines with their levels
  are remembered per camera.
- While their maximum is blank, fitted widths are limited to the longer side of the camera
  image and the amplitude (peak − offset) to 100 % of the camera range. This also fixes a fit
  that ran away to a width with over 100 digits and stayed there.
- Capture → Snapshot → Annotations chooses what is written on saved color images: color bar,
  statistics, time, sizes, camera settings, each group of fit results and beam sizes.
- Webcams (DirectShow) show their exposure in ms instead of OpenCV units. The slider keeps
  its range and positions, 0.122 to 1000 ms in factors of 2; saved values are converted.
  Auto-lower exposure works with them too.
- The bar's gain slider is shorter.
- The bar's exposure field shows its whole value and keeps its width while the slider moves.
- Display → Max contour rate: contours are measured at most 15 times per second by default
  (empty: no limit). Frames in between show the last ones.
- 8-bit images without averaging or background are colored about 7 times faster, with the
  same colors.
- Peak blur only affects the peak position and crosshair; the Metrics maximum is always the
  brightest pixel. The setting is below Display → Crosshair at peak.
- Color map → Power bar histogram (off by default) shows how many pixels have each level,
  left of the power bar.
- Overlay lines are half a camera pixel wide while the visible part of the image is smaller
  than 100 px (shorter side), also when zoomed in. Display →
  ½ px lines below, 2 px lines from and 2 px outlines from set where the width changes.
- Faster with large images: the brightest pixel with a wide blur, D4σ and D80, logarithmic
  colors, colors with averaging, background, two-photon correction or over 8 bit, and Metrics.
- Beam contours take less time: half on large images (from 1 megapixel, outlined at half
  resolution) and far less on noisy ones, where specks of noise are dropped first.
- An image shown whole shrinks with its panel when a divider is moved, instead of being cut off.
- A finished long-term run is saved in the background; the window stays usable meanwhile.
- The bars call the visual gain "Gain".
- Fit center and width start in the bottom bar, averaging, background, exposure and visual
  gain in the top bar; a saved choice stays.
- Dragging the sidebar's edge below half its minimum width hides it. Its width is kept while
  it is hidden, also for the next start.
- Advanced → Interface → Prevent screen dimming and sleep (off by default) keeps the screen
  and computer on while Camaconda is open. Advanced → Camera list opens the camera types folder.
- Updated the default colormap with a 256-color RGB lookup table and matching intensity bins.
- Cameras start in 8 bit. Camera → Bit depth offers the others where the camera has several
  (Point Grey, Basler, Allied Vision, IDS, GenICam, Thorlabs DCx / IDS uEye), each with its
  own background, dead pixels and limits.
- Removed the camera preset button. Point Grey cameras start at their shortest exposure
  like the others. The color map stays.
- Saved color images (PNG and the TIFF's preview page) get a color bar with min, max, mean,
  median and percentiles at the right and time, camera, pixel size, settings, all fit results
  (widths, ellipticity, angle, center, amplitude, offset, error) and beam sizes below. Capture → Snapshot → Annotate Color Image turns it off.
- Fixed: entries of the opened camera list disappeared after a moment while the selected
  camera was not found.
- Fixed: after about an hour or more without its camera the app reported "int too large to
  convert to float" at every retry and never connected again.
- 3D: up to 200 × 200 points instead of 70 × 70 ("Detail" in its options, up to 500).
- A tab dropped beside another panel takes half of that panel's space.
- The minus button of a split panel puts it behind the tab that is shown.
- The bar leaves out Quality problems while there are none. An unset pixel size is no longer
  one.
- Settings search leaves out Recently used. Important starts with exposure and gain.
- The power bar shows the value of an arrow while it is dragged.
- Visual gain starts at 1×. The bar's exposure field has no "ms"; its hover text says it.
- No hover text over plots and the 3D view; it is on the plot titles, tabs and Options.
- Contour and fit outlines are thinner on large images.
- Beam contours show at most the 50 largest outlines per level, so noise doesn't fill the image.
- Camera exposure controls show milliseconds when the driver reports an exposure time.
- Camera exposure and gain controls use up to three significant digits.
- Fixed a settings search crash when Recently used or Important replaces a hidden row.
- FlyCapture rejects unsupported formats and image buffers that cannot hold all pixel rows.
- Metrics defaults to a 60-second history and two columns, with Peak power and Avg width
  taking the taller top row. Max tracking starts off in a fresh layout.

## 2026-12-15

- Metrics: Max, Min and Pin (with its levels) are remembered for the next start, their labels
  are on the left, plots end a little before the right edge. Arrange always gives the same
  layout with related plots together, also used for a new layout. Titles say "(sub BG)" while
  the background is subtracted; their hover text explains the value and its processing.
- Fixed: Metrics showed the peak pixel plots although they were off in the sidebar.
- Recently used lists a setting only when its value changed. Important also has rotation,
  mirror, X, circle and peak crosshair; both sections can be moved (Sidebar section order).
- Exposure and gain have − and + buttons; their bar fields are narrower. The bar's "Gain" is
  named "Visual gain" (1.3 by default; a saved setting is kept), as it isn't the camera gain.
- Fixed: "Select Path" only accepted existing files. "Select Folder…" keeps the file name and
  the folder is shown below the field. New button for the captures folder, also on the bar.
- Fixed: moving or hiding several tabs in a row went to a neighboring tab instead of the one
  used before. The image tab says "Zoomed Image" only while zoomed in, and a divider takes
  the same from both sides of a zoomed image.
- A camera that starts zoomed in offers to zoom out (remembered per camera).
- Bars: warnings and problems are orange, errors red; no "Quality problems: Disconnected".
- The yellow power bar arrow starts at 50 %. `POWER_MESSAGES_ENABLED` in a camera's
  `settings.py` sets the default for its high power messages. More splash screen lines.
- Less computing per frame for the beam contours and, while zoomed in, for the power bar's
  statistics.
- The power bar shows the highest value as a number under "MAX".
- The levels of the beam contours (50 % and 13.5 %) refer to the peak of the whole image, so
  zooming doesn't change them. "Contours relative to ROI peak" uses the analyzed region's
  peak, as before.
- Right-click a Metrics plot to switch or reset its own pin, max and min lines. The buttons
  above the plots switch a line off everywhere if any plot has it. Titles also say "(ROI)"
  while only a part of the image is measured, and are cut off at the right when too long.
- Fixed: with cameras larger than 640 × 512, X and circle lost their position at a restart.
- Drag the circle's edge to resize it around its center; the size is remembered. X and circle
  first appear in the middle of the shown part of the image.
- Fixed: the window froze for seconds at a time (Windows could even close it as "not
  responding") after the metrics had been recorded for a while: each sample copied the whole
  history. Adding a sample now takes the same time however long the history is.
- Metrics and Long-term plots draw only what the screen can show (extremes, gaps and the
  newest value stay; zooming in draws every sample again), so long histories and runs stay
  fast. A long-term run updates its plots and statistics less often once that takes long;
  saved samples and statistics still use every sample. The Metrics plots no longer paint
  twice per update.
- Beam outlines, fit, size circles and crosshairs get thinner when you zoom into the image.
- Metrics show the last 30 s by default (was 60 s); a saved setting is kept.
- The fit worker process ends with the app, also when the app crashes or Windows closes it.

## 2026-12-14

- Sidebar: Display, Fit and Long-term (Run and Log, formerly Stability and Data log) are
  sections of their own; Advanced starts with Report a Problem, then Camera power scale,
  Dead pixels and Camera diagnostics as their own groups; Self-correction moved to Camera.
  Nested groups have a line along their left edge; groups of up to three settings stay open.
- The mouse wheel never changes a setting (also in the Important copies, bars and tabs) and
  no line plot zooms with it.
- Snapshots average over seconds (default 1 s) and offer TIFF + PNG, raw-only TIFF, NumPy
  and CSV. Screenshot, recording, log and long-term run each have their own path and "If
  the name is taken". Recording: format choice replaces "Also save a color MP4" (also color
  AVI), averaging window (default 0 s), empty maximum length = until stopped (default).
- Long-term run: duration may be empty (until stopped), sample interval, optional video,
  date-and-time column, saved in captures/long-term; log every 0.1 s by default.
- Recordings, runs and logs stopped by hand no longer raise a Windows notification. Through
  the launcher the taskbar button shows their progress; notifications and the taskbar
  flash use PyApp.
- High power: warning level and "Disable high power messages for this camera" are
  remembered per camera; the window turns red whenever the high power banner shows.
- Camera diagnostics: selectable text updated at most 5 times per second, serial number
  always included; the reconnect, copy and acquisition-check buttons are gone.
- Bars: "Quality problems" (red, first problem plus count), no "Near fit limit"; positions
  in µm with a pixel size; whole-number FPS with speed tips on hover; new report, average
  frames and auto-exposure buttons; recording shows a camera and a red stop square.
  Frame-rate limit detection also uses whether frames were already waiting.
- Metrics: y values always on the right (also in the Long-term tab); redraw rate averaged
  and updated at the bar rate. Profiles: Max FPS (plot menu only, default 30) and Reset
  removed from the tab; Keep as Reference with Show Reference. Diff tab: one compact row.
- Compare saved TIFFs: its mode dropdown ignores the mouse wheel. The FPS hover tips are
  ordered by the effect measured with the simulated camera (fit, Metrics, profiles, averaging).
- Faster: the image is colored (with its contours and crosshairs) only once the screen has
  taken the previous one, so frames a fast camera or a slow PC cannot show cost nothing; the
  brightest-pixel search and beam contours skip a full-image NaN copy (about 3x faster on a
  5 MP frame); edge numbers and grid lines redraw about 3x faster. Results are unchanged.
- Important settings include the camera and Take Background and leave out settings shown
  on a bar. The messages pane starts three lines high.

- The default color map shows its top 1% in white. Saturation highlighting also uses white.
- PyApp sets the main window icon automatically. The bars and Metrics report ROI sum in k%.

- Thinner beam contours and fitted ellipses leave more of the camera image visible.

- An implausible fit (no clear beam) hides the fit overlay without a warning; a warning
  now means a plausible fit failed to draw.
- Display → Saturated at [%] sets the level from which "Highlight saturated pixels"
  colors a pixel; it defaults to 99 %.
- Removed the Alignment, Offline and Calc tabs. Saved TIFFs can still be compared under
  Diff → Compare saved TIFFs….
- Coordinates now count from the bottom-left corner with y increasing upward, in the image
  edge labels, the bar readouts and the Metrics plots. Edge coordinates are labeled on the
  bottom and left edges and are on by default.
- "Signal" is called "power" again throughout (camera power in % of the camera range).
- Top bar shows the fit center, fit widths and the new Measurement quality readout (short
  problems, details on hover) by default. The bottom bar shows ROI max/mean/sum in one compact
  readout, camera FPS and fit FPS. Measure and zoom buttons are off by default. Bars use 11 pt.
- Each bar readout has its own hover text. Camera FPS turns red when processing, not the
  camera, limits the frame rate, with the reason on hover. "Near fit limit" appears only on
  bars that show fit readouts.
- Metrics is a sidebar section of its own with the maximum redraw rate and the achieved rate,
  the y-axis side (left, right or both; default right) and the plot choices (peak pixel
  plots off by default). Its tab header is ordered by use; "Reset all" is "Reset";
  "Record while minimized" is "Record while not shown".
- Metrics y ranges change only when the data needs it, so axes and grid no longer flicker.
  Max and min lines are bolder and colored. Arrange prefers columns of equal length.
- Tab order: Metrics second, 3D (renamed from 3D Height Map) before M². Tabs show a
  description on hover. The hidden-tabs button sits right after the tabs.
- Zoomed is the default analyzed region; the image tab is called Zoomed Image then.
  Beam contours at 50 % and 13.5 % are on by default.
- "Colors" is "Color map". "Match signal bar to image colors" is a Power bar colors dropdown
  that explains both options.
- New Important section at the top of the sidebar with frequently used settings; choose
  them under Advanced → Interface → Important settings….
- Dead pixels are marked with Ctrl+Alt+click. Show Correction… displays the current frame
  before and after correction and their difference.
- Raw TIFF recordings also save a color MP4 by default (Capture → Also save a color MP4).
- New Advanced → Disable high power messages; "Disable high power banner for this camera"
  no longer silences the messages.
- Messages has a Wrap button (off by default). Ctrl+H no longer toggles the sidebar.
- Warnings and problems in Messages no longer get their own date prefix; the launcher's
  print prefix and postfix settings decide the time stamps.
- Removed the measurement quality block from the sidebar.
- The Captures shortcut and jump list entry show a camera folder symbol
  (`code/pyapp/icons/folder_symbol.png`).
- README rewritten, including how to convert a raw TIFF recording to MP4.
