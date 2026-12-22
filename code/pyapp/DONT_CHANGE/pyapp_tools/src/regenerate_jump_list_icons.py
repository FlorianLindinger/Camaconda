"""Regenerate the bundled ICOs used directly by the taskbar jump list."""

import sys
import tempfile
from pathlib import Path

import _ui
from _paths import CODE_DIR, DONT_CHANGE_DIR

sys.path.insert(0, str(CODE_DIR))
from pyapp.DONT_CHANGE.pyapp_settings import DEFAULT_ICON_DIR, JUMP_LIST_ICON_SOURCES
from pyapp.DONT_CHANGE.scripts.standalone.image_tools import generate_ico_from_png


def main() -> None:
    """Render every icon before replacing any bundled files."""
    icon_dir = Path(DEFAULT_ICON_DIR)
    work_dir = DONT_CHANGE_DIR / "tmp"
    work_dir.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=work_dir) as folder:
        built_dir = Path(folder)
        for entry, source in JUMP_LIST_ICON_SOURCES.items():
            generate_ico_from_png(str(built_dir / f"{entry}.ico"), str(icon_dir / source))
        for entry in JUMP_LIST_ICON_SOURCES:
            name = f"{entry}.ico"
            built = built_dir / name
            output = icon_dir / name
            if output.is_file() and output.read_bytes() == built.read_bytes():
                print(f"{name} (unchanged)")
            else:
                built.replace(output)
                print(f"{name} (regenerated)")


if __name__ == "__main__":
    raise SystemExit(_ui.run(main))
