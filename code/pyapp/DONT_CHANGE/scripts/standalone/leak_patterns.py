"""What counts as a secret or personal data in text, and text with them removed.

Shared by pyapp_tools/src/check_git_leaks.py (before something is published with Git) and the
app's issue reports (pyapp_api.report_issue), so both recognize the same things.

Standalone: copy this file anywhere. Standard library only.
"""

from __future__ import annotations

import os
import re
from typing import Iterable, List, Tuple

SECRET_PATTERNS = (
    ("Private key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("AWS access key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("GitHub token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{36,}\b|\bgithub_pat_[A-Za-z0-9_]{22,}")),
    ("GitLab token", re.compile(r"\bglpat-[A-Za-z0-9_-]{20,}")),
    ("Slack token", re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}")),
    ("Slack webhook", re.compile(r"hooks\.slack\.com/services/[A-Za-z0-9/]{20,}")),
    ("Stripe key", re.compile(r"\b[sr]k_live_[A-Za-z0-9]{16,}")),
    ("Google API key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b")),
    ("Anthropic key", re.compile(r"\bsk-ant-[A-Za-z0-9_-]{20,}")),
    ("OpenAI key", re.compile(r"\bsk-(?:proj-)?[A-Za-z0-9_-]{32,}")),
    ("PyPI token", re.compile(r"\bpypi-AgEIcHlwaS5vcmc[A-Za-z0-9_-]{30,}")),
    ("Password in URL", re.compile(r"\b[a-z][a-z0-9+.-]*://[^/\s:@'\"]+:([^/\s:@'\"]{3,})@")),
    (
        "Hard-coded credential",
        re.compile(
            r"(?i)\b(?:password|passwd|pwd|secret|api[_-]?key|access[_-]?token|auth[_-]?token)\b"
            r"\s*[:=]\s*[\"']([^\"'\s]{8,})[\"']"
        ),
    ),
)
# The whole value must look like a placeholder: "SuperSecret123" is a real password.
PLACEHOLDER = re.compile(
    r"(?i)^(?:[{<$%].*|your[-\w]*|.*example.*|changeme|placeholder|(?:my)?(?:password|secret)|x{4,}|\*{3,}|\.\.\..*)$"
)
# The user name ends at punctuation that usually follows a path in text, e.g. "(see C:\Users\bob)".
HOME_FOLDER = re.compile(r"(?i)\b[A-Z]:[\\/]+Users[\\/]+([^\\/\s\"'<>|:*?`(),;]+)|(?<![\w.])/home/([a-z_][\w.-]*)")
# A whole folder name, which may contain spaces: "C:\Users\First Last\x".
_HOME_IN_PATH = re.compile(r"(?i)\b[A-Z]:[\\/]+Users[\\/]+[^\\/:*?\"'<>|\r\n]+(?=[\\/])")
PLACEHOLDER_USERS = {
    "public",
    "default",
    "all users",
    "name",
    "user",
    "username",
    "you",
    "yourname",
    "me",
    "runner",
    "x",
}
# Not after ":" or "/" (the password of a URL), and not ending like a file name.
EMAIL = re.compile(
    r"(?<![:/\w.+-])[\w.+-]+@[\w-]+(?:\.[\w-]+)*\.(?!(?:json|py|txt|toml|lock|md|js|css|png|whl)\b)[A-Za-z]{2,}\b"
)
HARMLESS_EMAIL = re.compile(
    r"(?i)@(?:[\w-]+\.)*(?:example\.\w+|noreply\.\w+|users\.noreply\.github\.com)$|^git@|^WIP@|noreply@"
)


def mask(value: str) -> str:
    """Enough of a secret to recognize it, not enough to use it."""
    return value[:4] + "****" if len(value) > 8 else "****"


def redacted_source(line: str) -> str:
    """Keep the source readable without printing any recognized secret, including overlapping matches."""
    spans = sorted(
        match.span(match.lastindex or 0) for _, pattern in SECRET_PATTERNS for match in pattern.finditer(line)
    )
    merged: List[Tuple[int, int]] = []
    for start, end in spans:
        if merged and start < merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    # Replace from right to left so the original character positions stay valid.
    for start, end in reversed(merged):
        line = line[:start] + mask(line[start:end]) + line[end:]
    return line


def clean_text(text: str, private: Iterable[str] = ()) -> str:
    """The text with secrets masked and personal data replaced, to share it with someone else.

    Home folders become %USERPROFILE% (C:\\Users\\bob\\x -> %USERPROFILE%\\x), e-mail addresses
    <email>, this PC's and user's names <computer> and <user>, and every value of ``private``
    (e.g. settings the user typed in) <hidden>.
    """
    text = "\n".join(redacted_source(line) for line in text.split("\n"))
    text = _HOME_IN_PATH.sub("%USERPROFILE%", _without_own_home(text))
    text = HOME_FOLDER.sub(lambda match: "%USERPROFILE%" if match.group(1) else "~", text)
    text = EMAIL.sub(lambda match: match.group(0) if HARMLESS_EMAIL.search(match.group(0)) else "<email>", text)
    names = [(os.environ.get("COMPUTERNAME", ""), "<computer>"), (os.environ.get("USERNAME", ""), "<user>")]
    names += [(value, "<hidden>") for value in private]
    for value, replacement in sorted(names, key=lambda item: -len(item[0])):  # longest first
        if len(value) >= 3:  # "a" or "pc" would also match inside ordinary words
            text = re.sub(re.escape(value), replacement, text, flags=re.IGNORECASE)
    return text


# --- Private helpers ---


def _without_own_home(text: str) -> str:
    """Replace this user's home folder, wherever it is and also at the end of a path.

    Slashes in either direction and the doubled backslashes of a repr() match too.
    """
    windows = os.name == "nt"
    home = os.environ.get("USERPROFILE" if windows else "HOME", "")
    parts = [part for part in re.split(r"[\\/]+" if windows else "/+", home) if part]
    if len(parts) < 2:  # no home folder, or a whole drive
        return text
    if windows:
        pattern, replacement = r"[\\/]+".join(map(re.escape, parts)), "%USERPROFILE%"
    else:
        pattern, replacement = "/" + "/".join(map(re.escape, parts)), "~"
    return re.sub(pattern + r"(?!\w)", replacement, text, flags=re.IGNORECASE if windows else 0)
