from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import Field, StringConstraints, model_validator

from ..core import simulation as simulation_core
from ..core import sweep as sweep_core
from .helper import (
    execute_now,
    parse_kv_rows,
    query_kv_lines,
    query_line,
    results_present,
    start_blocking,
)
from .registry import ProjectInput, ToolContext, tool

ParamName = Annotated[str, StringConstraints(pattern=r"^[A-Za-z_][A-Za-z0-9_]*$")]

SimulationType = Literal["transient", "frequency-domain", "eigenmode"]


class SweepSetInput(ProjectInput):
    name: ParamName = Field(description="Parameter name.")
    start: float = Field(description="Start value.")
    stop: float = Field(description="Stop value.")
    steps: int = Field(ge=2, description="Number of samples.")
    simulation_type: SimulationType | None = Field(
        default=None, description="Simulation type (default: active solver)."
    )
    clear_existing: bool = Field(
        default=True, description="Replace existing sweep sequences."
    )

    @model_validator(mode="after")
    def _check_range(self) -> "SweepSetInput":
        if self.start == self.stop:
            raise ValueError("start and stop must differ")
        return self


class SweepStartInput(ProjectInput):
    timeout_seconds: float = Field(
        default=10.0, gt=0, description="Start timeout in seconds."
    )
    clear_results: bool = Field(
        default=False, description="Delete existing results before starting."
    )


def _detect_simulation_type(ctx: ToolContext) -> str | None:
    try:
        rows = query_line(ctx, query_kv_lines([("solver_type", "GetSolverType()")]))
    except Exception:  # noqa: BLE001 - detection is best effort
        return None
    values, _errors = parse_kv_rows(rows)
    return sweep_core.sweep_type_for_solver(values.get("solver_type"))


@tool(
    path=("simulation", "sweep", "set"),
    description="Configure a parameter sweep.",
)
def simulation_sweep_set(args: SweepSetInput, ctx: ToolContext) -> dict[str, Any]:
    detected = _detect_simulation_type(ctx) if args.simulation_type is None else None
    simulation_type = args.simulation_type or detected or sweep_core.DEFAULT_SIMULATION_TYPE
    code = sweep_core.build_parameter_sweep_vba(
        parameter=args.name,
        start=args.start,
        stop=args.stop,
        steps=args.steps,
        simulation_type=simulation_type,
        clear_existing=args.clear_existing,
    )
    executed = execute_now(ctx, args.project_path, code, validate=True)
    return {
        "project_path": args.project_path,
        "parameter": args.name,
        "start": args.start,
        "stop": args.stop,
        "steps": args.steps,
        "simulation_type": simulation_type,
        "simulation_type_detected": bool(detected),
        "sequence": sweep_core.sequence_name(args.name),
        "clear_existing": args.clear_existing,
        "configured": True,
        "entrypoint": executed["entrypoint"],
    }


@tool(
    path=("simulation", "sweep", "start"),
    description="Start the configured parameter sweep.",
)
def simulation_sweep_start(args: SweepStartInput, ctx: ToolContext) -> dict[str, Any]:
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
        "ParameterSweep.Start",
        timeout_seconds=args.timeout_seconds,
        running_message=(
            "Parameter sweep is running inside CST; poll with `cst-cli simulation wait`, "
            "then read per-sample results by run id."
        ),
    )
    return {
        "project_path": args.project_path,
        "cleared_results": cleared,
        **started,
    }


__all__ = [
    "ParamName",
    "SimulationType",
    "SweepSetInput",
    "SweepStartInput",
    "simulation_sweep_set",
    "simulation_sweep_start",
]
