"""HIKMICRO pocket thermal cameras (Mini2 family, e.g. Mini2Plus V2) as UVC devices.

Layout of the raw 256 x 392 YUYV frame (from the HT-203U / Mini2 community work, see
README.md): rows 0-191 = 16-bit sensor counts, 192-195 metadata, 196-387 a colored preview.
Not checked with a Mini2Plus V2 yet: if the image looks wrong, adjust the numbers here.
"""

DEVICE_NAME_HINTS = ("hikmicro", "hikcamera", "mini2")
USB_VENDOR_ID = 0x2BDF

SENSOR_WIDTH, SENSOR_HEIGHT = 256, 192
FRAME_HEIGHT = 392  # whole raw frame: sensor rows + metadata + preview
FPS = 25.0
RAW_FIRST_ROW = 0  # first row of the 16-bit sensor counts in the frame

# Sensor counts are not temperatures. Power scale: raw counts shown as 0 % and 100 %
# (adjust after looking at your scene; the background usually sits around ZERO_LEVEL).
ZERO_LEVEL = 0.0
FULL_SCALE = 65535.0
PIXEL_SIZE_UM = 12.0  # check your model's data sheet

# Power warning threshold in camera-scaled percent.
MAX_POWER_ALLOWED_PERCENT = 99.0
POWER_WARNING_ENABLED = True  # red banner, red window and system alert
POWER_MESSAGES_ENABLED = True  # "Power above ... %" messages in the output
