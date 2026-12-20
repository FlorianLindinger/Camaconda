"""The license texts of Camaconda and of everything the single .exe contains."""

from collections.abc import Iterator
from importlib import metadata
from pathlib import Path

from src import config

# texts the packages themselves do not include
LICENSES_DIR = config.SRC_DIR / "licenses"
OWN_LICENSE = (
    config.CODE_DIR if config.COMPILED else config.CODE_DIR.parent
) / "LICENSE.md"
NAMES = ("LICEN", "COPYING", "NOTICE", "COPYRIGHT")
INTRODUCTION = """Licenses of Camaconda and the software it uses

Camaconda (https://github.com/FlorianLindinger/Camaconda) comes first, then the packages it uses.
They keep their own licenses.

Camaconda uses Qt and PySide6 under the GNU Lesser General Public License, version 3, whose text is
below with the GNU General Public License it refers to. Their source code: https://code.qt.io.
You may replace them with your own version, also in the single .exe: change the package in
Camaconda's public source code and build the .exe again with the compilation tools in code/pyapp.
"""


def license_text() -> str:
    """One text with Camaconda's introduction and every license, for people to read."""
    parts = [
        INTRODUCTION,
        _section("Camaconda", OWN_LICENSE.read_text(encoding="utf-8")),
    ]
    for package in sorted(metadata.distributions(), key=lambda item: item.name.lower()):
        title = f"{package.name} {package.version}"
        texts = list(_texts(package))
        if not texts:
            fields = package.metadata
            declared = fields.get("License-Expression") or fields.get("License")
            texts = [f"License: {declared or 'see the project website'}"]
        parts += [_section(title, text) for text in texts]
    for path in sorted(LICENSES_DIR.glob("*.txt")):
        parts.append(_section(path.stem, path.read_text(encoding="utf-8")))
    return "\n".join(parts)


def write_license_file() -> Path:
    """Save ``license_text()`` with this computer's data and return the file."""
    path = config.LOCAL_DATA_DIR / "licenses.txt"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(license_text(), encoding="utf-8")
    return path


# --- Private helpers ---


def _texts(package: metadata.Distribution) -> Iterator[str]:
    seen: set[str] = set()
    for file in package.files or ():
        # Qt's wheels name their commercial license, which does not apply here
        if "Commercial" in file.name or file.suffix in (".py", ".pyc"):
            continue
        if not any(name in file.name.upper() for name in NAMES):
            continue
        path = Path(str(file.locate()))
        if path.is_file():  # the .exe has no files it does not need
            text = path.read_text(encoding="utf-8", errors="replace")
            if text not in seen:
                seen.add(text)
                yield text


def _section(title: str, text: str) -> str:
    return f"{'=' * 80}\n{title}\n{'=' * 80}\n\n{text.strip()}\n"
