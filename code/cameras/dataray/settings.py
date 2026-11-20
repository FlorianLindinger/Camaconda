"""DataRay WinCam (WinCamD etc.) beam profiler through DataRay's ActiveX control.

Needs the DataRay software installed. Its ActiveX control (OCX) is 32-bit by default and
can't be loaded by 64-bit Python: ask DataRay support for the 64-bit OCX.
Experimental: written from DataRay's documentation and the msl-equipment project.
"""

PROG_ID = "DATARAYOCX.GetDataCtrl.1"  # COM name of the control
CAMERA_INDEX = 0  # if several DataRay cameras are connected
FULL_SCALE = 4095.0  # 12-bit ADC (WinCamD-LCM); set 16383 for 14-bit models
PIXEL_SIZE_UM = None  # read from the camera when possible
FRAME_TIMEOUT_S = 2.0
