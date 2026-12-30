"""What the processes of a load test share (`hv load-interviews`, audit Q154): each writes down
what happens and what it uses, and ends when the run that started it does.

The run touches one file every second. A process that finds the file gone, or not touched for
half a minute, ends itself: so nothing is left behind after an error, Ctrl+C or a killed run, and
nobody has to know which process belongs to which launcher (on Windows a virtual environment's
python starts another one)."""

from __future__ import annotations

import json
import os
import re
import sys
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

FOLDER = "HV_LOAD_FOLDER"
"""Where a process writes its notes."""
ALIVE = "HV_LOAD_ALIVE"
"""The file the run touches while it lives."""
FORGOTTEN_SECONDS = 30.0


def resident_bytes() -> int:
    """This process's memory in use."""
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        class Counters(ctypes.Structure):
            _fields_ = [
                ("cb", wintypes.DWORD),
                ("PageFaultCount", wintypes.DWORD),
                *((f"size_{number}", ctypes.c_size_t) for number in range(8)),
            ]

        counters = Counters(cb=ctypes.sizeof(Counters))
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.GetCurrentProcess.restype = wintypes.HANDLE
        read = kernel.K32GetProcessMemoryInfo
        read.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD]
        read(kernel.GetCurrentProcess(), ctypes.byref(counters), counters.cb)
        return int(counters.size_1)  # WorkingSetSize
    found = re.search(r"VmRSS:\s+(\d+) kB", Path("/proc/self/status").read_text(encoding="ascii"))
    return int(found.group(1)) * 1024 if found else 0


def forgotten(alive: Path, now: float) -> bool:
    """Whether the run that started this process is over."""
    try:
        return now - alive.stat().st_mtime > FORGOTTEN_SECONDS
    except OSError:
        return True


class Notes:
    """One process's notes: a line of JSON for each thing that happened."""

    def __init__(self, folder: Path, role: str) -> None:
        self.role = role
        self.path = folder / f"{role}-{os.getpid()}.jsonl"
        self._file = self.path.open("a", encoding="utf-8")
        self._lock = threading.Lock()

    @classmethod
    def of_this_process(cls, role: str) -> Notes:
        """Notes in the run's folder, with the process's use written every second."""
        notes = cls(Path(os.environ[FOLDER]), role)
        threading.Thread(target=notes._watch, args=(Path(os.environ[ALIVE]),), daemon=True).start()
        return notes

    def note(self, what: str, **values: Any) -> None:
        line = json.dumps({"what": what, "at": time.time(), "role": self.role, **values})
        with self._lock:
            self._file.write(line + "\n")
            self._file.flush()

    def used(self) -> None:
        self.note("used", pid=os.getpid(), memory=resident_bytes(), cpu=time.process_time())

    def _watch(self, alive: Path) -> None:
        while not forgotten(alive, time.time()):
            self.used()
            time.sleep(1.0)
        os._exit(0)


def read_notes(folder: Path) -> Iterator[dict[str, Any]]:
    """Every process's notes in `folder`, a line that is still being written aside."""
    for path in sorted(folder.glob("*.jsonl")):
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                noted = json.loads(line)
            except ValueError:
                continue
            if isinstance(noted, dict):
                yield noted


__all__ = ["ALIVE", "FOLDER", "Notes", "forgotten", "read_notes", "resident_bytes"]
