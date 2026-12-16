"""Seek Thermal CompactPRO settings.

The camera is not a webcam: it needs the WinUSB driver (install it once with Zadig for the
device 289D:0011) and ``pip install pyusb libusb`` (libusb brings the DLL pyusb needs).
Protocol from the open-source libseek-thermal project (see README.md).
"""

USB_VENDOR_ID = 0x289D
USB_PRODUCT_ID = (
    0x0011  # CompactPRO (Compact: 0x0010, different frame size, not supported)
)
USB_TIMEOUT_MS = 500

# After the camera's own flat field correction pixels sit around 0x4000 (= 0 %).
ZERO_LEVEL = 0x4000
FULL_SCALE = 0x4000 + 4000  # raw value shown as 100 %; adjust to your scene
PIXEL_SIZE_UM = 12.0
FIX_DEAD_PIXELS = True  # replace the dead pixels the camera shows in its first frame

# Power warning threshold in camera-scaled percent.
MAX_POWER_ALLOWED_PERCENT = 99.0
POWER_WARNING_ENABLED = True  # red banner, red window and system alert
POWER_MESSAGES_ENABLED = True  # "Power above ... %" messages in the output
