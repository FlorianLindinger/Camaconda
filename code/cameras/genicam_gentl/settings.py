"""GenICam (GenTL) settings: pip install harvesters, plus a GenTL producer.

Every machine-vision SDK installs a GenTL producer (a .cti file), e.g. Basler pylon,
IDS peak, Allied Vision Vimba X, FLIR Spinnaker, Baumer, JAI, Teledyne/Dalsa, Matrix Vision
mvGenTL. Their installers usually add its folder to GENICAM_GENTL64_PATH, which is searched
automatically; list extra .cti files here.
"""

CTI_FILES: tuple[str, ...] = ()  # e.g. (r"C:\Program Files\...\ProducerU3V.cti",)
SWITCH_OFF_AUTOMATICS = True  # auto exposure and auto gain off: comparable intensities
PREFER_DEEPEST_MONO = True  # Mono12/Mono10 if offered, else Mono8
FRAME_TIMEOUT_S = 1.0
PIXEL_SIZE_UM = None  # None = set it in the GUI

# Power warning threshold in camera-scaled percent.
MAX_POWER_ALLOWED_PERCENT = 99.0
POWER_WARNING_ENABLED = True  # red banner, red window and system alert
POWER_MESSAGES_ENABLED = True  # "Power above ... %" messages in the output
