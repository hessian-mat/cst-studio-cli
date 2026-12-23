from __future__ import annotations

from types import SimpleNamespace

from cst_studio_cli.engine.core import process as process_core


class FakeProc:
    def __init__(self, pid: int, info: dict, cpu_samples: list[float] | None = None) -> None:
        self.pid = pid
        self.info = info
        self._cpu_samples = list(cpu_samples or [0.0])
        self.cpu_calls: list[float | None] = []

    def cpu_percent(self, interval: float | None = None) -> float:
        self.cpu_calls.append(interval)
        if len(self._cpu_samples) > 1:
            return self._cpu_samples.pop(0)
        return self._cpu_samples[0]


def _info(pid: int, name: str, **extra: object) -> dict:
    base = {
        "pid": pid,
        "name": name,
        "exe": "C:/CST/DE.exe",
        "cmdline": ["DE.exe"],
        "create_time": 1.0,
        "ppid": 100,
        "username": "sam",
        "status": "running",
        "num_threads": 42,
        "memory_info": SimpleNamespace(rss=512_000_000, vms=1_024_000_000),
        "memory_percent": 3.14159,
        "cpu_times": SimpleNamespace(user=1.5, system=0.5),
    }
    base.update(extra)
    return base


def test_process_listing_and_pid_alive(monkeypatch) -> None:
    procs = [
        FakeProc(
            1,
            _info(1, "CST DESIGN ENVIRONMENT_AMD64.EXE"),
            cpu_samples=[0.0, 12.5],
        ),
        FakeProc(2, _info(2, "notepad.exe")),
        FakeProc(
            3,
            _info(
                3,
                "CST Studio Suite 2026",
                exe=None,
                cmdline=None,
                create_time=None,
                username=None,
                memory_info=None,
                memory_percent=None,
                cpu_times=None,
            ),
        ),
    ]

    monkeypatch.setattr(
        process_core.psutil, "process_iter", lambda _fields: iter(procs)
    )
    listed = process_core.list_cst_processes(sample_seconds=0.01)
    assert [item["pid"] for item in listed] == [1, 3]
    assert listed[0]["cmdline"] == ["DE.exe"]
    assert listed[1]["cmdline"] == []
    assert listed[0]["ppid"] == 100
    assert listed[0]["username"] == "sam"
    assert listed[0]["status"] == "running"
    assert listed[0]["num_threads"] == 42
    assert listed[0]["cpu_percent"] == 12.5
    assert listed[0]["cpu_time_seconds"] == 2.0
    assert listed[0]["memory_rss_bytes"] == 512_000_000
    assert listed[0]["memory_vms_bytes"] == 1_024_000_000
    assert listed[0]["memory_percent"] == 3.142
    assert listed[1]["cpu_percent"] == 0.0
    assert listed[1]["cpu_time_seconds"] is None
    assert listed[1]["memory_rss_bytes"] is None
    assert listed[1]["memory_vms_bytes"] is None
    assert listed[1]["memory_percent"] is None
    assert procs[1].cpu_calls == []

    monkeypatch.setattr(
        process_core.psutil, "pid_exists", lambda pid: pid == 1
    )
    assert process_core.pid_alive(1) is True
    assert process_core.pid_alive(2) is False
    assert process_core.pid_alive("bad") is False


def test_process_listing_without_cpu_sampling(monkeypatch) -> None:
    proc = FakeProc(1, _info(1, "CST Studio Suite 2026"))
    monkeypatch.setattr(
        process_core.psutil, "process_iter", lambda _fields: iter([proc])
    )
    listed = process_core.list_cst_processes(sample_seconds=0)
    assert listed[0]["cpu_percent"] is None
    assert listed[0]["memory_rss_bytes"] == 512_000_000
    assert proc.cpu_calls == []


def test_process_listing_includes_solver_modules(monkeypatch) -> None:
    modeler = FakeProc(
        10,
        _info(
            10,
            "modeler_AMD64.exe",
            exe="D:/Program Files/CST Studio Suite 2025/AMD64/modeler_AMD64.exe",
        ),
        cpu_samples=[0.0, 87.5],
    )
    solver_pp = FakeProc(
        11,
        _info(11, "Solver_PP_AMD64.exe", exe=None),
        cpu_samples=[0.0, 4.0],
    )
    unrelated = FakeProc(
        12,
        _info(12, "something.exe", exe="D:/Other/modeler_AMD64.exe.bak"),
    )
    procs = [modeler, solver_pp, unrelated]
    monkeypatch.setattr(
        process_core.psutil, "process_iter", lambda _fields: iter(procs)
    )
    listed = process_core.list_cst_processes(sample_seconds=0.01)
    assert [item["pid"] for item in listed] == [10, 11]
    assert listed[0]["cpu_percent"] == 87.5
    assert listed[1]["cpu_percent"] == 4.0
