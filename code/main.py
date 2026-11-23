"""Start Camaconda.

Kept tiny on purpose: the fit runs in a worker process that re-imports this file, and the
splash screen should appear before the heavy imports (NumPy, OpenCV, Matplotlib).
"""

import multiprocessing
import sys


def main() -> int:
    from PySide6.QtWidgets import QApplication

    from gui.splash import Splash  # light: Qt only

    app = QApplication(sys.argv)
    splash = Splash()
    splash.step("Loading image processing")
    from gui.main_window import MainWindow

    splash.step("Looking for cameras")
    window = MainWindow()
    app.output_terminal = window.output_terminal
    window.show()
    splash.finish(window)
    return app.exec()


if __name__ == "__main__":
    multiprocessing.freeze_support()
    sys.exit(main())
