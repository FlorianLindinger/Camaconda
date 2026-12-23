"""Run long checks side by side, as many as the free memory and the processors allow."""

from __future__ import annotations

import ctypes
import os
import time
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from typing import Any, Callable, Dict, List, NamedTuple, Optional, Sequence

from _background import processors

# Left for Windows and whatever else is open, so that nothing starts to swap.
RESERVED_GB = 3.0
POLL_SECONDS = 5.0  # memory can also become free because another program ended


class Job(NamedTuple):
    """Something to run with what it roughly needs while it runs."""

    name: str
    run: Callable[[], Any]
    memory_gb: float
    processors: int


def run_jobs(
    jobs: Sequence[Job],
    *,
    started: Optional[Callable[[int], None]] = None,
    finished: Optional[Callable[[int, Any, float], None]] = None,
    one_at_a_time: bool = False,
) -> List[Any]:
    """Run every job and return their results in the order of ``jobs``.

    Parameters
    ----------
    jobs
        The jobs; earlier ones start first when they fit. One job always runs, however little is free.
    started
        Called with the job's index, in the calling thread.
    finished
        Called with the index, the result and the seconds it took, in the calling thread.
    one_at_a_time
        Run them one after the other.

    Raises
    ------
    BaseException
        The first exception of a job, after the jobs that were already running have ended.
    """
    results: List[Any] = [None] * len(jobs)
    waiting = list(range(len(jobs)))
    running: Dict[Future[Any], int] = {}
    began: Dict[int, float] = {}
    budget = 0.0
    with ThreadPoolExecutor(max(1, len(jobs))) as pool:
        while waiting or running:
            for index in list(waiting):
                if not running:
                    budget = free_memory_gb() - RESERVED_GB
                elif one_at_a_time or not _fits(jobs[index], [jobs[i] for i in running.values()], budget):
                    continue
                waiting.remove(index)
                began[index] = time.monotonic()
                if started:
                    started(index)
                running[pool.submit(jobs[index].run)] = index
            done, _ = wait(running, timeout=POLL_SECONDS, return_when=FIRST_COMPLETED)
            for future in done:
                index = running.pop(future)
                results[index] = future.result()
                if finished:
                    finished(index, results[index], time.monotonic() - began[index])
    return results


def free_memory_gb() -> float:
    """Physical memory that is available now."""
    if os.name != "nt":
        return float("inf")

    class MemoryStatus(ctypes.Structure):
        _fields_ = (
            ("length", ctypes.c_ulong),
            ("load", ctypes.c_ulong),
            ("total", ctypes.c_ulonglong),
            ("available", ctypes.c_ulonglong),
            ("others", ctypes.c_ulonglong * 5),
        )

    status = MemoryStatus()
    status.length = ctypes.sizeof(status)
    if not ctypes.WinDLL("kernel32").GlobalMemoryStatusEx(ctypes.byref(status)):
        return 0.0
    return status.available / 1024**3


# --- Private helpers ---


def _fits(job: Job, running: Sequence[Job], budget: float) -> bool:
    """Whether the job fits beside the running ones: by their estimates, and by what is really free."""
    if job.processors + sum(other.processors for other in running) > processors():
        return False
    # Both: a job that just started has not taken its memory yet, and others may need more than estimated.
    planned = job.memory_gb + sum(other.memory_gb for other in running)
    return planned <= budget and job.memory_gb <= free_memory_gb() - RESERVED_GB
