"""PointGrey / FLIR machine vision camera settings."""

# "auto" (PySpin if installed, else FlyCapture2), "pyspin" or "flycapture"
BACKEND = "auto"

DEVICE_NAME_HINTS = ("point grey", "pointgrey", "blackfly", "grasshopper", "chameleon")
SWITCH_OFF_AUTOMATICS = (
    True  # auto exposure, auto gain and gamma off: comparable intensities
)
DEFAULT_GAIN_DB = 0.0  # used until a gain is set in the GUI
FRAME_TIMEOUT_MS = 1000
PIXEL_SIZE_UM = None  # e.g. 3.45 for Sony IMX sensors; None = from the model or the GUI
# Pixel pitch [µm] by the sensor code in the model name (the "23S6" of
# "BFLY-U3-23S6M"), used while PIXEL_SIZE_UM is None. Add your model's data sheet value.
KNOWN_PIXEL_SIZES_UM = {
    "03S2": 7.4,  # Sony ICX424, e.g. BFLY-U3-03S2M
    "04S2": 6.9,  # Sony IMX287, e.g. BFS-U3-04S2M
    "13E4": 5.3,  # Teledyne e2v EV76C560, FL3-U3-13E4M-C
    "13S2": 3.75,  # Sony ICX445, e.g. BFLY-U3-13S2M
    "13Y3": 4.8,  # ON Semi PYTHON 1300, e.g. CM3-U3-13Y3M
    "16S2": 3.45,  # Sony IMX273, e.g. BFS-U3-16S2M
    "23S6": 5.86,  # Sony IMX249/IMX174, e.g. BFLY-U3-23S6M, GS3-U3-23S6M
    "31S4": 3.45,  # Sony IMX265, e.g. BFS-U3-31S4M
    "32S2": 2.5,  # Sony IMX036, FL3-U3-32S2M-CS
    "32S4": 3.45,  # Sony IMX252, e.g. BFS-U3-32S4M
    "41C6": 5.5,  # CMOSIS CMV4000-3E5, GS3-U3-41C6M-C
    "50S5": 3.45,  # Sony IMX264, e.g. BFS-U3-50S5M
    "51S5": 3.45,  # Sony IMX250, e.g. BFS-U3-51S5M
    "70S7": 4.5,  # Sony IMX428, e.g. BFS-U3-70S7M
    "89S6": 3.45,  # Sony IMX255, e.g. BFS-U3-89S6M
    "123S6": 3.45,  # Sony IMX253, e.g. GS3-U3-123S6M
    "200S6": 2.4,  # Sony IMX183, e.g. BFS-U3-200S6M
}

# Power warning threshold in camera-scaled percent.
MAX_POWER_ALLOWED_PERCENT = 99.0
POWER_WARNING_ENABLED = True  # red banner, red window and system alert
POWER_MESSAGES_ENABLED = True  # "Power above ... %" messages in the output
