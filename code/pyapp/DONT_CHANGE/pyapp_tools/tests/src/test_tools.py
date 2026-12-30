"""Launcher development tools, including clean Windows checks without a VM."""

from __future__ import annotations

import ast
import contextlib
import functools
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import types
import unittest
import zipfile
from pathlib import Path
from typing import Iterator, List, Optional, Set, Tuple
from unittest import mock

from project_location import DONT_CHANGE
from pyapp.DONT_CHANGE.scripts.settings import config

with mock.patch.object(sys, "path", [str(DONT_CHANGE / "pyapp_tools" / "src"), *sys.path]):
    import _defender
    import _git
    import _hidden_desktop
    import _ui
    import check_path_lengths as paths_tool
    import get_startup_time as startup_tool
    import ignore_local_environment_pins as pins_tool
    import test_all_pythons as python_tool
    import test_clean_windows as windows_tool
    import test_company_windows as company_tool
    import test_fresh_clone as clone_tool
    import test_linux as linux_tool
    import test_new_app as new_app_tool
    import test_update as update_tool


def assigned_values(source: str):
    """{name: value} of the plain assignments of a source text, the last one winning."""
    values = {}
    for node in ast.parse(source).body:
        if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
            values[node.targets[0].id] = ast.literal_eval(node.value)
    return values


@unittest.skipUnless(shutil.which("git"), "Git required")
class HideGeneratedPinsTests(unittest.TestCase):
    def make_repository(self, root: Path) -> Path:
        _git.output(root, "init", "-q")
        ignore = root / pins_tool.IGNORE_PATH
        ignore.parent.mkdir(parents=True)
        pyapp_ignore = ignore.parent.parent / ".gitignore"
        pyapp_ignore.write_bytes(b"/generated/*\n!/generated/.python-version\n!/generated/uv.lock\n")
        for name in pins_tool.PINS:
            (ignore.parent / name).write_bytes(b"keep")
        return ignore

    def test_round_trip_hides_only_the_pins_and_preserves_a_custom_rule(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            ignore = self.make_repository(root)
            original = b"# existing local rule\n/other"
            ignore.write_bytes(original)
            status = ["status", "--short", "--untracked-files=all", "--", "code/pyapp/generated"]
            before = _git.output(root, *status)
            self.assertIn(b"uv.lock", before)
            self.assertIn(b".python-version", before)

            pins_tool.set_hidden(root, True)
            after = ignore.read_bytes()
            self.assertEqual(_git.output(root, *status), b"")
            pins_tool.set_hidden(root, True)
            self.assertEqual(ignore.read_bytes(), after)
            pins_tool.set_hidden(root, False)
            self.assertEqual(ignore.read_bytes(), original)
            self.assertEqual(_git.output(root, *status), before)
            for name in pins_tool.PINS:
                self.assertEqual((ignore.parent / name).read_bytes(), b"keep")

    def test_hiding_a_tracked_pin_is_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            ignore = self.make_repository(root)
            _git.output(root, "add", "code/pyapp/generated/uv.lock")
            with self.assertRaisesRegex(RuntimeError, "already tracks"):
                pins_tool.set_hidden(root, True)
            self.assertFalse(ignore.exists())


class CleanWindowsTests(unittest.TestCase):
    def test_only_the_disposable_clone_is_started_and_removed(self):
        for case in (
            "pass",
            "wrong zip",
            "timeout",
            "existing share",
            "clone failed",
            "boot failed",
            "network enabled",
            "offline failed",
            "desktop failed",
            "wrong portable",
        ):
            with self.subTest(case=case), tempfile.TemporaryDirectory() as folder:
                self.check_clone(case, Path(folder))

    def test_the_windows_guest_downloads_the_full_template_with_the_tested_launcher(self):
        with tempfile.TemporaryDirectory() as folder:
            launcher, template = Path(folder, "launcher.zip"), Path(folder, "template.zip")
            with zipfile.ZipFile(launcher, "w") as archive:
                archive.writestr("DONT_CHANGE/B/run.bat", "tested")
                archive.writestr("DONT_CHANGE/data/files/code/main.py", "print()")
            windows_tool._write_template_zip(launcher, template)
            with zipfile.ZipFile(template) as archive:
                names = set(archive.namelist())
                tested = archive.read("PyApp-Template-main/code/pyapp/DONT_CHANGE/B/run.bat")
        self.assertEqual(tested, b"tested")
        self.assertIn("PyApp-Template-main/code/main.py", names)
        self.assertIn("PyApp-Template-main/code/pyapp/icons/icon.ico", names)

    @unittest.skipUnless(sys.platform == "win32", "Guest desktop needs Windows")
    def test_browser_waits_for_a_new_runs_input_event(self):
        with mock.patch.object(sys, "path", [str(DONT_CHANGE / "pyapp_tools/src"), *sys.path]):
            import windows_desktop

        with tempfile.TemporaryDirectory() as folder:
            runs = Path(folder)
            old, new = runs / "old", runs / "new"
            old.mkdir()
            new.mkdir()
            (old / "ui").write_bytes(b'{"input":true}\n')
            stream = new / "ui"
            stream.write_bytes(b'{"title":"probe"}\n{"input":')
            self.assertFalse(windows_desktop.browser_waiting(runs, {old}, "ui"))
            with stream.open("ab") as output:
                output.write(b"true}\n")
            self.assertTrue(windows_desktop.browser_waiting(runs, {old}, "ui"))
            # A failed check keeps only the runs it started, as evidence.
            evidence = Path(folder, "evidence")
            windows_desktop._keep_runs(runs, {old}, evidence)
            self.assertEqual([path.name for path in (evidence / "browser-runs").iterdir()], ["new"])
            self.assertEqual((evidence / "browser-runs" / "new" / "ui").read_bytes(), stream.read_bytes())

    @unittest.skipUnless(sys.platform == "win32", "Guest desktop needs Windows")
    def test_edge_profile_is_isolated_and_other_browser_choices_are_kept(self):
        import shlex
        import winreg

        with mock.patch.object(sys, "path", [str(DONT_CHANGE / "pyapp_tools/src"), *sys.path]):
            import windows_desktop

        with tempfile.TemporaryDirectory() as folder, mock.patch.object(
            winreg, "OpenKey", side_effect=FileNotFoundError
        ), mock.patch.dict(windows_desktop.os.environ, {"TEMP": folder, "ProgramFiles(x86)": folder}):
            edge = Path(folder) / "Microsoft/Edge/Application/msedge.exe"
            edge.parent.mkdir(parents=True)
            edge.touch()
            windows_desktop.os.environ.pop("BROWSER", None)
            command = shlex.split(windows_desktop.guest_browser())
            self.assertEqual(Path(command[0]), edge)
            self.assertIn("--no-first-run", command)
            self.assertIn(f"--user-data-dir={Path(folder).as_posix()}/PyApp test/Edge", command)
            self.assertEqual(command[-2:], ["--app=%s", "&"])
            windows_desktop.os.environ["BROWSER"] = "firefox"
            self.assertEqual(windows_desktop.guest_browser(), "")

    def test_virtualbox_is_found_outside_path_and_drive_c(self):
        with tempfile.TemporaryDirectory() as folder:
            binary = Path(folder) / "VBoxManage.exe"
            binary.write_bytes(b"")
            # A session started before the installation has neither PATH nor the variable: the registry.
            with mock.patch.object(windows_tool.shutil, "which", return_value=None), mock.patch.dict(
                windows_tool.os.environ, {"VBOX_MSI_INSTALL_PATH": ""}
            ), mock.patch.object(windows_tool, "_registered_virtualbox_folder", return_value=folder + "\\"):
                self.assertEqual(windows_tool.vboxmanage(), binary)
            with mock.patch.object(windows_tool.shutil, "which", return_value=None), mock.patch.dict(
                windows_tool.os.environ, {"VBOX_MSI_INSTALL_PATH": folder}
            ), mock.patch.object(windows_tool, "_registered_virtualbox_folder", return_value=""):
                self.assertEqual(windows_tool.vboxmanage(), binary)

    def test_startup_fails_only_if_clearly_slower_than_the_last_release(self):
        # Real starts of 2.4.0 in the Windows 11 VM; the new ones are these with a change.
        usual = [1.67, 2.02, 2.07, 1.88, 1.49, 1.51, 1.88, 2.21, 2.17, 2.50]
        for case, current, previous, problem in (
            ("the same", usual, usual, ""),
            ("slow starts among usual ones", [2.79, 3.11, 3.25, *usual[:7]], usual, ""),
            ("certain but tiny", [2.0] * 10, [1.9] * 10, ""),
            ("a second slower", [value + 1 for value in usual], usual, "clearly slower"),
            ("faster", usual, [value + 1 for value in usual], ""),
            ("more than the limit", [31.0] * 10, [31.0] * 10, "more than 30 s"),
        ):
            with self.subTest(case=case), tempfile.TemporaryDirectory() as folder, mock.patch("builtins.print"):
                measured = Path(folder, "startup.json")
                measured.write_text(json.dumps({"current": current, "previous": previous}), encoding="utf-8")
                if problem:
                    with self.assertRaisesRegex(RuntimeError, problem):
                        windows_tool.compare_startup(measured)
                else:
                    windows_tool.compare_startup(measured)

    def test_startup_without_a_last_release_has_only_the_absolute_limit(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch("builtins.print"), mock.patch.object(
            windows_tool._ui, "warn"
        ) as warned:
            measured = Path(folder, "startup.json")
            measured.write_text('{"current": [9, 9, 9]}', encoding="utf-8")
            windows_tool.compare_startup(measured)
            self.assertIn("Not compared", warned.call_args.args[0])

    def test_windows_10_is_tested_after_windows_11_once_its_vm_exists(self):
        for listed, expected in (
            ('"PyApp-Windows11" {1}\n"PyApp-Windows10" {2}\n', ["PyApp-Windows11", "PyApp-Windows10"]),
            ('"PyApp-Windows11" {1}\n"PyApp-Windows10-old" {2}\n', ["PyApp-Windows11"]),
        ):
            with self.subTest(listed=listed), mock.patch.object(
                windows_tool, "vboxmanage", return_value=Path("VBoxManage.exe")
            ), mock.patch.object(
                windows_tool.subprocess, "run", return_value=mock.Mock(stdout=listed)
            ), mock.patch.object(windows_tool, "check_zip") as checked, mock.patch.object(
                company_tool, "check_zip"
            ) as company, mock.patch("builtins.print"), tempfile.TemporaryDirectory() as folder:
                evidence = Path(folder)
                windows_tool.check_zip_on_every_windows(Path("a.zip"), evidence=evidence)
                self.assertEqual(company.call_count, len(expected) - 1)
                self.assertEqual([call[0][1] for call in checked.call_args_list], expected)
                folders = [call[1]["evidence"] for call in checked.call_args_list]
                self.assertEqual(folders, [evidence, evidence / "windows10"][: len(expected)])

    def test_a_failed_windows_does_not_stop_the_others_and_only_it_is_repeated(self):
        def check(archive: Path, vm: str, *, timeout: int, evidence: Path) -> None:
            evidence.mkdir(parents=True, exist_ok=True)
            (evidence / "online").mkdir()
            (evidence / "online/startup.json").write_text(vm, encoding="ascii")
            if vm in failing:
                raise RuntimeError("failed")

        def check_company(archive: Path, *, evidence: Path) -> None:
            if not left_out:
                evidence.mkdir()

        failing, left_out = {windows_tool.WINDOWS_10_VM}, [True]
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(
            windows_tool, "vm_exists", return_value=True
        ), mock.patch.object(windows_tool, "check_zip", side_effect=check) as checked, mock.patch.object(
            company_tool, "check_zip", side_effect=check_company
        ) as company, mock.patch("builtins.print"):
            first, second = Path(folder, "first"), Path(folder, "second")
            with self.assertRaisesRegex(RuntimeError, "Failed: Windows 10"):
                windows_tool.check_zip_on_every_windows(Path("a.zip"), evidence=first)
            self.assertEqual((checked.call_count, company.call_count), (2, 1))
            failing.clear()
            left_out.clear()
            windows_tool.check_zip_on_every_windows(Path("a.zip"), evidence=second, earlier=first)
            self.assertEqual([call[0][1] for call in checked.call_args_list[2:]], [windows_tool.WINDOWS_10_VM])
            self.assertEqual(company.call_count, 2)  # left out before, so it has not passed
            startup = second / "online/startup.json"
            self.assertEqual(startup.read_text(encoding="ascii"), windows_tool.DEFAULT_VM)
            for name in ("", "windows10", "company"):
                self.assertTrue((second / name / windows_tool.PASSED_FILE).is_file(), name)

    def test_the_selectable_steps_are_the_ones_of_the_guest(self):
        source = Path(windows_tool.__file__).parent
        names: List[str] = []
        for script in ("windows_probe.py", "windows_desktop.py", "windows_situations.py"):
            text = (source / script).read_text(encoding="utf-8")
            text = text[text.index("    else:\n        steps.run(") :] if script == "windows_probe.py" else text
            names += re.findall(r'^ +(?:steps\.)?run\(\s*"([\w-]+)", (?!.*needed=True)', text, re.MULTILINE)
            names += re.findall(r'^ +run\(\n +"([\w-]+)",$', text, re.MULTILINE)
        self.assertCountEqual(set(names), windows_tool.STEPS)

    def test_the_guest_checks_append_no_settings_by_an_older_name(self):
        # The project's file already sets the new name, which wins: the appended older one would do nothing.
        older = "|".join([*config.RENAMED_SETTINGS, *config.RENAMED_SWITCHES])
        for script in Path(windows_tool.__file__).parent.glob("windows_*"):
            found = re.findall(rf"(?:\\n|'|\"|echo )({older}) *=", script.read_text(encoding="utf-8"))
            self.assertEqual(found, [], script.name)

    def test_a_failed_guest_names_the_checks_their_evidence_and_the_command_to_repeat_them(self):
        with tempfile.TemporaryDirectory() as folder, contextlib.redirect_stdout(io.StringIO()) as printed:
            Path(folder, "results.txt").write_text(
                "setup-and-move\tpassed\t\nscaling\tfailed\tToo small\nupdate-notification\tnot ready\tEdge\n",
                encoding="utf-8",
            )
            with contextlib.redirect_stderr(printed):
                windows_tool._show_results(Path(folder), "VM")
        text = " ".join(printed.getvalue().split())
        self.assertIn("--vm VM --steps scaling update-notification", text)
        self.assertIn("update-notification: The guest was not ready (not the launcher). Edge", text)
        self.assertIn("failed-scaling", text)

    @unittest.skipUnless(sys.platform == "win32", "Guest desktop needs Windows")
    def test_guest_checks_continue_after_a_failure_with_the_original_files_and_evidence(self):
        with mock.patch.object(sys, "path", [str(DONT_CHANGE / "pyapp_tools/src"), *sys.path]):
            import windows_steps

        def fail(error: Exception) -> None:
            script.write_text("changed", encoding="ascii")
            raise error

        with tempfile.TemporaryDirectory() as folder, mock.patch.multiple(
            windows_steps,
            _capture=mock.DEFAULT,
            _visible_windows=mock.Mock(return_value=[(1, "A window")]),
            _programs=mock.Mock(
                side_effect=[{1: "python.exe"}, {1: "python.exe", 2: "msedge.exe", 3: "svchost.exe"}] * 9
            ),
            _run=mock.DEFAULT,
        ) as mocks, mock.patch.object(windows_steps.fresh, "no_instance_left", return_value=True), mock.patch.object(
            windows_steps.USER, "FindWindowW", return_value=1
        ), mock.patch("builtins.print"), mock.patch.object(windows_steps.traceback, "print_exc"):
            mocks["_run"].return_value = "PROGRAMS"
            output, project = Path(folder), Path(folder, "project")
            script = project / "code/main.py"
            (project / "code/pyapp").mkdir(parents=True)
            (project / "code/pyapp/developer_settings.py").touch()
            script.write_text("original", encoding="ascii")
            steps = windows_steps.Steps(output, set())
            steps.use(project)
            steps.run("broken", lambda: fail(RuntimeError("two\nlines")))
            steps.run("busy", lambda: fail(windows_steps.NotReady("Edge")))
            seen: List[str] = []
            steps.run("next", lambda: seen.append(script.read_text(encoding="ascii")))
            self.assertEqual(seen, ["original"])
            self.assertEqual(
                (output / "results.txt").read_text(encoding="utf-8").splitlines(),
                ["broken\tfailed\ttwo lines", "busy\tnot ready\tEdge", "next\tpassed\t"],
            )
            pictures = [call[0][2] for call in mocks["_capture"].call_args_list]
            self.assertEqual(pictures[:2], ["failed-broken", "failed-broken-later"])
            self.assertIn("A window", (output / "failed-broken.txt").read_text(encoding="utf-8"))
            ended = [call[0][-1] for call in mocks["_run"].call_args_list if call[0][0] == "taskkill.exe"]
            self.assertEqual(set(ended), {"2"})
            with self.assertRaisesRegex(RuntimeError, r"2 of 3 checks: broken \(failed\), busy \(not ready\)"):
                steps.finish()
            chosen = windows_steps.Steps(output, {"next", "misspelled"})
            chosen.run("other", lambda: self.fail("not chosen"))
            chosen.run("next", lambda: None)
            with self.assertRaisesRegex(RuntimeError, "did not run: misspelled"):
                chosen.finish()

    def test_the_company_check_needs_every_step_its_texts_and_the_proxy(self):
        script = Path(company_tool.__file__).with_name("windows_company_user.cmd").read_text(encoding="utf-8")
        self.assertIn(f"in ({' '.join(company_tool.EXPECTED)}) do call :check", script)
        for step in company_tool.EXPECTED:
            self.assertIn(f"\n:{step}\n", script)

        def problems(changed: str = "", text: str = "", code: str = "", hosts: Tuple[str, ...] = company_tool.HOSTS):
            with tempfile.TemporaryDirectory() as folder:
                lines = []
                for step, (_, succeeds, texts) in company_tool.EXPECTED.items():
                    output = text if step == changed and text else "\n".join(texts)
                    Path(folder, f"{step}.txt").write_text(output, encoding="utf-8")
                    lines.append(f"{step} {code if step == changed and code else int(not succeeds)}")
                Path(folder, "results.txt").write_text("\n".join(lines), encoding="utf-8")
                results = company_tool.evaluate(Path(folder), list(hosts))
            return [result for _, result in results if result != "passed"]

        self.assertEqual(problems(), [])
        self.assertEqual(problems("setup", code="1"), ["failed: exit code 1, see setup.txt"])
        self.assertEqual(problems("blocked", code="0"), ["failed: exit code 0, see blocked.txt"])
        self.assertEqual(problems("crash", text="nothing"), ['failed: no "an error on purpose" in crash.txt'])
        self.assertEqual(
            problems("policy", text="Traceback (most recent call last):"), ["failed: a traceback in policy.txt"]
        )
        self.assertEqual(problems(hosts=("github.com", "pypi.org")), ["failed: not files.pythonhosted.org"])
        with tempfile.TemporaryDirectory() as folder:
            results = company_tool.evaluate(Path(folder), [])
        self.assertTrue(all(result.startswith("failed") for _, result in results))

    def test_a_guest_that_signed_in_but_never_reported_fails_early_with_the_reason(self):
        for users, log, message in (
            ("Jürgen Test", False, "windows_guest.bat did not report"),
            ("", False, "nobody signed in"),
            ("Jürgen Test", True, "Guest timed out. See"),  # the script runs: wait for the whole time limit
        ):
            with self.subTest(users=users, log=log), tempfile.TemporaryDirectory() as folder:
                output = Path(folder)
                if log:
                    (output / "bootstrap.log").write_text("probe", encoding="utf-8")
                clock = iter(range(0, 10_000, 60))
                with mock.patch.object(windows_tool.time, "monotonic", side_effect=clock), mock.patch.object(
                    windows_tool.time, "sleep"
                ), self.assertRaisesRegex(RuntimeError, message):
                    windows_tool._wait_for_guest(output, "digest", 1800, lambda users=users: users)
                # The script's five minutes end long before the 30 minutes of the whole test.
                if users and not log:
                    self.assertLess(next(clock), 1800)

    def test_a_frozen_guest_gets_more_tries_if_its_tests_had_not_begun(self):
        # Each letter is a guest: frozen before its tests, frozen during them, or fine.
        for guests, tries, passes in (
            ("ok", 1, True),
            ("before before before ok", 4, True),
            ("before before before before ok", 4, False),
            ("during ok", 2, True),
            ("during during ok", 2, False),
            ("before during ok", 3, True),
        ):
            with self.subTest(guests=guests), tempfile.TemporaryDirectory() as folder, mock.patch("builtins.print"):
                output = Path(folder, "online")
                output.mkdir()
                left = iter(guests.split())
                booted: List[str] = []

                def boot(output: Path = output, left: Iterator[str] = left, booted: List[str] = booted) -> str:
                    self.assertEqual(list(output.iterdir()), [])  # every guest starts with an empty folder
                    booted.append(next(left))
                    if booted[-1] == "ok":
                        return "result"
                    (output / "VBox.log").write_text(booted[-1], encoding="utf-8")
                    if booted[-1] == "during":
                        (output / "bootstrap.log").write_text("probe", encoding="utf-8")
                    raise windows_tool.GuestFrozen("The guest froze.")

                if passes:
                    self.assertEqual(windows_tool.boot_again_after_freeze(boot, output), "result")
                else:
                    with self.assertRaises(windows_tool.GuestFrozen):
                        windows_tool.boot_again_after_freeze(boot, output)
                self.assertEqual(len(booted), tries)
                kept = sorted(path.name for path in Path(folder).glob("online-froze*"))
                self.assertEqual(kept, ["online-froze", "online-froze-2", "online-froze-3"][: tries - 1])

    def test_a_guest_whose_screen_stops_changing_counts_as_frozen(self):
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder, "online")
            output.mkdir()
            (output / "bootstrap.log").write_text("probe", encoding="utf-8")
            pictures = iter([b"boot", b"desktop 1:40", b"desktop 1:41", *[b"desktop 1:41"] * 10])
            clock = iter(range(0, 10_000, 60))
            with mock.patch.object(windows_tool.time, "monotonic", side_effect=clock), mock.patch.object(
                windows_tool.time, "sleep"
            ), self.assertRaisesRegex(windows_tool.GuestFrozen, "has not changed for 3 minutes"):
                windows_tool._wait_for_guest(output, "digest", 1800, lambda: "Jürgen Test", lambda: next(pictures))
            # Found after three unchanged minutes, not at the end of the 30-minute limit.
            self.assertLess(next(clock), 600)

    def check_clone(self, case: str, root: Path) -> None:
        package = root / "launch test.zip"
        with zipfile.ZipFile(package, "w") as archive:
            archive.writestr("DONT_CHANGE/Create missing project files.cmd", "")
            archive.writestr("DONT_CHANGE/pyapp_tools/src/test_fresh_clone.py", "")
        calls: List[Tuple[str, ...]] = []
        output = root / "online"
        disabled: Set[str] = set()
        clone_folders: List[Path] = []
        clock = iter(range(0, 100, 3))

        def fake_vbox(command: List[str], **kwargs: object):
            nonlocal output
            _, op, *args = command
            if op == "modifyvm" and args[1].startswith("--nic"):
                disabled.add(args[1])
            if op == "sharedfolder" and "PyAppOutput" in args:
                self.assertEqual(args[-3:], ["--automount", "--auto-mount-point", "Z:"])
                output = Path(args[args.index("--hostpath") + 1])
            calls.append((op, *args))
            if op == "clonevm" and case == "clone failed":
                return mock.Mock(returncode=1, stderr="no snapshot")
            if op == "clonevm":  # VirtualBox leaves this folder when the clone is deleted
                logs = Path(args[args.index("--basefolder") + 1], args[args.index("--name") + 1], "Logs")
                logs.mkdir(parents=True)
                clone_folders.append(logs.parent)
            if op == "sharedfolder" and "PyAppInput" in args:
                share = Path(args[args.index("--hostpath") + 1])
                self.assertEqual(args[-4:], ["--readonly", "--automount", "--auto-mount-point", "Y:"])
                for script in windows_tool.GUEST_SCRIPTS:
                    self.assertTrue((share / script).is_file())
                offline = (share / "offline.txt").exists()
                self.assertEqual((share / "template.zip").exists(), not offline)
                self.assertFalse((share / "launcher.zip").exists())  # the guest would start too early
                self.assertEqual((share / "launcher.tmp").read_bytes(), b"offline" if offline else package.read_bytes())
            if op == "startvm" and case == "boot failed":
                return mock.Mock(returncode=1, stderr="host platform error")
            if op == "showvminfo" and "--log" in args:
                return mock.Mock(returncode=0, stdout="reason for failed boot")
            if op == "startvm" and case != "timeout":
                if output.name == "online":
                    (output / "offline.zip").write_bytes(b"offline")
                    (output / "startup.json").write_text('{"current": [2], "previous": [2]}', encoding="ascii")
                    digest = hashlib.sha256(package.read_bytes()).hexdigest()
                else:
                    self.assertEqual(disabled, {"--nic1", "--nic3"})
                    digest = hashlib.sha256(b"offline").hexdigest()
                if case == "wrong zip" or (case == "offline failed" and output.name == "offline"):
                    digest = "wrong"
                (output / "passed.txt").write_text(digest, encoding="ascii")
                if output.name == "online" and case in ("desktop failed", "wrong portable"):
                    portable = hashlib.sha256(b"offline").hexdigest() if case == "desktop failed" else "wrong"
                    (output / "portable.txt").write_text(f"{digest} {portable}", encoding="ascii")
                    (output / "done").write_text("1", encoding="ascii")
                else:
                    (output / "done").write_text("0", encoding="ascii")
            info = 'VMState="poweroff"\nnic1="nat"\nnic2="none"\nnic3="bridged"'
            if disabled and case != "network enabled":
                info = info.replace("nat", "none").replace("bridged", "none")
            if case == "existing share":
                info += '\nSharedFolderPathMachineMapping1="private"'
            return mock.Mock(returncode=0, stdout=info)

        with mock.patch.object(windows_tool, "vboxmanage", return_value=Path("VBoxManage.exe")), mock.patch.object(
            windows_tool.subprocess, "run", side_effect=fake_vbox
        ), mock.patch.object(windows_tool, "tempfile", wraps=tempfile) as temp, mock.patch.object(
            temp, "mkdtemp", return_value=str(root)
        ), mock.patch.object(windows_tool.time, "monotonic", side_effect=lambda: next(clock)), mock.patch.object(
            windows_tool, "_write_last_release"
        ), mock.patch("builtins.print"):
            if case == "pass":
                windows_tool.check_zip(package, "Source VM", timeout=1)
            else:
                with self.assertRaises(RuntimeError):
                    windows_tool.check_zip(package, "Source VM", timeout=1)
        self.assertEqual(calls[0][:4], ("clonevm", "Source VM", "--snapshot", "Automated-Testing"))
        clone = calls[0][calls[0].index("--uuid") + 1]
        clones = [call[call.index("--uuid") + 1] for call in calls if call[0] == "clonevm"]
        self.assertFalse([folder for folder in clone_folders if folder.exists()])
        if case == "wrong portable":
            self.assertEqual(len(clones), 1)
        if case in ("pass", "network enabled", "offline failed", "desktop failed"):
            self.assertEqual(len(set(clones)), 2)
            self.assertIn(("unregistervm", clone, "--delete"), calls)
            clone = clones[-1]
        for call in calls[1:]:
            if call[0] == "clonevm":
                continue
            self.assertTrue(any(value in call for value in clones))
            self.assertNotIn("Source VM", call)
        if case == "clone failed":
            self.assertEqual(len(calls), 1)
        elif case == "boot failed":
            self.assertIn("--basefolder", calls[0])
            self.assertEqual((output / "VBox.log").read_text(encoding="utf-8"), "reason for failed boot")
            self.assertEqual(calls[-1], ("unregistervm", clone, "--delete"))
        elif case == "network enabled":
            self.assertNotIn(("startvm", clone, "--type", "headless"), calls)
            self.assertEqual(calls[-1], ("unregistervm", clone, "--delete"))
        elif case == "existing share":
            self.assertEqual([call[0] for call in calls], ["clonevm", "showvminfo", "unregistervm"])
        else:
            self.assertEqual(calls[-2:], [("controlvm", clone, "poweroff"), ("unregistervm", clone, "--delete")])
            self.assertTrue(any(call[:3] == ("controlvm", clone, "screenshotpng") for call in calls))


class DefenderTests(unittest.TestCase):
    EVENT = (
        "<Event xmlns='http://schemas.microsoft.com/win/2004/08/events/event'><System><EventID>1116</EventID></System>"
        "<EventData><Data Name='Threat Name'>Trojan:Win32/Bearfoos.B!ml</Data><Data Name='Unused'></Data>"
        "<Data Name='Path'>file:_C:\\Temp\\pyapp_exe_1\\program\\PyApp exe test 5a8c0201.exe; process:_pid:115</Data>"
        "</EventData></Event>"
    )

    def test_only_alarms_about_files_of_this_test_count(self):
        cases: Tuple[Tuple[str, List[str]], ...] = (
            (r"C:\Temp\pyapp_exe_1", ["Trojan:Win32/Bearfoos.B!ml"]),
            (r"c:\temp\PYAPP_EXE_1\program", ["Trojan:Win32/Bearfoos.B!ml"]),
            (r"C:\Temp\pyapp_exe_", []),
            (r"C:\Temp\pyapp_exe_1\console", []),
        )
        for folder, expected in cases:
            with self.subTest(folder=folder):
                self.assertEqual(_defender.threats_in(self.EVENT * 2, Path(folder)), expected)
        self.assertEqual(_defender.threats_in("not XML <", Path("C:\\Temp")), [])

    def test_a_blocked_program_is_not_reported_as_a_failure(self):
        virus = OSError(22, "The file contains a virus", None, 225)
        cases: Tuple[Tuple[List[str], Optional[Exception], str], ...] = (
            (["Trojan:A"], None, "blocked by Windows Defender: Trojan:A (failed: no window)"),
            ([], virus if os.name == "nt" else None, "blocked by Windows Defender" if os.name == "nt" else "failed"),
            ([], RuntimeError("no window"), "failed: no window"),
        )
        for names, error, expected in cases:
            with self.subTest(names=names, error=error), mock.patch.object(
                _defender, "threats", return_value=names
            ), mock.patch.object(_defender, "EVENT_SECONDS", 0):
                found = _defender.describe("failed: no window", Path("x"), error)
                self.assertTrue(found.startswith(expected), found)


class LinuxTests(unittest.TestCase):
    def test_a_missing_wsl_fails_with_the_command_that_fixes_it(self):
        failed = RuntimeError("WSL is missing.")
        with mock.patch.object(linux_tool, "run_linux", side_effect=failed), mock.patch.object(
            _ui, "error"
        ) as error, mock.patch("builtins.print"):
            self.assertEqual(linux_tool.main(["--no-build"]), 1)
        self.assertIn("wsl --install -d Ubuntu", error.call_args.args[0])

    def test_linux_itself_runs_the_commands_without_wsl(self):
        done = mock.Mock(returncode=0, stdout="out\n", stderr="")
        with mock.patch.object(linux_tool, "_on_linux", return_value=True), mock.patch.object(
            linux_tool.subprocess, "run", return_value=done
        ) as run:
            self.assertEqual(linux_tool.run_linux("Ubuntu", ["which", "gcc"]), "out")
            self.assertEqual(linux_tool.linux_path("Ubuntu", DONT_CHANGE), str(DONT_CHANGE.resolve()))
        self.assertEqual([call.args[0] for call in run.call_args_list], [["which", "gcc"]])

    def test_missing_skipped_or_failed_shell_tests_fail_even_without_a_build(self):
        for result in ("Ran 0 tests in 0s", "Ran 8 tests in 1s\nOK (skipped=1)", RuntimeError("failed")):
            with self.subTest(result=result), mock.patch.object(
                linux_tool, "run_linux", side_effect=["", "/home/user/work", "/mnt/d/test_fallback.py", result, ""]
            ) as wsl, mock.patch("builtins.print"):
                self.assertEqual(linux_tool.main(["--distribution", "Debian", "--no-build"]), 1)
                distribution, command = wsl.call_args_list[-2].args
                self.assertEqual(distribution, "Debian")
                self.assertIn("/mnt/d/test_fallback.py", command)

    def test_the_fallback_start_must_pass_settings_and_arguments_to_the_app(self):
        linux_temp = "/home/user/work"
        project = linux_temp + "/my app"
        for reported, passes in ((["one two", "ä", "extra"], True), (["one two", "extra"], False)):
            calls: List[List[str]] = []
            probe = {"platform": "linux", "args": reported, "program": "Linux probe", "cwd": project + "/code"}

            fake = functools.partial(_fake_wsl, calls=calls, line="header\nPROBE " + json.dumps(probe))
            with self.subTest(passes=passes), mock.patch.object(linux_tool, "run_linux", fake), mock.patch(
                "builtins.print"
            ):
                if passes:
                    linux_tool.check_fallback_start("Ubuntu", linux_temp)
                else:
                    with self.assertRaises(RuntimeError):
                        linux_tool.check_fallback_start("Ubuntu", linux_temp)
            # Started the way the README tells Linux users, with an argument of its own.
            self.assertEqual(
                calls[-1], ["sh", project + "/code/pyapp/fallback_start/" + linux_tool.SHELL_FILE, "extra"]
            )


class NewAppTests(unittest.TestCase):
    def test_every_command_of_the_app_workflows_is_read(self):
        for path in sorted((DONT_CHANGE / "data" / "workflows").glob("*.yml")):
            text = path.read_text(encoding="utf-8")
            steps = new_app_tool.workflow_steps(text)
            with self.subTest(workflow=path.name):
                self.assertEqual(len(steps), len(re.findall(r"(?m)^ {6}(?:- |  )run:", text)))
                self.assertTrue(all(step.run.strip() for step in steps))
                if path.name in ("checks.yml", "leaks.yml"):  # the ones test_new_app runs
                    # A new condition needs a decision whether it holds in a first run.
                    self.assertLessEqual({step.condition for step in steps}, set(new_app_tool.CONDITIONS))

    def test_a_step_keeps_its_shell_environment_and_lines(self):
        text = (
            "jobs:\n  a:\n    steps:\n      - uses: actions/checkout@v1\n      - name: Two lines\n"
            '        shell: cmd\n        env:\n          A: "1"\n        run: |\n          first\n            second\n'
        )
        self.assertEqual(
            new_app_tool.workflow_steps(text),
            [new_app_tool.Step("Two lines", "", "cmd", {"A": "1"}, "first\n  second\n")],
        )


class UpdateTests(unittest.TestCase):
    def test_the_last_release_is_the_highest_version_not_the_last_name(self):
        tags = ["v1.9.0", "v1.10.0", "v2.0.0-rc1", "v0.0.1", "other"]
        self.assertEqual(update_tool.last_release(tags), "v1.10.0")
        self.assertEqual(update_tool.last_release(["v0.0.1"]), "")


class FreshCloneTests(unittest.TestCase):
    def test_the_network_start_uses_the_administrative_share_when_it_opens(self):
        folder = Path(r"D:\Temp\fresh clone\Moved")
        with mock.patch.object(Path, "is_dir", return_value=True):
            self.assertEqual(clone_tool.network_path(folder), Path(r"\\localhost\D$\Temp\fresh clone\Moved"))
        # An account without administrator rights cannot open the share: not tested instead of failed.
        with mock.patch.object(Path, "is_dir", side_effect=PermissionError):
            self.assertIsNone(clone_tool.network_path(folder))
        self.assertIsNone(clone_tool.network_path(Path(r"\\server\share\app")))

    def test_setup_in_the_clone_cannot_touch_the_real_shortcuts(self):
        values = assigned_values(
            "start_menu_shortcuts = True\ndesktop_shortcuts = ['terminal']\n" + clone_tool.TEST_SETTINGS
        )
        self.assertIs(values["start_menu_shortcuts"], False)
        self.assertEqual(values["desktop_shortcuts"], [])

    def test_no_window_can_wait_for_someone(self):
        values = assigned_values(clone_tool.TEST_SETTINGS)
        self.assertIn("close", values["on_success"])
        self.assertIn("close", values["on_failure"])

    def test_main_script_value_understands_the_settings_file(self):
        text = 'main_script_path: str = "first.py"\nmain_script_path = "..\\\\main.py"\n'
        self.assertEqual(clone_tool.main_script_value(text), "..\\main.py")
        with self.assertRaises(RuntimeError):
            clone_tool.main_script_value("other = 1\n")

    def make_project(self, root: Path, main_script: str) -> Path:
        settings = root / "code" / "pyapp" / "developer_settings.py"
        settings.parent.mkdir(parents=True)
        settings.write_text(f"main_script_path = {main_script!r}\n", encoding="utf-8")
        (root / "code" / "main.py").write_text("real app", encoding="utf-8")
        return settings

    def test_an_absolute_main_script_is_replaced_in_the_clone_only(self):
        with tempfile.TemporaryDirectory() as folder:
            project, clone = Path(folder) / "project", Path(folder) / "clone"
            original = project / "code" / "main.py"
            self.make_project(project, str(original.parent.resolve() / "main.py"))
            clone_settings = self.make_project(clone, str(original.parent.resolve() / "main.py"))

            clone_tool.prepare_clone(clone, Path(folder) / "marker.txt", project)

            self.assertEqual(original.read_text(encoding="utf-8"), "real app")
            self.assertIn("marker.txt", (clone / "code" / "main.py").read_text(encoding="utf-8"))
            # The clone's launcher must run the clone's probe, not the original app.
            self.assertEqual(
                assigned_values(clone_settings.read_text(encoding="utf-8"))["main_script_path"], "..\\main.py"
            )

    def test_fresh_clone_pins_installed_settings_to_its_temporary_area(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            clone = root / "clone"
            settings = self.make_project(clone, "..\\main.py")
            marker = root / "marker.txt"

            clone_tool.prepare_clone(clone, marker, storage_mode="prompt_installed")

            values = assigned_values(settings.read_text(encoding="utf-8"))
            self.assertEqual(values["user_state_mode"], "prompt_installed")
            self.assertEqual(Path(values["user_data_folder"]), root / "marker.data")

    def test_a_relative_main_script_stays_relative(self):
        with tempfile.TemporaryDirectory() as folder:
            project, clone = Path(folder) / "project", Path(folder) / "clone"
            self.make_project(project, "..\\main.py")
            self.make_project(clone, "..\\main.py")
            clone_tool.prepare_clone(clone, Path(folder) / "marker.txt", project)
            self.assertEqual((project / "code" / "main.py").read_text(encoding="utf-8"), "real app")
            self.assertIn("marker.txt", (clone / "code" / "main.py").read_text(encoding="utf-8"))

    def test_a_main_script_outside_the_clone_is_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            project, clone = Path(folder) / "project", Path(folder) / "clone"
            outside = Path(folder) / "elsewhere.py"
            outside.write_text("keep", encoding="utf-8")
            self.make_project(project, "..\\main.py")
            self.make_project(clone, "..\\..\\..\\elsewhere.py")
            with self.assertRaises(RuntimeError):
                clone_tool.prepare_clone(clone, Path(folder) / "marker.txt", project)
            self.assertEqual(outside.read_text(encoding="utf-8"), "keep")
            with self.assertRaises(RuntimeError):
                clone_tool.clone_main_script(clone, str(outside), project)

    def test_batch_command_quotes_paths_with_spaces(self):
        command = clone_tool.batch_command(Path("C:/a b/x.cmd"), "arg")
        self.assertTrue(command.startswith('cmd.exe /d /s /c ""'))
        self.assertTrue(command.endswith(' "arg""'))

    def test_status_separates_new_files(self):
        changed, new = clone_tool.split_status(" M a.py\n?? b.py\nA  c.py\n")
        self.assertEqual((changed, new), (["a.py", "c.py"], ["b.py"]))

    def test_the_launcher_variables_are_not_inherited(self):
        with mock.patch.dict("os.environ", {"PYAPP_PYTHON": "x", "OTHER": "y"}):
            env = clone_tool.clean_environment()
        self.assertNotIn("PYAPP_PYTHON", env)
        self.assertEqual(env["OTHER"], "y")


class ToolOutputTests(unittest.TestCase):
    def test_check_result_preserves_exit_code_and_distinguishes_partial_checks(self):
        from pyapp.DONT_CHANGE.scripts import console_tools

        with mock.patch.object(sys, "argv", ["check_all.py"]), mock.patch.dict(
            os.environ, {"PYAPP_TERMINAL_TITLE": "check_quick.bat"}
        ), mock.patch.object(console_tools, "_interactive_terminal", return_value=True), mock.patch.object(
            console_tools, "_display_tool"
        ) as display:
            for code, result in ((0, "PASSED"), (1, "FAILED"), (2, "CHECK OUTPUT"), (130, "CANCELLED")):
                self.assertEqual(_ui._run_interactive(mock.Mock(return_value=code)), code)
                self.assertEqual(
                    display.call_args_list[-2:], [mock.call("check quick", "RUNNING"), mock.call("check quick", result)]
                )
            console_tools.clear_tool_result()

    def test_output_to_the_nul_device_is_switched_to_utf8(self):
        # Windows reports NUL as a terminal, but Python writes to it in the legacy code page.
        nul = mock.Mock(encoding="cp1252")
        nul.isatty.return_value = True
        _ui.use_utf8(nul)
        nul.reconfigure.assert_called_once_with(encoding="utf-8", errors="replace")

    def test_a_utf8_console_is_left_alone(self):
        for encoding in ("utf-8", "UTF8"):
            console = mock.Mock(encoding=encoding)
            _ui.use_utf8(console)
            console.reconfigure.assert_not_called()
        _ui.use_utf8(None)  # a pythonw launch has no stream


@unittest.skipUnless(os.name == "nt", "Windows only")
class HiddenDesktopTests(unittest.TestCase):
    def test_a_script_runs_again_there_and_can_reach_the_users_desktop(self):
        source = str(Path(_hidden_desktop.__file__).parent)
        # The first process counts as the user's, also when this test already runs on a hidden desktop.
        script = (
            f"import os, sys; sys.path.insert(0, {source!r}); import _hidden_desktop as desktop\n"
            "if 'INNER' not in os.environ:\n"
            "    os.environ['INNER'] = '1'; desktop.is_hidden = lambda: False\n"
            "    raise SystemExit(desktop.run_hidden())\n"
            "print(desktop.is_hidden(), sys.argv[1:], sys.stdin.read(), sys.flags.utf8_mode, flush=True)\n"
            "raise SystemExit(desktop.run_visible() if desktop.is_hidden() else 7)\n"
        )
        env = {key: value for key, value in os.environ.items() if key not in ("CI", _hidden_desktop.SHOW_VARIABLE)}
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "script.py"
            path.write_text(script, encoding="utf-8")
            # Fixed test code with this interpreter.
            done = subprocess.run(  # noqa: S603
                [sys.executable, "-X", "utf8", str(path), "a b"],
                input="typed",
                capture_output=True,
                text=True,
                env=env,
                timeout=60,
                check=False,
            )
        self.assertEqual(done.stdout.splitlines(), ["True ['a b'] typed 1", "False ['a b']  1"], done.stderr)
        self.assertEqual(done.returncode, 7)

    def test_the_user_and_ci_keep_the_windows_where_they_are(self):
        for name in ("CI", _hidden_desktop.SHOW_VARIABLE):
            with self.subTest(name=name), mock.patch.dict(os.environ, {name: "1"}):
                self.assertIsNone(_hidden_desktop.run_hidden())


class AllPythonsTests(unittest.TestCase):
    def test_newest_stable_ignores_prereleases_and_other_builds(self):
        downloads = [
            {"implementation": "cpython", "variant": "default", "version": "3.9.1"},
            {"implementation": "cpython", "variant": "default", "version": "3.14.2"},
            {"implementation": "cpython", "variant": "default", "version": "3.15.0a1"},
            {"implementation": "cpython", "variant": "freethreaded", "version": "3.16.0"},
            {"implementation": "pypy", "variant": "default", "version": "3.17.0"},
        ]
        self.assertEqual(python_tool.newest_stable(downloads), "3.14")

    def test_no_downloads_is_a_clear_problem(self):
        with self.assertRaises(RuntimeError):
            python_tool.newest_stable([])

    def test_summary_reads_the_unittest_output(self):
        output = "noise\nRan 130 tests in 11.0s\n\nOK (skipped=2)\n"
        self.assertEqual(python_tool.summary_of(output), ("130", "OK (skipped=2)"))
        self.assertEqual(python_tool.summary_of("crashed"), ("?", "no result"))

    def test_colored_results_are_read_as_plain_text(self):
        colored = types.SimpleNamespace(returncode=0, stdout=b"Ran 3 tests in 1.0s\n\n\x1b[32mOK\x1b[0m\n")
        with mock.patch.object(python_tool.subprocess, "run", return_value=colored):
            passed, output = python_tool.run_tests("python", None)
        self.assertTrue(passed)
        self.assertEqual(python_tool.summary_of(output), ("3", "OK"))

    def test_the_github_summary_lists_each_python_and_failed_test(self):
        equals, dashes = "=" * 70, "-" * 70
        output = (
            f"noise\n{equals}\nERROR: test_hints (test_python38.Hints) (member='_run')\nWhat it checks.\n{dashes}\n"
            'Traceback (most recent call last):\n  File "x.py", line 1, in x\nKeyError: 1\n\n'
            "During handling of the above exception, another exception occurred:\n\n"
            'Traceback (most recent call last):\n  File "x.py", line 2, in x\nTypeError: a | <b>\n- detail\n\n'
            f"{dashes}\nRan 5 tests in 2.1s\n\nFAILED (errors=1)\n"
        )
        newer = output.replace("(test_python38.Hints)", "(test_python38.Hints.test_hints)")
        rows = [
            ("3.8", "5", "2 s", "FAILED (errors=1)"),
            ("3.14", "5", "2 s", "OK"),
            ("3.15", "-", "1 s", "setup failed"),
        ]
        with tempfile.TemporaryDirectory() as folder:
            page = Path(folder, "summary.md")
            with mock.patch.dict(os.environ, {"GITHUB_STEP_SUMMARY": str(page)}):
                python_tool._github_summary.write(
                    python_tool.summary_markdown(
                        rows, [("3.8", output), ("3.13", newer), ("3.15", "uv failed:\nno internet")]
                    )
                )
            text = page.read_text(encoding="utf-8")
        self.assertIn("**Launcher tests: failed**", text)
        self.assertIn("| 3.14 | 5 | 2 s | <code>OK</code> |", text)
        self.assertIn(
            "| 3.8, 3.13 | <code>test_hints (test_python38.Hints) (member=&#x27;_run&#x27;)</code> "
            "| <code>TypeError: a &#124; &lt;b&gt;</code> |",
            text,
        )
        self.assertIn("| 3.15 |  | <code>no internet</code> |", text)

    def test_a_failed_tool_names_itself_on_the_github_summary_once(self):
        def broken() -> int:
            raise RuntimeError("no uv")

        def reported() -> int:
            python_tool._github_summary.write("own report")
            return 1

        with tempfile.TemporaryDirectory() as folder:
            page = Path(folder, "summary.md")
            with mock.patch.dict(os.environ, {"GITHUB_STEP_SUMMARY": str(page)}), mock.patch.object(
                sys, "argv", ["test_update.py"]
            ), mock.patch("builtins.print"):
                for main in (broken, reported, lambda: 1, lambda: 0):
                    _ui.run(main)
            text = page.read_text(encoding="utf-8")
        self.assertEqual(
            text,
            "**test_update: failed.** <code>no uv</code>\n\nown report\n\n"
            "**test_update: failed.** The step's log has the details.\n\n",
        )

    def test_failure_details_skip_the_noise_before_the_reports(self):
        output = "printed while running\n=====\nFAIL: x\n"
        self.assertEqual(python_tool.failure_details(output), ["=====", "FAIL: x"])

    def test_default_matrix_includes_the_configured_template_python(self):
        with mock.patch.object(sys, "argv", ["test_all_pythons.py"]), mock.patch.object(
            python_tool, "configured_python_request", return_value="3.13"
        ), mock.patch.object(python_tool, "find_uv", return_value="uv"), mock.patch.object(
            python_tool, "resolve_requests", return_value=[]
        ) as resolve, mock.patch("builtins.print"):
            self.assertEqual(python_tool.main(), 0)
        resolve.assert_called_once_with("uv", ["3.8", "3.13", "newest"])

    def test_the_configured_python_can_be_named_for_a_job_of_its_own(self):
        with mock.patch.object(sys, "argv", ["test_all_pythons.py", "configured"]), mock.patch.object(
            python_tool, "configured_python_request", return_value="3.13"
        ), mock.patch.object(python_tool, "find_uv", return_value="uv"), mock.patch.object(
            python_tool, "resolve_requests", return_value=[]
        ) as resolve, mock.patch("builtins.print"):
            self.assertEqual(python_tool.main(), 0)
        resolve.assert_called_once_with("uv", ["3.13"])

    def test_configured_python_uses_the_setting_and_can_fall_back_to_the_default(self):
        with tempfile.TemporaryDirectory() as folder:
            code = Path(folder)
            pyapp = code / "pyapp"
            launcher = pyapp / "DONT_CHANGE"
            defaults = launcher / "data" / "developer_settings_default.py"
            defaults.parent.mkdir(parents=True)
            defaults.write_text('python_version: str = "3.14"\n', encoding="utf-8")
            with mock.patch.object(python_tool, "CODE_DIR", code), mock.patch.object(
                python_tool, "DONT_CHANGE_DIR", launcher
            ):
                self.assertEqual(python_tool.configured_python_request(), "3.14")
                settings = pyapp / "developer_settings.py"
                settings.write_text('python_version = "3.13"\n', encoding="utf-8")
                self.assertEqual(python_tool.configured_python_request(), "3.13")
                settings.write_text('python_version = ""\n', encoding="utf-8")
                self.assertEqual(python_tool.configured_python_request(), "newest")

    def test_broken_managed_python_is_repaired_only_in_the_test_cache(self):
        with mock.patch.object(
            python_tool, "uv_output", side_effect=[RuntimeError("missing python.exe"), "", "tool python.exe"]
        ) as uv, mock.patch("builtins.print"):
            self.assertEqual(python_tool.python_for("uv", "3.8"), "tool python.exe")
        self.assertEqual(uv.call_args_list[1], mock.call("uv", ["python", "install", "--reinstall", "3.8"]))
        env = python_tool.uv_environment()
        self.assertEqual(env["UV_PYTHON_INSTALL_DIR"], str(python_tool.PYTHONS_DIR))
        self.assertEqual((env["UV_PYTHON_INSTALL_BIN"], env["UV_PYTHON_INSTALL_REGISTRY"]), ("0", "0"))

    def test_unavailable_python_does_not_prevent_testing_other_versions(self):
        with mock.patch.object(sys, "argv", ["tool", "3.8", "3.14", "newest"]), mock.patch.object(
            python_tool, "find_uv", return_value="uv"
        ), mock.patch.object(
            python_tool,
            "uv_output",
            side_effect=[
                RuntimeError("listing failed"),
                RuntimeError("missing"),
                RuntimeError("download failed"),
                "python314",
            ],
        ), mock.patch.object(python_tool, "run_tests", return_value=(True, "OK")) as run, mock.patch.object(
            _ui, "info"
        ) as info, mock.patch("builtins.print"):
            self.assertEqual(python_tool.main(), 1)
        run.assert_called_once_with("python314", None)
        info.assert_any_call("listing failed")
        info.assert_any_call("download failed")

    def test_duplicates_are_dropped(self):
        with mock.patch.object(python_tool, "uv_output", return_value="[]"):
            self.assertEqual(python_tool.resolve_requests("uv", ["3.8", "3.8", "3.12"]), ["3.8", "3.12"])


class PathLengthTests(unittest.TestCase):
    def test_it_fails_only_without_enough_room_to_grow(self):
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder).resolve() / ("x" * 60 + ".txt")
            file.write_text("", encoding="utf-8")
            room = paths_tool.FILE_LIMIT - len(str(file))
            with mock.patch("builtins.print"):
                for headroom, expected in ((room, 0), (room + 1, 1)):
                    with self.subTest(headroom=headroom):
                        self.assertEqual(paths_tool.main(["5", folder, "--headroom", str(headroom)]), expected)
                self.assertEqual(paths_tool.main(["5", folder, "--headroom", str(room + 1), "--report"]), 0)

    def test_files_that_appear_later_are_counted(self):
        launcher = paths_tool.DONT_CHANGE_DIR
        existing = [
            paths_tool.Entry(str(launcher / "scripts" / "module.py"), False, ""),
            paths_tool.Entry(str(launcher / "tmp" / "cache.txt"), False, ""),  # local: never copied
            paths_tool.Entry(str(launcher / paths_tool.RELEASES_FOLDER / "archive.zip"), False, ""),
        ]
        with mock.patch.object(paths_tool, "_cache_tags", return_value={"cpython-399"}):
            later = {entry.path: entry.source for entry in paths_tool.later_paths(existing)}
        self.assertEqual(later[str(launcher / "scripts" / "__pycache__" / "module.cpython-399.pyc")], "bytecode")
        sources = {source for path, source in later.items() if path.endswith("module.py")}
        self.assertEqual(sources, {"update", "update backup"})
        self.assertFalse(any(path.endswith("cache.txt") for path in later))
        self.assertEqual({source for path, source in later.items() if path.endswith("archive.zip")}, {"update backup"})
        self.assertIn("run folder", later.values())

    def test_local_archives_must_fit_the_limit_but_do_not_set_project_headroom(self):
        root = paths_tool.PROJECT_ROOT
        file = paths_tool.Entry(str(root / "app.py"), False, "")
        folder = str(paths_tool.DONT_CHANGE_DIR / paths_tool.RELEASES_FOLDER)
        name = "x" * (paths_tool.FILE_LIMIT - len(folder) - 1)
        for extra, expected in (("", 0), ("x", 1)):
            archive = paths_tool.Entry(str(Path(folder) / (name + extra)), False, "")
            with mock.patch.object(paths_tool, "scan", return_value=([file, archive], [])), mock.patch.object(
                paths_tool, "later_paths", return_value=[]
            ), mock.patch("builtins.print"):
                self.assertEqual(paths_tool.main([]), expected)


class StartupTimeTests(unittest.TestCase):
    def test_the_copy_has_no_builds_logs_and_runtime_state(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve() / "project"
            left_out = ("logs/a.txt", "code/pyapp/compilation/output/a.exe", "code/pyapp/DONT_CHANGE/tmp/a.txt")
            copied = ("code/main.py", "code/output/a.txt", "code/pyapp/compilation/presets.json")
            for name in (*left_out, *copied):
                (root / name).parent.mkdir(parents=True, exist_ok=True)
                (root / name).touch()
            with mock.patch.object(startup_tool, "PROJECT_ROOT", root):
                startup_tool.copy_project(Path(folder, "copy"))
            files = {path.relative_to(Path(folder, "copy")).as_posix() for path in Path(folder, "copy").rglob("*.*")}
            self.assertEqual(files, set(copied))

    @unittest.skipUnless(os.name == "nt", "Windows locks the working folder of a process")
    def test_the_copy_stays_until_its_last_run_has_ended(self):
        with tempfile.TemporaryDirectory() as folder:
            copy = Path(folder, "copy")
            copy.mkdir()
            # Fixed test code in the local interpreter; it ends when it gets a line.
            code = "open('file.txt', 'w').close(); input()"
            run = subprocess.Popen([sys.executable, "-c", code], cwd=copy, stdin=subprocess.PIPE)  # noqa: S603
            self.addCleanup(run.kill)
            deadline = time.monotonic() + 30
            while not (copy / "file.txt").exists() and time.monotonic() < deadline:
                time.sleep(0.01)
            self.assertFalse(startup_tool.remove_copy(copy, wait_seconds=0.2))
            self.assertTrue((copy / "file.txt").is_file())
            run.communicate(b"\n")
            self.assertTrue(startup_tool.remove_copy(copy))
            self.assertEqual(list(Path(folder).iterdir()), [])


# --- Private helpers ---


def _fake_wsl(
    distribution: str,
    arguments: List[str],
    timeout: float = 120,
    check: bool = True,
    *,
    calls: List[List[str]],
    line: str,
) -> str:
    # The probe's line for the start, a Linux path for everything else.
    calls.append(arguments)
    return line if arguments[0] == "sh" else "/mnt/c/x"


if __name__ == "__main__":
    unittest.main()
