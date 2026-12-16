"""DataRay WinCam (WinCamD etc.) beam profiler through DataRay's ActiveX control.

Needs the DataRay software installed. Its ActiveX control (OCX) must have the same bitness
as Python (normally 64-bit). If only the 32-bit control is installed, the dropdown says so:
ask DataRay support for the 64-bit OCX (a 32-bit helper process would be the fallback).
Experimental: written from DataRay's documentation and the msl-equipment project.
"""

PROG_ID = "DATARAYOCX.GetDataCtrl.1"  # COM name of the control
CAMERA_INDEX = 0  # if several DataRay cameras are connected
FULL_SCALE = 4095.0  # 12-bit ADC (WinCamD-LCM); set 16383 for 14-bit models
PIXEL_SIZE_UM = None  # read from the camera when possible
FRAME_TIMEOUT_S = 2.0

# Power warning threshold in camera-scaled percent.
MAX_POWER_ALLOWED_PERCENT = 99.0
POWER_WARNING_ENABLED = True  # red banner, red window and system alert
POWER_MESSAGES_ENABLED = True  # "Power above ... %" messages in the output
