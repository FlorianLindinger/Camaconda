"""Placeholders in the names of saved files."""

from pathlib import Path

import pytest
from src.gui.file_naming import expand_save_path, file_name_text

VALUES = {
    "date": "2026-12-17",
    "time": "14-32-05",
    "label": "GaSe",
    "camera": "FLIR Boson",
    "exposure": "12.3ms",
}


@pytest.mark.parametrize(
    ("typed", "with_label", "without"),
    [
        ("snapshot", "GaSe", "snapshot"),
        ("beam", "beam_GaSe", "beam"),
        ("", "GaSe", "capture"),
        ("{date}_{time}_{label}", "2026-12-17_14-32-05_GaSe", "2026-12-17_14-32-05"),
        ("{label}_{exposure}", "GaSe_12.3ms", "12.3ms"),
        ("{label}", "GaSe", "capture"),
        ("{date}/{camera}", "2026-12-17/FLIR Boson_GaSe", "2026-12-17/FLIR Boson"),
        ("{label}/beam", "GaSe/beam", "beam"),
        ("{unknown}", "{unknown}_GaSe", "{unknown}"),
    ],
)
def test_placeholders(tmp_path: Path, typed: str, with_label: str, without: str):
    for label, expected in (("GaSe", with_label), ("", without)):
        values = {**VALUES, "label": label}
        text = f"{tmp_path}/{typed or 'capture'}"
        path = expand_save_path(text, "", values, "snapshot")
        assert path == tmp_path / expected


def test_number_counts_on_from_the_highest_in_the_folder(tmp_path: Path):
    def name(typed: str, label: str = "") -> str:
        values = {**VALUES, "label": label}
        return expand_save_path(str(tmp_path / typed), "", values).name

    assert name("new/beam_{num}") == "beam_001"  # no folder yet
    for file in (
        "beam_001.tif",
        "beam_a 7_004.png.json",
        "beam_b_012_stats.csv",
        "beam_099_0.tif",  # renamed because it was taken
        "2026-12-17_030.tif",
    ):
        (tmp_path / file).touch()
    assert name("beam_{num}") == "beam_002"
    assert name("beam_{label}_{num}") == "beam_013"
    assert name("beam_{label}_{num}", "c") == "beam_c_013"
    assert name("{date}_{num}") == "2026-12-17_031"  # never a part of the date


def test_labels_cannot_leave_the_folder():
    assert file_name_text("..\\a/b:c?") == "_a_b_c_"


def test_number_keeps_dots_in_labels_and_patterns(tmp_path: Path):
    (tmp_path / "GaSe.test_001.tif").touch()
    values = {**VALUES, "label": "GaSe.test"}
    assert (
        expand_save_path(str(tmp_path / "{label}_{num}"), "", values).name
        == "GaSe.test_002"
    )
    assert (
        expand_save_path(
            str(tmp_path / "GaSe.test_{num}"), "", {**values, "label": ""}
        ).name
        == "GaSe.test_002"
    )
