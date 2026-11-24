"""FLIR Boson camera commands over its serial port (no FLIR SDK needed).

The Boson speaks FLIR's FSLP framing on the COM port (921600 baud):

    0x8E | channel 0 | sequence (u32) | function id (u32) | 0xFFFFFFFF or return code (u32)
         | payload | CRC-16 (CCITT, start 0x1D0F, over channel..payload) | 0xAE

Everything between the start (0x8E) and end (0xAE) bytes is escaped: 0x8E, 0x9E and 0xAE
become 0x9E followed by 0x81, 0x91 or 0xA1. All numbers are big-endian. The function ids
are the same as in the open-source flirpy library (MIT, github.com/LJMUAstroecology/flirpy).
"""

import binascii
import struct
import time

import serial

BAUD_RATE = 921600

# function ids
GET_CAMERA_SERIAL = 0x00050002
RUN_FFC = 0x00050007
SET_FFC_MODE = 0x00050012
GET_FFC_MODE = 0x00050013
GET_FPA_TEMPERATURE = 0x00050030

FFC_MANUAL = 0
FFC_AUTO = 1


class BosonError(RuntimeError):
    """The camera answered with an error code, or not at all."""


class BosonControl:
    """Commands for one Boson. ``open`` raises ``serial.SerialException`` if the port is
    busy or missing; commands raise ``BosonError`` if the camera doesn't answer."""

    def __init__(self, port: str, timeout_s: float = 1.0):
        self.port = port
        self.timeout_s = timeout_s
        self._serial: serial.Serial | None = None
        self._sequence = 0

    def open(self) -> None:
        self._serial = serial.Serial(self.port, BAUD_RATE, timeout=self.timeout_s)

    def close(self) -> None:
        if self._serial is not None:
            self._serial.close()
        self._serial = None

    def camera_serial(self) -> int:
        return struct.unpack(">I", self.command(GET_CAMERA_SERIAL)[:4])[0]

    def run_ffc(self) -> None:
        """Flat field correction now (the shutter closes for a moment)."""
        self.command(RUN_FFC)

    def set_ffc_auto(self, auto: bool) -> None:
        """Auto: the camera runs FFC itself (time/temperature). Manual: only on request."""
        self.command(SET_FFC_MODE, struct.pack(">I", FFC_AUTO if auto else FFC_MANUAL))

    def ffc_is_auto(self) -> bool:
        return struct.unpack(">I", self.command(GET_FFC_MODE)[:4])[0] == FFC_AUTO

    def fpa_temperature_c(self) -> float:
        """Sensor temperature in °C."""
        return struct.unpack(">H", self.command(GET_FPA_TEMPERATURE)[:2])[0] / 10.0

    def command(self, function_id: int, payload: bytes = b"") -> bytes:
        """Send one command and return the payload of the answer."""
        port = self._serial
        if port is None:
            raise BosonError("the COM port is not open")
        self._sequence = (self._sequence + 1) & 0xFFFFFFFF
        port.reset_input_buffer()
        port.write(encode_frame(self._sequence, function_id, payload))
        sequence, answered_id, return_code, data = decode_frame(self._read_frame(port))
        if sequence != self._sequence or answered_id != function_id:
            raise BosonError("the answer belongs to another command")
        if return_code != 0:
            raise BosonError(f"camera error code 0x{return_code:04X}")
        return data

    def _read_frame(self, port: serial.Serial) -> bytes:
        deadline = time.monotonic() + self.timeout_s
        frame = bytearray()
        while time.monotonic() < deadline:
            byte = port.read(1)
            if not byte:
                continue
            if byte[0] == START:
                frame = bytearray(byte)
            elif frame:
                frame += byte
                if byte[0] == END:
                    return bytes(frame)
        raise BosonError(f"no answer from a Boson on {self.port}")


def encode_frame(sequence: int, function_id: int, payload: bytes = b"") -> bytes:
    body = struct.pack(">BIII", 0, sequence, function_id, 0xFFFFFFFF) + payload
    body += struct.pack(">H", _crc(body))
    return bytes([START]) + _escape(body) + bytes([END])


def decode_frame(frame: bytes) -> tuple[int, int, int, bytes]:
    """(sequence, function id, return code, payload) of a received frame."""
    if len(frame) < 2 or frame[0] != START or frame[-1] != END:
        raise BosonError("broken answer (frame markers missing)")
    body = _unescape(frame[1:-1])
    if len(body) < 15:
        raise BosonError("broken answer (too short)")
    if struct.unpack(">H", body[-2:])[0] != _crc(body[:-2]):
        raise BosonError("broken answer (checksum)")
    _channel, sequence, function_id, return_code = struct.unpack(">BIII", body[:13])
    return sequence, function_id, return_code, body[13:-2]


# --- Private helpers ---

START, ESCAPE, END = 0x8E, 0x9E, 0xAE
_ESCAPED = {START: 0x81, ESCAPE: 0x91, END: 0xA1}
_UNESCAPED = {value: key for key, value in _ESCAPED.items()}


def _crc(data: bytes) -> int:
    return binascii.crc_hqx(data, 0x1D0F)


def _escape(data: bytes) -> bytes:
    out = bytearray()
    for byte in data:
        if byte in _ESCAPED:
            out += bytes([ESCAPE, _ESCAPED[byte]])
        else:
            out.append(byte)
    return bytes(out)


def _unescape(data: bytes) -> bytes:
    out = bytearray()
    escaped = False
    for byte in data:
        if escaped:
            if byte not in _UNESCAPED:
                raise BosonError("broken answer (bad escape)")
            out.append(_UNESCAPED[byte])
            escaped = False
        elif byte == ESCAPE:
            escaped = True
        else:
            out.append(byte)
    return bytes(out)
