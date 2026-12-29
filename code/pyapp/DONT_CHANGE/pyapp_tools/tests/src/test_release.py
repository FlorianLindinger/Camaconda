"""tools/release: version numbers, the changelog and the zip."""

from __future__ import annotations

import contextlib
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from project_location import DONT_CHANGE

with mock.patch.object(sys, "path", [str(DONT_CHANGE / "pyapp_tools" / "src"), *sys.path]):
    import release
    import test_company_windows  # noqa: F401 - test_clean_windows imports it later, without this path

CHANGELOG = "# Log\n\n## unreleased\n\n- A change.\n\n## 1.2.3 - 2026-01-01\n\n- Old.\n"


class VersionTests(unittest.TestCase):
    def test_bumps(self):
        self.assertEqual(release.next_version("1.2.3", "patch"), "1.2.4")
        self.assertEqual(release.next_version("1.2.3", "minor"), "1.3.0")
        self.assertEqual(release.next_version("1.2.3", "major"), "2.0.0")
        self.assertEqual(release.next_version("1.2.3", "4.5.6"), "4.5.6")

    def test_nonsense_is_refused(self):
        with self.assertRaises(RuntimeError):
            release.next_version("1.2.3", "1.2")

    def test_old_or_repeated_versions_are_refused(self):
        with self.assertRaises(RuntimeError):
            release.check_version_is_new("1.2.3", "1.2.2", CHANGELOG)
        with self.assertRaises(RuntimeError):
            release.check_version_is_new("1.2.3", "1.2.3", CHANGELOG)
        release.check_version_is_new("1.2.3", "1.2.4", CHANGELOG)

    def test_only_the_version_line_changes(self):
        text = 'A = "1"\nLAUNCHER_VERSION = "1.2.3"\nB = "1.2.3"\n'
        self.assertEqual(release.with_version(text, "2.0.0"), 'A = "1"\nLAUNCHER_VERSION = "2.0.0"\nB = "1.2.3"\n')


class ChangelogTests(unittest.TestCase):
    def test_notes_are_required(self):
        self.assertEqual(release.unreleased_notes(CHANGELOG), "- A change.")
        with self.assertRaises(RuntimeError):
            release.unreleased_notes("## unreleased\n\n## 1.2.3 - 2026-01-01\n")
        with self.assertRaises(RuntimeError):
            release.unreleased_notes("## 1.2.3 - 2026-01-01\n")

    def test_subheadings_belong_to_the_notes(self):
        self.assertIn("Fixes", release.unreleased_notes("## unreleased\n\n### Fixes\n\n- x\n"))

    def test_the_section_gets_its_version_and_a_new_one_starts(self):
        result = release.with_released_changelog(CHANGELOG, "1.2.4", "2026-02-02")
        self.assertTrue(result.startswith("# Log\n\n## unreleased\n\n## 1.2.4 - 2026-02-02\n\n- A change.\n"))
        with self.assertRaises(RuntimeError):
            release.unreleased_notes(result)

    def test_an_unreleased_section_can_already_name_its_version(self):
        text = "## 0.0.1 - unreleased\n\n- x\n"
        self.assertEqual(release.unreleased_notes(text), "- x")
        self.assertIn("## 0.0.2 - 2026-02-02", release.with_released_changelog(text, "0.0.2", "2026-02-02"))


class ZipTests(unittest.TestCase):
    def test_zip_has_a_top_level_folder_and_the_new_version(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            launcher = root / release.LAUNCHER_FOLDER
            launcher.mkdir(parents=True)
            (launcher / "pyapp_settings.py").write_text('LAUNCHER_VERSION = "1.2.4"\n', encoding="utf-8")
            files = [release.LAUNCHER_FOLDER + "pyapp_settings.py", release.LAUNCHER_FOLDER + "gone.py"]
            with mock.patch.object(release, "PROJECT_ROOT", root):
                with self.assertRaisesRegex(RuntimeError, "gone.py"):
                    release.build_zip("1.2.4", files)
                target = release.build_zip("1.2.4", files[:1])
            with zipfile.ZipFile(target) as archive:
                self.assertEqual(archive.namelist(), ["DONT_CHANGE/pyapp_settings.py"])

    def test_verify_zip_rejects_missing_extra_and_modified_members(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(release, "PROJECT_ROOT", Path(folder)):
            source = Path(folder) / release.LAUNCHER_FOLDER / "pyapp_settings.py"
            source.parent.mkdir(parents=True)
            source.write_bytes(b'LAUNCHER_VERSION = "1.0.0"')
            names = [release.LAUNCHER_FOLDER + source.name]
            candidate = Path(folder) / "candidate.zip"
            for case in ("missing", "extra", "modified"):
                with zipfile.ZipFile(candidate, "w") as archive:
                    if case != "missing":
                        archive.writestr(
                            release.archive_name(names[0]), b"wrong" if case == "modified" else source.read_bytes()
                        )
                    if case == "extra":
                        archive.writestr("unexpected", b"")
                with self.assertRaisesRegex(RuntimeError, "manifest|differs"):
                    release.verify_zip(candidate, "1.0.0", names)

    def test_verify_zip_accepts_other_line_endings_only_where_they_do_not_matter(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(release, "PROJECT_ROOT", Path(folder)):
            launcher = Path(folder) / release.LAUNCHER_FOLDER
            launcher.mkdir(parents=True)
            settings = b'LAUNCHER_VERSION = "1.0.0"\n'
            for name, checkout, zipped, accepted in (
                ("notes.md", b"a\r\nb\r\n", b"a\nb\n", True),
                ("icon.png", b"\0a\r\n", b"\0a\n", False),
                ("run.bat", b"a\r\n", b"a\n", False),
                ("run.sh", b"a\n", b"a\r\n", False),
            ):
                (launcher / "pyapp_settings.py").write_bytes(settings.replace(b"\n", b"\r\n"))
                (launcher / name).write_bytes(checkout)
                names = [release.LAUNCHER_FOLDER + file for file in ("pyapp_settings.py", name)]
                candidate = Path(folder) / "candidate.zip"
                with zipfile.ZipFile(candidate, "w") as archive:
                    archive.writestr(release.archive_name(names[0]), settings)
                    archive.writestr(release.archive_name(names[1]), zipped)
                expected = contextlib.nullcontext() if accepted else self.assertRaisesRegex(RuntimeError, name)
                with self.subTest(name=name), expected:
                    release.verify_zip(candidate, "1.0.0", names)


class PublishTests(unittest.TestCase):
    def test_the_printed_commands_label_the_files_that_the_tool_and_git_archive_make(self):
        import shlex

        commands = release.publish_commands("1.2.3")
        create = shlex.split(next(command for command in commands if command.startswith("gh release create")))
        files = dict(argument.split("#") for argument in create if "#" in argument)
        self.assertEqual(
            files,
            {
                "PyApp-Template-1.2.3.zip": "New app: whole template",
                "PyApp-Template-launcher-1.2.3.zip": "Update an existing app: only the DONT_CHANGE folder",
                "SHA256SUMS.txt": "Checksums of both files",
            },
        )
        notes = (DONT_CHANGE / "docs/RELEASE_NOTES.md").read_text(encoding="utf-8")
        for label in files.values():
            self.assertIn(f"| {label} |", notes)
        self.assertIn("--draft", create)


CLI = b'[project]\r\nname = "x"\r\nversion = "1.0.0"\r\nrequires-python = ">=3.8"\r\n'


class FailedReleaseTests(unittest.TestCase):
    def release_in(self, folder: str, build_zip: mock.Mock) -> Path:
        """release.main(["patch"]) on fake files in folder; returns the protected baseline path."""
        settings, changelog = Path(folder) / "pyapp_settings.py", Path(folder) / "CHANGELOG.md"
        settings.write_bytes(b'LAUNCHER_VERSION = "1.2.3"\r\nPROTECTED = {"PROTECTED_PATHS": ["run.bat"]}\r\n')
        changelog.write_bytes(CHANGELOG.replace("\n", "\r\n").encode("utf-8"))
        cli = Path(folder) / "pyproject.toml"
        cli.write_bytes(CLI)
        baseline = Path(folder) / "protected_baseline.json"
        with mock.patch.multiple(
            release,
            SETTINGS_PATH=settings,
            CHANGELOG_PATH=changelog,
            CLI_PATH=cli,
            BASELINE_PATH=baseline,
            git=mock.Mock(return_value=""),
            tracked_launcher_files=mock.Mock(return_value=[]),
            build_zip=build_zip,
        ), mock.patch("builtins.print"):
            release.main(["patch", "--skip-tests"])
        return baseline

    def test_a_failed_zip_leaves_version_changelog_and_protected_lists_unchanged(self):
        with tempfile.TemporaryDirectory() as folder:
            files = (Path(folder) / "pyapp_settings.py", Path(folder) / "CHANGELOG.md")
            with self.assertRaises(OSError):
                self.release_in(folder, mock.Mock(side_effect=OSError("disk full")))
            self.assertIn(b'"1.2.3"', files[0].read_bytes())
            self.assertIn(b"## unreleased", files[1].read_bytes())
            self.assertEqual((Path(folder) / "pyproject.toml").read_bytes(), CLI)
            self.assertFalse((Path(folder) / "protected_baseline.json").exists())

    def test_a_release_saves_what_is_protected_with_its_version(self):
        import json

        with tempfile.TemporaryDirectory() as folder:
            zip_path = Path(folder) / "release.zip"
            zip_path.write_bytes(b"")
            baseline = self.release_in(folder, mock.Mock(return_value=zip_path))
            data = json.loads(baseline.read_text(encoding="utf-8"))
            # The command pyapp-template gets the same version.
            self.assertEqual((Path(folder) / "pyproject.toml").read_bytes(), CLI.replace(b"1.0.0", b"1.2.4"))
        self.assertEqual((data["launcher_version"], data["PROTECTED_PATHS"]), ("1.2.4", ["run.bat"]))

    def test_the_toolkit_changelog_gets_the_version_only_if_it_has_notes(self):
        for text, dated in (
            (CHANGELOG, True),
            ("# Toolkit\n\n## unreleased\n\n## 1.0.0 - 2026-01-01\n\n- Old\n", False),
        ):
            for error in (None, OSError("disk full")):
                with self.subTest(dated=dated, error=error), tempfile.TemporaryDirectory() as folder:
                    changelog = Path(folder) / "toolkit" / "CHANGELOG.md"
                    changelog.parent.mkdir()
                    changelog.write_bytes(text.encode("utf-8"))
                    zip_path = Path(folder) / "release.zip"
                    zip_path.write_bytes(b"")
                    build = mock.Mock(return_value=zip_path, side_effect=error)
                    if error:
                        with self.assertRaises(OSError):
                            self.release_in(folder, build)
                    else:
                        self.release_in(folder, build)
                    after = changelog.read_text(encoding="utf-8")
                    self.assertEqual("## 1.2.4 - " in after, dated and error is None)
                    if error or not dated:
                        self.assertEqual(after, text)

    def test_check_all_runs_and_quick_skips_its_slow_checks(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(
            release, "CHANGELOG_PATH", Path(folder) / "CHANGELOG.md"
        ), mock.patch.object(release.subprocess, "run") as run, mock.patch.object(
            release, "git", return_value=""
        ), mock.patch("builtins.print"):
            # A real release leaves the project's unreleased section empty.
            release.CHANGELOG_PATH.write_bytes(CHANGELOG.encode("utf-8"))
            run.return_value = mock.Mock(returncode=1)
            self.assertEqual(release.main([]), 1)  # a failed check stops the release
            self.assertEqual(run.call_args.args[0][-1], str(release.CHECK_ALL))
            run.return_value = mock.Mock(returncode=0)
            self.assertEqual(release.main(["--quick"]), 0)
            self.assertEqual(run.call_args.args[0][-2:], [str(release.CHECK_ALL), "--quick"])
            self.assertEqual(release.main(["--quick", "--allow-warnings"]), 0)
            self.assertEqual(run.call_args.args[0][-3:], [str(release.CHECK_ALL), "--quick", "--allow-warnings"])

    def test_only_the_deferred_windows_check_can_be_outstanding(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(release.subprocess, "run") as run:
            report = Path(folder)
            run.return_value.returncode = 2
            self.assertFalse(release.checks_pass(False, report=report))
            for status in ("skipped", "FAILED", "passed"):
                rows = [["Verification", status, ""], ["Windows", "omitted by request", ""]]
                release.check_report.render(report, rows, "dev")
                self.assertEqual(release.checks_pass(False, report=report), status == "passed")
            release.check_report.finish_candidate(report, "passed", 12.0, "test.zip")
            self.assertIn("PyApp checks | Passed", (report / "index.html").read_text(encoding="utf-8"))

    def test_windows_failure_restores_metadata_and_preserves_a_previous_zip(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            launcher = root / release.LAUNCHER_FOLDER
            launcher.mkdir(parents=True)
            settings = launcher / "pyapp_settings.py"
            changelog = launcher / "CHANGELOG.md"
            baseline = launcher / "protected_baseline.json"
            original = b'LAUNCHER_VERSION = "1.2.3"\nPROTECTED = {}\n'
            settings.write_bytes(original)
            changelog.write_bytes(CHANGELOG.encode())
            baseline.write_bytes(b"old baseline")
            previous = launcher / release.RELEASES_FOLDER / "PyApp-Template-launcher-1.2.4.zip"
            previous.parent.mkdir(parents=True)
            previous.write_bytes(b"preserve me")
            cli = root / "pyproject.toml"
            cli.write_bytes(CLI)

            def reject(candidate: Path, vm: str, *, timeout: int, evidence: Path) -> None:
                self.assertEqual(vm, "PyApp-Windows11")
                with zipfile.ZipFile(candidate) as bundle:
                    self.assertIn(b'"1.2.4"', bundle.read("DONT_CHANGE/pyapp_settings.py"))
                raise RuntimeError("guest failed")

            with mock.patch.multiple(
                release,
                PROJECT_ROOT=root,
                SETTINGS_PATH=settings,
                CHANGELOG_PATH=changelog,
                CLI_PATH=cli,
                BASELINE_PATH=baseline,
                git=mock.Mock(return_value=""),
                tracked_launcher_files=mock.Mock(return_value=[release.LAUNCHER_FOLDER + "pyapp_settings.py"]),
                checks_pass=mock.Mock(return_value=True),
            ), mock.patch.object(release.check_report, "new_report", return_value=root), mock.patch.multiple(
                release.test_clean_windows,
                vboxmanage=mock.Mock(return_value=Path("VBoxManage.exe")),  # not installed on GitHub
                vm_exists=mock.Mock(return_value=False),
            ), mock.patch.object(release.test_clean_windows, "check_zip", side_effect=reject), mock.patch(
                "builtins.print"
            ), self.assertRaisesRegex(RuntimeError, "guest failed"):
                release.main(["patch"])
            self.assertEqual(previous.read_bytes(), b"preserve me")
            self.assertEqual(list(previous.parent.iterdir()), [previous])
            self.assertEqual(settings.read_bytes(), original)
            self.assertEqual(cli.read_bytes(), CLI)
            self.assertEqual(changelog.read_bytes(), CHANGELOG.encode())
            self.assertEqual(baseline.read_bytes(), b"old baseline")

    def test_a_wrong_version_in_the_zip_is_refused_without_leaving_a_file(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            launcher = root / release.LAUNCHER_FOLDER
            launcher.mkdir(parents=True)
            (launcher / "pyapp_settings.py").write_text('LAUNCHER_VERSION = "1.2.3"\n', encoding="utf-8")
            with mock.patch.object(release, "PROJECT_ROOT", root), self.assertRaises(RuntimeError):
                release.build_zip("1.2.4", [release.LAUNCHER_FOLDER + "pyapp_settings.py"])
            self.assertEqual(list((root / release.LAUNCHER_FOLDER / release.RELEASES_FOLDER).iterdir()), [])


if __name__ == "__main__":
    unittest.main()
