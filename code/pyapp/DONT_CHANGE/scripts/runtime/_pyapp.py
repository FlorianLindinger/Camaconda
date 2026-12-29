"""Exit codes and traceback reports shared by the wrapper, watchdog and completion handler.

Imported inside the application's interpreter too, so: standard library only and
Python 3.8 compatible (no match statements, no X | Y types at runtime, ...). There it is a
top-level module, so its name must not collide with the app's modules or packages
(a plain "protocol" would shadow the app's own protocol.py).
"""

from __future__ import annotations

import json
import linecache
import os
import sys
import time
import traceback
from itertools import islice
from pathlib import Path
from types import TracebackType
from typing import Any, Dict, List, Optional, Set, Tuple

if __package__:
    from . import _pyapp_exit
else:
    # script_wrapper.py imports this module from its own script directory.
    import _pyapp_exit

EXIT_MODE_FOR_WRAPPER_EXIT = _pyapp_exit.EXIT_MODE_FOR_WRAPPER_EXIT
ExitMode = _pyapp_exit.ExitMode
WrapperExit = _pyapp_exit.WrapperExit
exit_code_is_success = _pyapp_exit.exit_code_is_success


def _launcher_files() -> Set[str]:
    """Filenames whose frames are launcher plumbing, not the application."""
    names = {"<frozen runpy>"}
    try:
        import runpy

        names.add(os.path.normcase(os.path.realpath(runpy.__file__)))
    except (ImportError, AttributeError, TypeError):
        pass  # no runpy file (e.g. a frozen build): its frames are filtered by name only
    here = str(Path(os.path.realpath(__file__)).parent)
    for name in ("script_wrapper.py", "_pyapp.py"):
        names.add(os.path.normcase(str(Path(here) / name)))
    return names


def strip_launcher_frames(tb: Optional[TracebackType]) -> Optional[TracebackType]:
    """Drop the leading wrapper/runpy frames so the report looks like `python main.py`."""
    skip = _launcher_files()
    while tb is not None:
        filename = tb.tb_frame.f_code.co_filename
        key = filename if filename.startswith("<") else os.path.normcase(os.path.realpath(filename))
        if key not in skip:
            break
        tb = tb.tb_next
    return tb


def _is_app_file(filename: str, app_root: Optional[str]) -> bool:
    if not app_root or not filename or filename.startswith("<"):
        return False
    path = os.path.normcase(os.path.normpath(str(Path(filename).absolute())))
    root = os.path.normcase(os.path.normpath(str(Path(app_root).absolute())))
    if not path.startswith(root + os.sep):
        return False
    relative = path[len(root) + 1 :]
    first = relative.split(os.sep, 1)[0]
    return first not in ("pyapp", ".venv") and not first.startswith(".venv")


def _frames(
    te: traceback.TracebackException, app_root: Optional[str], context_lines: Tuple[int, int]
) -> List[Dict[str, Any]]:
    frames = []
    for frame in te.stack:
        is_app = _is_app_file(frame.filename, app_root)
        context = []
        before, after = context_lines
        if is_app and frame.lineno:
            for number in range(max(1, frame.lineno - before), frame.lineno + after + 1):
                text = linecache.getline(frame.filename, number)
                if text:
                    context.append([number, text.rstrip("\r\n")])
        frames.append(
            {
                "filename": frame.filename,
                "lineno": frame.lineno,
                "name": frame.name,
                "line": (frame.line or "").strip(),
                "app": is_app,
                "context": context,
            }
        )
    return frames


def _chain(
    te: traceback.TracebackException, app_root: Optional[str], context_lines: Tuple[int, int]
) -> List[Dict[str, Any]]:
    """Exception chain oldest first, like CPython prints it.

    Each entry's "relation" is the sentence printed between the previous entry and it.
    """
    entries = []
    seen = set()

    def add(current: Optional[traceback.TracebackException]) -> None:
        if current is None or id(current) in seen:
            return
        seen.add(id(current))
        relation = ""
        if current.__cause__ is not None:
            add(current.__cause__)
            relation = "The above exception was the direct cause of the following exception:"
        elif current.__context__ is not None and not current.__suppress_context__:
            add(current.__context__)
            relation = "During handling of the above exception, another exception occurred:"
        entries.append(
            {
                "relation": relation,
                "frames": _frames(current, app_root, context_lines),
                "exception_only": [line.rstrip("\n") for line in current.format_exception_only()],
                "group": bool(getattr(current, "exceptions", None)),
            }
        )

    add(te)
    return entries


def process_outcome(code: int, report: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Build the small result.json record without copying traceback scopes or package lists."""
    result: Dict[str, Any] = {"wrapper_exit_code": code}
    if report:
        result["kind"] = report["kind"]
        result["system_exit_code"] = report["system_exit_code"]
        chain = report.get("chain")
        if chain:
            result["summary"] = (chain[-1].get("exception_only") or [""])[-1].strip()[:500]
    return result


def exception_kind(error: BaseException) -> str:
    """Wire discriminator independent of the application's exception class names."""
    for cls in (SystemExit, KeyboardInterrupt, ModuleNotFoundError):
        if isinstance(error, cls):
            return cls.__name__
    return "error"


def snapshot_value(value: object, depth: int = 0, budget: int = 4096) -> str:
    """Bound work before formatting. Never dispatch to an application's __repr__."""
    if budget < 8:
        return "..."
    kind = type(value)
    if value is None or kind is bool or kind is float or kind is complex:
        return repr(value)
    if kind is int and isinstance(value, int):
        return repr(value) if value.bit_length() <= 2048 else f"<integer, {value.bit_length()} bits>"
    if (kind is str or kind is bytes) and isinstance(value, (str, bytes)):
        preview = repr(value[:budget])
        return preview if len(value) <= budget and len(preview) <= budget else preview[:budget] + "..."
    if not (kind is list or kind is tuple or kind is dict or kind is set or kind is frozenset):
        label = kind.__name__ if type(kind) is type else "object"
        return f"<unrepresentable {label}: custom repr skipped>"
    if depth >= 4:
        return "..."
    if not isinstance(value, (list, tuple, dict, set, frozenset)):
        return "..."
    left, right = ("[", "]") if kind is list else ("(", ")") if kind is tuple else ("{", "}")
    if not value and (kind is set or kind is frozenset):
        return "set()" if kind is set else "frozenset()"
    parts: List[str] = []
    items = value.items() if isinstance(value, dict) else value
    for item in islice(items, 40):
        if kind is dict:
            key, child = item
            piece = snapshot_value(key, depth + 1, budget)
            piece += ": " + snapshot_value(child, depth + 1, budget - len(piece))
        else:
            piece = snapshot_value(item, depth + 1, budget)
        parts.append(piece)
        budget -= len(piece) + 2
        if budget < 8:
            break
    if len(parts) < len(value):
        parts.append("...")
    suffix = "," if kind is tuple and len(parts) == 1 else ""
    text = left + ", ".join(parts) + suffix + right
    return f"frozenset({text})" if kind is frozenset else text


def capture_variables(error: BaseException) -> List[Dict[str, Any]]:
    """Snapshot traceback-frame scopes while they are alive; retain no frame/object references."""
    deadline = time.monotonic() + 0.25
    snapshots: List[Dict[str, Any]] = []
    seen: Set[int] = set()

    remaining = 8_000_000  # Shared budget for rendered names and values across all frames.
    shared: Dict[int, str] = {}

    def values(scope: Dict[str, Any]) -> Dict[str, str]:
        nonlocal remaining
        result: Dict[str, str] = {}
        for name, value in list(islice(scope.items(), 20001)):
            if type(name) is not str:
                continue
            if len(result) >= 20000 or remaining <= 0 or time.monotonic() >= deadline:
                result["..."] = "<snapshot limit reached>"
                break
            try:
                rendered = snapshot_value(value)[:4096]
            except BaseException:
                rendered = "<unrepresentable>"
            remaining -= len(name) + len(rendered)
            if remaining < 0:
                result["..."] = "<snapshot limit reached>"
                break
            result[name] = rendered
        return result

    def visit(current: BaseException) -> None:
        if id(current) in seen:
            return
        seen.add(id(current))
        if current.__cause__ is not None:
            visit(current.__cause__)
        elif current.__context__ is not None and not current.__suppress_context__:
            visit(current.__context__)
        frames = []
        tb = strip_launcher_frames(current.__traceback__)
        trace: List[TracebackType] = []
        while tb is not None:
            trace.append(tb)
            tb = tb.tb_next
        # Spend the capture budget at the failing line first, then restore traceback order.
        for tb in reversed(trace):
            frame = tb.tb_frame
            local_values = values(frame.f_locals) if frame.f_locals is not frame.f_globals else {"...": "See globals"}
            scope_id = id(frame.f_globals)
            if scope_id in shared:
                globals_snapshot = {"...": "See globals in " + shared[scope_id]}
            else:
                shared[scope_id] = f"{frame.f_code.co_filename}:{tb.tb_lineno}"
                globals_snapshot = values(frame.f_globals)
            frames.append(
                {
                    "filename": frame.f_code.co_filename,
                    "lineno": tb.tb_lineno,
                    "name": frame.f_code.co_name,
                    "locals": local_values,
                    "globals": globals_snapshot,
                }
            )
        frames.reverse()
        if frames:
            snapshots.append({"exception_type": type(current).__name__, "frames": frames})
        children = getattr(current, "exceptions", ())
        if isinstance(children, (tuple, list)):
            for child in children:
                if isinstance(child, BaseException):
                    visit(child)

    visit(error)
    return snapshots


def variable_dump(report: Dict[str, Any]) -> str:
    """Readable export, separate from the ordinary traceback so values stay out of console output."""
    lines = [
        "Traceback variable snapshot (values are NOT redacted)",
        "Locals/globals of captured traceback frames, not every live thread or a restorable memory dump.",
        "Large representations are shortened (up to 40 container items and 4096 string characters).",
        "Custom representations are skipped. Capture stops at the size or time limit.",
        "",
        report.get("plain", ""),
    ]
    for exception in report.get("variables", []):
        lines += ["", "Exception: " + exception.get("exception_type", report.get("exception_type", "Exception"))]
        for frame in exception.get("frames", []):
            lines += ["", f"{frame.get('filename', '?')}:{frame.get('lineno', '?')} in {frame.get('name', '?')}"]
            for scope in ("locals", "globals"):
                lines.append(scope.upper())
                for name, value in sorted(frame.get(scope, {}).items()):
                    lines.append(f"  {name} = " + str(value).replace("\n", "\n    "))
    return "\n".join(lines) + "\n"


def installed_packages() -> List[List[str]]:
    """[name, version] of every package in the running environment, sorted by name.

    For the crash log: "works on my PC" problems are often a different package version. Read
    from the packages' metadata files, so it takes milliseconds and imports nothing.
    """
    from importlib import metadata

    found: Dict[str, List[str]] = {}
    for distribution in metadata.distributions():
        name = distribution.metadata["Name"] or ""
        key = name.lower().replace("_", "-").replace(".", "-")
        if name and key not in found:  # the first one on sys.path is the one imports get
            found[key] = [name, distribution.version or "?"]
    return [found[key] for key in sorted(found)]


def build_report(
    error: BaseException, script_path: str, app_root: Optional[str] = None, context_lines: Tuple[int, int] = (3, 3)
) -> Dict[str, Any]:
    """Serializable report of an exception as if main.py had been run directly.

    context_lines: (lines before, lines after) the failing line shown for the app's own files.
    Variables are readable, bounded representations without redaction, captured before frames disappear.
    """
    tb = strip_launcher_frames(error.__traceback__)
    te = traceback.TracebackException(type(error), error, tb, capture_locals=False)
    exit_code = None
    if isinstance(error, SystemExit):
        code = error.code
        exit_code = code if code is None or isinstance(code, (bool, int, float, str)) else repr(code)
    chain = _chain(te, app_root, context_lines)
    variables: List[Dict[str, Any]]
    try:
        variables = capture_variables(error)
    except BaseException:
        variables = []  # Variable inspection must never prevent the original traceback from being saved.
    packages: List[List[str]]
    try:
        packages = installed_packages()
    except Exception:
        packages = []  # a broken metadata file must not cost the traceback either
    return {
        "script_path": script_path,
        "python_version": sys.version.split()[0],
        "python_executable": sys.executable,
        "exception_type": type(error).__name__,
        "kind": exception_kind(error),
        "missing_module": getattr(error, "name", None) if isinstance(error, ModuleNotFoundError) else None,
        "system_exit_code": exit_code,
        "plain": "".join(te.format()),
        "chain": chain,
        "has_group": any(entry["group"] for entry in chain),
        "variables": variables,
        "packages": packages,
        "hidden": _hidden_texts(),
    }


def _hidden_texts() -> List[str]:
    """What the app passed to pyapp_api.hide_in_reports, for the launcher's process that shares the report."""
    patterns = sys.modules.get("pyapp.DONT_CHANGE.scripts.standalone.leak_patterns")  # loaded by that call
    return sorted(getattr(patterns, "HIDDEN", ()))


def save_report(
    error: BaseException,
    script_path: str,
    output_path: str,
    app_root: Optional[str] = None,
    context_lines: Tuple[int, int] = (3, 3),
) -> Dict[str, Any]:
    """Write the report atomically (temporary file + replace)."""
    report = build_report(error, script_path, app_root, context_lines)
    temporary = output_path + ".tmp"
    with Path(temporary).open("w", encoding="utf-8") as stream:
        try:
            json.dump(report, stream)
        except (TypeError, ValueError, RecursionError):
            if not report["variables"]:
                raise
            stream.seek(0)
            stream.truncate()
            report["variables"].clear()
            json.dump(report, stream)
    Path(temporary).replace(output_path)
    return report
