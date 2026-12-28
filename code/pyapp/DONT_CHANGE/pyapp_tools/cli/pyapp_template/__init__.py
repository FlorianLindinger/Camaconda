"""The command "pyapp-template": a new app from PyApp-Template, or its launcher for an existing project.

Runs on its own with "uvx", outside any project, so it imports nothing from the launcher. The template itself
comes from its newest GitHub release (or --zip). Both commands unpack next to their target and only then
move files into place, so a failed download or a broken ZIP leaves nothing behind.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
import zipfile
from http.client import HTTPException
from importlib import metadata
from pathlib import Path
from typing import Dict, List, NamedTuple, Optional, Sequence, Tuple

REPOSITORY = "FlorianLindinger/PyApp-Template"
LATEST_RELEASE_URL = f"https://api.github.com/repos/{REPOSITORY}/releases/latest"
TIMEOUT_SECONDS = 60
SETTINGS = "code/pyapp/developer_settings.py"
LAUNCHER = "code/pyapp/DONT_CHANGE"
# What an existing project gets. The rest of the template is its example app and its own README, license, ...
ADDED = re.compile(r"code/pyapp/.+|code/pyapp_api\.py|Setup[^/]*\.cmd|\.gitignore|\.gitattributes")
# The template's rules an existing project needs in its own files. Without the first two, Git can break batch files.
NEEDED_RULES = {
    ".gitattributes": ("*.bat text eol=crlf", "*.cmd text eol=crlf"),
    ".gitignore": ("/*.lnk", "/logs/*", "/crash logs/*", "/batch_shortcuts/"),
}
# What stays in the project folder when "add" moves an app into its code folder. Names starting with "." stay too.
PROJECT_FILES = re.compile(
    r"(readme|licen[cs]e|changelog|contributing|citation|security|notice|agents|claude)(\..*)?|docs?|makefile"
    r"|dockerfile|pyproject\.toml|requirements.*\.txt|.*\.lock|.*\.lnk",
    re.IGNORECASE,
)
OVERVIEW = """\
Turn Python scripts into Windows apps with PyApp-Template.

Start a new app in a new folder:
  uvx pyapp-template new "My App"

Add the launcher to a project you already have (run this in its folder):
  uvx pyapp-template add

All options: uvx pyapp-template new --help   or   uvx pyapp-template add --help"""


class UserError(Exception):
    """A problem to show as one message, without a traceback."""


class Release(NamedTuple):
    version: str
    url: str
    sha256: str


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Run the command line; returns the exit code."""
    parser = argparse.ArgumentParser(
        prog="pyapp-template", description="Turn Python scripts into Windows apps with PyApp-Template."
    )
    parser.add_argument("--version", action="version", version=f"pyapp-template {_version()}")
    commands = parser.add_subparsers(dest="command")
    new = commands.add_parser("new", help="create a new app in a new folder")
    new.add_argument(
        "name",
        nargs="?",
        default="App built with PyApp-Template",
        help="the name of the app and its folder (default: %(default)s)",
    )
    add = commands.add_parser("add", help="add the launcher to an existing project; keeps its files")
    add.add_argument("folder", nargs="?", default=".", help="the project folder (default: the current one)")
    add.add_argument("--name", help="the name of the app (default: the name of the folder)")
    add.add_argument("--main", help="the Python file that starts the app, e.g. code/app.py")
    for command in (new, add):
        command.add_argument(
            "--python", metavar="VERSION", help="the app's Python, e.g. 3.13 (default: the template's)"
        )
        command.add_argument(
            "--packages", nargs="+", metavar="PACKAGE", help="packages to install, e.g. pandas PySide6"
        )
        setup = command.add_mutually_exclusive_group()
        setup.add_argument("--setup", action="store_true", help="run Windows Setup after creating the files")
        setup.add_argument("--no-setup", dest="setup", action="store_false", help=argparse.SUPPRESS)
        command.add_argument("--zip", type=Path, help="use this downloaded PyApp-Template-<version>.zip")
    options = parser.parse_args(argv)
    if options.command is None:
        print(OVERVIEW)
        return 0
    try:
        if os.name != "nt" and options.setup:
            raise UserError("Setup runs on Windows. Run this command without --setup to create the files here.")
        if options.command == "new":
            project = new_app(Path.cwd(), options.name, options.zip, options.python, options.packages)
        else:
            folder = Path(options.folder).resolve()
            main_script, moved = offer_code_folder(folder, options.main, options.zip)
            try:
                project = add_launcher(folder, options.name, main_script, options.zip, options.python, options.packages)
            except BaseException:  # Ctrl+C during the download too
                _move_back(folder, moved)
                raise
        if options.setup:
            return run_setup(project)
        _print_next_steps(project)
        return 0
    except (UserError, OSError) as error:
        print(f"ERROR  {error}", file=sys.stderr)
        return 1
    except (KeyboardInterrupt, EOFError):  # EOFError: Ctrl+Z instead of an answer
        print("Canceled.", file=sys.stderr)
        return 130


def new_app(
    parent: Path,
    name: str,
    archive: Optional[Path] = None,
    python: Optional[str] = None,
    packages: Optional[Sequence[str]] = None,
) -> Path:
    """Create the folder `name` in `parent` with the whole template, named `name`; returns the folder."""
    check_name(name)
    check_environment(python, packages)
    project = parent / name
    empty_folder = project.is_dir() and not any(project.iterdir())
    if project.exists() and not empty_folder:
        raise UserError(f'"{project}" already exists. Choose another name, or use "add" for an existing project.')
    with tempfile.TemporaryDirectory(prefix=".pyapp-", dir=str(parent)) as folder:
        files = _unpack(archive, Path(folder))
        _set_settings(files / SETTINGS, {"program_name": name}, python, packages)
        if empty_folder:
            project.rmdir()  # Windows cannot rename onto it; fails if it got files in the meantime
        files.rename(project)
    print(f'Created "{project}". Your code goes into code\\main.py.')
    return project


def add_launcher(
    project: Path,
    name: Optional[str],
    main_script: Optional[str],
    archive: Optional[Path] = None,
    python: Optional[str] = None,
    packages: Optional[Sequence[str]] = None,
) -> Path:
    """Add the launcher to the existing `project` without changing its files; returns the folder."""
    if not project.is_dir():
        raise UserError(f'"{project}" is not a folder. To create a new app, use "pyapp-template new".')
    if (project / "code" / "pyapp").exists():
        raise UserError(
            "This project already has code\\pyapp. To update its launcher, use its developer tool update-launcher."
        )
    name = name or project.name
    check_name(name)
    check_environment(python, packages)
    script = find_main_script(project, main_script)
    values = {
        "program_name": name,
        "main_script_path": "..\\" + script.relative_to(project / "code").as_posix().replace("/", "\\"),
        "user_settings_path": "",  # the template's example settings file is left out
    }
    package_file = find_package_file(project)
    if package_file:
        if packages and package_file.name == "pyproject.toml":
            raise UserError(f'"{package_file}" lists the packages. Add yours there instead of using --packages.')
        # Relative to code/pyapp, like every path in the settings.
        values["requirements_path"] = "../../" + package_file.relative_to(project).as_posix()
    with tempfile.TemporaryDirectory(prefix=".pyapp-", dir=str(project)) as folder:
        files = _unpack(archive, Path(folder))
        _set_settings(files / SETTINGS, values, python, packages)
        (files / "code" / "pyapp" / "default_settings.py").unlink(missing_ok=True)
        wanted = [path.relative_to(files).as_posix() for path in files.rglob("*") if path.is_file()]
        wanted = [item for item in wanted if ADDED.fullmatch(item)]
        kept = [item for item in wanted if (project / item).exists()]
        # code/pyapp moves last and as a whole: it marks a finished "add".
        for item in wanted:
            if item not in kept and not item.startswith("code/pyapp/"):
                (files / item).rename(project / item)
        (files / "code" / "pyapp").rename(project / "code" / "pyapp")
    print(f'Added the launcher to "{project}". It starts {script.relative_to(project)}.')
    if package_file:
        print(f"It installs the packages of your {package_file.relative_to(project)}: keep changing them in that file.")
    for item in kept:
        rules = _missing_rules(project / item, NEEDED_RULES.get(item, ()))
        if rules:
            print(f"Please add these lines to your {item}:")
            print("".join(f"  {rule}\n" for rule in rules), end="")
        elif item not in NEEDED_RULES:
            print(f"Kept your own {item}.")
    return project


def offer_code_folder(
    project: Path, main_script: Optional[str], archive: Optional[Path] = None
) -> Tuple[Optional[str], List[str]]:
    """Offer to move an app without a code folder into one; returns the main script and the moved names.

    Asks only in a terminal. Projects built as a package are left alone: moving their files breaks the build.
    """
    if not project.is_dir() or (project / "code").exists() or project in (Path.home(), Path(project.anchor)):
        return main_script, []
    scripts = sorted(path.name for path in project.glob("*.py") if path.name != "__init__.py")
    is_package = any((project / name).exists() for name in ("setup.py", "setup.cfg", "__init__.py"))
    is_package = is_package or "[build-system]" in _read_text(project / "pyproject.toml")
    if not scripts or is_package or not sys.stdin.isatty():
        return main_script, []
    if main_script is None and "main.py" not in scripts and len(scripts) > 1:
        raise UserError(f"Which file starts the app? Found {', '.join(scripts)}. Name it, e.g. --main {scripts[0]}")
    names = sorted(path.name for path in project.iterdir() if not _stays(path))
    if main_script is not None:
        script = (project / main_script).resolve()
        if not script.is_file():
            raise UserError(f'"{script}" does not exist. Give --main relative to the project folder.')
        if _top_name(project, script) not in names:
            raise UserError(
                f'"{script}" would not move into the code folder. The launcher only starts files from there.'
            )
        main_script = str(script.relative_to(project))
    if archive is not None and _top_name(project, archive.resolve()) in names:
        raise UserError(f'"{archive}" would move into the code folder. Put the ZIP outside the project folder first.')
    print(f'The launcher needs your app in a folder named "code". These would move into "{project / "code"}":')
    print("".join(f"  {name}\n" for name in names), end="")
    if input("Move them? [y/N] ").strip().lower() not in ("y", "yes"):
        raise UserError("Nothing was changed.")
    (project / "code").mkdir()
    moved: List[str] = []
    try:
        for name in names:
            (project / name).rename(project / "code" / name)
            moved.append(name)
    except BaseException:  # e.g. a file that is open in another program
        _move_back(project, moved)
        raise
    return main_script and str(Path("code") / main_script), moved


def find_main_script(project: Path, given: Optional[str]) -> Path:
    """The Python file in `project`/code that starts the app: `given`, main.py or the only one there."""
    code = project / "code"
    if given:
        script = (project / given).resolve()
        if not script.is_file():
            raise UserError(f'"{script}" does not exist. Give --main relative to the project folder.')
        if code not in script.parents:
            raise UserError(f'"{script}" is not in "{code}". The launcher only starts files from the code folder.')
        return script
    if not code.is_dir():
        raise UserError(
            'This project has no folder named "code". Move your Python files into one, then run this again. '
            'To start without code of your own, use "pyapp-template new".'
        )
    scripts = sorted(path for path in code.glob("*.py") if path.name not in ("__init__.py", "pyapp_api.py"))
    if code / "main.py" in scripts:
        return code / "main.py"
    if len(scripts) == 1:
        return scripts[0]
    found = ", ".join(path.name for path in scripts) or "no Python file"
    raise UserError(f"Which file starts the app? The code folder has {found}. Name it, e.g. --main code/app.py")


def find_package_file(project: Path) -> Optional[Path]:
    """The project's own package list the launcher can read as it is; None leaves the choice to Setup.

    Setup offers to copy the packages of the files left out here: options such as -r, and uv's sources.
    """
    for path in (project / "pyproject.toml", project / "code" / "pyproject.toml"):
        text = _read_text(path)
        table = re.search(r"(?ms)^\[project\][ \t]*(#[^\n]*)?$(.*?)(?=^\[|\Z)", text)
        listed = table and re.search(r"(?m)^dependencies\s*=\s*\[(\s|#[^\n]*\n)*[\"']", table[2])
        if listed and not re.search(r"(?m)^\[+tool\.uv\.(sources|index)\b", text):
            return path
        if listed:
            return None
    for path in (project / "requirements.txt", project / "code" / "requirements.txt"):
        lines = [line.strip() for line in _read_text(path).splitlines()]
        lines = [line for line in lines if line and not line.startswith("#")]
        if lines:
            return None if any(line.startswith("-") for line in lines) else path
    return None


def check_name(name: str) -> None:
    """Refuse names Windows cannot use for the folder and the shortcuts."""
    reserved = re.fullmatch(r"(con|prn|aux|nul|com\d|lpt\d)(\..*)?", name, re.IGNORECASE)
    if (
        not name.strip()
        or reserved
        or name != name.strip()
        or name.endswith(".")
        or re.search(r'[<>:"/\\|?*\x00-\x1f]', name)
    ):
        raise UserError(f'"{name}" cannot be used as a file name on Windows. Choose another name.')


def check_environment(python: Optional[str], packages: Optional[Sequence[str]]) -> None:
    """Refuse a Python version or packages the settings file cannot hold; uv checks whether they exist."""
    if python is not None:
        plain = re.fullmatch(r"(\d+)\.(\d+)(\.\d+)?", python)
        if not re.fullmatch(r"[\w.@<>=,+ -]+", python) or (plain and (int(plain[1]), int(plain[2])) < (3, 8)):
            raise UserError(f'"{python}" is not a Python version the launcher can use. Give 3.8 or newer, e.g. 3.13')
    for package in packages or ():
        if not re.match(r"[A-Za-z0-9]", package) or re.search(r'\\|"""|[\x00-\x1f]', package):
            raise UserError(f'"{package}" is not a package. Give names as for pip, e.g. --packages pandas PySide6')


def latest_release() -> Release:
    """The newest release's ZIP with the whole template."""
    request = urllib.request.Request(
        LATEST_RELEASE_URL, headers={"Accept": "application/vnd.github+json", "User-Agent": "pyapp-template"}
    )
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:  # noqa: S310
            data = json.loads(response.read().decode("utf-8"))
    except (OSError, ValueError) as error:
        raise UserError(f"Cannot ask GitHub for the newest release: {error}. {_manual_download()}") from error
    for asset in data.get("assets", []):
        match = re.fullmatch(r"PyApp-Template-(\d[^/]*)\.zip", asset.get("name", ""))
        digest = str(asset.get("digest") or "")
        if match and digest.startswith("sha256:"):
            return Release(match.group(1), asset["browser_download_url"], digest[len("sha256:") :])
    raise UserError(f"The newest release has no ZIP of the whole template. {_manual_download()}")


def run_setup(project: Path) -> int:
    """Run the app's Setup in this console; returns its exit code."""
    print("Running Setup ...\n", flush=True)
    environment = {**os.environ, "PYAPP_ENTRYPOINT_NO_PAUSE": "1"}
    # A relative path: cmd.exe would misread a project folder such as "R&D".
    command = [os.environ.get("COMSPEC", "cmd.exe"), "/d", "/c", f"{LAUNCHER}/B/run.bat".replace("/", "\\"), "setup"]
    return subprocess.run(command, cwd=str(project), env=environment, check=False).returncode  # noqa: S603


# --- Private helpers ---


def _version() -> str:
    try:
        return metadata.version("pyapp-template")
    except metadata.PackageNotFoundError:
        return "(not installed, run from its source files)"


def _stays(path: Path) -> bool:
    """Whether `path` belongs to the project folder, not to the app's code."""
    is_environment = (path / "pyvenv.cfg").is_file()
    return path.name.startswith(".") or is_environment or bool(PROJECT_FILES.fullmatch(path.name))


def _top_name(project: Path, path: Path) -> str:
    """The file or folder directly in `project` that holds `path`; "" if it is somewhere else."""
    return path.relative_to(project).parts[0] if project in path.parents else ""


def _move_back(project: Path, names: Sequence[str]) -> None:
    """Undo offer_code_folder, unless the launcher is already in the code folder."""
    code = project / "code"
    if (code / "pyapp").exists():
        return
    for name in names:
        (code / name).rename(project / name)
    if code.is_dir() and not any(code.iterdir()):
        code.rmdir()


def _print_next_steps(project: Path) -> None:
    setup = next((path.name for path in sorted(project.glob("Setup*.cmd"))), "the Setup file")
    print(f'\nNext, on Windows:\n  1. Double-click "{setup}" in that folder.')
    print("  2. Start your app with the shortcut that Setup creates there.")


def _manual_download() -> str:
    return f"Download it from https://github.com/{REPOSITORY}/releases/latest and use --zip PATH."


def _unpack(archive: Optional[Path], folder: Path) -> Path:
    """Unpack the template into `folder`; returns the folder with its files."""
    if archive is None:
        release = latest_release()
        print(f"Downloading PyApp-Template {release.version} ...", flush=True)
        archive = folder / "template.zip"
        try:
            with urllib.request.urlopen(release.url, timeout=TIMEOUT_SECONDS) as response:  # noqa: S310
                data = response.read()
        except (OSError, HTTPException) as error:  # HTTPException: the connection ended early
            raise UserError(f"The download failed: {error}. {_manual_download()}") from error
        if hashlib.sha256(data).hexdigest() != release.sha256:
            raise UserError("The downloaded file is damaged (wrong checksum). Try again.")
        archive.write_bytes(data)
    target = folder / "t"  # short: the paths inside are long
    try:
        with zipfile.ZipFile(archive) as bundle:
            bundle.extractall(target)  # drops drive letters and ".." from the names
    except (OSError, zipfile.BadZipFile) as error:
        raise UserError(f"Cannot unpack {archive}: {error}") from error
    tops = list(target.iterdir())
    files = tops[0] if len(tops) == 1 else target
    if not (files / SETTINGS).is_file() or not (files / LAUNCHER).is_dir():
        raise UserError(f"{archive.name} is not a PyApp-Template-<version>.zip with the whole template.")
    return files


def _set_settings(path: Path, values: Dict[str, str], python: Optional[str], packages: Optional[Sequence[str]]) -> None:
    """Replace one-line text settings and add the packages; the rest of the file keeps its bytes."""
    data = path.read_bytes()
    if python is not None:
        values = {**values, "python_version": python}
    for name, value in values.items():
        line = f"{name} = {json.dumps(value, ensure_ascii=False)}".encode()
        data, count = re.subn(rb"(?m)^" + name.encode() + rb" = [^\r\n]*", lambda _match, line=line: line, data)
        if count != 1:
            raise UserError(f"{path.name} of this template version has no line for {name}.")
    if packages:
        block = re.search(rb'(?ms)^packages = """(\r?\n).*?(?=^""")', data)
        if not block:
            raise UserError(f'{path.name} of this template version has no list "packages".')
        lines = b"".join(package.encode() + block[1] for package in packages)
        data = data[: block.end()] + lines + data[block.end() :]
    path.write_bytes(data)


def _read_text(path: Path) -> str:
    """The file's text, or "" if it is missing or not UTF-8, the only encoding the launcher reads."""
    try:
        return path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError):
        return ""


def _missing_rules(path: Path, rules: Sequence[str]) -> List[str]:
    present = {" ".join(line.split()) for line in path.read_text(encoding="utf-8", errors="replace").splitlines()}
    return [rule for rule in rules if rule not in present]
