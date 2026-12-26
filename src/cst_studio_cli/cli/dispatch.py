from __future__ import annotations

import json
import sys
from contextvars import ContextVar
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from ..engine.tools.registry import ProjectInput, ToolContext, ToolDef
from ..settings import default_project_path
from . import params as params_mod
from .errors import CliError, ErrorType
from .output import failure, success

COMMON_KEYS = frozenset(
    {
        "cli_args_json",
        "cli_args_file",
        "cli_args_stdin",
        "cli_dry_run",
        "cli_format",
        "cli_json",
        "cli_verbose",
    }
)

_CLI_VERBOSE: ContextVar[bool] = ContextVar("cst_cli_verbose", default=False)


def set_verbose(flag: bool):
    return _CLI_VERBOSE.set(bool(flag))


def reset_verbose(token: Any) -> None:
    _CLI_VERBOSE.reset(token)


def _read_json_object(text: str, label: str) -> dict[str, Any]:
    try:
        payload = json.loads(text)
    except json.JSONDecodeError as exc:
        raise CliError(
            ErrorType.CST_INVALID_ARGUMENT, f"{label} is not valid JSON: {exc.msg}"
        ) from exc
    if not isinstance(payload, dict):
        raise CliError(ErrorType.CST_INVALID_ARGUMENT, f"{label} must contain a JSON object")
    return payload


def _load_args_file(path_text: str) -> dict[str, Any]:
    path = Path(path_text).expanduser()
    if not path.is_file():
        raise CliError(ErrorType.CST_FILE_NOT_FOUND, f"args file not found: {path}")
    try:
        text = path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError) as exc:
        raise CliError(
            ErrorType.CST_INVALID_ARGUMENT,
            f"args file could not be read: {exc}",
            details={"path": str(path)},
        ) from exc
    try:
        payload = json.loads(text)
    except json.JSONDecodeError as exc:
        raise CliError(
            ErrorType.CST_INVALID_ARGUMENT,
            f"args file is not valid JSON: {exc.msg}",
            details={"path": str(path)},
        ) from exc
    if not isinstance(payload, dict):
        raise CliError(
            ErrorType.CST_INVALID_ARGUMENT,
            "args file must contain a JSON object",
            details={"path": str(path)},
        )
    return payload


def _collect_args(tool_def: ToolDef, values: dict[str, Any]) -> dict[str, Any]:
    merged: dict[str, Any] = {}

    if values.get("cli_args_stdin"):
        raw = sys.stdin.read().strip()
        if raw:
            merged.update(_read_json_object(raw, "stdin"))

    if values.get("cli_args_json"):
        merged.update(_read_json_object(str(values["cli_args_json"]), "--args-json"))

    if values.get("cli_args_file"):
        merged.update(_load_args_file(str(values["cli_args_file"])))

    for name, field in tool_def.input_model.model_fields.items():
        if name not in values:
            continue
        raw_value = values[name]
        if raw_value is None:
            continue
        try:
            normalized = params_mod.normalize_direct_value(name, field, raw_value)
        except ValueError as exc:
            raise CliError(ErrorType.CST_INVALID_ARGUMENT, str(exc)) from exc
        if normalized is None:
            continue
        merged[name] = normalized

    # Only tools that require project_path inherit the default; tools with an optional
    # project_path (python, session status, material list/info) keep explicit opt-in.
    if issubclass(tool_def.input_model, ProjectInput) and not merged.get("project_path"):
        fallback = default_project_path()
        if fallback:
            merged["project_path"] = fallback
    return merged


def _validation_errors(exc: ValidationError) -> list[dict[str, str]]:
    problems: list[dict[str, str]] = []
    for error in exc.errors(include_url=False):
        location = ".".join(str(part) for part in error.get("loc", ()))
        problems.append(
            {
                "field": location,
                "message": str(error.get("msg", "")),
                "type": str(error.get("type", "")),
            }
        )
    return problems


def _validation_message(problems: list[dict[str, str]]) -> str:
    if not problems:
        return "invalid arguments"
    unknown = [p["field"] or "?" for p in problems if p["type"] == "extra_forbidden"]
    if not unknown:
        first = problems[0]
        label = first["field"] or "arguments"
        if len(problems) == 1:
            return f"{label}: {first['message']}"
        return f"{len(problems)} argument validation errors; first: {label}: {first['message']}"
    rest = [p for p in problems if p["type"] != "extra_forbidden"]
    noun = "unknown argument" if len(unknown) == 1 else "unknown arguments"
    message = f"{noun}: {', '.join(unknown)}"
    if not rest:
        return message
    first = rest[0]
    label = first["field"] or "arguments"
    if len(rest) == 1:
        return f"{message}; {label}: {first['message']}"
    return f"{message}; {len(rest)} other validation errors; first: {label}: {first['message']}"


def exception_envelope(exc: BaseException) -> dict[str, Any]:
    if isinstance(exc, CliError):
        return failure(exc.error_type, exc.message, details=exc.details, hint=exc.hint)
    if isinstance(exc, ValidationError):
        problems = _validation_errors(exc)
        return failure(
            ErrorType.CST_INVALID_ARGUMENT,
            _validation_message(problems),
            details={"errors": problems},
        )
    if isinstance(exc, FileNotFoundError):
        return failure(ErrorType.CST_FILE_NOT_FOUND, str(exc))
    if isinstance(exc, (ValueError, TypeError, KeyError)):
        return failure(ErrorType.CST_INVALID_ARGUMENT, str(exc))
    if isinstance(exc, (ImportError, ModuleNotFoundError)):
        return failure(
            ErrorType.CST_DEPENDENCY_UNAVAILABLE,
            str(exc),
            details={"exception": type(exc).__name__},
        )
    if isinstance(exc, RuntimeError):
        message = str(exc)
        if "cst.interface" in message or "cst.results" in message:
            return failure(
                ErrorType.CST_DEPENDENCY_UNAVAILABLE,
                message,
                details={"exception": type(exc).__name__},
            )
        return failure(
            ErrorType.CST_EXECUTION_FAILED,
            message,
            details={"exception": type(exc).__name__},
        )
    return failure(
        ErrorType.CST_EXECUTION_FAILED,
        str(exc) or type(exc).__name__,
        details={"exception": type(exc).__name__},
    )


def run_tool(tool_def: ToolDef, values: dict[str, Any]) -> dict[str, Any]:
    try:
        merged = _collect_args(tool_def, values)
        args = tool_def.input_model.model_validate(merged)
    except (CliError, ValidationError) as exc:
        return exception_envelope(exc)

    if values.get("cli_dry_run"):
        data: dict[str, Any] = {
            "dry_run": True,
            "args": args.model_dump(mode="json"),
        }
        if tool_def.dry_run is not None:
            try:
                data.update(tool_def.dry_run(args))
            except Exception as exc:  # noqa: BLE001 - reported as the tool's error
                return exception_envelope(exc)
        return success(data)

    project_path = getattr(args, "project_path", None)
    verbose = bool(values.get("cli_verbose")) or _CLI_VERBOSE.get()
    ctx = ToolContext(
        project_path=project_path if isinstance(project_path, str) else None,
        verbose=verbose,
    )
    try:
        data = tool_def.handler(args, ctx)
    except Exception as exc:  # noqa: BLE001 - handlers report errors as data
        return exception_envelope(exc)
    if isinstance(data, dict) and data.get("status") in ("success", "error"):
        # Handlers such as `batch` return a complete envelope so partial reports
        # can ride along in the error details.
        return data
    return success(data)


__all__ = [
    "COMMON_KEYS",
    "exception_envelope",
    "reset_verbose",
    "run_tool",
    "set_verbose",
]
