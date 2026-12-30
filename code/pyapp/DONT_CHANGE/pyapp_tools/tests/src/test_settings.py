"""developer_settings.py: validation, friendly errors, and editing without damaging the file."""

from __future__ import annotations

import ast
import codecs
import importlib.util
import io
import os
import py_compile
import re
import tempfile
import types
import unittest
from contextlib import ExitStack
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Set, Tuple
from unittest import mock

import support
from project_location import CODE, DONT_CHANGE

# isort: split

from pyapp.DONT_CHANGE.scripts import entrypoint
from pyapp.DONT_CHANGE.scripts.errors import SettingsError, SetupError
from pyapp.DONT_CHANGE.scripts.settings import config, settings_edit, settings_validation
from pyapp.DONT_CHANGE.scripts.settings.settings_defaults import comparison_revisions, settings_difference


def append(lines: Iterable[str]) -> Callable[[str], str]:
    return lambda text: text + "".join(line + "\r\n" for line in lines)


class ValidationTests(unittest.TestCase):
    def test_existing_prompt_mode_is_loaded_as_prompt_installed(self):
        load_config = config.settings
        with support.temporary_settings(append(['user_state_mode = "prompt"'])) as (_, load):
            module = load()
            with mock.patch.object(config.importlib, "import_module", return_value=module):
                self.assertEqual(load_config().user_state_mode, "prompt_installed")
            settings_validation.validate(module)

    def test_new_launch_settings_reject_invalid_types_and_choices(self):
        for name, value in (
            ("working_directory", None),
            ("github_compilation_preset", ["pyinstaller-exe", "pyinstaller-exe"]),
            ("github_compilation_preset", ["pyinstaller-exe", ""]),
            ("github_compilation_preset", ["pyinstaller-exe", False]),
            ("github_compilation_preset", "pyinstaller-exe"),
            ("github_compilation_preset", ""),
            ("after_interpreter_crash_script", None),
            ("keyboard_interrupt_action", "block"),
            ("start_with_windows", 1),
            ("start_with_windows", "gui"),
            ("show_splash_screen_for_no_terminal_start", "yes"),
            ("show_program_name_banner", "yes"),
            ("splash_screen_messages", "Loading"),
            ("windows_startup_launch_mode", "gui"),
        ):
            with self.subTest(name=name), support.temporary_settings(append([f"{name} = {value!r}"])) as (
                _,
                load,
            ), self.assertRaisesRegex(SettingsError, name):
                settings_validation.validate(load())

    def test_github_compilation_accepts_multiple_preset_names(self):
        line = 'github_compilation_preset = ["nuitka-exe-optimized", "custom-pyinstaller-exe"]'
        with support.temporary_settings(append([line])) as (_, load):
            settings_validation.validate(load())

    def test_hide_root_items_requires_root_names_and_booleans(self):
        with support.temporary_settings(append(['hide_root_items = {"AGENTS.md": False, ".github": True}'])) as (
            _,
            load,
        ):
            settings_validation.validate(load())
        for entries in (
            {"../outside": True},
            {"sub\\file": False},
            {"C:relative": True},
            {".. ": True},
            {"file": "yes"},
        ):
            with self.subTest(entries=entries), support.temporary_settings(
                append([f"hide_root_items = {entries!r}"])
            ) as (_, load), self.assertRaisesRegex(SettingsError, "hide_root_items"):
                settings_validation.validate(load())

    def test_jump_list_dictionary_and_mode_labels_are_validated(self):
        for entries, labels, invalid in (
            (
                {"no_terminal": "auto", "SEPARATOR_2": "auto", "logs": "off", "always_on_top": "on"},
                {"terminal": ""},
                "",
            ),
            ({"always_on_top": "auto"}, {"terminal": ""}, "taskbar_jump_list"),
            ({"START_MODES": "auto"}, {"terminal": ""}, "taskbar_jump_list"),
            ({"SEPARATOR": "auto"}, {"terminal": ""}, "taskbar_jump_list"),
            (["logs", "settings"], {"terminal": ""}, "taskbar_jump_list"),
            ({"logs": "auto"}, {"START_MODES": "Others"}, "jump_list_labels"),
            ({"SEPARATOR_0": "auto"}, {"terminal": ""}, "taskbar_jump_list"),
            ({"logs": True}, {"terminal": ""}, "taskbar_jump_list"),
            ({"logs": "auto"}, {"terminal": " "}, "jump_list_labels"),
        ):
            lines = [f"taskbar_jump_list = {entries!r}", f"jump_list_labels = {labels!r}"]
            with self.subTest(entries=entries, labels=labels), support.temporary_settings(append(lines)) as (_, load):
                if invalid:
                    with self.assertRaisesRegex(SettingsError, invalid):
                        settings_validation.validate(load())
                else:
                    settings_validation.validate(load())

    def test_github_repository_and_app_version_are_checked(self):
        for lines, problem in (
            (['github_repository = "github.com/you/app"'], "github_repository"),
            (['app_version = "beta"'], "app_version"),
            (["check_for_app_updates = 1"], "check_for_app_updates"),
        ):
            with self.subTest(lines=lines), support.temporary_settings(append(lines)) as (
                _,
                load,
            ), self.assertRaisesRegex(SettingsError, problem):
                settings_validation.validate(load())
        # Update checks are on by default: without app_version they are simply off, not an error.
        with support.temporary_settings(append(['github_repository = "you/app"', "app_version = None"])) as (
            _,
            load,
        ):
            settings_validation.validate(load())

    def test_settings_fstrings_resolve_program_name_once_and_missing_titles_use_project_name(self):
        def renamed(text: str) -> str:
            return text.replace('program_name = "PyApp-Template"', 'program_name = "Example {app}"')

        with support.temporary_settings(renamed) as (_, load):
            s = load()
            settings_validation.validate(s)
            self.assertEqual(s.terminal_title_after_success, "[Finished] Example {app}")
            self.assertEqual(s.windows_notification_title, "Example {app}")
            self.assertEqual(s.windows_notification_message_on_success, "Example {app} finished successfully.")
        old = types.SimpleNamespace(program_name="Older {app}")
        config.fill_missing_settings(old)
        self.assertIsNone(old.terminal_opacity)
        self.assertEqual(old.terminal_title_after_failure, "[Failure] Older {app}")

    def test_terminal_alpha_range_and_types(self):
        for value in (None, 0.001, 0.8, 1):
            with self.subTest(value=value), support.temporary_settings(append([f"terminal_opacity = {value!r}"])) as (
                _,
                load,
            ):
                settings_validation.validate(load())
        for expression in ('"0.8"', '""', "True", "0", "-0.1", "1.01", 'float("nan")', 'float("inf")'):
            with self.subTest(expression=expression), support.temporary_settings(
                append([f"terminal_opacity = {expression}"])
            ) as (_, load), self.assertRaisesRegex(SettingsError, "terminal_opacity"):
                settings_validation.validate(load())

    def test_window_switches_and_close_choices(self):
        for name in ("terminal_always_on_top", "always_on_top", "terminal_allow_minimize", "hide_maximize_button"):
            with self.subTest(name=name), support.temporary_settings(append([f'{name} = "yes"'])) as (
                _,
                load,
            ), self.assertRaisesRegex(SettingsError, name):
                settings_validation.validate(load())
        for value in ("prompt", "block", "close", "hide"):
            with self.subTest(value=value), support.temporary_settings(append([f"confirm_on_close = {value!r}"])) as (
                _,
                load,
            ):
                settings_validation.validate(load())
        with support.temporary_settings(append(['confirm_on_close = "ask"'])) as (_, load), self.assertRaisesRegex(
            SettingsError, "confirm_on_close"
        ):
            settings_validation.validate(load())

    def test_start_position_requires_a_boolean(self):
        with support.temporary_settings(append(['use_shortcut_start_folder = "yes"'])) as (_, load):
            with self.assertRaises(SettingsError) as raised:
                settings_validation.validate(load())
            self.assertIn("use_shortcut_start_folder", str(raised.exception))

    def test_completion_foreground_defaults_and_boolean_validation(self):
        for outcome, default in (("success", False), ("failure", True)):
            name = "bring_to_front_after_" + outcome
            with self.subTest(name=name), support.temporary_settings(lambda text: text) as (_, load):
                module = load()
                config.fill_missing_settings(module)
                self.assertIs(getattr(module, name), default)

            def without_list(text: str, name: str = name, setting: str = "on_" + outcome) -> str:
                return re.sub(rf"(?m)^{setting}\b.*$", f'{name} = "yes"', text)

            with self.subTest(name=name), support.temporary_settings(without_list) as (_, load):
                with self.assertRaises(SettingsError) as raised:
                    settings_validation.validate(load())
                self.assertIn(name, str(raised.exception))

    def test_packages_accepts_only_strings(self):
        empty_list: List[str] = []
        for value in (["requests", "numpy>=2"], empty_list, ("requests",), None, 42):
            with self.subTest(value=value), support.temporary_settings(append([f"packages = {value!r}"])) as (_, load):
                module = load()
                with self.assertRaises(SettingsError) as raised:
                    settings_validation.validate(module)
                self.assertIn("packages", str(raised.exception))
                self.assertIn("requirements string", str(raised.exception))
                with self.assertRaises(SettingsError):
                    config.all_packages(module)
        for value in ("", "requests", "requests\nnumpy>=2\n"):
            with self.subTest(value=value), support.temporary_settings(append([f"packages = {value!r}"])) as (_, load):
                module = load()
                settings_validation.validate(module)
                self.assertEqual(module.packages, value)
                self.assertEqual(config.all_packages(module), value.splitlines())

    DISABLED_TEXT_SETTINGS = (
        "requirements_path",
        "user_settings_path",
        "open_folder_path",
        "log_path",
        "crash_log_path",
        "print_prefix",
        "input_prefix",
        "log_print_prefix",
        "log_input_prefix",
        "terminal_bg_color",
        "terminal_text_color",
        "windows_terminal_tab_color",
        *config.SHORTCUT_NAME_SETTINGS,
    )

    def test_empty_strings_disable_optional_text_settings(self):
        with support.temporary_settings(append(f'{name} = ""' for name in self.DISABLED_TEXT_SETTINGS)) as (_, load):
            module = load()
            settings_validation.validate(module)
            self.assertEqual(config.requirements_file_entries(module), [])
            self.assertIsNone(config.requirements_file_path(module))
            for name in self.DISABLED_TEXT_SETTINGS:
                self.assertEqual(getattr(module, name), "", name)

    def test_empty_user_settings_path_reports_that_the_feature_is_disabled(self):
        from pyapp.DONT_CHANGE.scripts.actions import open_file

        with support.temporary_settings(append(['user_settings_path = ""'])) as (_, load), mock.patch.object(
            open_file, "settings", load
        ), mock.patch.object(open_file.sys, "argv", ["open_file.py", "settings"]), self.assertRaises(
            SettingsError
        ) as raised:
            open_file.main()
        self.assertIn('user_settings_path is ""', str(raised.exception))

    def test_settings_shortcut_seeds_and_preserves_the_installed_file(self):
        from pyapp.DONT_CHANGE.scripts.actions import open_file

        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "settings.py"
            source.write_bytes(b"color = 'blue'\r\n")
            installed = Path(folder) / "installed"
            configured = append(
                [
                    'user_state_mode = "installed"',
                    f"user_data_folder = {str(installed)!r}",
                    f"user_settings_path = {str(source)!r}",
                ]
            )
            with support.temporary_settings(configured) as (_, load), mock.patch.object(
                open_file, "settings", load
            ), mock.patch.object(open_file.sys, "argv", ["open_file.py", "settings"]), mock.patch.object(
                open_file, "open_in_editor"
            ) as editor:
                open_file.main()
                target = installed / "settings.py"
                editor.assert_called_once_with(str(target))
                self.assertEqual(target.read_bytes(), source.read_bytes())
                target.write_bytes(b"color = 'green'\r\n")
                open_file.main()
                self.assertEqual(target.read_bytes(), b"color = 'green'\r\n")
                self.assertEqual(source.read_bytes(), b"color = 'blue'\r\n")

    def test_the_folder_shortcut_opens_open_folder_path_and_creates_it(self):
        from pyapp.DONT_CHANGE.scripts.actions import open_folder

        argv = mock.patch.object(open_folder.sys, "argv", ["open_folder.py", "folder"])
        with support.temporary_settings(append(['open_folder_path = ""'])) as (_, load), mock.patch.object(
            open_folder, "settings", load
        ), argv, self.assertRaises(SettingsError) as raised:
            open_folder.main()
        self.assertIn('open_folder_path is ""', str(raised.exception))
        with tempfile.TemporaryDirectory() as folder:
            target = str(Path(folder) / "captures")
            with support.temporary_settings(append([f"open_folder_path = {target!r}"])) as (_, load), mock.patch.object(
                open_folder, "settings", load
            ), argv, mock.patch.object(open_folder.os, "startfile", create=True) as startfile:
                open_folder.main()
            startfile.assert_called_once_with(target)
            self.assertTrue(Path(target).is_dir())

    def test_open_folder_path_can_start_in_documents(self):
        from pyapp.DONT_CHANGE.scripts.actions import open_folder

        setting = config.with_program_name("{documents}/{program_name}", "My: App")
        self.assertEqual(setting, "{documents}/My_ App")
        with mock.patch.object(open_folder, "documents_folder", return_value=Path("C:/Docs")):
            self.assertEqual(open_folder.open_folder(setting), "C:\\Docs\\My_ App")
            self.assertEqual(open_folder.open_folder("{documents}"), "C:\\Docs")

    def test_the_help_shortcut_opens_help_url(self):
        from pyapp.DONT_CHANGE.scripts.actions import open_file

        argv = mock.patch.object(open_file.sys, "argv", ["open_file.py", "help"])
        for value, opened in (("", False), ("no such file.md", False), ("https://example.com/help", True)):
            with self.subTest(value=value), support.temporary_settings(append([f"help_url_or_path = {value!r}"])) as (
                _,
                load,
            ), mock.patch.object(open_file, "settings", load), argv, mock.patch.object(
                open_file.os, "startfile", create=True
            ) as startfile:
                if opened:
                    open_file.main()
                    startfile.assert_called_once_with(value)
                else:
                    self.assertRaisesRegex(SettingsError, "help_url_or_path", open_file.main)
                    startfile.assert_not_called()

    def test_none_is_rejected_with_the_empty_string_alternative(self):
        with support.temporary_settings(append(f"{name} = None" for name in self.DISABLED_TEXT_SETTINGS)) as (
            _,
            load,
        ), self.assertRaises(SettingsError) as raised:
            settings_validation.validate(load())
        message = str(raised.exception)
        for name in self.DISABLED_TEXT_SETTINGS:
            with self.subTest(name=name):
                diagnostic = next(
                    line for line in message.splitlines() if re.match(re.escape(name) + r"(?:\s*=|:)", line.strip())
                )
                self.assertIn('""', diagnostic)
                self.assertNotIn("or None", diagnostic)

    def test_shipped_settings_are_valid(self):
        with support.temporary_settings() as (_, load):
            settings_validation.validate(load())

    def test_wrong_values_are_reported_by_name(self):
        bad = [
            'on_failure = ["sound", "explode"]',
            'on_success = "close"',
            'on_ctrl_c = ["sound"]',
            "print_prefix = 5",
            'terminal_shortcut_name = "  "',
            "stop_timeout_seconds = -1",
            'instance_policy = "sometimes"',
            'main_script_path = "notes.txt"',
            'main_environment = {"A": 1}',
            'packages = ["requests", "  "]',
        ]
        with support.temporary_settings(append(bad)) as (_, load), self.assertRaises(SettingsError) as raised:
            settings_validation.validate(load())
        message = str(raised.exception)
        for line in bad:
            self.assertIn(line.split(" =")[0], message)

    def test_uv_version_must_be_readable_by_the_bootstrap(self):
        def with_uv_version(value: str) -> Callable[[str], str]:
            # Replaced, not appended: a [bootstrap] setting may be defined only once.
            return lambda text: re.sub(r"(?m)^uv_version = .*$", f'uv_version = "{value}"', text)

        for value in (">=0..9", "1.", "0.11.32,,>="):
            with self.subTest(value=value), support.temporary_settings(with_uv_version(value)) as (_, load):
                with self.assertRaises(SettingsError) as raised:
                    settings_validation.validate(load())
                self.assertIn("uv_version", str(raised.exception))
        for value in ("", "0.11.32", ">=0.9,<1", "~=0.11", "==0.11.32, !=0.11.31"):
            with self.subTest(value=value), support.temporary_settings(with_uv_version(value)) as (_, load):
                self.assertEqual(load().uv_version, value)
                settings_validation.validate(load())

    def test_terminal_colors(self):
        code = config.terminal_color_code
        # `color 9` would make the text light blue: a missing half is the console default instead.
        self.assertEqual((code("9", ""), code("", "F"), code("9", "F"), code("", "")), ("97", "0F", "9F", ""))
        for lines in (
            ['terminal_bg_color = "9"', 'terminal_text_color = "9"'],
            ['terminal_bg_color = "7"', 'terminal_text_color = ""'],
        ):
            with self.subTest(lines=lines), support.temporary_settings(append(lines)) as (_, load):
                with self.assertRaises(SettingsError) as raised:
                    settings_validation.validate(load())
                self.assertIn("terminal_bg_color and terminal_text_color", str(raised.exception))

    def test_stop_timeout_must_be_finite(self):
        for value in ('float("inf")', 'float("nan")', "-0.5"):
            with self.subTest(value=value):
                line = f"stop_timeout_seconds = {value}"
                with support.temporary_settings(append([line])) as (_, load), self.assertRaises(SettingsError):
                    settings_validation.validate(load())
        finite = append(["stop_timeout_seconds = 0", "stop_timeout_seconds = 2.5"])
        with support.temporary_settings(finite) as (_, load):
            settings_validation.validate(load())

    def test_execution_timeout_is_none_or_positive(self):
        for value in ("0", "-1", 'float("inf")', '"10"', "True"):
            with self.subTest(value=value):
                line = f"execution_timeout_seconds = {value}"
                with support.temporary_settings(append([line])) as (_, load), self.assertRaises(SettingsError):
                    settings_validation.validate(load())
        for value in ("None", "0.5", "3600"):
            with self.subTest(value=value), support.temporary_settings(
                append([f"execution_timeout_seconds = {value}"])
            ) as (_, load):
                settings_validation.validate(load())

    def test_the_bootstrap_tags_name_exactly_the_settings_the_bootstrap_reads(self):
        # "[bootstrap]" in a setting's comment tells people its extra rules (validated below).
        tagged: Set[str] = set()
        comments: List[str] = []
        for line in (CODE / "pyapp" / "developer_settings.py").read_text(encoding="utf-8").splitlines():
            if line.startswith("#"):
                comments.append(line)
                continue
            assignment = re.match(r"(\w+)\s*(?::[^=]*)?=", line)
            if assignment and any("[bootstrap]" in comment for comment in comments):
                tagged.add(assignment.group(1))
            comments = []
        self.assertEqual(sorted(tagged), sorted(config.BOOTSTRAP_SETTINGS))

    def test_bootstrap_settings_must_be_unique_and_unindented(self):
        lines = ['uv_cache = "local"', "if True:", '    uv_prefer = "local"']
        with support.temporary_settings(append(lines)):
            problems = settings_validation._bootstrap_literal_problems()
        self.assertTrue(any("uv_cache is set 2 times" in p for p in problems), problems)
        self.assertTrue(any(p.startswith("uv_prefer (line") for p in problems), problems)

    def test_errors_in_the_file_get_a_line_number_instead_of_a_traceback(self):
        def typo(text: str):
            return text.replace("start_menu_shortcuts = True", "start_menu_shortcuts = Ture")

        with support.temporary_settings(typo) as (_, load):
            try:
                load()
            except NameError as error:  # not assertRaises: it drops the traceback that is inspected
                problem = entrypoint.settings_file_problem(error)
            else:
                self.fail("the typo did not raise NameError")
        self.assertIsNotNone(problem)
        self.assertIn("NameError", problem)
        self.assertRegex(problem, r"line \d+")
        self.assertIn("capital letter", problem)

    def test_syntax_error_with_a_path_filename_reports_the_settings_line(self):
        filename = Path("app") / "developer_settings.py"
        error = SyntaxError("invalid syntax", (None, 7, 1, "invalid"))
        with mock.patch.object(error, "filename", filename):
            message = entrypoint.settings_file_problem(error)
        self.assertIn("line 7", message or "")
        self.assertIn(str(filename), message or "")
        self.assertIsNone(entrypoint.settings_file_problem(SyntaxError("no filename")))

    def test_errors_elsewhere_are_not_blamed_on_the_settings(self):
        self.assertIsNone(entrypoint.settings_file_problem(ValueError("x")))


class SetupUserSettingsTests(unittest.TestCase):
    def setUp(self):  # pyrefly: ignore[missing-override-decorator]
        from pyapp.DONT_CHANGE.scripts.actions import setup
        from pyapp.DONT_CHANGE.scripts.app_api import app_data

        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        self.installed = root / "installed"
        self.generated = root / "code" / "pyapp" / "generated"
        self.portable = self.generated.parents[1] / "settings.py"
        self.source = self.generated.parent / "default_settings.py"
        self.source.parent.mkdir(parents=True)
        self.source.write_bytes(b"color = 'blue'\r\n")
        self.target = self.installed / "settings.py"
        self.settings = types.SimpleNamespace(
            program_name="Example",
            user_state_id="example.setup",
            user_data_folder=str(self.installed),
            user_settings_path="../settings.py",
            user_state_mode="prompt_installed",
        )
        self.setup = setup
        context = ExitStack()
        self.addCleanup(context.close)
        context.enter_context(mock.patch.dict(os.environ, {"LOCALAPPDATA": str(root / "local")}))
        context.enter_context(
            mock.patch.object(setup, "DEV_SETTINGS_PATH", str(self.generated.parent / "developer_settings.py"))
        )
        context.enter_context(mock.patch.object(app_data.paths, "GENERATED_DIR", str(self.generated)))
        self.stdin = context.enter_context(mock.patch.object(setup.sys, "stdin"))
        self.stdin.isatty.return_value = True
        self.choose = context.enter_context(mock.patch("pyapp.DONT_CHANGE.scripts.standalone.user_state._ask"))
        context.enter_context(mock.patch.object(setup, "print_info"))

    def test_setup_seeds_shipped_defaults_and_keeps_user_edits_on_rerun(self):
        self.assertEqual(self.setup._prepare_user_settings(self.settings), self.installed)
        self.assertEqual(self.target.read_bytes(), self.source.read_bytes())
        self.target.write_bytes(b"color = 'green'\r\n")
        self.assertEqual(self.setup._prepare_user_settings(self.settings), self.installed)
        self.assertEqual(self.target.read_bytes(), b"color = 'green'\r\n")
        self.assertEqual(self.source.read_bytes(), b"color = 'blue'\r\n")
        self.assertFalse(self.portable.exists())
        self.choose.assert_not_called()

    def test_a_blocked_data_folder_keeps_the_settings_in_the_project(self):
        self.installed.write_text("Blocks the folder", encoding="utf-8")
        with mock.patch("sys.stderr", io.StringIO()):
            self.assertIsNone(self.setup._prepare_user_settings(self.settings))
        self.assertEqual(self.portable.read_bytes(), self.source.read_bytes())
        self.settings.user_state_mode = "installed"
        with self.assertRaisesRegex(SetupError, "user_state_mode") as raised:
            self.setup._prepare_user_settings(self.settings)
        self.assertIn(str(self.installed), str(raised.exception))

    def test_an_older_project_moves_its_settings_once_and_does_not_ask_after_an_edit(self):
        self.source.unlink()  # no default_settings.py: code/settings.py is also what the app ships
        self.portable.write_bytes(b"color = 'green'\r\n")
        self.assertEqual(self.setup._prepare_user_settings(self.settings), self.installed)
        self.assertEqual(self.target.read_bytes(), b"color = 'green'\r\n")
        self.target.write_bytes(b"color = 'red'\r\n")
        self.assertEqual(self.setup._prepare_user_settings(self.settings), self.installed)
        self.assertEqual(self.portable.read_bytes(), b"color = 'green'\r\n")
        self.choose.assert_not_called()
        # An edit of the old file must not be ignored silently.
        later = self.target.stat().st_mtime + 10
        os.utime(self.portable, (later, later))
        self.choose.return_value = 1
        self.assertIsNone(self.setup._prepare_user_settings(self.settings))
        self.choose.assert_called_once()

    def test_prompt_portable_setup_creates_the_editable_project_file(self):
        self.settings.user_state_mode = "prompt_portable"
        self.assertIsNone(self.setup._prepare_user_settings(self.settings))
        self.assertEqual(self.portable.read_bytes(), self.source.read_bytes())
        self.assertFalse(self.installed.exists())
        self.choose.assert_not_called()

    def test_prompt_copies_a_sole_edited_file_to_the_preferred_location(self):
        for mode, existing, missing in (
            ("prompt_installed", self.portable, self.target),
            ("prompt_portable", self.target, self.portable),
        ):
            with self.subTest(mode=mode):
                self.settings.user_state_mode = mode
                existing.parent.mkdir(parents=True, exist_ok=True)
                existing.write_bytes(b"color = 'green'\r\n")
                self.setup._prepare_user_settings(self.settings)
                self.assertEqual(missing.read_bytes(), existing.read_bytes())
                missing.unlink()
                existing.unlink()
        self.choose.assert_not_called()

    def test_setup_prompts_when_user_copies_differ_and_preserves_both(self):
        self.installed.mkdir()
        self.target.write_bytes(b"color = 'green'\n")
        self.portable.write_bytes(b"color = 'yellow'\n")
        self.choose.return_value = 1
        self.assertIsNone(self.setup._prepare_user_settings(self.settings))
        self.choose.assert_called_once()
        self.assertEqual(self.portable.read_bytes(), b"color = 'yellow'\n")
        self.assertEqual(self.target.read_bytes(), b"color = 'green'\n")

        self.stdin.isatty.return_value = False
        self.setup._prepare_user_settings(self.settings)
        self.choose.assert_called_once()
        self.assertFalse(self.generated.exists())

        self.target.write_bytes(b"color = 'yellow'\r\n")
        self.stdin.isatty.return_value = True
        self.assertEqual(self.setup._prepare_user_settings(self.settings), self.installed)
        self.choose.assert_called_once()


class FolderShortcutNameTests(unittest.TestCase):
    def test_the_folder_token_names_the_shortcut_after_open_folder_path(self):
        self.assertEqual(config.with_folder_name("App (<folder>)", "..\\..\\captures"), "App (Captures)")
        self.assertEqual(config.with_folder_name("App (<folder>)", "D:/data/run logs/"), "App (Run logs)")
        self.assertEqual(config.with_folder_name("App (<folder>)", ""), "App (Folder)")
        self.assertEqual(config.with_folder_name("App (<folder>)", "{documents}"), "App (Documents)")
        self.assertEqual(config.with_folder_name("App (Data)", "x"), "App (Data)")


class DefaultsTests(unittest.TestCase):
    """Settings missing in an older developer_settings.py fall back to data/developer_settings_default.py."""

    DEFAULTS = DONT_CHANGE / "data" / "developer_settings_default.py"

    def test_defaults_file_is_complete_and_valid(self):
        defaults = self.DEFAULTS.read_text(encoding="utf-8")
        with support.temporary_settings(lambda text: defaults) as (_, load):
            settings_validation.validate(load())

    def test_defaults_file_is_identical_to_the_shipped_settings(self):
        for revision in comparison_revisions():
            with self.subTest(revision=revision):
                difference = settings_difference(CODE.parent, revision)
                if difference:
                    self.fail(difference)

    def test_missing_settings_get_their_defaults(self):
        def drop(text: str):
            text = re.sub(r"(?m)^start_window\b.*\n", "", text)
            text = re.sub(r"(?m)^bring_to_front_on_first_print\b.*\n", "", text)
            text = re.sub(r"(?m)^terminal_shortcut_name\b.*\n", "", text)
            return text.replace('program_name = "PyApp-Template"', 'program_name = "Other App"')

        with support.temporary_settings(drop) as (_, load):
            module = load()
            filled = config.fill_missing_settings(module)
            self.assertEqual(
                sorted(filled), ["bring_to_front_on_first_print", "start_window", "terminal_shortcut_name"]
            )
            self.assertEqual(module.start_window, "normal")
            self.assertIs(module.bring_to_front_on_first_print, False)
            self.assertEqual(module.terminal_shortcut_name, "Other App")  # f"{program_name}" of the project
            settings_validation.validate(module)

    def test_an_app_from_before_the_change_version_entry_shows_it(self):
        cases: List[Tuple[Dict[str, str], List[str]]] = [
            ({"check_for_updates": "on", "restart": "on"}, ["check_for_updates", "change_version", "restart"]),
            ({"check_for_updates": "on", "change_version": "off"}, ["check_for_updates", "change_version"]),
            ({"check_for_updates": "off"}, ["check_for_updates"]),
            ({}, []),
        ]
        for menu, expected in cases:
            module = types.SimpleNamespace(taskbar_jump_list=menu)
            config._add_newer_menu_entries(module)
            with self.subTest(menu=menu):
                self.assertEqual(list(module.taskbar_jump_list), expected)
                self.assertEqual(
                    module.taskbar_jump_list.get("change_version"),
                    menu.get("change_version", "on" if len(expected) > len(menu) else None),
                )

    def test_the_older_log_paths_still_work_without_being_listed(self):
        with support.temporary_settings(append(['log_path = "..\\\\own\\\\app.txt"'])) as (_, load):
            module = load()
            self.assertEqual(config.fill_missing_settings(module), [])
            settings_validation.validate(module)
            self.assertEqual(module.log_path, "..\\own\\app.txt")
            self.assertEqual(module.crash_log_path, config.OLDER_SETTINGS["crash_log_path"])
        self.assertEqual(set(config.OLDER_SETTINGS) & set(config.default_setting_expressions()), set())

    def test_the_log_file_names_set_the_names_in_the_log_folders(self):
        with support.temporary_settings(append(['log_file_name = "app_%Y.log"'])) as (_, load):
            module = load()
            config.fill_missing_settings(module)
            settings_validation.validate(module)
            self.assertEqual(module.log_path, "..\\..\\logs\\app_%Y.log")
            self.assertEqual(module.crash_log_path, config.OLDER_SETTINGS["crash_log_path"])
        for bad in ("", "logs/app.txt", "..\\app.txt", "%H:%M.txt", "%D.txt", "%Q.txt", 'a"b.txt', None):
            line = f"log_file_name = {bad!r}"
            with self.subTest(name=bad), support.temporary_settings(append([line])) as (
                _,
                load,
            ), self.assertRaisesRegex(SettingsError, "log_file_name"):
                settings_validation.validate(load())

    def test_an_older_log_path_needs_no_note_about_the_file_name(self):
        def older(text: str) -> str:
            return re.sub(r"(?m)^log_file_name\b.*\n", "", text) + '\nlog_path = "own.txt"\n'

        with support.temporary_settings(older) as (_, load):
            module = load()
            self.assertEqual(config.fill_missing_settings(module), [])
            self.assertEqual(module.log_path, "own.txt")

    def test_settings_that_others_replaced_still_work(self):
        def older(text: str) -> str:
            return re.sub(r"(?m)^start_window\b.*\n", "", text) + "\n"

        cases = (
            ("start_minimized = True", "start_window", "minimized"),
            ("start_minimized = True\nstart_maximized = True", "start_window", "maximized"),
            ("start_minimized = False\nstart_maximized = False", "start_window", "normal"),
            ("use_shortcut_start_folder = True", "working_directory", "<shortcut>"),
            ('use_shortcut_start_folder = True\nworking_directory = ".."', "working_directory", ".."),
            ("use_shortcut_start_folder = False", "working_directory", ""),
            ("hide_minimize_button = True", "terminal_allow_minimize", False),
            ("hide_maximize_button = True", "terminal_allow_maximize", False),
            ("hide_minimize_button = False", "terminal_allow_minimize", True),
            ("allow_minimize = False", "terminal_allow_minimize", False),
            ("allow_maximize = False", "terminal_allow_maximize", False),
            ("allow_maximize = True", "terminal_allow_maximize", True),
            ("always_on_top = True", "terminal_always_on_top", True),
            ("always_on_top = False", "terminal_always_on_top", False),
            ('title_after_failure = "Oh no"', "terminal_title_after_failure", "[Failure] PyApp-Template"),
            ("start_with_windows = False", "start_with_windows", ""),
            ('start_with_windows = False\nwindows_startup_launch_mode = "browser"', "start_with_windows", ""),
            ("start_with_windows = True", "start_with_windows", "terminal"),
            ('start_with_windows = True\nwindows_startup_launch_mode = "browser"', "start_with_windows", "browser"),
            ('start_with_windows = "no_terminal"', "start_with_windows", "no_terminal"),
        )
        for lines, name, expected in cases:
            with self.subTest(lines=lines), support.temporary_settings(lambda text, own=lines: older(text) + own) as (
                _,
                load,
            ):
                module = load()
                filled = config.fill_missing_settings(module)
                settings_validation.validate(module)
                self.assertEqual(getattr(module, name), expected)
                self.assertEqual(filled, [] if "start_m" in lines else ["start_window"])

    def test_a_file_with_only_the_older_names_gets_no_note_about_the_new_ones(self):
        def older(text: str) -> str:
            text = re.sub(r"(?m)^terminal_(allow|always|title_after)_\w+ = .*\n", "", text)
            text += '\ntitle_after_success = "A"\ntitle_after_failure = "B"\ntitle_after_keyboard_interrupt = "C"'
            return text + "\nallow_minimize = False\nallow_maximize = True\nalways_on_top = True\n"

        with support.temporary_settings(older) as (_, load):
            module = load()
            self.assertEqual(config.fill_missing_settings(module), [])
            settings_validation.validate(module)
        names = ("terminal_allow_minimize", "terminal_allow_maximize", "terminal_always_on_top")
        self.assertEqual([getattr(module, name) for name in names], [False, True, True])
        titles = [getattr(module, "terminal_title_after_" + outcome) for outcome in config.OUTCOMES]
        self.assertEqual(titles, ["A", "B", "C"])

    def test_start_window_sets_the_state_the_launcher_reads(self):
        for value, minimized, maximized in (
            ("normal", False, False),
            ("minimized", True, False),
            ("maximized", False, True),
        ):
            with self.subTest(value=value), support.temporary_settings(append([f'start_window = "{value}"'])) as (
                _,
                load,
            ):
                module = load()
                settings_validation.validate(module)
                self.assertEqual((module.start_minimized, module.start_maximized), (minimized, maximized))
        for line in ('start_window = "big"', "start_minimized = True"):  # unknown, and both the new and an older one
            with self.subTest(line=line), support.temporary_settings(append([line])) as (_, load):
                module = load()
                config.fill_missing_settings(module)
                with self.assertRaisesRegex(SettingsError, "start_window"):
                    settings_validation.validate(module)

    def test_event_lists_become_one_switch_per_action(self):
        with support.temporary_settings(append(['on_failure = ["notify", "open_crash_log"]'])) as (_, load):
            module = load()
            config.fill_missing_settings(module)
            settings_validation.validate(module)
        on = {action for action, name in config.EVENT_ACTIONS["on_failure"].items() if getattr(module, name)}
        self.assertEqual(on, {"notify", "open_crash_log"})
        self.assertIs(module.close_after_success, True)  # on_success = ["close"] as shipped
        self.assertIs(module.close_after_keyboard_interrupt, False)

    def test_an_app_from_before_the_event_lists_keeps_its_switches(self):
        def older(text: str) -> str:
            text = re.sub(r"(?m)^on_(success|failure|ctrl_c)\b.*\n", "", text)
            return text + "\nplay_sound_after_failure = False\nclose_after_success = False\n"

        with support.temporary_settings(older) as (_, load):
            module = load()
            filled = config.fill_missing_settings(module)
            settings_validation.validate(module)
        self.assertEqual(filled, ["on_ctrl_c"], "no note about lists whose switches the app sets")
        self.assertIs(module.play_sound_after_failure, False)
        self.assertIs(module.close_after_success, False)
        self.assertIs(module.bring_to_front_after_failure, True, "the default for what the app does not set")

    def test_a_list_and_one_of_its_older_switches_is_a_problem(self):
        with support.temporary_settings(append(["play_sound_after_failure = True"])) as (_, load):
            module = load()
            config.fill_missing_settings(module)
            with self.assertRaises(SettingsError) as raised:
                settings_validation.validate(module)
        self.assertIn("on_failure replaces play_sound_after_failure", str(raised.exception))

    def test_editing_a_missing_setting_appends_it(self):
        with support.temporary_settings(lambda text: re.sub(r"(?m)^uv_version\b.*\n", "", text)) as (path, load):
            settings_edit.edit_settings({"uv_version": ">=0.9"})
            self.assertEqual(load().uv_version, ">=0.9")
            self.assertIn("\r\n", path.read_bytes().decode("utf-8")[-20:])

    def test_bootstrap_defaults_match_the_defaults_file(self):
        scripts = (DONT_CHANGE / "scripts" / "bootstrap").glob("*.py")
        script = "\n".join(path.read_text(encoding="utf-8") for path in scripts)
        found = re.findall(r'setting\(settings, "(\w+)", ("[^"]*"|True|False)\)', script)
        self.assertGreaterEqual(len(found), 8)
        expressions = config.default_setting_expressions(str(self.DEFAULTS))
        for name, literal in found:
            expected = {"True": True, "False": False}.get(literal, literal.strip('"'))
            expression = expressions[name]
            if not isinstance(expression, ast.Constant):
                self.fail(f"The bootstrap default of {name} must be a literal.")
            self.assertEqual(expression.value, expected, f"default of {name} in scripts/bootstrap")


class MainScriptTests(unittest.TestCase):
    def check(self, relative: str):
        """Validate main_script_path pointing at a file below a temporary code folder."""
        with tempfile.TemporaryDirectory() as folder:
            code = Path(folder) / "code"
            script = code / relative
            script.parent.mkdir(parents=True)
            script.write_text("", encoding="utf-8")
            (code / "pyapp").mkdir(exist_ok=True)
            with support.temporary_settings(append([f'main_script_path = r"{script}"'])) as (
                _,
                load,
            ), mock.patch.object(settings_validation, "PYTHON_SCRIPTS_DIR", str(code)), mock.patch.object(
                config, "BACKEND_DIR", str(code / "pyapp")
            ):
                settings_validation.validate(load())

    def test_any_file_in_the_code_folder_is_allowed(self):
        self.check("start.py")
        self.check("app/gui/run.pyw")

    def test_the_backend_folder_is_refused(self):
        with self.assertRaises(SettingsError) as raised:
            self.check("pyapp/run.py")
        self.assertIn("main_script_path", str(raised.exception))

    def test_a_missing_file_is_refused(self):
        with support.temporary_settings(append(['main_script_path = "..\\\\no_such_file.py"'])) as (
            _,
            load,
        ), self.assertRaises(SettingsError) as raised:
            settings_validation.validate(load())
        self.assertIn("does not exist", str(raised.exception))
        self.assertIn("main_script_path", str(raised.exception))  # names the setting to fix

    def test_a_directory_is_not_reported_as_a_missing_path(self):
        with tempfile.TemporaryDirectory(suffix=".py") as folder:
            problem = settings_validation._main_script_problem(folder)
        self.assertIsNotNone(problem)
        self.assertIn("or is not a file", problem or "")

    def test_missing_shortcut_target_names_the_setting_and_both_remedies(self):
        from pyapp.DONT_CHANGE.scripts.actions import open_file

        for kind, setting_name in (("settings", "user_settings_path"), ("open_code", "main_script_path")):
            with self.subTest(kind=kind), support.temporary_settings(
                append([f'{setting_name} = "..\\\\no_such_file.py"', 'user_state_mode = "portable"'])
            ) as (_, load), mock.patch.object(open_file, "settings", load), mock.patch.object(
                open_file, "main_script_path", return_value="no_such_file.py"
            ), mock.patch.object(open_file.sys, "argv", ["open_file.py", kind]), mock.patch.object(
                open_file, "open_in_editor"
            ), self.assertRaises(SettingsError) as raised:
                open_file.main()
            self.assertIn(f"Change {setting_name}", str(raised.exception))
            self.assertIn("make sure the file exists at this path", str(raised.exception))


class EditingTests(unittest.TestCase):
    def test_edit_keeps_crlf_comments_and_writes_safe_literals(self):
        value = 'Flo\'s "App" C:\\x'

        def with_comment(text: str):
            return text + 'uv_cache = "global"  # trailing comment\r\n'

        with support.temporary_settings(with_comment) as (path, load):
            settings_edit.edit_settings({"program_name": value, "uv_cache": "local", "python_version": "3.13"})
            raw = path.read_bytes()
            module = load()
        self.assertEqual(raw.count(b"\n"), raw.count(b"\r\n"), "line endings changed")
        self.assertEqual(module.program_name, value)
        self.assertEqual(module.terminal_shortcut_name, value)  # f-strings still follow program_name
        self.assertEqual(module.uv_cache, "local")  # the last definition is the one Python uses
        self.assertIn(b'uv_cache = "local"  # trailing comment', raw)

    def test_a_byte_order_mark_is_accepted_and_kept(self):
        with support.temporary_settings(lambda text: "\ufeff" + text) as (path, load):
            settings_validation.validate(load())
            settings_edit.edit_settings({"python_version": "3.13"})
            self.assertEqual(load().python_version, "3.13")
            self.assertEqual(path.read_bytes().count(codecs.BOM_UTF8), 1)
            self.assertTrue(path.read_bytes().startswith(codecs.BOM_UTF8))

    def test_edit_keeps_parentheses_around_a_value_on_its_own_lines(self):
        def parenthesized(text: str):
            return text + '\r\nuv_version = (\r\n    "0.1.0"\r\n)  # note\r\nlast_line = 1\r\n'

        with support.temporary_settings(parenthesized) as (path, load):
            settings_edit.edit_settings({"uv_version": "0.2.0"})
            module = load()
            self.assertEqual((module.uv_version, module.last_line), ("0.2.0", 1))
            self.assertIn(")  # note", path.read_bytes().decode("utf-8"))

    def test_a_quick_edit_of_the_same_length_is_not_hidden_by_old_bytecode(self):
        with support.temporary_settings() as (path, load):
            settings_edit.edit_settings({"uv_cache": "local"})
            py_compile.compile(str(path), cfile=importlib.util.cache_from_source(str(path)))
            self.assertEqual(load().uv_cache, "local")
            modified = path.stat().st_mtime
            settings_edit.edit_settings({"uv_cache": "share"})  # same length
            # Same size and modification time as recorded in the .pyc: it would still look valid.
            os.utime(str(path), (modified, modified))
            self.assertEqual(load().uv_cache, "share")

    def test_strings_with_line_breaks_and_controls_stay_valid_python(self):
        value = 'a\nb\rc\td\x00e\x7f "q" \\ 名前 😀'
        with support.temporary_settings() as (path, load):
            settings_edit.edit_settings({"program_name": value})
            ast.parse(path.read_text(encoding="utf-8"))
            self.assertEqual(load().program_name, value)

    def test_values_that_cannot_be_written_leave_the_file_unchanged(self):
        with support.temporary_settings() as (path, _):
            before = path.read_bytes()
            for value in (float("inf"), float("nan")):
                with self.assertRaises(SettingsError):
                    settings_edit.edit_settings({"stop_timeout_seconds": value})
            self.assertEqual(path.read_bytes(), before)

    def test_package_entries_with_line_breaks_are_rejected_without_writing(self):
        block = ['packages = """', "requests", '"""']
        with support.temporary_settings(append(block)) as (path, _):
            before = path.read_bytes()
            with self.assertRaises(SettingsError):
                settings_edit.set_list_setting("packages", ["a\nb", "c"])
            self.assertEqual(path.read_bytes(), before)

    def test_package_string_round_trip_preserves_quotes_and_backslashes(self):
        packages = ['pywin32; sys_platform == "win32"', "requests>=2", "a\\b"]
        with support.temporary_settings() as (_, load):
            settings_edit.set_list_setting("packages", packages)
            self.assertIsInstance(load().packages, str)
            self.assertEqual(config.package_entries(load()), packages)
            settings_edit.set_list_setting("packages", [])
            self.assertIsInstance(load().packages, str)
            self.assertEqual(config.package_entries(load()), [])

    def test_pasted_requirements_with_hash_continuation_lines(self):
        text = (
            "numpy==1.0 \\\n    --hash=sha256:aa \\\n    --hash=sha256:bb\n"
            "    # via app\nrequests>=2,<3 \\\n    --hash=sha256:cc\n"
        )
        self.assertEqual(config.parse_requirements(text), ["numpy==1.0", "requests>=2,<3"])
        self.assertEqual(config.parse_requirements("last==1 \\\n  --hash=sha256:dd \\"), ["last==1"])

    def test_pasted_requirements_block(self):
        text = "# pasted\nrequests>=2  # via x\n\nnumpy==2.1 --hash=sha256:ab --hash=sha256:cd\npkg @ https://x.org/a#egg=pkg\n"
        self.assertEqual(
            config.parse_requirements(text), ["requests>=2", "numpy==2.1", "pkg @ https://x.org/a#egg=pkg"]
        )
        block = ['packages = """', "requests>=2  # via x", "numpy==2.1", '"""']
        with support.temporary_settings(append(block)) as (path, load):
            settings_validation.validate(load())
            settings_edit.set_list_setting("packages", ["a", "b>=1"])
            self.assertEqual(support.load_settings_file(path).packages.split(), ["a", "b>=1"])  # still a block

    def test_comments_in_a_requirements_block_survive_edits(self):
        block = [
            'packages = """',
            "# GUI",
            "requests>=2  # pinned because of the proxy bug",
            "",
            "# numerics",
            "numpy>=2",
            "scipy==1.0 --hash=sha256:aa",
            "six  # only for py2 code",
            '"""',
        ]
        with support.temporary_settings(append(block)) as (path, load):
            # Kept, upgraded (same package), removed and added entries at once.
            settings_edit.set_list_setting("packages", ["requests>=2", "numpy>=2.1", "scipy==1.0", "pillow"])
            self.assertEqual(config.package_entries(load()), ["requests>=2", "numpy>=2.1", "scipy==1.0", "pillow"])
            text = path.read_text(encoding="utf-8")
            expected = [
                "# GUI",
                "requests>=2  # pinned because of the proxy bug",
                "",
                "# numerics",
                "numpy>=2.1",
                "scipy==1.0 --hash=sha256:aa",
                "pillow",
                '"""',
            ]
            self.assertIn("\n".join(expected), text)
            self.assertNotIn("six", text)
            # Upgrading an entry keeps the comment that explains it.
            settings_edit.set_list_setting("packages", ["requests>=2.32", "numpy>=2.1", "scipy==1.0", "pillow"])
            self.assertIn("requests>=2.32  # pinned because of the proxy bug\n", path.read_text(encoding="utf-8"))
            # Removing every package keeps the notes, so they are there when packages come back.
            settings_edit.set_list_setting("packages", [])
            self.assertEqual(config.package_entries(load()), [])
            self.assertIn("# numerics", path.read_text(encoding="utf-8"))

    def test_a_block_with_backslashes_is_regenerated(self):
        """Written back between plain triple quotes, a backslash from an escape would change the value."""
        # Kept as is, the comment's "\t" and "\n" would become a tab and a line break: "ew" a package.
        block = ['packages = r"""', r"# built from C:\temp\new", "numpy", '"""']
        with support.temporary_settings(append(block)) as (_, load):
            settings_edit.set_list_setting("packages", ["requests"])
            self.assertEqual(config.package_entries(load()), ["requests"])

    def test_settings_keep_the_packages_string(self):
        module = types.SimpleNamespace(packages="requests\nnumpy>=2\n", MISSING_SETTINGS_FILLED_IN=[])
        with mock.patch.object(config.importlib, "import_module", return_value=module):
            self.assertEqual(config.settings().packages, "requests\nnumpy>=2\n")
            self.assertEqual(config.package_entries(config.settings()), ["requests", "numpy>=2"])

    def test_bad_line_in_a_block_is_named(self):
        block = ['packages = """', "requests", "-r base.txt", '"""']
        with support.temporary_settings(append(block)) as (_, load), self.assertRaises(SettingsError) as raised:
            settings_validation.validate(load())
        self.assertIn("-r base.txt", str(raised.exception))

    def test_unknown_setting_is_an_error(self):
        with support.temporary_settings(), self.assertRaises(SettingsError):
            settings_edit.edit_settings({"no_such_setting": 1})


if __name__ == "__main__":
    unittest.main()
