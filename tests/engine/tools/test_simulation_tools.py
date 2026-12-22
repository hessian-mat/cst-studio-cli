from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import pytest

from cst_studio_cli.engine.tools.registry import ToolContext, get_tool
from cst_studio_cli.engine.vba import validate_vba_input


@dataclass
class FakeResult:
    label: str | None = None
    entrypoint: str = "fake"


class FakeExecutor:
    def __init__(self, query_rows: list[str] | None = None) -> None:
        self.history: list[tuple[str, str]] = []
        self.immediate: list[str] = []
        self.queries: list[str] = []
        self.query_rows = list(query_rows or [])

    def add_history(self, code: str, *, label=None, timeout=None, validate: bool = True) -> FakeResult:
        self.history.append((label or "", code))
        return FakeResult(label=label or "cst_cli_1", entrypoint="fake.add_history")

    def execute_now(self, code: str, **_kwargs) -> FakeResult:
        self.immediate.append(code)
        return FakeResult(entrypoint="fake.execute_now")

    def query(self, code: str, **_kwargs) -> list[str]:
        self.queries.append(code)
        return list(self.query_rows)


class FakeSimModeler:
    def __init__(self, running: bool = True) -> None:
        self.calls: list[str] = []
        self.running = running

    def is_solver_running(self) -> bool:
        self.calls.append("status")
        return self.running

    def start_solver(self) -> None:
        self.calls.append("start")

    def pause_solver(self) -> None:
        self.calls.append("pause")

    def resume_solver(self) -> None:
        self.calls.append("resume")

    def abort_solver(self) -> None:
        self.calls.append("abort")


class SimProject:
    def __init__(self, running: bool = True) -> None:
        self.modeler = FakeSimModeler(running=running)


def run_tool(
    name: str,
    payload: dict,
    *,
    project: Any = None,
    environment: Any = None,
    executor: FakeExecutor | None = None,
    query_rows: list[str] | None = None,
):
    tool_def = get_tool(name)
    args = tool_def.input_model.model_validate(payload)
    ex = executor or FakeExecutor(query_rows=query_rows)
    ctx = ToolContext(project=project, executor=ex, environment=environment)
    result = tool_def.handler(args, ctx)
    for _, code in ex.history:
        validate_vba_input(code)
    return result, ex


BASE = {"project_path": "demo.cst"}


def test_simulation_tools() -> None:
    project = SimProject(running=True)
    result, _ = run_tool("simulation start", BASE, project=project)
    assert result == {"project_path": "demo.cst", "started": True}
    assert project.modeler.calls == ["start"]

    result, _ = run_tool("simulation status", BASE, project=project)
    assert result["running"] is True

    result, _ = run_tool("simulation pause", BASE, project=project)
    assert result["paused"] is True
    result, _ = run_tool("simulation resume", BASE, project=project)
    assert result["resumed"] is True
    result, _ = run_tool("simulation stop", BASE, project=project)
    assert result["stopped"] is True
    assert project.modeler.calls == ["start", "status", "pause", "resume", "abort"]

    finished = SimProject(running=False)
    result, _ = run_tool("simulation wait", BASE, project=finished)
    assert result["finished"] is True
    assert result["running"] is False
    assert result["waited_seconds"] >= 0

    running = SimProject(running=True)
    with pytest.raises(TimeoutError):
        run_tool(
            "simulation wait",
            {**BASE, "timeout_seconds": 0.02, "poll_interval_seconds": 0.005},
            project=running,
        )
    with pytest.raises(RuntimeError, match="no CST project"):
        run_tool("simulation status", BASE)
