"""Start Camaconda.

Keep GUI imports inside main() so fit worker processes can import this module.
"""

import multiprocessing
import sys
from pathlib import Path


def main() -> int:
    import cv2
    import pyapp_api
    from pyapp.DONT_CHANGE.toolkit.freeze_recorder import FreezeRecorder
    from pyapp.DONT_CHANGE.toolkit.log import hide_harmless_qt_messages, setup_logging
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication
    from src.config import COMPILED, OPENCV_THREADS
    from src.gui.main_window import MainWindow
    from src.gui.saved_state import prepare_saved_data

    setup_logging()
    hide_harmless_qt_messages()
    cv2.setNumThreads(min(OPENCV_THREADS, cv2.getNumberOfCPUs()))
    app = QApplication(sys.argv)
    # Always dark:
    if hasattr(app.styleHints(), "setColorScheme"):
        app.styleHints().setColorScheme(Qt.ColorScheme.Dark)
    if COMPILED:  # the launcher sets the icon otherwise
        from PySide6.QtGui import QIcon

        app.setWindowIcon(QIcon(str(Path(__file__).with_name("icon.ico"))))
    try:
        message = prepare_saved_data()
    except pyapp_api.UserStateCancelled:
        return 0
    freeze_recorder = FreezeRecorder()
    app.aboutToQuit.connect(freeze_recorder.stop)
    freeze_recorder.start()
    window = MainWindow()
    window.show()
    if message:
        window.status_reports.show_start_message(message)
    return app.exec()


if __name__ == "__main__":
    multiprocessing.freeze_support()
    if len(sys.argv) == 3 and sys.argv[1].endswith("-usb-driver"):
        # started by usb_driver.change_driver() with administrator rights
        from cameras import usb_driver

        if sys.argv[1] in usb_driver.ACTIONS:
            sys.exit(usb_driver.run_as_administrator_part(*sys.argv[1:]))
    sys.exit(main())
