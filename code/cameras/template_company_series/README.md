# Copy this folder to add a camera

1. Copy it to `code/cameras/<company>_<series>/`. Use the company alone for a
   backend shared by several series. Use a descriptive name for an unbranded source.
2. Rename the class in `camera.py` and fill in `settings.py` using the actual
   camera output format. Set specific lowercase device-name hints.
3. Keep the inherited OpenCV capture methods for a standard video device. For a
   vendor SDK, subclass `Camera` and implement `open()`, `read()`, and `close()`.
   For a device with its own discovery protocol, add `list_sources()` and
   `from_key()` in place of video-device matching.
4. Test discovery and frame reading with the camera or a fake device. Then decorate
   the completed class with `@register_camera`, import it in the new folder's
   `__init__.py`, and add the folder to the import list in `code/cameras/__init__.py`.

The template is disabled until those registration steps are done.
