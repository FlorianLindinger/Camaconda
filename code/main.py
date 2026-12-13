"""Start Camaconda.

Keep GUI imports inside main() so fit worker processes can import this module.
"""

import multiprocessing
import sys


def main() -> int:
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication
    from src.core.log import setup_logging
    from src.gui.main_window import MainWindow

    setup_logging()
    app = QApplication(sys.argv)
    # Always dark:
    if hasattr(app.styleHints(), "setColorScheme"):
        app.styleHints().setColorScheme(Qt.ColorScheme.Dark)
    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    multiprocessing.freeze_support()
    sys.exit(main())
