"""Hide the two untracked environment pins in this checkout, or restore them with --off."""

from __future__ import annotations

import argparse
import re
from pathlib import Path

import _git
import _ui
from _paths import PROJECT_ROOT

IGNORE_PATH = Path("code/pyapp/generated/.gitignore")
PINS = (".python-version", "uv.lock")
RULE_LINES = (
    b"# PyApp Tools: hide generated pins",
    b"/.python-version",
    b"/uv.lock",
    b"# End PyApp Tools: hide generated pins",
)
MANAGED = re.compile(rb"(?:\A|\r?\n)" + rb"\r?\n".join(map(re.escape, RULE_LINES)) + rb"(?:\r?\n|\Z)")


def set_hidden(root: Path, hide: bool) -> None:
    """Update the local ignored file without changing pins or other ignore rules."""
    ignore = root / IGNORE_PATH
    if ignore.resolve() != root.resolve() / IGNORE_PATH:
        raise RuntimeError(f"{IGNORE_PATH.as_posix()} must be a local file inside this checkout.")
    ignore_name = IGNORE_PATH.as_posix()
    pin_paths = [(IGNORE_PATH.parent / name).as_posix() for name in PINS]
    tracked = _git.output(root, "ls-files", "-z", "--", ignore_name, *pin_paths).decode("utf-8").split("\0")
    if ignore_name in tracked or not _git.output(root, "check-ignore", "--", ignore_name, ok_codes=(0, 1)):
        raise RuntimeError(f"{ignore_name} must be ignored so the rule stays local to this checkout.")
    tracked_pins = [name for name in pin_paths if name in tracked]
    if hide and tracked_pins:
        raise RuntimeError(f"Git already tracks {', '.join(tracked_pins)}. Ignore rules apply to untracked files.")

    original = ignore.read_bytes() if ignore.is_file() else b""
    updated = MANAGED.sub(b"", original)
    if hide:
        newline = b"\n" if b"\n" in original and b"\r\n" not in original else b"\r\n"
        separator = newline if updated else b""
        updated += separator + newline.join(RULE_LINES) + newline
    if updated == original:
        return
    if updated:
        ignore.parent.mkdir(parents=True, exist_ok=True)
        ignore.write_bytes(updated)
    else:
        ignore.unlink()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--off", action="store_true", help="remove the checkout's PyApp Tools rules")
    args = parser.parse_args()
    set_hidden(PROJECT_ROOT, hide=not args.off)
    if args.off:
        _ui.success("Removed the local PyApp Tools ignore rules for .python-version and uv.lock.")
    else:
        _ui.success("Hidden .python-version and uv.lock from Git in this checkout.")
    return 0


if __name__ == "__main__":
    raise SystemExit(_ui.run(main))
