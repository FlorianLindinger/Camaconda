"""Basler camera settings (pypylon: pip install pypylon, brings the pylon runtime)."""

SWITCH_OFF_AUTOMATICS = True  # auto exposure and auto gain off: comparable intensities
FRAME_TIMEOUT_MS = 1000
PIXEL_SIZE_UM = None  # e.g. 3.45; None = ask the camera, else set it in the GUI

# Power warning threshold in camera-scaled percent.
MAX_POWER_ALLOWED_PERCENT = 99.0
POWER_WARNING_ENABLED = True  # red banner, red window and system alert
POWER_MESSAGES_ENABLED = True  # "Power above ... %" messages in the output
