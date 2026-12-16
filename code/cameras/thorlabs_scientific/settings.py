"""Thorlabs scientific camera settings.

Needs ThorCam (or the Scientific Camera SDK) and its Python package
``thorlabs_tsi_sdk`` (pip install the .zip from the SDK's Python folder). The SDK's native
DLLs must be findable: set DLL_DIR to the SDK's "Native Toolkit/dlls/Native_64_lib"
folder if Windows doesn't find them on its own.
"""

DLL_DIR = None  # e.g. r"C:\Program Files\Thorlabs\Scientific Imaging\ThorCam"
FRAME_TIMEOUT_MS = 1000

# Power warning threshold in camera-scaled percent.
MAX_POWER_ALLOWED_PERCENT = 99.0
POWER_WARNING_ENABLED = True  # red banner, red window and system alert
POWER_MESSAGES_ENABLED = True  # "Power above ... %" messages in the output
