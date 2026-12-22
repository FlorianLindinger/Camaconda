"""Placeholders in the names of saved files."""

from pathlib import Path

import numpy as np
import pytest
import tifffile
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox, QWidget
from src.gui.file_naming import (
    FILE_NAMING,
    expand_save_path,
    file_name_text,
    output_target,
)

from tests.helpers import present, returns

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


@pytest.mark.parametrize(
    ("ending", "late"),
    [
        (".tif", ".tif"),
        (".tif", ".tif.frames.csv"),
        (".csv", ".csv"),
        (".csv", "_stats.csv"),
    ],
)
def test_ask_preserves_late_files(
    qapp: QApplication,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    ending: str,
    late: str,
):
    from src.analysis.processing import PowerScale
    from src.core.saving import RecordingFormat, VideoRecorder
    from src.gui.panels.stability import _save_run

    base = tmp_path / "beam.test"
    companion = ".tif.frames.csv" if ending == ".tif" else "_stats.csv"
    monkeypatch.setattr(
        QFileDialog, "getSaveFileName", returns((str(base) + ending, ""))
    )
    target = present(
        output_target(QWidget(), FILE_NAMING["ask"], base, ending, also=(companion,))
    )
    conflict = tmp_path / ("beam.test" + late)
    if ending == ".tif":
        recorder = VideoRecorder()
        recorder.start(
            target[0],
            RecordingFormat.RAW_TIFF,
            PowerScale(0, 65535),
            30,
            overwrite=target[1],
        )
        frame = np.full((16, 16), 42, dtype=np.uint16)
        recorder.add(frame, None)
        conflict.write_bytes(b"other experiment")
        recorder.stop()
        assert recorder.error is None
        assert recorder.path == tmp_path / "beam.test_0.tif"
        np.testing.assert_array_equal(tifffile.imread(recorder.path), frame)
    else:
        conflict.write_bytes(b"other experiment")
        _save_run(
            target,
            {"t": np.array([0.0, 1.0]), "max": np.array([3.0, 4.0])},
            {"max": "%"},
            0,
            None,
            notify=False,
        )
        assert (
            len((tmp_path / "beam.test_0.csv").read_text(encoding="utf-8").splitlines())
            == 3
        )
    assert conflict.read_bytes() == b"other experiment"
    assert (tmp_path / ("beam.test_0" + companion)).stat().st_size > 0
    assert len(list(tmp_path.iterdir())) == 3


@pytest.mark.parametrize("change", ["none", "main", "companion", "during", "both"])
def test_ask_replaces_only_confirmed_files(
    qapp: QApplication,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    change: str,
):
    from src.gui.panels.stability import _save_run

    base = tmp_path / "beam"
    path = base.with_suffix(".csv")
    stats = tmp_path / "beam_stats.csv"
    path.write_bytes(b"original")
    if change == "both":
        stats.write_bytes(b"original stats")
    monkeypatch.setattr(QFileDialog, "getSaveFileName", returns((str(path), "")))
    monkeypatch.setattr(
        QMessageBox, "question", returns(QMessageBox.StandardButton.Yes)
    )
    target = present(
        output_target(QWidget(), FILE_NAMING["ask"], base, ".csv", also=("_stats.csv",))
    )
    if change == "main":
        path.write_bytes(b"new measurement")
    elif change == "companion":
        stats.write_bytes(b"new statistics")
    elif change == "during":
        replace = Path.replace

        def take_companion(source: Path, destination: Path) -> Path:
            moved = replace(source, destination)
            if source == path:
                stats.write_bytes(b"late statistics")
            return moved

        monkeypatch.setattr(Path, "replace", take_companion)
    before = {p: p.read_bytes() for p in tmp_path.iterdir()}
    _save_run(
        target,
        {"t": np.array([0.0, 1.0]), "max": np.array([3.0, 4.0])},
        {"max": "%"},
        0,
        None,
        notify=False,
    )
    if change in ("none", "both"):
        assert path.read_bytes() != b"original"
        assert stats.read_bytes() != b"original stats"
        assert len(list(tmp_path.iterdir())) == 2
    else:
        assert all(p.read_bytes() == data for p, data in before.items())
        assert (tmp_path / "beam_0.csv").is_file()
        assert (tmp_path / "beam_0_stats.csv").is_file()
        if change == "during":
            assert stats.read_bytes() == b"late statistics"
            assert len(list(tmp_path.iterdir())) == 4
