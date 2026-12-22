from __future__ import annotations

from cst_studio_cli.engine.core import process as process_core


def test_process_listing_and_pid_alive(monkeypatch) -> None:
    class Proc:
        def __init__(self, info: dict) -> None:
            self.info = info

    def fake_iter(_fields):
        yield Proc({"pid": 1, "name": "CST DESIGN ENVIRONMENT_AMD64.EXE",
                    "exe": "C:/CST/DE.exe", "cmdline": ["DE.exe"], "create_time": 1.0})
        yield Proc({"pid": 2, "name": "notepad.exe",
                    "exe": "C:/notepad.exe", "cmdline": [], "create_time": 2.0})
        yield Proc({"pid": 3, "name": "CST Studio Suite 2026",
                    "exe": None, "cmdline": None, "create_time": None})

    monkeypatch.setattr(process_core.psutil, "process_iter", fake_iter)
    listed = process_core.list_cst_processes()
    assert [item["pid"] for item in listed] == [1, 3]
    assert listed[0]["cmdline"] == ["DE.exe"]
    assert listed[1]["cmdline"] == []

    monkeypatch.setattr(process_core.psutil, "pid_exists", lambda pid: pid == 1)
    assert process_core.pid_alive(1) is True
    assert process_core.pid_alive(2) is False
    assert process_core.pid_alive("bad") is False
