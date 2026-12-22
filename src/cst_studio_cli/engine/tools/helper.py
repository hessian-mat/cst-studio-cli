from __future__ import annotations

import sys
from typing import Any

from .registry import ToolContext


def show_vba(ctx: ToolContext, code: str, label: str | None = None) -> None:
    if not getattr(ctx, "verbose", False):
        return
    if label:
        print(label, file=sys.stderr, flush=True)
    print(code.rstrip(), file=sys.stderr, flush=True)


def add_history_batch(
    ctx: ToolContext,
    project_path: str,
    steps: list[tuple[str, str]],
) -> dict[str, Any]:
    if not steps:
        raise ValueError("tool produced no VBA steps")
    executor = ctx.require_executor()
    executed: list[dict[str, Any]] = []
    for history_name, code in steps:
        show_vba(ctx, code, label=history_name)
        result = executor.add_history(code, label=history_name)
        executed.append(
            {"history_name": result.label, "entrypoint": result.entrypoint}
        )
    return {"project_path": project_path, "steps": executed}


def add_history(
    ctx: ToolContext,
    project_path: str,
    history_name: str,
    code: str,
) -> dict[str, Any]:
    return add_history_batch(ctx, project_path, [(history_name, code)])


def execute_now(
    ctx: ToolContext,
    project_path: str,
    code: str,
    *,
    validate: bool = True,
) -> dict[str, Any]:
    show_vba(ctx, code, label="execute")
    result = ctx.require_executor().execute_now(code, validate=validate)
    return {"project_path": project_path, "entrypoint": result.entrypoint}


def query_kv_lines(fields: list[tuple[str, str]]) -> list[str]:
    """Build VBA printing ``key<TAB>value`` per expression.

    Each expression is isolated with ``On Error Resume Next`` so one
    unavailable value does not abort the whole query.
    """
    lines = ["Dim cstQVal As String", "On Error Resume Next"]
    for key, expression in fields:
        lines += [
            "Err.Clear",
            f"cstQVal = CStr({expression})",
            "If Err.Number = 0 Then",
            f'  Debug.Print "{key}" & vbTab & cstQVal',
            "Else",
            f'  Debug.Print "{key}.error" & vbTab & Err.Description',
            "End If",
        ]
    return lines


def parse_kv_rows(rows: list[str]) -> tuple[dict[str, str], dict[str, str]]:
    values: dict[str, str] = {}
    errors: dict[str, str] = {}
    for row in rows:
        key, sep, value = row.rstrip("\r").partition("\t")
        if not sep:
            continue
        if key.endswith(".error"):
            errors[key[: -len(".error")]] = value
        else:
            values[key] = value
    return values, errors


def to_scaler(text: Any) -> Any:
    stripped = str(text).strip()
    try:
        return int(stripped)
    except ValueError:
        pass
    try:
        return float(stripped.replace(",", "."))
    except ValueError:
        return stripped


def query_line(ctx: ToolContext, lines: list[str] | str) -> list[str]:
    """Run a read-only query through the executor's query channel."""
    code = "\n".join(lines) if not isinstance(lines, str) else lines
    return ctx.require_executor().query(code)


__all__ = [
    "execute_now",
    "add_history_batch",
    "show_vba",
    "add_history",
    "to_scaler",
    "query_kv_lines",
    "parse_kv_rows",
    "query_line",
]
