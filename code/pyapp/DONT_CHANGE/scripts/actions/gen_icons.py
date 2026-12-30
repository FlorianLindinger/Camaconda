"""Generate this project's ICO files from the configured PNG assets."""

from __future__ import annotations

import ast
import hashlib
import json
import shutil
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache, partial
from pathlib import Path
from typing import Callable, Dict, List, Optional, Set, Tuple

from pyapp.DONT_CHANGE.pyapp_settings import (
    CRASH_LOG_ICON_PATH,
    DEFAULT_ICON_DIR,
    FAILURE_ICON_PATH,
    FOLDER_ICON_PATH,
    GENERATED_ICONS_RECORD_PATH,
    HELP_ICON_PATH,
    ICON_DIR,
    ICON_PATH,
    ICON_PLACEHOLDER_IDS,
    LOG_ICON_PATH,
    OPEN_CODE_ICON_PATH,
    SETTINGS_ICON_PATH,
    STOP_ICON_PATH,
    SUB_ICONS,
    SUCCESS_ICON_PATH,
)
from pyapp.DONT_CHANGE.scripts.console_tools import ANSI_DIM, ANSI_GOOD, ask, styled
from pyapp.DONT_CHANGE.scripts.errors import SetupError
from pyapp.DONT_CHANGE.scripts.settings.config import default_setting_expressions
from pyapp.DONT_CHANGE.scripts.settings.config import settings as load_settings
from pyapp.DONT_CHANGE.scripts.settings.settings_validation import validate
from pyapp.DONT_CHANGE.scripts.standalone.image_tools import (
    PowerShellRestrictedError,
    generate_ico_from_png,
    get_png_image_id,
)

# fmt: off
ICON_PNG_DIR = ICON_DIR  # the project's own icon.png (replace it to change the icons)
ICON_FALLBACK_PNG_DIR = DEFAULT_ICON_DIR
# Untouched symbol starters use the bundled overlay.
SYMBOL_PLACEHOLDER_HASHES = {
    "ed0b681acbe5a93f19473af1527fbf992c2f55666c49f996b620231da45a85f1",  # crash_log_symbol.png
    "9cca1c3cf4a98a7f254c0fb2995bdc45276d5bfa8f21f8d195848d2c768ef836",  # failure_symbol.png
    "435f9b8070fae4ebf287368d2b9ef52c89678e22e0e71ff4b6f0cb8b80524d1d",  # folder_symbol.png
    "1cc119ec4e2ab38b0eaed44ae56688c216bc12562f600fae572e667f24a69be2",  # log_symbol.png
    "4d1aa16381c93cc4d11a4a74223873f294965bba4624de95f65dc241e1dd3684",  # open_code_symbol.png
    "6abfef1fa78e2b572c38c215302476807c7f96c06556c6822c675f840595ab36",  # settings_symbol.png
    "601aa9a91f855845fbf977ea74d07260871456de7981a0cc078b59864cc517ff",  # stop_symbol.png
    "1c55a1342b35ecc11ecf2a13a6386f8612104eb15fb9f5a0c2189d328ccb2379",  # success_symbol.png
    "93a53209dc903fc7c6675f7dadb3d503ebf1f1979c3ef80c579d03e4be21d5b4",  # always_on_top_symbol.png
    "93c102633331ec737ce4fba3675144ad7236c051049ba3f84055e0ad8d782735",  # check_for_updates_symbol.png
    "3e0ed5d44577496d0ea5d1b14930ebdcc0b75ce38a51779e90983ed9ce27b3be",  # change_version_symbol.png
    "2c42d78721516d6a3db6a6caa0c5a1abfeb57e0a729558473ca7079b3dec9c9a",  # help_symbol.png
    "89a71fdf2d8511549c090ecea46c0c8d31f9b93bd403e3ffd8e6f3d08f443990",  # help_symbol.png before 1.0.0
    "55e0d5d64353a0bb274df5b40e5251930d6fc12c0177d2b5e7bead1714cfed38",  # minimize_to_tray_symbol.png
    "244095a184213ec8dcd983cc98cd7d5e1f6f6066c359afa2730cf31c48bd190c",  # project_folder_symbol.png
    "3df263d412725658282117e37106952b29d6c5cd3d494693e15b561c85dfbc94",  # report_problem_symbol.png
    "d66ef2382c9907fed0072b2a95d4213ad0a6a5a0f1f9d4bfa4ca670deaad98f2",  # request_feature_symbol.png
    "94ef40274ff182f3a726f8dbaffe6b81642547e33566d8582570a00630bdc523",  # restart_symbol.png
}
# The ICOs of earlier template versions, replaced without a question like the current ones.
EARLIER_TEMPLATE_ICO_HASHES = {
    # 1.0.0
    "7a3ef6b9f959a089e5b3527260a86cb2380be0cf5c04c7eb0df7d78b0a34a2df",  # settings.ico
    "1af23c35cbb31682ccc988b60499525ec93504969aef08d346621a3d7dee785b",  # stop.ico
    "7984fa2bf944ec2d6206642fde24d4c61faa4d1c347a464d928ef6f9bbc68b8e",  # log.ico
    "0d77f94b60802654455156be136b4638c0270e449a1949cd13f107f00d2be1d1",  # success.ico
    "b2bf8503e07a523652820fec4ff01b0a5f7be23cde8ac6b1ce53b61b1a0fb1eb",  # failure.ico
    "359f5b3346fbda336f4765e55f683912994375fb4f0082f624a8ddff70fe5a72",  # crash_log.ico
    "71d5c53712b0c9f316057b41256010d8ac9594764acb85c14c9f088d532c065d",  # open_code.ico
    "bd297eb65de0b0609b0ae93d37110a1ab9d3d88e80bda56caf5fe97bf39ad205",  # folder.ico
    "0b26e88de4001b718c363cde6efdfce104b2ee52df7fedf08cdeebf252cfae37",  # help.ico
    # 1.1.0 to 2.1.0
    "52b6bb74eb8f4a80f2f84aa201bb2f7546ca827a3a793263523d88c8decd6c13",  # icon.ico
    "a6c58b576294bcc790774aacc85f85a00b677fe0d1a90a5a7b42f1dfe6e6a194",  # settings.ico
    "ade0622abfa34eda062200b2e2f1c681105150619f4d864a48282fafb9a8db41",  # stop.ico
    "8864d13142276e640fbf8055ccf495c9f6fab937b261f8ddf9af2c5e489c9682",  # log.ico
    "43ece0501e46d62af12d27e8887b1fa26184b8c8f310e8fde9c09b5b00f7818c",  # success.ico
    "6e057f430b29038e2f1c84a02f081bd9879e2cc5a486aff8536659600cd4ea05",  # failure.ico
    "0b426f5faf8802eba1cbf9460d5bf9ed61e76ae2e993e27fe05ccc3c0b762bd4",  # crash_log.ico
    "68e406f8ef28000f8094183222a494d7003f4e5d866750f2019e4c0d9d0f45db",  # open_code.ico
    "0fe9209e6b1cdc4b41484aff3a6d134640741e7085259ba3ed5549322ade527d",  # folder.ico
    "88c575d4ef14563a2722a130aed2f7d73d5adfc34bdd8955626c2ea7d8bdc0e4",  # help.ico
    # 2.2.0
    "e641b56a7efcbbe2991f517c1ba99bf322f14e77002a55623b71c5e528690d31",  # icon.ico
    "34138077903966cc37d0092b43f7a542bf490658b145ddf2bf9f8fac20f04e67",  # settings.ico
    "155ff026330b02f671a348cb631a7eeb6a85ca6804f4707cd680748f26ccb3ae",  # stop.ico
    "f9d54d04c784cb2d0a9ef94ba0eb90ae24b625f50aaede5308c68846e0833b2f",  # log.ico
    "a41731c2119e6f39b78313cacf22be4b1ab0e3f5ca8480b9100e835d76456f34",  # success.ico
    "32b906ccdfa7f868dd1b476a6bbb556dccbee4e478d9fe4b495266f93afe9c04",  # failure.ico
    "614aef254ac96be7c3686fdb5377e9e578b449ca4b570dcf19f0403d804aad4d",  # crash_log.ico
    "e3a8bd3ab2364fb0cca89c7b6ecfacf2de028fd4f34d6f4ce02147e2c9080bbc",  # open_code.ico
    "981767c42ce9e5677d15532b6f41eab7c1d78467b59b88700ad3535afb194c2a",  # folder.ico
    "c2d0985d52e1ed1874e171251372e1fe061b8c09f76e7e37f6a657acb913ce45",  # help.ico
    # 2.3.0
    "cf02c5712a4d0a11a067c84902274061501aeb148073e0abd97ae65d4ddc6df7",  # icon.ico
    "667fb6e6c58925c0b78fd4fdaa67cfd40c6b5842a07305a6b23a21808aa394c3",  # settings.ico
    "5f26bf36365c88ab8e341fd1af8cfa5885bb804969dc78f4fd9af91deebb2550",  # stop.ico
    "f8a32cf308af42907e851ae0bec786ad217cf0b76c9a0b29a112af65944dfa1d",  # log.ico
    "a3130f1308a8b0358a0441ec02037638417612ef172677bf6062cb9e62cff54f",  # success.ico
    "cd28bc3910dd24d962ad68f678fb1f212d3837d682d60ce737e056c173bab067",  # failure.ico
    "a70cca27360e381da764d1a194239ae95587371806099e6d530d91c7eb19a1c4",  # crash_log.ico
    "64ed7d515b9b0e1703a3c9fe6f327d86ba1790b057a6bce8448239d652d1e432",  # open_code.ico
    "753a61225c1da060fa65bb26d62845d85aa53d7245631053a4e40c306840d0f1",  # folder.ico
    "86ca2eb02ad93f66a79e7c9c5799b1d64f85791c1fa1ad96ebeac6ba5444e8f7",  # help.ico
}
SYMBOL_TILE = "symbol_tile.png"  # behind every symbol; the app's own replaces the bundled one
ICON_DELETE_TIMEOUT_SECONDS = 2.0
ICON_DELETE_RETRY_DELAY_SECONDS = 0.05
_base = ("icon.png", ICON_PLACEHOLDER_IDS, "default_icon.png")
ICON_GENERATION_SETTINGS = [
    # output ICO, base PNG, base placeholder IDs, fallback base PNG, bundled overlay PNG
    (ICON_PATH, *_base, None),
    (SETTINGS_ICON_PATH, *_base, "settings.png"),
    (STOP_ICON_PATH, *_base, "stop.png"),
    (LOG_ICON_PATH, *_base, "logs.png"),
    (SUCCESS_ICON_PATH, *_base, "success.png"),
    (FAILURE_ICON_PATH, *_base, "failure.png"),
    (CRASH_LOG_ICON_PATH, *_base, "crash_logs.png"),
    (OPEN_CODE_ICON_PATH, *_base, "open_code.png"),
    (FOLDER_ICON_PATH, *_base, "folder.png"),
    (HELP_ICON_PATH, *_base, "help.png"),
]
# fmt: on


def own_symbol(ico_path: str) -> Optional[Path]:
    """Return a custom symbol beside its ICO, such as folder_symbol.png."""
    ico = Path(ico_path)
    symbol = ico.with_name(ico.stem + "_symbol.png")
    if symbol.is_file() and _file_hash(str(symbol)) not in SYMBOL_PLACEHOLDER_HASHES:
        return symbol
    return None


def symbol_tile() -> str:
    """Return the picture behind the symbols: the app's own icons/symbol_tile.png, else the bundled one."""
    bundled, own = Path(ICON_FALLBACK_PNG_DIR) / SYMBOL_TILE, Path(ICON_PNG_DIR) / SYMBOL_TILE
    return str(own if own.is_file() and _file_hash(str(own)) != _file_hash(str(bundled)) else bundled)


def _delete_existing_icon(path: str) -> None:
    """Remove one old icon, retrying transient Windows file locks."""
    deadline = time.monotonic() + ICON_DELETE_TIMEOUT_SECONDS
    while Path(path).exists():
        try:
            Path(path).unlink()
        except FileNotFoundError:
            return
        except OSError as error:
            if time.monotonic() >= deadline:
                raise RuntimeError(f'Could not delete existing icon "{path}": {error}') from error
            time.sleep(ICON_DELETE_RETRY_DELAY_SECONDS)


@lru_cache(maxsize=None)
def _cached_png_image_id(path: str) -> str:
    """Return the cached PNG identifier used to recognize unchanged source assets."""
    return get_png_image_id(path)


def _pick_png(filename: str, placeholder_ids: Tuple[str, ...], fallback_filename: Optional[str]) -> str:
    """Use a changed project PNG, otherwise use its bundled replacement image."""
    project_path = str(Path(ICON_PNG_DIR) / filename)
    if Path(project_path).is_file() and _cached_png_image_id(project_path) not in placeholder_ids:
        return project_path
    if fallback_filename is None:
        raise FileNotFoundError(f'PNG does not exist: "{project_path}"')
    fallback_path = str(Path(ICON_FALLBACK_PNG_DIR) / fallback_filename)
    if not Path(fallback_path).is_file():
        raise FileNotFoundError(f'Fallback PNG does not exist: "{fallback_path}"')
    return fallback_path


def _file_hash(path: str) -> str:
    with Path(path).open("rb") as stream:
        return hashlib.sha256(stream.read()).hexdigest()


def _read_record() -> Dict[str, str]:
    """{ICO file name: hash of the file the generator last installed}."""
    try:
        with Path(GENERATED_ICONS_RECORD_PATH).open(encoding="utf-8") as stream:
            return json.load(stream)
    except (OSError, ValueError):
        return {}


def _write_record(record: Dict[str, str]) -> None:
    """Save the record; without entries the file is removed, so it exists only for an app's own icons."""
    if not record:
        Path(GENERATED_ICONS_RECORD_PATH).unlink(missing_ok=True)
        return
    (Path(GENERATED_ICONS_RECORD_PATH).parent).mkdir(parents=True, exist_ok=True)
    with Path(GENERATED_ICONS_RECORD_PATH).open("w", encoding="utf-8") as stream:
        json.dump(record, stream, indent=2, sort_keys=True)
        stream.write("\n")


def _may_replace(output_path: str) -> bool:
    """Ask before overwriting an ICO the generator did not make."""
    question = f"{Path(output_path).name} was not made by the generator, so it may be your own. Replace it? [y/N]"
    try:
        return ask(question).strip().lower() in ("y", "yes", "j", "ja")
    except EOFError:
        return False


def _install(output_path: str, built_path: str, record: Dict[str, str], shipped: Callable[[], Set[str]]) -> None:
    """Put a freshly built ICO in place: generated ones update silently, others only when the user agrees.

    ``shipped`` returns the hashes of this ICO as the template ships it; such a copy (e.g. copied into an
    existing app with the launcher) is replaced without a question too.
    """
    name = Path(output_path).name
    built = _file_hash(built_path)
    if Path(output_path).is_file():
        current = _file_hash(output_path)
        if current == built:
            record[name] = built
            print(f"  {styled('=', ANSI_DIM)} {name} (unchanged)")
            return
        if current != record.get(name) and current not in shipped() and not _may_replace(output_path):
            print(f"  {styled('=', ANSI_DIM)} {name} (kept)")
            return
    _delete_existing_icon(output_path)
    shutil.copyfile(built_path, output_path)
    record[name] = built
    print(f"  {styled('+', ANSI_GOOD)} {name}")


def main() -> None:
    """Make this project's icons; a PC whose policy forbids it gets a message instead of a traceback."""
    try:
        _build_icons()
    except PowerShellRestrictedError as error:
        raise SetupError(
            f'{error} Run "regenerate icons.cmd" there and copy the .ico files into "{Path(ICON_DIR)}".'
        ) from error


def _build_icons() -> None:
    """Build the icons in ``ICON_GENERATION_SETTINGS`` in a temporary folder, then install them one by one."""
    s = load_settings()
    validate(s)
    tile = symbol_tile() if s.icon_symbol_tile else None
    default_tile = str(Path(ICON_FALLBACK_PNG_DIR) / SYMBOL_TILE)
    fill = float(s.icon_symbol_tile_fill)
    expressions = default_setting_expressions()
    default_size, default_fill = (
        float(ast.literal_eval(expressions[name])) for name in ("icon_symbol_size", "icon_symbol_tile_fill")
    )
    record = _read_record()
    with tempfile.TemporaryDirectory() as folder:
        jobs: List[Tuple[str, str, str, Optional[str], float, str]] = []
        fallbacks: Dict[str, Optional[str]] = {}
        bundled_overlays: Dict[str, Optional[str]] = {}
        for output_path, base_name, base_id, base_fallback, overlay_name in ICON_GENERATION_SETTINGS:
            base_path = _pick_png(base_name, base_id, base_fallback)
            # e.g. stop.ico -> SUB_ICONS["stop"]
            alignment = SUB_ICONS.get(Path(output_path).stem)
            overlay_path = bundled_overlay = None
            if overlay_name is not None and alignment is not None:
                bundled_overlay = str(Path(ICON_FALLBACK_PNG_DIR) / overlay_name)
                custom_symbol = own_symbol(output_path)
                overlay_path = str(custom_symbol) if custom_symbol is not None else bundled_overlay
                if not Path(overlay_path).is_file():
                    raise FileNotFoundError(f'Overlay PNG does not exist: "{overlay_path}"')
            scale = float(s.icon_symbol_size)
            alignment = alignment or "bottom right"
            built_path = str(Path(folder) / Path(output_path).name)
            jobs.append((output_path, built_path, base_path, overlay_path, scale, alignment))
            fallbacks[output_path] = base_fallback
            bundled_overlays[output_path] = bundled_overlay

        def generate(job: Tuple[str, str, str, Optional[str], float, str]) -> str:
            """Build one ICO from the resolved base image, overlay and placement settings."""
            _, built_path, base_path, overlay_path, scale, alignment = job
            return generate_ico_from_png(
                built_path,
                base_path,
                overlay_path,
                sub_icon_size=scale,
                sub_icon_alignment=alignment,
                tile_png_path=tile if overlay_path is not None else None,
                tile_fill=fill,
            )

        with ThreadPoolExecutor(max_workers=max(1, min(4, len(jobs)))) as executor:
            list(executor.map(generate, jobs))

        def shipped(job: Tuple[str, str, str, Optional[str], float, str]) -> Set[str]:
            """Hashes of this ICO built from the bundled pictures: as the template ships it, and with these settings."""
            output_path, built_path, _, _, scale, alignment = job
            fallback = fallbacks[output_path]
            if fallback is None:
                return set()
            hashes = set(EARLIER_TEMPLATE_ICO_HASHES)
            overlay = bundled_overlays[output_path]
            looks = {(default_size, default_tile, default_fill), (scale, tile, fill)}
            for index, (size, picture, share) in enumerate(looks):
                default_path = str(Path(built_path).with_name(f"shipped_{index}_" + Path(built_path).name))
                generate_ico_from_png(
                    default_path,
                    str(Path(ICON_FALLBACK_PNG_DIR) / fallback),
                    overlay,
                    sub_icon_size=size,
                    sub_icon_alignment=alignment,
                    tile_png_path=picture if overlay is not None else None,
                    tile_fill=share,
                )
                hashes.add(_file_hash(default_path))
            return hashes

        # One at a time, in order: this may ask questions.
        try:
            for job in jobs:
                # Built only for an ICO the generator did not make, before asking about it.
                _install(job[0], job[1], record, partial(shipped, job))
        finally:
            # Keep ownership hashes only for icons using the app's own base image, symbol or tile, or other
            # icon_symbol_... settings: an untouched template has no record.
            defaults = {
                Path(job[0]).name
                for job in jobs
                if Path(job[2]).parent == Path(ICON_FALLBACK_PNG_DIR)
                and job[3] == bundled_overlays[job[0]]
                and job[4] == default_size
                and ((tile, fill) == (default_tile, default_fill) or job[3] is None)
            }
            _write_record({name: value for name, value in record.items() if name not in defaults})
