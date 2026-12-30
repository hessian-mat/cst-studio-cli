from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import pytest
from pydantic import ValidationError

from cst_studio_cli.engine.tools.registry import ToolContext, get_tool
from cst_studio_cli.engine.vba import VbaExecutionError, validate_vba_input


@dataclass
class FakeResult:
    label: str | None = None
    entrypoint: str = "fake"


class FakeExecutor:
    def __init__(
        self,
        query_rows: list[str] | None = None,
        timeout_codes: tuple[str, ...] = (),
    ) -> None:
        self.history: list[tuple[str, str]] = []
        self.immediate: list[str] = []
        self.immediate_kwargs: list[dict[str, Any]] = []
        self.queries: list[str] = []
        self.query_rows = list(query_rows or [])
        self.timeout_codes = timeout_codes

    def add_history(self, code: str, *, label=None, timeout=None, validate: bool = True) -> FakeResult:
        self.history.append((label or "", code))
        return FakeResult(label=label or "cst_cli_1", entrypoint="fake.add_history")

    def execute_now(self, code: str, **kwargs: Any) -> FakeResult:
        self.immediate.append(code)
        self.immediate_kwargs.append(kwargs)
        if any(marker in code for marker in self.timeout_codes):
            raise VbaExecutionError("timeout", timed_out=True)
        return FakeResult(entrypoint="fake.execute_now")

    def query(self, code: str, **_kwargs: Any) -> list[str]:
        self.queries.append(code)
        return list(self.query_rows)


class FakeModeler:
    def __init__(self, running: bool = False, responses: list[bool] | None = None) -> None:
        self.running = running
        self.responses = list(responses or [])
        self.calls: list[str] = []

    def is_solver_running(self) -> bool:
        self.calls.append("status")
        if self.responses:
            return self.responses.pop(0)
        return self.running


class SweepProject:
    def __init__(
        self, running: bool = False, responses: list[bool] | None = None
    ) -> None:
        self.modeler = FakeModeler(running=running, responses=responses)


def run_tool(
    name: str,
    payload: dict,
    *,
    project: Any = None,
    executor: FakeExecutor | None = None,
    query_rows: list[str] | None = None,
):
    tool_def = get_tool(name)
    args = tool_def.input_model.model_validate(payload)
    ex = executor or FakeExecutor(query_rows=query_rows)
    ctx = ToolContext(project=project, executor=ex)
    result = tool_def.handler(args, ctx)
    for code in ex.immediate:
        validate_vba_input(code)
    return result, ex


BASE = {"project_path": "demo.cst"}
SWEEP = {"project_path": "demo.cst", "name": "R", "start": 0.1, "stop": 0.5, "steps": 5}
NO_RESULTS = ["done"]
WITH_RESULTS = ["item\tS-Parameters", "done"]


def test_sweep_tools_are_registered() -> None:
    assert get_tool("simulation sweep set").path == ("simulation", "sweep", "set")
    assert get_tool("simulation sweep start").path == ("simulation", "sweep", "start")
    assert get_tool("simulation-sweep-set").name == "simulation-sweep-set"


def test_sweep_set_builds_parameter_sweep_vba_and_detects_solver() -> None:
    result, ex = run_tool(
        "simulation sweep set",
        SWEEP,
        project=SweepProject(),
        query_rows=["solver_type\tHF Frequency Domain"],
    )
    assert result["configured"] is True
    assert result["parameter"] == "R"
    assert result["sequence"] == "cst_cli_R"
    assert result["simulation_type"] == "frequency-domain"
    assert result["simulation_type_detected"] is True
    assert result["entrypoint"] == "fake.execute_now"
    assert ex.history == []
    assert len(ex.immediate) == 1
    assert ex.immediate[0] == (
        "With ParameterSweep\n"
        '  .SetSimulationType "Frequency"\n'
        "  .DeleteAllSequences\n"
        '  .AddSequence "cst_cli_R"\n'
        '  .AddParameter_Samples "cst_cli_R", "R", 0.1, 0.5, 5, False\n'
        "End With"
    )


def test_sweep_set_without_detection_defaults_to_transient_and_keeps_other_sequences() -> None:
    result, ex = run_tool(
        "simulation sweep set",
        {
            **SWEEP,
            "start": -20,
            "stop": 10,
            "steps": 4,
            "clear_existing": False,
        },
        project=SweepProject(),
    )
    assert result["simulation_type"] == "transient"
    assert result["simulation_type_detected"] is False
    assert result["clear_existing"] is False
    assert ex.immediate[0] == (
        "With ParameterSweep\n"
        '  .SetSimulationType "Transient"\n'
        "  On Error Resume Next\n"
        '  .DeleteSequence "cst_cli_R"\n'
        "  On Error GoTo 0\n"
        '  .AddSequence "cst_cli_R"\n'
        '  .AddParameter_Samples "cst_cli_R", "R", -20, 10, 4, False\n'
        "End With"
    )


def test_sweep_set_accepts_explicit_simulation_type() -> None:
    result, ex = run_tool(
        "simulation sweep set",
        {**SWEEP, "simulation_type": "eigenmode"},
        project=SweepProject(),
        query_rows=["solver_type\tHF Time Domain"],
    )
    assert result["simulation_type"] == "eigenmode"
    assert result["simulation_type_detected"] is False
    assert '.SetSimulationType "Eigenmode"' in ex.immediate[0]


def test_sweep_set_validates_inputs() -> None:
    model = get_tool("simulation sweep set").input_model
    with pytest.raises(ValidationError, match="steps"):
        model.model_validate({**SWEEP, "steps": 1})
    with pytest.raises(ValidationError, match="start and stop must differ"):
        model.model_validate({**SWEEP, "start": 0.2, "stop": 0.2})
    with pytest.raises(ValidationError):
        model.model_validate({**SWEEP, "name": "R; Kill"})


def test_sweep_start_refuses_when_results_exist() -> None:
    with pytest.raises(RuntimeError, match="already has simulation results"):
        run_tool(
            "simulation sweep start",
            BASE,
            project=SweepProject(),
            query_rows=WITH_RESULTS,
        )
    # The probe ran, but the sweep was not started.
    project = SweepProject(running=False)
    ex = FakeExecutor(query_rows=WITH_RESULTS)
    with pytest.raises(RuntimeError, match="result clear"):
        run_tool("simulation sweep start", BASE, project=project, executor=ex)
    assert ex.immediate == []


def test_sweep_start_clears_results_when_requested() -> None:
    project = SweepProject(running=False)
    ex = FakeExecutor(query_rows=WITH_RESULTS)
    result, _ = run_tool(
        "simulation sweep start",
        {**BASE, "clear_results": True},
        project=project,
        executor=ex,
    )
    assert result["started"] is True
    assert result["completed"] is True
    assert result["running"] is False
    assert result["cleared_results"] is True
    assert ex.immediate == ["DeleteResults", "ParameterSweep.Start"]


def test_sweep_start_ignores_material_curves_and_handles_rejected_results() -> None:
    project = SweepProject(running=False)
    ex = FakeExecutor(query_rows=["item\tMaterials", "done"])
    result, _ = run_tool("simulation sweep start", BASE, project=project, executor=ex)
    assert result["completed"] is True
    assert result["cleared_results"] is False
    assert ex.immediate == ["ParameterSweep.Start"]

    project = SweepProject(running=False)
    ex = FakeExecutor(query_rows=[])
    with pytest.raises(RuntimeError, match="could not determine"):
        run_tool("simulation sweep start", BASE, project=project, executor=ex)
    assert ex.immediate == []


def test_sweep_start_reports_started_when_start_call_times_out_while_solver_runs() -> None:
    project = SweepProject(responses=[False, True])
    ex = FakeExecutor(query_rows=NO_RESULTS, timeout_codes=("ParameterSweep.Start",))
    result, _ = run_tool(
        "simulation sweep start",
        {**BASE, "timeout_seconds": 2.0},
        project=project,
        executor=ex,
    )
    assert result["started"] is True
    assert result["running"] is True
    assert result["completed"] is False
    assert result["cleared_results"] is False
    assert "simulation wait" in result["message"]
    assert ex.immediate_kwargs[-1]["timeout"] == 2.0


def test_sweep_start_reraises_timeout_when_no_solver_is_running() -> None:
    project = SweepProject(running=False)
    ex = FakeExecutor(query_rows=NO_RESULTS, timeout_codes=("ParameterSweep.Start",))
    with pytest.raises(VbaExecutionError):
        run_tool("simulation sweep start", BASE, project=project, executor=ex)


def test_sweep_start_refuses_when_a_solver_is_already_running() -> None:
    project = SweepProject(running=True)
    ex = FakeExecutor(query_rows=NO_RESULTS)
    with pytest.raises(RuntimeError, match="already running"):
        run_tool("simulation sweep start", BASE, project=project, executor=ex)
    assert ex.queries == []
    assert ex.immediate == []
