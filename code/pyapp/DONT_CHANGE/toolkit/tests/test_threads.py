"""Background threads and the values they share."""

from __future__ import annotations

import gc
import threading
import weakref

import pytest
from PySide6.QtCore import QObject, QThread, Signal
from PySide6.QtWidgets import QApplication, QLabel
from shiboken6 import delete

from ..testing import run_events_for, run_events_until
from ..threads import LoopThread, run_once
from ..utils import LockedValue, WatchedValue, suppress_print


def test_shared_values_can_be_swapped_and_know_if_they_were_read():
    box = LockedValue(1)
    assert box.swap(2) == 1 and box.get() == 2
    image, other = object(), object()
    watched: WatchedValue[object | None] = WatchedValue(None)
    watched.set(image)
    assert watched.unread(image) and not watched.unread(other)
    assert watched.get() is image and not watched.unread(image)


def test_loop_works_in_its_thread_and_survives_an_error(
    qapp: QApplication, caplog: pytest.LogCaptureFixture
):
    steps: list[QThread] = []

    def step() -> int | None:
        steps.append(QThread.currentThread())
        QThread.msleep(5)
        if len(steps) == 1:
            raise ValueError("device unplugged")
        return len(steps) if len(steps) % 2 else None

    class Receiver(QLabel):
        """Results reach a widget's method in the GUI thread."""

        def __init__(self) -> None:
            super().__init__()
            self.results: list[tuple[object, bool]] = []

        def receive(self, result: object) -> None:
            in_gui_thread = QThread.currentThread() is self.thread()
            self.results.append((result, in_gui_thread))

    receiver = Receiver()
    loop = LoopThread(step, receiver.receive, start_running=False)
    try:
        run_events_for(0.05)
        assert not steps  # paused
        loop.start()
        run_events_until(lambda: len(receiver.results) >= 2)
    finally:
        loop.quit()
    assert [result for result, _ in receiver.results[:2]] == [3, 5]  # None: not sent
    assert all(in_gui_thread for _, in_gui_thread in receiver.results)
    assert all(thread is not receiver.thread() for thread in steps)
    assert "device unplugged" in caplog.text
    count = len(steps)
    run_events_for(0.05)
    assert len(steps) == count  # quit waits for the last step


def test_a_worker_thread_never_frees_unused_qt_objects(qapp: QApplication):
    # it could freeze the app: see collect_garbage_in_gui_thread
    class Part(QObject):
        changed = Signal()

        def react(self) -> None: ...

    freed_in: list[threading.Thread] = []
    kept: list[list[int]] = []

    def step() -> None:
        kept.extend([number] for number in range(50_000))  # Python would collect now
        QThread.msleep(5)

    gc.enable()  # as in a new app
    loop = LoopThread(step, start_running=False)
    try:
        for _ in range(20):
            part = Part()
            part.changed.connect(part.react)
            vars(part)["itself"] = part  # a cycle: only the collector frees it
            weakref.finalize(part, lambda: freed_in.append(threading.current_thread()))
            del part
        loop.start()
        run_events_until(lambda: len(freed_in) == 20)
    finally:
        loop.quit()
    assert set(freed_in) == {threading.main_thread()}


def test_a_loop_calls_a_plain_function_in_the_gui_thread_too(qapp: QApplication):
    # connected directly, it would run in the worker's thread: a crash if it uses widgets
    label = QLabel()
    threads: list[QThread] = []
    loop = LoopThread(
        lambda: QThread.msleep(5) or 1,
        lambda _result: threads.append(QThread.currentThread()),
    )
    try:
        run_events_until(lambda: len(threads) >= 3)
    finally:
        loop.quit()
    assert all(thread is label.thread() for thread in threads)


def test_a_loop_skips_results_for_a_deleted_widget(
    qapp: QApplication, capsys: pytest.CaptureFixture[str]
):
    label = QLabel()
    steps: list[int] = []

    def step() -> str:
        QThread.msleep(5)
        steps.append(1)
        return "text"

    loop = LoopThread(step, label.setText)
    try:
        run_events_until(lambda: label.text() == "text")
        delete(label)
        count = len(steps)
        run_events_until(lambda: len(steps) > count + 3)
    finally:
        loop.quit()
    assert "Error" not in capsys.readouterr().err


def test_a_slow_task_reports_back_in_the_gui_thread(qapp: QApplication):
    owner = QLabel()
    calls: list[tuple[object, bool]] = []
    task_threads: list[QThread] = []

    def note(what: object) -> None:
        calls.append((what, QThread.currentThread() is owner.thread()))

    def task() -> str:
        task_threads.append(QThread.currentThread())
        QThread.msleep(50)
        return "done"

    run_once(owner, task, note, on_end=lambda: note("end"))
    assert not calls  # it does not wait
    run_events_until(lambda: len(calls) == 2)
    assert calls == [("done", True), ("end", True)]
    assert task_threads[0] is not owner.thread()
    run_events_for(0.05)
    assert not owner.children()  # nothing stays behind


def test_a_failed_task_is_passed_on_or_logged(
    qapp: QApplication, caplog: pytest.LogCaptureFixture
):
    owner = QLabel()
    calls: list[str] = []

    def task() -> str:
        raise OSError("no connection")

    def note_error(error: Exception) -> None:
        calls.append(str(error))

    def note_end() -> None:
        calls.append("end")

    run_once(owner, task, calls.append, note_error, note_end)
    run_events_until(lambda: len(calls) == 2)
    assert calls == ["no connection", "end"] and "no connection" not in caplog.text
    run_once(owner, task, calls.append, on_end=note_end)
    run_events_until(lambda: len(calls) == 3)
    assert calls[-1] == "end" and "no connection" in caplog.text


def test_a_task_does_not_reach_a_deleted_window(qapp: QApplication):
    owner = QLabel()
    calls: list[object] = []
    done: list[bool] = []

    def task() -> None:
        QThread.msleep(50)
        done.append(True)

    run_once(owner, task, calls.append)
    owner.deleteLater()
    run_events_until(lambda: bool(done))
    run_events_for(0.05)
    assert not calls


def test_suppress_print_only_affects_this_thread(capsys: pytest.CaptureFixture[str]):
    import threading

    with suppress_print():
        print("hidden")
        thread = threading.Thread(target=lambda: print("visible"))
        thread.start()
        thread.join()
    print("after")
    out = capsys.readouterr().out
    assert "hidden" not in out and "visible" in out and "after" in out
