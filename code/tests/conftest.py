"""Shared test setup: make the app importable and run Qt without a screen."""

import os
import sys
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    from PySide6.QtWidgets import QApplication

CODE_DIR = Path(__file__).resolve().parents[1]
if str(CODE_DIR) not in sys.path:
    sys.path.insert(0, str(CODE_DIR))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from src.core.log import setup_logging

setup_logging()  # messages reach stdout, where tests read them with capsys


@pytest.fixture(autouse=True)
def _data_in_a_temporary_folder(
    tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Keep tests out of the user's Documents folder."""
    from src import config

    folder = tmp_path_factory.mktemp("data")
    monkeypatch.setattr(config, "CAPTURES_DIR", folder)
    monkeypatch.setattr(config, "DATA_DIR", folder)
    monkeypatch.setattr(config, "CAMERA_DATA_DIR", folder / "cameras")


@pytest.fixture(scope="session")
def qapp() -> "QApplication":
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance()
    return app if isinstance(app, QApplication) else QApplication([])
