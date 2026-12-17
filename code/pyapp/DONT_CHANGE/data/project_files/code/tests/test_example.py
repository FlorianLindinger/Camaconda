"""Example tests of the app. Run them with run_all_tests.cmd in this folder.

How a test works:
- A test is a method whose name starts with test_, in a class based on unittest.TestCase,
  in a file named test_*.py. They are found automatically.
- Each test calls your code, then checks the result with self.assert...(). A failed check
  stops that test and names the line and both values, e.g. "AssertionError: 2.5 != 3".
- Test plain logic (calculations, parsing, file handling), not the window: keep that
  logic in functions and import them here.

Import your own modules as main.py does, e.g. `from mypackage.calc import average`, but
avoid importing a script that starts the app when imported. pytest, if added with
add_packages, runs these tests too. They also run on GitHub with "checks" in
github_actions, and before each push with "tests" in git_hooks (both in
pyapp/developer_settings.py).
"""

import os
import py_compile
import unittest
from pathlib import Path

import pyapp_api

CODE = Path(__file__).resolve().parents[1]  # the code folder


def average(numbers: list[float]) -> float:
    """A placeholder for your own code, which would live in the app and be imported."""
    if not numbers:
        raise ValueError("average() needs at least one number")
    return sum(numbers) / len(numbers)


class AverageTests(unittest.TestCase):
    """Tests of average(): replace them with tests of your own code."""

    def test_smoke_average_of_three_numbers(self) -> None:
        result = average([1, 2, 6])  # 1. call your code
        self.assertEqual(result, 3)  # 2. check the result

    def test_average_of_one_number_is_that_number(self) -> None:
        self.assertEqual(average([4.5]), 4.5)

    def test_an_empty_list_is_an_error(self) -> None:
        # assertRaises checks that the code inside the "with" block raises this error.
        with self.assertRaises(ValueError):
            average([])


class LauncherTests(unittest.TestCase):
    """pyapp_api works without the launcher too: its functions then do nothing."""

    def test_notify_does_nothing_without_the_launcher(self) -> None:
        # Tests run without the launcher, so no notification appears and notify returns False.
        self.assertFalse(pyapp_api.notify("Title", "Text"))


class SafetyNetTests(unittest.TestCase):
    """Checks that apply to every app; you don't need to understand how they work."""

    def test_every_python_file_compiles(self) -> None:
        """Find syntax errors also in files that a quick start never imports.

        Compiling only reads each file; it runs nothing.
        """
        for folder, subfolders, files in os.walk(CODE):
            if Path(folder) == CODE:
                # code/pyapp is the launcher and its environment, not the app: never
                # enter it. A folder named pyapp deeper in the app is still checked.
                subfolders[:] = [name for name in subfolders if name != "pyapp"]
            for name in files:
                if name.endswith(".py"):
                    path = Path(folder) / name
                    with self.subTest(file=str(path.relative_to(CODE))):
                        py_compile.compile(str(path), doraise=True)


if __name__ == "__main__":
    unittest.main()
