from __future__ import annotations

from typing import Any

from pydantic import Field

from ...vba import vba_escape
from .validation import add_validated_geometry
from ..registry import EntityRef, ProjectInput, ToolContext, tool


def boolean_line(operation: str, target: str, tool: str) -> str:
    return (
        f'Solid.{operation} "{vba_escape(target, "target")}", '
        f'"{vba_escape(tool, "tool")}"'
    )


class UnionInput(ProjectInput):
    target: EntityRef = Field(description="First solid reference 'component:solid'.")
    tool: EntityRef = Field(description="Second solid reference 'component:solid'.")


class SubtractInput(ProjectInput):
    target: EntityRef = Field(description="Solid to subtract from ('component:solid').")
    tool: EntityRef = Field(description="Solid to subtract ('component:solid').")


class IntersectInput(ProjectInput):
    target: EntityRef = Field(description="First solid reference 'component:solid'.")
    tool: EntityRef = Field(description="Second solid reference 'component:solid'.")


class InsertInput(ProjectInput):
    target: EntityRef = Field(description="Target solid reference 'component:solid'.")
    tool: EntityRef = Field(description="Solid to insert ('component:solid').")


@tool(
    path=("geometry", "union"),
    description="Unite two solids (boolean union).",
)
def union(args: UnionInput, ctx: ToolContext) -> dict[str, Any]:
    code = boolean_line("Add", args.target, args.tool)
    return add_validated_geometry(
        ctx,
        args.project_path,
        [(f"boolean add: {args.target} + {args.tool}", code)],
        refs=[args.target],
        check_intersections=True,
    )


@tool(
    path=("geometry", "subtract"),
    description="Subtract one solid from another (boolean difference).",
)
def subtract(args: SubtractInput, ctx: ToolContext) -> dict[str, Any]:
    code = boolean_line("Subtract", args.target, args.tool)
    return add_validated_geometry(
        ctx,
        args.project_path,
        [(f"boolean subtract: {args.target} - {args.tool}", code)],
        refs=[args.target],
        check_intersections=True,
    )


@tool(
    path=("geometry", "intersect"),
    description="Intersect two solids (boolean intersection).",
)
def intersect(args: IntersectInput, ctx: ToolContext) -> dict[str, Any]:
    code = boolean_line("Intersect", args.target, args.tool)
    return add_validated_geometry(
        ctx,
        args.project_path,
        [(f"boolean intersect: {args.target} & {args.tool}", code)],
        refs=[args.target],
        check_intersections=True,
    )


@tool(
    path=("geometry", "insert"),
    description="Insert one solid into another (boolean insert).",
)
def insert(args: InsertInput, ctx: ToolContext) -> dict[str, Any]:
    code = boolean_line("Insert", args.target, args.tool)
    return add_validated_geometry(
        ctx,
        args.project_path,
        [(f"boolean insert: {args.target} <- {args.tool}", code)],
        refs=[args.target],
        check_intersections=True,
    )


__all__ = [
    "InsertInput",
    "IntersectInput",
    "SubtractInput",
    "UnionInput",
    "boolean_line",
    "insert",
    "intersect",
    "subtract",
    "union",
]
