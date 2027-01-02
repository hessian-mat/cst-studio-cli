from __future__ import annotations

import sys
import time
from typing import Any

from ..core import simulation as simulation_core
from ..vba import VbaExecutionError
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
    target: str = "mws",
) -> dict[str, Any]:
    show_vba(ctx, code, label="execute")
    result = ctx.require_executor(target=target).execute_now(code, validate=validate)
    return {"project_path": project_path, "entrypoint": result.entrypoint}


def query_kv_lines(fields: list[tuple[str, str]]) -> list[str]:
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


def validate_frequency_range(
    f_min: Any, f_max: Any, *, f_min_must_be_positive: bool = False
) -> None:
    try:
        low = float(f_min)
        high = float(f_max)
    except (TypeError, ValueError):
        return
    if high <= 0 or low < 0 or (f_min_must_be_positive and low == 0):
        rule = "> 0" if f_min_must_be_positive else ">= 0"
        raise ValueError(f"f_min must be {rule} and f_max must be > 0")
    if low >= high:
        raise ValueError(f"f_min ({f_min}) must be less than f_max ({f_max})")


def query_line(ctx: ToolContext, lines: list[str] | str) -> list[str]:
    code = "\n".join(lines) if not isinstance(lines, str) else lines
    return ctx.require_executor().query(code)


RESULT_FOLDERS: tuple[str, ...] = ("1D Results", "2D/3D Results", "Farfields")

NON_RESULT_ITEMS: frozenset[str] = frozenset({"Materials"})


def results_present(ctx: ToolContext) -> bool:
    lines = [
        "On Error Resume Next",
        "Dim cstResChild As String",
        "Dim cstResNext As String",
        "Dim cstResCount As Integer",
    ]
    for folder in RESULT_FOLDERS:
        lines += [
            'cstResChild = ""',
            f'cstResChild = Resulttree.GetFirstChildName("{folder}")',
            "cstResCount = 0",
            'Do While cstResChild <> "" And cstResCount < 50',
            '  Debug.Print "item" & vbTab & cstResChild',
            '  cstResNext = ""',
            "  cstResNext = Resulttree.GetNextItemName(cstResChild)",
            "  cstResChild = cstResNext",
            "  cstResCount = cstResCount + 1",
            "Loop",
        ]
    lines.append('Debug.Print "done"')
    rows = query_line(ctx, lines)
    done = False
    items: list[str] = []
    for row in rows:
        text = row.rstrip("\r")
        if text == "done":
            done = True
            continue
        key, sep, value = text.partition("\t")
        if sep and key == "item":
            items.append(value.strip())
    if not done:
        raise RuntimeError(
            "could not determine whether the project already has simulation results"
        )
    return any(item and item not in NON_RESULT_ITEMS for item in items)


def start_blocking(
    ctx: ToolContext,
    project: Any,
    code: str,
    *,
    timeout_seconds: float,
    running_message: str,
) -> dict[str, Any]:
    executor = ctx.require_executor()
    started_at = time.monotonic()
    try:
        executor.execute_now(code, validate=True, timeout=timeout_seconds)
    except VbaExecutionError as exc:
        if exc.timed_out and simulation_core.is_solver_running(project):
            return {
                "started": True,
                "completed": False,
                "running": True,
                "message": running_message,
            }
        raise
    running = simulation_core.is_solver_running(project)
    return {
        "started": True,
        "completed": not running,
        "running": running,
        "elapsed_seconds": round(time.monotonic() - started_at, 3),
    }


__all__ = [
    "NON_RESULT_ITEMS",
    "RESULT_FOLDERS",
    "add_history",
    "add_history_batch",
    "execute_now",
    "parse_kv_rows",
    "query_kv_lines",
    "query_line",
    "results_present",
    "show_vba",
    "start_blocking",
    "to_scaler",
    "validate_frequency_range",
]
