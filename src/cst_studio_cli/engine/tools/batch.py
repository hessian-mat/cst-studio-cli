from __future__ import annotations

import json
import os
import re
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from pydantic import Field, ValidationError, field_validator

from ...settings import default_project_path
from ..core import backup as backup_core
from ..core import cst as cst_core
from .registry import ProjectInput, ToolContext, ToolDef, ToolInput, get_tool, tool


class BatchInput(ToolInput):
    file_path: str = Field(min_length=1, description="Path to the UTF-8 JSON batch file.")
    no_backup: bool = Field(
        default=False,
        description="Skip the automatic pre-batch backup of every existing project the steps target.",
    )


class BatchStep(ToolInput):
    tool: str = Field(min_length=1, description="Tool name or command path to run.")
    args: dict[str, Any] = Field(
        default_factory=dict,
        description="Arguments for the tool; same shape as an --args-file object.",
    )


class BatchJob(ToolInput):
    env: dict[str, str] = Field(
        default_factory=dict,
        description=(
            "Environment variables applied while the batch is planned and run: a "
            "{name: value} object or a list of 'NAME=VALUE' strings."
        ),
    )
    steps: list[BatchStep] = Field(min_length=1, description="Tool calls to run in order.")

    @field_validator("env", mode="before")
    @classmethod
    def _normalize_env(cls, value: Any) -> Any:
        if value is None:
            return {}
        if isinstance(value, dict):
            return {str(name): item for name, item in value.items()}
        if isinstance(value, list):
            normalized: dict[str, str] = {}
            seen: set[str] = set()
            for index, item in enumerate(value, start=1):
                if not isinstance(item, str):
                    raise ValueError(
                        f"env entry {index} must be a 'NAME=VALUE' string"
                    )
                name, sep, val = item.partition("=")
                name = name.strip()
                if not sep or not name:
                    raise ValueError(
                        f"env entry {index} must be a 'NAME=VALUE' string"
                    )
                key = os.path.normcase(name)
                if key in seen:
                    raise ValueError(f"duplicate env name: {name}")
                seen.add(key)
                normalized[name] = val
            return normalized
        return value

    @field_validator("env")
    @classmethod
    def _validate_env(cls, env: dict[str, str]) -> dict[str, str]:
        seen: set[str] = set()
        for name in env:
            if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
                raise ValueError(f"invalid env name: {name!r}")
            key = os.path.normcase(name)
            if key in seen:
                raise ValueError(f"duplicate env name: {name}")
            seen.add(key)
        return env


@contextmanager
def _applied_env(env: dict[str, str]):
    previous: dict[str, str | None] = {}
    for name, value in env.items():
        key = os.path.normcase(name)
        if key not in previous:
            previous[key] = os.environ.get(name)
        os.environ[name] = value
    try:
        yield
    finally:
        for name in env:
            key = os.path.normcase(name)
            old = previous.get(key)
            if old is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = old


def _load_steps(
    path_text: str,
) -> tuple[Path, list[BatchStep], dict[str, str]]:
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
    job = BatchJob.model_validate(payload)
    return path, job.steps, job.env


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
        if tool_def.path == ("batch",):
            raise ValueError(
                f"{label}: batch cannot contain a batch step; "
                "flatten the steps into a single batch file"
            )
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


def planned_project_paths(planned: list[tuple[ToolDef, ToolInput]]) -> list[str]:
    paths: list[str] = []
    seen: set[str] = set()
    for _tool_def, args in planned:
        project_path = getattr(args, "project_path", None)
        if not isinstance(project_path, str) or not project_path:
            continue
        absolute = cst_core.abs_project_path(project_path)
        key = os.path.normcase(absolute)
        if key in seen:
            continue
        seen.add(key)
        paths.append(absolute)
    return paths


class _BackupFailed(Exception):
    def __init__(self, project_path: str, cause: Exception) -> None:
        super().__init__(str(cause))
        self.project_path = project_path
        self.cause = cause


def _backup_project(
    project_path: str, context: ToolContext | None
) -> dict[str, Any]:
    locks = cst_core.find_lock_files(project_path)
    saved = False
    if locks:
        if context is None:
            names = ", ".join(lock.as_posix() for lock in locks)
            raise RuntimeError(
                f"project is open (lock files: {names}); close it before backing up"
            )
        project = context.require_project(project_path)
        cst_core.save_project(project, project_path)
        saved = True
    record = backup_core.create_backup(project_path, label="pre-batch")
    record["saved_before_copy"] = saved
    return record


def create_pre_batch_backups(
    planned: list[tuple[ToolDef, ToolInput]],
    context: ToolContext | None = None,
) -> list[dict[str, Any]]:
    backups: list[dict[str, Any]] = []
    for project_path in planned_project_paths(planned):
        if not Path(project_path).is_file():
            continue
        try:
            backups.append(_backup_project(project_path, context))
        except Exception as exc:  # noqa: BLE001 - reported in the batch error envelope
            raise _BackupFailed(project_path, exc) from exc
    return backups


def _backup_failure_envelope(failure: _BackupFailed) -> dict[str, Any]:
    error = _step_error(failure.cause)
    return {
        "status": "error",
        "error": {
            "type": error["type"],
            "message": (
                f"pre-batch backup failed for {failure.project_path}: {error['message']}"
            ),
            "details": {"project_path": failure.project_path},
            "hint": "pass --no-backup to run the batch without a backup",
        },
    }


def _env_record(env: dict[str, str]) -> dict[str, str]:
    return dict(env)


def run_batch_file(
    path_text: str,
    *,
    verbose: bool = False,
    no_backup: bool = False,
    context: ToolContext | None = None,
) -> dict[str, Any]:
    path, steps, env = _load_steps(path_text)
    with _applied_env(env):
        return _run_batch(
            path,
            steps,
            env,
            verbose=verbose,
            no_backup=no_backup,
            context=context,
        )


def _run_batch(
    path: Path,
    steps: list[BatchStep],
    env: dict[str, str],
    *,
    verbose: bool,
    no_backup: bool,
    context: ToolContext | None,
) -> dict[str, Any]:
    planned = _plan_steps(steps)
    backups: list[dict[str, Any]] = []
    if not no_backup:
        try:
            backups = create_pre_batch_backups(planned, context)
        except _BackupFailed as failure:
            return _backup_failure_envelope(failure)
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
        "env": _env_record(env),
        "total": len(planned),
        "succeeded": succeeded,
        "failed": failed,
        "elapsed_seconds": round(time.monotonic() - started, 3),
        "backups": backups,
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


def plan_batch_file(path_text: str, *, no_backup: bool = False) -> dict[str, Any]:
    path, steps, env = _load_steps(path_text)
    with _applied_env(env):
        planned = _plan_steps(steps)
        backups: list[dict[str, Any]] = []
        if not no_backup:
            for project_path in planned_project_paths(planned):
                if Path(project_path).is_file():
                    backups.append(
                        backup_core.plan_backup(project_path, label="pre-batch")
                    )
    return {
        "file": str(path),
        "env": _env_record(env),
        "total": len(planned),
        "backups": backups,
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
    description="Run the tool calls listed in a JSON batch file sequentially.",
    dry_run=lambda args: plan_batch_file(args.file_path, no_backup=args.no_backup),
)
def batch_run(args: BatchInput, ctx: ToolContext) -> dict[str, Any]:
    return run_batch_file(
        args.file_path,
        verbose=ctx.verbose,
        no_backup=args.no_backup,
        context=ctx,
    )


__all__ = [
    "BatchInput",
    "BatchJob",
    "BatchStep",
    "batch_run",
    "plan_batch_file",
    "run_batch_file",
]
