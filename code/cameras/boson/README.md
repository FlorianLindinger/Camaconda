# FLIR Boson

The image needs nothing extra: the Boson is a normal USB video device (16-bit, pre-AGC).
Camera commands go over the Boson's COM port with Camaconda's own small implementation of
FLIR's serial protocol (`control.py`, only needs `pyserial`). No FLIR SDK is needed.

Camaconda uses the commands for:

* the flat field correction (FFC) every `RUN_SELF_CORRECTION_EVERY_S` (`config.py`),
* `MANUAL_FFC` in `settings.py`: `True` stops the camera from running FFC on its own, so no
  FFC (frozen image for a moment, small level jump) interrupts a stability run or a log.
  Camaconda switches the camera back to automatic FFC when it closes it,
* the serial number shown in the terminal and stored in snapshots.

If no Boson answers on the COM port, the image still works and the camera does its own
automatic FFC.

The frame format and function ids are the ones FLIR's SDK uses (also used by the open-source
[flirpy](https://github.com/LJMUAstroecology/flirpy), MIT). The FLIR SDK is not used and not
needed; an old copy in `flir_sdk/` is ignored by git and can be deleted.

Settings: `settings.py`.
