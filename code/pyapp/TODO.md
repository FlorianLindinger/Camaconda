# App TODO

improve the performance on low end pcs

- [ ] Add balanced, maximum FPS and low-power presets alongside Reduce analysis load.
 with chekcmark to auto enable on battery and alwways auto disabled again on plugged in. manual setting overririees this

what means "- [ ] Extend contextual help."?

what means "- [ ] Reopen unfinished CSVs, summarize valid samples and flag incomplete rows."?

do for me: "test Aravis with pointgray"

do for me: "Before the release: open the 3D tab once in the built .exe. PyOpenGL 4 needs its plug-ins packed into the build, and I did not build one."

add a move zoom center to peak button. defuatl not in bar

what do i have to do for signing

waht do i ahve to do for Zenodo DOI

sometimes exopser scaling or resetting or whatever is curretn work on exposrue change and sometimes not. cpould it be that it somehw sees a value from before change for an instant?

do for me: "- [ ] Run the exact Windows executable from the build artifact with a real camera. Verify that it
  opens the camera, shows a live image, and captures a frame. Attach the tested executable as an
  optional release asset and keep the ZIP as the recommended download."

what means: "- [ ] Keep each measurement linked to its source frame and capture time as it passes between threads. Include ROI, exposure, gain, calibration and processing settings so a later settings change cannot alter the recorded context.
"

can you do: "- [ ] Test video encoder failures on target PCs. Verify that existing files survive, the error is clear and recording works with an alternative format."?

is this still open or needed:_ "- [ ] Extend tooltip coverage to controls created after selecting a camera or opening a dialog."

are more tests needed?

are there tools i could add for people who want to add a camera?

-------------

flir stuff with profile agiants line and suqare nad cirlce? or just power in curlce and so on. roi kind of does that
battery saving mode



-------------

- [ ] Add an Among Us beam profile example to the README.

ask 6.3 for nice video

ask 6.3 to make good readme

cheklc if it prompts to updaett

i want videos to be default cmap and not vids+still image

do full ai check again

Update github title "Live beam profiler for FLIR Boson, PointGrey and other cameras" when more cams tested

## Release and sharing

- [ ] Send to KL.

## Measurement integrity


## Manual validation

- [ ] Test adding a camera manually and review the camera implementations.
- [ ] Fill in the [device test record](../cameras/README.md#device-test-record) for each camera.
- [ ] Test disconnect and reconnect on Boson, WinCam and Point Grey. Check the warning, the first resumed frame and the interruption count on each device.
- [ ] Check how to switch between low and high gain.
- [ ] Verify dead-pixel correction on real images.
- [ ] Test camera performance on a slow PC and in battery-saving mode.
- [ ] Run an overnight recording and test sustained disk pressure.
- [ ] Reset the GUI and check every tab, setting and default in a typical session.
- [ ] Inspect an annotated snapshot and check the annotation numbers in Settings.

## Interface and defaults

- Are all right click option optimal
- [ ] Review sidebar order and grouping. Move frequently used settings into tab headers where practical.

## Optional improvements

- [ ] Add named camera settings profiles.
