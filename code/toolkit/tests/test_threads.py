"""Background threads and the values they share."""

import pytest
from PySide6.QtCore import QThread
from PySide6.QtWidgets import QApplication, QLabel

from toolkit.tests.helpers import run_events_for, run_events_until
from toolkit.threads import LoopThread
from toolkit.utils import LockedValue, WatchedValue, suppress_print


def test_shared_values_can_be_swapped_and_know_if_they_were_read():
    box = LockedValue(1)
    assert box.swap(2) == 1 and box.get() == 2
    image, other = object(), object()
    watched: WatchedValue[object | None] = WatchedValue(None)
    watched.set(image)
    assert watched.unread(image) and not watched.unread(other)
    assert watched.get() is image and not watched.unread(image)


@pytest.mark.smoke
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
