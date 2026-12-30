"""Write the license texts of this Python and of every installed package into one file.

Run by compile-app with the app's Python, so it uses only the standard library:
    python license_texts.py <target file> <folder with texts that packages only name> [<address of the app's source>]

It prints a line with LGPL_LINE or GPL_LINE for every package that asks for more than its text.
"""

from __future__ import annotations

import re
import sys
from importlib import metadata
from pathlib import Path
from typing import Iterator, List, Optional, Pattern, Set, Tuple

INTRODUCTION = """Licenses of the software in this program

Each package keeps its own license. Some packages are used only while developing the app.
"""
NAMES = ("LICEN", "COPYING", "NOTICE", "COPYRIGHT")
LGPL_LINE, GPL_LINE = "LGPL: ", "GPL: "  # what main prints before a package's name, for build_parts.py
LGPL_TITLE = "Libraries under the GNU Lesser General Public License (LGPL)"
LGPL_NOTICE = """This program uses these libraries under the LGPL, whose text is in this file:

{libraries}

You may change these libraries and use the program with your own version of them.
{how}"""
WITH_SOURCE = "Install your version in the program's source code and build it again: {source}"
WITHOUT_SOURCE = "Ask the author of the program for what you need."


def collect(shared: Path, source: str = "") -> Tuple[str, List[str], List[str]]:
    """The license texts, the packages with LGPL code and those that are only under the GPL.

    The text starts with the LGPL notice, then come Python, the packages by name and the texts they
    only refer to. ``source`` is the address of the app's source code.
    """
    packages = {item.metadata["Name"]: item for item in metadata.distributions() if item.metadata["Name"]}
    parts: List[str] = []
    libraries: List[str] = []
    lgpl: List[str] = []
    gpl: List[str] = []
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
        title = f"{name} {package.version}"
        asks = copyleft(short if _GPL_FAMILY.search(short) else classifiers)
        inside = not asks and any(_LGPL_HEADING.search(text) for text in texts)  # e.g. FFmpeg in opencv-python
        if asks == "LGPL" or inside:
            lgpl.append(title)
            libraries.append(f"- {title}{' (parts of it)' if inside else ''}: {_source(package, address)}")
        elif asks == "GPL":
            gpl.append(title)
        head = f"License: {short}" + (f"\nWebsite: {address}" if address.startswith("http") else "")
        parts.append(section(title, "\n\n".join([head, *texts])))
        if not any("GNU GENERAL PUBLIC LICENSE" in text.upper() for text in texts):
            # e.g. PySide6 names the LGPL without including it; the LGPL refers to the GPL.
            match = re.search(r"\b(L?)GPL|((?:Lesser|Library) )?General Public License", declared, re.IGNORECASE)
            if match:
                named.add("GPL-3.0")
                if match.group(1) or match.group(2):
                    named.add("LGPL-3.0")
    parts += [section(name, _read(shared / f"{name}.txt")) for name in sorted(named)]
    if libraries:
        how = WITH_SOURCE.format(source=source) if source else WITHOUT_SOURCE
        parts.insert(0, section(LGPL_TITLE, LGPL_NOTICE.format(libraries="\n".join(libraries), how=how)))
    return "\n".join([INTRODUCTION, *parts]), lgpl, gpl


def copyleft(declared: str) -> str:
    """Which of the two licenses a package leaves you: "GPL", "LGPL" or "" for neither.

    Of several licenses to choose from, the least strict one counts. A paid one does not. Of licenses joined
    by "AND", the strictest one counts. An exception (as for PyInstaller) lifts the GPL, but only that of
    wxWidgets lifts the LGPL.
    """
    return _kind(declared) or ""


def section(title: str, text: str) -> str:
    """One license text below its title."""
    return f"{'=' * 80}\n{title}\n{'=' * 80}\n\n{text.strip()}\n"


# --- Private helpers ---

_GPL = re.compile(r"\bA?GPL|(?<!Lesser )(?<!Library )General Public License", re.IGNORECASE)
_GPL_FAMILY = re.compile(r"\b[AL]?GPL|General Public License", re.IGNORECASE)
_WXWIDGETS_EXCEPTION = re.compile(r"wx(?:windows|widgets).*exception", re.IGNORECASE)
_LGPL_HEADING = re.compile(r"^\s*GNU (?:LESSER|LIBRARY) GENERAL PUBLIC LICENSE\s*$", re.MULTILINE)


# Not the "or" of "GPLv2 or later" and "GNU Library or Lesser General Public License".
_NOT_LATER = r"(?!\(?(?:any\s+)?(?:later|newer|greater|above|lesser)\b)"
_CHOICES = re.compile(r"\s+or\s+" + _NOT_LATER + r"|;|(?<![:/])/(?!/)", re.IGNORECASE)
# The operators of a license expression, such as "(MIT OR GPL-3.0-only) AND LGPL-2.1-only".
_AND, _OR = re.compile(r"\s+AND\s+"), re.compile(r"\s+or\s+" + _NOT_LATER, re.IGNORECASE)
_STRICTNESS = ("", "LGPL", "GPL")


def _kind(declared: str) -> Optional[str]:
    """What copyleft returns, or None if only a paid license is offered. AND binds tighter than OR."""
    text = declared.strip()
    for operator, choose in ((_OR, min), (_AND, max)):
        parts = _split_outside_brackets(operator, text)
        if len(parts) > 1:
            kinds = [_kind(part) for part in parts]
            known = [kind for kind in kinds if kind is not None]
            if not known or (operator is _AND and len(known) < len(kinds)):
                return None
            return choose(known, key=_STRICTNESS.index)
    if text.startswith("(") and text.endswith(")") and _balanced(text[1:-1]):
        return _kind(text[1:-1])
    return _kind_of_words(text)


def _split_outside_brackets(operator: Pattern[str], text: str) -> List[str]:
    parts: List[str] = []
    start = 0
    for match in operator.finditer(text):
        before = text[: match.start()]
        if before.count("(") == before.count(")"):
            parts.append(text[start : match.start()])
            start = match.end()
    return [*parts, text[start:]]


def _balanced(text: str) -> bool:
    depth = 0
    for character in text:
        depth += (character == "(") - (character == ")")
        if depth < 0:
            return False
    return depth == 0


def _kind_of_words(declared: str) -> Optional[str]:
    """The kind of a license in free text, such as "GPLv2 or later" or a list of classifiers."""
    found: Set[str] = set()
    for choice in _CHOICES.split(declared):
        if re.search("commercial|proprietary", choice, re.IGNORECASE):
            continue
        if not _GPL_FAMILY.search(choice):
            found.add("")
        elif _GPL.search(choice):
            found.add("" if "exception" in choice.lower() else "GPL")
        else:  # most exceptions to the LGPL, such as psycopg2's, leave its rules for programs in place
            found.add("" if _WXWIDGETS_EXCEPTION.search(choice) else "LGPL")
    return next((kind for kind in _STRICTNESS if kind in found), None)


def _source(package: metadata.Distribution, address: str) -> str:
    """Where to get the package's source code, as far as the package says."""
    links = {}
    for link in package.metadata.get_all("Project-URL") or []:
        label, _, url = str(link).partition(",")
        links[label.strip().lower()] = url.strip()
    for label in ("source", "source code", "repository", "code", "github", "homepage"):
        if links.get(label):
            return links[label]
    return address if address.startswith("http") else f"https://pypi.org/project/{package.metadata['Name']}"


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
    text, lgpl, gpl = collect(shared, arguments[2] if len(arguments) > 2 else "")
    target.write_text(text, encoding="utf-8")
    print(f"License texts of Python and the packages: {len(text) // 1000} kB.")
    for name in lgpl:
        print(LGPL_LINE + name)
    for name in gpl:
        print(GPL_LINE + name)


if __name__ == "__main__":
    main(sys.argv[1:])
