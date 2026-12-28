"""Keep one GitHub issue with the newer package versions; runs only in the workflow updates.yml.

The report comes from "list-packages --updates-report" and is empty when there is nothing
to do. Its first line is a hidden marker that finds the issue again and names the main packages
and versions:

- an open issue is updated, or closed when the report is empty;
- otherwise a new one is opened, unless the last closed one has the same marker: then somebody
  closed it on purpose, and it stays closed until another version is out.

Runs without the launcher's environment (plain python3 and the GitHub CLI "gh").
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any, Callable, Dict, List

MARKER = "<!-- pyapp-package-updates"
TITLE = "Newer package versions"
SOLVED = "There is nothing left to do."


def update_issue(report: str, gh: Callable[[List[str], str], str]) -> str:
    """Bring the issue in line with the report.

    Parameters
    ----------
    report
        The issue text, starting with the marker line; empty when there is nothing to do.
    gh
        Runs the GitHub CLI with (arguments, text for its input) and returns its output.

    Returns
    -------
    str
        What was done, for the log.
    """
    report = _plain(report)
    if report and not report.startswith(MARKER):
        raise ValueError("The report does not start with its marker.")
    # Not "--app github-actions": gh then finds no issues at all, so every run would open another one.
    author = ["--author", "github-actions[bot]"]
    listed = gh(["issue", "list", *author, "--state", "all", "--limit", "500", "--json", "number,state,body"], "")
    issues: List[Dict[str, Any]] = [issue for issue in json.loads(listed) if _plain(issue["body"]).startswith(MARKER)]
    issues.sort(key=lambda issue: issue["number"], reverse=True)
    opened = next((issue for issue in issues if issue["state"] == "OPEN"), None)
    if opened:
        number = str(opened["number"])
        if not report:
            gh(["issue", "close", number, "--comment", SOLVED], "")
            return f"Closed issue #{number}: nothing left to do."
        if _plain(opened["body"]) == report:
            return f"Issue #{number} is up to date."
        gh(["issue", "edit", number, "--body-file", "-"], report)
        return f"Updated issue #{number}."
    if not report:
        return "Nothing to do."
    if issues and _marker(issues[0]["body"]) == _marker(report):
        return f"Issue #{issues[0]['number']} with the same versions was closed, so no new one is opened."
    return "Opened " + gh(["issue", "create", "--title", TITLE, "--body-file", "-"], report).strip()


def main() -> None:
    """Read the report named on the command line and update the issue of this repository."""
    report = Path(sys.argv[1]).read_text(encoding="utf-8")
    print(update_issue(report, _run_gh))


# --- Private helpers ---


def _plain(text: str) -> str:
    """GitHub may return other line endings than it was sent."""
    return text.replace("\r\n", "\n").strip()


def _marker(text: str) -> str:
    return _plain(text).split("\n", 1)[0]


def _run_gh(arguments: List[str], text: str) -> str:
    command = ["gh", *arguments, "--repo", os.environ["GITHUB_REPOSITORY"]]
    # stderr goes to the log, so a failure shows GitHub's own message.
    return subprocess.run(  # noqa: S603
        command, input=text, stdout=subprocess.PIPE, encoding="utf-8", check=True
    ).stdout


if __name__ == "__main__":
    main()
