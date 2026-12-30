from __future__ import annotations

from typing import Any, Literal

from pydantic import Field

from ...vba import vba_bool, vba_dimension, vba_escape, vba_int
from ..pick import CLEAR_PICKS_STEP, pick_edge_specs_code
from .common import resolve_face_specs
from .validation import add_validated_geometry
from ..registry import (
    Dimension,
    EdgeSpec,
    EntityRef,
    FaceSpec,
    PositiveDimension,
    ProjectInput,
    ToolContext,
    tool,
)

_SIDE_MAP = {"inside": "Inside", "outside": "Outside", "centered": "Centered"}


class ThickenSheetInput(ProjectInput):
    solid: EntityRef = Field(description="Sheet body reference 'component:solid'.")
    thickness: PositiveDimension = Field(
        description="Thickness in project length units."
    )
    side: Literal["inside", "outside", "centered"] = Field(
        default="centered",
        description="Thickening direction relative to the sheet surface.",
    )
    clear_picks: bool = Field(
        default=True, description="Clear picks after thickening."
    )


@tool(
    path=("geometry", "thicken-sheet"),
    description="Thicken a sheet body into a solid.",
)
def thicken_sheet(args: ThickenSheetInput, ctx: ToolContext) -> dict[str, Any]:
    code = (
        "Solid.ThickenSheetAdvanced "
        f'"{vba_escape(args.solid, "solid")}", "{_SIDE_MAP[args.side]}", '
        f'{vba_dimension(args.thickness, "thickness")}, {vba_bool(args.clear_picks)}'
    )
    return add_validated_geometry(
        ctx,
        args.project_path,
        [(f"Thicken sheet:{args.solid}", code)],
        refs=[args.solid],
    )




class FilletInput(ProjectInput):
    solid: EntityRef = Field(description="Solid reference 'component:solid'.")
    radius: PositiveDimension = Field(
        description="Fillet radius in project length units."
    )
    edges: list[EdgeSpec] = Field(
        min_length=1,
        description=(
            "Edges to fillet: 'component:solid@x,y,z' or "
            "'component:solid:edge_id:vertex_id'."
        ),
    )


@tool(
    path=("geometry", "fillet"),
    description="Round picked edges of a solid with a constant-radius fillet.",
)
def fillet(args: FilletInput, ctx: ToolContext) -> dict[str, Any]:
    steps = [
        ("Pick:fillet edges", pick_edge_specs_code(args.edges)),
        (
            f"Fillet:{args.solid}",
            f'Solid.BlendEdge {vba_dimension(args.radius, "radius")}',
        ),
        CLEAR_PICKS_STEP,
    ]
    return add_validated_geometry(ctx, args.project_path, steps, refs=[args.solid])


class ChamferInput(ProjectInput):
    solid: EntityRef = Field(description="Solid reference 'component:solid'.")
    depth: PositiveDimension = Field(
        description="Chamfer depth in project length units."
    )
    angle_deg: Dimension = Field(
        default=45, description="Chamfer angle in degrees (default 45)."
    )
    swap_sides: bool = Field(
        default=False,
        description="Apply the chamfer to the opposite side of the edges (CST 'switch').",
    )
    face: FaceSpec = Field(
        description="Reference face: 'component:solid:face_id' or 'component:solid@x,y,z'.",
    )
    edges: list[EdgeSpec] = Field(
        min_length=1,
        description=(
            "Edges to chamfer: 'component:solid@x,y,z' or "
            "'component:solid:edge_id:vertex_id'."
        ),
    )


@tool(
    path=("geometry", "chamfer"),
    description="Chamfer picked edges of a solid with a constant depth and angle.",
)
def chamfer(args: ChamferInput, ctx: ToolContext) -> dict[str, Any]:
    _, _, face_id = resolve_face_specs(ctx, [args.face])[0]
    code = (
        f'Solid.ChamferEdge {vba_dimension(args.depth, "depth")}, '
        f'{vba_dimension(args.angle_deg, "angle_deg")}, '
        f'{vba_bool(args.swap_sides)}, {vba_int(int(face_id), "face")}'
    )
    steps = [
        ("Pick:chamfer edges", pick_edge_specs_code(args.edges)),
        (f"Chamfer:{args.solid}", code),
        CLEAR_PICKS_STEP,
    ]
    return add_validated_geometry(ctx, args.project_path, steps, refs=[args.solid])


__all__ = [
    "ChamferInput",
    "FilletInput",
    "ThickenSheetInput",
    "chamfer",
    "fillet",
    "thicken_sheet",
]
