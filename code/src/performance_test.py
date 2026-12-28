"""Measure how fast Camaconda runs on this computer, with its default settings.

Run it from the ``code`` folder: ``python -m src.performance_test``. The app opens for about
20 seconds without a camera. Advanced → Performance → Performance test does the same
with your settings and your camera's image size.
"""

import argparse
import io
import sys
from collections.abc import Sequence


def main(argv: Sequence[str] | None = None) -> int:
    # GUI imports only here: the fit worker process imports this module too
    import cv2
    from pyapp.DONT_CHANGE.toolkit.log import setup_logging
    from PySide6.QtWidgets import QApplication

    from src.config import OPENCV_THREADS
    from src.gui.main_window import MainWindow
    from src.gui.performance_test import DEFAULT_FPS, DEFAULT_SIZE, PerformanceTest

    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--size",
        default="{}x{}".format(*DEFAULT_SIZE),
        help="image size in pixels (default: %(default)s)",
    )
    parser.add_argument(
        "--bits", type=int, choices=range(8, 17), default=8, metavar="8-16"
    )
    parser.add_argument(
        "--fps",
        type=float,
        default=DEFAULT_FPS,
        help="frames per second of the camera (default: %(default)g)",
    )
    args = parser.parse_args(argv)
    try:
        width, height = (int(side) for side in args.size.lower().split("x"))
    except ValueError:
        parser.error("--size must look like 1920x1200")
    if min(width, height) < 16 or args.fps <= 0:
        parser.error("--size and --fps are too small")

    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")  # also into a file
    setup_logging()
    cv2.setNumThreads(min(OPENCV_THREADS, cv2.getNumberOfCPUs()))
    app = QApplication.instance() or QApplication(sys.argv[:1])
    window = MainWindow(open_profile=lambda: None)  # nothing is loaded or saved
    window.show()
    test = PerformanceTest(
        window, size=(width, height), bits=args.bits, camera_fps=args.fps
    )
    test.line.connect(_print_now)
    test.finished.connect(window.close)
    test.finished.connect(app.quit)
    test.start()
    app.exec()
    return 0 if test.measurements else 1


# --- Private helpers ---


def _print_now(text: str) -> None:
    print(text, flush=True)


if __name__ == "__main__":
    raise SystemExit(main())
