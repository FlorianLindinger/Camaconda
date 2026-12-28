"""The toolkit's ready-made tests of the whole window, and what the start may load."""

import pytest
from pyapp.DONT_CHANGE.toolkit.testing import (
    WINDOW_CHECKS,
    check_lazy_imports,
    check_window,
)
from src.gui.main_window import MainWindow

from tests.helpers import delete_plot_menus

pytestmark = pytest.mark.usefixtures("qapp")


@pytest.mark.parametrize("check", WINDOW_CHECKS)
def test_the_window(check: str):
    check_window(
        lambda open_profile: MainWindow(open_profile=open_profile),
        checks=[check],
        before_delete=delete_plot_menus,
    )


def test_the_window_opens_without_loading_slow_packages():
    slow = ["scipy", "numba", "matplotlib", "OpenGL", "comtypes"]
    check_lazy_imports("src.gui.main_window", slow)
