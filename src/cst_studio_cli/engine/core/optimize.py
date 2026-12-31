from __future__ import annotations

from typing import Any

from ..vba import vba_number, vba_string_literal

OPTIMIZER_METHODS: dict[str, str] = {
    "trust-region": "Trust_Region",
    "nelder-mead": "Nelder_Mead_Simplex",
    "cmaes": "CMAES",
    "genetic": "Genetic_Algorithm",
    "particle-swarm": "Particle_Swarm",
    "quasi-newton": "Interpolated_NR_VariableMetric",
    "powell": "Classic_Powell",
}

EVAL_CAPPED_METHODS: frozenset[str] = frozenset(
    {"trust-region", "nelder-mead", "cmaes"}
)
ITERATION_CAPPED_METHODS: frozenset[str] = frozenset({"genetic", "particle-swarm"})
INITIAL_DISTRIBUTION_METHODS: frozenset[str] = frozenset(
    {"genetic", "particle-swarm", "nelder-mead"}
)

INITIAL_DISTRIBUTIONS: dict[str, str] = {
    "uniform": "Uniform_Random_Numbers",
    "latin-hypercube": "Latin_Hyper_Cube",
    "noisy-latin-hypercube": "Noisy_Latin_Hyper_Cube",
    "cube": "Cube_Distribution",
}

GOAL_OPERATORS: dict[str, str] = {
    "minimize": "min",
    "maximize": "max",
    "target": "=",
}

CONSTRAINT_OPERATORS: dict[str, str] = {
    "<": "<",
    "<=": "<",
    ">": ">",
    ">=": ">",
    "=": "=",
}


def _goal_lines(goal: dict[str, Any], operator: str) -> list[str]:
    path = str(goal["result_path"])
    complex_result = "S-Parameters" in path
    lines = [
        "  .AddGoal "
        + vba_string_literal(
            "1DC Primary Result" if complex_result else "1D Primary Result",
            "goal_kind",
        ),
        f"  .{'SetGoal1DCResultName' if complex_result else 'SetGoal1DResultName'} "
        + vba_string_literal(path, "result_path"),
    ]
    if complex_result:
        lines.append('  .SetGoalScalarType "magdb20"')
    weight = vba_number(goal.get("weight", 1.0), "weight")
    lines += [
        "  .SetGoalOperator " + vba_string_literal(operator, "operator"),
        "  .SetGoalWeight " + vba_string_literal(weight, "weight"),
    ]
    if operator in ("<", ">", "="):
        value = goal.get("value")
        if value is None:
            value = goal.get("target_value", 0)
        lines.append(
            "  .SetGoalTarget "
            + vba_string_literal(vba_number(value, "value"), "value")
        )
    frequency = goal.get("frequency_ghz")
    if frequency is not None:
        text = vba_number(frequency, "frequency_ghz")
        lines += [
            '  .SetGoalRangeType "single"',
            (
                "  .SetGoalRange "
                f"{vba_string_literal(text, 'frequency_ghz')}, "
                f"{vba_string_literal(text, 'frequency_ghz')}"
            ),
        ]
    else:
        lines.append('  .SetGoalRangeType "total"')
    return lines


def _reject(method: str, **fields: Any) -> None:
    invalid = [name for name, value in fields.items() if value is not None]
    if invalid:
        raise ValueError(
            f"{', '.join(invalid)} not supported for method {method!r}"
        )


def build_optimizer_vba(
    parameters: list[dict[str, Any]],
    goals: list[dict[str, Any]],
    constraints: list[dict[str, Any]] = (),
    *,
    method: str = "trust-region",
    max_evaluations: int | None = None,
    max_iterations: int | None = None,
    population_size: int | None = None,
    passes: int | None = None,
    anchors: int | None = None,
    accuracy: float | None = None,
    use_interpolation: bool = False,
    initial_distribution: str | None = None,
) -> str:
    vba_method = OPTIMIZER_METHODS.get(method)
    if vba_method is None:
        raise ValueError(
            f"unsupported method {method!r}; expected one of {sorted(OPTIMIZER_METHODS)}"
        )
    if not parameters:
        raise ValueError("at least one parameter is required")
    if not goals:
        raise ValueError("at least one goal is required")
    method_literal = vba_string_literal(vba_method, "method")
    lines = [
        "With Optimizer",
        f"  .SetOptimizerType {method_literal}",
    ]
    anchor_count: int | None = None
    if method in EVAL_CAPPED_METHODS:
        _reject(
            method,
            max_iterations=max_iterations,
            population_size=population_size,
            passes=passes,
            anchors=anchors,
            accuracy=accuracy,
        )
        if use_interpolation:
            raise ValueError(f"use_interpolation not supported for method {method!r}")
        maximum = int(100 if max_evaluations is None else max_evaluations)
        if maximum < 2:
            raise ValueError("max_evaluations must be at least 2")
        lines += [
            f"  .SetUseMaxEval {vba_string_literal('True', 'use_max_eval')}, {method_literal}",
            "  .SetMaxEval "
            + vba_string_literal(str(maximum), "max_evaluations")
            + f", {method_literal}",
        ]
    elif method in ITERATION_CAPPED_METHODS:
        _reject(
            method,
            max_evaluations=max_evaluations,
            passes=passes,
            anchors=anchors,
            accuracy=accuracy,
        )
        if max_iterations is None or population_size is None:
            raise ValueError(
                f"method {method!r} requires max_iterations and population_size"
            )
        iterations = int(max_iterations)
        population = int(population_size)
        if iterations < 1:
            raise ValueError("max_iterations must be at least 1")
        if population < 4:
            raise ValueError("population_size must be at least 4")
        if method == "genetic" and population % 4:
            raise ValueError(
                "population_size must be a multiple of 4 for method 'genetic'"
            )
        lines += [
            "  .SetMaxIt "
            + vba_string_literal(str(iterations), "max_iterations")
            + f", {method_literal}",
            "  .SetGenerationSize "
            + vba_string_literal(str(population), "population_size")
            + f", {method_literal}",
        ]
        if use_interpolation:
            lines.append(
                "  .SetUseInterpolation "
                + vba_string_literal("Second_Order", "interpolation")
                + f", {method_literal}"
            )
    elif method == "quasi-newton":
        _reject(
            method,
            max_evaluations=max_evaluations,
            max_iterations=max_iterations,
            population_size=population_size,
            accuracy=accuracy,
        )
        if use_interpolation:
            raise ValueError(f"use_interpolation not supported for method {method!r}")
        if initial_distribution is not None:
            raise ValueError(
                f"initial_distribution not supported for method {method!r}"
            )
        anchor_count = int(5 if anchors is None else anchors)
        pass_count = int(1 if passes is None else passes)
        if anchor_count < 1:
            raise ValueError("anchors must be at least 1")
        if not 1 <= pass_count <= 10:
            raise ValueError("passes must be between 1 and 10")
        lines.append(
            "  .SetNumRefinements " + vba_string_literal(str(pass_count), "passes")
        )
    elif method == "powell":
        _reject(
            method,
            max_evaluations=max_evaluations,
            max_iterations=max_iterations,
            population_size=population_size,
            passes=passes,
            anchors=anchors,
        )
        if use_interpolation:
            raise ValueError(f"use_interpolation not supported for method {method!r}")
        if initial_distribution is not None:
            raise ValueError(
                f"initial_distribution not supported for method {method!r}"
            )
        stop_accuracy = float(0.01 if accuracy is None else accuracy)
        if stop_accuracy <= 0:
            raise ValueError("accuracy must be positive")
        lines.append(
            "  .SetAccuracy "
            + vba_string_literal(vba_number(stop_accuracy, "accuracy"), "accuracy")
        )

    if initial_distribution is not None:
        if method not in INITIAL_DISTRIBUTION_METHODS:
            raise ValueError(
                f"initial_distribution not supported for method {method!r}"
            )
        distribution = INITIAL_DISTRIBUTIONS.get(initial_distribution)
        if distribution is None:
            raise ValueError(
                f"unsupported initial_distribution {initial_distribution!r}; "
                f"expected one of {sorted(INITIAL_DISTRIBUTIONS)}"
            )
        lines.append(
            "  .SetInitialDistribution "
            + vba_string_literal(distribution, "initial_distribution")
            + f", {method_literal}"
        )

    lines += [
        "  .InitParameterList",
        "  .ResetParameterList",
        "  .DeleteAllGoals",
        '  .StartActiveSolver "True"',
    ]
    for parameter in parameters:
        name = vba_string_literal(str(parameter["name"]), "name")
        minimum = vba_number(parameter["min"], "min")
        maximum_value = vba_number(parameter["max"], "max")
        if float(parameter["min"]) >= float(parameter["max"]):
            raise ValueError(
                f"parameter {parameter['name']!r}: min must be below max"
            )
        lines += [
            f"  .SelectParameter {name}, {vba_string_literal('True', 'select')}",
            f"  .SetParameterMin {vba_string_literal(minimum, 'min')}",
            f"  .SetParameterMax {vba_string_literal(maximum_value, 'max')}",
        ]
        if anchor_count is not None:
            lines.append(
                "  .SetParameterAnchors "
                + vba_string_literal(str(anchor_count), "anchors")
            )
    for goal in goals:
        operator = GOAL_OPERATORS.get(str(goal.get("type", "minimize")))
        if operator is None:
            raise ValueError(
                f"unsupported goal type {goal.get('type')!r}; "
                f"expected one of {sorted(GOAL_OPERATORS)}"
            )
        lines += _goal_lines(goal, operator)
    for constraint in constraints:
        operator = CONSTRAINT_OPERATORS.get(str(constraint.get("operator")))
        if operator is None:
            raise ValueError(
                f"unsupported constraint operator {constraint.get('operator')!r}; "
                f"expected one of {sorted(CONSTRAINT_OPERATORS)}"
            )
        lines += _goal_lines(constraint, operator)
    lines.append("End With")
    return "\n".join(lines)


__all__ = [
    "CONSTRAINT_OPERATORS",
    "EVAL_CAPPED_METHODS",
    "GOAL_OPERATORS",
    "INITIAL_DISTRIBUTIONS",
    "INITIAL_DISTRIBUTION_METHODS",
    "ITERATION_CAPPED_METHODS",
    "OPTIMIZER_METHODS",
    "build_optimizer_vba",
]
