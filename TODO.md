============================================
================= CAMACONDA ================
============================================

--- High: does it work correctly? ---

Verify the Gaussian overlay fix on the Point Grey Blackfly BFLY-U3-23S6M.
On 2026-12-08, after a failed FlyCapture connection and a successful reconnect,
OpenCV repeatedly rejected the ellipse axes. Check that acquisition continues
when a fit cannot be drawn.

```text
Traceback (most recent call last):
  qt_helpers.py, line 2953, in run
    output = self.step()
  acquisition.py, line 591, in step
    self._draw_fit_overlay(rgb)
  acquisition.py, line 1242, in _draw_fit_overlay
    self._overlay = build_two_tone_fit_ellipse_overlay(
  processing.py, line 899, in build_two_tone_fit_ellipse_overlay
    cv2.ellipse(
cv2.error: OpenCV(5.1.0) (-5:Bad argument) in function 'ellipse'
> Can't parse 'axes'. Sequence item with index 0 has a wrong type
```

does disconnecting the Boson work?

test Boson
test WinCam
test Point Grey

test and validate every tab and setting

check default values

test dead pixels functionality

how to switch between low gain and high gain mode
think about what I want as default

test camera performance on battery low-power mode

look at the camera implementation code

--- Medium: release and sharing ---

check if I can upload to Git

send README to KL

have a beam profile from among us as example image in README

--- Low: usability polish ---

think about sidebar ordering and subgrouping
move sidebar settings around

put as many settings as possible in the tab titles and remove them from the sidebar if possible

check if right-click and double-click menus are useful

check that scrolling/zooming is nowhere annoying


