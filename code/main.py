"""Start Camaconda.

Keep GUI imports inside main() so fit worker processes can import this module.
"""

import multiprocessing
import sys


def main() -> int:
    from gui.main_window import MainWindow
    from PySide6.QtWidgets import QApplication

    app = QApplication(sys.argv)
    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    multiprocessing.freeze_support()
    sys.exit(main())
