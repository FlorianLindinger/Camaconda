"""How long the checks usually take, shown when they start.

Measured on a desktop PC; the upper ends are runs with cold caches or other work in parallel.
"""

from __future__ import annotations

from pathlib import Path
from typing import Dict, Iterable, Optional, Sequence, Tuple

Seconds = Tuple[int, int]  # usual range

# Words of the command line -> seconds. The entry with the most words found in a command wins.
USUAL: Dict[str, Seconds] = {
    "check_git_leaks.py": (15, 25),
    "check_git_leaks.py --pushing": (0, 2),
    "check_changelog.py": (0, 2),
    "check_repository.py": (1, 10),
    "project_copy.py": (0, 2),
    "verify_launcher.py": (4, 15),
    "verify_launcher.py --latest": (3, 10),
    "run_regressions.py": (180, 360),
    "run_regressions.py -j": (40, 120),
    "run_regressions.py --smoke": (10, 30),
    "run_regressions.py slow": (20, 45),
    "test_all_pythons.py": (120, 600),
    "test_fresh_clone.py": (15, 40),
    "test_new_app.py": (20, 60),
    "test_new_app.py --linux": (10, 40),
    "test_update.py": (40, 90),
    "coverage_report.py": (120, 180),
    "check_workflows.py": (0, 10),
    "check_path_lengths.py": (0, 2),
    "test_browser_page.py": (0, 2),
    "test_toolkit.py": (40, 120),
    "run-tests": (1, 5),
    "check-ruff-pyrefly": (2, 5),
    "check_candidate.py": (2, 5),
    "check_examples.py": (3, 15),
    "test_clean_windows.py": (1200, 3000),
    "test_company_windows.py": (240, 600),
    "test_linux.py": (30, 120),
    "test_compilation_presets.py": (300, 2100),
    "test_compiled_app.py": (120, 600),
}


def usual(command: Iterable[object]) -> Optional[Seconds]:
    """The usual range of a command line, None for an unknown one."""
    words = {Path(str(part)).name for part in command}
    known = [key for key in USUAL if words.issuperset(key.split())]
    return USUAL[max(known, key=lambda key: len(key.split()))] if known else None


def total(ranges: Iterable[Optional[Seconds]]) -> Seconds:
    """The range of several commands run one after the other."""
    known = [seconds for seconds in ranges if seconds]
    return sum(low for low, _ in known), sum(high for _, high in known)


def describe(seconds: Optional[Seconds]) -> str:
    """ "1-3 min", "15-25 s" or "a few seconds"; empty for None."""
    if not seconds:
        return ""
    low, high = seconds
    if high <= 10:
        return "a few seconds"
    if high < 60:
        return f"{low}-{high} s"
    first, last = max(1, round(low / 60)), round(high / 60)
    return f"{first}-{last} min" if first != last else f"about {last} min"


def announcement(command: Sequence[object]) -> str:
    """The line a tool prints when it starts; empty when it is quick or unknown."""
    seconds = usual(command)
    return f"Usually takes {describe(seconds)}." if seconds and seconds[1] > 10 else ""
