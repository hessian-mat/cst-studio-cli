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
        self.immediate: list[str] = []
        self.immediate_kwargs: list[dict[str, Any]] = []
        self.queries: list[str] = []
        self.query_rows = list(query_rows or [])
        self.timeout_codes = timeout_codes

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

    def is_solver_running(self) -> bool:
        if self.responses:
            return self.responses.pop(0)
        return self.running


class OptProject:
    def __init__(self, running: bool = False, responses: list[bool] | None = None) -> None:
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
    ctx = ToolContext(project=project or OptProject(), executor=ex)
    result = tool_def.handler(args, ctx)
    for code in ex.immediate:
        validate_vba_input(code)
    return result, ex


BASE = {"project_path": "demo.cst"}
NO_RESULTS = ["done"]
WITH_RESULTS = ["item\tS-Parameters", "done"]

SINGLE = {
    **BASE,
    "parameters": [{"name": "L", "min": 8, "max": 12}],
    "goals": [{"result_path": "1D Results\\S-Parameters\\S1,1"}],
}


def test_optimize_tools_are_registered() -> None:
    assert get_tool("simulation optimize set").path == ("simulation", "optimize", "set")
    assert get_tool("simulation optimize start").path == ("simulation", "optimize", "start")
    assert get_tool("simulation-optimize-set").name == "simulation-optimize-set"


def test_optimize_set_builds_basic_optimizer_vba() -> None:
    result, ex = run_tool("simulation optimize set", SINGLE)
    assert result["configured"] is True
    assert result["method"] == "trust-region"
    assert result["max_evaluations"] == 100
    assert result["parameters"] == ["L"]
    assert result["goals"] == 1
    assert result["constraints"] == 0
    assert result["entrypoint"] == "fake.execute_now"
    assert ex.immediate[0] == (
        "With Optimizer\n"
        '  .SetOptimizerType "Trust_Region"\n'
        '  .SetUseMaxEval "True", "Trust_Region"\n'
        '  .SetMaxEval "100", "Trust_Region"\n'
        "  .InitParameterList\n"
        "  .ResetParameterList\n"
        "  .DeleteAllGoals\n"
        '  .StartActiveSolver "True"\n'
        '  .SelectParameter "L", "True"\n'
        '  .SetParameterMin "8"\n'
        '  .SetParameterMax "12"\n'
        '  .AddGoal "1DC Primary Result"\n'
        '  .SetGoal1DCResultName "1D Results\\S-Parameters\\S1,1"\n'
        '  .SetGoalScalarType "magdb20"\n'
        '  .SetGoalOperator "min"\n'
        '  .SetGoalWeight "1"\n'
        '  .SetGoalRangeType "total"\n'
        "End With"
    )


def test_optimize_set_supports_methods_weights_frequency_and_constraints() -> None:
    result, ex = run_tool(
        "simulation optimize set",
        {
            **BASE,
            "parameters": [
                {"name": "L", "min": 8, "max": 12},
                {"name": "W", "min": 4, "max": 8},
            ],
            "goals": [
                {
                    "result_path": "1D Results\\Efficiencies\\Tot. Efficiency [1]",
                    "type": "maximize",
                    "weight": 2,
                    "frequency_ghz": 2.4,
                },
                {
                    "result_path": "1D Results\\S-Parameters\\S1,1",
                    "type": "target",
                    "value": -15,
                },
            ],
            "constraints": [
                {
                    "result_path": "1D Results\\S-Parameters\\S2,1",
                    "operator": "<=",
                    "value": -20,
                    "frequency_ghz": 5.8,
                }
            ],
            "method": "cmaes",
            "max_evaluations": 250,
        },
    )
    code = ex.immediate[0]
    assert '  .SetOptimizerType "CMAES"' in code
    assert '  .SetUseMaxEval "True", "CMAES"' in code
    assert '  .SetMaxEval "250", "CMAES"' in code
    assert '  .SelectParameter "W", "True"' in code
    assert '  .SetParameterMin "4"' in code
    assert '  .SetParameterMax "8"' in code
    # Plain 1D result goal with single-frequency range and weight.
    assert '  .AddGoal "1D Primary Result"' in code
    assert '  .SetGoal1DResultName "1D Results\\Efficiencies\\Tot. Efficiency [1]"' in code
    assert '  .SetGoalOperator "max"' in code
    assert '  .SetGoalWeight "2"' in code
    assert '  .SetGoalRangeType "single"' in code
    assert '  .SetGoalRange "2.4", "2.4"' in code
    # Target goal carries SetGoalTarget.
    assert '  .SetGoalOperator "="' in code
    assert '  .SetGoalTarget "-15"' in code
    # Constraint <= maps to CST's "<" operator and keeps the target.
    assert '  .SetGoalOperator "<"' in code
    assert '  .SetGoalTarget "-20"' in code
    assert '  .SetGoalRange "5.8", "5.8"' in code
    assert result["goals"] == 2
    assert result["constraints"] == 1
    assert result["parameters"] == ["L", "W"]

    _, ex = run_tool(
        "simulation optimize set",
        {**SINGLE, "method": "nelder-mead", "max_evaluations": 50},
    )
    assert '  .SetOptimizerType "Nelder_Mead_Simplex"' in ex.immediate[0]
    assert '  .SetMaxEval "50", "Nelder_Mead_Simplex"' in ex.immediate[0]


def test_optimize_set_validates_inputs() -> None:
    model = get_tool("simulation optimize set").input_model
    with pytest.raises(ValidationError, match="min must be below max"):
        model.model_validate(
            {**SINGLE, "parameters": [{"name": "L", "min": 12, "max": 8}]}
        )
    with pytest.raises(ValidationError, match="requires value"):
        model.model_validate(
            {
                **SINGLE,
                "goals": [
                    {"result_path": "1D Results\\S-Parameters\\S1,1", "type": "target"}
                ],
            }
        )
    with pytest.raises(ValidationError):
        model.model_validate({**SINGLE, "max_evaluations": 1})
    with pytest.raises(ValidationError):
        model.model_validate({**SINGLE, "method": "annealing"})
    with pytest.raises(ValidationError):
        model.model_validate({**SINGLE, "goals": []})


def test_optimize_set_supports_iteration_capped_methods() -> None:
    result, ex = run_tool(
        "simulation optimize set",
        {
            **SINGLE,
            "method": "genetic",
            "max_iterations": 30,
            "population_size": 20,
            "use_interpolation": True,
            "initial_distribution": "latin-hypercube",
        },
    )
    assert ex.immediate[0].startswith(
        "With Optimizer\n"
        '  .SetOptimizerType "Genetic_Algorithm"\n'
        '  .SetMaxIt "30", "Genetic_Algorithm"\n'
        '  .SetGenerationSize "20", "Genetic_Algorithm"\n'
        '  .SetUseInterpolation "Second_Order", "Genetic_Algorithm"\n'
        '  .SetInitialDistribution "Latin_Hyper_Cube", "Genetic_Algorithm"\n'
        "  .InitParameterList\n"
    )
    assert result["max_iterations"] == 30
    assert result["population_size"] == 20
    assert result["use_interpolation"] is True
    assert result["initial_distribution"] == "latin-hypercube"
    assert "max_evaluations" not in result

    _, ex = run_tool(
        "simulation optimize set",
        {
            **SINGLE,
            "method": "particle-swarm",
            "max_iterations": 10,
            "population_size": 8,
        },
    )
    assert '  .SetOptimizerType "Particle_Swarm"' in ex.immediate[0]
    assert '  .SetMaxIt "10", "Particle_Swarm"' in ex.immediate[0]
    assert '  .SetGenerationSize "8", "Particle_Swarm"' in ex.immediate[0]


def test_optimize_set_supports_quasi_newton_and_powell() -> None:
    result, ex = run_tool(
        "simulation optimize set",
        {
            **BASE,
            "parameters": [
                {"name": "L", "min": 8, "max": 12},
                {"name": "W", "min": 4, "max": 8},
            ],
            "goals": [{"result_path": "1D Results\\S-Parameters\\S1,1"}],
            "method": "quasi-newton",
            "passes": 2,
            "anchors": 7,
        },
    )
    code = ex.immediate[0]
    assert '  .SetOptimizerType "Interpolated_NR_VariableMetric"' in code
    assert '  .SetNumRefinements "2"' in code
    assert code.count('  .SetParameterAnchors "7"') == 2
    assert (
        '  .SelectParameter "L", "True"\n'
        '  .SetParameterMin "8"\n'
        '  .SetParameterMax "12"\n'
        '  .SetParameterAnchors "7"'
    ) in code
    assert result["anchors"] == 7
    assert result["passes"] == 2

    result, ex = run_tool(
        "simulation optimize set", {**SINGLE, "method": "quasi-newton"}
    )
    assert result["anchors"] == 5
    assert result["passes"] == 1
    assert '  .SetNumRefinements "1"' in ex.immediate[0]
    assert ex.immediate[0].count('.SetParameterAnchors "5"') == 1

    result, ex = run_tool(
        "simulation optimize set",
        {**SINGLE, "method": "powell", "accuracy": 0.001},
    )
    code = ex.immediate[0]
    assert '  .SetOptimizerType "Classic_Powell"' in code
    assert '  .SetAccuracy "0.001"' in code
    assert result["accuracy"] == 0.001

    result, ex = run_tool("simulation optimize set", {**SINGLE, "method": "powell"})
    assert result["accuracy"] == 0.01
    assert '  .SetAccuracy "0.01"' in ex.immediate[0]


def test_optimize_set_rejects_budget_mismatches() -> None:
    model = get_tool("simulation optimize set").input_model
    with pytest.raises(ValidationError, match="requires max_iterations, population_size"):
        model.model_validate({**SINGLE, "method": "genetic"})
    with pytest.raises(ValidationError, match="requires population_size"):
        model.model_validate(
            {**SINGLE, "method": "particle-swarm", "max_iterations": 5}
        )
    with pytest.raises(ValidationError, match="max_evaluations not valid"):
        model.model_validate(
            {
                **SINGLE,
                "method": "genetic",
                "max_iterations": 5,
                "population_size": 4,
                "max_evaluations": 10,
            }
        )
    with pytest.raises(ValidationError, match="max_iterations not valid"):
        model.model_validate({**SINGLE, "max_iterations": 5})
    with pytest.raises(ValidationError, match="use_interpolation not valid"):
        model.model_validate({**SINGLE, "use_interpolation": True})
    with pytest.raises(ValidationError, match="initial_distribution not valid"):
        model.model_validate({**SINGLE, "initial_distribution": "cube"})
    with pytest.raises(ValidationError, match="passes not valid"):
        model.model_validate({**SINGLE, "passes": 2})
    with pytest.raises(ValidationError, match="accuracy not valid"):
        model.model_validate(
            {**SINGLE, "method": "quasi-newton", "accuracy": 0.01}
        )
    ok = model.model_validate(
        {**SINGLE, "method": "nelder-mead", "initial_distribution": "cube"}
    )
    assert ok.initial_distribution == "cube"
    with pytest.raises(ValidationError, match="multiple of 4"):
        model.model_validate(
            {**SINGLE, "method": "genetic", "max_iterations": 5, "population_size": 6}
        )
    with pytest.raises(ValidationError):
        model.model_validate(
            {**SINGLE, "method": "genetic", "max_iterations": 5, "population_size": 2}
        )
    ok = model.model_validate(
        {**SINGLE, "method": "particle-swarm", "max_iterations": 5, "population_size": 6}
    )
    assert ok.population_size == 6


def test_build_optimizer_vba_rejects_bad_method_budgets() -> None:
    from cst_studio_cli.engine.core import optimize as core

    parameters = [{"name": "L", "min": 1, "max": 2}]
    goals = [{"result_path": "1D Results\\S-Parameters\\S1,1", "type": "minimize"}]
    with pytest.raises(ValueError, match="requires max_iterations and population_size"):
        core.build_optimizer_vba(parameters, goals, method="genetic")
    with pytest.raises(ValueError, match="passes must be between 1 and 10"):
        core.build_optimizer_vba(parameters, goals, method="quasi-newton", passes=11)
    with pytest.raises(ValueError, match="not supported for method"):
        core.build_optimizer_vba(parameters, goals, method="powell", max_evaluations=10)
    with pytest.raises(ValueError, match="multiple of 4"):
        core.build_optimizer_vba(
            parameters, goals, method="genetic", max_iterations=2, population_size=6
        )
    with pytest.raises(ValueError, match="population_size must be at least 4"):
        core.build_optimizer_vba(
            parameters, goals, method="particle-swarm", max_iterations=2, population_size=2
        )
    with pytest.raises(ValueError, match="unsupported initial_distribution"):
        core.build_optimizer_vba(
            parameters, goals, method="genetic", max_iterations=2, population_size=4,
            initial_distribution="spiral",
        )


def test_optimize_start_refuses_when_results_exist() -> None:
    ex = FakeExecutor(query_rows=WITH_RESULTS)
    with pytest.raises(RuntimeError, match="result clear"):
        run_tool("simulation optimize start", BASE, executor=ex)
    assert ex.immediate == []

    project = OptProject()
    with pytest.raises(RuntimeError, match="already has simulation results"):
        run_tool("simulation optimize start", BASE, project=project, executor=FakeExecutor(query_rows=WITH_RESULTS))


def test_optimize_start_clears_results_when_requested() -> None:
    ex = FakeExecutor(query_rows=WITH_RESULTS)
    result, _ = run_tool(
        "simulation optimize start",
        {**BASE, "clear_results": True},
        executor=ex,
    )
    assert result["started"] is True
    assert result["completed"] is True
    assert result["running"] is False
    assert result["cleared_results"] is True
    assert ex.immediate == ["DeleteResults", "Optimizer.Start"]


def test_optimize_start_handles_started_timeout_and_reports_running() -> None:
    project = OptProject(responses=[False, True])
    ex = FakeExecutor(query_rows=NO_RESULTS, timeout_codes=("Optimizer.Start",))
    result, _ = run_tool(
        "simulation optimize start",
        {**BASE, "timeout_seconds": 2.0},
        project=project,
        executor=ex,
    )
    assert result["started"] is True
    assert result["running"] is True
    assert result["completed"] is False
    assert "simulation wait" in result["message"]
    assert ex.immediate_kwargs[-1]["timeout"] == 2.0

    # Timeout with no running solver is a real error.
    with pytest.raises(VbaExecutionError):
        run_tool(
            "simulation optimize start",
            BASE,
            project=OptProject(running=False),
            executor=FakeExecutor(query_rows=NO_RESULTS, timeout_codes=("Optimizer.Start",)),
        )


def test_optimize_start_refuses_when_solver_already_running() -> None:
    ex = FakeExecutor(query_rows=NO_RESULTS)
    with pytest.raises(RuntimeError, match="already running"):
        run_tool(
            "simulation optimize start",
            BASE,
            project=OptProject(running=True),
            executor=ex,
        )
    assert ex.queries == []
    assert ex.immediate == []
