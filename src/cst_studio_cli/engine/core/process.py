from __future__ import annotations

import time
from typing import Any

import psutil

_CST_NAME_HINTS = (
    "cst design environment",
    "cst studio suite",
    "modeler_amd64",
    "solver_pp_amd64",
    "cstdcsolverserver_amd64",
    "cstdcmaincontroller_amd64",
    "dbstorageserver_amd64",
    "schematic_amd64",
    "schematiceditor_amd64",
)

_CST_EXE_HINT = "cst studio suite"

_CST_EXCLUDED_NAMES = {"lmgrd.exe", "cstd.exe", "lmutil.exe", "lmtools.exe"}


def _is_cst_process(name: str, exe: str | None) -> bool:
    lowered = name.lower()
    if lowered in _CST_EXCLUDED_NAMES:
        return False
    if any(hint in lowered for hint in _CST_NAME_HINTS):
        return True
    return bool(exe and _CST_EXE_HINT in exe.lower())

_SCAN_ATTRS = ["pid", "name", "exe"]

_DETAIL_ATTRS = [
    "cmdline",
    "create_time",
    "ppid",
    "username",
    "status",
    "num_threads",
    "memory_info",
    "memory_percent",
    "cpu_times",
]

_USAGE_ERRORS = (
    psutil.NoSuchProcess,
    psutil.AccessDenied,
    psutil.ZombieProcess,
)


def _detailed_info(proc: Any, info: dict[str, Any]) -> dict[str, Any]:
    """Fetch the heavy process attributes only for already-matched processes."""
    missing = [attr for attr in _DETAIL_ATTRS if attr not in info]
    if not missing:
        return info
    getter = getattr(proc, "as_dict", None)
    if callable(getter):
        try:
            return {**info, **getter(attrs=missing)}
        except _USAGE_ERRORS:
            pass
    return info


def _sample_cpu_percent(processes: list[Any], sample_seconds: float) -> dict[int, float]:
    """Measure per-process CPU usage over a short shared sampling window."""
    samples: dict[int, float] = {}
    if sample_seconds <= 0 or not processes:
        return samples
    for proc in processes:
        try:
            proc.cpu_percent(interval=None)
        except _USAGE_ERRORS:
            continue
    time.sleep(sample_seconds)
    for proc in processes:
        try:
            samples[proc.pid] = round(float(proc.cpu_percent(interval=None)), 3)
        except _USAGE_ERRORS:
            continue
    return samples


def list_cst_processes(sample_seconds: float = 0.1) -> list[dict[str, Any]]:
    matched: list[tuple[Any, dict[str, Any]]] = []
    for proc in psutil.process_iter(_SCAN_ATTRS):
        try:
            info = proc.info
            name = str(info.get("name") or "")
            exe = info.get("exe")
            if not _is_cst_process(name, str(exe) if exe else None):
                continue
            matched.append((proc, _detailed_info(proc, info)))
        except _USAGE_ERRORS:
            continue

    cpu_percent = _sample_cpu_percent(
        [proc for proc, _ in matched],
        float(sample_seconds or 0.0),
    )
    processes: list[dict[str, Any]] = []
    for proc, info in matched:
        cpu_times = info.get("cpu_times")
        cpu_time_seconds: float | None = None
        if cpu_times is not None:
            try:
                cpu_time_seconds = round(
                    float(cpu_times.user) + float(cpu_times.system), 3
                )
            except (AttributeError, TypeError, ValueError):
                cpu_time_seconds = None
        memory_info = info.get("memory_info")
        memory_rss_bytes: int | None = None
        memory_vms_bytes: int | None = None
        if memory_info is not None:
            rss = getattr(memory_info, "rss", None)
            vms = getattr(memory_info, "vms", None)
            memory_rss_bytes = int(rss) if rss is not None else None
            memory_vms_bytes = int(vms) if vms is not None else None
        memory_percent = info.get("memory_percent")
        pid = info.get("pid")
        processes.append(
            {
                "pid": pid,
                "name": info.get("name"),
                "exe": info.get("exe"),
                "cmdline": list(info.get("cmdline") or []),
                "create_time": info.get("create_time"),
                "ppid": info.get("ppid"),
                "username": info.get("username"),
                "status": info.get("status"),
                "num_threads": info.get("num_threads"),
                "cpu_percent": cpu_percent.get(pid) if isinstance(pid, int) else None,
                "cpu_time_seconds": cpu_time_seconds,
                "memory_rss_bytes": memory_rss_bytes,
                "memory_vms_bytes": memory_vms_bytes,
                "memory_percent": (
                    round(float(memory_percent), 3)
                    if isinstance(memory_percent, (int, float))
                    else None
                ),
            }
        )
    return processes


def pid_alive(pid: int) -> bool:
    try:
        return psutil.pid_exists(int(pid))
    except (TypeError, ValueError):
        return False


__all__ = ["list_cst_processes", "pid_alive"]
