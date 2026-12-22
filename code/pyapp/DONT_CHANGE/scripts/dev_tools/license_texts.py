"""Write the license texts of this Python and of every installed package into one file.

Run by compile-app with the app's Python, so it uses only the standard library:
    python license_texts.py <target file> <folder with texts that packages only name>
"""

from __future__ import annotations

import re
import sys
from importlib import metadata
from pathlib import Path
from typing import Iterator, List, Set

INTRODUCTION = """Licenses of the software in this program

Each package keeps its own license. Some packages are used only while developing the app.
"""
NAMES = ("LICEN", "COPYING", "NOTICE", "COPYRIGHT")


def collect(shared: Path) -> str:
    """The whole text: Python first, then the packages by name, then texts they only refer to."""
    packages = {item.metadata["Name"]: item for item in metadata.distributions() if item.metadata["Name"]}
    parts = [INTRODUCTION]
    python = Path(sys.base_prefix)
    for name in ("LICENSE.txt", "LICENSE"):
        if (python / name).is_file():
            parts.append(section(f"Python {sys.version.split()[0]}", _read(python / name)))
            break
    named: Set[str] = set()
    for name in sorted(packages, key=str.lower):
        package = packages[name]

        def field(key: str, package: metadata.Distribution = package) -> str:
            return "; ".join(str(value) for value in package.metadata.get_all(key) or [])

        classifiers = "; ".join(item for item in field("Classifier").split("; ") if item.startswith("License ::"))
        declared = (field("License-Expression") or field("License") or classifiers).strip()
        texts = list(_texts(package))
        short = declared.splitlines()[0][:200] if declared else "see the project's website"
        address = field("Home-page").strip()
        head = f"License: {short}" + (f"\nWebsite: {address}" if address.startswith("http") else "")
        parts.append(section(f"{name} {package.version}", "\n\n".join([head, *texts])))
        if not any("GNU GENERAL PUBLIC LICENSE" in text.upper() for text in texts):
            # e.g. PySide6 names the LGPL without including it; the LGPL refers to the GPL.
            match = re.search(r"\b(L?)GPL|(Lesser )?General Public License", declared, re.IGNORECASE)
            if match:
                named.add("GPL-3.0")
                if match.group(1) or match.group(2):
                    named.add("LGPL-3.0")
    parts += [section(name, _read(shared / f"{name}.txt")) for name in sorted(named)]
    return "\n".join(parts)


def section(title: str, text: str) -> str:
    """One license text below its title."""
    return f"{'=' * 80}\n{title}\n{'=' * 80}\n\n{text.strip()}\n"


# --- Private helpers ---


def _texts(package: metadata.Distribution) -> Iterator[str]:
    """The package's license files, each text once."""
    seen: Set[str] = set()
    for file in package.files or ():
        if file.suffix in (".py", ".pyc", ".pyi") or not any(name in file.name.upper() for name in NAMES):
            continue
        path = Path(str(file.locate()))
        if path.is_file():
            text = _read(path).strip()
            if text and text not in seen:
                seen.add(text)
                yield text


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


def main(arguments: List[str]) -> None:
    target, shared = Path(arguments[0]), Path(arguments[1])
    text = collect(shared)
    target.write_text(text, encoding="utf-8")
    print(f"License texts of Python and the packages: {len(text) // 1000} kB.")


if __name__ == "__main__":
    main(sys.argv[1:])
