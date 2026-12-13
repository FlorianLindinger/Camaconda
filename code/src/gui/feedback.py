"""Open feedback drafts through PyApp."""

import pyapp_api


def open_issue_page(camera_type: str | None, description: str | None = None) -> bool:
    """Open a feedback draft through PyApp.

    Parameters
    ----------
    camera_type
        Connected backend name, or None without a camera.
    description
        Camera description for the launcher report, if available.
    """
    return pyapp_api.launched() and pyapp_api.report_issue(
        kind="either",
        extra={
            "Camera": description or camera_type or "none",
            "Backend": camera_type or "none",
        },
        attach=None,
    )
