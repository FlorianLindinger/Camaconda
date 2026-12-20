"""scripts/actions/gen_icons.py: bundled overlays; generated icons update silently, others only after a question."""

from __future__ import annotations

import json
import os
import struct
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import Iterable, Optional, Union
from unittest import mock

from project_location import DONT_CHANGE

# isort: split

from pyapp.DONT_CHANGE.pyapp_settings import JUMP_LIST_ICON_SOURCES
from pyapp.DONT_CHANGE.scripts.actions import gen_icons
from pyapp.DONT_CHANGE.scripts.errors import SetupError


class GenIconsTests(unittest.TestCase):
    def regenerate(
        self,
        folder: str,
        answers: Iterable[Union[str, BaseException]] = (),
        content: bytes = b"generated",
        base: str = "base.png",
        size: float = 0.6,
        tile: bool = True,
        fill: float = 0.9,
    ):
        """Run the generator for two icons with a stand-in that writes content; return (overlays, questions)."""
        overlays = []
        self.tiles = set()  # of the installed icons, not of the ones built to recognize the template's

        def fake(
            output: str,
            base: str,
            overlay: Optional[str],
            sub_icon_size: float,
            sub_icon_alignment: str,
            tile_png_path: Optional[str],
            tile_fill: float,
        ):
            overlays.append(overlay)
            if not Path(output).name.startswith("shipped_"):
                self.tiles.add(tile_png_path)
            default_base = Path(base).name == "default_icon.png"
            app_symbol = overlay is not None and Path(overlay).parent == Path(folder)
            shipped = b"shipped" if sub_icon_size == 0.6 else f"shipped {sub_icon_size}".encode()
            Path(output).write_bytes(shipped if default_base and not app_symbol else content)
            return output

        table = [
            (str(Path(folder) / name), "icon.png", (), "default_icon.png", "failure.png")
            for name in ("failure.ico", "success.ico")
        ]
        with mock.patch.object(gen_icons, "ICON_GENERATION_SETTINGS", table), mock.patch.object(
            gen_icons, "GENERATED_ICONS_RECORD_PATH", str(Path(folder) / "record" / "icons.json")
        ), mock.patch.object(gen_icons, "generate_ico_from_png", fake), mock.patch.object(
            gen_icons, "_pick_png", return_value=base
        ), mock.patch.object(gen_icons, "validate"), mock.patch.object(
            gen_icons,
            "load_settings",
            return_value=SimpleNamespace(icon_symbol_size=size, icon_symbol_tile=tile, icon_symbol_tile_fill=fill),
        ), mock.patch.object(gen_icons, "ask", side_effect=list(answers)) as ask, mock.patch("builtins.print"):
            gen_icons.main()
        return overlays, ask.call_count

    def test_all_shipped_starters_are_recognized(self):
        from pyapp.DONT_CHANGE.scripts.desktop import splash, win_notifications

        icons = DONT_CHANGE / "data/project_files/code/pyapp/icons"
        with mock.patch.object(gen_icons, "ICON_PNG_DIR", str(icons)), mock.patch(
            "pyapp.DONT_CHANGE.pyapp_settings.ICON_PNG_PATH", str(icons / "icon.png")
        ):
            default = str(Path(gen_icons.ICON_FALLBACK_PNG_DIR) / "default_icon.png")
            self.assertEqual(gen_icons._pick_png(*gen_icons.ICON_GENERATION_SETTINGS[0][1:4]), default)
            self.assertEqual(splash._icon_path(), default)
            self.assertEqual(win_notifications.notification_image(), default)

        symbols = sorted(icons.glob("*_symbol.png"))
        self.assertEqual(len(symbols), 16)
        for symbol in symbols:
            with self.subTest(symbol=symbol.name):
                self.assertIsNone(gen_icons.own_symbol(str(symbol.with_name(symbol.stem[:-7] + ".ico"))))

    @unittest.skipUnless(os.name == "nt", "GDI+ is part of Windows")
    def test_the_splash_scales_its_icon_smoothly(self):
        from pyapp.DONT_CHANGE.scripts.standalone.splash import smooth_icon

        icon = str(DONT_CHANGE / "data/icons/default_icon.png")
        data = smooth_icon(icon, 50, "#010203")
        header, pixels = data[:13], data[13:]
        self.assertEqual((header, len(pixels)), (b"P6 50 50 255\n", 50 * 50 * 3))
        self.assertEqual(pixels[:3], b"\x01\x02\x03", "the transparent corner shows the background")
        with self.assertRaises(OSError):
            smooth_icon(icon + ".missing", 50, "#010203")

    def test_an_untouched_starter_uses_the_bundled_overlay_until_replaced(self):
        starter = DONT_CHANGE / "data/project_files/code/pyapp/icons/failure_symbol.png"
        bundled = str(DONT_CHANGE / "data/icons/failure.png")
        default = str(DONT_CHANGE / "data/icons/default_icon.png")
        with tempfile.TemporaryDirectory() as folder:
            symbol = Path(folder, "failure_symbol.png")
            symbol.write_bytes(starter.read_bytes())
            overlays, questions = self.regenerate(folder, base=default)
            self.assertEqual(set(overlays), {bundled})
            self.assertEqual(questions, 0)
            self.assertFalse(Path(folder, "record/icons.json").exists())

            symbol.write_bytes(b"replacement symbol")
            overlays, questions = self.regenerate(folder, base=default)
            self.assertIn(str(symbol), overlays)
            self.assertEqual(questions, 0, "the bundled ICO is replaced without asking")
            self.assertEqual(Path(folder, "failure.ico").read_bytes(), b"generated")
            record = json.loads(Path(folder, "record/icons.json").read_text(encoding="utf-8"))
            self.assertEqual(list(record), ["failure.ico"])

            symbol.unlink()
            self.assertEqual(self.regenerate(folder, base=default)[1], 0)
            self.assertEqual(Path(folder, "failure.ico").read_bytes(), b"shipped")

    def test_an_own_symbol_png_replaces_the_bundled_one_for_its_icon_only(self):
        with tempfile.TemporaryDirectory() as folder:
            own = Path(folder, "success_symbol.png")
            own.write_bytes(b"camera")
            overlays, _ = self.regenerate(folder)
        bundled = str(DONT_CHANGE / "data" / "icons" / "failure.png")
        self.assertCountEqual(overlays, [bundled, str(own)])  # built in parallel: any order

    def test_shortcut_overlays_match_the_jump_list_artwork(self):
        overlays = {Path(output).stem: overlay for output, _, _, _, overlay in gen_icons.ICON_GENERATION_SETTINGS}
        for shortcut, task in (
            ("settings", "settings"),
            ("stop", "stop"),
            ("log", "logs"),
            ("crash_log", "crash_logs"),
            ("open_code", "open_code"),
            ("folder", "folder"),
            ("help", "help"),
        ):
            with self.subTest(shortcut=shortcut):
                # The same picture: on a tile over the app's icon, by itself in the jump list.
                self.assertEqual(overlays[shortcut], f"{task}.png")
                self.assertEqual(JUMP_LIST_ICON_SOURCES[task], f"{task}.png")

    def test_the_apps_own_tile_replaces_the_bundled_one(self):
        bundled = DONT_CHANGE / "data/icons/symbol_tile.png"
        default = str(DONT_CHANGE / "data/icons/default_icon.png")
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(gen_icons, "ICON_PNG_DIR", folder):
            record, own = Path(folder, "record/icons.json"), Path(folder, "symbol_tile.png")
            self.regenerate(folder, base=default)
            self.assertEqual(self.tiles, {str(bundled)})
            own.write_bytes(bundled.read_bytes())  # as the template ships it
            self.regenerate(folder, base=default)
            self.assertEqual(self.tiles, {str(bundled)})
            self.assertFalse(record.exists())
            own.write_bytes(b"my tile")
            self.regenerate(folder, base=default)
            self.assertEqual(self.tiles, {str(own)})
            self.assertTrue(record.is_file(), "not the template's icons: the generator remembers them")

    def test_another_tile_fill_is_remembered_as_not_the_templates(self):
        default = str(DONT_CHANGE / "data/icons/default_icon.png")
        with tempfile.TemporaryDirectory() as folder:
            record = Path(folder, "record/icons.json")
            self.regenerate(folder, base=default)
            self.assertFalse(record.exists())
            self.regenerate(folder, base=default, fill=0.7)
            self.assertTrue(record.is_file())

    def test_the_tile_can_be_switched_off(self):
        with tempfile.TemporaryDirectory() as folder:
            self.regenerate(folder, tile=False)
            self.assertEqual(self.tiles, {None})

    def test_icons_of_an_earlier_template_are_replaced_without_a_question(self):
        default = str(DONT_CHANGE / "data/icons/default_icon.png")
        with tempfile.TemporaryDirectory() as folder:
            failure = Path(folder, "failure.ico")
            failure.write_bytes(b"shipped earlier")
            self.assertEqual(self.regenerate(folder, ["n"], base=default)[1], 1)
            earlier = {gen_icons._file_hash(str(failure))}
            with mock.patch.object(gen_icons, "EARLIER_TEMPLATE_ICO_HASHES", earlier):
                self.assertEqual(self.regenerate(folder, base=default)[1], 0)
            self.assertEqual(failure.read_bytes(), b"shipped")

    def test_generated_icons_update_without_a_question(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(self.regenerate(folder)[1], 0)
            self.assertEqual(self.regenerate(folder)[1], 0)
            self.assertEqual(self.regenerate(folder, content=b"new base image")[1], 0)
            self.assertEqual(Path(folder, "failure.ico").read_bytes(), b"new base image")
            record = json.loads(Path(folder, "record", "icons.json").read_text(encoding="utf-8"))
            self.assertEqual(sorted(record), ["failure.ico", "success.ico"])

    def test_icons_of_the_default_picture_are_not_recorded(self):
        default = str(Path(gen_icons.ICON_FALLBACK_PNG_DIR) / "default_icon.png")
        with tempfile.TemporaryDirectory() as folder:
            record = Path(folder, "record", "icons.json")
            self.regenerate(folder)  # the app's own picture: recorded
            self.assertTrue(record.is_file())
            self.regenerate(folder, base=default)  # back to the default picture: rebuilt any time
            self.assertFalse(record.exists())

    def test_another_symbol_size_rebuilds_the_default_icons_without_a_question(self):
        default = str(Path(gen_icons.ICON_FALLBACK_PNG_DIR) / "default_icon.png")
        with tempfile.TemporaryDirectory() as folder:
            failure, record = Path(folder, "failure.ico"), Path(folder, "record", "icons.json")
            failure.write_bytes(b"shipped")  # as the template ships it
            self.assertEqual(self.regenerate(folder, base=default, size=0.3)[1], 0)
            self.assertEqual(failure.read_bytes(), b"shipped 0.3")
            self.assertTrue(record.is_file())  # not the template's size: the generator remembers its icons
            self.assertEqual(self.regenerate(folder, base=default, size=0.5)[1], 0)
            self.assertEqual(self.regenerate(folder, base=default)[1], 0)
            self.assertEqual(failure.read_bytes(), b"shipped")
            self.assertFalse(record.exists())

    def test_each_placed_icon_gets_its_own_question(self):
        with tempfile.TemporaryDirectory() as folder:
            self.regenerate(folder)
            failure, success = Path(folder, "failure.ico"), Path(folder, "success.ico")
            failure.write_bytes(b"mine")
            success.write_bytes(b"also mine")
            self.assertEqual(self.regenerate(folder, ["n", "y"])[1], 2)
            self.assertEqual(failure.read_bytes(), b"mine")
            self.assertEqual(success.read_bytes(), b"generated")

    def test_placed_icon_is_still_asked_about_after_the_base_changes(self):
        with tempfile.TemporaryDirectory() as folder:
            self.regenerate(folder)
            failure = Path(folder, "failure.ico")
            failure.write_bytes(b"mine")
            self.assertEqual(self.regenerate(folder, ["n"], content=b"new base image")[1], 1)
            self.assertEqual(failure.read_bytes(), b"mine")
            self.assertEqual(Path(folder, "success.ico").read_bytes(), b"new base image")

    def test_the_templates_own_icons_are_replaced_without_a_question(self):
        # E.g. the launcher's files copied into an existing app: the template's ICOs, never recorded.
        with tempfile.TemporaryDirectory() as folder:
            failure = Path(folder, "failure.ico")
            failure.write_bytes(b"shipped")
            Path(folder, "success.ico").write_bytes(b"mine")
            self.assertEqual(self.regenerate(folder, ["n"])[1], 1, "only the app's own ICO is asked about")
            self.assertEqual(failure.read_bytes(), b"generated")
            self.assertEqual(Path(folder, "success.ico").read_bytes(), b"mine")

    def test_no_answer_keeps_the_icon(self):
        with tempfile.TemporaryDirectory() as folder:
            self.regenerate(folder)
            failure = Path(folder, "failure.ico")
            failure.write_bytes(b"mine")
            self.regenerate(folder, [EOFError()])
            self.assertEqual(failure.read_bytes(), b"mine")


class SmallSizeFinishingTests(unittest.TestCase):
    """Small sizes: averaged in linear light, sharpened, written as PNG without an image library."""

    def test_averaging_happens_in_linear_light(self):
        from pyapp.DONT_CHANGE.scripts.standalone import image_tools

        # One output pixel from 2 x 2 source pixels: two white, two black (premultiplied BGRA, opaque).
        white, black = bytes([255, 255, 255, 255]), bytes([0, 0, 0, 255])
        ((red, green, blue, alpha),) = image_tools._shrink_in_linear_light(white + black + black + white, 1, 2)
        # Half the light is sRGB 0.735 (188/255), not 0.5: plain averaging would make thin lines too dark.
        self.assertAlmostEqual(red, 0.7354, places=3)
        self.assertEqual((red, alpha), (green, 1.0))
        self.assertEqual(blue, red)

    def test_transparent_pixels_do_not_darken_the_average(self):
        from pyapp.DONT_CHANGE.scripts.standalone import image_tools

        white, clear = bytes([255, 255, 255, 255]), bytes([0, 0, 0, 0])
        ((red, _, _, alpha),) = image_tools._shrink_in_linear_light(white + clear + clear + clear, 1, 2)
        self.assertEqual((round(red, 6), alpha), (1.0, 0.25))

    def test_sharpening_keeps_values_in_range_and_skips_large_sizes(self):
        from pyapp.DONT_CHANGE.scripts.standalone import image_tools

        pixels = [(1.0, 1.0, 1.0, 1.0) if index % 2 else (0.0, 0.0, 0.0, 1.0) for index in range(16)]
        sharpened = image_tools._sharpen(pixels, 4, 0.6)
        self.assertTrue(all(0.0 <= channel <= 1.0 for pixel in sharpened for channel in pixel))
        self.assertIs(image_tools._sharpen(pixels, 4, 0.0), pixels)

    def test_the_png_is_valid(self):
        import zlib

        from pyapp.DONT_CHANGE.scripts.standalone import image_tools

        png = image_tools._png_rgba(2, [(1.0, 0.0, 0.0, 1.0)] * 4)
        self.assertTrue(png.startswith(bytes([0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A])))
        self.assertEqual(struct.unpack(">II", png[16:24]), (2, 2))
        length = struct.unpack(">I", png[33:37])[0]
        self.assertEqual(zlib.decompress(png[41 : 41 + length]), bytes([0, 255, 0, 0, 255, 255, 0, 0, 255] * 2))


class IcoSizeTests(unittest.TestCase):
    def test_every_ico_has_all_sizes_including_24_px(self):
        """24 px is what Windows shows at 125 % display scaling; without it, 32 px is shrunk."""
        from pyapp.DONT_CHANGE.scripts.standalone.image_tools import generate_ico_from_png

        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder) / "icon.ico"
            generate_ico_from_png(str(output), str(DONT_CHANGE / "data" / "icons" / "default_icon.png"))
            data = output.read_bytes()
        self.assertEqual(struct.unpack_from("<HHH", data), (0, 1, 7))
        for index, size in enumerate((256, 128, 64, 48, 32, 24, 16)):
            entry = struct.unpack_from("<BBBBHHII", data, 6 + index * 16)
            self.assertEqual(entry[:2], (size % 256, size % 256))
            self.assertEqual(struct.unpack_from(">II", data, entry[-1] + 16), (size, size))

    def test_a_symbol_is_centered_on_the_tile_whatever_its_empty_border(self):
        import zlib

        from pyapp.DONT_CHANGE.scripts.standalone.image_tools import _png_rgba, generate_ico_from_png

        red, clear = (1.0, 0.0, 0.0, 1.0), (0.0, 0.0, 0.0, 0.0)
        results = []
        with tempfile.TemporaryDirectory() as folder:
            for name, size, start in (("middle", 128, 32), ("corner", 200, 0)):
                square = range(start, start + 64)
                pixels = [
                    red if row in square and column in square else clear
                    for row in range(size)
                    for column in range(size)
                ]
                symbol, output = Path(folder, f"{name}.png"), Path(folder, f"{name}.ico")
                symbol.write_bytes(_png_rgba(size, pixels))
                icons = DONT_CHANGE / "data/icons"
                generate_ico_from_png(
                    str(output),
                    str(icons / "default_icon.png"),
                    str(symbol),
                    sub_icon_size=0.63,
                    tile_png_path=str(icons / "symbol_tile.png"),
                    tile_fill=0.9,
                )
                # The 32 px image is written without PNG filters, so its rows are the plain RGBA values.
                data = output.read_bytes()
                png = struct.unpack_from("<I", data, 6 + 4 * 16 + 12)[0]
                length = struct.unpack_from(">I", data, png + 33)[0]
                rows = zlib.decompress(data[png + 41 : png + 41 + length])
                offsets = {(row, column): row * 129 + 1 + column * 4 for row in range(32) for column in range(32)}
                results.append({place for place, at in offsets.items() if rows[at] > 200 and rows[at + 1] < 40})
        self.assertEqual(results[0], results[1])
        columns = [column for _, column in results[0]]
        # The tile's visible part spans columns 13 to 30: the symbol fills most of it, in its middle.
        self.assertEqual((min(columns), max(columns)), (14, 29))

    def test_an_unreadable_picture_makes_no_icon(self):
        from pyapp.DONT_CHANGE.scripts.standalone.image_tools import generate_ico_from_png

        with tempfile.TemporaryDirectory() as folder:
            picture, output = Path(folder, "broken.png"), Path(folder, "icon.ico")
            picture.write_bytes(b"not a picture")
            with self.assertRaises(RuntimeError):
                generate_ico_from_png(str(output), str(picture))
            self.assertFalse(output.exists())

    @unittest.skipUnless(os.name == "nt", "Windows PowerShell only")
    def test_a_company_policy_gets_a_message_instead_of_a_traceback(self):
        from pyapp.DONT_CHANGE.scripts.standalone import image_tools

        # What AppLocker does to PowerShell on a managed PC; then what it does to a blocked program.
        restricted = "$ExecutionContext.SessionState.LanguageMode = 'ConstrainedLanguage'\n"
        with self.assertRaises(image_tools.PowerShellRestrictedError):
            image_tools._run_wpf_powershell(restricted + "Add-Type -AssemblyName PresentationCore\nexit 1")
        blocked = OSError(None, "blocked", None, image_tools.BLOCKED_BY_POLICY)
        with mock.patch("subprocess.run", side_effect=blocked), mock.patch.object(
            gen_icons, "_read_record", return_value={}
        ), mock.patch.object(gen_icons, "_write_record") as written:
            gen_icons._cached_png_image_id.cache_clear()
            with self.assertRaisesRegex(SetupError, "policy restricts.*regenerate icons.cmd"):
                gen_icons.main()
        written.assert_not_called()


if __name__ == "__main__":
    unittest.main()
