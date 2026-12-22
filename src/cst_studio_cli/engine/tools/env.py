from __future__ import annotations

from typing import Any

from pydantic import Field

from ..core import cst as cst_core
from ..core import dialogs as dialogs_core
from .registry import ToolContext, ToolInput, tool


class EnvListInput(ToolInput):
    pass


class EnvLaunchInput(ToolInput):
    options: list[str] = Field(
        default_factory=list,
        description="Extra options passed to the Design Environment launcher.",
    )


class EnvConnectInput(ToolInput):
    pid: int | None = Field(
        default=None,
        ge=1,
        description="PID of a running Design Environment (default: the first one).",
    )
    launch: bool = Field(
        default=False,
        description="Start a new Design Environment before connecting.",
    )


class EnvDialogsDismissInput(ToolInput):
    pass


class EnvDialogsWatchInput(ToolInput):
    poll_interval_seconds: float = Field(
        default=0.5, gt=0, description="Polling interval for dismissing dialogs."
    )


class EnvDialogsStopInput(ToolInput):
    pass


@tool(
    path=("env", "list"),
    description="List running CST Design Environments with their processes and open projects.",
)
def env_list(args: EnvListInput, ctx: ToolContext) -> dict[str, Any]:
    return cst_core.list_design_environments()


@tool(
    path=("env", "launch"),
    description="Start the CST Design Environment executable and return its PID and how it was started.",
)
def env_launch(args: EnvLaunchInput, ctx: ToolContext) -> dict[str, Any]:
    return cst_core.launch_design_environment(args.options)


@tool(
    path=("env", "connect"),
    description="Connect to a running CST Design Environment by PID (or the first one), optionally launching one first.",
)
def env_connect(args: EnvConnectInput, ctx: ToolContext) -> dict[str, Any]:
    return cst_core.connect_design_environment(pid=args.pid, launch=args.launch)


@tool(
    path=("env", "dialogs", "dismiss"),
    description="Dismiss visible blocking CST dialog windows and return their titles and text.",
)
def env_dialogs_dismiss(
    args: EnvDialogsDismissInput, ctx: ToolContext
) -> dict[str, Any]:
    dialogs = dialogs_core.dismiss_cst_dialogs()
    return {
        "count": len(dialogs),
        "dialogs": dialogs,
        "platform_supported": dialogs_core.is_supported(),
    }


@tool(
    path=("env", "dialogs", "watch"),
    description="Start the background watcher that dismisses CST dialogs as they appear.",
)
def env_dialogs_watch(
    args: EnvDialogsWatchInput, ctx: ToolContext
) -> dict[str, Any]:
    return dialogs_core.start_watcher(args.poll_interval_seconds)


@tool(
    path=("env", "dialogs", "stop"),
    description="Stop the dialog watcher and return the log of auto-dismissed dialogs.",
)
def env_dialogs_stop(
    args: EnvDialogsStopInput, ctx: ToolContext
) -> dict[str, Any]:
    return dialogs_core.stop_watcher()


__all__ = [
    "EnvConnectInput",
    "EnvDialogsDismissInput",
    "EnvDialogsStopInput",
    "EnvDialogsWatchInput",
    "EnvLaunchInput",
    "EnvListInput",
    "env_connect",
    "env_dialogs_dismiss",
    "env_dialogs_stop",
    "env_dialogs_watch",
    "env_launch",
    "env_list",
]
