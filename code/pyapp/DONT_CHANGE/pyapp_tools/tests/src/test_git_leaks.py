"""tools/check_git_leaks: what counts as a leak, and that secrets are not printed in full."""

from __future__ import annotations

import io
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from project_location import DONT_CHANGE

with mock.patch.object(sys, "path", [str(DONT_CHANGE / "pyapp_tools" / "src"), *sys.path]):
    import check_git_leaks as tool

# Assembled at runtime, so that this file itself does not look like it holds a token.
AWS_KEY = "AK" + "IA" + "ABCDEFGHIJKLMNOP"
GITHUB_TOKEN = "gh" + "p_" + "a1B2" * 10


def kinds(line: str, path: str = "app.py"):
    return [finding.kind for finding in tool.line_findings(line, path, path + ":1")]


@mock.patch.dict(os.environ, {"NO_COLOR": "1"})
class LeakPatternTests(unittest.TestCase):
    def test_token_formats_are_found(self):
        self.assertEqual(kinds(f'key = "{AWS_KEY}"'), ["AWS access key"])
        self.assertEqual(kinds(f"token: {GITHUB_TOKEN}"), ["GitHub token"])
        self.assertEqual(kinds("-----BEGIN RSA " + "PRIVATE KEY-----"), ["Private key"])

    def test_credentials_in_code_and_urls(self):
        self.assertEqual(kinds('api_key = "q7Zp2Lm9Xw4R"'), ["Hard-coded credential"])
        self.assertEqual(kinds("https://bob:q7Zp2Lm9@host.org/x"), ["Password in URL"])
        # A common word inside does not make it a placeholder.
        self.assertEqual(kinds('password = "SuperSecret123"'), ["Hard-coded credential"])

    def test_placeholders_are_not_secrets(self):
        for line in (
            'password = "your-password"',
            'api_key = "{API_KEY}"',
            'secret = "xxxxxxxxxx"',
            "api_key = os.environ",
        ):
            with self.subTest(line=line):
                self.assertEqual(kinds(line), [])

    def test_personal_data_is_a_separate_level(self):
        found = tool.line_findings(r"open('C:\Users\Alice\notes.txt')  # bob@company.org", "app.py", "app.py:1")
        self.assertEqual(
            [(f.level, f.kind, f.value) for f in found],
            [
                (tool.PERSONAL, "Home folder path", "Alice"),
                (tool.PERSONAL, "Email address", "bob@company.org"),
            ],
        )

    def test_a_user_name_ends_before_the_punctuation_after_the_path(self):
        # Built in pieces, so this file passes the check itself.
        for line in ("(see C:" + "\\Users\\Bob~1)", "C:" + "\\Users\\Bob, then", "C:" + "\\Users\\Bob; x"):
            with self.subTest(line=line):
                self.assertEqual(
                    [f.value for f in tool.line_findings(line, "a.py", "a.py:1")], ["Bob~1" if "~" in line else "Bob"]
                )

    def test_harmless_text_is_not_reported(self):
        for line in (
            r"C:\Users\Public\x",
            "a@example.com",
            "git@github.com:me/x.git",
            'python_version = "pypy@3.11"',
            "pkg @ https://host.org/a.whl",
            "a4c99c84@1eab4699.json",
        ):
            with self.subTest(line=line):
                self.assertEqual(kinds(line), [])

    def test_third_party_code_is_skipped(self):
        self.assertEqual(kinds(f'key = "{AWS_KEY}"', "x/site-packages/y.py"), [])
        self.assertEqual(tool.file_name_findings("x/site-packages/certifi/cacert.pem", "x"), [])

    def test_a_line_can_be_accepted(self):
        self.assertEqual(kinds(f'key = "{AWS_KEY}"  # leak-check: ignore'), [])

    def test_secrets_are_masked(self):
        found = tool.line_findings(f"token: {GITHUB_TOKEN}", "app.py", "app.py:1")
        self.assertEqual(found[0].value, GITHUB_TOKEN[:4] + "****")
        self.assertNotIn(GITHUB_TOKEN, repr(found))

    def test_file_names(self):
        self.assertEqual(tool.file_name_findings("config/.env", "x")[0].level, tool.SECRET)
        self.assertEqual(tool.file_name_findings("deploy/id_rsa", "x")[0].level, tool.SECRET)
        self.assertEqual(tool.file_name_findings("App.lnk", "x")[0].level, tool.PERSONAL)
        self.assertEqual(tool.file_name_findings(".env.example", "x"), [])
        self.assertEqual(tool.file_name_findings("main.py", "x"), [])


@mock.patch.dict(os.environ, {"NO_COLOR": "1"})
class ReportTests(unittest.TestCase):
    def test_source_lines_are_printed_with_recognized_secrets_masked(self):
        line = f'    api_key = "{GITHUB_TOKEN}"; backup = "{AWS_KEY}"'
        findings = tool.line_findings(line, "app.py", "app.py:100 (staged)")
        output = io.StringIO()
        with mock.patch("sys.stdout", output):
            tool.show("Secrets", findings)
        self.assertIn('    |     api_key = "ghp_****"; backup = "AKIA****"', output.getvalue())
        self.assertIn("app.py:100 (staged)", output.getvalue())
        self.assertNotIn(GITHUB_TOKEN, output.getvalue())
        self.assertNotIn(AWS_KEY, output.getvalue())

    def test_staged_and_current_findings_link_to_their_line_but_commits_do_not(self):
        path = "code/pyapp/DONT_CHANGE/pyapp_settings.py"  # any file that exists in the checkout
        link = (tool.PROJECT_ROOT / path).resolve().as_uri()
        for where, expected in (
            (f"{path}:12 (staged)", f"{link}#L12"),
            (f"{path}:12", f"{link}#L12"),
            (f"{path} (staged)", link),
            (f"{path}:12 (commit abc1234)", ""),  # the file may have changed since that commit
        ):
            with self.subTest(where=where):
                finding = tool.Finding(tool.SECRET, "AWS access key", "AKIA****", where, path)
                self.assertEqual(tool.working_file_link(finding), expected)
        self.assertEqual(tool.working_file_link(tool.Finding(tool.SECRET, "x", "y", "gone.py:1", "gone.py")), "")

    def test_personal_source_lines_are_preserved_exactly(self):
        line = '    profile = "C:' + '\\\\Users\\\\Alice"'
        findings = tool.line_findings(line, "app.py", "app.py:100 (staged)")
        self.assertEqual(findings[0].source, line)
        with mock.patch.object(tool._ui, "table") as table, mock.patch.object(tool._ui, "heading"):
            tool.show("Personal", findings + findings)
        self.assertEqual(
            table.call_args[0][1],
            [(1, "Alice", "Home folder path", "app.py:100 (staged)"), ("", "", "", "    | " + line)],
        )

    def test_a_group_counts_its_files_and_lists_their_locations(self):
        findings = [tool.Finding(tool.PERSONAL, "Home folder path", "Flo", p + ":1", p) for p in ("a", "b", "a")]
        with mock.patch.object(tool._ui, "table") as table, mock.patch.object(tool._ui, "heading"):
            tool.show("Personal", findings)
        self.assertEqual(table.call_args[0][1], [(2, "Flo", "Home folder path", "a:1"), ("", "", "", "b:1")])

    def test_each_distinct_location_is_shown_for_a_repeated_value(self):
        findings = [
            tool.Finding(tool.PERSONAL, "Home folder path", "Flo", where, "app.py")
            for where in ("app.py:100 (staged)", "app.py:126 (staged)", "app.py:100 (staged)")
        ]
        with mock.patch.object(tool._ui, "table") as table, mock.patch.object(tool._ui, "heading"):
            tool.show("Personal", findings)
        self.assertEqual(
            table.call_args[0][1],
            [(1, "Flo", "Home folder path", "app.py:100 (staged)"), ("", "", "", "app.py:126 (staged)")],
        )


@mock.patch.dict(os.environ, {"NO_COLOR": "1"})
class PushTests(unittest.TestCase):
    LOCAL = "a" * 40
    REMOTE = "b" * 40
    ZERO = "0" * 40

    def test_push_popup_starts_with_the_location_and_masks_secrets(self):
        findings = tool.line_findings(f"token: {GITHUB_TOKEN}", "app.py", "app.py:12 (commit abc1234)")
        output = io.StringIO()
        with mock.patch.object(tool, "pushed_revisions", return_value=[["x"]]), mock.patch.object(
            tool, "scan_revisions", return_value=findings
        ), mock.patch("sys.stdout", output):
            self.assertEqual(tool.check_push("refs"), 1)
        self.assertTrue(output.getvalue().startswith("Push blocked:"))
        self.assertIn("app.py:12 (commit abc1234)", output.getvalue().splitlines()[0])
        self.assertIn("Possible secret in commits being pushed", output.getvalue().splitlines()[0])
        self.assertNotIn(GITHUB_TOKEN, output.getvalue())

    def revisions(self, local: str, remote: str, known: bool = True):
        with mock.patch.object(tool, "commit_exists", return_value=known):
            return tool.pushed_revisions(f"refs/heads/x {local} refs/heads/x {remote}\n")

    def test_only_new_commits_are_selected(self):
        self.assertEqual(self.revisions(self.LOCAL, self.REMOTE), [[f"{self.REMOTE}..{self.LOCAL}"]])

    def test_a_new_branch_is_compared_with_the_remote(self):
        self.assertEqual(self.revisions(self.LOCAL, self.ZERO), [[self.LOCAL, "--not", "--remotes"]])

    def test_a_remote_commit_unknown_here_does_not_break_the_check(self):
        self.assertEqual(self.revisions(self.LOCAL, self.REMOTE, known=False), [[self.LOCAL, "--not", "--remotes"]])

    def test_deleting_a_branch_needs_no_check(self):
        self.assertEqual(self.revisions(self.ZERO, self.REMOTE), [])

    def test_a_private_commit_email_stops_the_push(self):
        def fake_git(*arguments: str) -> str:
            return "bob@company.org\n" if "--format=%ae%n%ce" in arguments else ""

        with mock.patch.object(tool, "git", side_effect=fake_git), mock.patch.object(
            tool, "pushed_revisions", return_value=[["x"]]
        ), mock.patch("builtins.print"):
            self.assertEqual(tool.check_push("input"), 1)


@mock.patch.dict(os.environ, {"NO_COLOR": "1"})
class CommitTests(unittest.TestCase):
    """git_hooks/pre-commit: the staged changes, before they are in any commit."""

    def test_secret_takes_priority_over_personal_data_and_push_requires_commit_repairs(self):
        personal = tool.Finding(tool.PERSONAL, "Home folder path", "User", "app.py:12", "app.py")
        secret = tool.line_findings(f"key = {AWS_KEY}", "app.py", "app.py:100")[0]
        output = io.StringIO()
        with mock.patch("sys.stdout", output):
            tool.hook_summary("Push", [personal, secret])
        first = output.getvalue().splitlines()[0]
        self.assertTrue(first.startswith("Push blocked:"), first)
        for key in ("secret", "commits"):  # the secret wins over personal data; commits need the repair
            self.assertIn(key, first)
        self.assertNotIn(AWS_KEY, first)

    def test_popup_starts_with_the_reason_value_and_exact_location(self):
        output = io.StringIO()
        with mock.patch("sys.stdout", output):
            tool.hook_summary("Commit", tool.line_findings(f"key = {AWS_KEY}", "app.py", "app.py:100 (staged)"))
        first_line = output.getvalue().splitlines()[0]
        self.assertTrue(first_line.startswith("Commit blocked:"), first_line)
        for key in ("AWS access key", "app.py:100 (staged)", "Show Command Output"):
            self.assertIn(key, first_line)
        self.assertNotIn(AWS_KEY, output.getvalue())

    def test_personal_data_is_distinguished_from_a_possible_secret(self):
        finding = tool.Finding(tool.PERSONAL, "Home folder path", "User", "app.py:12 (staged)", "app.py")
        output = io.StringIO()
        with mock.patch("sys.stdout", output):
            tool.hook_summary("Commit", [finding])
        first = output.getvalue().splitlines()[0]
        for key in ("Personal data", "Home folder path"):
            self.assertIn(key, first)

    def test_commit_prints_the_source_from_the_staged_diff(self):
        line = '    profile = "C:' + '\\\\Users\\\\Alice"'
        output = io.StringIO()
        with mock.patch.object(tool, "git", side_effect=[self.diff(line), ""]), mock.patch("sys.stdout", output):
            self.assertEqual(tool.check_commit(), 1)
        self.assertIn("app.py:1 (staged)", output.getvalue())
        self.assertIn("    | " + line, output.getvalue())

    def check(self, staged_diff: str, names: str = "app.py\n") -> int:
        def fake_git(*arguments: str) -> str:
            return names if "--name-only" in arguments else staged_diff

        with mock.patch.object(tool, "git", side_effect=fake_git), mock.patch("builtins.print"):
            return tool.check_commit()

    def diff(self, added: str) -> str:
        return f"diff --git a/app.py b/app.py\n--- a/app.py\n+++ b/app.py\n@@ -0,0 +1 @@\n+{added}\n"

    def test_a_home_folder_path_stops_the_commit(self):
        home = "C:" + "\\\\Users\\\\bob\\\\Desktop"  # built in pieces, so this file passes the check itself
        self.assertEqual(self.check(self.diff(f'path = "{home}"')), 1)
        found = tool.parse_history(self.diff(f'path = "{home}"'), "staged")
        self.assertEqual(found[0].where, "app.py:1 (staged)")

    def test_a_secret_stops_the_commit(self):
        self.assertEqual(self.check(self.diff(f'key = "{AWS_KEY}"')), 1)

    def test_clean_changes_and_accepted_lines_pass(self):
        self.assertEqual(self.check(self.diff('name = "app"')), 0)
        self.assertEqual(self.check(self.diff(f'key = "{AWS_KEY}"  # {tool.IGNORE_MARKER}')), 0)
        self.assertEqual(self.check(""), 0)


class TurnOffHintTests(unittest.TestCase):
    def test_an_app_learns_which_setting_turns_the_check_off(self):
        target = "pyapp.DONT_CHANGE.scripts.github.template_workflows.is_template_repository"
        with mock.patch(target, return_value=False):
            self.assertIn('remove "leaks" from git_hooks', tool.turn_off_hint("git_hooks"))
            self.assertIn('remove "leaks-main" from github_actions', tool.turn_off_hint("github_actions"))
        with mock.patch(target, return_value=True):
            self.assertEqual(tool.turn_off_hint("git_hooks"), "", "the template has its own hooks")


@mock.patch.dict(os.environ, {"NO_COLOR": "1"})
class HistoryTests(unittest.TestCase):
    LOG = f"""commit abc1234

diff --git a/app.py b/app.py
--- a/app.py
+++ b/app.py
@@ -0,0 +1 @@
+key = "{AWS_KEY}"
-removed = "{GITHUB_TOKEN}"
"""

    def test_only_added_lines_count_and_name_their_commit(self):
        found = tool.parse_history(self.LOG)
        self.assertEqual([f.kind for f in found], ["AWS access key"])
        self.assertEqual(found[0].where, "app.py:1 (commit abc1234)")

    def test_line_numbers_follow_hunks_context_and_replacements(self):
        diff = (
            "diff --git a/app.py b/app.py\n--- a/app.py\n+++ b/app.py\n"
            "@@ -90,3 +100,4 @@\n"
            " context\n-removed\n"
            f'+key = "{AWS_KEY}"\n'
            "\\ No newline at end of file\n"
            f'+key = "{AWS_KEY}"\n'
            " context\n"
            "@@ -115 +126 @@\n-removed\n"
            f'+key = "{AWS_KEY}"\n'
            "diff --git a/other.py b/other.py\n--- a/other.py\n+++ b/other.py\n"
            "@@ -0,0 +1 @@\n"
            f'+key = "{AWS_KEY}"\n'
        )
        self.assertEqual(
            [f.where for f in tool.parse_history(diff, "staged")],
            ["app.py:101 (staged)", "app.py:102 (staged)", "app.py:126 (staged)", "other.py:1 (staged)"],
        )

    def test_line_numbers_reset_for_each_commit(self):
        self.assertEqual(
            [f.where for f in tool.parse_history(self.LOG + self.LOG.replace("abc1234", "def5678"))],
            ["app.py:1 (commit abc1234)", "app.py:1 (commit def5678)"],
        )

    def test_the_checkers_own_examples_at_earlier_places_are_skipped(self):
        """Old commits hold the checker's tests at former paths; the whole-history check must pass."""
        old = self.LOG.replace("app.py", "code/backend/DONT_CHANGE/tests/test_git_leaks.py")
        self.assertEqual(tool.parse_history(old), [])

    def test_history_is_read_line_by_line_too(self):
        """scan_history streams git log; parse_history gets the lines with their line breaks."""
        lines = [line + "\n" for line in self.LOG.splitlines()]
        self.assertEqual([f.kind for f in tool.parse_history(iter(lines))], ["AWS access key"])

    def test_utf16_text_is_scanned_and_binary_is_not(self):
        text = f'key = "{AWS_KEY}"\r\n'
        self.assertIn(AWS_KEY, tool.decoded_text(text.encode("utf-16")) or "")  # with byte-order mark
        self.assertIsNone(tool.decoded_text(b"\x89PNG\0\0" + AWS_KEY.encode()))
        self.assertEqual(tool.decoded_text(b"plain"), "plain")

    def test_a_leak_still_in_the_files_is_listed_once(self):
        history = tool.parse_history(self.LOG)
        current = tool.line_findings(f'key = "{AWS_KEY}"', "app.py", "app.py:1")
        self.assertEqual(tool.only_new_history(current, history), [])
        self.assertEqual(len(tool.only_new_history([], history + history)), 1)


@mock.patch.dict(os.environ, {"NO_COLOR": "1"})
class SinceTests(unittest.TestCase):
    """--since in a real repository: old commits are skipped only if the same check already read them."""

    def setUp(self):  # pyrefly: ignore[missing-override-decorator]
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        patcher = mock.patch.object(tool, "PROJECT_ROOT", self.root)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.git("init", "-q")
        self.write(".github/workflows/leaks.yml", "run: python3 check_git_leaks.py")
        self.write(tool.RULE_FILES[1], "rules = 1")
        self.write("old.py", f'key = "{AWS_KEY}"')
        self.commit()
        (self.root / "old.py").unlink()
        self.base = self.commit()

    def git(self, *arguments: str) -> str:
        identity = ("-c", "user.name=Test", "-c", "user.email=test@example.com", "-c", "commit.gpgsign=false")
        hooks = ("-c", f"core.hooksPath={self.root / 'no-hooks'}")
        return tool._git.output(self.root, *identity, *hooks, *arguments).decode()

    def write(self, name: str, text: str) -> None:
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text + "\n", encoding="utf-8")

    def commit(self) -> str:
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "change")
        return self.git("rev-parse", "HEAD").strip()

    def check(self, *arguments: str):
        output = io.StringIO()
        with mock.patch("sys.stdout", output):
            code = tool.main(list(arguments))
        return code, output.getvalue()

    def test_commits_checked_before_are_skipped(self):
        self.write("app.py", "print(1)")
        self.commit()
        code, output = self.check("--since", self.base)
        self.assertEqual(code, 0, output)
        self.assertIn("only the commits after " + self.base[:7], output)

    def test_a_leak_added_and_deleted_in_the_new_commits_is_found(self):
        self.write("new.py", f'token = "{GITHUB_TOKEN}"')
        self.commit()
        (self.root / "new.py").unlink()
        self.commit()
        code, output = self.check("--since", self.base)
        self.assertEqual(code, 1, output)
        self.assertIn("Secrets only in new commits (1)", output)
        self.assertNotIn("old.py", output)

    def test_the_whole_history_is_checked_without_a_usable_base(self):
        for base in ("", "0" * 40, "a" * 40):
            with self.subTest(base=base):
                code, output = self.check("--since", base)
                self.assertEqual(code, 1, output)
                self.assertIn("old.py", output)

    def test_changed_rules_check_the_whole_history_again(self):
        self.write(tool.RULE_FILES[1], "rules = 2")
        self.commit()
        code, output = self.check("--since", self.base)
        self.assertEqual(code, 1, output)
        self.assertIn("because the rules of the leak check changed", output)

    def test_the_first_run_checks_the_whole_history(self):
        (self.root / ".github/workflows/leaks.yml").unlink()
        base = self.commit()
        self.write(".github/workflows/leaks.yml", "run: python3 check_git_leaks.py")
        self.commit()
        code, output = self.check("--since", base)
        self.assertEqual(code, 1, output)
        self.assertIn("because the leak check was not set up yet", output)

    def test_the_rule_files_exist(self):
        for name in tool.RULE_FILES:
            self.assertTrue((DONT_CHANGE.parents[2] / name).is_file(), name)


if __name__ == "__main__":
    unittest.main()
