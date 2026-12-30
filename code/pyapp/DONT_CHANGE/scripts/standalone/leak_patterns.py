"""What counts as a secret or personal data in text, and text with them removed.

Shared by pyapp_tools/src/check_git_leaks.py (before something is published with Git) and the
app's issue reports (pyapp_api.report_issue), so both recognize the same things.

Standalone: copy this file anywhere. Standard library only.
"""

from __future__ import annotations

import ipaddress
import os
import re
from typing import Iterable, List, Match, Set, Tuple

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
# Only for shared text, not for the leak check, where source code such as password=get_password() would match.
_CREDENTIAL_NAME = (
    r"(?:pass(?:word|wd|phrase|wort)|[_-]pass|kennwort|pwd|secret|api[_-]?key|access[_-]?key|[_-]token|authorization)"
)
_CREDENTIAL = re.compile(
    r"(?i)((?<![\w-])(?:--[\w-]*" + _CREDENTIAL_NAME + r"\s+|[\w-]*" + _CREDENTIAL_NAME + r"[\"']?\s*(?:={1,2}|:)\s*)"
    r"(?:(?:bearer|basic)\s+)?)"
    r"([bfru]{0,2}\"[^\"\r\n]*\"|[bfru]{0,2}'[^'\r\n]*'|[^\s\"',;)\]}&]+)"
)
# "token" is also an ordinary word ("unexpected token: foo"), so its value must look like a secret: long, with a digit.
_TOKEN = re.compile(
    r"(?i)((?<![\w-])(?:--[\w-]*token\s+|[\w-]*token[\"']?\s*(?:={1,2}|:)\s*)(?:bearer\s+)?[bfru]{0,2}[\"']?)"
    r"((?=[^\s\"',;)\]}&]*\d)[^\s\"',;)\]}&]{16,})"
)
# In an address, any value of a token parameter is one: https://example.org/?token=abc123&a=1
_TOKEN_IN_URL = re.compile(r"(?i)([?&#][\w.-]*token=)([^\s\"'&#]+)")
# All cookies of a "Cookie:" or "Set-Cookie:" header, also in a printed dict of headers.
_COOKIE = re.compile(
    r"(?i)((?<![\w-])(?:set-)?cookie[\"']?\s*:\s*)(?=[bfru]{0,2}[\"']?[^\s=;\"']+=)"
    r"([bfru]{0,2}\"[^\"\r\n]*\"|[bfru]{0,2}'[^'\r\n]*'|[^\r\n]+)"
)
# Recognized by their form: a JSON Web Token (its first part is always {"...) and a Hugging Face token.
_BARE_TOKEN = re.compile(r"(?<![A-Za-z0-9])(?:eyJ[\w-]{8,}(?:\.[\w-]*){2,4}|hf_[A-Za-z0-9]{20,})")
# Values that say nothing: password=None, password: str, connect(password=password).
_HARMLESS_VALUE = re.compile(r"(?i)none|null|true|false|str|bytes|\*+|[bfru]{0,2}(?:\"\"|'')|" + _CREDENTIAL_NAME)
# Not a package version: numpy==1.2.3.4, v1.2.3.4, "version 1.2.3.4".
_IPV4 = re.compile(r"(?i)(?<![\w.=<>~-])(?<!version )\d{1,3}(?:\.\d{1,3}){3}(?![\w-]|\.\w)")
_IPV6 = re.compile(r"(?i)(?<![\w:.])(?=[0-9a-f:]*[0-9a-f]{3})[0-9a-f]{0,4}(?::[0-9a-f]{0,4}){2,7}(?:%\w+)?(?![\w:])")
# What hide_in_reports was told in this process.
HIDDEN: Set[str] = set()


def hide_in_reports(*texts: str) -> None:
    """Replace these texts by <hidden> in everything clean_text returns from now on."""
    HIDDEN.update(text.strip() for text in texts if text.strip())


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
    <email>, IP addresses <ip>, this PC's and user's names <computer> and <user>, and every value of
    ``private`` (e.g. settings the user typed in) and of hide_in_reports <hidden>.
    """
    text = _without_personal_data(text)
    names = [(os.environ.get("COMPUTERNAME", ""), "<computer>"), (os.environ.get("USERNAME", ""), "<user>")]
    names = [(name, replacement) for name, replacement in names if len(name) >= 3]  # "pc" is also in ordinary words
    return _replace(text, [*names, *_hidden_forms([*private, *HIDDEN])])


def without_hidden(text: str) -> str:
    """The text without what hide_in_reports was told, otherwise unchanged: for what the user wrote."""
    return _replace(text, _hidden_forms(HIDDEN))


# --- Private helpers ---


def _without_personal_data(text: str) -> str:
    """Secrets, home folders, e-mail and IP addresses replaced: what is recognized by its form."""
    text = "\n".join(redacted_source(line) for line in text.split("\n"))
    text = _BARE_TOKEN.sub(lambda match: mask(match[0]), text)
    for pattern in (_COOKIE, _TOKEN_IN_URL, _TOKEN, _CREDENTIAL):
        text = pattern.sub(
            lambda match: match[0] if _HARMLESS_VALUE.fullmatch(match[2]) else match[1] + "****",
            text,
        )
    text = _HOME_IN_PATH.sub("%USERPROFILE%", _without_own_home(text))
    text = HOME_FOLDER.sub(lambda match: "%USERPROFILE%" if match.group(1) else "~", text)
    text = EMAIL.sub(lambda match: match.group(0) if HARMLESS_EMAIL.search(match.group(0)) else "<email>", text)
    return _IPV6.sub(_ip_replacement, _IPV4.sub(_ip_replacement, text))


def _ip_replacement(match: Match[str]) -> str:
    """<ip>, or the text itself if it is no address or one that every PC has, such as 127.0.0.1."""
    try:
        address = ipaddress.ip_address(match[0].partition("%")[0])
    except ValueError:
        return match[0]
    return match[0] if address.is_loopback or address.is_unspecified else "<ip>"


def _hidden_forms(values: Iterable[str]) -> List[Tuple[str, str]]:
    """(value, "<hidden>") for each value, also as it looks after the home folder in it was replaced."""
    forms = set()
    for value in filter(None, values):
        cleaned = _without_personal_data(value)
        # A value that is only an address or a home folder is replaced already.
        forms.update((value,) if re.fullmatch(r"<\w+>|%USERPROFILE%|~", cleaned) else (value, cleaned))
    return [(form, "<hidden>") for form in forms]


def _replace(text: str, replacements: Iterable[Tuple[str, str]]) -> str:
    """Replace each value, longest first, in any case and also with the doubled backslashes of a repr()."""
    for value, replacement in sorted(replacements, key=lambda item: (-len(item[0]), item[0])):
        pattern = r"[\\/]+".join(map(re.escape, re.split(r"[\\/]+", value)))
        if len(value) < 3:  # a short name such as "Li" only as a whole word
            pattern = rf"(?<!\w){pattern}(?!\w)"
        text = re.sub(pattern, lambda _match, new=replacement: new, text, flags=re.IGNORECASE)
    return text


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
