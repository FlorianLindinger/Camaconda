"""Reusable Qt widgets, without anything about cameras or beams.

They need PySide6, NumPy, ``src/core/log.py`` and ``src/core/utils.py`` only, so another app
can copy this folder and those two files. ``code/examples/small_gui`` is such an app.
"""

import os

# Keep Matplotlib on the same Qt binding as the rest of the app.
os.environ["QT_API"] = "pyside6"
