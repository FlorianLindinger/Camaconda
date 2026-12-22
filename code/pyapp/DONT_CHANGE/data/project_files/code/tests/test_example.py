"""Example tests of the app. Run them with run_all_tests.cmd in this folder.

How a test works:
- A test is a method whose name starts with test_, in a class based on unittest.TestCase,
  in a file named test_*.py. They are found automatically.
- Each test calls your code, then checks the result with self.assert...(). A failed check
  stops that test and names the line and both values, e.g. "AssertionError: 2.5 != 3".
- Test plain logic (calculations, parsing, file handling), not the window: keep that
  logic in functions and import them here.

Import your own modules as main.py does, e.g. `from mypackage.calc import average`, but
avoid importing a script that starts the app when imported. pytest also runs
these tests if installed. Use "checks-main" or "checks-all" in
github_actions for CI. For a quick local check, run dev run-tests --suite smoke.
Use test_smoke_ for fast checks of real app behavior. See pyapp/README.md for test_runs.
"""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import pyapp_api

CODE = Path(__file__).resolve().parents[1]  # the code folder

# True also starts the app for START_SECONDS and fails if it ends with an error. Off by
# default: the test really runs main.py, so it opens windows, uses devices and changes
# files as the app does. GitHub runs it too, where no devices are connected.
TEST_APP_START = False
START_SECONDS = 5


def average(numbers: list[float]) -> float:
    """A placeholder for your own code, which would live in the app and be imported."""
    if not numbers:
        raise ValueError("average() needs at least one number")
    return sum(numbers) / len(numbers)


def save_settings(path: Path, settings: dict[str, object]) -> None:
    """A second placeholder: code that writes a file."""
    path.write_text(json.dumps(settings), encoding="utf-8")


def load_settings(path: Path) -> dict[str, object]:
    """The saved settings; none if the file is missing or damaged."""
    try:
        settings = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return settings if isinstance(settings, dict) else {}


class AverageTests(unittest.TestCase):
    """Tests of average(): replace them with tests of your own code."""

    def test_average_of_three_numbers(self) -> None:
        result = average([1, 2, 6])  # 1. call your code
        self.assertEqual(result, 3)  # 2. check the result

    def test_average_of_one_number_is_that_number(self) -> None:
        self.assertEqual(average([4.5]), 4.5)

    def test_an_empty_list_is_an_error(self) -> None:
        # assertRaises checks that the code inside the "with" block raises this error.
        with self.assertRaises(ValueError):
            average([])


class SettingsFileTests(unittest.TestCase):
    """Tests that write files: in a temporary folder, never next to the app's real files."""

    def setUp(self) -> None:
        # setUp runs before each test; addCleanup deletes the folder after it.
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "settings.json"

    def test_settings_survive_a_restart(self) -> None:
        settings: dict[str, object] = {"name": "Zoë", "volume": 0.5}
        save_settings(self.path, settings)
        self.assertEqual(load_settings(self.path), settings)

    def test_a_missing_or_damaged_file_gives_no_settings(self) -> None:
        self.assertEqual(load_settings(self.path), {})
        self.path.write_text('{"name": ', encoding="utf-8")
        self.assertEqual(load_settings(self.path), {})


class LauncherTests(unittest.TestCase):
    """Check notification behavior outside the launcher."""

    def test_notify_does_nothing_without_the_launcher(self) -> None:
        # Tests run without the launcher, so no notification appears and notify returns False.
        self.assertFalse(pyapp_api.notify("Title", "Text"))


class SafetyNetTests(unittest.TestCase):
    """Checks that apply to every app; you don't need to understand how they work."""

    def test_smoke_every_python_file_compiles(self) -> None:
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
                        compile(path.read_bytes(), str(path), "exec", dont_inherit=True)

    @unittest.skipUnless(
        TEST_APP_START,
        "TEST_APP_START is off because starting the real app can open windows, access devices and change files.",
    )
    def test_app_starts_without_an_error(self) -> None:
        """Find errors that appear only when the app runs, such as a missing package."""
        command = [sys.executable, str(CODE / "main.py")]
        with (
            tempfile.TemporaryFile() as output,
            subprocess.Popen(
                command,
                cwd=CODE,
                stdin=subprocess.PIPE,  # an app that asks for input waits
                stdout=output,
                stderr=subprocess.STDOUT,
            ) as app,
        ):
            try:
                exit_code = app.wait(START_SECONDS)
            except subprocess.TimeoutExpired:
                app.kill()  # still running: it started
                return
            output.seek(0)
            text = output.read().decode(errors="replace")
        self.assertEqual(exit_code, 0, f"The app ended with an error:\n{text}")


if __name__ == "__main__":
    unittest.main()
