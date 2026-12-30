"""IDS cameras through the IDS peak GenICam SDK (ids_peak). Untested on hardware.

Older uEye cameras (uEye driver, not peak) go through pylablib_scientific instead.
"""

from typing import Any

import numpy as np

from cameras.base import register_camera, try_call
from cameras.ids_industrial import settings
from cameras.sdk_camera import SdkCamera

IDS_PREFIX = "idspeak:"


@register_camera
class IdsPeakCamera(SdkCamera):
    """IDS peak camera; gain is the camera's linear factor (1 = no gain)."""

    type_name = "IDS peak"
    sdk_module = "ids_peak"
    pip_requirements = (
        ("ids_peak", "ids-peak==1.17.0"),
        ("ids_peak_ipl", "ids-peak-ipl==1.18.0.1"),
    )
    install_hint = "IDS peak + pip install ids_peak ids_peak_ipl"
    usb_vendor_ids = (0x1409,)
    setup_url = "https://en.ids-imaging.com/download-peak.html"
    setup_steps = "Install IDS peak (it brings the camera driver)."
    key_prefix = IDS_PREFIX
    gain_unit = "×"
    pixel_size_um = settings.PIXEL_SIZE_UM
    max_power_allowed_percent = settings.MAX_POWER_ALLOWED_PERCENT
    power_warning_enabled = settings.POWER_WARNING_ENABLED
    power_messages_enabled = settings.POWER_MESSAGES_ENABLED

    def __init__(self, serial: str = ""):
        super().__init__(serial)
        self._device: Any = None  # SDK object: the SDK has no type information
        self._nodes: Any = None
        self._stream: Any = None
        self._library_open = False

    @classmethod
    def _find_cameras(cls):
        from ids_peak import ids_peak

        ids_peak.Library.Initialize()
        try:
            manager = ids_peak.DeviceManager.Instance()
            manager.Update()
            return [(d.SerialNumber(), d.ModelName()) for d in manager.Devices()]
        finally:
            ids_peak.Library.Close()

    def open(self) -> None:
        self._require_sdk()
        from ids_peak import ids_peak

        ids_peak.Library.Initialize()
        self._library_open = True
        manager = ids_peak.DeviceManager.Instance()
        manager.Update()
        found = [d for d in manager.Devices() if d.SerialNumber() == self.serial]
        if not found:
            raise ConnectionError(f"no IDS peak camera with serial {self.serial} found")
        self.model = str(try_call(found[0].ModelName, ""))
        self._device = found[0].OpenDevice(ids_peak.DeviceAccessType_Control)
        nodes = self._device.RemoteDevice().NodeMaps()[0]
        self._nodes = nodes
        pixel_format = nodes.FindNode("PixelFormat")
        available = [
            entry.SymbolicValue()
            for entry in try_call(pixel_format.Entries, [])
            if try_call(
                lambda entry=entry: (
                    entry.AccessStatus()
                    not in (
                        ids_peak.NodeAccessStatus_NotAvailable,
                        ids_peak.NodeAccessStatus_NotImplemented,
                    )
                ),
                False,
            )
        ]
        self._set_mono_format(available, pixel_format.SetCurrentEntry)
        if settings.SWITCH_OFF_AUTOMATICS:
            try_call(lambda: nodes.FindNode("ExposureAuto").SetCurrentEntry("Off"))
            try_call(lambda: nodes.FindNode("GainAuto").SetCurrentEntry("Off"))
        exposure = nodes.FindNode("ExposureTime")
        self._exposure_limits = try_call(
            lambda: (float(exposure.Minimum()), float(exposure.Maximum()))
        )
        gain = try_call(lambda: nodes.FindNode("Gain"))
        if gain is not None:
            self._gain_limits = try_call(
                lambda: (float(gain.Minimum()), float(gain.Maximum()))
            )
        self._read_pixel_size(lambda name: nodes.FindNode(name).Value())
        stream = self._device.DataStreams()[0].OpenDataStream()
        self._stream = stream
        payload = nodes.FindNode("PayloadSize").Value()
        for _ in range(max(stream.NumBuffersAnnouncedMinRequired(), 3)):
            stream.QueueBuffer(stream.AllocAndAnnounceBuffer(payload))
        try_call(lambda: nodes.FindNode("TLParamsLocked").SetValue(1))
        stream.StartAcquisition()
        nodes.FindNode("AcquisitionStart").Execute()

    def read(self) -> np.ndarray | None:
        stream = self._stream
        if stream is None:
            return None
        buffer = try_call(
            lambda: stream.WaitForFinishedBuffer(settings.FRAME_TIMEOUT_MS)
        )
        if buffer is None:
            return None
        try:
            from ids_peak import ids_peak_ipl_extension

            image = ids_peak_ipl_extension.BufferToImage(buffer)
            height, width = int(image.Height()), int(image.Width())
            raw = np.array(image.get_numpy_1D(), dtype=np.uint8, copy=True)
            # unpacked mono formats: 1 byte (Mono8) or 2 bytes (Mono10/12/16) per pixel
            dtype = np.uint8 if raw.size == height * width else np.dtype("<u2")
            return raw.view(dtype)[: height * width].reshape(height, width)
        finally:
            try_call(lambda: stream.QueueBuffer(buffer))

    def set_exposure(self, value: float) -> None:
        if self._nodes is not None:
            self._nodes.FindNode("ExposureTime").SetValue(float(value))

    def set_gain(self, value: float) -> None:
        if self._nodes is not None:
            self._nodes.FindNode("Gain").SetValue(float(value))

    def close(self) -> None:
        nodes, stream = self._nodes, self._stream
        self._nodes = self._stream = self._device = None
        if not self._library_open:
            return
        self._library_open = False
        from ids_peak import ids_peak

        if nodes is not None:
            try_call(lambda: nodes.FindNode("AcquisitionStop").Execute())
        if stream is not None:
            try_call(stream.KillWait)
            try_call(
                lambda: stream.StopAcquisition(ids_peak.AcquisitionStopMode_Default)
            )
            try_call(lambda: stream.Flush(ids_peak.DataStreamFlushMode_DiscardAll))
            for buffer in try_call(stream.AnnouncedBuffers, []):
                try_call(lambda buffer=buffer: stream.RevokeBuffer(buffer))
        if nodes is not None:
            try_call(lambda: nodes.FindNode("TLParamsLocked").SetValue(0))
        try_call(ids_peak.Library.Close)
