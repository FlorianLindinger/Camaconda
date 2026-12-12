"""CPU, memory and I/O use of the program in the terminal, with everything it started.

The command in the pseudoconsole is often a small starter whose real work runs in child
processes (a venv redirector, the app, its workers), so one process's numbers would say little.
ResourceSampler adds up the whole process tree below the command. One sample costs a process
snapshot and three queries per process: a few milliseconds every few seconds, and the page asks
for samples only while its "show CPU and memory" switch is on.
"""

from __future__ import annotations

import ctypes
import os
import time
from ctypes import wintypes
from typing import Any, Callable, Dict, Iterable, List, Optional, Set, Tuple

TH32CS_SNAPPROCESS = 0x2
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
INVALID_HANDLE_VALUE = wintypes.HANDLE(-1).value


class _ProcessEntry(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("cntUsage", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD),
        ("th32DefaultHeapID", ctypes.c_void_p),
        ("th32ModuleID", wintypes.DWORD),
        ("cntThreads", wintypes.DWORD),
        ("th32ParentProcessID", wintypes.DWORD),
        ("pcPriClassBase", ctypes.c_long),
        ("dwFlags", wintypes.DWORD),
        ("szExeFile", ctypes.c_wchar * 260),
    ]


class _MemoryCounters(ctypes.Structure):  # PROCESS_MEMORY_COUNTERS_EX
    _fields_ = [
        ("cb", wintypes.DWORD),
        ("PageFaultCount", wintypes.DWORD),
        ("PeakWorkingSetSize", ctypes.c_size_t),
        ("WorkingSetSize", ctypes.c_size_t),
        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
        ("PagefileUsage", ctypes.c_size_t),
        ("PeakPagefileUsage", ctypes.c_size_t),
        ("PrivateUsage", ctypes.c_size_t),
    ]


class _IoCounters(ctypes.Structure):
    _fields_ = [
        ("ReadOperationCount", ctypes.c_ulonglong),
        ("WriteOperationCount", ctypes.c_ulonglong),
        ("OtherOperationCount", ctypes.c_ulonglong),
        ("ReadTransferCount", ctypes.c_ulonglong),
        ("WriteTransferCount", ctypes.c_ulonglong),
        ("OtherTransferCount", ctypes.c_ulonglong),
    ]


_kernel = ctypes.WinDLL("kernel32", use_last_error=True) if os.name == "nt" else None
if _kernel is not None:
    _kernel.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    _kernel.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    _kernel.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(_ProcessEntry)]
    _kernel.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(_ProcessEntry)]
    _kernel.OpenProcess.restype = wintypes.HANDLE
    _kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    _kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    _kernel.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
    _kernel.K32GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(_MemoryCounters), wintypes.DWORD]
    _kernel.GetProcessIoCounters.argtypes = [wintypes.HANDLE, ctypes.POINTER(_IoCounters)]


# One process at one moment: creation time (to tell reused process IDs apart), CPU time in
# 100 ns units, private memory in bytes, bytes read plus written.
Reading = Tuple[int, int, int, int]


def _ticks(value: wintypes.FILETIME) -> int:
    return (value.dwHighDateTime << 32) | value.dwLowDateTime


def read_process(pid: int) -> Optional[Reading]:
    """A process's counters, or None when it ended or may not be opened."""
    assert _kernel is not None  # noqa: S101 - only called on Windows
    handle = _kernel.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return None
    try:
        created, ended, kernel_time, user_time = (wintypes.FILETIME() for _ in range(4))
        if not _kernel.GetProcessTimes(
            handle, ctypes.byref(created), ctypes.byref(ended), ctypes.byref(kernel_time), ctypes.byref(user_time)
        ):
            return None
        memory = _MemoryCounters()
        memory.cb = ctypes.sizeof(memory)
        private = memory.PrivateUsage if _kernel.K32GetProcessMemoryInfo(handle, ctypes.byref(memory), memory.cb) else 0
        io = _IoCounters()
        transferred = (
            io.ReadTransferCount + io.WriteTransferCount
            if _kernel.GetProcessIoCounters(handle, ctypes.byref(io))
            else 0
        )
        return _ticks(created), _ticks(kernel_time) + _ticks(user_time), private, transferred
    finally:
        _kernel.CloseHandle(handle)


def parent_pairs() -> List[Tuple[int, int]]:
    """(process ID, parent process ID) of every running process."""
    assert _kernel is not None  # noqa: S101 - only called on Windows
    snapshot = _kernel.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if not snapshot or snapshot == INVALID_HANDLE_VALUE:
        return []
    pairs = []
    try:
        entry = _ProcessEntry()
        entry.dwSize = ctypes.sizeof(entry)
        ok = _kernel.Process32FirstW(snapshot, ctypes.byref(entry))
        while ok:
            pairs.append((int(entry.th32ProcessID), int(entry.th32ParentProcessID)))
            ok = _kernel.Process32NextW(snapshot, ctypes.byref(entry))
    finally:
        _kernel.CloseHandle(snapshot)
    return pairs


def tree_readings(
    root: int, pairs: Iterable[Tuple[int, int]], read: Callable[[int], Optional[Reading]]
) -> Dict[int, Reading]:
    """Readings of root and its descendants.

    Windows keeps a parent's process ID after the parent ended, and process IDs are reused, so
    a process counts as a child only if it was created no earlier than its parent.
    """
    children: Dict[int, List[int]] = {}
    for pid, parent in pairs:
        if pid != parent:  # the System Idle Process is its own parent
            children.setdefault(parent, []).append(pid)
    result: Dict[int, Reading] = {}
    first = read(root)
    if first is None:
        return result
    result[root] = first
    pending = [root]
    seen: Set[int] = {root}
    while pending:
        parent = pending.pop()
        for child in children.get(parent, ()):
            if child in seen:
                continue
            seen.add(child)
            reading = read(child)
            if reading is not None and reading[0] >= result[parent][0]:
                result[child] = reading
                pending.append(child)
    return result


class ResourceSampler:
    """Sums of the process tree below one process; rates are since the previous sample."""

    def __init__(
        self,
        root: int,
        pairs: Callable[[], Iterable[Tuple[int, int]]] = parent_pairs,
        read: Callable[[int], Optional[Reading]] = read_process,
        clock: Callable[[], float] = time.monotonic,
        cpus: Optional[int] = None,
    ) -> None:
        self.root = root
        self.pairs = pairs
        self.read = read
        self.clock = clock
        self.cpus = max(1, cpus or os.cpu_count() or 1)
        self.previous: Dict[Tuple[int, int], Reading] = {}
        self.previous_time: Optional[float] = None

    def sample(self) -> Optional[Dict[str, Any]]:
        """{"cpu": percent of all cores or None at first, "memory": private bytes, "io":
        bytes read and written per second (files, pipes, network) or None at first, "processes":
        count}; None once the root process is gone."""
        now = self.clock()
        readings = tree_readings(self.root, self.pairs(), self.read)
        if not readings:
            return None
        current = {(pid, reading[0]): reading for pid, reading in readings.items()}
        cpu: Optional[float] = None
        io: Optional[float] = None
        if self.previous_time is not None and now > self.previous_time:
            elapsed = now - self.previous_time
            # Only processes seen both times count: a new process's earlier work happened
            # before it was first seen, and an ended one cannot be read any more.
            busy = sum(max(0, r[1] - self.previous[key][1]) for key, r in current.items() if key in self.previous)
            moved = sum(max(0, r[3] - self.previous[key][3]) for key, r in current.items() if key in self.previous)
            cpu = min(100.0, busy / 1e7 / elapsed / self.cpus * 100)
            io = moved / elapsed
        self.previous, self.previous_time = current, now
        return {
            "cpu": None if cpu is None else round(cpu, 1),
            "memory": sum(r[2] for r in readings.values()),
            "io": None if io is None else round(io),
            "processes": len(readings),
        }
