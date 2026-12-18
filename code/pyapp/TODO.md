# App TODO

update template version
release a versiondo



do: DOI (through Zenodo): the most valuable for a scientific tool, because people can cite an exact version in papers. It needs a first release.

Update github title "Live beam profiler for FLIR Boson, PointGrey and other cameras" when more cams tested

## Release and sharing

- [ ] Check for a stable PyApp Template release and update the launcher when ready.
- [ ] Verify interactive Windows Setup, desktop integration and the remaining native dialogs.
- [ ] Review release readiness and publish the first GitHub release.
- [ ] Send to KL.
- [ ] Add an Among Us beam profile example to the README.

## Measurement integrity

- [ ] Keep each measurement linked to its source frame and capture time as it passes between threads. Include ROI, exposure, gain, calibration and processing settings so a later settings change cannot alter the recorded context.

## Manual validation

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

- [ ] Extend offscreen tooltip tests to normal and narrow layouts, dynamically created controls, disabled settings and collapsed menu actions. Check that labels explain how to enable disabled settings.
- [ ] Define measurement keys, labels, units, help text and required calculations together. Reuse the definitions in the sidebar, plots, readouts and CSV exports.
- [ ] Describe each save format's files, metadata and TIFF plane layout in one place. Test that Offline and Diff can read the snapshots Camaconda writes.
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
