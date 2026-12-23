"""Discover and stream from a selected Aravis camera without changing its settings.

Run it from the ``code`` folder: ``python -m cameras.aravis.check --list``. The README of
the ``cameras`` folder describes the steps.
"""

import argparse
import sys
import time
from contextlib import closing

from cameras.aravis.native import AravisError, Capture, runtime


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--simulate", action="store_true", help="Use the Aravis in-process fake camera."
    )
    parser.add_argument(
        "--list", action="store_true", help="List cameras without opening one."
    )
    parser.add_argument(
        "--device", help="Exact device ID or serial number from --list."
    )
    parser.add_argument(
        "--frames", type=int, default=30, help="Number of good frames to read."
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=10.0,
        help="Total streaming timeout in seconds.",
    )
    args = parser.parse_args()
    if args.frames < 1 or not 0 < args.timeout < float("inf"):
        parser.error("--frames and --timeout must be positive")

    try:
        api = runtime()
        print(f"Aravis runtime: {api.path}")
        if args.simulate:
            api.lib.arv_enable_interface(b"Fake")
        devices = [
            device
            for device in api.discover(network=True)
            if (device.protocol == "Fake") == args.simulate
        ]
        for device in devices:
            print(
                f"{device.id} | {device.vendor} {device.model} | serial {device.serial} | {device.protocol}"
            )
        if not devices:
            raise AravisError(
                "No Aravis cameras found. Check the network or USB driver binding."
            )
        if args.list:
            return 0
        matches = [
            device
            for device in devices
            if args.device is None or args.device in (device.id, device.serial)
        ]
        if len(matches) != 1:
            raise AravisError(
                "Select exactly one camera with --device. Use --list to see its ID."
            )
        with closing(Capture(api, matches[0])) as capture:
            print("Pixel formats:", ", ".join(api.formats(capture.camera)))
            pixel_format = api.checked(
                api.lib.arv_camera_get_pixel_format_as_string, capture.camera
            )
            print(
                "Current format:", pixel_format.decode() if pixel_format else "unknown"
            )
            capture.start()
            return _sample(capture, args.frames, args.timeout)
    except AravisError as error:
        print(f"Aravis test failed: {error}", file=sys.stderr)
        return 1


# --- Private helpers ---


def _sample(capture: Capture, frames: int, timeout: float) -> int:
    start = time.perf_counter()
    first_time = last_time = None
    good = 0
    failed = 0
    while good < frames:
        remaining = start + timeout - time.perf_counter()
        if remaining <= 0:
            break
        frame = capture.read(min(500_000, max(1, round(remaining * 1_000_000))))
        if frame is None:
            failed += 1
            continue
        last_time = time.perf_counter()
        if first_time is None:
            first_time = last_time
            height, width = frame.shape
            print(
                f"First frame: {width} x {height}, {frame.dtype}, range {frame.min()} to {frame.max()}"
            )
        good += 1
    print(f"Received {good}/{frames} good frames, {failed} unsuccessful reads.")
    if first_time is not None and last_time is not None and last_time > first_time:
        print(f"Measured rate: {(good - 1) / (last_time - first_time):.2f} FPS")
    if good != frames:
        print(
            "Check whether the camera is waiting for an external trigger or has a long exposure."
        )
    return int(good != frames)


if __name__ == "__main__":
    raise SystemExit(main())
