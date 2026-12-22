from __future__ import annotations

import json
from pathlib import Path

import pytest

from cst_studio_cli.engine.core import dialogs


class FakeProcess:
    def __init__(self, pid: int = 4321) -> None:
        self.pid = pid


def test_non_windows_platform_returns_no_dialogs(monkeypatch) -> None:
    monkeypatch.setattr(dialogs, "_IS_WINDOWS", False)
    assert dialogs.find_cst_dialogs() == []
    assert dialogs.dismiss_cst_dialogs() == []
    assert dialogs.is_supported() is False


def test_watcher_lifecycle(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(dialogs, "_state_dir", lambda: tmp_path)
    spawned: list[list[str]] = []

    def fake_popen(command, **kwargs):
        spawned.append(list(command))
        return FakeProcess(4321)

    monkeypatch.setattr(dialogs.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(dialogs, "pid_alive", lambda pid: pid == 4321)
    terminated: list[int] = []
    monkeypatch.setattr(
        dialogs, "_terminate_process", lambda pid: terminated.append(pid) or True
    )

    assert dialogs.watcher_status()["running"] is False

    started = dialogs.start_watcher(0.25)
    assert started["started"] is True
    assert started["already_running"] is False
    assert started["pid"] == 4321
    assert started["poll_interval"] == 0.25
    assert len(spawned) == 1
    command = spawned[0]
    assert command[1:4] == ["-m", "cst_studio_cli.engine.core.dialogs", "0.25"]
    log_path = Path(started["log_path"])
    assert log_path == tmp_path / "dialogs_watcher.log"
    assert (tmp_path / "dialogs_watcher.json").is_file()
    assert dialogs.watcher_status()["running"] is True

    again = dialogs.start_watcher(0.25)
    assert again["started"] is False
    assert again["already_running"] is True
    assert len(spawned) == 1

    entries = [
        {"title": "CST Error", "texts": ["msg"], "action": "clicked_ok", "timestamp": 1.0},
        {"title": "CST Warning", "texts": [], "action": "closed", "timestamp": 2.0},
    ]
    log_path.write_text(
        "\n".join(json.dumps(entry) for entry in entries) + "\nnot json\n",
        encoding="utf-8",
    )
    stopped = dialogs.stop_watcher()
    assert stopped["stopped"] is True
    assert stopped["was_running"] is True
    assert stopped["pid"] == 4321
    assert stopped["dismissed_count"] == 2
    assert [entry["title"] for entry in stopped["log"]] == ["CST Error", "CST Warning"]
    assert terminated == [4321]
    assert not (tmp_path / "dialogs_watcher.json").exists()
    assert not log_path.exists()

    empty = dialogs.stop_watcher()
    assert empty == {
        "stopped": False,
        "was_running": False,
        "pid": None,
        "dismissed_count": 0,
        "log": [],
    }
    with pytest.raises(ValueError):
        dialogs.start_watcher(0)


def test_watcher_daemon_logs_dismissed_dialogs(monkeypatch, tmp_path: Path) -> None:
    calls = {"count": 0}

    def fake_dismiss():
        calls["count"] += 1
        if calls["count"] == 1:
            return [{"title": "CST Error", "action": "clicked_ok"}]
        raise KeyboardInterrupt

    monkeypatch.setattr(dialogs, "dismiss_cst_dialogs", fake_dismiss)
    log_path = tmp_path / "daemon.log"
    with pytest.raises(KeyboardInterrupt):
        dialogs.run_watcher_daemon(0.01, log_path)
    lines = log_path.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    record = json.loads(lines[0])
    assert record["title"] == "CST Error"
    assert "timestamp" in record
