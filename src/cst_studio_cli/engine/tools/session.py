from __future__ import annotations

from typing import Any

from pydantic import Field

from ..core import cst as cst_core
from .registry import ProjectInput, ToolContext, ToolInput, tool


class SessionAttachInput(ProjectInput):
    pass


class SessionDetachInput(ProjectInput):
    save: bool = Field(default=False, description="Save the project before closing it.")
    wait_unlock: bool = Field(
        default=True, description="Wait until the project .lok lock files disappear."
    )
    timeout_seconds: float = Field(
        default=30.0, ge=0, description="Maximum time to wait for locks to clear."
    )
    poll_interval_seconds: float = Field(
        default=0.5, gt=0, description="Polling interval while waiting for locks."
    )


class SessionStatusInput(ToolInput):
    project_path: str | None = Field(
        default=None,
        description="Optional project path to report lock files and open state for.",
    )


@tool(
    path=("session", "attach"),
    description="Open a CST project through the central session manager and inspect the environment afterward.",
)
def session_attach(args: SessionAttachInput, ctx: ToolContext) -> dict[str, Any]:
    opened = cst_core.open_project(args.project_path, ctx.environment)
    inspection = cst_core.inspect_session(args.project_path, ctx.environment)
    return {**opened, "inspection": inspection}


@tool(
    path=("session", "detach"),
    description="Close the target CST project without quitting CST, optionally waiting for locks to clear.",
)
def session_detach(args: SessionDetachInput, ctx: ToolContext) -> dict[str, Any]:
    project = ctx.require_project(args.project_path)
    result = cst_core.close_project(project, save=args.save)
    result["project_path"] = cst_core.abs_project_path(args.project_path)
    if args.wait_unlock:
        result["unlock"] = cst_core.wait_project_unlocked(
            args.project_path,
            timeout_seconds=args.timeout_seconds,
            poll_interval_seconds=args.poll_interval_seconds,
        )
    return result


@tool(
    path=("session", "status"),
    description="Inspect processes, locks, open projects, and connection state for the active session.",
)
def session_status(args: SessionStatusInput, ctx: ToolContext) -> dict[str, Any]:
    return cst_core.inspect_session(args.project_path, ctx.environment)


__all__ = [
    "SessionAttachInput",
    "SessionDetachInput",
    "SessionStatusInput",
    "session_attach",
    "session_detach",
    "session_status",
]
