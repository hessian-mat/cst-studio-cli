from __future__ import annotations

from typing import Any, Literal

from pydantic import Field

from ...vba import VBABuilder
from ..helper import add_history_batch
from ..registry import Dimension, EntityRef, ProjectInput, ToolContext, tool


def _bool_str(value: bool) -> str:
    return "True" if value else "False"


def translate_block(
    solid: str,
    dx: Any = 0,
    dy: Any = 0,
    dz: Any = 0,
    *,
    copy: bool = False,
) -> str:
    return (
        VBABuilder("Transform")
        .call("Reset")
        .set("Name", solid)
        .set_triple("Vector", dx, dy, dz)
        .set("MultipleObjects", _bool_str(copy))
        .set("GroupObjects", "False")
        .set("Repetitions", "1")
        .call_with_args("Transform", "Shape", "Translate")
        .build()
    )


def rotate_block(
    solid: str,
    angle: Any,
    axis: str,
    *,
    center_x: Any = 0,
    center_y: Any = 0,
    center_z: Any = 0,
    copy: bool = False,
) -> str:
    ax = angle if axis == "x" else 0
    ay = angle if axis == "y" else 0
    az = angle if axis == "z" else 0
    return (
        VBABuilder("Transform")
        .call("Reset")
        .set("Name", solid)
        .set("Origin", "Free")
        .set_triple("Center", center_x, center_y, center_z)
        .set_triple("Angle", ax, ay, az)
        .set("MultipleObjects", _bool_str(copy))
        .set("GroupObjects", "False")
        .set("Repetitions", "1")
        .call_with_args("Transform", "Shape", "Rotate")
        .build()
    )


_MIRROR_NORMALS = {
    "xy": (0.0, 0.0, 1.0),
    "xz": (0.0, 1.0, 0.0),
    "yz": (1.0, 0.0, 0.0),
}


def mirror_block(
    solid: str,
    plane: str,
    *,
    center_x: Any = 0,
    center_y: Any = 0,
    center_z: Any = 0,
    copy: bool = False,
) -> str:
    nx, ny, nz = _MIRROR_NORMALS[plane]
    return (
        VBABuilder("Transform")
        .call("Reset")
        .set("Name", solid)
        .set("Origin", "Free")
        .set_triple("Center", center_x, center_y, center_z)
        .set_triple("PlaneNormal", nx, ny, nz)
        .set("MultipleObjects", _bool_str(copy))
        .set("GroupObjects", "False")
        .set("Repetitions", "1")
        .call_with_args("Transform", "Shape", "Mirror")
        .build()
    )


def scale_block(
    solid: str,
    scale_x: Any = 1,
    scale_y: Any = 1,
    scale_z: Any = 1,
    *,
    center_x: Any = 0,
    center_y: Any = 0,
    center_z: Any = 0,
    copy: bool = False,
) -> str:
    return (
        VBABuilder("Transform")
        .call("Reset")
        .set("Name", solid)
        .set("Origin", "Free")
        .set_triple("Center", center_x, center_y, center_z)
        .set_triple("ScaleFactor", scale_x, scale_y, scale_z)
        .set("MultipleObjects", _bool_str(copy))
        .set("GroupObjects", "False")
        .set("Repetitions", "1")
        .call_with_args("Transform", "Shape", "Scale")
        .build()
    )


def mirror_curve_block(
    curve: str,
    *,
    center_x: Any = 0,
    center_y: Any = 0,
    center_z: Any = 0,
    plane_normal_x: Any = 0,
    plane_normal_y: Any = 1,
    plane_normal_z: Any = 0,
    multiple_objects: bool = True,
    group_objects: bool = False,
) -> str:
    return (
        VBABuilder("Transform")
        .call("Reset")
        .set("Name", curve)
        .set("Origin", "Free")
        .set_triple("Center", center_x, center_y, center_z)
        .set_triple("PlaneNormal", plane_normal_x, plane_normal_y, plane_normal_z)
        .set("MultipleObjects", _bool_str(multiple_objects))
        .set("GroupObjects", _bool_str(group_objects))
        .set("Repetitions", "1")
        .set("MultipleSelection", "False")
        .set("Destination", "")
        .call_with_args("Transform", "Curve", "Mirror")
        .build()
    )


class TranslateInput(ProjectInput):
    solid: EntityRef = Field(description="Solid reference 'component:solid'.")
    dx: Dimension = Field(description="Displacement along X.")
    dy: Dimension = Field(description="Displacement along Y.")
    dz: Dimension = Field(description="Displacement along Z.")
    copy: bool = Field(default=False, description="Keep the original and translate a copy.")


class RotateInput(ProjectInput):
    solid: EntityRef = Field(description="Solid reference 'component:solid'.")
    angle_deg: Dimension = Field(description="Rotation angle in degrees.")
    axis: Literal["x", "y", "z"] = Field(description="Rotation axis.")
    center_x: Dimension = Field(default=0, description="Rotation center X.")
    center_y: Dimension = Field(default=0, description="Rotation center Y.")
    center_z: Dimension = Field(default=0, description="Rotation center Z.")
    copy: bool = Field(default=False, description="Keep the original and rotate a copy.")


class MirrorInput(ProjectInput):
    solid: EntityRef = Field(description="Solid reference 'component:solid'.")
    plane: Literal["xy", "xz", "yz"] = Field(description="Mirror plane.")
    center_x: Dimension = Field(default=0, description="Mirror plane center X.")
    center_y: Dimension = Field(default=0, description="Mirror plane center Y.")
    center_z: Dimension = Field(default=0, description="Mirror plane center Z.")
    copy: bool = Field(default=False, description="Keep the original and mirror a copy.")


class ScaleInput(ProjectInput):
    solid: EntityRef = Field(description="Solid reference 'component:solid'.")
    scale_x: Dimension = Field(default=1.0, description="Scale factor along X.")
    scale_y: Dimension = Field(default=1.0, description="Scale factor along Y.")
    scale_z: Dimension = Field(default=1.0, description="Scale factor along Z.")
    center_x: Dimension = Field(default=0, description="Scale center X.")
    center_y: Dimension = Field(default=0, description="Scale center Y.")
    center_z: Dimension = Field(default=0, description="Scale center Z.")
    copy: bool = Field(default=False, description="Keep the original and scale a copy.")


class MirrorCurveInput(ProjectInput):
    curve: EntityRef = Field(description="Curve reference.")
    center_x: Dimension = Field(default=0, description="Mirror plane center X.")
    center_y: Dimension = Field(default=0, description="Mirror plane center Y.")
    center_z: Dimension = Field(default=0, description="Mirror plane center Z.")
    plane_normal_x: Dimension = Field(default=0, description="Mirror plane normal X.")
    plane_normal_y: Dimension = Field(default=1, description="Mirror plane normal Y.")
    plane_normal_z: Dimension = Field(default=0, description="Mirror plane normal Z.")
    multiple_objects: bool = Field(default=True, description="Apply to multiple objects.")
    group_objects: bool = Field(default=False, description="Group transformed objects.")


@tool(
    path=("geometry", "transform", "translate"),
    description="Translate a solid by a displacement vector, optionally as a copy.",
)
def translate(args: TranslateInput, ctx: ToolContext) -> dict[str, Any]:
    code = translate_block(args.solid, args.dx, args.dy, args.dz, copy=args.copy)
    return add_history_batch(
        ctx, args.project_path, [(f"transform translate: {args.solid}", code)]
    )


@tool(
    path=("geometry", "transform", "rotate"),
    description="Rotate a solid around an axis, optionally about a center point.",
)
def rotate(args: RotateInput, ctx: ToolContext) -> dict[str, Any]:
    code = rotate_block(
        args.solid,
        args.angle_deg,
        args.axis,
        center_x=args.center_x,
        center_y=args.center_y,
        center_z=args.center_z,
        copy=args.copy,
    )
    return add_history_batch(
        ctx, args.project_path, [(f"transform rotate: {args.solid}", code)]
    )


@tool(
    path=("geometry", "transform", "mirror"),
    description="Mirror a solid across a plane, optionally about a center point.",
)
def mirror(args: MirrorInput, ctx: ToolContext) -> dict[str, Any]:
    code = mirror_block(
        args.solid,
        args.plane,
        center_x=args.center_x,
        center_y=args.center_y,
        center_z=args.center_z,
        copy=args.copy,
    )
    return add_history_batch(
        ctx, args.project_path, [(f"transform mirror: {args.solid}", code)]
    )


@tool(
    path=("geometry", "transform", "scale"),
    description="Scale a solid by independent factors along each axis.",
)
def scale(args: ScaleInput, ctx: ToolContext) -> dict[str, Any]:
    code = scale_block(
        args.solid,
        args.scale_x,
        args.scale_y,
        args.scale_z,
        center_x=args.center_x,
        center_y=args.center_y,
        center_z=args.center_z,
        copy=args.copy,
    )
    return add_history_batch(
        ctx, args.project_path, [(f"transform scale: {args.solid}", code)]
    )


@tool(
    path=("geometry", "transform", "mirror-curve"),
    description="Mirror a curve.",
)
def mirror_curve(args: MirrorCurveInput, ctx: ToolContext) -> dict[str, Any]:
    code = mirror_curve_block(
        args.curve,
        center_x=args.center_x,
        center_y=args.center_y,
        center_z=args.center_z,
        plane_normal_x=args.plane_normal_x,
        plane_normal_y=args.plane_normal_y,
        plane_normal_z=args.plane_normal_z,
        multiple_objects=args.multiple_objects,
        group_objects=args.group_objects,
    )
    return add_history_batch(
        ctx, args.project_path, [(f"transform curve: {args.curve}", code)]
    )


__all__ = [
    "MirrorCurveInput",
    "MirrorInput",
    "RotateInput",
    "ScaleInput",
    "TranslateInput",
    "mirror_block",
    "mirror_curve",
    "mirror_curve_block",
    "rotate",
    "rotate_block",
    "scale",
    "scale_block",
    "translate",
    "translate_block",
]
