"""Write a self-contained directory of launcher check results and guest evidence."""

from __future__ import annotations

import contextlib
import hashlib
import json
import platform
import re
import shutil
import tempfile
from html import escape
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import quote

import _ui
from _paths import DONT_CHANGE_DIR, PROJECT_ROOT, check_temp_dir
from check_repository import git

PREFIX = "pyapp-checks-"
CONDITIONS = "conditions.json"  # what the results are valid for, see save_conditions


def new_report() -> Path:
    return Path(tempfile.mkdtemp(prefix=PREFIX, dir=check_temp_dir()))


def latest_report() -> Optional[Path]:
    """The newest report in the folders new_report uses that --failed can continue."""
    found = [
        path.parent
        for folder in (Path(tempfile.gettempdir()), DONT_CHANGE_DIR / "tmp")
        for path in folder.glob(f"{PREFIX}*/{CONDITIONS}")
        if (path.parent / "results.json").is_file()
    ]
    return max(found, key=lambda folder: (folder / "results.json").stat().st_mtime, default=None)


def code_state() -> str:
    """A checksum of the current commit and of every uncommitted change; "" if Git cannot tell."""
    commit = git("rev-parse", "HEAD").strip()
    if not commit:
        return ""
    digest = hashlib.sha256(commit.encode())
    digest.update(git("diff", "HEAD", "--binary").encode("utf-8", "surrogateescape"))
    for name in sorted(git("ls-files", "-z", "--others", "--exclude-standard").split("\0")):
        file = PROJECT_ROOT / name
        if name and file.is_file():
            digest.update(name.encode("utf-8", "surrogateescape") + b"\0")
            digest.update(hashlib.sha256(file.read_bytes()).digest())
    return digest.hexdigest()


def save_conditions(folder: Path, conditions: Dict[str, str]) -> None:
    """Record what the results of this report are valid for, e.g. {"code": code_state()}."""
    (folder / CONDITIONS).write_text(json.dumps(conditions), encoding="utf-8")


def read_report(folder: Path) -> Dict[str, Any]:
    """An earlier report as {"conditions": ..., "results": {label: (number, status, duration)}}."""
    try:
        _, rows = json.loads((folder / "results.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise RuntimeError(f"{folder} is not a report of check_all: {error}") from error
    conditions: Dict[str, str] = {}  # from an older version, or the code changed during that run
    with contextlib.suppress(OSError, ValueError):
        conditions = json.loads((folder / CONDITIONS).read_text(encoding="utf-8"))
    results = {label: (number, status, duration) for number, (label, status, duration) in enumerate(rows, 1)}
    return {"conditions": conditions, "results": results}


def copy_evidence(old: Path, number: int, new: Path, new_number: int, *, windows: bool = False) -> None:
    """Take the log of a check, and with ``windows`` the guests' files, over from an earlier report."""
    log = old / f"{number:02}.log"
    if log.is_file():
        shutil.copyfile(log, new / f"{new_number:02}.log")
    if windows and (old / "windows").is_dir():
        shutil.copytree(old / "windows", new / "windows")


def render(folder: Path, results: List[List[str]], revision: str) -> None:
    """Refresh after each check so a stopped run never looks complete."""
    (folder / "results.json").write_text(json.dumps([revision, results]), encoding="utf-8")
    statuses = [row[1] for row in results]
    verdict = "Failed" if "FAILED" in statuses else "Passed" if set(statuses) == {"passed"} else "Incomplete"
    rows = []
    versions = {f"Host Python {platform.python_version()}"}
    for number, (label, status, duration) in enumerate(results, 1):
        log = folder / f"{number:02}.log"
        link = ""
        if log.exists():
            lines = log.read_text(encoding="utf-8", errors="replace").splitlines()
            versions.update(
                line.strip()
                for line in lines
                if re.match(r"(?i)^(?:(?:ruff|pyrefly|uv|python|bootstrap python) \d+\.|Pythons\s+\d)", line.strip())
            )
            link = f'<a href="{log.name}">Log</a>'
            if status == "FAILED":
                link += "<pre>" + escape("\n".join(lines[-8:])) + "</pre>"
        result_class = {"FAILED": "failed", "passed": "passed"}.get(status, "pending")
        rows.append(
            f'<tr><td>{escape(label)}</td><td><strong class="{result_class}">{escape(status)}</strong></td>'
            f"<td>{escape(duration)}</td><td>{link}</td></tr>"
        )
    gallery = []
    guest = []
    for path in sorted((folder / "windows").rglob("*")):
        name = path.relative_to(folder).as_posix()
        url = quote(name)
        if path.suffix == ".png":
            gallery.append(f'<a href="{url}"><img src="{url}" alt="{escape(name)}">{escape(name)}</a>')
        elif path.suffix in (".log", ".txt", ".json"):
            gallery.append(f'<a href="{url}">{escape(name)}</a>')
            if path.name == "bootstrap.log":
                for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
                    if line.startswith(("PASS ", "FAIL ", "Jump list ", "Notification visible", "Taskbar ")):
                        guest.append(f"<li>{escape(line)}</li>")
                    elif line.startswith(("Bootstrap Python ", "uv ")):
                        versions.add(line.strip())
    report = f"""<!doctype html><meta charset="utf-8"><title>PyApp checks | {verdict}</title>
<style>body{{font:16px/1.5 system-ui;color:#172e47;max-width:1100px;margin:3rem auto;padding:1rem}}
table{{width:100%;border-collapse:collapse}}td,th{{text-align:left;padding:.6rem;border-bottom:1px solid #ccd7e4}}
.passed,.failed{{display:inline-block;padding:.15rem .5rem;border-radius:.25rem}}
.passed{{color:#125b31;background:#daf5e3}}.failed{{color:#941c23;background:#ffe0e2}}
a{{color:#075aac}}pre{{max-width:40vw;white-space:pre-wrap;overflow-wrap:anywhere}}
section{{display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:1rem}}img{{width:100%}}</style>
<h1>PyApp checks &middot; {verdict}</h1><p>{escape(revision)}</p><p>{escape(" & ".join(sorted(versions)))}</p>
<table><tr><th>Check</th><th>Result</th><th>Elapsed</th><th>Details</th></tr>{"".join(rows)}</table>
<h2>Windows evidence</h2><ul>{"".join(guest)}</ul><section>{"".join(gallery) or "No evidence yet."}</section>"""
    (folder / "index.html").write_text(report, encoding="utf-8")


def finish_candidate(folder: Path, status: str, duration: float, detail: str) -> None:
    """Include the versioned release's final ZIP test in the same report."""
    revision, results = json.loads((folder / "results.json").read_text(encoding="utf-8"))
    index = next(i for i, row in enumerate(results) if row[1] == "omitted by request")
    results[index] = ["Versioned ZIP and clean Windows", status, f"{duration:.1f} s"]
    (folder / f"{index + 1:02}.log").write_text(detail, encoding="utf-8")
    render(folder, results, revision)
    _ui.info(f"Report: {folder / 'index.html'}")
