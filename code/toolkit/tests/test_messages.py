"""Log messages and prints in the terminal below the sidebar."""

import builtins
import logging
import sys
from itertools import pairwise

from PySide6.QtWidgets import QApplication

from toolkit.log import PROBLEM
from toolkit.terminal import OutputTerminal


def test_terminal_shows_log_messages_with_level_prefix_and_color(qapp: QApplication):
    terminal = OutputTerminal(copy_prints_to_log=False)
    messages: list[str] = []
    terminal.message_changed.connect(messages.append)
    log = logging.getLogger("test_terminal")
    log.log(PROBLEM, "Take a background first")
    log.error("Disk full")
    log.info("Saved")
    qapp.processEvents()
    html = terminal.widget.toHtml()
    assert "[Problem] Take a background first" in html and "[Error] Disk full" in html
    assert "#f5a524" in html and "#e5484d" in html  # problem orange, error red
    assert messages[-1] == "Saved"
    terminal.close()  # stops showing messages
    log.error("after close")
    qapp.processEvents()
    assert "after close" not in terminal.widget.toHtml()


def test_full_terminal_drops_old_lines_in_blocks(qapp: QApplication):
    terminal = OutputTerminal(copy_prints_to_log=False, max_history=100)
    document = terminal.widget.document()
    counts = []
    for number in range(130):
        terminal.log(f"line {number}")
        qapp.processEvents()
        counts.append(document.blockCount())
    assert max(counts) <= 100  # each removal is slow: once per 10 lines, not per line
    assert sum(b < a for a, b in pairwise(counts)) <= 4
    text = terminal.widget.toPlainText()
    assert text.endswith("line 129") and "line 0\n" not in text
    terminal.close()


def test_terminal_print_hook_can_be_found_like_the_builtin(qapp: QApplication):
    # Numba's import resolves builtins.print by module and name (in-thread fit fallback)

    terminal = OutputTerminal(copy_prints_to_log=True)
    try:
        hook = builtins.print
        assert hook is terminal._print_hook
        assert getattr(sys.modules[hook.__module__], hook.__name__) is hook
    finally:
        terminal.close()


def test_terminal_colors_errors(qapp: QApplication):
    terminal = OutputTerminal(copy_prints_to_log=False)
    assert terminal._auto_color("[Error] boom")
    assert terminal._auto_color('  File "x.py"')  # traceback continues
    assert terminal._auto_color("all good") is None
    assert terminal._auto_color("[Warning] hot")
