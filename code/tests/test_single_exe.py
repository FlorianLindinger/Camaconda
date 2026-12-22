"""What differs in the single .exe: license texts inside, no package installs."""

import ast
import json
import re
import runpy
from pathlib import Path
from typing import TypedDict

import pytest
from PySide6.QtWidgets import QApplication
from src import config
from src.core import licenses, packages

from tests.helpers import present

PYAPP = config.CODE_DIR / "pyapp"


def test_license_text_covers_qt_python_and_the_packages():
    text = licenses.license_text()
    for expected in (
        "Copyright (c) 2026 Florian Lindinger",
        "GNU LESSER GENERAL PUBLIC LICENSE",
        "GNU GENERAL PUBLIC LICENSE",
        "PYTHON SOFTWARE FOUNDATION LICENSE",
        "Chris Liechti",  # pyserial's wheel has no license file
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


def test_license_file_is_saved_with_the_local_data(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    path = licenses.write_license_file()
    assert path.parent == tmp_path / "data"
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


def test_the_build_includes_modules_that_are_imported_by_name():
    from src.core.fit_loop import _FIT_FUNCTION

    build = _build_settings("custom-pyinstaller-exe")
    assert f"--hidden-import={_FIT_FUNCTION[0]}" in build["extra_args"]


def test_the_captures_shortcut_opens_the_folder_the_app_saves_to():
    settings = runpy.run_path(str(PYAPP / "developer_settings.py"))
    captures = Path(runpy.run_path(config.__file__)["CAPTURES_DIR"])
    assert Path(settings["open_folder_path"]) == captures


def test_nuitka_build_uses_persistent_data_folders():
    settings = runpy.run_path(config.__file__, init_globals={"__compiled__": object()})
    assert settings["COMPILED"]
    assert settings["OLD_DATA_DIR"].name == config.APP_NAME
    assert settings["CAMERA_DATA_DIR"].parent.name == config.APP_NAME
    assert settings["CAPTURES_DIR"].name == config.APP_NAME


def test_the_exe_explains_why_it_cannot_install_packages(
    qapp: QApplication, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(config, "COMPILED", True)
    results: list[tuple[tuple[str, ...], bool, str]] = []

    def note(names: tuple[str, ...], success: bool, output: str) -> None:
        results.append((names, success, output))

    installer = packages.PackageInstaller()
    installer.finished.connect(note)
    assert installer.install(("pypylon",))
    for _ in range(100):
        if results:
            break
        qapp.processEvents()
    assert results == [(("pypylon",), False, packages.COMPILED_INSTALL_TEXT)]


class _BuildSettings(TypedDict):
    extra_args: list[str]
    include_data_files: list[str]
    include_data_dirs: list[str]


def _build_settings(preset: str) -> _BuildSettings:
    path = PYAPP / "compilation/modifiable_presets.json"
    presets = json.loads(path.read_text(encoding="utf-8"))
    windows = presets["all-windows-builds"]
    return {
        "extra_args": windows["extra_args"] + presets[preset]["extra_args"],
        "include_data_files": windows["include_data_files"],
        "include_data_dirs": windows["include_data_dirs"],
    }
