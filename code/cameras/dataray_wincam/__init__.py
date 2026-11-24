"""DataRay WinCam beam profilers via DataRay's ActiveX control. Settings in settings.py."""

from cameras.dataray_wincam.camera import DATARAY_KEY, DataRayCamera

__all__ = ["DATARAY_KEY", "DataRayCamera"]
