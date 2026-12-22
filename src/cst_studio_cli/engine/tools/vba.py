from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Literal

from pydantic import Field, field_validator

from .helper import execute_now, show_vba
from .registry import ProjectInput, ToolContext, ToolInput, tool

_VBA_REFERENCE_FILE = Path(__file__).resolve().parents[2] / "data" / "vba_reference.json"
_VBA_REFERENCE: dict[str, dict[str, dict[str, Any]]] | None = None
_NO_ARG_METHODS = frozenset(
    {
        "Reset", "Create", "Delete", "Start", "Execute", "Apply",
        "Update", "Write", "Read", "Export",
    }
)


def load_vba_reference() -> dict[str, dict[str, dict[str, Any]]]:
    global _VBA_REFERENCE
    if _VBA_REFERENCE is not None:
        return _VBA_REFERENCE
    raw: dict[str, Any] = {}
    if _VBA_REFERENCE_FILE.is_file():
        raw = json.loads(_VBA_REFERENCE_FILE.read_text(encoding="utf-8"))
    objects = raw.get("objects", raw)
    grouped: dict[str, dict[str, dict[str, Any]]] = {}
    if isinstance(objects, dict):
        for object_name, object_data in objects.items():
            if not isinstance(object_data, dict):
                continue
            category = str(object_data.get("category", "other"))
            grouped.setdefault(category, {})[object_name] = object_data
    _VBA_REFERENCE = grouped
    return grouped


def find_vba_object(
    object_name: str,
) -> tuple[str, str, dict[str, Any]] | None:
    reference = load_vba_reference()
    for category, objects in reference.items():
        if object_name in objects:
            return category, object_name, objects[object_name]
    lowered = object_name.lower()
    for category, objects in reference.items():
        for name, data in objects.items():
            if name.lower() == lowered:
                return category, name, data
    return None


def build_usage_example(object_name: str, methods: list[Any]) -> str:
    if not methods:
        return ""
    lines = [f"With {object_name}"]
    for method in methods[:5]:
        if isinstance(method, dict):
            name = str(method.get("name", ""))
            has_args = bool(method.get("args"))
        else:
            name = str(method)
            has_args = name not in _NO_ARG_METHODS
        if not name:
            continue
        if name in _NO_ARG_METHODS or not has_args:
            lines.append(f"  .{name}")
        else:
            lines.append(f'  .{name} "value"')
    if len(methods) > 5:
        lines.append(f"  ' ... and {len(methods) - 5} more methods")
    lines.append("End With")
    return "\n".join(lines)


class VbaExecuteInput(ProjectInput):
    code: str = Field(min_length=1, description="VBA code to execute (Sub Main wrapper optional).")
    validate: bool = Field(
        default=True,
        description="Block dangerous VBA patterns before executing.",
    )


class VbaAddHistoryInput(ProjectInput):
    code: str = Field(min_length=1, description="Raw VBA command to add to the history.")
    label: str | None = Field(default=None, description="Optional history label.")
    validate: bool = Field(
        default=True,
        description="Block dangerous VBA patterns before adding to history.",
    )


VbaCategory = Literal[
    "boundary",
    "excitation",
    "geometry",
    "interaction",
    "material",
    "mesh",
    "monitor",
    "optimization",
    "postprocessing",
    "settings",
    "solver",
]


class VbaObjectsInput(ToolInput):
    category: VbaCategory | None = Field(
        default=None, description="Optional object category filter."
    )

    @field_validator("category", mode="before")
    @classmethod
    def _validate_category(cls, value: Any) -> Any:
        if value is None:
            return value
        reference = load_vba_reference()
        if value not in reference:
            raise ValueError(
                f"Unknown category '{value}'; valid categories: "
                f"{', '.join(sorted(reference))}"
            )
        return value


@tool(
    path=("vba", "execute"),
    description="Execute VBA code in the active 3D project.",
)
def vba_execute(args: VbaExecuteInput, ctx: ToolContext) -> dict[str, Any]:
    result = execute_now(ctx, args.project_path, args.code, validate=args.validate)
    result["executed"] = True
    return result


@tool(
    path=("vba", "add-history"),
    description="Add a raw VBA command to the history of the active project",
)
def vba_add_history(args: VbaAddHistoryInput, ctx: ToolContext) -> dict[str, Any]:
    executor = ctx.require_executor()
    show_vba(ctx, args.code, label=args.label or "vba add-history")
    result = executor.add_history(
        args.code, label=args.label, validate=args.validate
    )
    return {
        "project_path": args.project_path,
        "steps": [
            {"history_name": result.label, "entrypoint": result.entrypoint}
        ],
    }


@tool(
    path=("vba", "objects"),
    description="List available CST VBA objects, optionally filtered by category.",
)
def vba_objects(args: VbaObjectsInput, ctx: ToolContext) -> dict[str, Any]:
    reference = load_vba_reference()
    if args.category:
        if args.category not in reference:
            raise ValueError(
                f"Unknown category '{args.category}'; valid categories: "
                f"{', '.join(sorted(reference))}"
            )
        objects = reference[args.category]
        return {
            "category": args.category,
            "count": len(objects),
            "objects": {
                name: data.get("description", "")
                for name, data in objects.items()
            },
        }
    return {
        "category": "all",
        "categories": {
            category: {
                name: data.get("description", "")
                for name, data in objects.items()
            }
            for category, objects in reference.items()
        },
    }


__all__ = [
    "VbaAddHistoryInput",
    "VbaExecuteInput",
    "VbaObjectsInput",
    "build_usage_example",
    "find_vba_object",
    "load_vba_reference",
    "vba_add_history",
    "vba_execute",
    "vba_objects",
]
