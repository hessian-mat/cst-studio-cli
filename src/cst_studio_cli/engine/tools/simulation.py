from __future__ import annotations

import time
from typing import Any

from pydantic import Field

from ..core import simulation as simulation_core
from .registry import ProjectInput, ToolContext, tool


class SimulationStartInput(ProjectInput):
    pass


class SimulationStatusInput(ProjectInput):
    details: bool = Field(
        default=False,
        description="Include solver phase and progress from Result/Model.log.",
    )


class SimulationWaitInput(ProjectInput):
    timeout_seconds: float = Field(
        default=60.0, ge=0, description="Maximum time to wait for the solver to finish."
    )
    poll_interval_seconds: float = Field(
        default=0.5, gt=0, description="Polling interval while the solver runs."
    )


class SimulationPauseInput(ProjectInput):
    pass


class SimulationResumeInput(ProjectInput):
    pass


class SimulationStopInput(ProjectInput):
    pass


def _project(ctx: ToolContext) -> Any:
    return ctx.require_project()


@tool(
    path=("simulation", "start"),
    description="Start the CST solver asynchronously for the verified working project.",
)
def simulation_start(args: SimulationStartInput, ctx: ToolContext) -> dict[str, Any]:
    simulation_core.start_solver(_project(ctx))
    return {"project_path": args.project_path, "started": True}


@tool(
    path=("simulation", "status"),
    description="Check the running status of the CST solver for the project.",
)
def simulation_status(args: SimulationStatusInput, ctx: ToolContext) -> dict[str, Any]:
    running = simulation_core.is_solver_running(_project(ctx))
    payload: dict[str, Any] = {"project_path": args.project_path, "running": running}
    if args.details:
        payload.update(simulation_core.read_solver_progress(args.project_path))
    return payload


@tool(
    path=("simulation", "wait"),
    description="Poll simulation status until the solver finishes or the timeout expires.",
)
def simulation_wait(args: SimulationWaitInput, ctx: ToolContext) -> dict[str, Any]:
    project = _project(ctx)
    started = time.monotonic()
    deadline = started + args.timeout_seconds
    while True:
        if not simulation_core.is_solver_running(project):
            return {
                "project_path": args.project_path,
                "running": False,
                "finished": True,
                "waited_seconds": round(time.monotonic() - started, 3),
            }
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError(
                f"solver did not finish within {args.timeout_seconds} seconds"
            )
        time.sleep(min(args.poll_interval_seconds, remaining))


@tool(
    path=("simulation", "pause"),
    description="Pause the currently running CST solver.",
)
def simulation_pause(args: SimulationPauseInput, ctx: ToolContext) -> dict[str, Any]:
    simulation_core.pause_solver(_project(ctx))
    return {"project_path": args.project_path, "paused": True}


@tool(
    path=("simulation", "resume"),
    description="Resume a paused CST solver.",
)
def simulation_resume(args: SimulationResumeInput, ctx: ToolContext) -> dict[str, Any]:
    simulation_core.resume_solver(_project(ctx))
    return {"project_path": args.project_path, "resumed": True}


@tool(
    path=("simulation", "stop"),
    description="Stop the currently running CST solver.",
)
def simulation_stop(args: SimulationStopInput, ctx: ToolContext) -> dict[str, Any]:
    simulation_core.stop_solver(_project(ctx))
    return {"project_path": args.project_path, "stopped": True}


__all__ = [
    "SimulationPauseInput",
    "SimulationResumeInput",
    "SimulationStartInput",
    "SimulationStatusInput",
    "SimulationStopInput",
    "SimulationWaitInput",
    "simulation_pause",
    "simulation_resume",
    "simulation_start",
    "simulation_status",
    "simulation_stop",
    "simulation_wait",
]
