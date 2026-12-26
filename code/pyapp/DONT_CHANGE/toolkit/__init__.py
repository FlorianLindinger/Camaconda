"""Optional building blocks for PySide6 apps, see ``README.md`` here.

Python 3.8+, PySide6 and NumPy. The launcher never imports this package.
"""

from __future__ import annotations

import os

# Keep Matplotlib on the same Qt binding as the rest of the app.
os.environ["QT_API"] = "pyside6"
