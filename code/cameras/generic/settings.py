"""Generic OpenCV camera settings (webcams, UVC cameras, capture cards)."""

BIT_DEPTH = (
    None  # what 100 % means: None = from the data type (255 / 65535), or e.g. 12
)
# shortest DirectShow exposure (log2 of seconds: -13 = 1/8192 s), used the first time a
# camera type is seen; cameras that can't go this low use their own minimum
DIRECTSHOW_MIN_EXPOSURE = -13
# Optional (minimum, maximum) in the camera driver's own OpenCV gain units.
# OpenCV does not report the range for generic video devices.
GAIN_LIMITS = None
BACKEND = None  # None = DirectShow on Windows, else automatic; or e.g. cv2.CAP_MSMF

# Power warning threshold in camera-scaled percent.
MAX_POWER_ALLOWED_PERCENT = 99.0
POWER_WARNING_ENABLED = True  # red banner, red window and system alert
POWER_MESSAGES_ENABLED = True  # "Power above ... %" messages in the output
