# FLIR Boson

The image works without anything extra: the Boson is a normal USB video device (16-bit,
pre-AGC). Camera commands over the COM port need FLIR's Boson SDK. Camaconda uses them for
the background self-correction (FFC, every `RUN_SELF_CORRECTION_EVERY_S`) and to show the
serial number. Without the SDK the Boson still does its own automatic FFC.

## Installing the SDK

FLIR's licence does not allow passing the SDK on, so it is not part of this repository.

1. Download the "Boson SDK" from FLIR (Teledyne FLIR, Boson product page, *Software*).
2. Copy the SDK's Python files into `code/cameras/boson/flir_sdk/`, so that
   `code/cameras/boson/flir_sdk/ClientFiles_Python/Client_API.py` exists
   (also `CommunicationFiles/` and `FSLP_Files/`).
3. Restart Camaconda. The terminal shows the serial number when it connects.

## Licence notes (not legal advice)

The SDK licence lets developers use it internally to build applications for FLIR devices
and distribute those applications. It forbids giving the SDK itself to third parties, and it
forbids applications built with the SDK that "contain functionality that could be used with
non-FLIR thermal imaging products". Camaconda also supports non-FLIR thermal cameras
(HIKMICRO, Seek), so don't distribute a copy of Camaconda that includes the SDK.

Settings: `settings.py`.
