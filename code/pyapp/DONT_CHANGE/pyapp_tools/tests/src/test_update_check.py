"""scripts/github/update_check.py: telling the developer about a newer launcher, at most once a day."""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from http.client import IncompleteRead
from pathlib import Path
from typing import Dict, List, Optional
from unittest import mock

from project_location import PROJECT_ROOT  # also puts the code folder on sys.path

# isort: split

from pyapp.DONT_CHANGE.scripts.dev_tools import update_launcher
from pyapp.DONT_CHANGE.scripts.errors import SetupError
from pyapp.DONT_CHANGE.scripts.github import update_check
from pyapp.DONT_CHANGE.scripts.standalone import launcher_swap

DAY = update_check.CHECK_INTERVAL_SECONDS
NEWER = {"version": "99.0.0", "date": "2026-12-01", "url": "https://example.org/release"}


class UpdateCheckTests(unittest.TestCase):
    def setUp(self):  # pyrefly: ignore[missing-override-decorator]
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        patcher = mock.patch.object(update_check, "STATE_PATH", Path(folder.name) / "update_check.json")
        patcher.start()
        self.addCleanup(patcher.stop)
        self.fetches: List[int] = []

    def fetch(self, answer: Optional[Dict[str, str]]):
        def fetch() -> Optional[Dict[str, str]]:
            self.fetches.append(1)
            return answer

        return fetch

    def test_versions_compare_as_numbers(self):
        self.assertGreater(update_check.version_key("v1.10.0"), update_check.version_key("1.9.3"))
        self.assertEqual(update_check.version_key("not a version"), ())

    def test_a_release_candidate_is_older_than_its_release_and_trailing_zeros_do_not_count(self):
        key = update_check.version_key
        self.assertLess(key("2.0rc1"), key("2.0"))
        self.assertLess(key("v2.0.0-beta.2"), key("2.0.0rc1"))
        self.assertLess(key("1.9"), key("2.0a1"))
        self.assertLess(key("2.0"), key("2.0.1"))
        self.assertEqual(key("1.0.0"), key("v1.0"))
        self.assertEqual(key("1.2.3-hotfix"), key("1.2.3"))  # an unknown suffix is ignored
        self.assertEqual(key("3.0.0")[0], 3)  # update-launcher reads the major version from it

    def test_off_by_default_means_no_request_at_all(self):
        self.assertIsNone(update_check.available_update(False, now=0, fetch=self.fetch(NEWER)))
        self.assertEqual(self.fetches, [])

    def test_future_timestamp_does_not_suspend_checks(self):
        update_check.write_state({"checked": 200000})
        self.assertEqual(update_check.available_update(True, now=1000, fetch=self.fetch(NEWER)), NEWER)
        self.assertEqual(self.fetches, [1])

    def test_github_is_asked_at_most_once_a_day(self):
        fetch = self.fetch(NEWER)
        self.assertEqual(update_check.available_update(True, now=1000, fetch=fetch), NEWER)
        self.assertEqual(update_check.available_update(True, now=1000 + DAY - 1, fetch=fetch), NEWER)
        self.assertEqual(len(self.fetches), 1, "the remembered answer is used within a day")
        update_check.available_update(True, now=1000 + DAY, fetch=fetch)
        self.assertEqual(len(self.fetches), 2)

    def test_offline_shows_nothing_and_waits_a_day(self):
        self.assertIsNone(update_check.available_update(True, now=1000, fetch=self.fetch(None)))
        self.assertIsNone(update_check.available_update(True, now=2000, fetch=self.fetch(None)))
        self.assertEqual(len(self.fetches), 1, "an offline PC does not wait for the timeout on every start")

    def test_a_failed_request_says_why(self):
        import socket
        import ssl
        import urllib.error
        from email.message import Message

        limit = Message()
        limit["X-RateLimit-Remaining"] = "0"
        cases = {
            "No internet": urllib.error.URLError(socket.gaierror(11001, "getaddrinfo failed")),
            "did not answer": urllib.error.URLError(socket.timeout("timed out")),
            "secure connection": urllib.error.URLError(ssl.SSLError("certificate verify failed")),
            "no published release": urllib.error.HTTPError("u", 404, "Not Found", Message(), None),
            "60 checks an hour": urllib.error.HTTPError("u", 403, "Forbidden", limit, None),
            "HTTP 500": urllib.error.HTTPError("u", 500, "Server Error", Message(), None),
            "Wi-Fi login page": ValueError("Expecting value"),
        }
        for expected, error in cases.items():
            with self.subTest(expected), mock.patch("urllib.request.urlopen", side_effect=error):
                release, problem = update_check.fetch_release("you/app")
                self.assertIsNone(release)
                self.assertIn(expected, problem)
        self.assertIn("not a GitHub repository", update_check.fetch_release("not a repository")[1])

    def test_the_launcher_download_is_compared_with_githubs_checksum(self):
        data = b"the archive"
        address = "https://example.com/launcher.zip"
        good = hashlib.sha256(data).hexdigest()
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "release.zip"
            for digest, content, problem in (
                ("sha256:" + "0" * 64, data, "wrong checksum"),
                ("sha256:" + good, IncompleteRead(b"the"), "download failed"),
                ("sha256:" + good, data, ""),
                (None, data, ""),  # GitHub's archive of a tag has none
            ):
                release = {
                    "tag_name": "v3.0.0",
                    "assets": [{"name": "launcher.zip", "browser_download_url": address, "digest": digest}],
                }
                answers = [mock.MagicMock(), mock.MagicMock()]
                answers[0].__enter__.return_value.read.return_value = json.dumps(release).encode()
                answers[1].__enter__.return_value.read.side_effect = [content]
                with self.subTest(digest=digest, problem=problem), mock.patch(
                    "urllib.request.urlopen", side_effect=answers
                ), contextlib.redirect_stdout(io.StringIO()) as output:
                    if problem:
                        with self.assertRaisesRegex(SetupError, problem):
                            update_launcher._download_latest(target)
                        self.assertFalse(target.exists())
                    else:
                        update_launcher._download_latest(target)
                        self.assertEqual(target.read_bytes(), data)
                        self.assertEqual("no checksum" in output.getvalue(), digest is None)
                        target.unlink()

    def test_same_or_older_releases_are_not_shown(self):
        with mock.patch.object(update_check.paths, "LAUNCHER_VERSION", "2.0.0"):
            for version in ("2.0.0", "1.9.9"):
                update_check.write_state({})
                found = update_check.available_update(
                    True, now=0, fetch=self.fetch({"version": version, "date": "", "url": ""})
                )
                self.assertIsNone(found, version)

    def test_skip_this_version_and_dont_check_again_are_remembered_outside_the_settings(self):
        update_check.available_update(True, now=0, fetch=self.fetch(NEWER))
        update_check.remember_choice("s", "99.0.0")
        self.assertIsNone(update_check.available_update(True, now=1, fetch=self.fetch(NEWER)))
        newer_still = {**NEWER, "version": "100.0.0"}
        self.assertEqual(update_check.available_update(True, now=DAY + 1, fetch=self.fetch(newer_still)), newer_still)
        update_check.remember_choice("n", "100.0.0")
        requests = len(self.fetches)
        self.assertIsNone(update_check.available_update(True, now=10 * DAY, fetch=self.fetch(NEWER)))
        self.assertEqual(len(self.fetches), requests, "after 'don't check again' GitHub is not contacted")
        self.assertTrue(json.loads(update_check.STATE_PATH.read_text(encoding="utf-8"))["never"])

    def test_the_message_shows_both_versions_and_the_link(self):
        output = io.StringIO()
        with mock.patch.object(update_check, "available_update", return_value=NEWER), mock.patch(
            "sys.stdout", output
        ), mock.patch("pyapp.DONT_CHANGE.scripts.console_tools.ask", return_value="s"):
            update_check.tell_about_update(True)
        text = output.getvalue()
        for key in (update_check.paths.LAUNCHER_VERSION, "99.0.0", "2026-12-01", "https://example.org/release"):
            self.assertIn(key, text)
        self.assertEqual(json.loads(update_check.STATE_PATH.read_text(encoding="utf-8"))["skip_version"], "99.0.0")


class AppUpdateTests(unittest.TestCase):
    """check_for_app_updates: the people using the app hear about each newer release once."""

    def setUp(self):  # pyrefly: ignore[missing-override-decorator]
        from pyapp.DONT_CHANGE.scripts.github import app_update

        self.app_update = app_update
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        patcher = mock.patch.object(app_update, "STATE_PATH", Path(folder.name) / "app_update_check.json")
        patcher.start()
        self.addCleanup(patcher.stop)
        self.asked: List[str] = []

    def fetch(self, answer: Optional[Dict[str, str]]):
        def fetch(repository: str) -> Optional[Dict[str, str]]:
            self.asked.append(repository)
            return answer

        return fetch

    def test_a_newer_release_is_announced_once_and_github_asked_once_a_day(self):
        check = self.app_update.release_to_announce
        fetch = self.fetch(NEWER)
        self.assertEqual(check("you/app", "1.0.0", now=1000, fetch=fetch), NEWER)
        self.assertEqual(check("you/app", "1.0.0", now=1000 + DAY - 1, fetch=fetch), NEWER)
        self.assertEqual(self.asked, ["you/app"])
        self.app_update.mark_announced(NEWER["version"])
        self.assertIsNone(check("you/app", "1.0.0", now=1000 + DAY, fetch=fetch))
        self.assertEqual(len(self.asked), 2)
        # Another repository starts over, without the remembered answer.
        self.assertEqual(check("you/other", "1.0.0", now=1000 + DAY, fetch=fetch), NEWER)
        self.assertEqual(self.asked[-1], "you/other")

    def test_same_or_older_releases_offline_and_no_version_show_nothing(self):
        check = self.app_update.release_to_announce
        self.assertIsNone(check("you/app", "v99.0.0", now=0, fetch=self.fetch(NEWER)))
        self.assertIsNone(check("you/b", "1.0.0", now=0, fetch=self.fetch(None)))
        self.assertIsNone(check("you/c", "", now=0, fetch=self.fetch(NEWER)))
        self.assertEqual(self.asked, ["you/app", "you/b"])  # no version: GitHub is not asked

    def test_concurrent_announcements_retry_a_failed_notification_once(self):
        from pyapp.DONT_CHANGE import app_api

        with mock.patch.object(self.app_update, "fetch_latest", self.fetch(NEWER)), mock.patch.object(
            app_api, "notify", side_effect=[False, True]
        ) as notify, mock.patch("builtins.print"), ThreadPoolExecutor(4) as pool:
            jobs = [pool.submit(self.app_update.announce, "you/app", "1.0", "Example") for _ in range(4)]
            for job in jobs:
                job.result()
        self.assertEqual(notify.call_count, 2)
        self.assertEqual(self.asked, ["you/app"])
        self.assertEqual(self.app_update.read_state()["announced"], NEWER["version"])

    def test_announce_notifies_with_the_release_page_and_remembers_it(self):
        from pyapp.DONT_CHANGE import app_api

        with mock.patch.object(self.app_update, "fetch_latest", self.fetch(NEWER)), mock.patch.object(
            app_api, "notify", return_value=True
        ) as notify, mock.patch("builtins.print"):
            self.app_update.announce("you/app", "1.0.0", "My App")
            self.app_update.announce("you/app", "1.0.0", "My App")
        notify.assert_called_once()
        self.assertEqual(notify.call_args.args[0], "My App 99.0.0 is available")
        self.assertEqual(notify.call_args.kwargs["open_path"], NEWER["url"])

    def test_a_toast_can_open_a_web_address(self):
        from pyapp.DONT_CHANGE.scripts.desktop import win_notifications

        xml = win_notifications.toast_xml("t", "m", open_path="https://example.org/release")
        self.assertIn('launch="https://example.org/release"', xml)


class UpdateLauncherTests(unittest.TestCase):
    """update-launcher: which updates may go ahead, what it shows, and the folder swap."""

    def folder(self) -> Path:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        return Path(temporary.name)

    def launcher(self, root: Path, version: str, files: Dict[str, str]) -> Path:
        launcher = root / "DONT_CHANGE"
        for name, text in {"pyapp_settings.py": f'LAUNCHER_VERSION = "{version}"\n', **files}.items():
            (launcher / name).parent.mkdir(parents=True, exist_ok=True)
            (launcher / name).write_text(text, encoding="utf-8")
        return launcher

    def test_update_window_starts_outside_the_launcher_and_honors_skip_setup(self):
        root = self.folder() / "App & tools"
        current = self.launcher(root, "1.0", {})
        new = self.launcher(root / "update", "2.0", {})
        backup = root / "backup"
        transaction = launcher_swap.UpdateTransaction(
            current,
            new,
            backup,
            "1.0",
            "2.0",
            launcher_swap.fingerprint(launcher_swap.file_hashes(current)),
            launcher_swap.fingerprint(launcher_swap.file_hashes(new)),
        )
        with mock.patch.object(update_launcher.os, "getppid", return_value=0), mock.patch.object(
            subprocess, "Popen"
        ) as start, mock.patch("builtins.print"):
            update_launcher._start_swap(transaction)
        # Exercise the actual isolated interpreter command without opening a desktop window.
        result = subprocess.run(  # noqa: S603
            start.call_args.args[0],
            cwd=start.call_args.kwargs["cwd"],
            input=b"s\n\n",
            capture_output=True,
            check=False,
            timeout=15,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(b"run Setup", result.stdout)
        self.assertEqual(update_launcher.launcher_version(current), "2.0")
        self.assertEqual(update_launcher.launcher_version(backup), "1.0")

    def test_only_newer_versions_and_majors_only_when_allowed(self):
        self.assertEqual(update_launcher.update_problem("1.2.3", "1.3.0", False), "")
        self.assertIn("up to date", update_launcher.update_problem("1.2.3", "1.2.3", False))
        self.assertIn("up to date", update_launcher.update_problem("1.2.3", "1.0.0", False))
        self.assertIn("--allow-major", update_launcher.update_problem("1.2.3", "2.0.0", False))
        self.assertEqual(update_launcher.update_problem("1.2.3", "2.0.0", True), "")
        self.assertIn("not a version", update_launcher.update_problem("1.2.3", "main", True))

    def test_only_the_launcher_of_a_release_zip_or_a_repository_archive_is_unpacked(self):
        root = self.folder()
        for layout in ("DONT_CHANGE/", "Owner-PyApp-Template-1a2b3c4/code/pyapp/DONT_CHANGE/"):
            with self.subTest(layout):
                archive = root / "release.zip"
                with zipfile.ZipFile(archive, "w") as bundle:
                    bundle.writestr(layout + "pyapp_settings.py", 'LAUNCHER_VERSION = "1.3.0"\n')
                    bundle.writestr(layout + "B/run.bat", "rem")
                    bundle.writestr(layout + "tests/DONT_CHANGE/pyapp_settings.py", "")  # deeper: not the launcher
                    bundle.writestr("README.md", "outside the launcher")
                target = root / ("out-" + str(len(layout)))
                launcher = update_launcher.extract_launcher(archive, target)
                # The archive's folders above DONT_CHANGE are left out: no longer paths than in the project.
                self.assertEqual(launcher, target)
                self.assertEqual(update_launcher.launcher_version(launcher), "1.3.0")
                self.assertTrue((launcher / "B" / "run.bat").is_file())
                self.assertFalse((launcher / "README.md").exists())

    def test_an_archive_with_paths_outside_its_folder_is_refused(self):
        root = self.folder()
        archive = root / "bad.zip"
        with zipfile.ZipFile(archive, "w") as bundle:
            bundle.writestr("DONT_CHANGE/pyapp_settings.py", "")
            bundle.writestr("../outside.txt", "x")
        with self.assertRaises(SetupError):
            update_launcher.extract_launcher(archive, root / "out")
        self.assertFalse((root / "outside.txt").exists())

    def test_backups_have_short_dated_names(self):
        when = 1798757999.0  # local time differs per PC; only the shape is checked
        backup = update_launcher.backup_folder(when)
        self.assertRegex(backup.name, r"^\d{12}$")
        self.assertEqual(backup.parent, update_launcher.UPDATE_DIR.with_name("backups"))

    def test_files_settings_and_changelog_that_are_shown(self):
        old = self.launcher(self.folder(), "1.2.3", {"a.py": "a", "gone.py": "x", "tmp/cache.txt": "local"})
        new = self.launcher(self.folder(), "1.4.0", {"a.py": "changed", "new.py": "n"})
        (old / "data").mkdir()
        (old / "data" / "developer_settings_default.py").write_text("kept = 1\nold_one = 2\n", encoding="utf-8")
        (new / "data").mkdir()
        (new / "data" / "developer_settings_default.py").write_text("kept = 1\nfresh: int = 3\n", encoding="utf-8")
        sections = ("## 1.4.0 - 2027-01-02\n\n- four\n", "## 1.3.0 - 2027-01-01\n\n- three\n", "## 1.2.3\n\n- old\n")
        (new / "CHANGELOG.md").write_text("# Changelog\n\n" + "\n".join(sections), encoding="utf-8")
        changes = update_launcher.file_changes(old, new)
        self.assertEqual(changes.added, ["CHANGELOG.md", "new.py"])
        self.assertEqual(changes.removed, ["gone.py"])  # tmp/ is local and never compared
        self.assertEqual(changes.changed, ["a.py", "data/developer_settings_default.py", "pyapp_settings.py"])
        before = update_launcher.setting_names(old / "data" / "developer_settings_default.py")
        after = update_launcher.setting_names(new / "data" / "developer_settings_default.py")
        self.assertEqual((after - before, before - after), ({"fresh"}, {"old_one"}))
        notes = "\n".join(update_launcher.changelog_since(new / "CHANGELOG.md", "1.2.3"))
        self.assertIn("- four", notes)
        self.assertIn("- three", notes)
        self.assertNotIn("- old", notes)

    def test_failed_check_preserves_pending_stage(self):
        root = self.folder()
        pending = root / "update" / "pending"
        pending.mkdir(parents=True)
        with mock.patch.object(update_launcher, "UPDATE_DIR", pending.parent), mock.patch(
            "builtins.print"
        ), self.assertRaises(SetupError):
            update_launcher.cmd_update_launcher(["--check", "--zip", str(root / "missing.zip")])
        self.assertEqual(list(pending.parent.iterdir()), [pending])

    def test_a_running_app_stops_the_update_before_the_question(self):
        root = self.folder()
        with zipfile.ZipFile(root / "new.zip", "w") as bundle:
            bundle.writestr("DONT_CHANGE/pyapp_settings.py", 'LAUNCHER_VERSION = "99.0.0"\n')
        with mock.patch.object(update_launcher, "UPDATE_DIR", root / "update"), mock.patch(
            "pyapp.DONT_CHANGE.scripts.runtime_state.ProcessRegistry.records", return_value=([{"pid": 5}], [])
        ), mock.patch.object(update_launcher, "confirm") as confirm, mock.patch("builtins.print"):
            with self.assertRaisesRegex(SetupError, "app is running"):
                update_launcher.cmd_update_launcher(["--allow-major", "--zip", str(root / "new.zip")])
            update_launcher.cmd_update_launcher(["--allow-major", "--check", "--zip", str(root / "new.zip")])
        confirm.assert_not_called()
        self.assertEqual(list((root / "update").iterdir()), [])

    def test_transaction_rejects_changes_to_either_version(self):
        root = self.folder()
        current = self.launcher(root, "1.0", {})
        new = self.launcher(root / "stage", "2.0", {})
        backup = root / "backups" / "old"
        digests = (
            launcher_swap.fingerprint(launcher_swap.file_hashes(current)),
            launcher_swap.fingerprint(launcher_swap.file_hashes(new)),
        )
        for installed, target in [("0.9", "2.0"), ("1.0", "2.1")]:
            with self.assertRaisesRegex(OSError, "approved version"):
                launcher_swap.UpdateTransaction(current, new, backup, installed, target, *digests).activate()
            self.assertFalse(backup.exists())
        approved = launcher_swap.UpdateTransaction(current, new, backup, "1.0", "2.0", *digests)
        for folder in (current, new):
            path = folder / "pyapp_settings.py"
            original = path.read_bytes()
            path.write_bytes(original + b"\n# same version, changed file")
            with self.assertRaisesRegex(OSError, "changed since"):
                approved.activate()
            self.assertFalse(backup.exists())
            path.write_bytes(original)
        (current / "tmp").mkdir(exist_ok=True)
        (current / "tmp/cache").write_bytes(b"changed")
        approved.activate()
        self.assertEqual(update_launcher.launcher_version(current), "2.0")

    def test_failed_rollback_names_the_surviving_backup(self):
        root = self.folder()
        current = self.launcher(root, "1.0", {})
        new = self.launcher(root / "stage", "2.0", {})
        backup = root / "backups" / "old"
        real = Path.rename

        def rename(path: Path, target: Path) -> Path:
            if path != current:
                raise PermissionError("locked")
            return real(path, target)

        with mock.patch.object(Path, "rename", rename), self.assertRaises(OSError) as exc:
            launcher_swap.swap(current, new, backup, attempts=2, delay=0)
        self.assertIn(str(backup), str(exc.exception))
        self.assertFalse(current.exists())
        self.assertEqual(update_launcher.launcher_version(backup), "1.0")

    def test_the_swap_keeps_a_backup_and_local_caches(self):
        root = self.folder()
        current = self.launcher(root, "1.2.3", {"tmp/cache.txt": "local"})
        new = self.launcher(root / "update", "1.3.0", {})
        backup = root / "backups" / "261207022207"
        launcher_swap.swap(current, new, backup)
        self.assertEqual(update_launcher.launcher_version(current), "1.3.0")
        self.assertEqual(update_launcher.launcher_version(backup), "1.2.3")
        self.assertEqual((current / "tmp" / "cache.txt").read_text(encoding="utf-8"), "local")
        self.assertFalse(new.exists())

    def test_only_the_newest_backups_are_kept(self):
        backups = self.folder()
        states = {"app-261201000000": "applying", "app-261202000000": "", "app-261203000000": "done"}
        states.update({"app-261204000000": "restored", "app-261205000000": "done", "app-261206000000": "done"})
        states.update({"app-261207000000": "restored", "app-261208000000": "done"})
        launchers = [f"26120{day}111111" for day in range(1, 6)]
        for name in (*states, *launchers, "my copy", "DONT_CHANGE-2.0.0", "x-1130222222"):
            (backups / name).mkdir()
            (backups / name / "file.txt").write_text(name, encoding="utf-8")
        (backups / launchers[0] / "file.txt").chmod(0o444)

        self.assertEqual(launcher_swap.remove_old_backups(backups, r"\d{12}"), 2)
        left = {path.name for path in backups.iterdir()}
        self.assertEqual(left, {*states, *launchers[2:], "my copy", "DONT_CHANGE-2.0.0"})
        # An interrupted update and one without a record may still be needed; an undone one does not count.
        removed = launcher_swap.remove_old_backups(backups, r"app-\d{12}", lambda path: states[path.name])
        self.assertEqual(removed, 2)
        gone = {"app-261203000000", "app-261204000000"}
        self.assertEqual({path.name for path in backups.glob("app-*")}, set(states) - gone)

    def test_a_backup_in_use_stays_complete(self):
        backups = self.folder()
        for day in range(1, 5):
            (backups / f"26120{day}000000").mkdir()
            (backups / f"26120{day}000000" / "file.txt").write_text("content", encoding="utf-8")
        with mock.patch.object(Path, "rename", side_effect=PermissionError("in use")):
            self.assertEqual(launcher_swap.remove_old_backups(backups, r"\d{12}"), 0)
        self.assertEqual(len(list(backups.glob("*/file.txt"))), 4)

    def test_a_swap_cut_off_between_its_renames_leaves_a_complete_backup_that_setup_names(self):
        root = self.folder()
        launcher = root / "code" / "pyapp"
        current = self.launcher(launcher, "1.2.3", {})
        new = self.launcher(launcher / "generated" / "update", "1.3.0", {})
        backup = launcher / "generated" / "backups" / update_launcher.backup_folder().name
        code = (
            "import os, sys; sys.path.insert(0, sys.argv[1]); from pathlib import Path; import launcher_swap\n"
            "rename = Path.rename\n"
            "def stop(path, target):\n"
            "    rename(path, target); os._exit(9)\n"
            "Path.rename = stop; launcher_swap.swap(*map(Path, sys.argv[2:]))\n"
        )
        folders = [Path(launcher_swap.__file__).parent, current, new, backup]
        ended = subprocess.run([sys.executable, "-B", "-c", code, *map(str, folders)], check=False)  # noqa: S603
        self.assertEqual(ended.returncode, 9)
        self.assertFalse(current.exists())
        self.assertEqual(update_launcher.launcher_version(backup), "1.2.3")
        self.assertEqual(update_launcher.launcher_version(new), "1.3.0")

        setup = next(PROJECT_ROOT.glob("Setup*.cmd"))
        shutil.copyfile(setup, root / setup.name)
        shown = subprocess.run(  # noqa: S603
            [os.environ.get("COMSPEC", "cmd.exe"), "/d", "/c", str(root / setup.name)],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=60,
            check=False,
        )
        self.assertIn("generated\\backups", shown.stdout)
        # The text must describe the name that the update really gives the folder.
        self.assertIn("name has only digits", shown.stdout)
        self.assertRegex(backup.name, r"^\d+$")
        self.assertEqual(shown.returncode, 1)

    def test_a_failed_swap_puts_the_old_folder_back(self):
        root = self.folder()
        current = self.launcher(root, "1.2.3", {})
        new = self.launcher(root / "update", "1.3.0", {})
        backup = root / "backups" / "261207022207"
        real_rename = Path.rename

        def rename(path: Path, target: Path) -> Path:
            if path == new:
                raise PermissionError("in use")
            return real_rename(path, target)

        with mock.patch.object(Path, "rename", rename), self.assertRaises(PermissionError):
            launcher_swap.swap(current, new, backup, attempts=1)
        self.assertEqual(update_launcher.launcher_version(current), "1.2.3")
        self.assertFalse(backup.exists())

    def test_an_open_window_or_a_started_app_stops_the_swap(self):
        root = self.folder()
        current = self.launcher(root, "1.2.3", {})
        new = self.launcher(root / "update", "1.3.0", {})
        backup = root / "backups" / "261207022207"
        for seconds, running, expected in ((0.05, False, "window is still open"), (60, True, "app is running")):
            child = subprocess.Popen([sys.executable, "-c", "input()"], stdin=subprocess.PIPE)
            records: List[Dict[str, int]] = [{"pid": 5}] if running else []
            if running:  # the old window has closed, but the app was started during the wait
                child.communicate(b"\n")
            wait = partial(launcher_swap.wait_for_process, seconds=seconds)
            with self.subTest(expected), mock.patch.object(launcher_swap, "wait_for_process", wait), mock.patch(
                "pyapp.DONT_CHANGE.scripts.runtime_state.ProcessRegistry.records", return_value=(records, 0)
            ), mock.patch("builtins.input", return_value=""), mock.patch("builtins.print") as printed:
                arguments = [str(current), str(new), str(backup), str(child.pid), "setup"]
                try:
                    code = launcher_swap.main(
                        arguments, status=mock.Mock(), refuse_if_running=update_launcher.refuse_while_running
                    )
                finally:
                    if not running:
                        child.communicate(b"\n")
                self.assertEqual(code, 1)
                self.assertIn(expected, str(printed.call_args_list))
                self.assertEqual(update_launcher.launcher_version(current), "1.2.3")
                self.assertFalse(backup.exists())

    def test_a_failed_cache_copy_still_reports_the_new_version_as_active(self):
        root = self.folder()
        current = self.launcher(root, "1.2.3", {"tmp/cache.txt": "local"})
        new = self.launcher(root / "update", "1.3.0", {})
        backup = root / "backups" / "261207022207"
        arguments = [str(current), str(new), str(backup), "0", "setup"]
        with mock.patch.object(launcher_swap.shutil, "copytree", side_effect=PermissionError("locked")), mock.patch(
            "builtins.input", return_value=""
        ), mock.patch("builtins.print") as printed, mock.patch.object(
            launcher_swap.subprocess, "run", return_value=mock.Mock(returncode=0)
        ) as setup:
            status = mock.Mock()
            self.assertEqual(launcher_swap.main(arguments, status=status), 0)
        self.assertEqual(
            [call.args[1] for call in status.call_args_list],
            ["INPUT REQUIRED", "RUNNING", "INPUT REQUIRED", "RUNNING", "CHECK OUTPUT"],
        )
        self.assertEqual(setup.call_args.kwargs["env"]["PYAPP_TERMINAL_TITLE"], "Update PyApp launcher")
        output = "\n".join(str(call.args[0]) for call in printed.call_args_list if call.args)
        self.assertIn("Updated", output)
        self.assertIn("locked", output)
        self.assertNotIn("unchanged", output)
        self.assertEqual(update_launcher.launcher_version(current), "1.3.0")


if __name__ == "__main__":
    unittest.main()
