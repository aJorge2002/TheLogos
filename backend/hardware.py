"""What this computer is and how much memory is free, read from the operating system.

No extra dependency: Windows is asked through its own API and registry, Linux through /proc. Anything
that cannot be read is None and the interface leaves it out. GPU load is not reported because Windows
offers no dependable figure for a shared integrated GPU; what Ollama placed on the GPU is (see /api/runtime).
"""

from __future__ import annotations

import ctypes
import platform
import sys
from functools import lru_cache
from pathlib import Path
from typing import Any

_DISPLAY_CLASS = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"


class _MemoryStatus(ctypes.Structure):
    _fields_ = [
        ("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
        *((name, ctypes.c_ulonglong) for name in (
            "ullTotalPhys", "ullAvailPhys", "ullTotalPageFile", "ullAvailPageFile", "ullTotalVirtual", "ullAvailVirtual", "ullAvailExtendedVirtual")),
    ]


def memory() -> dict[str, int] | None:
    """Physical memory in bytes: total and available."""
    try:
        if sys.platform == "win32":
            status = _MemoryStatus()
            status.dwLength = ctypes.sizeof(status)
            if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
                return None
            return {"total_bytes": status.ullTotalPhys, "available_bytes": status.ullAvailPhys}
        lines = dict(line.split(":", 1) for line in Path("/proc/meminfo").read_text().splitlines() if ":" in line)
        return {"total_bytes": int(lines["MemTotal"].split()[0]) * 1024, "available_bytes": int(lines["MemAvailable"].split()[0]) * 1024}
    except (OSError, KeyError, ValueError, AttributeError):
        return None


def _registry(path: str, name: str) -> str | None:
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path) as key:
            return " ".join(str(winreg.QueryValueEx(key, name)[0]).split()) or None
    except OSError:
        return None


@lru_cache(maxsize=1)
def machine() -> dict[str, Any]:
    """The processor and graphics adapter by name (they do not change while the server runs)."""
    if sys.platform != "win32":
        return {"cpu": platform.processor() or platform.machine() or None, "gpu": None}
    return {
        "cpu": _registry(r"HARDWARE\DESCRIPTION\System\CentralProcessor\0", "ProcessorNameString"),
        "gpu": next((name for i in range(4) if (name := _registry(rf"{_DISPLAY_CLASS}\{i:04d}", "DriverDesc"))), None),
    }
