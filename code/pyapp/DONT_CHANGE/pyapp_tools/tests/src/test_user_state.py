"""Versioned profiles, release directories and GUI layout persistence."""

from __future__ import annotations

import contextlib
import io
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from contextlib import ExitStack
from dataclasses import replace
from pathlib import Path
from typing import Mapping, Optional
from unittest import mock

import project_location  # noqa: F401 - makes the launcher importable
from pyapp.DONT_CHANGE import app_api
from pyapp.DONT_CHANGE.scripts.standalone import app_logs, user_state


class UserStateTests(unittest.TestCase):
    def setUp(self) -> None:  # pyrefly: ignore[missing-override-decorator]
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.local = self.root / "portable" / "generated" / "app-data" / "org.app"
        self.global_ = self.root / "installed" / "org.app"

    def open(
        self,
        mode: str = "installed",
        schema: int = 1,
        version: str = "1.0",
        *,
        defaults: Optional[Mapping[str, object]] = None,
        migrations: Optional[Mapping[int, user_state.Migration]] = None,
        choose: Optional[user_state.Choose] = None,
    ) -> user_state.UserState:
        paths = user_state.StatePaths(self.local, self.global_, mode)
        return user_state.open_state(paths, schema, version, defaults, migrations, choose)

    @unittest.skipUnless(os.name == "nt", "Windows settings dialog")
    def test_default_settings_prompts_include_the_configured_app_name(self):
        paths = user_state.locations("org.app", "prompt_installed", self.root, self.global_, app_name="My App")
        local = paths.portable / "settings.py"
        installed = paths.installed / "settings.py"
        for path, value in ((local, "local"), (installed, "installed")):
            path.parent.mkdir(parents=True)
            path.write_text(value, encoding="utf-8")
        with mock.patch("pyapp.DONT_CHANGE.scripts.standalone.text_dialog.show", return_value=1) as show:
            selected = user_state.data_storage(paths, settings_files=(local, installed), interactive=True)
        self.assertEqual(selected.mode, "portable")
        self.assertEqual(show.call_args.args[0], "My App — Settings")

    def test_application_upgrades_use_the_same_state_and_migrate_when_required(self):
        original = self.open()
        original.values["size"] = 10
        original.save()
        self.assertEqual(self.open(version="2.0").values, {"size": 10})
        updated = self.open(schema=2, version="3.0", migrations={1: lambda old: {"width": old["size"]}})
        self.assertEqual(updated.values, {"width": 10})
        (backup,) = tuple(original.path.parent.glob("backups/*.json"))
        self.assertEqual(json.loads(backup.read_text(encoding="utf-8"))["values"], {"size": 10})
        saved = json.loads(updated.path.read_text(encoding="utf-8"))
        self.assertEqual((saved["schema"], saved["app_version"]), (2, "3.0"))

    def test_fresh_portable_copy_offers_import_and_keeps_source_profile(self):
        installed = self.open()
        installed.values["color"] = "green"
        installed.save()
        previous = installed.path.read_bytes()

        choose = mock.Mock(return_value=0)
        portable = self.open("portable", choose=choose)
        self.assertEqual(portable.values, installed.values)
        self.assertEqual(choose.call_args.args[1], ("Import previous settings", "Start fresh"))
        self.assertEqual(installed.path.read_bytes(), previous)
        choose.reset_mock()
        self.assertEqual(self.open("portable", choose=choose).values, portable.values)
        choose.assert_not_called()

    def test_start_fresh_after_import_prompt_is_remembered(self):
        installed = self.open()
        installed.values["color"] = "green"
        installed.save()
        choose = mock.Mock(return_value=1)
        portable = self.open("portable", defaults={"color": "white"}, choose=choose)
        self.assertEqual(portable.values, {"color": "white"})
        self.assertEqual(self.open("portable", choose=choose).values, {"color": "white"})
        choose.assert_called_once()

    def test_conflict_describes_both_sources_and_prompts_again_only_after_new_changes(self):
        local = self.open("portable", version="1.1")
        local.values["color"] = "green"
        local.save()
        per_user = self.open(version="1.2", choose=lambda *_: 1)
        per_user.values["color"] = "blue"
        per_user.save()
        choose = mock.Mock(return_value=1)
        chosen = self.open("portable", choose=choose)
        self.assertEqual(chosen.values, {"color": "blue"})
        text, choices = choose.call_args.args
        self.assertEqual(choices, ("Use local", "Use per-user", "Start fresh"))
        for expected in (str(local.path), str(per_user.path), "Saved ", "App version 1.1", "App version 1.2", "color:"):
            self.assertIn(expected, text)
        self.assertEqual(len(list(local.path.parent.glob("backups/*.json"))), 1)
        self.open("portable", choose=choose)
        choose.assert_called_once()
        per_user.values["color"] = "yellow"
        per_user.save()
        self.assertEqual(self.open("portable", choose=choose).values, {"color": "yellow"})
        self.assertEqual(choose.call_count, 2)

    def test_unknown_schema_can_be_cancelled_or_reset_without_losing_previous_settings(self):
        latest = self.open(schema=3)
        latest.values["future_option"] = True
        latest.save()
        previous = latest.path.read_bytes()
        with self.assertRaisesRegex(RuntimeError, "cancelled"):
            self.open(choose=lambda *_: -1)
        self.assertEqual(latest.path.read_bytes(), previous)
        fallback = self.open(defaults={"size": 3}, choose=lambda *_: 0)
        self.assertEqual(fallback.values, {"size": 3})
        (backup,) = tuple(latest.path.parent.glob("backups/*.json"))
        self.assertEqual(json.loads(backup.read_text(encoding="utf-8"))["values"], {"future_option": True})

    def test_concurrent_save_does_not_replace_another_instances_settings(self):
        first, second = self.open(), self.open()
        first.values["size"] = 10
        first.save()
        second.values["size"] = 20
        with self.assertRaisesRegex(RuntimeError, "another instance"):
            second.save()
        self.assertEqual(self.open().values, {"size": 10})

    def test_failed_save_keeps_the_previous_profile_and_can_be_retried(self):
        state = self.open(defaults={"size": 10})
        state.save()
        previous = state.path.read_bytes()

        state.values["size"] = 20
        blocked = mock.patch.object(Path, "replace", side_effect=PermissionError("profile is busy"))
        with blocked, self.assertRaisesRegex(PermissionError, "profile is busy"):
            state.save()

        self.assertEqual(state.path.read_bytes(), previous)
        self.assertEqual(list(state.path.parent.glob("*.tmp")), [])
        state.save()
        self.assertEqual(self.open().values, {"size": 20})

    def test_cancel_overwrite_leaves_both_profiles_untouched(self):
        local = self.open("portable", defaults={"color": "green"})
        local.save()
        installed = self.open("installed", defaults={"color": "blue"}, choose=lambda *_: 1)
        local_before, installed_before = local.path.read_bytes(), installed.path.read_bytes()

        with self.assertRaises(app_api.UserStateCancelled):
            self.open("prompt_installed", choose=mock.Mock(side_effect=[2, -1]))

        self.assertEqual(local.path.read_bytes(), local_before)
        self.assertEqual(installed.path.read_bytes(), installed_before)
        self.assertFalse((local.path.parent / "backups").exists())
        self.assertFalse((installed.path.parent / "backups").exists())

    def test_prompt_reset_backs_up_only_the_selected_profile(self):
        local = self.open("portable", defaults={"color": "green"})
        local.save()
        installed = self.open("installed", defaults={"color": "blue"}, choose=lambda *_: 1)
        installed_before = installed.path.read_bytes()

        choose = mock.Mock(side_effect=[3, 0])
        reset = self.open("prompt_installed", defaults={"color": "white"}, choose=choose)

        self.assertEqual((reset.path, reset.values), (local.path, {"color": "white"}))
        self.assertEqual(installed.path.read_bytes(), installed_before)
        (backup,) = tuple(local.path.parent.glob("backups/*.json"))
        self.assertEqual(json.loads(backup.read_text(encoding="utf-8"))["values"], {"color": "green"})
        self.assertEqual(self.open("prompt_installed", choose=choose).values, {"color": "white"})
        self.assertEqual(choose.call_count, 2)

    def test_source_portable_profile_uses_the_launcher_generated_folder(self):
        generated = self.root / "code" / "pyapp" / "generated"
        settings = mock.Mock(
            user_state_id="org.app",
            user_state_mode="portable",
            app_version="2",
            program_name="App",
            user_data_folder=str(self.global_),
        )
        with ExitStack() as stack:
            stack.enter_context(mock.patch.object(app_api, "_compiled_program", return_value=None))
            stack.enter_context(mock.patch("pyapp.DONT_CHANGE.pyapp_settings.GENERATED_DIR", str(generated)))
            stack.enter_context(mock.patch("pyapp.DONT_CHANGE.scripts.settings.config.settings", return_value=settings))
            state = app_api.open_user_state(defaults={"units": "mm"})
            if state is None:
                self.fail("The source app unexpectedly has no state profile.")
            state.save()
            self.assertEqual(state.path, generated / "app-data" / "org.app" / "gui-state.json")
            self.assertTrue(state.path.is_file())

    def test_launcher_pinned_fallback_can_open_a_profile_with_an_unreadable_alternate(self):
        generated = self.root / "generated"
        paths = user_state.locations("org.app", "portable", generated, self.global_)
        portable = user_state.open_state(paths, 1, "", {"unit": "mm"}, None, None)
        portable.save()
        settings = mock.Mock(
            user_state_id="org.app",
            user_state_mode="prefer_installed",
            app_version="2",
            program_name="App",
            user_data_folder=str(self.global_),
        )
        read_text = Path.read_text

        def read(path: Path, encoding: Optional[str] = None, errors: Optional[str] = None) -> str:
            if path == paths.installed_file:
                raise PermissionError("Installed profile is not readable")
            return read_text(path, encoding=encoding, errors=errors)

        with ExitStack() as stack:
            stack.enter_context(mock.patch.object(app_api, "_launched", True))
            stack.enter_context(mock.patch.object(app_api, "_launch", {"data_mode": "portable"}))
            stack.enter_context(mock.patch("pyapp.DONT_CHANGE.pyapp_settings.GENERATED_DIR", str(generated)))
            stack.enter_context(mock.patch("pyapp.DONT_CHANGE.scripts.settings.config.settings", return_value=settings))
            stack.enter_context(mock.patch.object(Path, "read_text", read))
            state = app_api.open_user_state()
            if state is None:
                self.fail("The launcher lost the portable profile.")
            self.assertEqual((state.path, state.values), (paths.portable_file, {"unit": "mm"}))
            with self.assertRaises(PermissionError):
                app_api.open_user_state(mode="portable")

    def test_compiled_profile_paths_and_mode_override_use_embedded_settings(self):
        compiled = mock.Mock(
            DATA_MODE="",
            INFO={
                "version": "2",
                "user_state_id": "org.app",
                "user_state_mode": "prefer_portable",
                "user_data_folder": str(self.global_),
            },
            user_state_root=mock.Mock(return_value=self.root / "portable"),
        )
        with mock.patch.object(app_api, "_compiled_program", return_value=compiled), mock.patch.dict(
            "os.environ", {"LOCALAPPDATA": str(self.root / "user")}
        ):
            paths = app_api.user_state_paths()
            if paths is None:
                self.fail("The compiled app unexpectedly has no state profile.")
            self.assertEqual((paths.portable, paths.mode), (self.local, "prefer_portable"))
            self.assertFalse(paths.portable.exists())
            state = app_api.open_user_state(mode="installed")
            if state is None:
                self.fail("The compiled app unexpectedly has no state profile.")
            self.assertEqual(state.path, paths.installed / "gui-state.json")

    @unittest.skipIf(os.name == "nt", "XDG folders")
    def test_linux_default_folder_is_xdg_and_keeps_an_existing_documents_folder(self):
        home = {"HOME": str(self.root), "XDG_DATA_HOME": ""}
        with mock.patch.dict(os.environ, home), mock.patch.object(
            app_logs, "documents_folder", return_value=self.root / "Documents"
        ):
            self.assertEqual(user_state.installed_directory("App"), self.root / ".local/share/App")
            with mock.patch.dict(os.environ, {"XDG_DATA_HOME": str(self.root / "xdg")}):
                self.assertEqual(user_state.installed_directory("App"), self.root / "xdg/App")
            (self.root / "Documents/App").mkdir(parents=True)
            self.assertEqual(user_state.installed_directory("App"), self.root / "Documents/App")

    @unittest.skipIf(os.name == "nt", "no dialogs")
    def test_linux_differing_profiles_use_the_preferred_one_with_a_message(self):
        for mode, color in (("portable", "red"), ("installed", "blue")):
            profile = self.open(mode, choose=lambda *_: 0)
            profile.values["color"] = color
            profile.save()
        before = self.local.joinpath("gui-state.json").read_bytes()
        with contextlib.redirect_stderr(io.StringIO()) as warned:
            self.assertEqual(self.open("prompt_installed").values, {"color": "blue"})
        self.assertIn("Two settings profiles differ", warned.getvalue())
        self.assertEqual(self.local.joinpath("gui-state.json").read_bytes(), before)

    def test_only_one_process_holds_the_profile_lock(self):
        path = self.root / "gui-state.json"
        code = (
            "import sys; sys.path.insert(0, sys.argv[1]); from file_tools import FileLock\n"
            "try:\n"
            "    with FileLock(sys.argv[2], timeout=0.2): print('free')\n"
            "except (OSError, TimeoutError): print('locked')\n"
        )
        lock = user_state._lock_path(path)
        command = [sys.executable, "-B", "-c", code, str(Path(user_state.__file__).parent), str(lock)]
        lock.parent.mkdir(parents=True, exist_ok=True)
        answers = []
        with user_state._lock(path):
            answers.append(subprocess.run(command, capture_output=True, text=True, check=False).stdout)  # noqa: S603
        answers.append(subprocess.run(command, capture_output=True, text=True, check=False).stdout)  # noqa: S603
        self.assertEqual([answer.strip() for answer in answers], ["locked", "free"])

    def test_default_and_configured_installed_folder_use_documents(self):
        documents = self.root / "OneDrive" / "Documents"
        with mock.patch("pyapp.DONT_CHANGE.scripts.standalone.app_logs.documents_folder", return_value=documents):
            self.assertEqual(user_state.installed_directory("My App"), documents / "My App")
            self.assertEqual(user_state.installed_directory("My App", "Profiles/Custom"), documents / "Profiles/Custom")
            self.assertEqual(user_state.installed_directory("My App", str(self.global_)), self.global_)
        self.assertFalse(documents.exists())

    def test_default_template_and_custom_subfolder_use_the_current_documents_folder(self):
        old_documents = self.root / "Old" / "Documents"
        documents = self.root / "OneDrive" / "My Documents"
        template = "{documents}/{program_name}"
        with mock.patch.object(app_logs, "documents_folder", side_effect=[old_documents, documents, documents]):
            self.assertEqual(user_state.installed_directory("My App", template), old_documents / "My App")
            self.assertEqual(user_state.installed_directory("My App", template), documents / "My App")
            custom = user_state.installed_directory("My App", "{documents}/Profiles/{program_name}")
            self.assertEqual(custom, documents / "Profiles" / "My App")
        self.assertFalse(documents.exists())

    def test_template_sanitizes_the_app_name_and_accepts_absolute_overrides(self):
        with mock.patch.object(app_logs, "documents_folder", return_value=self.root) as documents:
            self.assertEqual(
                user_state.installed_directory("App / Lab", "{documents}/{program_name}"), self.root / "App _ Lab"
            )
            documents.assert_called_once()
            self.assertEqual(user_state.installed_directory("App / Lab", str(self.global_)), self.global_)
            documents.assert_called_once()

    @unittest.skipUnless(os.name == "nt", "Windows Documents lookup")
    def test_documents_folder_passes_the_current_user_to_the_windows_shell(self):
        import ctypes

        redirected = self.root / "OneDrive" / "Documents"

        def get_folder(_window, _folder, _token, _flags, buffer: ctypes.Array[ctypes.c_wchar]) -> int:
            buffer.value = str(redirected)
            return 0

        with mock.patch.object(ctypes, "WinDLL") as dll:
            get = dll.return_value.SHGetFolderPathW
            get.side_effect = get_folder
            self.assertEqual(app_logs.documents_folder(), redirected)
            dll.assert_called_once_with("shell32")
            self.assertEqual(get.call_args.args[:4], (None, 5, None, 0))

    def test_documents_folder_uses_home_when_the_platform_lookup_fails(self):
        with mock.patch.object(app_logs, "_windows_documents", return_value=None), mock.patch.object(
            Path, "home", return_value=self.root
        ):
            self.assertEqual(app_logs.documents_folder(), self.root / "Documents")

    def test_storage_defaults_per_mode_and_asks_again_when_profiles_disagree(self):
        choose = mock.Mock(return_value=1)
        for mode, expected in (
            ("prompt_installed", "installed"),
            ("prompt_portable", "portable"),
        ):
            paths = user_state.StatePaths(self.local, self.global_, mode)
            self.assertEqual(user_state.data_storage(paths, interactive=True, choose=choose).mode, expected)

        portable = self.open("portable", defaults={"width": 10})
        portable.save()
        installed = self.open("installed", choose=lambda *_: 0)
        installed.save()
        paths = user_state.StatePaths(self.local, self.global_, "prompt_portable")
        self.assertEqual(user_state.data_storage(paths, interactive=True, choose=choose).mode, "portable")
        choose.assert_not_called()

        installed.values["width"] = 20
        installed.save()
        self.assertEqual(user_state.data_storage(paths).mode, "prompt_portable")
        self.assertEqual(user_state.data_storage(paths, interactive=True, choose=choose).mode, "portable")
        choose.return_value = 0
        self.assertEqual(user_state.data_storage(paths, interactive=True, choose=choose).mode, "installed")
        self.assertEqual(choose.call_count, 2)

    def test_launch_choice_is_used_for_the_profile_without_asking_again(self):
        local = self.open("portable", defaults={"width": 10})
        local.save()
        installed = self.open("installed", defaults={"width": 20}, choose=lambda *_: 1)
        installed.save()

        choose = mock.Mock()
        paths = user_state.StatePaths(self.local, self.global_, "portable", prompt_selected=True)
        selected = user_state.open_state(paths, 1, "", None, None, choose)
        self.assertEqual((selected.path, selected.values), (local.path, {"width": 10}))
        choose.assert_not_called()

    def test_old_localappdata_profile_is_copied_once(self):
        paths = user_state.StatePaths(self.local, self.global_, "installed")
        legacy = self.root / "legacy" / "state.json"
        original = self.open(defaults={"width": 10})
        original.save()
        legacy.parent.mkdir()
        original.path.replace(legacy)
        previous = legacy.read_bytes()
        paths = replace(paths, legacy_installed=legacy)
        portable = user_state.open_state(replace(paths, mode="portable"), 1, "", None, None, lambda *_: 0)
        self.assertEqual(portable.values, {"width": 10})
        self.assertFalse(paths.installed_file.exists())
        # The portable profile is an alternate when opening installed mode.
        state = user_state.open_state(paths, 1, "", None, None, lambda *_: 0)
        self.assertEqual((state.path, state.values), (paths.installed_file, {"width": 10}))
        state.values["width"] = 20
        state.save()
        self.assertEqual(legacy.read_bytes(), previous)
        self.assertEqual(user_state.open_state(paths, 1, "", None, None, lambda *_: 1).values, {"width": 20})

    def test_renamed_state_files_preserve_previous_layouts_in_both_modes(self):
        for mode, old_name, folder in (
            ("portable", "state.json", self.local),
            ("installed", "gui-profile.json", self.global_),
        ):
            with self.subTest(mode=mode):
                paths = user_state.StatePaths(self.local, self.global_, mode, prompt_selected=True)
                previous = self.open(mode, defaults={"geometry": "320x200"}, choose=lambda *_: 1)
                previous.save()
                old_file = folder / old_name
                previous.path.rename(old_file)
                old_contents = old_file.read_bytes()

                state = user_state.open_state(paths, 1, "", None, None, None)
                self.assertEqual(state.path, folder / "gui-state.json")
                self.assertEqual(state.values, {"geometry": "320x200"})

                state.values["geometry"] = "640x480"
                state.save()
                self.assertEqual(old_file.read_bytes(), old_contents)
                self.assertEqual(user_state.open_state(paths, 1, "", None, None, None).values, state.values)

    def test_prompt_checks_differing_profiles_under_their_old_names(self):
        local = self.open("portable", defaults={"geometry": "320x200"})
        local.save()
        old_local = self.local / "state.json"
        local.path.rename(old_local)
        installed = self.open("installed", defaults={"geometry": "640x480"}, choose=lambda *_: 1)
        installed.save()
        old_installed = self.global_ / "gui-profile.json"
        installed.path.rename(old_installed)
        choose = mock.Mock(return_value=1)
        paths = user_state.StatePaths(self.local, self.global_, "prompt_installed")

        selected = user_state.data_storage(paths, interactive=True, choose=choose)

        self.assertEqual(selected.mode, "portable")
        self.assertIn(str(old_local), choose.call_args.args[0])
        self.assertIn(str(old_installed), choose.call_args.args[0])
        self.assertFalse(paths.portable_file.exists())
        self.assertFalse(paths.installed_file.exists())

    @unittest.skipUnless(os.name == "nt", "Windows file locking")
    def test_settings_and_profile_locks_are_in_a_separate_subfolder(self):
        profile = self.open()
        profile.save()
        settings = self.global_ / "settings.py"
        user_state.seed_file(settings, b"example = True\n")

        self.assertEqual(
            {file.name for file in (self.global_ / ".pyapp-locks").iterdir()},
            {"gui-state.json.lock", "settings.py.lock"},
        )
        self.assertEqual(list(self.global_.glob("*.lock")), [])
        self.assertTrue((self.global_ / ".pyapp-locks").stat().st_file_attributes & stat.FILE_ATTRIBUTE_HIDDEN)

    def test_bare_prompt_is_not_a_storage_mode(self):
        with self.assertRaisesRegex(ValueError, "user_state_mode must be"):
            user_state.locations("example", "prompt", self.root)

    def test_program_names_are_safe_without_changing_existing_ids(self):
        def folder(name: str) -> str:
            return user_state.locations(name, "prompt_installed", self.root).portable.name

        self.assertEqual(folder("PyApp-Template"), "pyapp-template")
        self.assertEqual(folder("org.app"), "org.app")
        self.assertEqual(folder("Name / II"), folder("name / ii"))
        self.assertNotEqual(folder("Name / II"), folder("Name _ II"))
        self.assertNotIn("/", folder("../Other"))
        self.assertNotEqual(folder("CON"), "con")
        self.assertLessEqual(len(folder("long-" * 40)), 80)

    def test_preferred_modes_fall_back_when_the_preferred_parent_is_blocked(self):
        for first, target, fallback in (
            ("prefer_installed", self.global_, self.local),
            ("prefer_portable", self.local, self.global_),
        ):
            with self.subTest(first=first):
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text("Blocks the directory", encoding="utf-8")
                self.assertEqual(self.open(first).path, fallback / "gui-state.json")
                self.assertEqual(target.read_text(encoding="utf-8"), "Blocks the directory")
                target.unlink()
                lock_folder = fallback / ".pyapp-locks"
                if lock_folder.exists():
                    lock_folder.rmdir()
                fallback.rmdir()
        self.assertEqual(self.open("prefer_installed").path, self.global_ / "gui-state.json")

    def test_prompt_modes_use_the_other_location_when_the_preferred_one_is_blocked(self):
        choose = mock.Mock()
        files = (self.root / "project" / "settings.py", self.global_ / "settings.py")
        for mode, target, expected in (
            ("prompt_installed", self.global_, "portable"),
            ("prompt_portable", self.local, "installed"),
        ):
            with self.subTest(mode=mode), mock.patch("sys.stderr", io.StringIO()) as shown:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text("Blocks the directory", encoding="utf-8")
                paths = user_state.StatePaths(self.local, self.global_, mode)
                selected = user_state.data_storage(paths, interactive=True, choose=choose, settings_files=files)
                self.assertEqual(selected.mode, expected)
                self.assertIn(str(target), shown.getvalue())
                target.unlink()
        # Checking creates nothing, and with no writable location the preferred one stays selected.
        self.assertFalse(self.local.exists() or self.global_.exists() or files[0].parent.exists())
        with mock.patch.object(user_state, "_check_creatable", side_effect=PermissionError("denied")):
            self.assertEqual(user_state.data_storage(paths, settings_files=files).mode, "portable")
        choose.assert_not_called()

    def test_unchanged_shipped_settings_are_no_conflict(self):
        files = (self.root / "project" / "settings.py", self.global_ / "settings.py")
        for file, text in zip(files, (b"volume = 3\r\n", b"volume = 70\n")):
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes(text)
        paths = user_state.StatePaths(self.local, self.global_, "prompt_installed")
        for shipped, expected in ((b"volume = 3\n", "installed"), (b"volume = 1\n", "prompt_installed")):
            selected = user_state.data_storage(paths, settings_files=files, default_settings=shipped)
            self.assertEqual(selected.mode, expected)

    def test_prompt_copies_a_single_existing_profile_to_the_preferred_location(self):
        choose = mock.Mock()
        local = self.open("prompt_portable", defaults={"width": 10}, choose=choose)
        self.assertEqual(local.path, self.local / "gui-state.json")
        local.save()

        installed = self.open("prompt_installed", choose=choose)
        self.assertEqual((installed.path, installed.values), (self.global_ / "gui-state.json", {"width": 10}))
        self.assertTrue(local.path.is_file())
        choose.assert_not_called()

    def test_prompt_can_use_either_profile_once_then_overwrite_with_a_backup(self):
        local = self.open("portable")
        local.values["color"] = "green"
        local.save()
        installed = self.open("installed", choose=lambda *_: 1)
        installed.values["color"] = "blue"
        installed.save()

        choose = mock.Mock(side_effect=[0, 1, 2, 0])
        self.assertEqual(self.open("prompt_installed", choose=choose).path, local.path)
        self.assertEqual(self.open("prompt_installed", choose=choose).path, installed.path)
        self.assertEqual(
            choose.call_args.args[1], ("Use local once", "Use per-user once", "Overwrite...", "Start fresh...")
        )
        replaced = self.open("prompt_installed", choose=choose)
        self.assertEqual((replaced.path, replaced.values), (installed.path, {"color": "green"}))
        (backup,) = tuple(installed.path.parent.glob("backups/*.json"))
        self.assertEqual(json.loads(backup.read_text(encoding="utf-8"))["values"], {"color": "blue"})
        replaced.values["color"] = "yellow"
        replaced.save()
        self.assertEqual(self.open("prompt_installed", choose=choose).values, {"color": "yellow"})
        self.assertEqual(choose.call_count, 4)

    def test_qt_dock_version_mismatch_restores_geometry_and_preserves_original_snapshot(self):
        state = self.open()
        original = _ExampleWindow(b"position", b"docks")
        state.save_qt_window(original, layout_version=1)
        state.save()
        restored = _ExampleWindow(b"default-position", b"default-docks")
        self.assertTrue(state.restore_qt_window(restored, layout_version=1))
        self.assertEqual((restored.geometry, restored.docks), (b"position", b"docks"))

        restored = _ExampleWindow(b"default-position", b"default-docks")
        self.assertFalse(state.restore_qt_window(restored, layout_version=2))
        self.assertEqual((restored.geometry, restored.docks), (b"position", b"default-docks"))
        self.assertEqual(len(list(state.path.parent.glob("backups/*.json"))), 1)


class _ExampleWindow:
    def __init__(self, geometry: bytes, docks: bytes) -> None:
        self.geometry = geometry
        self.docks = docks

    def saveGeometry(self) -> bytes:
        return self.geometry

    def restoreGeometry(self, geometry: bytes) -> bool:
        self.geometry = geometry
        return True

    def saveState(self, version: int) -> bytes:
        return bytes([version]) + self.docks

    def restoreState(self, state: bytes, version: int) -> bool:
        self.docks = state[1:]
        return state[0] == version


if __name__ == "__main__":
    unittest.main()
