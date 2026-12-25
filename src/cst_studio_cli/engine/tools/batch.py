from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from pydantic import Field, ValidationError

from ...settings import default_project_path
from .registry import ProjectInput, ToolContext, ToolDef, ToolInput, get_tool, tool


class BatchInput(ToolInput):
    file_path: str = Field(min_length=1, description="Path to the UTF-8 JSON batch file.")


class BatchStep(ToolInput):
    tool: str = Field(min_length=1, description="Tool name or command path to run.")
    args: dict[str, Any] = Field(
        default_factory=dict,
        description="Arguments for the tool; same shape as an --args-file object.",
    )


class BatchJob(ToolInput):
    steps: list[BatchStep] = Field(min_length=1, description="Tool calls to run in order.")


def _load_steps(path_text: str) -> tuple[Path, list[BatchStep]]:
    path = Path(path_text).expanduser().resolve()
    if not path.is_file():
        raise FileNotFoundError(f"batch file not found: {path}")
    try:
        text = path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError) as exc:
        raise ValueError(f"batch file could not be read: {exc}") from exc
    try:
        payload = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"batch file is not valid JSON: {exc.msg}") from exc
    if isinstance(payload, list):
        payload = {"steps": payload}
    if not isinstance(payload, dict):
        raise ValueError("batch file must be a JSON object with 'steps' or a JSON array of steps")
    return path, BatchJob.model_validate(payload).steps


def _validation_message(exc: ValidationError) -> str:
    error = exc.errors(include_url=False)[0]
    field = ".".join(str(part) for part in error.get("loc", ()))
    message = str(error.get("msg", "invalid arguments"))
    return f"{field}: {message}" if field else message


def _plan_steps(steps: list[BatchStep]) -> list[tuple[ToolDef, ToolInput]]:
    planned: list[tuple[ToolDef, ToolInput]] = []
    for index, step in enumerate(steps, start=1):
        label = f"step {index} ({step.tool})"
        try:
            tool_def = get_tool(step.tool)
        except KeyError:
            raise ValueError(
                f"{label}: unknown tool; run `cst-cli tool list` to list tools"
            ) from None
        step_args = dict(step.args)
        if issubclass(tool_def.input_model, ProjectInput) and not step_args.get("project_path"):
            fallback = default_project_path()
            if fallback:
                step_args["project_path"] = fallback
        try:
            args = tool_def.input_model.model_validate(step_args)
        except ValidationError as exc:
            raise ValueError(f"{label}: {_validation_message(exc)}") from exc
        planned.append((tool_def, args))
    return planned


def _step_error(exc: Exception) -> dict[str, Any]:
    if isinstance(exc, ValidationError):
        return {"type": "invalid_argument", "message": _validation_message(exc)}
    if isinstance(exc, FileNotFoundError):
        return {"type": "file_not_found", "message": str(exc) or "file not found"}
    if isinstance(exc, (ValueError, TypeError, KeyError)):
        return {"type": "invalid_argument", "message": str(exc)}
    if isinstance(exc, (ImportError, ModuleNotFoundError)):
        return {"type": "dependency_unavailable", "message": str(exc)}
    if isinstance(exc, RuntimeError):
        message = str(exc)
        if "cst.interface" in message or "cst.results" in message:
            return {"type": "dependency_unavailable", "message": message}
        return {"type": "execution_failed", "message": message}
    return {
        "type": "execution_failed",
        "message": str(exc) or type(exc).__name__,
        "details": {"exception": type(exc).__name__},
    }


def run_batch_file(path_text: str, *, verbose: bool = False) -> dict[str, Any]:
    path, steps = _load_steps(path_text)
    planned = _plan_steps(steps)
    started = time.monotonic()
    records: list[dict[str, Any]] = []
    succeeded = 0
    failed = 0
    failure: tuple[int, str, str] | None = None

    for index, (tool_def, args) in enumerate(planned, start=1):
        command = " ".join(tool_def.path)
        step_started = time.monotonic()
        project_path = getattr(args, "project_path", None)
        ctx = ToolContext(
            project_path=project_path if isinstance(project_path, str) else None,
            verbose=verbose,
        )
        try:
            data = tool_def.handler(args, ctx)
        except Exception as exc:  # noqa: BLE001 - reported as the step's error
            failed += 1
            error = _step_error(exc)
            records.append(
                {
                    "step": index,
                    "tool": command,
                    "status": "error",
                    "elapsed_seconds": round(time.monotonic() - step_started, 3),
                    "error": error,
                }
            )
            failure = (index, command, error["message"])
            break
        succeeded += 1
        records.append(
            {
                "step": index,
                "tool": command,
                "status": "success",
                "elapsed_seconds": round(time.monotonic() - step_started, 3),
                "data": data,
            }
        )

    summary: dict[str, Any] = {
        "file": str(path),
        "total": len(planned),
        "succeeded": succeeded,
        "failed": failed,
        "elapsed_seconds": round(time.monotonic() - started, 3),
        "steps": records,
    }
    if failure is not None:
        index, command, message = failure
        return {
            "status": "error",
            "error": {
                "type": "execution_failed",
                "message": (f"step {index} of {len(planned)} ({command}) failed: {message}"),
                "details": summary,
            },
        }
    return summary


def plan_batch_file(path_text: str) -> dict[str, Any]:
    path, steps = _load_steps(path_text)
    planned = _plan_steps(steps)
    return {
        "file": str(path),
        "total": len(planned),
        "steps": [
            {
                "step": index,
                "tool": " ".join(tool_def.path),
                "status": "planned",
                "args": args.model_dump(mode="json"),
            }
            for index, (tool_def, args) in enumerate(planned, start=1)
        ],
    }


@tool(
    path=("batch",),
    description="Run the tool calls listed in a JSON batch file sequentially and report each step.",
    dry_run=lambda args: plan_batch_file(args.file_path),
)
def batch_run(args: BatchInput, ctx: ToolContext) -> dict[str, Any]:
    return run_batch_file(args.file_path, verbose=ctx.verbose)


__all__ = [
    "BatchInput",
    "BatchJob",
    "BatchStep",
    "batch_run",
    "plan_batch_file",
    "run_batch_file",
]
