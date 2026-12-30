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

Settings copied from pyproject.toml ask separately and remember their answers per file and setting.
Read without running anything: setup.py is not read, as only running it would tell its packages.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Callable, Dict, List, NamedTuple, Optional, Sequence, Tuple, Union

from pyapp.DONT_CHANGE import pyapp_settings as paths
from pyapp.DONT_CHANGE.scripts.console_tools import (
    ask,
    finish_tool,
    print_choices,
    print_heading,
    print_info,
    print_success,
    print_warn,
)
from pyapp.DONT_CHANGE.scripts.dev_tools import pyproject_import as project
from pyapp.DONT_CHANGE.scripts.env.project_dependencies import legacy_array
from pyapp.DONT_CHANGE.scripts.errors import SetupError
from pyapp.DONT_CHANGE.scripts.settings.config import (
    DEV_SETTINGS_PATH,
    all_packages,
    package_entries,
    parse_requirements,
    project_source,
    require_editable_packages,
    requirement_key,
    requirements_file_entries,
    requirements_file_path,
    settings,
)
from pyapp.DONT_CHANGE.scripts.settings.settings_edit import edit_settings, set_list_setting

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


def _project_entries(text: str) -> Optional[List[str]]:
    if sys.version_info >= (3, 11):
        import tomllib

        project = tomllib.loads(text).get("project", {})
        if not isinstance(project, dict) or "dependencies" not in project:
            return None
        values = project["dependencies"]
    else:
        body = _section(text, "project")
        field = re.search(r"(?m)^[ \t]*dependencies\s*=\s*", body)
        if not field:
            return None
        values = legacy_array(body, field.end())
    if not isinstance(values, list) or not all(isinstance(item, str) for item in values):
        raise ValueError("Expected project.dependencies to be a list of strings")
    return [item.strip() for item in values if isinstance(item, str) and item.strip()]


def pyproject_packages(text: str) -> List[str]:
    """[project] dependencies, else Poetry's [tool.poetry.dependencies]."""
    try:
        packages = _project_entries(text)
    except ValueError:
        return []
    return packages if packages is not None else _poetry_table(_section(text, "tool.poetry.dependencies"))


def pipfile_packages(text: str) -> List[str]:
    return _poetry_table(_section(text, "packages"))


def untranslated_constraints(path: Path) -> List[str]:
    """Warnings for Poetry or Pipfile constraints that the offered requirements leave out."""
    text = _text(path)
    name = path.name.lower()
    if name == "pyproject.toml":
        try:
            if _project_entries(text) is not None:
                return []
        except ValueError as error:
            return [f"{_relative(path)}: skipped unsupported project dependencies ({error})."]
        body = _section(text, "tool.poetry.dependencies")
    elif name == "pipfile":
        body = _section(text, "packages")
    else:
        return []
    notes: List[str] = []
    _poetry_table(body, notes)
    return [f"{_relative(path)}: {note}" for note in notes]


def _source_fields(value: str) -> Dict[str, object]:
    if sys.version_info >= (3, 11):
        import tomllib

        try:
            fields = tomllib.loads("item = " + value)["item"]
        except ValueError:
            return {}
        if isinstance(fields, dict):
            return fields
    return {}


def _direct_source(name: str, value: str) -> Optional[str]:
    """Translate unambiguous Poetry/Pipfile HTTPS sources without losing constraints."""
    from urllib.parse import urlsplit

    table = _source_fields(value)
    if not table:
        return None
    keys = set(table)
    origins = keys & {"git", "url", "file"}
    refs = keys & {"rev", "ref", "branch", "tag"}
    if len(origins) != 1 or len(refs) > 1 or (refs and "git" not in origins):
        return None
    if keys - origins - refs - {"extras", "markers", "subdirectory", "optional", "editable", "version"}:
        return None
    if table.get("optional") or table.get("editable") or table.get("version", "*") != "*":
        return None
    url = table[origins.pop()]
    if not isinstance(url, str) or not re.fullmatch(r"https://[^\s?#;@\\]+", url):
        return None
    try:
        if not urlsplit(url).hostname:
            return None
    except ValueError:
        return None
    extras = table.get("extras", [])
    if not isinstance(extras, list) or not all(isinstance(e, str) and re.fullmatch(r"[\w.-]+", e) for e in extras):
        return None
    if extras:
        name += "[" + ",".join(extras) + "]"
    if "git" in table:
        url = "git+" + url
    for field in (*refs, "subdirectory"):
        if field in table:
            part = table[field]
            if not isinstance(part, str) or not re.fullmatch(r"[\w./+-]+", part) or ".." in part.split("/"):
                return None
            url += ("#subdirectory=" if field == "subdirectory" else "@") + part
    markers = table.get("markers", "")
    if not isinstance(markers, str) or "\n" in markers or "\r" in markers:
        return None
    return f"{name} @ {url}" + (f" ; {markers}" if markers else "")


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
        if table and re.search(r"\boptional\s*=\s*true\b", value):
            if notes is not None:
                notes.append(f"{name}: skipped optional dependency. Add explicitly if needed.")
            continue
        if table and re.search(r"\b(path|git|url|file|source|index|hg|svn|bzr)\s*=", value):
            direct = _direct_source(name, value)
            if direct:
                packages.append(direct)
            elif notes is not None:
                notes.append(f"{name}: skipped custom source. Check the URL, version, path or index before adding it.")
            continue
        if table and re.search(r"\bextras\s*=", value):
            field = re.search(r"\bextras\s*=\s*", value)
            try:
                extras = legacy_array(value, field.end()) if field else []
                if not all(isinstance(extra, str) for extra in extras):
                    raise ValueError
            except ValueError:
                if notes is not None:
                    notes.append(f"{name}: skipped unsupported extras.")
                continue
            if extras:
                name += "[" + ",".join(str(extra) for extra in extras) + "]"
        if value[:1] in ("'", '"'):
            value = value[: value.find(value[0], 1) + 1]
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


class ImportPlan(NamedTuple):
    """Unambiguous changes and the input files that require a decision."""

    additions: List[str]
    conflicts: List[str]


def import_plan(found: Found, known: Sequence[str]) -> ImportPlan:
    """Compare by package and marker, preserving first-seen order and both sides of conflicts."""
    known_keys = {_entry_key(entry) for entry in known}
    entries: Dict[Tuple[str, str], Tuple[Path, str]] = {}
    conflicts: List[str] = []
    for path, packages in found:
        for entry in packages:
            key = _entry_key(entry)
            previous = entries.get(key)
            if previous is None:
                entries[key] = (path, entry)
            elif previous[1].split(";", 1)[0].strip() != entry.split(";", 1)[0].strip():
                conflicts.append(f"{previous[0]} ({previous[1]}) and {path} ({entry})")
    additions = [
        entry for key, (_, entry) in entries.items() if key not in known_keys and (key[0], "") not in known_keys
    ]
    return ImportPlan(additions if not conflicts else [], conflicts)


def missing_packages(found: Found, known: Sequence[str]) -> List[str]:
    """Return additions only when the input files agree."""
    return import_plan(found, known).additions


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
    plan = import_plan([(Path("replacement"), list(offered))], [])
    if plan.conflicts:
        raise SetupError("Conflicting requirements: " + ", ".join(plan.conflicts))
    for entry in plan.additions:
        key = _entry_key(entry)
        if key[0] in file_keys:
            skipped.append(entry)
        else:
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


def fingerprint(found: Found, prefix: str = "") -> Dict[str, str]:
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
        result[prefix + name.lower()] = hashlib.sha256(data).hexdigest()[:16]
    return result


def dismissed(found: Found, state_path: Optional[Path] = None, *, prefix: str = "") -> bool:
    try:
        seen = json.loads((state_path or STATE_PATH).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(seen, dict) and all(seen.get(key) == value for key, value in fingerprint(found, prefix).items())


def dismiss(found: Found, state_path: Optional[Path] = None, *, prefix: str = "") -> None:
    state_path = state_path or STATE_PATH
    seen: Dict[str, str] = {}
    try:
        loaded = json.loads(state_path.read_text(encoding="utf-8"))
        seen = loaded if isinstance(loaded, dict) else {}
    except (OSError, ValueError):
        pass
    seen.update(fingerprint(found, prefix))
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_text(json.dumps(seen, indent=2), encoding="utf-8")


# ------------------------------------------------------------ the question


def check_package_files(*, always: bool = False, answer: Optional[Callable[[str], str]] = None) -> None:
    """Find package files, show what developer_settings.py lacks and do what the user chooses.

    always: also when the files were dismissed before (the dev tool); Setup passes False.
    """
    from pyapp.DONT_CHANGE.scripts.settings.config import package_index_problem

    s = settings()
    if project_source(s):
        if always:
            require_editable_packages(s)
        return
    own = requirements_file_path(s)
    found: Found = []
    indexes: List[str] = []
    notes: List[str] = []
    versions: Dict[str, str] = {}
    projects: List[Tuple[Path, project.ProjectDetails]] = []
    for path in find_package_files():
        if own and os.path.normcase(str(path)) == os.path.normcase(own):
            continue  # already read by the launcher
        packages = read_packages(path)
        text = _text(path)
        if path.name.lower() == "pyproject.toml":
            details = project.read_details(text)
            projects.append((path, details))
            indexes += details.indexes
            packages, warnings = project.with_sources(packages, details.sources)
            notes.extend(warnings)
        elif path.name.lower() == "pipfile":
            indexes += project.pipfile_indexes(text)
        elif path.suffix.lower() in (".txt", ".in"):
            indexes += project.requirements_indexes(text)
        if packages or path.name.lower() in ("pyproject.toml", "pipfile"):
            found.append((path, packages))
            versions = {**project.lock_versions(path.parent), **versions}
    plan = import_plan(found, all_packages(s))
    if plan.conflicts:
        print_warn("Resolve conflicting requirements before importing:")
        for conflict in plan.conflicts:
            print_warn(conflict)
        return
    missing = plan.additions
    # The settings validator requires every distribution to live in a single file.
    owned = {requirement_key(entry) for entry in requirements_file_entries(s)}
    notes.extend(
        f"{entry}: add this marker branch in the requirements_path file."
        for entry in missing
        if requirement_key(entry) in owned
    )
    missing = [entry for entry in missing if requirement_key(entry) not in owned]
    notes += [note for path, _packages in found for note in untranslated_constraints(path)]
    current_indexes = list(getattr(s, "package_indexes", []) or [])
    new_indexes = [i for i in dict.fromkeys(indexes) if i not in current_indexes and package_index_problem(i) is None]
    notes += [f"Package index not taken over: {package_index_problem(i)}" for i in indexes if package_index_problem(i)]
    reply = answer or ask
    has_package_offer = bool(missing or new_indexes)
    if has_package_offer and (always or not dismissed(found)):
        choice = _ask_packages(found, missing, new_indexes, notes, versions, own, reply)
        if choice == "later":
            print_info("Setup will show these package choices next time.")
        elif choice == "never":
            dismiss(found)
            print_info("Package choices hidden until the source files change. Run package-files to see them again.")
        else:

            def write_indexes() -> None:
                if new_indexes:
                    print("\n".join(edit_settings({"package_indexes": current_indexes + new_indexes})))

            if missing:
                pin = choice == "add_pinned"
                entries = [pinned(e, versions) if pin else e for e in missing]
                if _apply("add" if pin else choice, found, entries, settings(), None, write_indexes):
                    dismiss(found)
                elif always:  # the package-files tool, not Setup's offer
                    finish_tool("CANCELLED")
            else:
                write_indexes()
                dismiss(found)
    elif not has_package_offer:
        for note in notes:
            print_warn(note)

    offered_settings = False
    for path, details in projects:
        if _review_project_settings(path, details, always, reply):
            offered_settings = True
    if always and not (has_package_offer or offered_settings or notes):
        print_info("No packages or settings to import from the files found.")


def _review_project_settings(
    path: Path, details: project.ProjectDetails, always: bool, reply: Callable[[str], str]
) -> bool:
    """Review eligible settings from one file, with a separate dismissal for each setting."""
    s = settings()
    source: Found = [(path, [])]
    offers = [
        offer
        for offer in project.settings_offers(details, s, all_packages(s))
        if always or not dismissed(source, prefix=f"pyproject-setting:{offer.key}:")
    ]
    if not offers:
        return False

    print_heading(f"Migrate app settings from {_relative(path)}")
    print_info("Approved values are copied to code/pyapp/developer_settings.py. Keep the TOML file for your tools.")
    for offer in offers:
        print_info(offer.question)
        print_choices(("Copy this setting", "Ask again next time", "Don't ask again until this file changes"))
        response = _reply(reply, "Choose 1-3 (Enter = ask again next time):").lower()
        if response == "1":
            offer.apply()
        elif response == "3":
            dismiss(source, prefix=f"pyproject-setting:{offer.key}:")
            print_info("Run Developer Tools > package-files to review this setting again.")
    return True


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
    if any(path.name.lower() == "pyproject.toml" for path, _packages in found):
        print_info("Dependencies selected for import go to packages in code/pyapp/developer_settings.py.")
        print_info("Install only adds packages to the environment. Other app settings are reviewed separately.")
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
