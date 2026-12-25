"""Reusable base for PySide6 apps, without anything about cameras or beams.

It needs PySide6 and NumPy only and imports nothing from the app, so another app can copy
this folder. ``README.md`` here shows how to start one.
"""

import os

# Keep Matplotlib on the same Qt binding as the rest of the app.
os.environ["QT_API"] = "pyside6"
