from __future__ import annotations

from typing import Any

from pydantic import Field

from ...vba import vba_escape
from ..helper import add_history
from ..registry import EntityRef, ProjectInput, ToolContext, tool
from .validation import inspect_solids


class ListInput(ProjectInput):
    component: str | None = Field(
        default=None, description="Optional component filter (case-insensitive)."
    )
    include_details: bool = Field(
        default=False,
        description="Include solid/sheet type, volume, material and bounding box.",
    )


class DeleteInput(ProjectInput):
    solid: EntityRef = Field(description="Solid reference 'component:solid'.")


class RenameInput(ProjectInput):
    solid: EntityRef = Field(description="Existing entity reference.")
    new_name: EntityRef = Field(description="New entity reference.")


class SetColorInput(ProjectInput):
    solid: EntityRef = Field(description="Solid reference 'component:solid'.")
    use_individual_color: bool = Field(
        default=True, description="Enable individual display color."
    )
    color_r: float = Field(default=0.75, ge=0, le=1, description="Red component (0-1).")
    color_g: float = Field(default=0.75, ge=0, le=1, description="Green component (0-1).")
    color_b: float = Field(default=0.75, ge=0, le=1, description="Blue component (0-1).")


@tool(
    path=("geometry", "list"),
    description="List geometry entities from the verified working project.",
)
def list_entities(args: ListInput, ctx: ToolContext) -> dict[str, Any]:
    project = ctx.require_project(args.project_path)
    modeler = getattr(project, "modeler", None)
    get_tree_items = getattr(modeler, "get_tree_items", None)
    if not callable(get_tree_items):
        raise RuntimeError("project.modeler.get_tree_items is unavailable")
    all_items = [str(item) for item in get_tree_items()]
    separator = "\\"
    prefix = "Components" + separator
    entity_paths = [path for path in all_items if path.startswith(prefix)]
    entities: list[dict[str, str]] = []
    for path in entity_paths:
        parts = path.split(separator)
        if len(parts) < 3:
            continue
        component = parts[1]
        name = separator.join(parts[2:])
        if not args.component or component.lower() == args.component.lower():
            entities.append({"component": component, "name": name})
    result: dict[str, Any] = {
        "project_path": args.project_path,
        "component": args.component or None,
        "count": len(entities),
        "entities": entities,
        "tree_paths": entity_paths,
    }
    if args.include_details:
        report = inspect_solids(ctx, component=args.component)
        details = {item["ref"]: item for item in report["solids"]}
        for entity in entities:
            ref = f"{entity['component']}:{entity['name']}"
            item = details.get(ref)
            if item is not None:
                entity.update(
                    {
                        "kind": item["kind"],
                        "volume": item["volume"],
                        "material": item["material"],
                        "bbox": item["bbox"],
                    }
                )
                if item.get("issues"):
                    entity["issues"] = item["issues"]
        result["ok"] = report["ok"]
        if report["issues"]:
            result["issues"] = report["issues"]
    return result


@tool(
    path=("geometry", "delete"),
    description="Delete a geometry entity from the project.",
)
def delete(args: DeleteInput, ctx: ToolContext) -> dict[str, Any]:
    reference = args.solid
    code = f'Solid.Delete "{vba_escape(reference, "solid")}"'
    return add_history(
        ctx, args.project_path, f"delete entity: {reference}", code
    )


@tool(
    path=("geometry", "rename"),
    description="Rename a geometry entity.",
)
def rename(args: RenameInput, ctx: ToolContext) -> dict[str, Any]:
    code = (
        f'Solid.Rename "{vba_escape(args.solid, "solid")}", '
        f'"{vba_escape(args.new_name, "new_name")}"'
    )
    return add_history(
        ctx,
        args.project_path,
        f"rename: {args.solid} -> {args.new_name}",
        code,
    )


@tool(
    path=("geometry", "set-color"),
    description="Set the display color of a geometry entity.",
)
def set_color(args: SetColorInput, ctx: ToolContext) -> dict[str, Any]:
    shape = vba_escape(args.solid, "solid")
    flag = "1" if args.use_individual_color else "0"
    red = round(args.color_r * 255)
    green = round(args.color_g * 255)
    blue = round(args.color_b * 255)
    code = "\n".join(
        [
            f'Solid.SetUseIndividualColor "{shape}", {flag}',
            f'Solid.ChangeIndividualColor "{shape}", "{red}", "{green}", "{blue}"',
        ]
    )
    return add_history(ctx, args.project_path, f"set color: {args.solid}", code)


__all__ = [
    "DeleteInput",
    "ListInput",
    "RenameInput",
    "SetColorInput",
    "delete",
    "list_entities",
    "rename",
    "set_color",
]
