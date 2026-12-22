# Copy this folder to add a camera

1. Copy it to `code/cameras/<company>_<series>/`. Use the company alone for a
   backend shared by several series. Use a descriptive name for an unbranded source.
2. Rename the class in `camera.py` and fill in `settings.py` using the actual
   camera output format. Set specific lowercase device-name hints.
3. Keep the inherited OpenCV capture methods for a standard video device. For a
   vendor SDK, subclass `Camera` (or `SdkCamera` in `cameras/sdk_camera.py`, which
   already handles serial-number entries and the missing-SDK message) and implement
   `open()`, `read()`, and `close()`. For a device with its own discovery protocol,
   add `list_sources()` and `from_key()` in place of video-device matching.
4. Test discovery and frame reading: double-click `Test this camera.cmd` in your folder, or use
   a fake device. Then decorate
   the completed class with `@register_camera` (from `cameras.base`), import it in
   the new folder's `__init__.py`, and add the folder to the import list in `code/cameras/__init__.py`.

The template is disabled until those registration steps are done.

## Required

| What | Why |
|---|---|
| `type_name` | Name in the dropdown and in messages. |
| One way to be found: `device_name_hints` + `from_video_device()`, or `list_sources()` + `from_key()` | Otherwise the camera never appears in the dropdown. |
| `open()` | Connects; raise `ConnectionError` with a helpful text if it can't. |
| `read()` | Returns one 2-D NumPy frame (any integer or float type) or `None` when no new frame is ready. Never blocks for long. |
| `close()` | Releases the camera; must be safe to call twice. |
| `zero_level`, `full_scale` | Raw values shown as 0 % and 100 % (for example 0 and 4095 for 12 bit). Users can override them under *Advanced → Camera power scale*. |

## Optional

| What | Default | Set it when |
|---|---|---|
| `tested_on_hardware = False` | `True` | Nobody has tried it on a real camera yet; the dropdown then says *untested*. Already set in the template. |
| `pip_requirements` | none | The backend imports a pip package; the dropdown then offers to install it. |
| `missing_software()` | `None` | Something else must be installed (vendor driver, DLL); return what. |
| `usb_vendor_ids` | none | The cameras connect over USB: a plugged-in one then makes the dropdown offer the missing package or the setup steps. |
| `setup_url`, `setup_steps` | none | Vendor software pip can't install: its download page and what goes where (shown by the *Set up* entry). |
| `not_synced_wheels` | none | (module, wheel pattern) pairs for wheels only the vendor's download has: the user puts the wheel into `not_synced_sdk/`, the dropdown installs it ([cameras README](../README.md#vendor-software)). |
| `pixel_size_um` | unset | The pixel pitch is known (users can still change it). |
| `exposure_unit` + `set_exposure()` + `exposure_limits()` + `minimum_exposure()` | no control | The camera has an exposure time. Needed for the exposure slider and for *Auto exposure*. |
| `gain_unit` + `set_gain()` + `gain_limits()` | no control | The camera has an analog gain. |
| `control_settling_frames` | 3 in the template | Another number of frames after an exposure or gain change still has the old value. They are discarded: one of them would show and measure the brightness from before. |
| `actual_exposure()`, `actual_gain()` | `None` | The camera reports the values it really uses (it may round the requested ones): the app then shows and saves those. |
| `choose_bit_depth()` in `open()` | no choice | The camera can send several bit depths: pass the offered ones, switch to the returned one and set `full_scale` and `raw_calibration_suffix` for it. |
| `max_power_allowed_percent` | 99 | A lower warning level protects the sensor. |
| `supports_self_correction` + `run_self_correction()` | off | The camera has a flat-field/shutter correction (thermal cameras). |
| `serial_number` / `calibration_key` | type name | Several cameras of one type need their own background, dead pixels and limits. |
| `wait_after_open_s` | 0.1 | The camera needs longer after `open()` before it works. |
| `warn_after_no_frames_s`, `reconnect_after_no_frames_s` | 1, 5 | The camera pauses its stream (for example during a flat-field correction) or is slow. |
| `has_camera()` | `True` | The driver registers a video device with Windows that is listed even without a camera: return whether the SDK finds one; otherwise the dropdown leaves it out. |
| `is_connected()` | `True` | The SDK can tell when the cable was pulled. |
| `read_ahead` | on | Turn off if the SDK must be called from the thread that opened the camera (frames are read on a helper thread). |
| `description` | type name | Messages should show model or serial number. |

## Testing a new camera

- Without hardware (`../Test camera code without cameras.cmd` runs these tests): add a test in `code/tests/test_cameras.py` with a fake SDK
  module, like the Basler and pylablib tests there.
- With the camera: double-click `Test this camera.cmd` in your folder and answer `y` to the
  question about darkness, saturation and unplugging ([more](../README.md#test-a-camera)).
  It suggests values for `zero_level`, `full_scale` and `control_settling_frames`.
- Then connect it in the app and check, in order: it appears in the
  dropdown; it connects; the frame rate is plausible; covering the lens gives about
  0 % and saturating gives 100 % (adjust `zero_level`/`full_scale` otherwise); the
  exposure slider changes the brightness; unplugging shows a message and plugging it
  back in reconnects. Then set `tested_on_hardware = True`.
