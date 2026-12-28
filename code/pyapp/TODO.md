# App TODO

default for template:
# "{documents}/{program_name}" is the app's folder in the user's Documents, as in user_data_folder.
# The shortcut follows a changed path; run Setup only after switching it on or off (""):
open_folder_path = ""

are there things from camaconda i should put into template

 Smart App Control 

-------------

look at gui and improve

should i add the center button to bar?

flir stuff with profile against line and square and circle? or just power in circle and so on. roi kind of does that
battery saving mode:
  Several measuring shapes (circle, box, line), each with its own mean, max and sum. FLIR has spot, box, line and ellipse tools. A circle for power in an aperture and a profile along a tilted line fit your TODO.


-------------

ask 6.3 for nice video
- [ ] Add an Among Us beam profile example to the README.
- review video
i want videos to be default cmap and not vids+still image
compare with current if somethings missing
- make the video reveal Among Us pixel thing but disguised as realistic beam profile

ask 6.3 to make good readme





-------------

## Manual validation

- do i want that much expensive for metrics default? i guess i could just have size,peak,sum
- test screenshot result
- test snapshot result
- Test flir Beamprofiler
- test IDS
- test basler
- test wincam
- test boson. Think about gain mode if needed and default correct
- check if it prompts to update
- [ ] Test adding a camera manually and review the camera implementations.
- [ ] Fill in the [device test record](../cameras/README.md#device-test-record) for each camera.
- [ ] Test disconnect and reconnect on Boson, WinCam and Point Grey. Check the warning, the first resumed frame and the interruption count on each device.
- [ ] Check how to switch between low and high gain.
- [ ] Verify dead-pixel correction on real images.
- [ ] Test camera performance on a slow PC and in battery-saving mode.
- [ ] Run an overnight recording and test sustained disk pressure.
- [ ] Reset the GUI and check every tab, setting and default in a typical session.
- [ ] Inspect an annotated snapshot and check the annotation numbers in Settings.
- Are all right click option optimal
- [ ] Review sidebar order and grouping. Move frequently used settings into tab headers where practical.

## Future

- [ ] Add named camera settings profiles.
- do full ai check again
- Update github title "Live beam profiler for FLIR Boson, PointGrey and other cameras" when more cams tested
- [ ] Send to KL.
