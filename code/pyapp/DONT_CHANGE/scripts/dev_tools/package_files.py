"""Package lists from other tools (requirements.txt, pyproject.toml, ...): offer to install them.

An app moved into the template often brings its own package list. Setup and the dev tool
package-files look for one in the code folder and the project folder (not in subfolders), and
offer what to do with the packages that "packages" and requirements_path do not have yet:

    1  add them to "packages" and install them (like the dev tool add)
    2  install them only, not recorded (the next exact sync removes them again)
    3  replace "packages" with the files' packages
    4  use the file as requirements_path (one requirements file only)
    5  not now: ask again next time
    6  don't ask again for these files, until their packages change (kept in
       code/pyapp/package_files_seen.json, committed: other PCs are not asked either)

Read without running anything: setup.py is not read, as only running it would tell its packages.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Callable, Dict, List, NamedTuple, Optional, Sequence, Tuple, Union

from pyapp.DONT_CHANGE import pyapp_settings as paths
from pyapp.DONT_CHANGE.scripts.config import (
    DEV_SETTINGS_PATH,
    all_packages,
    edit_settings,
    package_entries,
    parse_requirements,
    project_source,
    require_editable_packages,
    requirement_key,
    requirements_file_entries,
    requirements_file_path,
    set_list_setting,
    settings,
)
from pyapp.DONT_CHANGE.scripts.console_tools import (
    ask,
    print_choices,
    print_heading,
    print_info,
    print_success,
    print_warn,
)
from pyapp.DONT_CHANGE.scripts.errors import SetupError

# Where to look, and for which names (exact names, then requirements*.txt).
SEARCH_FOLDERS = (paths.PYTHON_SCRIPTS_DIR, paths.SHORTCUT_OUTPUT_DIR)  # code/ and the project folder
FILE_NAMES = ("pyproject.toml", "Pipfile", "setup.cfg", "environment.yml", "environment.yaml", "requirements.in")
# The answers, committed next to developer_settings.py so other PCs aren't asked again.
STATE_PATH = Path(paths.PACKAGE_FILES_SEEN_PATH)
PROJECT_DIR = Path(paths.SHORTCUT_OUTPUT_DIR)  # the answers name files relative to it

Found = List[Tuple[Path, List[str]]]  # (file, its packages)


# ------------------------------------------------------------ reading the files


def find_package_files(folders: Optional[Sequence[str]] = None) -> List[Path]:
    """Known package files directly in these folders, without the export of the dev tool export."""
    found: List[Path] = []
    seen = set()
    for folder in SEARCH_FOLDERS if folders is None else folders:
        base = Path(folder).absolute()
        if os.path.normcase(str(base)) in seen or not base.is_dir():
            continue
        seen.add(os.path.normcase(str(base)))
        candidates = [base / name for name in FILE_NAMES] + sorted(base.glob("requirements*.txt"))
        found += [path for path in candidates if path.is_file()]
    return found


def read_packages(path: Path) -> List[str]:
    """The packages a file lists; [] when it lists none or cannot be read."""
    try:
        text = path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError):
        return []
    name = path.name.lower()
    if name == "pyproject.toml":
        return pyproject_packages(text)
    if name == "pipfile":
        return pipfile_packages(text)
    if name == "setup.cfg":
        return setup_cfg_packages(text)
    if name.startswith("environment."):
        return environment_yml_packages(text)
    # requirements files: options such as -r, -e, --index-url are not packages
    return [entry for entry in parse_requirements(text) if not entry.startswith("-")]


def _section(text: str, header: str) -> str:
    """The body of a [header] section of a TOML or INI file ("" without one)."""
    match = re.search(rf"(?m)^\[{re.escape(header)}\][ \t]*(?:#.*)?$", text)
    if not match:
        return ""
    end = re.search(r"(?m)^\[", text[match.end() :])
    return text[match.end() : match.end() + end.start()] if end else text[match.end() :]


def _string_array(text: str, key: str) -> List[str]:
    """The strings of `key = [...]` in a TOML section, also over several lines and with "[extras]"."""
    match = re.search(rf"(?m)^{re.escape(key)}\s*=\s*\[", text)
    if not match:
        return []
    values: List[str] = []
    position = match.end()
    while position < len(text):
        char = text[position]
        if char in "\"'":
            end = text.find(char, position + 1)
            if end < 0:
                break
            values.append(text[position + 1 : end])
            position = end + 1
        elif char == "#":  # a comment up to the line end
            newline = text.find("\n", position)
            position = len(text) if newline < 0 else newline
        elif char == "]":
            break
        else:
            position += 1
    return [value.strip() for value in values if value.strip()]


def pyproject_packages(text: str) -> List[str]:
    """[project] dependencies, else Poetry's [tool.poetry.dependencies]."""
    packages = _string_array(_section(text, "project"), "dependencies")
    return packages or _poetry_table(_section(text, "tool.poetry.dependencies"))


def pipfile_packages(text: str) -> List[str]:
    return _poetry_table(_section(text, "packages"))


def untranslated_constraints(path: Path) -> List[str]:
    """Warnings for Poetry or Pipfile constraints that the offered requirements leave out."""
    text = _text(path)
    name = path.name.lower()
    if name == "pyproject.toml" and not _string_array(_section(text, "project"), "dependencies"):
        body = _section(text, "tool.poetry.dependencies")
    elif name == "pipfile":
        body = _section(text, "packages")
    else:
        return []
    notes: List[str] = []
    _poetry_table(body, notes)
    return [f"{_relative(path)}: {note}" for note in notes]


def _poetry_table(body: str, notes: Optional[List[str]] = None) -> List[str]:
    """`name = "^1.2"` or `name = {version = ">=1", ...}` lines as requirements (not python itself).

    What cannot be carried over is described in `notes`, if given.
    """
    packages: List[str] = []
    for match in re.finditer(r'(?m)^\s*"?([A-Za-z0-9][A-Za-z0-9._-]*)"?\s*=\s*(.+?)\s*$', body):
        name, value = match.group(1), match.group(2)
        if name.lower() == "python":
            continue
        table = value.startswith("{")
        version = re.search(r"""\bversion\s*=\s*["']([^"']*)["']""", value) if table else None
        # A marker holds quotes of the other kind: "sys_platform == 'win32'".
        markers = re.search(r"""\bmarkers\s*=\s*(["'])(.*?)\1""", value) if table else None
        spec = version.group(1) if version else value.strip("\"'") if value[:1] in "\"'" else "*"
        packages.append(name + _version_spec(spec) + (f"; {markers.group(2)}" if markers else ""))
        if notes is None:
            continue
        if value.startswith("["):
            notes.append(f"{name}: its list of constraints (e.g. one per Python version) is not taken over.")
        elif table and re.search(r"\bpython\s*=", value):
            notes.append(f"{name}: its python condition is not taken over.")
        elif "|" in spec:
            notes.append(f'{name}: the alternatives "{spec}" do not fit one requirement; only the name is offered.')
    return packages


def _version_spec(spec: str) -> str:
    """Poetry/Pipenv version text as a PEP 440 specifier: "^1.2" -> ">=1.2,<2", "1.2" -> "==1.2"."""
    spec = spec.strip()
    if spec in ("", "*") or "|" in spec:  # "|": alternatives, which untranslated_constraints reports
        return ""
    return ",".join(_version_clause(part.strip()) for part in spec.split(",") if part.strip())


def setup_cfg_packages(text: str) -> List[str]:
    """install_requires in [options]: the lines below it that are indented, or its own value."""
    body = _section(text, "options")
    match = re.search(r"(?m)^install_requires\s*=[ \t]*(.*)$((?:\n[ \t]+.*|\n[ \t]*)*)", body)
    if not match:
        return []
    return parse_requirements("\n".join([match.group(1), *match.group(2).splitlines()]).replace(";\n", "\n"))


def environment_yml_packages(text: str) -> List[str]:
    """The "- pip:" list of a conda environment file (conda's own packages are not pip packages)."""
    match = re.search(r"(?m)^(\s*)-\s*pip\s*:\s*$", text)
    if not match:
        return []
    packages: List[str] = []
    indent = len(match.group(1))
    for line in text[match.end() :].splitlines()[1:] if text[match.end() :].startswith("\n") else []:
        if not line.strip():
            continue
        item = re.match(r"^(\s*)-\s*(.+?)\s*$", line)
        if not item or len(item.group(1)) <= indent:
            break
        packages.append(item.group(2).strip("\"'"))
    return [entry for entry in packages if not entry.startswith("-")]


# ------------------------------------------------------------ what is new, and what was dismissed


def missing_packages(found: Found, known: Sequence[str]) -> List[str]:
    """The files' packages that are not among `known`, in file order.

    Once per package and environment marker: "x<2; python_version < '3.11'" and
    "x>=2; python_version >= '3.11'" are both offered.
    """
    known_names = {requirement_key(entry) for entry in known}
    seen = set()
    missing: List[str] = []
    for _path, packages in found:
        for entry in packages:
            if requirement_key(entry) not in known_names and _entry_key(entry) not in seen:
                seen.add(_entry_key(entry))
                missing.append(entry)
    return missing


class ReplacementPlan(NamedTuple):
    wanted: List[str]  # the new "packages"
    added: List[str]  # not in "packages" before
    changed: List[str]  # same package, other requirement: "old -> new"
    removed: List[str]  # in "packages" before, not in the files
    kept: List[str]  # unchanged
    skipped: List[str]  # in the files, but already in the requirements_path file


def replacement_plan(current: Sequence[str], offered: Sequence[str], in_file: Sequence[str]) -> ReplacementPlan:
    """What replacing "packages" with the files' packages changes, per package and environment marker."""
    file_keys = {requirement_key(entry) for entry in in_file}
    wanted: List[str] = []
    skipped: List[str] = []
    for entry in offered:
        if requirement_key(entry) in file_keys:
            skipped.append(entry)
        elif _entry_key(entry) not in {_entry_key(w) for w in wanted}:
            wanted.append(entry)
    before = {_entry_key(entry): entry for entry in current}
    after = {_entry_key(entry) for entry in wanted}
    added = [entry for entry in wanted if _entry_key(entry) not in before]
    changed = [
        f"{before[_entry_key(e)]} -> {e}"
        for e in wanted
        if _entry_key(e) in before and before[_entry_key(e)].replace(" ", "") != e.replace(" ", "")
    ]
    kept = [
        e for e in wanted if _entry_key(e) in before and before[_entry_key(e)].replace(" ", "") == e.replace(" ", "")
    ]
    removed = [entry for entry in current if _entry_key(entry) not in after]
    return ReplacementPlan(wanted, added, changed, removed, kept, skipped)


def fingerprint(found: Found) -> Dict[str, str]:
    """{file: hash of its content}: an answer lasts until a file changes.

    Files are named relative to the project folder (others by their full path) and hashed
    with LF line endings, so the answers fit every checkout of the project.
    """
    result: Dict[str, str] = {}
    for path, packages in found:
        try:
            data = path.read_bytes().replace(b"\r\n", b"\n")
        except OSError:
            data = "\n".join(packages).encode("utf-8")
        try:
            name = path.resolve().relative_to(PROJECT_DIR.resolve()).as_posix()
        except ValueError:
            name = path.as_posix()
        # lower case, not normcase: that would turn the slashes into backslashes on Windows
        result[name.lower()] = hashlib.sha256(data).hexdigest()[:16]
    return result


def dismissed(found: Found, state_path: Optional[Path] = None) -> bool:
    try:
        seen = json.loads((state_path or STATE_PATH).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(seen, dict) and all(seen.get(key) == value for key, value in fingerprint(found).items())


def dismiss(found: Found, state_path: Optional[Path] = None) -> None:
    state_path = state_path or STATE_PATH
    seen: Dict[str, str] = {}
    try:
        loaded = json.loads(state_path.read_text(encoding="utf-8"))
        seen = loaded if isinstance(loaded, dict) else {}
    except (OSError, ValueError):
        pass
    seen.update(fingerprint(found))
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_text(json.dumps(seen, indent=2), encoding="utf-8")


# ------------------------------------------------------------ the question


def check_package_files(*, always: bool = False, answer: Optional[Callable[[str], str]] = None) -> None:
    """Find package files, show what developer_settings.py lacks and do what the user chooses.

    always: also when the files were dismissed before (the dev tool); Setup passes False.
    """
    from pyapp.DONT_CHANGE.scripts.config import package_index_problem
    from pyapp.DONT_CHANGE.scripts.dev_tools import pyproject_import as project

    s = settings()
    if project_source(s):
        if always:
            require_editable_packages(s)
        return
    own = requirements_file_path(s)
    found: Found = []
    indexes: List[str] = []
    sources: Dict[str, Dict[str, str]] = {}
    versions: Dict[str, str] = {}
    details: List[project.ProjectDetails] = []
    for path in find_package_files():
        if own and os.path.normcase(str(path)) == os.path.normcase(own):
            continue  # already read by the launcher
        packages = read_packages(path)
        text = _text(path)
        if path.name.lower() == "pyproject.toml":
            details.append(project.read_details(text))
            indexes += details[-1].indexes
            sources.update(details[-1].sources)
        elif path.name.lower() == "pipfile":
            indexes += project.pipfile_indexes(text)
        elif path.suffix.lower() in (".txt", ".in"):
            indexes += project.requirements_indexes(text)
        if packages or path.name.lower() == "pyproject.toml":
            found.append((path, packages))
            versions = {**project.lock_versions(path.parent), **versions}
    missing, notes = project.with_sources(missing_packages(found, all_packages(s)), sources)
    notes += [note for path, _packages in found for note in untranslated_constraints(path)]
    current_indexes = list(getattr(s, "package_indexes", []) or [])
    new_indexes = [i for i in dict.fromkeys(indexes) if i not in current_indexes and package_index_problem(i) is None]
    notes += [f"Package index not taken over: {package_index_problem(i)}" for i in indexes if package_index_problem(i)]
    offers = [offer for item in details for offer in project.settings_offers(item, s, [*all_packages(s), *missing])]
    if not missing and not new_indexes and not offers:
        if always:
            print_info("No package file with packages or settings that developer_settings.py lacks was found.")
        return
    if not always and dismissed(found):
        return
    reply = answer or ask
    settled = True  # every question answered: don't ask again until the files change
    if missing or new_indexes:
        choice = _ask_packages(found, missing, new_indexes, notes, versions, own, reply)
        if choice == "later":
            print_info("Nothing was changed; Setup asks again next time (dev tool: package-files).")
            return
        if choice == "never":
            dismiss(found)
            print_info("Nothing was changed. The dev tool package-files shows them again.")
            return

        def write_indexes() -> None:
            if new_indexes:
                print("\n".join(edit_settings({"package_indexes": current_indexes + new_indexes})))

        if missing:
            pin = choice == "add_pinned"
            entries = [pinned(e, versions) if pin else e for e in missing]
            if not _apply("add" if pin else choice, found, entries, settings(), sources, write_indexes):
                settled = False  # cancelled: ask again next time
        else:
            write_indexes()
    if offers:
        print_heading("Settings from pyproject.toml")
        for offer in offers:
            response = _reply(reply, offer.question + " [y/n, Enter = ask again later]").lower()
            if response in ("y", "yes", "j", "ja"):
                offer.apply()
            elif response not in ("n", "no", "nein"):
                settled = False
    if settled:
        dismiss(found)


def pinned(entry: str, versions: Dict[str, str]) -> str:
    from pyapp.DONT_CHANGE.scripts.dev_tools.pyproject_import import pinned as pin

    return pin(entry, versions)


def _text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError):
        return ""


def _reply(reply: Callable[[str], str], question: str) -> str:
    try:
        return reply(question).strip()
    except EOFError:  # no console, e.g. Setup run by a script: like Enter
        return ""


def _ask_packages(
    found: Found,
    missing: List[str],
    new_indexes: List[str],
    notes: List[str],
    versions: Dict[str, str],
    own: Optional[str],
    reply: Callable[[str], str],
) -> str:
    """Show the packages and indexes developer_settings.py lacks; return the chosen action."""
    print_heading("Packages from other tools")
    for path, packages in found:
        print_info(f"{_relative(path)}: {len(packages)} package" + ("" if len(packages) == 1 else "s"))
    if missing:
        # A warning badge: the app may lack these until the developer chooses below.
        print_warn('Not yet in "packages" of developer_settings.py; choose below what should happen:')
        print_choices(
            [
                e + (f"   (tested: {versions[requirement_key(e)]})" if requirement_key(e) in versions else "")
                for e in missing
            ]
        )
    if new_indexes:
        print_info(
            "Package indexes, added to package_indexes with any choice below but the last two: "
            + ", ".join(new_indexes)
        )
    for note in notes:
        print_warn(note)
    options: List[Tuple[str, str]] = []
    if missing and any(requirement_key(e) in versions and "@" not in e for e in missing):
        options.append(
            ("add_pinned", 'Add them to "packages" with the versions in the lock file, as tested (recommended)')
        )
    if missing:
        recommended = "" if options else " (recommended)"
        options += [
            ("add", f'Add them to "packages" and install the newest allowed versions{recommended}'),
            ("install", "Install them only, without recording them (the next exact sync removes them)"),
            ("replace", 'Use exactly the packages of these files: "packages" loses the others (shown first)'),
        ]
        plain = [path for path, _packages in found if path.suffix.lower() in (".txt", ".in")]
        if len(found) == 1 and plain and not own and not project_options(plain[0]):
            options.append(("use", f"Use {_relative(found[0][0])} as requirements_path: the launcher reads that file"))
    else:
        options.append(("indexes", "Add the package indexes"))
    options += [("later", "Not now: ask again next time"), ("never", "Don't ask again until these files change")]
    print_heading("What should happen?")
    print_choices([text for _key, text in options])
    answer = _reply(reply, f"Choose 1-{len(options)} (Enter = not now):")
    return options[int(answer) - 1][0] if answer.isdecimal() and 1 <= int(answer) <= len(options) else "later"


def project_options(path: Path) -> bool:
    """Whether a requirements file has option lines (-r, --index-url, ...), which requirements_path rejects."""
    return any(line.strip().startswith("-") for line in _text(path).splitlines())


def _apply(
    choice: str,
    found: Found,
    missing: List[str],
    s: Union[ModuleType, SimpleNamespace],
    sources: Optional[Dict[str, Dict[str, str]]] = None,
    write_indexes: Callable[[], None] = lambda: None,
) -> bool:
    """Carry out the chosen action; False when the user cancelled it, and nothing was changed.

    sources: git and URL sources by package, also applied to the packages "replace" writes.
    write_indexes: records the new package indexes; called only once the action goes ahead.
    """
    from pyapp.DONT_CHANGE.scripts.dev_tools import pyproject_import as project
    from pyapp.DONT_CHANGE.scripts.dev_tools.common import COMMIT_HINT, confirm, prepare
    from pyapp.DONT_CHANGE.scripts.env.uv import run_uv
    from pyapp.DONT_CHANGE.scripts.env.venv import add_packages, refuse_mutation_while_running, sync

    if choice == "indexes":
        write_indexes()
        return True
    refuse_mutation_while_running()
    if choice != "replace":  # replace asks once more first
        write_indexes()
    if choice == "add":
        prepare()
        add_packages(missing)
        print_success("Added: " + " ".join(missing))
        print_info(COMMIT_HINT)
    elif choice == "install":
        prepare()
        run_uv(["pip", "install", "--python", paths.VENV_PYTHON_EXE, *missing])
        dismiss(found)
        print_success("Installed without recording: " + " ".join(missing))
        print_warn('The next exact sync removes them again; the dev tool add records them in "packages".')
    elif choice == "replace":
        # The same direct references (git tag, URL) as the other choices, not the bare names.
        offered, _notes = project.with_sources(
            [entry for _path, packages in found for entry in packages], sources or {}
        )
        plan = replacement_plan(package_entries(s), offered, requirements_file_entries(s))
        print_heading('Replace "packages"')
        for label, entries in (
            ("Add", plan.added),
            ("Change", plan.changed),
            ("Remove", plan.removed),
            ("Keep", plan.kept),
        ):
            print_info(f"{label + ':':8}" + (", ".join(entries) or "(none)"))
        if plan.skipped:
            print_info("Already in the requirements_path file, so not added: " + ", ".join(plan.skipped))
        print_info("Packages that the remaining ones need stay installed as their dependencies.")
        try:
            agreed = confirm('Write this list to "packages" and sync the environment?')
        except EOFError:
            agreed = False
        if not agreed:
            print_info("Nothing was changed; Setup asks again next time (dev tool: package-files).")
            return False
        write_indexes()
        set_list_setting("packages", plan.wanted)
        prepare()
        sync(paths.VENV_PYTHON_EXE, exact=True)
        print_success('"packages" now lists the packages of these files.')
        print_info(COMMIT_HINT)
    elif choice == "use":
        path = found[0][0]
        listed = {requirement_key(entry) for entry in found[0][1]}
        kept = [entry for entry in package_entries(s) if requirement_key(entry) not in listed]
        relative = os.path.relpath(str(path), str(Path(DEV_SETTINGS_PATH).parent))
        edit_settings({"requirements_path": relative})
        if len(kept) != len(package_entries(s)):
            set_list_setting("packages", kept)  # a package may not be in both places
        prepare()
        print_success(f'requirements_path = "{relative}": the launcher installs the packages of that file.')
        print_info(COMMIT_HINT)
    else:
        raise SetupError(f"Unknown choice {choice!r}.")
    return True


def _relative(path: Path) -> str:
    try:
        return str(path.relative_to(paths.SHORTCUT_OUTPUT_DIR))
    except ValueError:
        return str(path)


def cmd_package_files(_arguments: List[str]) -> None:
    """Install the packages of a requirements.txt, pyproject.toml, Pipfile, ... in the code folder."""
    check_package_files(always=True)


# --- Private helpers ---


def _version_clause(clause: str) -> str:
    """One Poetry clause as PEP 440: "^1.2" -> ">=1.2,<2", "~1.2.3" -> ">=1.2.3,<1.3", "1.2" -> "==1.2"."""
    if clause[0] in "^~" and clause[1:2] != "=":  # "~=" is already PEP 440
        version = clause[1:].strip()
        upper = _upper_bound(version, caret=clause[0] == "^")
        return f">={version}" + (f",<{upper}" if upper else "")
    if clause[0].isdigit():
        return "==" + clause
    return clause


def _upper_bound(version: str, *, caret: bool) -> Optional[str]:
    """The exclusive upper bound of Poetry's ^version (or ~version); None without a version number."""
    match = re.match(r"\d+(?:\.\d+)*", version)
    if not match:
        return None
    parts = [int(part) for part in match.group().split(".")]
    # The part that grows. ^: the first non-zero one (^1.2 -> <2, ^0.2.3 -> <0.3, ^0.0 -> <0.1).
    # ~: the second one, or the only one (~1.2 and ~1.2.3 -> <1.3, ~1 -> <2).
    first_non_zero = next((i for i, part in enumerate(parts) if part), len(parts) - 1)
    index = first_non_zero if caret else min(1, len(parts) - 1)
    upper = parts[: index + 1]
    upper[index] += 1
    return ".".join(str(part) for part in upper)


def _entry_key(entry: str) -> Tuple[str, str]:
    """(project name, environment marker) of a requirement; the marker without spaces or quote style."""
    marker = entry.split(";", 1)[1] if ";" in entry else ""
    return requirement_key(entry), re.sub(r"\s+", "", marker).replace('"', "'")
