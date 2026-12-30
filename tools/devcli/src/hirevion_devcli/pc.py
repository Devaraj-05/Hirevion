"""How full and how busy this machine is, for the load tests that must not bring it down."""

from __future__ import annotations

import ctypes
import os
import platform
import sys
from pathlib import Path


def _windows_memory() -> tuple[int, int]:
    class Status(ctypes.Structure):
        _fields_ = [
            ("length", ctypes.c_ulong),
            ("load", ctypes.c_ulong),
            *(
                (name, ctypes.c_ulonglong)
                for name in ("total", "free", "pages", "free_pages", "virtual", "free_virtual", "x")
            ),
        ]

    status = Status(length=ctypes.sizeof(Status))
    getattr(ctypes, "windll").kernel32.GlobalMemoryStatusEx(ctypes.byref(status))  # noqa: B009
    return int(status.total), int(status.free)


def memory() -> tuple[int, int]:
    """All of the machine's memory and what is free of it, in bytes."""
    if sys.platform == "win32":
        return _windows_memory()
    found = dict(
        line.split(":", 1) for line in Path("/proc/meminfo").read_text("ascii").splitlines()
    )
    total, free = (int(found[name].split()[0]) * 1024 for name in ("MemTotal", "MemAvailable"))
    return total, free


def _ticks() -> tuple[float, float]:
    """The processors' time so far: all of it, and the idle part."""
    if sys.platform == "win32":
        idle, kernel, user = (ctypes.c_ulonglong() for _ in range(3))
        getattr(ctypes, "windll").kernel32.GetSystemTimes(  # noqa: B009
            ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)
        )
        return float(kernel.value + user.value), float(idle.value)
    fields = [
        float(one) for one in Path("/proc/stat").read_text("ascii").split("\n")[0].split()[1:]
    ]
    return sum(fields[:8]), fields[3] + fields[4]


class Busy:
    """The share of all processors in use since the last look."""

    def __init__(self) -> None:
        self._last = _ticks()

    def look(self) -> float:
        now = _ticks()
        whole, idle = now[0] - self._last[0], now[1] - self._last[1]
        self._last = now
        return max(0.0, min(1.0, 1 - idle / whole)) if whole > 0 else 0.0


def described() -> str:
    return (
        f"{platform.system()} {platform.release()}, {os.cpu_count()} logical processors, "
        f"{memory()[0] / 2**30:.0f} GB"
    )
