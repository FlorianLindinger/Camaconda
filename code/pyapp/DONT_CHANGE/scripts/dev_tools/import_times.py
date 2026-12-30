"""Dev tool import-times: which imports make the app start slowly.

Only the import statements that run at the start of the main script are run, in the app's Python with
``-X importtime``. The rest of the app does not start.
"""

from __future__ import annotations

import ast
import os
import re
import subprocess
import textwrap
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Dict, Iterable, Iterator, List, NamedTuple, Optional, Sequence, Set, Tuple, Union

from pyapp.DONT_CHANGE import pyapp_settings as paths
from pyapp.DONT_CHANGE.scripts import import_finder
from pyapp.DONT_CHANGE.scripts.app_api import app_data
from pyapp.DONT_CHANGE.scripts.console_tools import finish_tool, print_heading, print_info, print_warn
from pyapp.DONT_CHANGE.scripts.dev_tools.common import prepare
from pyapp.DONT_CHANGE.scripts.errors import SetupError
from pyapp.DONT_CHANGE.scripts.settings.config import main_script_path, settings

PYTHON_ITSELF = "Python's own modules"
LAUNCHER = "PyApp-Template"
LAUNCHER_MODULES = ("pyapp", "pyapp_api")
MAIN_SCRIPT = "the main script"
RUNS = 3  # the first one can still compile files or wait for the virus scanner
SHOWN = 15
_TIMEOUT_S = 180
_MARKER = "PYAPP-IMPORTS-START"
_FAILED = "PYAPP-IMPORT-FAILED "
_LINE = re.compile(r"import time:\s*(\d+) \|\s*\d+ \|( +)(\S+)")


class ImportTime(NamedTuple):
    """One package, or one module of the app, with the time of its own files."""

    name: str
    milliseconds: float
    imported_by: str


def cmd_import_times(_arguments: List[str]) -> None:
    """Show the slowest imports at the app's start, without starting the app."""
    s = settings()
    main_script = Path(main_script_path(s))
    if not main_script.is_file():
        raise SetupError(f"The main script does not exist: {main_script}")
    statements = start_imports(main_script.read_bytes())
    print_heading("Slowest imports")
    if not statements:
        print_info(f"{main_script.name} imports nothing at its start.")
        finish_tool("DONE")
        return
    python = prepare(s).exe
    print_info(f"Running only the imports of {main_script.name}, {RUNS} times ...")
    user_settings = _user_settings(s)
    outputs = [_run_imports(python, main_script, statements, user_settings) for _ in range(RUNS)]
    own = import_finder.local_module_names() - set(LAUNCHER_MODULES)
    results = [import_times(output, own, import_finder.standard_library_names()) for output in outputs]
    fastest = min(results, key=_total)
    total = _total(fastest)
    print()
    for line in table(fastest):
        print(line)
    print()
    print_info(f"All imports: {total:.0f} ms (the fastest of {RUNS} runs). The app itself was not started.")
    for failed in dict.fromkeys(_failed_imports(outputs[-1])):
        print_warn(f"Not measured completely: {failed}")
    print_info("To start faster, move a slow import into the function that needs it.")
    print_info("startup-profile measures the whole start, up to the first window.")
    finish_tool("DONE")


def start_imports(source: bytes) -> List[str]:
    """The import statements that run when the script starts, in their order.

    Those at the top level and in functions that the top level calls, e.g. main(). Imports in other
    functions run later, and those below ``if TYPE_CHECKING:`` never.
    """
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError) as error:
        raise SetupError(f"The main script has an error: {error}") from error
    text = source.decode("utf-8-sig", errors="replace")
    functions = {node.name: node for node in tree.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))}
    found: List[str] = []
    entered: Set[str] = set()

    def visit(nodes: Iterable[ast.AST]) -> None:
        for node in nodes:
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                future = isinstance(node, ast.ImportFrom) and node.module == "__future__"
                statement = ast.get_source_segment(text, node)
                if statement and not future:
                    found.append(textwrap.dedent(statement))
            elif isinstance(node, ast.If) and "TYPE_CHECKING" in ast.dump(node.test):
                visit(node.orelse)
            elif not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                visit(ast.iter_child_nodes(node))
                name = node.func.id if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) else ""
                if name in functions and name not in entered:
                    entered.add(name)
                    visit(functions[name].body)

    visit(tree.body)
    return found


def import_times(output: str, own: Set[str], standard: Set[str]) -> List[ImportTime]:
    """Add up the times of ``-X importtime`` per package, slowest first.

    Parameters
    ----------
    output
        What Python wrote to stderr.
    own
        The app's own top-level modules: listed one by one instead of added up.
    standard
        Python's own top-level modules: added up in one row.
    """

    def group(module: str) -> str:
        top = module.partition(".")[0]
        if top in own:
            return module
        if top in LAUNCHER_MODULES:
            return LAUNCHER
        return PYTHON_ITSELF if top in standard else top

    times: Dict[str, float] = {}
    importers: Dict[str, str] = {}
    parents: List[str] = []  # the modules around the current one
    # Python writes a module after everything it imports: read backwards, the importer comes first.
    for microseconds, depth, module in reversed(list(_entries(output))):
        name = group(module)
        del parents[depth:]
        # The app's own code is where a change helps, not the package in between.
        outside = [parent for parent in parents if parent.partition(".")[0] in own and parent != name]
        times[name] = times.get(name, 0) + microseconds / 1000
        importers[name] = outside[-1] if outside else MAIN_SCRIPT  # the last one read ran first
        parents.append(module)
    rows = [ImportTime(name, time, importers[name]) for name, time in times.items()]
    return sorted(rows, key=lambda row: -row.milliseconds)


def table(rows: Sequence[ImportTime]) -> List[str]:
    """The slowest rows as aligned lines, the others added up in the last one."""
    shown = [row for row in rows[:SHOWN] if row.milliseconds >= 1] or list(rows[:1])
    others = rows[len(shown) :]
    width = max((len(row.name) for row in shown), default=0)
    lines = [
        f"  {row.milliseconds:7.0f} ms  {row.name:<{width}}"
        + ("" if row.name in (PYTHON_ITSELF, LAUNCHER) else f"  first imported by {row.imported_by}")
        for row in shown
    ]
    if others:
        lines.append(f"  {_total(others):7.0f} ms  {len(others)} other{'s' if len(others) > 1 else ''}")
    return [line.rstrip() for line in lines]


# --- Private helpers ---


def _user_settings(s: Union[ModuleType, SimpleNamespace]) -> Optional[Path]:
    """The file that the app gets with "import settings": the active one, or the shipped defaults."""
    portable = app_data.settings_file(getattr(s, "user_settings_path", ""), None)
    if not portable:
        return None
    active = Path(app_data.settings_file(s.user_settings_path, app_data.installed_data(s)))
    file = active if active.is_file() else app_data.settings_defaults(Path(portable))
    return file if file.is_file() else None


def _run_imports(
    python: str, main_script: Path, statements: Sequence[str], user_settings: Optional[Path] = None
) -> str:
    """Run the statements one by one in the app's Python; what it wrote to stderr."""
    name = Path(user_settings).stem if user_settings else ""
    load_settings = (
        f"settings = type(sys)({name!r})\nsettings.__file__ = {str(user_settings)!r}\n"
        "exec(compile(open(settings.__file__, 'rb').read(), settings.__file__, 'exec'), settings.__dict__)\n"
        f"sys.modules[{name!r}] = settings\n"
        if user_settings
        else ""
    )
    program = (
        f"import sys\nsys.path[0] = {str(main_script.parent)!r}\n{load_settings}"
        f"sys.stderr.write('\\n{_MARKER}\\n'); sys.stderr.flush()\n"
        f"for statement in {list(statements)!r}:\n"
        "    try:\n        exec(statement, {'__name__': 'pyapp_import_times'})\n"
        "    except BaseException as error:\n"
        f"        sys.stderr.write('\\n{_FAILED}' + statement.splitlines()[0] + ': ' + repr(error) + '\\n')\n"
        "        sys.stderr.flush()\n"
        # Without the end of the program: threads or exit handlers of a package could keep it open.
        "import os\nos._exit(0)\n"
    )
    folders = [paths.PYTHON_SCRIPTS_DIR, os.environ.get("PYTHONPATH", "")]
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(filter(None, folders))}
    try:
        result = subprocess.run(  # noqa: S603 - the app's own imports in its own Python
            [python, "-X", "utf8", "-X", "importtime", "-c", program],
            cwd=str(main_script.parent),
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            encoding="utf-8",
            errors="replace",
            timeout=_TIMEOUT_S,
            check=False,
        )
    except subprocess.TimeoutExpired as error:
        raise SetupError(f"The imports did not end within {_TIMEOUT_S} seconds.") from error
    if _MARKER not in result.stderr:
        raise SetupError("Python could not run the imports.\n" + result.stderr[-2000:])
    return result.stderr


def _entries(output: str) -> Iterator[Tuple[int, int, str]]:
    """(microseconds of the module itself, its depth, its name) for each import after the marker."""
    for match in _LINE.finditer(output.partition(_MARKER)[2]):
        yield int(match[1]), (len(match[2]) - 1) // 2, match[3]


def _failed_imports(output: str) -> List[str]:
    return [line[len(_FAILED) :] for line in output.splitlines() if line.startswith(_FAILED)]


def _total(rows: Iterable[ImportTime]) -> float:
    return sum(row.milliseconds for row in rows)
