"""Open a new GitHub issue (problem report or feature request), filled in a little."""

import platform
from importlib.metadata import PackageNotFoundError, version

from PySide6.QtCore import QUrl, QUrlQuery
from PySide6.QtGui import QDesktopServices
from src import config


def issue_url(camera_type: str | None) -> QUrl:
    """New-issue page with a template and the versions; nothing is sent by itself.

    The user sees the text on GitHub and can edit it before submitting.
    """
    try:
        app_version = version("camaconda")
    except PackageNotFoundError:  # run from the folder without installing
        app_version = "not installed"
    body = (
        "**What happened, or what would you like?**\n\n\n"
        "**Steps to reproduce (for a problem)**\n\n1. \n\n"
        "---\n"
        f"Camaconda {app_version}, Python {platform.python_version()}, "
        f"{platform.platform()}, camera: {camera_type or 'none'}\n"
    )
    query = QUrlQuery()
    query.addQueryItem("body", body)
    url = QUrl(config.ISSUES_URL)
    url.setQuery(query)
    return url


def open_issue_page(camera_type: str | None) -> bool:
    """Open the new-issue page in the browser; False if no browser could open it."""
    return QDesktopServices.openUrl(issue_url(camera_type))
