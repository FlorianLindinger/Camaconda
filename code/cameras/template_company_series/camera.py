"""Starting point for an OpenCV video camera or a vendor SDK backend."""

from cameras.base import Camera  # not from cameras: it imports this module first
from cameras.generic import GenericCamera

from . import settings


class YourCompanyYourSeriesCamera(GenericCamera):
    """Replace the name and adapt capture for the actual camera."""

    type_name = settings.DISPLAY_NAME
    is_fallback = False
    tested_on_hardware = False  # True once a real camera passed the README's checks
    device_name_hints = settings.DEVICE_NAME_HINTS
    pixel_size_um = settings.PIXEL_SIZE_UM
    max_power_allowed_percent = settings.MAX_POWER_ALLOWED_PERCENT
    power_warning_enabled = settings.POWER_WARNING_ENABLED
    power_messages_enabled = settings.POWER_MESSAGES_ENABLED

    @classmethod
    def from_video_device(cls, index: int, name: str) -> Camera | None:
        if any(hint in name.casefold() for hint in cls.device_name_hints):
            return cls(index)
        return None

    def open(self) -> None:
        # For a vendor SDK, replace open(), read() and close() with the SDK calls.
        # read() returns a 2-D NumPy frame or None, and close() must be repeatable.
        super().open()
        self.zero_level = settings.ZERO_LEVEL
        self.full_scale = settings.FULL_SCALE
