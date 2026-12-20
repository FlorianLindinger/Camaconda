"""The shipped banner font, its character coverage and the console font it needs."""

import contextlib
import io
import os
import re
import unicodedata
import unittest
from unittest import mock

from project_location import CODE  # noqa: F401 - makes "pyapp" importable

# isort: split

from pyapp.DONT_CHANGE.scripts import banner


class BannerTests(unittest.TestCase):
    def test_the_font_renders_the_template_name(self):
        rows = banner.render("PyApp-Template 2")
        self.assertGreaterEqual(len(rows), 3)
        self.assertTrue(all(row == row.rstrip() for row in rows))
        self.assertFalse(any("\x7f" in row for row in rows), "hard blanks must become spaces")
        self.assertLessEqual(len(rows), 5)
        self.assertLess(max(map(len, rows)), 70)

    def test_missing_characters_are_left_out(self):
        self.assertEqual(banner.render("A\u4e00B"), banner.render("AB"))

    def test_printable_ascii_latin1_and_german_have_visible_glyphs(self):
        glyphs = banner.load_font()
        for char in "".join(map(chr, range(33, 127))) + "".join(map(chr, range(161, 256))) + "ẞ€„“”‚‘’–—…":
            with self.subTest(character=char):
                self.assertIn(char, glyphs)
                self.assertTrue(any(row.strip() for row in glyphs[char]))
                self.assertEqual(len(glyphs[char]), 6)
                self.assertEqual(len({len(row) for row in glyphs[char]}), 1)

    def test_case_and_sharp_s_are_distinct(self):
        glyphs = banner.load_font()
        for upper, lower in zip("ABCDEFGHIJKLMNOPQRSTUVWXYZÄÖÜẞ", "abcdefghijklmnopqrstuvwxyzäöüß"):
            with self.subTest(character=upper):
                self.assertNotEqual(glyphs[upper], glyphs[lower])

    def test_decomposed_german_accents_render_like_precomposed_text(self):
        text = "Grüße ÄÖÜ äöü"
        self.assertEqual(banner.render(text), banner.render(unicodedata.normalize("NFD", text)))


class ColorTests(unittest.TestCase):
    COLORS = ("#ff0000", "#0000ff")

    def test_the_gradient_runs_from_the_first_to_the_last_color(self):
        row = banner.colored("a b", self.COLORS, 3)
        self.assertEqual(row, "\x1b[38;2;255;0;0ma \x1b[38;2;0;0;255mb\x1b[0m")
        self.assertEqual(banner.colored("ab", ["#010203"], 2).count("\x1b[38;2;1;2;3m"), 2)
        self.assertIn("\x1b[38;2;0;0;255m", banner.colored("b", self.COLORS, 3, start=2))

    def test_the_reveal_draws_every_character_once(self):
        rows = ["abcdef", "", "xy"]
        with mock.patch.object(banner.time, "sleep"), contextlib.redirect_stdout(io.StringIO()) as output:
            banner.reveal(rows, self.COLORS)
        text = output.getvalue()
        self.assertTrue(text.endswith("\x1b[?25h"), "the cursor must be visible again")
        shown = re.sub(r"\x1b\[[?0-9;]*[A-Za-z]", "", text).replace("\n", "")
        self.assertEqual(sorted(shown), sorted("".join(rows)))

    def test_color_and_animation_need_a_terminal(self):
        settings = mock.Mock(program_name="App")
        for color, terminal, revealed in ((True, True, True), (True, False, False), (False, True, False)):
            output = io.StringIO()
            with self.subTest(color=color, terminal=terminal), mock.patch.object(
                output, "isatty", return_value=terminal
            ), mock.patch.object(banner, "_shown", False), mock.patch.object(
                banner, "_console_window", return_value=""
            ), mock.patch.object(banner, "settings", return_value=settings), mock.patch.object(
                banner, "use_color", return_value=color
            ), mock.patch.object(banner, "reveal") as reveal, mock.patch.dict(
                os.environ, {"GITHUB_ACTIONS": ""}
            ), contextlib.redirect_stdout(output):
                banner.print_banner(show_version=False, animate=True)
            self.assertEqual(reveal.called, revealed)
            self.assertEqual("\x1b[38;2;" in output.getvalue(), color and not revealed)

    def test_the_lines_below_the_name(self):
        settings = mock.Mock(program_name="App")
        for version, blank, expected in (("1.0", True, "v1.0\n\n"), ("1.0", False, "v1.0\n"), ("", True, "\n")):
            with self.subTest(version=version, blank=blank), mock.patch.object(
                banner, "_shown", False
            ), mock.patch.object(banner, "_console_window", return_value=""), mock.patch.object(
                banner, "settings", return_value=settings
            ), mock.patch.object(banner, "app_version_text", return_value=version), mock.patch.object(
                banner, "render", return_value=["name"]
            ), mock.patch.object(banner, "use_color", return_value=False), mock.patch.dict(
                os.environ, {"GITHUB_ACTIONS": ""}
            ), contextlib.redirect_stdout(io.StringIO()) as output:
                banner.print_banner(blank_after=blank)
            self.assertEqual(output.getvalue(), "name\n" + expected)


class ConsoleFontTests(unittest.TestCase):
    """The classic console has no font fallback: missing block characters would show as boxes."""

    QUADRANTS = "".join(chr(code) for code in range(0x2596, 0x25A0))

    @unittest.skipUnless(os.name == "nt", "Windows only")
    def test_the_default_console_font_lacks_the_quadrants(self):
        # Why the banner switches fonts: Consolas, the classic console's default, has no quadrants.
        if not banner.font_has_glyphs("Consolas", "A"):
            self.skipTest("Consolas is not installed")
        self.assertFalse(banner.font_has_glyphs("Consolas", self.QUADRANTS))
        self.assertFalse(banner.font_has_glyphs("No Such Font 123", "A"))  # no silent substitute

    @unittest.skipUnless(os.name == "nt", "Windows only")
    def test_a_replacement_font_has_every_block_character_of_the_banner(self):
        used = "".join(
            {character for row in banner.render("PyApp-Template") for character in row if ord(character) > 127}
        )
        installed = [face for face in banner.BLOCK_FONTS if banner.font_has_glyphs(face, "A")]
        if not installed:
            self.skipTest("no Cascadia font installed")
        self.assertTrue(all(banner.font_has_glyphs(face, used) for face in installed))

    def test_without_a_suitable_font_the_plain_banner_is_printed(self):
        settings = mock.Mock(program_name="App")
        with mock.patch.object(banner, "_shown", False), mock.patch.object(
            banner, "settings", return_value=settings
        ), mock.patch.object(banner, "console_can_show", return_value=False), mock.patch.object(
            banner, "use_color", return_value=False
        ), mock.patch.dict(os.environ, {"GITHUB_ACTIONS": ""}), mock.patch("builtins.print") as printed:
            banner.print_banner()
        self.assertEqual(printed.call_args[0][0], "App\n===\n\n")

    def test_a_window_shows_the_banner_once_and_a_new_window_again(self):
        settings = mock.Mock(program_name="App", show_program_name_banner=True)

        def print_in(console: str) -> bool:
            """print_banner in a new process (fresh _shown) attached to this console; whether it printed."""
            with mock.patch.object(banner, "_shown", False), mock.patch.object(
                banner, "_console_window", return_value=console
            ), mock.patch.object(banner, "settings", return_value=settings), mock.patch.object(
                banner, "console_can_show", return_value=False
            ), mock.patch("builtins.print") as printed:
                banner.print_banner()
            return printed.called

        with mock.patch.dict(os.environ, {"GITHUB_ACTIONS": ""}):
            os.environ.pop(banner.SHOWN_IN_CONSOLE_ENV, None)
            self.assertTrue(print_in("100"))  # Setup or the installation in the start window
            self.assertFalse(print_in("100"))  # a child process in the same window
            self.assertTrue(print_in("200"))  # the app's own terminal
            with mock.patch.dict(os.environ, {"GITHUB_ACTIONS": "true"}):
                self.assertFalse(print_in("300"))  # a workflow's log stays short

    def test_the_setting_can_turn_the_banner_off(self):
        settings = mock.Mock(program_name="App", show_program_name_banner=False)
        with mock.patch.object(banner, "_shown", False), mock.patch.object(
            banner, "settings", return_value=settings
        ), mock.patch("builtins.print") as printed:
            banner.print_banner()
        printed.assert_not_called()


if __name__ == "__main__":
    unittest.main()
