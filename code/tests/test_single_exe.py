"""What differs in the single .exe: license texts inside, packages installed beside it."""

import ast
import json
import re
import runpy
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any, TypedDict

import pyapp_api
import pytest
from pyapp.DONT_CHANGE.scripts.actions.open_folder import open_folder
from pyapp.DONT_CHANGE.toolkit.testing import run_events_until
from src import config
from src.core import licenses, packages

from tests.helpers import present, records

if TYPE_CHECKING:
    from src.gui.main_window import MainWindow

PYAPP = config.CODE_DIR / "pyapp"


def test_license_text_covers_qt_python_and_the_packages():
    text = licenses.license_text()
    for expected in (
        "Copyright (c) 2026 Florian Lindinger",
        "GNU LESSER GENERAL PUBLIC LICENSE",
        "GNU GENERAL PUBLIC LICENSE",
        "PYTHON SOFTWARE FOUNDATION LICENSE",
        "https://code.qt.io",
        "https://ffmpeg.org/download.html",
        "FFmpeg is redistributed within",  # OpenCV's notice, before the LGPL 2.1
        "Version 2.1, February 1999",
        "Chris Liechti",  # pyserial's wheel has no license file
        "SciPy Developers",  # part of the fit is adapted from SciPy
        "NumPy Developers",  # the years depend on the version
    ):
        assert expected in text, expected
    assert "Qt Commercial License" not in text


def test_citation_names_the_current_release():
    root = PYAPP.parents[1]
    citation = (root / "CITATION.cff").read_text(encoding="utf-8")
    version = present(re.search(r'^version: "(.+)"$', citation, re.MULTILINE))[1]
    date = present(re.search(r'^date-released: "(.+)"$', citation, re.MULTILINE))[1]
    settings = (PYAPP / "developer_settings.py").read_text(encoding="utf-8")
    assert f'\napp_version = "{version}"' in settings
    changelog = (root / "CHANGELOG.md").read_text(encoding="utf-8")
    assert f"\n## {version} - {date}\n" in changelog


def test_license_file_is_temporary(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(licenses, "gettempdir", lambda: str(tmp_path))
    path = licenses.write_license_file()
    assert path.parent == tmp_path
    assert path.read_text(encoding="utf-8") == licenses.license_text()


@pytest.mark.parametrize(
    ("preset", "option"),
    [
        ("custom-pyinstaller-exe", "--recursive-copy-metadata="),
        ("custom-nuitka-exe-console", "--include-distribution-metadata="),
    ],
)
def test_the_build_includes_the_licenses_of_every_package(preset: str, option: str):
    tree = ast.parse((PYAPP / "developer_settings.py").read_text(encoding="utf-8"))
    values = {
        node.targets[0].id: node.value
        for node in tree.body
        if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name)
    }
    listed = str(ast.literal_eval(values["packages"])).splitlines()
    names = {re.split(r"[^\w.-]", line.strip())[0] for line in listed} - {""}
    build = _build_settings(preset)
    included = {
        argument.removeprefix(option)
        for argument in build["extra_args"]
        if argument.startswith(option)
    }
    assert included == names
    for item in build["include_data_files"] + build["include_data_dirs"]:
        assert (config.CODE_DIR / item.split("=")[0]).exists()


def test_the_builds_include_modules_that_are_imported_by_name():
    from src.core.fit_loop import _FIT_FUNCTION

    (release,) = _developer_settings()["github_compilation_preset"]
    assert "nuitka" in release
    for preset, option in (
        (release, "--include-module"),
        ("custom-pyinstaller-exe", "--hidden-import"),
    ):
        arguments = _build_settings(preset)["extra_args"]
        assert f"{option}={_FIT_FUNCTION[0]}" in arguments, preset


def test_the_captures_shortcut_opens_the_folder_the_app_saves_to():
    captures = Path(runpy.run_path(config.__file__)["CAPTURES_DIR"])
    settings = _developer_settings()
    folder = settings["open_folder_path"].replace(
        "{program_name}", settings["program_name"]
    )
    assert Path(open_folder(folder)) == captures


def test_nuitka_build_uses_persistent_data_folders():
    settings = runpy.run_path(config.__file__, init_globals={"__compiled__": object()})
    assert settings["COMPILED"]
    assert settings["CAMERA_DATA_DIR"].parent.name == config.APP_NAME
    assert settings["CAPTURES_DIR"].name == config.APP_NAME


def test_the_exe_installs_packages_and_notifies_with_pyapp(
    window: "MainWindow", monkeypatch: pytest.MonkeyPatch
):
    installed: list[tuple[object, ...]] = []
    notices: list[tuple[object, ...]] = []

    def add_packages(*names: str, permanent: bool = True) -> bool:
        installed.append((names, permanent))
        return True

    monkeypatch.setattr(config, "COMPILED", True)
    monkeypatch.setattr(pyapp_api, "add_packages", add_packages)
    monkeypatch.setattr(pyapp_api, "notify", records(notices))
    assert "Camaconda\\packages" in packages.install_description(("pypylon",))
    results: list[tuple[tuple[str, ...], bool, str]] = []

    def note(names: tuple[str, ...], success: bool, output: str) -> None:
        results.append((names, success, output))

    installer = packages.PackageInstaller()
    installer.finished.connect(note)
    assert installer.install(("pypylon",))
    window.status_reports.notify_camera_run("Camera 1")
    run_events_until(lambda: bool(results and notices))
    assert installed == [(("pypylon",), False)]
    assert results == [(("pypylon",), True, "")]
    assert "Camera 1" in str(notices[0][1])


def test_the_exe_asks_for_a_pylablib_that_has_only_wheels():
    code = (
        "import sys; sys.frozen = True\n"
        "from cameras.pylablib_scientific import PcoCamera\n"
        "print(PcoCamera.pip_requirements[0][1])"
    )
    done = subprocess.run(
        [sys.executable, "-c", code],
        cwd=config.CODE_DIR,
        capture_output=True,
        text=True,
        check=True,
    )
    assert done.stdout.strip().startswith("pylablib-lightweight==")


class _BuildSettings(TypedDict):
    extra_args: list[str]
    include_data_files: list[str]
    include_data_dirs: list[str]


def _developer_settings() -> dict[str, Any]:
    return runpy.run_path(str(PYAPP / "developer_settings.py"))


def _build_settings(preset: str) -> _BuildSettings:
    path = PYAPP / "compilation/modifiable_presets.json"
    presets = json.loads(path.read_text(encoding="utf-8"))
    windows = presets["all-windows-builds"]
    return {
        "extra_args": windows["extra_args"] + presets[preset]["extra_args"],
        "include_data_files": windows["include_data_files"],
        "include_data_dirs": windows["include_data_dirs"],
    }
