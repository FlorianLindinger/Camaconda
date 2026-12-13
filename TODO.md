============================================
================= CAMACONDA ================
============================================

"""2026-12-08 14:33:31 [Problem] Can't connect to video:2: FlyCapture found 0 camera(s), no camera with index 0
Try another camera or COM port or replug the cable.
No OpenGL_accelerate module loaded: No module named 'OpenGL_accelerate'
Connected to FLIR / Point Grey camera Blackfly BFLY-U3-23S6M SN 15223290 (index 0, flycapture)
Traceback (most recent call last):
File 
output = self.step()
^^^^^^^^^^^
self._draw_fit_overlay(rgb)
self._overlay = build_two_tone_fit_ellipse_overlay(
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
cv2.ellipse(
cv2.error: OpenCV(5.1.0) :-1: error: (-5:Bad argument) in function 'ellipse'
> Overload resolution failed:
> - Can't parse 'axes'. Sequence item with index 0 has a wrong type
> - ellipse() takes at most 5 arguments (9 given)
> - Can't parse 'axes'. Sequence item with index 0 has a wrong type
> - ellipse() takes at most 5 arguments (9 given)

Traceback (most recent call last):
output = self.step()
^^^^^^^^^^^
self._draw_fit_overlay(rgb)
self._overlay = build_two_tone_fit_ellipse_overlay(
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
File "\code\src\analysis\processing.py", line 899, in build_two_tone_fit_ellipse_overlay
cv2.ellipse(
cv2.error: OpenCV(5.1.0) :-1: error: (-5:Bad argument) in function 'ellipse'
> Overload resolution failed:
> - Can't parse 'axes'. Sequence item with index 0 has a wrong type
> - ellipse() takes at most 5 arguments (9 given)
> - Can't parse 'axes'. Sequence item with index 0 has a wrong type
> - ellipse() takes at most 5 arguments (9 given)

2026-12-08 16:22:47 [Error] Error in step
Traceback (most recent call last):
File qt_helpers.py", line 2953, in run
output = self.step()
^^^^^^^^^^^
File "\code\src\core\acquisition.py", line 591, in step
self._draw_fit_overlay(rgb)
File "\code\src\core\acquisition.py", line 1242, in _draw_fit_overlay
self._overlay = build_two_tone_fit_ellipse_overlay(
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
File "\code\src\analysis\processing.py", line 899, in build_two_tone_fit_ellipse_overlay
cv2.ellipse(
cv2.error: OpenCV(5.1.0) :-1: error: (-5:Bad argument) in function 'ellipse'
> Overload resolution failed:
> - Can't parse 'axes'. Sequence item with index 0 has a wrong type
> - ellipse() takes at most 5 arguments (9 given)
> - Can't parse 'axes'. Sequence item with index 0 has a wrong type
> - ellipse() takes at most 5 arguments (9 given)

Traceback (most recent call last):
File qt_helpers.py", line 2953, in run
output = self.step()
^^^^^^^^^^^
File "\code\src\core\acquisition.py", line 591, in step
self._draw_fit_overlay(rgb)
File "\code\src\core\acquisition.py", line 1242, in _draw_fit_overlay
self._overlay = build_two_tone_fit_ellipse_overlay(
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
File "\code\src\analysis\processing.py", line 899, in build_two_tone_fit_ellipse_overlay
cv2.ellipse(
cv2.error: OpenCV(5.1.0) :-1: error: (-5:Bad argument) in function 'ellipse'
> Overload resolution failed:
> - Can't parse 'axes'. Sequence item with index 0 has a wrong type
> - ellipse() takes at most 5 arguments (9 given)
> - Can't parse 'axes'. Sequence item with index 0 has a wrong type
> - ellipse() takes at most 5 arguments (9 given)

Traceback (most recent call last):
File qt_helpers.py", line 2953, in run
output = self.step()
^^^^^^^^^^^
File "\code\src\core\acquisition.py", line 591, in step
self._draw_fit_overlay(rgb)
File "\code\src\core\acquisition.py", line 1242, in _draw_fit_overlay
self._overlay = build_two_tone_fit_ellipse_overlay(
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
File "\code\src\analysis\processing.py", line 899, in build_two_tone_fit_ellipse_overlay
cv2.ellipse(
cv2.error: OpenCV(5.1.0) :-1: error: (-5:Bad argument) in function 'ellipse'
> Overload resolution failed:
> - Can't parse 'axes'. Sequence item with index 0 has a wrong type
> - ellipse() takes at most 5 arguments (9 given)
> - Can't parse 'axes'. Sequence item with index 0 has a wrong type
> - ellipse() takes at most 5 arguments (9 given)

2026-12-08 16:22:47 [Error] Error in step
Traceback (most recent call last):
File qt_helpers.py", line 2953, in run
output = self.step()
^^^^^^^^^^^
File "\code\src\core\acquisition.py", line 591, in step
self._draw_fit_overlay(rgb)
File "\code\src\core\acquisition.py", line 1242, in _draw_fit_overlay
self._overlay = build_two_tone_fit_ellipse_overlay(
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
File "\code\src\analysis\processing.py", line 899, in build_two_tone_fit_ellipse_overlay
cv2.ellipse(
cv2.error: OpenCV(5.1.0) :-1: error: (-5:Bad argument) in function 'ellipse'
> Overload resolution failed:
> - Can't parse 'axes'. Sequence item with index 0 has a wrong type
> - ellipse() takes at most 5 arguments (9 given)
> - Can't parse 'axes'. Sequence item with index 0 has a wrong type
> - ellipse() takes at most 5 arguments (9 given)

Traceback (most recent call last):
File qt_helpers.py", line 2953, in run
output = self.step()
^^^^^^^^^^^
File "\code\src\core\acquisition.py", line 591, in step
self._draw_fit_overlay(rgb)
File "\code\src\core\acquisition.py", line 1242, in _draw_fit_overlay
self._overlay = build_two_tone_fit_ellipse_overlay(
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
File "\code\src\analysis\processing.py", line 899, in build_two_tone_fit_ellipse_overlay
cv2.ellipse(
cv2.error: OpenCV(5.1.0) :-1: error: (-5:Bad argument) in function 'ellipse'
> Overload resolution failed:
> - Can't parse 'axes'. Sequence item with index 0 has a wrong type
> - ellipse() takes at most 5 arguments (9 given)
> - Can't parse 'axes'. Sequence item with index 0 has a wrong type
> - ellipse() takes at most 5 arguments (9 given)

Traceback (most recent call last):
File qt_helpers.py", line 2953, in run
output = self.step()
^^^^^^^^^^^
File "\code\src\core\acquisition.py", line 591, in step
self._draw_fit_overlay(rgb)
File "\code\src\core\acquisition.py", line 1242, in _draw_fit_overlay
self._overlay = build_two_tone_fit_ellipse_overlay(
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
File "\code\src\analysis\processing.py", line 899, in build_two_tone_fit_ellipse_overlay
cv2.ellipse(
cv2.error: OpenCV(5.1.0) :-1: error: (-5:Bad argument) in function 'ellipse'
> Overload resolution failed:
> - Can't parse 'axes'. Sequence item with index 0 has a wrong type
> - ellipse() takes at most 5 arguments (9 given)
> - Can't parse 'axes'. Sequence item with index 0 has a wrong type
> - ellipse() takes at most 5 arguments (9 given)

2026-12-08 16:23:36 [Error] Error in step
Traceback (most recent call last):
File qt_helpers.py", line 2953, in run
output = self.step()
^^^^^^^^^^^
File "\code\src\core\acquisition.py", line 591, in step
self._draw_fit_overlay(rgb)
File "\code\src\core\acquisition.py", line 1242, in _draw_fit_overlay
self._overlay = build_two_tone_fit_ellipse_overlay(
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
File "\code\src\analysis\processing.py", line 899, in build_two_tone_fit_ellipse_overlay
cv2.ellipse(
cv2.error: OpenCV(5.1.0) :-1: error: (-5:Bad argument) in function 'ellipse'
> Overload resolution failed:
> - Can't parse 'axes'. Sequence item with index 0 has a wrong type
> - ellipse() takes at most 5 arguments (9 given)
> - Can't parse 'axes'. Sequence item with index 0 has a wrong type
> - ellipse() takes at most 5 arguments (9 given)

Traceback (most recent call last):
File qt_helpers.py", line 2953, in run
output = self.step()
^^^^^^^^^^^
File "\code\src\core\acquisition.py", line 591, in step
self._draw_fit_overlay(rgb)
File "\code\src\core\acquisition.py", line 1242, in _draw_fit_overlay
self._overlay = build_two_tone_fit_ellipse_overlay(
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
File "\code\src\analysis\processing.py", line 899, in build_two_tone_fit_ellipse_overlay
cv2.ellipse(
cv2.error: OpenCV(5.1.0) :-1: error: (-5:Bad argument) in function 'ellipse'
> Overload resolution failed:
> - Can't parse 'axes'. Sequence item with index 0 has a wrong type
> - ellipse() takes at most 5 arguments (9 given)
> - Can't parse 'axes'. Sequence item with index 0 has a wrong type
> - ellipse() takes at most 5 arguments (9 given)

Traceback (most recent call last):
File qt_helpers.py", line 2953, in run
output = self.step()
^^^^^^^^^^^
File "\code\src\core\acquisition.py", line 591, in step
self._draw_fit_overlay(rgb)
File "\code\src\core\acquisition.py", line 1242, in _draw_fit_overlay
self._overlay = build_two_tone_fit_ellipse_overlay(
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
File "\code\src\analysis\processing.py", line 899, in build_two_tone_fit_ellipse_overlay
cv2.ellipse(
cv2.error: OpenCV(5.1.0) :-1: error: (-5:Bad argument) in function 'ellipse'
> Overload resolution failed:
> - Can't parse 'axes'. Sequence item with index 0 has a wrong type
> - ellipse() takes at most 5 arguments (9 given)
> - Can't parse 'axes'. Sequence item with index 0 has a wrong type
> - ellipse() takes at most 5 arguments (9 given)

2026-12-08 16:23:37 [Error] Error in step
Traceback (most recent call last):
File qt_helpers.py", line 2953, in run
output = self.step()
^^^^^^^^^^^
File "\code\src\core\acquisition.py", line 591, in step
self._draw_fit_overlay(rgb)
File "\code\src\core\acquisition.py", line 1242, in _draw_fit_overlay
self._overlay = build_two_tone_fit_ellipse_overlay(
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
File "\code\src\analysis\processing.py", line 899, in build_two_tone_fit_ellipse_overlay
cv2.ellipse(
cv2.error: OpenCV(5.1.0) :-1: error: (-5:Bad argument) in function 'ellipse'
> Overload resolution failed:
> - Can't parse 'axes'. Sequence item with index 0 has a wrong type
> - ellipse() takes at most 5 arguments (9 given)
> - Can't parse 'axes'. Sequence item with index 0 has a wrong type
> - ellipse() takes at most 5 arguments (9 given)

Traceback (most recent call last):
File qt_helpers.py", line 2953, in run
output = self.step()
^^^^^^^^^^^
File "\code\src\core\acquisition.py", line 591, in step
self._draw_fit_overlay(rgb)
File "\code\src\core\acquisition.py", line 1242, in _draw_fit_overlay
self._overlay = build_two_tone_fit_ellipse_overlay(
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
File "\code\src\analysis\processing.py", line 899, in build_two_tone_fit_ellipse_overlay
cv2.ellipse(
cv2.error: OpenCV(5.1.0) :-1: error: (-5:Bad argument) in function 'ellipse'
> Overload resolution failed:
> - Can't parse 'axes'. Sequence item with index 0 has a wrong type
> - ellipse() takes at most 5 arguments (9 given)
> - Can't parse 'axes'. Sequence item with index 0 has a wrong type
> - ellipse() takes at most 5 arguments (9 given)

Traceback (most recent call last):
File qt_helpers.py", line 2953, in run
output = self.step()
^^^^^^^^^^^
File "\code\src\core\acquisition.py", line 591, in step
self._draw_fit_overlay(rgb)
File "\code\src\core\acquisition.py", line 1242, in _draw_fit_overlay
self._overlay = build_two_tone_fit_ellipse_overlay(
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
File "\code\src\analysis\processing.py", line 899, in build_two_tone_fit_ellipse_overlay
cv2.ellipse(
cv2.error: OpenCV(5.1.0) :-1: error: (-5:Bad argument) in function 'ellipse'
> Overload resolution failed:
> - Can't parse 'axes'. Sequence item with index 0 has a wrong type
> - ellipse() takes at most 5 arguments (9 given)
> - Can't parse 'axes'. Sequence item with index 0 has a wrong type
> - ellipse() takes at most 5 arguments (9 given)

2026-12-08 16:23:37 [Error] Error in step
Traceback (most recent call last):
File qt_helpers.py", line 2953, in run
output = self.step()
^^^^^^^^^^^
File "\code\src\core\acquisition.py", line 591, in step
self._draw_fit_overlay(rgb)
File "\code\src\core\acquisition.py", line 1242, in _draw_fit_overlay
self._overlay = build_two_tone_fit_ellipse_overlay(
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
File "\code\src\analysis\processing.py", line 899, in build_two_tone_fit_ellipse_overlay
cv2.ellipse(
cv2.error: OpenCV(5.1.0) :-1: error: (-5:Bad argument) in function 'ellipse'
> Overload resolution failed:
> - Can't parse 'axes'. Sequence item with index 0 has a wrong type
> - ellipse() takes at most 5 arguments (9 given)
> - Can't parse 'axes'. Sequence item with index 0 has a wrong type
> - ellipse() takes at most 5 arguments (9 given)

Traceback (most recent call last):
File qt_helpers.py", line 2953, in run
output = self.step()
^^^^^^^^^^^
File "\code\src\core\acquisition.py", line 591, in step
self._draw_fit_overlay(rgb)
File "\code\src\core\acquisition.py", line 1242, in _draw_fit_overlay
self._overlay = build_two_tone_fit_ellipse_overlay(
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
File "\code\src\analysis\processing.py", line 899, in build_two_tone_fit_ellipse_overlay
cv2.ellipse(
cv2.error: OpenCV(5.1.0) :-1: error: (-5:Bad argument) in function 'ellipse'
> Overload resolution failed:
> - Can't parse 'axes'. Sequence item with index 0 has a wrong type
> - ellipse() takes at most 5 arguments (9 given)
> - Can't parse 'axes'. Sequence item with index 0 has a wrong type
> - ellipse() takes at most 5 arguments (9 given)

Traceback (most recent call last):
File qt_helpers.py", line 2953, in run
output = self.step()
^^^^^^^^^^^
File "\code\src\core\acquisition.py", line 591, in step
self._draw_fit_overlay(rgb)
File "\code\src\core\acquisition.py", line 1242, in _draw_fit_overlay
self._overlay = build_two_tone_fit_ellipse_overlay(
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
File "\code\src\analysis\processing.py", line 899, in build_two_tone_fit_ellipse_overlay
cv2.ellipse(
cv2.error: OpenCV(5.1.0) :-1: error: (-5:Bad argument) in function 'ellipse'
> Overload resolution failed:
> - Can't parse 'axes'. Sequence item with index 0 has a wrong type
> - ellipse() takes at most 5 arguments (9 given)
> - Can't parse 'axes'. Sequence item with index 0 has a wrong type
> - ellipse() takes at most 5 arguments (9 given)

2026-12-08 16:31:00 [Error] Error in step
Traceback (most recent call last):
File qt_helpers.py", line 2953, in run
output = self.step()
^^^^^^^^^^^
File "\code\src\core\acquisition.py", line 591, in step
self._draw_fit_overlay(rgb)
File "\code\src\core\acquisition.py", line 1242, in _draw_fit_overlay
self._overlay = build_two_tone_fit_ellipse_overlay(
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
File "\code\src\analysis\processing.py", line 899, in build_two_tone_fit_ellipse_overlay
cv2.ellipse(
cv2.error: OpenCV(5.1.0) :-1: error: (-5:Bad argument) in function 'ellipse'
> Overload resolution failed:
> - Can't parse 'axes'. Sequence item with index 0 has a wrong type
> - ellipse() takes at most 5 arguments (9 given)
> - Can't parse 'axes'. Sequence item with index 0 has a wrong type
> - ellipse() takes at most 5 arguments (9 given)

Traceback (most recent call last):
File qt_helpers.py", line 2953, in run
output = self.step()
^^^^^^^^^^^
File "\code\src\core\acquisition.py", line 591, in step
self._draw_fit_overlay(rgb)
File "\code\src\core\acquisition.py", line 1242, in _draw_fit_overlay
self._overlay = build_two_tone_fit_ellipse_overlay(
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
File "\code\src\analysis\processing.py", line 899, in build_two_tone_fit_ellipse_overlay
cv2.ellipse(
cv2.error: OpenCV(5.1.0) :-1: error: (-5:Bad argument) in function 'ellipse'
> Overload resolution failed:
> - Can't parse 'axes'. Sequence item with index 0 has a wrong type
> - ellipse() takes at most 5 arguments (9 given)
> - Can't parse 'axes'. Sequence item with index 0 has a wrong type
> - ellipse() takes at most 5 arguments (9 given)

Traceback (most recent call last):
File qt_helpers.py", line 2953, in run
output = self.step()
^^^^^^^^^^^
File "\code\src\core\acquisition.py", line 591, in step
self._draw_fit_overlay(rgb)
File "\code\src\core\acquisition.py", line 1242, in _draw_fit_overlay
self._overlay = build_two_tone_fit_ellipse_overlay(
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
File "\code\src\analysis\processing.py", line 899, in build_two_tone_fit_ellipse_overlay
cv2.ellipse(
cv2.error: OpenCV(5.1.0) :-1: error: (-5:Bad argument) in function 'ellipse'
> Overload resolution failed:
> - Can't parse 'axes'. Sequence item with index 0 has a wrong type
> - ellipse() takes at most 5 arguments (9 given)
> - Can't parse 'axes'. Sequence item with index 0 has a wrong type
> - ellipse() takes at most 5 arguments (9 given)

2026-12-08 16:31:01 [Error] Error in step
Traceback (most recent call last):
File qt_helpers.py", line 2953, in run
output = self.step()
^^^^^^^^^^^
File "\code\src\core\acquisition.py", line 591, in step
self._draw_fit_overlay(rgb)
File "\code\src\core\acquisition.py", line 1242, in _draw_fit_overlay
self._overlay = build_two_tone_fit_ellipse_overlay(
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
File "\code\src\analysis\processing.py", line 899, in build_two_tone_fit_ellipse_overlay
cv2.ellipse(
cv2.error: OpenCV(5.1.0) :-1: error: (-5:Bad argument) in function 'ellipse'
> Overload resolution failed:
> - Can't parse 'axes'. Sequence item with index 0 has a wrong type
> - ellipse() takes at most 5 arguments (9 given)
> - Can't parse 'axes'. Sequence item with index 0 has a wrong type
> - ellipse() takes at most 5 arguments (9 given)

Traceback (most recent call last):
File qt_helpers.py", line 2953, in run
output = self.step()
^^^^^^^^^^^
File "\code\src\core\acquisition.py", line 591, in step
self._draw_fit_overlay(rgb)
File "\code\src\core\acquisition.py", line 1242, in _draw_fit_overlay
self._overlay = build_two_tone_fit_ellipse_overlay(
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
File "\code\src\analysis\processing.py", line 899, in build_two_tone_fit_ellipse_overlay
cv2.ellipse(
cv2.error: OpenCV(5.1.0) :-1: error: (-5:Bad argument) in function 'ellipse'
> Overload resolution failed:
> - Can't parse 'axes'. Sequence item with index 0 has a wrong type
> - ellipse() takes at most 5 arguments (9 given)
> - Can't parse 'axes'. Sequence item with index 0 has a wrong type
> - ellipse() takes at most 5 arguments (9 given)

Traceback (most recent call last):
File qt_helpers.py", line 2953, in run
output = self.step()
^^^^^^^^^^^
File "\code\src\core\acquisition.py", line 591, in step
self._draw_fit_overlay(rgb)
File "\code\src\core\acquisition.py", line 1242, in _draw_fit_overlay
self._overlay = build_two_tone_fit_ellipse_overlay(
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
File "\code\src\analysis\processing.py", line 899, in build_two_tone_fit_ellipse_overlay
cv2.ellipse(
cv2.error: OpenCV(5.1.0) :-1: error: (-5:Bad argument) in function 'ellipse'
> Overload resolution failed:
> - Can't parse 'axes'. Sequence item with index 0 has a wrong type
> - ellipse() takes at most 5 arguments (9 given)
> - Can't parse 'axes'. Sequence item with index 0 has a wrong type
> - ellipse() takes at most 5 arguments (9 given)

2026-12-08 16:31:02 [Error] Error in step
Traceback (most recent call last):
File qt_helpers.py", line 2953, in run
output = self.step()
^^^^^^^^^^^
File "\code\src\core\acquisition.py", line 591, in step
self._draw_fit_overlay(rgb)
File "\code\src\core\acquisition.py", line 1242, in _draw_fit_overlay
self._overlay = build_two_tone_fit_ellipse_overlay(
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
File "\code\src\analysis\processing.py", line 899, in build_two_tone_fit_ellipse_overlay
cv2.ellipse(
cv2.error: OpenCV(5.1.0) :-1: error: (-5:Bad argument) in function 'ellipse'
> Overload resolution failed:
> - Can't parse 'axes'. Sequence item with index 0 has a wrong type
> - ellipse() takes at most 5 arguments (9 given)
> - Can't parse 'axes'. Sequence item with index 0 has a wrong type
> - ellipse() takes at most 5 arguments (9 given)

Traceback (most recent call last):
File qt_helpers.py", line 2953, in run
output = self.step()
^^^^^^^^^^^
File "\code\src\core\acquisition.py", line 591, in step
self._draw_fit_overlay(rgb)
File "\code\src\core\acquisition.py", line 1242, in _draw_fit_overlay
self._overlay = build_two_tone_fit_ellipse_overlay(
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
File "\code\src\analysis\processing.py", line 899, in build_two_tone_fit_ellipse_overlay
cv2.ellipse(
cv2.error: OpenCV(5.1.0) :-1: error: (-5:Bad argument) in function 'ellipse'
> Overload resolution failed:
> - Can't parse 'axes'. Sequence item with index 0 has a wrong type
> - ellipse() takes at most 5 arguments (9 given)
> - Can't parse 'axes'. Sequence item with index 0 has a wrong type
> - ellipse() takes at most 5 arguments (9 given)

Traceback (most recent call last):
File qt_helpers.py", line 2953, in run
output = self.step()
^^^^^^^^^^^
File "\code\src\core\acquisition.py", line 591, in step
self._draw_fit_overlay(rgb)
File "\code\src\core\acquisition.py", line 1242, in _draw_fit_overlay
self._overlay = build_two_tone_fit_ellipse_overlay(
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
File "\code\src\analysis\processing.py", line 899, in build_two_tone_fit_ellipse_overlay
cv2.ellipse(
cv2.error: OpenCV(5.1.0) :-1: error: (-5:Bad argument) in function 'ellipse'
> Overload resolution failed:
> - Can't parse 'axes'. Sequence item with index 0 has a wrong type
> - ellipse() takes at most 5 arguments (9 given)
> - Can't parse 'axes'. Sequence item with index 0 has a wrong type
> - ellipse() takes at most 5 arguments (9 given)

2026-12-08 16:31:02 [Error] Error in step
Traceback (most recent call last):
File qt_helpers.py", line 2953, in run
output = self.step()
^^^^^^^^^^^
File "\code\src\core\acquisition.py", line 591, in step
self._draw_fit_overlay(rgb)
File "\code\src\core\acquisition.py", line 1242, in _draw_fit_overlay
self._overlay = build_two_tone_fit_ellipse_overlay(
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
File "\code\src\analysis\processing.py", line 899, in build_two_tone_fit_ellipse_overlay
cv2.ellipse(
cv2.error: OpenCV(5.1.0) :-1: error: (-5:Bad argument) in function 'ellipse'
> Overload resolution failed:
> - Can't parse 'axes'. Sequence item with index 0 has a wrong type
> - ellipse() takes at most 5 arguments (9 given)
> - Can't parse 'axes'. Sequence item with index 0 has a wrong type
> - ellipse() takes at most 5 arguments (9 given)

Traceback (most recent call last):
File qt_helpers.py", line 2953, in run
output = self.step()
^^^^^^^^^^^
File "\code\src\core\acquisition.py", line 591, in step
self._draw_fit_overlay(rgb)
File "\code\src\core\acquisition.py", line 1242, in _draw_fit_overlay
self._overlay = build_two_tone_fit_ellipse_overlay(
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
File "\code\src\analysis\processing.py", line 899, in build_two_tone_fit_ellipse_overlay
cv2.ellipse(
cv2.error: OpenCV(5.1.0) :-1: error: (-5:Bad argument) in function 'ellipse'
> Overload resolution failed:
> - Can't parse 'axes'. Sequence item with index 0 has a wrong type
> - ellipse() takes at most 5 arguments (9 given)
> - Can't parse 'axes'. Sequence item with index 0 has a wrong type
> - ellipse() takes at most 5 arguments (9 given)

Traceback (most recent call last):
File qt_helpers.py", line 2953, in run
output = self.step()
^^^^^^^^^^^
File "\code\src\core\acquisition.py", line 591, in step
self._draw_fit_overlay(rgb)
File "\code\src\core\acquisition.py", line 1242, in _draw_fit_overlay
self._overlay = build_two_tone_fit_ellipse_overlay(
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
File "\code\src\analysis\processing.py", line 899, in build_two_tone_fit_ellipse_overlay
cv2.ellipse(
cv2.error: OpenCV(5.1.0) :-1: error: (-5:Bad argument) in function 'ellipse'
> Overload resolution failed:
> - Can't parse 'axes'. Sequence item with index 0 has a wrong type
> - ellipse() takes at most 5 arguments (9 given)
> - Can't parse 'axes'. Sequence item with index 0 has a wrong type
> - ellipse() takes at most 5 arguments (9 given)

2026-12-08 16:31:03 [Error] Error in step
Traceback (most recent call last):
File qt_helpers.py", line 2953, in run
output = self.step()
^^^^^^^^^^^
File "\code\src\core\acquisition.py", line 591, in step
self._draw_fit_overlay(rgb)
File "\code\src\core\acquisition.py", line 1242, in _draw_fit_overlay
self._overlay = build_two_tone_fit_ellipse_overlay(
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
File "\code\src\analysis\processing.py", line 899, in build_two_tone_fit_ellipse_overlay
cv2.ellipse(
cv2.error: OpenCV(5.1.0) :-1: error: (-5:Bad argument) in function 'ellipse'
> Overload resolution failed:
> - Can't parse 'axes'. Sequence item with index 0 has a wrong type
> - ellipse() takes at most 5 arguments (9 given)
> - Can't parse 'axes'. Sequence item with index 0 has a wrong type
> - ellipse() takes at most 5 arguments (9 given)

Traceback (most recent call last):
File qt_helpers.py", line 2953, in run
output = self.step()
^^^^^^^^^^^
File "\code\src\core\acquisition.py", line 591, in step
self._draw_fit_overlay(rgb)
File "\code\src\core\acquisition.py", line 1242, in _draw_fit_overlay
self._overlay = build_two_tone_fit_ellipse_overlay(
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
File "\code\src\analysis\processing.py", line 899, in build_two_tone_fit_ellipse_overlay
cv2.ellipse(
cv2.error: OpenCV(5.1.0) :-1: error: (-5:Bad argument) in function 'ellipse'
> Overload resolution failed:
> - Can't parse 'axes'. Sequence item with index 0 has a wrong type
> - ellipse() takes at most 5 arguments (9 given)
> - Can't parse 'axes'. Sequence item with index 0 has a wrong type
> - ellipse() takes at most 5 arguments (9 given)

Traceback (most recent call last):
File qt_helpers.py", line 2953, in run
output = self.step()
^^^^^^^^^^^
File "\code\src\core\acquisition.py", line 591, in step
self._draw_fit_overlay(rgb)
File "\code\src\core\acquisition.py", line 1242, in _draw_fit_overlay
self._overlay = build_two_tone_fit_ellipse_overlay(
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
File "\code\src\analysis\processing.py", line 899, in build_two_tone_fit_ellipse_overlay
cv2.ellipse(
cv2.error: OpenCV(5.1.0) :-1: error: (-5:Bad argument) in function 'ellipse'
> Overload resolution failed:
> - Can't parse 'axes'. Sequence item with index 0 has a wrong type
> - ellipse() takes at most 5 arguments (9 given)
> - Can't parse 'axes'. Sequence item with index 0 has a wrong type
> - ellipse() takes at most 5 arguments (9 given)

2026-12-08 16:31:03 [Error] Error in step
Traceback (most recent call last):
File qt_helpers.py", line 2953, in run
output = self.step()
^^^^^^^^^^^
File "\code\src\core\acquisition.py", line 591, in step
self._draw_fit_overlay(rgb)
File "\code\src\core\acquisition.py", line 1242, in _draw_fit_overlay
self._overlay = build_two_tone_fit_ellipse_overlay(
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
File "\code\src\analysis\processing.py", line 899, in build_two_tone_fit_ellipse_overlay
cv2.ellipse(
cv2.error: OpenCV(5.1.0) :-1: error: (-5:Bad argument) in function 'ellipse'
> Overload resolution failed:
> - Can't parse 'axes'. Sequence item with index 0 has a wrong type
> - ellipse() takes at most 5 arguments (9 given)
> - Can't parse 'axes'. Sequence item with index 0 has a wrong type
> - ellipse() takes at most 5 arguments (9 given)

Traceback (most recent call last):
File qt_helpers.py", line 2953, in run
output = self.step()
^^^^^^^^^^^
File "\code\src\core\acquisition.py", line 591, in step
self._draw_fit_overlay(rgb)
File "\code\src\core\acquisition.py", line 1242, in _draw_fit_overlay
self._overlay = build_two_tone_fit_ellipse_overlay(
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
File "\code\src\analysis\processing.py", line 899, in build_two_tone_fit_ellipse_overlay
cv2.ellipse(
cv2.error: OpenCV(5.1.0) :-1: error: (-5:Bad argument) in function 'ellipse'
> Overload resolution failed:
> - Can't parse 'axes'. Sequence item with index 0 has a wrong type
> - ellipse() takes at most 5 arguments (9 given)
> - Can't parse 'axes'. Sequence item with index 0 has a wrong type
> - ellipse() takes at most 5 arguments (9 given)

Traceback (most recent call last):
File qt_helpers.py", line 2953, in run
output = self.step()
^^^^^^^^^^^
File "\code\src\core\acquisition.py", line 591, in step
self._draw_fit_overlay(rgb)
File "\code\src\core\acquisition.py", line 1242, in _draw_fit_overlay
self._overlay = build_two_tone_fit_ellipse_overlay(
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
File "\code\src\analysis\processing.py", line 899, in build_two_tone_fit_ellipse_overlay
cv2.ellipse(
cv2.error: OpenCV(5.1.0) :-1: error: (-5:Bad argument) in function 'ellipse'
> Overload resolution failed:
> - Can't parse 'axes'. Sequence item with index 0 has a wrong type
> - ellipse() takes at most 5 arguments (9 given)
> - Can't parse 'axes'. Sequence item with index 0 has a wrong type
> - ellipse() takes at most 5 arguments (9 given)

2026-12-08 16:31:04 [Error] Error in step
Traceback (most recent call last):
File qt_helpers.py", line 2953, in run
output = self.step()
^^^^^^^^^^^
File "\code\src\core\acquisition.py", line 591, in step
self._draw_fit_overlay(rgb)
File "\code\src\core\acquisition.py", line 1242, in _draw_fit_overlay
self._overlay = build_two_tone_fit_ellipse_overlay(
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
File "\code\src\analysis\processing.py", line 899, in build_two_tone_fit_ellipse_overlay
cv2.ellipse(
cv2.error: OpenCV(5.1.0) :-1: error: (-5:Bad argument) in function 'ellipse'
> Overload resolution failed:
> - Can't parse 'axes'. Sequence item with index 0 has a wrong type
> - ellipse() takes at most 5 arguments (9 given)
> - Can't parse 'axes'. Sequence item with index 0 has a wrong type
> - ellipse() takes at most 5 arguments (9 given)
"""


--- High: does it work correctly? ---

add screenshot to readme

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

make README and send to KL

have a beam profile from among us as example image in README

--- Low: usability polish ---

think about sidebar ordering and subgrouping
move sidebar settings around

put as many settings as possible in the tab titles and remove them from the sidebar if possible

check if right-click and double-click menus are useful

check that scrolling/zooming is nowhere annoying


