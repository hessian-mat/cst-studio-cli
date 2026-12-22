from __future__ import annotations

from typing import Any, Literal

from pydantic import Field

from ...vba import VBABuilder, validate_name, vba_escape
from ...vba.safety import is_dimension_number
from .validation import add_validated_geometry
from ..registry import (
    Dimension,
    FaceSpec,
    Name,
    PositiveDimension,
    ProjectInput,
    ToolContext,
    tool,
)
from .common import (
    dimension_combine,
    parse_face_spec,
)
from .curves import subtract_line
from .primitives import cone_block


def profile_brick_block(
    name: str,
    component: str,
    material: str,
    x_min: Any,
    x_max: Any,
    y_min: Any,
    y_max: Any,
    z: Any,
) -> str:
    return (
        VBABuilder("Brick")
        .call("Reset")
        .set("Name", name)
        .set("Component", component)
        .set("Material", material)
        .set_double("Xrange", x_min, x_max)
        .set_double("Yrange", y_min, y_max)
        .set_double("Zrange", z, z)
        .call("Create")
        .build()
    )


def pick_face_line(component: str, solid: str, face_id: str = "1") -> str:
    ref = f"{component}:{solid}"
    return (
        f'Pick.PickFaceFromId "{vba_escape(ref, "solid")}", '
        f'"{vba_escape(face_id, "face_id")}"'
    )


def loft_block(
    name: str,
    component: str,
    material: str,
    *,
    tangency: int = 0,
    minimize_twist: bool = True,
) -> str:
    return (
        VBABuilder("Loft")
        .call("Reset")
        .set("Name", name)
        .set("Component", component)
        .set("Material", material)
        .set_value("Tangency", tangency)
        .set("Minimizetwist", "true" if minimize_twist else "false")
        .call("CreateNew")
        .build()
    )


def delete_line(component: str, name: str) -> str:
    return f'Solid.Delete "{vba_escape(f"{component}:{name}", "solid")}"'


def _temp_name(prefix: str, name: str) -> str:
    temp = f"{prefix}{name}"
    validate_name(temp, "temporary solid name")
    return temp


class CreateLoftInput(ProjectInput):
    name: Name = Field(description="Loft solid name.")
    component: Name = Field(default="component1", description="Component name.")
    material: Name = Field(default="PEC", description="Material name.")
    mode: Literal["loft", "hollow"] = Field(
        default="loft", description="'loft' for a solid loft, 'hollow' for a hollow wall."
    )
    x_min_start: Dimension = Field(description="Profile 1 X range minimum.")
    x_max_start: Dimension = Field(description="Profile 1 X range maximum.")
    y_min_start: Dimension = Field(description="Profile 1 Y range minimum.")
    y_max_start: Dimension = Field(description="Profile 1 Y range maximum.")
    z_start: Dimension = Field(description="Profile 1 Z position.")
    x_min_end: Dimension = Field(description="Profile 2 X range minimum.")
    x_max_end: Dimension = Field(description="Profile 2 X range maximum.")
    y_min_end: Dimension = Field(description="Profile 2 Y range minimum.")
    y_max_end: Dimension = Field(description="Profile 2 Y range maximum.")
    z_end: Dimension = Field(description="Profile 2 Z position.")
    wall_thickness: PositiveDimension = Field(
        default=2.0, description="Wall thickness (mode='hollow' only)."
    )
    tangency: int = Field(default=0, description="Loft tangency.")
    minimize_twist: bool = Field(default=True, description="Minimize twist between profiles.")


class HornInput(ProjectInput):
    name: Name = Field(description="Horn segment solid name.")
    component: Name = Field(default="component1", description="Component name.")
    material: Name = Field(default="PEC", description="Material name.")
    bottom_radius: PositiveDimension = Field(description="Inner bottom radius.")
    top_radius: PositiveDimension = Field(description="Inner top radius.")
    range_min: Dimension = Field(description="Horn Z range minimum.")
    range_max: Dimension = Field(description="Horn Z range maximum.")
    wall_thickness: PositiveDimension = Field(
        default=5.0, description="Cone wall thickness."
    )


class LoftInput(ProjectInput):
    name: Name = Field(description="Loft solid name.")
    component: Name = Field(default="component1", description="Component name.")
    material: Name = Field(default="PEC", description="Material name.")
    faces: list[FaceSpec] = Field(
        min_length=1,
        description="Faces to loft as 'component:name:face_id' (repeatable --face).",
    )
    tangency: int = Field(default=0, description="Loft tangency.")
    minimize_twist: bool = Field(default=True, description="Minimize twist between faces.")


@tool(
    path=("geometry", "create", "loft"),
    description="Loft between two profiles; --mode selects loft or hollow.",
)
def create_loft(args: CreateLoftInput, ctx: ToolContext) -> dict[str, Any]:
    if args.mode == "hollow" and is_dimension_number(args.wall_thickness):
        if float(args.wall_thickness) <= 0:
            raise ValueError("wall_thickness must be > 0 for mode='hollow'")

    component = args.component
    material = args.material
    name = args.name
    single = loft_block(
        name,
        component,
        material,
        tangency=args.tangency,
        minimize_twist=args.minimize_twist,
    )

    if args.mode == "loft":
        p1 = _temp_name("_p1_", name)
        p2 = _temp_name("_p2_", name)
        steps: list[tuple[str, str]] = [
            (
                f"Define Profile:{p1}",
                profile_brick_block(
                    p1, component, material,
                    args.x_min_start, args.x_max_start, args.y_min_start, args.y_max_start, args.z_start,
                ),
            ),
            (
                f"Define Profile:{p2}",
                profile_brick_block(
                    p2, component, material,
                    args.x_min_end, args.x_max_end, args.y_min_end, args.y_max_end, args.z_end,
                ),
            ),
            (f"Pick:{p2}", pick_face_line(component, p2)),
            (f"Pick:{p1}", pick_face_line(component, p1)),
            (f"Loft:{name}", single),
            (f"Delete:{p2}", delete_line(component, p2)),
            (f"Delete:{p1}", delete_line(component, p1)),
        ]
        return add_validated_geometry(
            ctx, args.project_path, steps, refs=[f"{component}:{name}"]
        )

    wall = args.wall_thickness
    ix1 = dimension_combine(args.x_min_start, "+", wall)
    ix2 = dimension_combine(args.x_max_start, "-", wall)
    iy1 = dimension_combine(args.y_min_start, "+", wall)
    iy2 = dimension_combine(args.y_max_start, "-", wall)
    jx1 = dimension_combine(args.x_min_end, "+", wall)
    jx2 = dimension_combine(args.x_max_end, "-", wall)
    jy1 = dimension_combine(args.y_min_end, "+", wall)
    jy2 = dimension_combine(args.y_max_end, "-", wall)
    op1 = _temp_name("_op1_", name)
    op2 = _temp_name("_op2_", name)
    ip1 = _temp_name("_ip1_", name)
    ip2 = _temp_name("_ip2_", name)
    inner_loft = _temp_name("_il_", name)
    steps = [
        (
            f"Define Profile:{op1}",
            profile_brick_block(
                op1, component, material,
                args.x_min_start, args.x_max_start, args.y_min_start, args.y_max_start, args.z_start,
            ),
        ),
        (
            f"Define Profile:{op2}",
            profile_brick_block(
                op2, component, material,
                args.x_min_end, args.x_max_end, args.y_min_end, args.y_max_end, args.z_end,
            ),
        ),
        (
            f"Define Profile:{ip1}",
            profile_brick_block(ip1, component, material, ix1, ix2, iy1, iy2, args.z_start),
        ),
        (
            f"Define Profile:{ip2}",
            profile_brick_block(ip2, component, material, jx1, jx2, jy1, jy2, args.z_end),
        ),
        (f"Pick:{op2}", pick_face_line(component, op2)),
        (f"Pick:{op1}", pick_face_line(component, op1)),
        (f"Loft:{name}", single),
        (f"Pick:{ip2}", pick_face_line(component, ip2)),
        (f"Pick:{ip1}", pick_face_line(component, ip1)),
        (
            f"Loft:{inner_loft}",
            loft_block(
                inner_loft,
                component,
                material,
                tangency=args.tangency,
                minimize_twist=args.minimize_twist,
            ),
        ),
        (
            f"boolean subtract: {name} - {inner_loft}",
            subtract_line(f"{component}:{name}", f"{component}:{inner_loft}"),
        ),
        (f"Delete:{ip2}", delete_line(component, ip2)),
        (f"Delete:{ip1}", delete_line(component, ip1)),
        (f"Delete:{op2}", delete_line(component, op2)),
        (f"Delete:{op1}", delete_line(component, op1)),
    ]
    return add_validated_geometry(
        ctx, args.project_path, steps, refs=[f"{component}:{name}"]
    )


@tool(
    path=("geometry", "create", "horn"),
    description="Create a horn segment from an outer and inner cone (cone subtraction).",
)
def create_horn(args: HornInput, ctx: ToolContext) -> dict[str, Any]:
    inner_name = _temp_name("_inner_", args.name)
    outer_bottom = dimension_combine(args.bottom_radius, "+", args.wall_thickness)
    outer_top = dimension_combine(args.top_radius, "+", args.wall_thickness)
    steps: list[tuple[str, str]] = [
        (
            f"Define Cone:{args.name}",
            cone_block(
                args.name,
                args.component,
                args.material,
                "z",
                outer_bottom,
                outer_top,
                args.range_min,
                args.range_max,
            ),
        ),
        (
            f"Define Cone:{inner_name}",
            cone_block(
                inner_name,
                args.component,
                args.material,
                "z",
                args.bottom_radius,
                args.top_radius,
                args.range_min,
                args.range_max,
            ),
        ),
        (
            f"boolean subtract: {args.name} - {inner_name}",
            subtract_line(
                f"{args.component}:{args.name}",
                f"{args.component}:{inner_name}",
            ),
        ),
    ]
    return add_validated_geometry(
        ctx, args.project_path, steps, refs=[f"{args.component}:{args.name}"]
    )


@tool(
    path=("geometry", "loft"),
    description="Loft between faces given with repeatable --face component:name:face_id arguments.",
)
def loft(args: LoftInput, ctx: ToolContext) -> dict[str, Any]:
    steps: list[tuple[str, str]] = []
    for face in args.faces:
        component, solid, face_id = parse_face_spec(face)
        steps.append(
            (
                f"Pick:{component}:{solid}:{face_id}",
                pick_face_line(component, solid, face_id),
            )
        )
    steps.append(
        (
            f"Loft:{args.name}",
            loft_block(
                args.name,
                args.component,
                args.material,
                tangency=args.tangency,
                minimize_twist=args.minimize_twist,
            ),
        )
    )
    return add_validated_geometry(
        ctx, args.project_path, steps, refs=[f"{args.component}:{args.name}"]
    )


__all__ = [
    "CreateLoftInput",
    "HornInput",
    "LoftInput",
    "create_horn",
    "create_loft",
    "delete_line",
    "loft",
    "loft_block",
    "pick_face_line",
    "profile_brick_block",
]
