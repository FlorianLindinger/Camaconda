"""Replace these example values with the new camera's specifications."""

DISPLAY_NAME = "Your Company Your Series"
DEVICE_NAME_HINTS: tuple[str, ...] = ()  # Lowercase substrings of the device name.
ZERO_LEVEL = 0.0  # Raw value to show as 0%.
FULL_SCALE = 255.0  # Raw value to show as 100%.
PIXEL_SIZE_UM: float | None = None
MAX_POWER_ALLOWED_PERCENT = 99.0
POWER_WARNING_ENABLED = True  # red banner, red window and system alert
POWER_MESSAGES_ENABLED = True  # "Power above ... %" messages in the output
