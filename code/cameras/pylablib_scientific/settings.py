"""pylablib camera settings: pip install pylablib, plus each vendor's driver/SDK.

* Thorlabs DCx (DCC1545M, DCC1645C, ...) and IDS uEye: ThorCam or IDS uEye driver.
* Hamamatsu (ORCA, ...): DCAM-API. PCO: pco.sdk. Andor (Zyla, Neo, ...): Andor SDK3.
"""

UC480_BACKEND = "uc480"  # "uc480" for Thorlabs DCx, "ueye" for the IDS uEye driver
UC480_COLOR_MODE = "mono12"  # "mono8", "mono12" or "mono16" if the camera has it

# Raw value shown as 100 %, as a bit depth; None = the maximum of the frame's data type.
BIT_DEPTH = {"uc480": 12, "dcam": None, "pco": None, "andor3": None}
FRAME_TIMEOUT_S = 1.0
PIXEL_SIZE_UM = None  # None = set it in the GUI

# Power warning threshold in camera-scaled percent.
MAX_POWER_ALLOWED_PERCENT = 99.0
POWER_WARNING_ENABLED = True  # red banner, red window and system alert
POWER_MESSAGES_ENABLED = True  # "Power above ... %" messages in the output
