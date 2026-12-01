"""PointGrey / FLIR machine vision camera settings."""

# "auto" (PySpin if installed, else FlyCapture2), "pyspin" or "flycapture"
BACKEND = "auto"

DEVICE_NAME_HINTS = ("point grey", "pointgrey", "blackfly", "grasshopper", "chameleon")
SWITCH_OFF_AUTOMATICS = (
    True  # auto exposure, auto gain and gamma off: comparable intensities
)
PREFER_16_BIT = True  # Mono16 if the camera offers it, else Mono8
DEFAULT_GAIN_DB = 0.0  # used until a gain is set in the GUI
FRAME_TIMEOUT_MS = 1000
PIXEL_SIZE_UM = None  # e.g. 3.45 for Sony IMX sensors; None = set it in the GUI

# Power warning threshold in camera-scaled percent.
MAX_POWER_ALLOWED_PERCENT = 99.0
POWER_WARNING_ENABLED = True
