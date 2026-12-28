from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from cst_studio_cli.engine.core import simulation as simulation_core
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


SAMPLE_LOG = (
    "2026-12-28 01:31:19   In order to get an optimal performance, hyperthreading is ignored\n"
    "                      --------------------------------------------------------------\n"
    "2026-12-28 01:31:20   Solver started at: 2026-12-28 01:31:20 +0800\n"
    "2026-12-28 01:31:20     Calculation 1 of 1 (Frequency: 6.5 GHz)\n"
    "2026-12-28 01:31:21   Adaptive mesh refinement pass 1\n"
    "                        Number of mesh cells     :\t8729\n"
    "2026-12-28 01:31:26     Delta calculation        \n"
    "2026-12-28 01:31:26     All S-Parameters         :\t0.0724517\n"
    "2026-12-28 01:31:27   Adaptive mesh refinement pass 2\n"
    "                        Number of mesh cells     :\t12906\n"
    "2026-12-28 01:31:29     Delta calculation        \n"
    "2026-12-28 01:31:29     All S-Parameters         :\t0.0336\n"
    "2026-12-28 01:32:08     Calculation 2 of max. 302 (Frequency: 3.5 GHz)\n"
    "2026-12-28 01:33:00   Running postprocessing.\n"
    "2026-12-28 01:34:44   Postprocessing finished.\n"
    "------------------------------------------------------------------------------\n"
)


def _write_log(root: Path, text: str) -> str:
    root.mkdir(parents=True, exist_ok=True)
    project = root / "demo.cst"
    project.write_text("", encoding="utf-8")
    log_dir = root / "demo" / "Result"
    log_dir.mkdir(parents=True, exist_ok=True)
    (log_dir / "Model.log").write_text(text, encoding="utf-8")
    return str(project)


def test_solver_progress_parser(tmp_path: Path) -> None:
    project_path = _write_log(tmp_path / "full", SAMPLE_LOG)
    progress = simulation_core.read_solver_progress(project_path)
    assert progress["log_found"] is True
    assert progress["phase"] == "finished"
    assert progress["adaptive"] == {"pass": 2, "mesh_cells": 12906, "delta_s": 0.0336}
    assert progress["progress"] == {
        "calculation": 2,
        "total": 302,
        "frequency_ghz": 3.5,
    }
    assert progress["last_log_line"] == "2026-12-28 01:34:44   Postprocessing finished."
    assert progress["log_updated_seconds_ago"] >= 0

    missing = simulation_core.read_solver_progress(str(tmp_path / "nope.cst"))
    assert missing["log_found"] is False
    assert missing["phase"] == "unknown"


def test_solver_progress_phases(tmp_path: Path) -> None:
    lines = SAMPLE_LOG.splitlines()
    adaptive = "\n".join(lines[:12]) + "\n"
    progress = simulation_core.read_solver_progress(_write_log(tmp_path / "adaptive", adaptive))
    assert progress["phase"] == "adaptive_meshing"
    assert progress["adaptive"]["pass"] == 2
    assert progress["progress"] == {
        "calculation": 1,
        "total": 1,
        "frequency_ghz": 6.5,
    }

    sweep = "\n".join(lines[:13]) + "\n"
    progress = simulation_core.read_solver_progress(_write_log(tmp_path / "sweep", sweep))
    assert progress["phase"] == "frequency_sweep"

    started = "\n".join(lines[:3]) + "\n"
    progress = simulation_core.read_solver_progress(_write_log(tmp_path / "started", started))
    assert progress["phase"] == "started"

    failure = "2026-12-28 01:31:20   Solver started at: x\n2026-12-28 01:31:21   *** Error ***\n2026-12-28 01:31:21   Not enough memory.\n"
    progress = simulation_core.read_solver_progress(_write_log(tmp_path / "error", failure))
    assert progress["phase"] == "error"
    assert progress["last_log_line"].endswith("Not enough memory.")

    finished = "2026-12-28 01:31:20   Solver started at: x\n2026-12-28 01:31:21   Solver finished at: y\n"
    progress = simulation_core.read_solver_progress(_write_log(tmp_path / "finished", finished))
    assert progress["phase"] == "finished"

    rerun = finished + "2026-12-28 01:32:20   Solver started at: z\n"
    progress = simulation_core.read_solver_progress(_write_log(tmp_path / "rerun", rerun))
    assert progress["phase"] == "started"


def test_simulation_status_details(tmp_path: Path) -> None:
    project_path = _write_log(tmp_path, SAMPLE_LOG)
    project = SimProject(running=False)
    result, _ = run_tool(
        "simulation status",
        {"project_path": project_path, "details": True},
        project=project,
    )
    assert result["running"] is False
    assert result["phase"] == "finished"
    assert result["adaptive"]["mesh_cells"] == 12906
    assert result["log_found"] is True

    plain, _ = run_tool("simulation status", {"project_path": project_path}, project=project)
    assert set(plain) == {"project_path", "running"}
