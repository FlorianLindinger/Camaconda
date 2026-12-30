"""Open a new problem report or feature request in the browser: report_issue.py app|template bug|feature.

Run by B\\report.bat: from the jump list's "Report a problem" / "Request a feature" ("app") and from the
.cmd files in code/pyapp/bugs_and_feature_requests ("app" or "template"). Builds the address on every click, so the
versions in the bug form are current; "template" reports go to PyApp-Template itself.
"""

from __future__ import annotations

import os
import sys

from pyapp.DONT_CHANGE.pyapp_settings import DEV_SETTINGS_PATH
from pyapp.DONT_CHANGE.scripts.diagnostics import note_ignored
from pyapp.DONT_CHANGE.scripts.errors import SettingsError
from pyapp.DONT_CHANGE.scripts.github import issues

fail_message = "Could not open the issue form: {e}"


def main() -> None:
    """Open the app's or PyApp-Template's issue form, with the versions in a bug report."""
    target = sys.argv[1] if len(sys.argv) > 1 else "app"
    kind = sys.argv[2] if len(sys.argv) > 2 else "bug"
    if target not in ("app", "template") or kind not in ("bug", "feature"):
        raise SystemExit("Usage: report_issue.py app|template bug|feature")
    open_report(target, kind)


def open_report(target: str, kind: str) -> None:
    """Open the configured app or template issue form in the browser."""
    url = report_url(target, kind)
    if not url:
        raise SettingsError(
            "Reports are switched off (problem_reports / feature_requests), or this folder has no GitHub "
            f'remote: set github_repository in "{DEV_SETTINGS_PATH}".'
        )
    # An https address: Windows hands it to the default browser.
    os.startfile(url)  # noqa: S606


def report_url(target: str, kind: str) -> str:
    """The new-issue address; "" when the app has nowhere to report.

    Parameters
    ----------
    target
        "app" (github_repository) or "template" (PyApp-Template).
    kind
        "bug" or "feature"; both get the versions filled in.
    """
    from pyapp.DONT_CHANGE.scripts.settings.config import settings

    try:
        s = settings()
    except Exception:
        if target == "app":
            raise
        s = None  # a template report still opens, without the app's versions
    fields = {}
    if s is not None:
        try:
            system = issues.system_lines(s, python_version=issues.app_python_version())
            fields[issues.VERSION_FIELD] = issues.version_line(system)
        except Exception:
            note_ignored("versions for the issue form")  # the plain form still opens
    if target == "template":
        return issues.template_issue_url(kind, fields=fields)
    return issues.new_issue_url(s, kind, fields=fields) if s is not None else ""
