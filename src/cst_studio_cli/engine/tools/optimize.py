from __future__ import annotations

from typing import Any, Literal

from pydantic import Field, model_validator

from ..core import simulation as simulation_core
from ..core import optimize as optimize_core
from .helper import execute_now, results_present, start_blocking
from .parameter import ParamName
from .registry import ProjectInput, ToolContext, ToolInput, tool

OptimizerMethod = Literal[
    "trust-region",
    "nelder-mead",
    "cmaes",
    "genetic",
    "particle-swarm",
    "quasi-newton",
    "powell",
]

InitialDistribution = Literal[
    "uniform", "latin-hypercube", "noisy-latin-hypercube", "cube"
]


class OptimizeParameterRange(ToolInput):
    name: ParamName = Field(description="Parameter name.")
    min: float = Field(description="Minimum value.")
    max: float = Field(description="Maximum value.")

    @model_validator(mode="after")
    def _check_bounds(self) -> "OptimizeParameterRange":
        if self.min >= self.max:
            raise ValueError("min must be below max")
        return self


class OptimizeGoal(ToolInput):
    result_path: str = Field(min_length=1, description="Result tree path.")
    type: Literal["minimize", "maximize", "target"] = Field(
        default="minimize", description="Goal type."
    )
    value: float | None = Field(default=None, description="Target value.")
    weight: float = Field(default=1.0, gt=0, description="Goal weight.")
    frequency_ghz: float | None = Field(
        default=None, gt=0, description="Single frequency in GHz."
    )

    @model_validator(mode="after")
    def _check_target(self) -> "OptimizeGoal":
        if self.type == "target" and self.value is None:
            raise ValueError("type 'target' requires value")
        return self


class OptimizeConstraint(ToolInput):
    result_path: str = Field(min_length=1, description="Result tree path.")
    operator: Literal["<", "<=", ">", ">=", "="] = Field(description="Constraint operator.")
    value: float = Field(description="Constraint value.")
    weight: float = Field(default=1.0, gt=0, description="Constraint weight.")
    frequency_ghz: float | None = Field(
        default=None, gt=0, description="Single frequency in GHz."
    )


class OptimizeSetInput(ProjectInput):
    parameters: list[OptimizeParameterRange] = Field(
        min_length=1, description="Parameters to vary."
    )
    goals: list[OptimizeGoal] = Field(min_length=1, description="Optimization goals.")
    constraints: list[OptimizeConstraint] = Field(
        default_factory=list, description="Optional constraints."
    )
    method: OptimizerMethod = Field(default="trust-region", description="Optimization method.")
    max_evaluations: int | None = Field(
        default=None, ge=2, description="Maximum solver evaluations."
    )
    max_iterations: int | None = Field(default=None, ge=1, description="Maximum iterations.")
    population_size: int | None = Field(default=None, ge=4, description="Population size.")
    passes: int | None = Field(default=None, ge=1, le=10, description="Quasi-Newton passes.")
    anchors: int | None = Field(default=None, ge=1, description="Samples per parameter.")
    accuracy: float | None = Field(default=None, gt=0, description="Stop accuracy.")
    use_interpolation: bool = Field(default=False, description="Use interpolation.")
    initial_distribution: InitialDistribution | None = Field(
        default=None, description="Initial distribution."
    )

    @model_validator(mode="after")
    def _check_method_options(self) -> "OptimizeSetInput":
        method = self.method
        budgets = {
            "max_evaluations": self.max_evaluations,
            "max_iterations": self.max_iterations,
            "population_size": self.population_size,
            "passes": self.passes,
            "anchors": self.anchors,
            "accuracy": self.accuracy,
        }
        if method in optimize_core.EVAL_CAPPED_METHODS:
            allowed = {"max_evaluations"}
        elif method in optimize_core.ITERATION_CAPPED_METHODS:
            allowed = {"max_iterations", "population_size"}
        elif method == "quasi-newton":
            allowed = {"passes", "anchors"}
        else:
            allowed = {"accuracy"}
        invalid = sorted(
            name
            for name, value in budgets.items()
            if value is not None and name not in allowed
        )
        if invalid:
            raise ValueError(
                f"{', '.join(invalid)} not valid for method {method!r}"
            )
        if method in optimize_core.ITERATION_CAPPED_METHODS:
            missing = [
                name
                for name in ("max_iterations", "population_size")
                if budgets[name] is None
            ]
            if missing:
                raise ValueError(
                    f"method {method!r} requires {', '.join(missing)}"
                )
            if (
                method == "genetic"
                and self.population_size is not None
                and self.population_size % 4
            ):
                raise ValueError(
                    "population_size must be a multiple of 4 for method 'genetic'"
                )
        if (
            self.use_interpolation
            and method not in optimize_core.ITERATION_CAPPED_METHODS
        ):
            raise ValueError(
                f"use_interpolation not valid for method {method!r}"
            )
        if (
            self.initial_distribution is not None
            and method not in optimize_core.INITIAL_DISTRIBUTION_METHODS
        ):
            raise ValueError(
                f"initial_distribution not valid for method {method!r}"
            )
        return self


class OptimizeStartInput(ProjectInput):
    timeout_seconds: float = Field(
        default=10.0, gt=0, description="Start timeout in seconds."
    )
    clear_results: bool = Field(
        default=False, description="Delete existing results before starting."
    )


@tool(
    path=("simulation", "optimize", "set"),
    description="Configure the CST optimizer.",
)
def simulation_optimize_set(
    args: OptimizeSetInput, ctx: ToolContext
) -> dict[str, Any]:
    code = optimize_core.build_optimizer_vba(
        [item.model_dump() for item in args.parameters],
        [item.model_dump() for item in args.goals],
        [item.model_dump() for item in args.constraints],
        method=args.method,
        max_evaluations=args.max_evaluations,
        max_iterations=args.max_iterations,
        population_size=args.population_size,
        passes=args.passes,
        anchors=args.anchors,
        accuracy=args.accuracy,
        use_interpolation=args.use_interpolation,
        initial_distribution=args.initial_distribution,
    )
    executed = execute_now(ctx, args.project_path, code, validate=True)
    result: dict[str, Any] = {
        "project_path": args.project_path,
        "method": args.method,
        "parameters": [item.name for item in args.parameters],
        "goals": len(args.goals),
        "constraints": len(args.constraints),
        "configured": True,
        "entrypoint": executed["entrypoint"],
    }
    if args.method in optimize_core.EVAL_CAPPED_METHODS:
        result["max_evaluations"] = (
            args.max_evaluations if args.max_evaluations is not None else 100
        )
    elif args.method in optimize_core.ITERATION_CAPPED_METHODS:
        result["max_iterations"] = args.max_iterations
        result["population_size"] = args.population_size
    elif args.method == "quasi-newton":
        result["anchors"] = args.anchors if args.anchors is not None else 5
        result["passes"] = args.passes if args.passes is not None else 1
    elif args.method == "powell":
        result["accuracy"] = args.accuracy if args.accuracy is not None else 0.01
    if args.use_interpolation:
        result["use_interpolation"] = True
    if args.initial_distribution is not None:
        result["initial_distribution"] = args.initial_distribution
    return result


@tool(
    path=("simulation", "optimize", "start"),
    description="Start the configured CST optimizer.",
)
def simulation_optimize_start(
    args: OptimizeStartInput, ctx: ToolContext
) -> dict[str, Any]:
    project = ctx.require_project()
    if simulation_core.is_solver_running(project):
        raise RuntimeError("a solver is already running for this project")
    cleared = False
    if results_present(ctx):
        if not args.clear_results:
            raise RuntimeError(
                "project already has simulation results; export what you need and run "
                "`cst-cli result clear` first, or pass --clear-results true"
            )
        execute_now(ctx, args.project_path, "DeleteResults", validate=True)
        cleared = True

    started = start_blocking(
        ctx,
        project,
        "Optimizer.Start",
        timeout_seconds=args.timeout_seconds,
        running_message=(
            "Optimizer is running inside CST; poll with `cst-cli simulation wait`, "
            "then read per-run results by run id."
        ),
    )
    return {
        "project_path": args.project_path,
        "cleared_results": cleared,
        **started,
    }


__all__ = [
    "InitialDistribution",
    "OptimizeConstraint",
    "OptimizeGoal",
    "OptimizeParameterRange",
    "OptimizeSetInput",
    "OptimizeStartInput",
    "OptimizerMethod",
    "simulation_optimize_set",
    "simulation_optimize_start",
]
