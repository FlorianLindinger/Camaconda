"""Exceptions for problems the user can fix; they are shown as a short message without a traceback.

Standard library only, so scripts/entrypoint.py can import them before anything else loads.
"""


class SettingsError(Exception):
    """A developer_settings.py value cannot be used."""


class SetupError(RuntimeError):
    """The environment cannot be prepared; the message says what to do."""


class LaunchCancelled(Exception):
    """The user chose to cancel this launch."""


class NeedsVisibleConsole(Exception):
    """A hidden start needs slower work that must be visible; run.bat starts again in a window."""


def git_missing(purpose: str, then: str) -> str:
    """The message for a missing Git: what it is needed for, how to install it and what to do `then`."""
    return (
        f"Git is missing. It is needed for {purpose}.\n"
        "Install it:  winget install Git.Git\n"
        f"or from:     https://git-scm.com/download/win\n{then}"
    )
