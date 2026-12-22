from __future__ import annotations

from typing import Any

import psutil

_CST_NAME_HINTS = ("cst design environment", "cst studio suite")


def list_cst_processes() -> list[dict[str, Any]]:
    processes: list[dict[str, Any]] = []
    for proc in psutil.process_iter(
        ["pid", "name", "exe", "cmdline", "create_time"]
    ):
        try:
            info = proc.info
            name = str(info.get("name") or "")
            lowered = name.lower()
            if not any(hint in lowered for hint in _CST_NAME_HINTS):
                continue
            processes.append(
                {
                    "pid": info.get("pid"),
                    "name": name,
                    "exe": info.get("exe"),
                    "cmdline": list(info.get("cmdline") or []),
                    "create_time": info.get("create_time"),
                }
            )
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
            continue
    return processes


def pid_alive(pid: int) -> bool:
    try:
        return psutil.pid_exists(int(pid))
    except (TypeError, ValueError):
        return False


__all__ = ["list_cst_processes", "pid_alive"]
