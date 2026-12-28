"""Prepare a launcher release: check, bump the version, finish the changelog and build the zip.

    release.bat                     only check whether a release is possible
    release.bat 1.0.0               test the candidate ZIP on a VirtualBox clone before accepting it
    release.bat patch               also: 1.2.3 -> 1.2.4 (minor, major, or an exact version)
    release.bat 1.0.0 --allow-dirty release although there are uncommitted changes
    release.bat patch --quick       check_all --quick (not test_all_pythons, test_fresh_clone)

Before anything changes, it runs check_all: leaks, changelog, repository, Ruff, Pyrefly, the tests,
test_all_pythons (Python 3.8, the configured Python and the newest) and test_fresh_clone. With the new version it also saves pyapp_settings' PROTECTED_* lists in
data/protected_baseline.json: until the next MAJOR version, the tests refuse to take an entry off.
The notes come from the "## unreleased" section of CHANGELOG.md, which becomes "## <version> - <date>"
(also in toolkit/CHANGELOG.md if the toolkit changed); the command pyapp-template (cli/pyproject.toml) gets the same version;
a new empty section is added above it. The zip holds the files of DONT_CHANGE that Git tracks, in a
top-level DONT_CHANGE folder, and is written to DONT_CHANGE/pyapp_tools/maintain/zip_releases (Git keeps only its
.gitkeep, so the zips stay on this PC). Nothing is committed, tagged or uploaded: review the result, commit it
and publish it with the commands this tool prints at the end (docs/RELEASE_NOTES.md explains them).
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import runpy
import subprocess
import sys
import time
import zipfile
from pathlib import Path
from typing import List, Optional, Tuple

import _git
import _ui
import check_report
import test_clean_windows
from _paths import DONT_CHANGE_DIR, PROJECT_ROOT, RELEASES_FOLDER

SETTINGS_PATH = DONT_CHANGE_DIR / "pyapp_settings.py"
CHANGELOG_PATH = DONT_CHANGE_DIR / "CHANGELOG.md"
CLI_PATH = DONT_CHANGE_DIR / "pyapp_tools" / "cli" / "pyproject.toml"  # the command pyapp-template
BASELINE_PATH = DONT_CHANGE_DIR / "data" / "protected_baseline.json"
CHECK_ALL = Path(__file__).with_name("check_all.py")
LAUNCHER_FOLDER = "code/pyapp/DONT_CHANGE/"
VERSION_LINE = re.compile(r'^LAUNCHER_VERSION = "(\d+\.\d+\.\d+)"', flags=re.MULTILINE)
CLI_VERSION_LINE = re.compile(r'^version = "\d+\.\d+\.\d+"', flags=re.MULTILINE)
# "## unreleased", or "## 1.2.3 - unreleased" while LAUNCHER_VERSION already names that coming version.
UNRELEASED = re.compile(r"^## (?:(\d+\.\d+\.\d+) - )?unreleased[ \t]*$", flags=re.MULTILINE | re.IGNORECASE)
RELEASED = re.compile(r"^## (\d+\.\d+\.\d+) - (?!unreleased)", flags=re.MULTILINE | re.IGNORECASE)
NEXT_HEADING = re.compile(r"^## ", flags=re.MULTILINE)


def as_tuple(version: str) -> Tuple[int, ...]:
    return tuple(int(part) for part in version.split("."))


def next_version(current: str, request: str) -> str:
    """The version for "patch", "minor", "major" or an exact X.Y.Z."""
    major, minor, patch = as_tuple(current)
    if request == "major":
        return f"{major + 1}.0.0"
    if request == "minor":
        return f"{major}.{minor + 1}.0"
    if request == "patch":
        return f"{major}.{minor}.{patch + 1}"
    if not re.fullmatch(r"\d+\.\d+\.\d+", request):
        raise RuntimeError(f'"{request}" is not patch, minor, major or a version like 1.2.3.')
    return request


def current_version(settings_text: str) -> str:
    match = VERSION_LINE.search(settings_text)
    if not match:
        raise RuntimeError("LAUNCHER_VERSION was not found in pyapp_settings.py.")
    return match.group(1)


def unreleased_notes(changelog: str) -> str:
    """The text of the unreleased section; a release without notes is refused."""
    match = UNRELEASED.search(changelog)
    if not match:
        raise RuntimeError('CHANGELOG.md has no "## unreleased" section.')
    following = NEXT_HEADING.search(changelog, match.end())
    notes = changelog[match.end() : following.start() if following else len(changelog)].strip()
    if not notes:
        raise RuntimeError('The "## unreleased" section of CHANGELOG.md is empty. Describe the changes first.')
    return notes


def has_unreleased_notes(changelog: str) -> bool:
    try:
        return bool(unreleased_notes(changelog))
    except RuntimeError:
        return False


def check_version_is_new(current: str, new: str, changelog: str) -> None:
    released = RELEASED.findall(changelog)
    if new in released:
        raise RuntimeError(f"Version {new} was already released according to CHANGELOG.md.")
    if as_tuple(new) < as_tuple(current):
        raise RuntimeError(f"Version {new} is older than the current version {current}.")


def with_released_changelog(changelog: str, version: str, date: str) -> str:
    """Date the unreleased section and start a new, empty one above it."""
    match = UNRELEASED.search(changelog)
    if not match:
        raise RuntimeError('CHANGELOG.md has no "## unreleased" section.')
    return changelog[: match.start()] + f"## unreleased\n\n## {version} - {date}" + changelog[match.end() :]


def with_version(settings_text: str, version: str) -> str:
    return VERSION_LINE.sub(f'LAUNCHER_VERSION = "{version}"', settings_text, count=1)


def with_cli_version(pyproject: str, version: str) -> str:
    """The command's pyproject.toml with the launcher's version: both are published together."""
    text, count = CLI_VERSION_LINE.subn(f'version = "{version}"', pyproject)
    if count != 1:
        raise RuntimeError(f"{CLI_PATH.name} of the command pyapp-template needs exactly one version line.")
    return text


def read_text(path: Path) -> Tuple[str, bool]:
    raw = path.read_bytes().decode("utf-8")
    return raw.replace("\r\n", "\n"), "\r\n" in raw


def write_text(path: Path, text: str, crlf: bool) -> None:
    path.write_bytes((text.replace("\n", "\r\n") if crlf else text).encode("utf-8"))


def git(*arguments: str) -> str:
    # Fixed Git commands in the project folder.
    return _git.output(PROJECT_ROOT, *arguments).decode("utf-8", "replace")


def tracked_launcher_files() -> List[str]:
    return [name for name in git("ls-files", "-z", "--", LAUNCHER_FOLDER).split("\0") if name]


def archive_name(path: str) -> str:
    """Where a tracked file goes in the zip: replacing the folder is how a project updates."""
    return "DONT_CHANGE/" + path[len(LAUNCHER_FOLDER) :]


def verify_zip(candidate: Path, version: str, files: List[str]) -> None:
    """Require one copy of every tracked launcher file and the expected version.

    Git decides the line endings of a checkout, so they count only where Windows or Linux needs one kind.
    """
    expected = {archive_name(name): PROJECT_ROOT / name for name in files}
    with zipfile.ZipFile(candidate) as archive:
        names = archive.namelist()
        missing = sorted(expected.keys() - set(names))
        extra = sorted(set(names) - expected.keys())
        if missing or extra or len(names) != len(expected):
            raise RuntimeError(f"ZIP manifest mismatch or duplicate entries. Missing {missing}, unexpected {extra}.")
        for member, source in expected.items():
            content = archive.read(member)
            if _without_cr(content) != _without_cr(source.read_bytes()):
                raise RuntimeError(f"ZIP differs from the checkout at {member}.")
            if _wrong_line_endings(member, content):
                raise RuntimeError(f"ZIP has the wrong line endings in {member}.")
        settings = archive.read("DONT_CHANGE/pyapp_settings.py").decode("utf-8")
        if current_version(settings) != version:
            raise RuntimeError("The zip does not contain the new version.")


def _without_cr(content: bytes) -> bytes:
    return content if b"\0" in content else content.replace(b"\r\n", b"\n")


def _wrong_line_endings(name: str, content: bytes) -> bool:
    if name.endswith((".bat", ".cmd")):
        return b"\n" in content.replace(b"\r\n", b"")
    return name.endswith(".sh") and b"\r" in content


def build_zip(
    version: str,
    files: List[str],
    *,
    clean_windows: bool = False,
    destination: Optional[Path] = None,
    report: Optional[Path] = None,
) -> Path:
    folder = destination or PROJECT_ROOT / LAUNCHER_FOLDER / RELEASES_FOLDER
    target = folder / f"PyApp-Template-launcher-{version}.zip"
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(target.name + ".tmp")
    try:
        with zipfile.ZipFile(temporary, "w", zipfile.ZIP_DEFLATED) as archive:
            for name in files:
                source = PROJECT_ROOT / name
                if not source.is_file():
                    raise RuntimeError(f"Missing tracked file: {name}")
                archive.write(source, archive_name(name))
        verify_zip(temporary, version, files)
        if clean_windows:
            # Leave any previous ZIP intact until this exact candidate has passed.
            evidence = report / "windows" if report else None
            test_clean_windows.check_zip_on_every_windows(temporary, evidence=evidence)
        temporary.replace(target)
    finally:
        temporary.unlink(missing_ok=True)  # a failed attempt leaves no half-written zip
    return target


def publish_commands(version: str) -> List[str]:
    """The Git Bash commands that make a draft release of `version` on GitHub, each file with its label."""
    folder = LAUNCHER_FOLDER + RELEASES_FOLDER
    full, launcher, sums = f"PyApp-Template-{version}.zip", f"PyApp-Template-launcher-{version}.zip", "SHA256SUMS.txt"
    create = (
        f"gh release create v{version} --draft --target $(git rev-parse origin/main)"
        f' --title "PyApp-Template {version}" --notes-file RELEASE_NOTES-{version}.md'
        f' "{full}#New app: whole template"'
        f' "{launcher}#Update an existing app: only the DONT_CHANGE folder"'
        f' "{sums}#Checksums of both files"'
    )
    return [
        "git fetch origin",
        f"git archive --format=zip --prefix=PyApp-Template/ -o {folder}/{full} origin/main",
        f"cd {folder} && sha256sum {full} {launcher} > {sums}",
        create,
        f"gh release edit v{version} --draft=false --latest  # publishes it, after a look at the draft",
    ]


def protected_baseline(version: str) -> str:
    """The PROTECTED_* lists of pyapp_settings.py as JSON, recorded for the release `version`.

    pyapp_tools/tests/src/test_template_contract.py refuses to take an entry off a list before the next MAJOR
    version, so this snapshot is what existing projects of this release may rely on.
    """
    lists = runpy.run_path(str(SETTINGS_PATH), run_name="pyapp_settings_for_release")["PROTECTED"]
    data = {
        "launcher_version": version,
        "note": "Written by pyapp_tools/release: what was protected at that release. Do not edit by hand.",
        **lists,
    }
    return json.dumps(data, indent=2) + "\n"


def checks_pass(quick: bool, *, allow_warnings: bool = False, report: Optional[Path] = None) -> bool:
    """check_all: leaks, changelog, repository, Ruff, Pyrefly and tests, with its own output.

    Without `quick` also test_all_pythons (Python 3.8, the configured Python and the newest) and test_fresh_clone, which
    find what only an old or new Python breaks, files missing from Git and what only a first Setup
    shows; both take minutes.
    """
    env = {key: value for key, value in os.environ.items() if not key.upper().startswith("PYAPP_")}
    if "PYAPP_STARTUP_BASELINE" in os.environ:
        env["PYAPP_STARTUP_BASELINE"] = os.environ["PYAPP_STARTUP_BASELINE"]
    # This Python runs a fixed tool of this checkout; its output is shown as it comes.
    command = [sys.executable, "-B", "-X", "utf8", str(CHECK_ALL)]
    if quick:
        command.append("--quick")
    if report:
        command.extend(["--skip-clean-windows", "--report-dir", str(report)])
    if allow_warnings:
        command.append("--allow-warnings")
    completed = subprocess.run(  # noqa: S603
        command,
        env=env,
        stdin=subprocess.DEVNULL,
        check=False,
    )
    if report:
        if completed.returncode != 2 or not (report / "results.json").is_file():
            return False
        _, rows = json.loads((report / "results.json").read_text(encoding="utf-8"))
        return [row[1] for row in rows if row[1] != "passed"] == ["omitted by request"]
    return completed.returncode == 0


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("version", nargs="?", help="patch, minor, major or an exact version; empty = only check")
    parser.add_argument("--allow-dirty", action="store_true", help="allow uncommitted changes")
    parser.add_argument("--skip-tests", action="store_true", help="do not run check_all")
    parser.add_argument("--quick", action="store_true", help="check_all --quick: not on 3.8/newest or a clone")
    parser.add_argument("--allow-warnings", action="store_true", help="let Pyrefly pass with only warnings")
    parser.add_argument("--verify-zip", type=Path, help="compare a ZIP with a clean checkout of its release commit")
    arguments = parser.parse_args(argv)

    settings_text, settings_crlf = read_text(SETTINGS_PATH)
    changelog, _ = read_text(CHANGELOG_PATH)
    current = current_version(settings_text)
    new = next_version(current, arguments.version) if arguments.version else None
    uncommitted = [line for line in git("status", "--porcelain").splitlines() if line.strip()]

    if arguments.verify_zip:
        if uncommitted or new:
            raise RuntimeError("Check out the release commit with a clean working tree and omit the version.")
        verify_zip(arguments.verify_zip, current, tracked_launcher_files())
        _ui.success(f"ZIP matches {git('rev-parse', 'HEAD').strip()} (launcher {current}).")
        return 0
    _ui.heading("Launcher release")
    _ui.fields(
        [
            ("Current version", current),
            ("New version", new or "(only checking)"),
            ("Uncommitted files", len(uncommitted)),
        ]
    )
    notes = unreleased_notes(changelog)
    _ui.fields([("Changelog notes", f"{len(notes.splitlines())} lines")])
    if new:
        check_version_is_new(current, new, changelog)
    if uncommitted and not arguments.allow_dirty:
        _ui.error("Commit your changes first, or use --allow-dirty. The zip should match a commit.")
        return 1
    # A full versioned release checks the final ZIP once, after writing the new metadata.
    test_candidate = bool(new and not arguments.quick and not arguments.skip_tests)
    if test_candidate:
        test_clean_windows.vboxmanage()
    report = check_report.new_report() if test_candidate else None
    if not arguments.skip_tests:
        _ui.step("Running check_all ...")
        if not checks_pass(arguments.quick, allow_warnings=arguments.allow_warnings, report=report):
            _ui.error("A check failed, so nothing was changed.")
            return 1
    if not new:
        if arguments.quick or arguments.skip_tests:
            _ui.warn("Partial checks only. Release readiness has not been established.")
        else:
            _ui.success("A release is possible. Run this again with patch, minor, major or a version.")
        return 0

    # The zip is built from the edited files, so they are written first and put back if anything
    # fails: a retry then makes the same release instead of skipping a version.
    changelogs = [CHANGELOG_PATH]
    # The toolkit's own changelog has the same versions, but only those that changed the toolkit.
    toolkit_changelog = CHANGELOG_PATH.parent / "toolkit" / "CHANGELOG.md"
    if toolkit_changelog.is_file() and has_unreleased_notes(read_text(toolkit_changelog)[0]):
        changelogs.append(toolkit_changelog)
    originals = {path: path.read_bytes() for path in (SETTINGS_PATH, CLI_PATH, *changelogs)}
    baseline_before = BASELINE_PATH.read_bytes() if BASELINE_PATH.is_file() else None
    started = time.monotonic()
    try:
        write_text(SETTINGS_PATH, with_version(settings_text, new), settings_crlf)
        cli_text, cli_crlf = read_text(CLI_PATH)
        write_text(CLI_PATH, with_cli_version(cli_text, new), cli_crlf)
        today = datetime.date.today().isoformat()
        for path in changelogs:
            text, crlf = read_text(path)
            write_text(path, with_released_changelog(text, new, today), crlf)
        BASELINE_PATH.write_bytes(protected_baseline(new).encode("utf-8"))  # bytes: LF on every Python
        _ui.step("Building the zip ...")
        target = build_zip(
            new,
            tracked_launcher_files(),
            clean_windows=test_candidate,
            report=report,
        )
    except BaseException as error:
        for path, data in originals.items():
            path.write_bytes(data)
        if baseline_before is None:
            BASELINE_PATH.unlink(missing_ok=True)
        else:
            BASELINE_PATH.write_bytes(baseline_before)
        _ui.error(
            f"The release failed; {SETTINGS_PATH.name}, {CLI_PATH.name}, {CHANGELOG_PATH.name}"
            " and the protected lists are unchanged."
        )
        if report and (report / "results.json").is_file():
            check_report.finish_candidate(report, "FAILED", time.monotonic() - started, str(error))
        raise
    if report:
        check_report.finish_candidate(report, "passed", time.monotonic() - started, str(target))
    _ui.fields([("Zip", target), ("Size", f"{target.stat().st_size / 1_048_576:.1f} MB")])
    _ui.blank_line()
    if test_candidate:
        _ui.success(f"Launcher {new} is ready. Review the changes, then commit them.")
        _ui.info("After the release commit is merged and its checks passed, run in Git Bash in the project folder:")
        print("\n".join(publish_commands(new)))
    else:
        _ui.warn(f"Built {new} with partial checks. This ZIP has not passed release validation.")
    return 0


if __name__ == "__main__":
    raise SystemExit(_ui.run(main))
