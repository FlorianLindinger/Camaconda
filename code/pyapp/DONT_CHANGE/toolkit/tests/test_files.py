"""Saving files: complete or not at all, and never over another file by accident."""

from __future__ import annotations

from pathlib import Path

import pytest

from ..files import SafeFiles, unique_path


def names(folder: Path) -> set[str]:
    return {path.name for path in folder.iterdir()}


def test_a_file_appears_once_it_is_complete(tmp_path: Path):
    target = tmp_path / "new folder" / "scan.csv"
    with SafeFiles(target) as files:
        (draft,) = files.drafts
        assert draft.suffix == ".csv"  # some libraries choose the format by it
        draft.write_text("1,2")
        assert not target.exists()
    assert files.paths == [target] and target.read_text() == "1,2"
    assert names(target.parent) == {"scan.csv"}


def test_an_error_leaves_everything_as_it_was(tmp_path: Path):
    target = tmp_path / "scan.csv"
    target.write_text("old")
    with pytest.raises(RuntimeError, match="full"), SafeFiles(
        target, overwrite=True
    ) as files:
        files.drafts[0].write_text("half")
        raise RuntimeError("disk full")
    assert target.read_text() == "old" and names(tmp_path) == {"scan.csv"}


def test_an_empty_or_missing_file_is_refused(tmp_path: Path):
    paths = tmp_path / "a.csv", tmp_path / "a.png"
    with pytest.raises(OSError, match="Nothing was written for a.png"), SafeFiles(
        *paths
    ) as files:
        files.drafts[0].write_text("data")
    assert not names(tmp_path)


def test_files_that_belong_together_get_the_same_number(tmp_path: Path):
    (tmp_path / "v1.5.png").write_text("other")  # only one of the names is taken
    paths = [tmp_path / name for name in ("v1.5.csv", "v1.5.png", "v1.5_stats.csv")]
    with SafeFiles(*paths) as files:
        for draft in files.drafts:
            draft.write_text("new")
    assert [path.name for path in files.paths] == [
        "v1.5_0.csv",
        "v1.5_0.png",
        "v1.5_0_stats.csv",
    ]
    assert (tmp_path / "v1.5.png").read_text() == "other"
    with pytest.raises(ValueError, match="must start with 'a'"):
        SafeFiles(tmp_path / "a.csv", tmp_path / "b.csv")


def test_a_file_made_meanwhile_is_not_replaced(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    first, second = tmp_path / "scan.csv", tmp_path / "scan.png"
    exists = Path.exists
    hidden = [second]

    def exists_too_late(path: Path) -> bool:
        if path in hidden:
            hidden.remove(path)
            second.write_text("from another program")  # just after the check
            return False
        return exists(path)

    monkeypatch.setattr(Path, "exists", exists_too_late)
    with SafeFiles(first, second) as files:
        for draft in files.drafts:
            draft.write_text("new")
    assert second.read_text() == "from another program"
    assert names(tmp_path) == {"scan.png", "scan_0.csv", "scan_0.png"}


def test_replacing_several_files_works_for_all_or_none(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    paths = tmp_path / "a.csv", tmp_path / "b.csv"
    for path in paths:
        path.write_text("old")
    with SafeFiles(*paths, overwrite=True) as files:
        for draft in files.drafts:
            draft.write_text("new")
    assert [path.read_text() for path in paths] == ["new", "new"]

    replace = Path.replace

    def locked(source: Path, target: Path) -> Path:
        if source.name.endswith(".b.csv") and target == paths[1]:
            raise PermissionError("locked")
        return replace(source, target)

    monkeypatch.setattr(Path, "replace", locked)
    with pytest.raises(PermissionError, match="locked"), SafeFiles(
        *paths, overwrite=True
    ) as files:
        for draft in files.drafts:
            draft.write_text("newer")
    assert [path.read_text() for path in paths] == ["new", "new"]
    assert names(tmp_path) == {"a.csv", "b.csv"}


def test_a_single_file_is_replaced_in_one_step(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    target = tmp_path / "a.csv"
    target.write_text("old")
    replace = Path.replace
    sources: list[Path] = []

    def noted(source: Path, to: Path) -> Path:
        sources.append(source)
        return replace(source, to)

    monkeypatch.setattr(Path, "replace", noted)
    with SafeFiles(target, overwrite=True) as files:
        files.drafts[0].write_text("new")
    assert sources == files.drafts and target.read_text() == "new"
    (tmp_path / "folder").mkdir()
    with pytest.raises(IsADirectoryError), SafeFiles(
        tmp_path / "folder", overwrite=True
    ) as files:
        files.drafts[0].write_text("new")
    assert names(tmp_path) == {"a.csv", "folder"}


def test_unique_path_counts_up(tmp_path: Path):
    path = tmp_path / "scan.csv"
    found: list[str] = []
    for _ in range(3):
        free = unique_path(path)
        free.write_text("x")
        found.append(free.name)
    assert found == ["scan.csv", "scan_0.csv", "scan_1.csv"]
