"""Whether short animations may run."""

import sys

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication


def animations_enabled() -> bool:
    """False if they are switched off in Windows (Accessibility > Visual effects)."""
    if not QApplication.isEffectEnabled(Qt.UIEffect.UI_General):
        return False  # also without a screen, as in the tests
    if sys.platform != "win32":
        return True
    import ctypes

    enabled = ctypes.c_int(1)
    ctypes.windll.user32.SystemParametersInfoW(
        _SPI_GETCLIENTAREAANIMATION, 0, ctypes.byref(enabled), 0
    )
    return bool(enabled.value)


_SPI_GETCLIENTAREAANIMATION = 0x1042
