from __future__ import annotations

import math
from typing import Any, Literal

from pydantic import Field

from ...vba import VBABuilder, solid_ref, vba_string_literal
from ..helper import add_history
from ..registry import (
    Dimension,
    Name,
    NonNegativeDimension,
    PositiveDimension,
    ProjectInput,
    ToolContext,
    tool,
)
from .common import ShapeInput
from .validation import add_validated_geometry
from .transforms import rotate_block, translate_block

_AXIS_RANGE_PROP = {"x": "Xrange", "y": "Yrange", "z": "Zrange"}


def brick_block(
    name: str,
    component: str,
    material: str,
    x_min: Any,
    x_max: Any,
    y_min: Any,
    y_max: Any,
    z_min: Any,
    z_max: Any,
) -> str:
    return (
        VBABuilder("Brick")
        .call("Reset")
        .set("Name", name)
        .set("Component", component)
        .set("Material", material)
        .set_double("Xrange", x_min, x_max)
        .set_double("Yrange", y_min, y_max)
        .set_double("Zrange", z_min, z_max)
        .call("Create")
        .build()
    )


def cylinder_block(
    name: str,
    component: str,
    material: str,
    axis: str,
    outer_radius: Any,
    inner_radius: Any,
    range_min: Any,
    range_max: Any,
    center_x: Any = 0,
    center_y: Any = 0,
    center_z: Any = 0,
    segments: int = 0,
) -> str:
    return (
        VBABuilder("Cylinder")
        .call("Reset")
        .set("Name", name)
        .set("Component", component)
        .set("Material", material)
        .set("Axis", axis)
        .set_value("Outerradius", outer_radius)
        .set_value("Innerradius", inner_radius)
        .set_value("Xcenter", center_x)
        .set_value("Ycenter", center_y)
        .set_value("Zcenter", center_z)
        .set_double(_AXIS_RANGE_PROP[axis], range_min, range_max)
        .set_value("Segments", segments)
        .call("Create")
        .build()
    )


def cone_block(
    name: str,
    component: str,
    material: str,
    axis: str,
    bottom_radius: Any,
    top_radius: Any,
    range_min: Any,
    range_max: Any,
    center_x: Any = 0,
    center_y: Any = 0,
    center_z: Any = 0,
    segments: int = 0,
) -> str:
    return (
        VBABuilder("Cone")
        .call("Reset")
        .set("Name", name)
        .set("Component", component)
        .set("Material", material)
        .set("Axis", axis)
        .set_value("Bottomradius", bottom_radius)
        .set_value("Topradius", top_radius)
        .set_value("Xcenter", center_x)
        .set_value("Ycenter", center_y)
        .set_value("Zcenter", center_z)
        .set_double(_AXIS_RANGE_PROP[axis], range_min, range_max)
        .set_value("Segments", segments)
        .call("Create")
        .build()
    )


def sphere_block(
    name: str,
    component: str,
    material: str,
    radius: Any,
    center_x: Any = 0,
    center_y: Any = 0,
    center_z: Any = 0,
    segments: int = 0,
) -> str:
    return (
        VBABuilder("Sphere")
        .call("Reset")
        .set("Name", name)
        .set("Component", component)
        .set("Material", material)
        .set("Axis", "z")
        .set_value("CenterRadius", radius)
        .set_value("TopRadius", 0)
        .set_value("BottomRadius", 0)
        .set_triple("Center", center_x, center_y, center_z)
        .set_value("Segments", segments)
        .call("Create")
        .build()
    )


def torus_block(
    name: str,
    component: str,
    material: str,
    axis: str,
    outer_radius: Any,
    inner_radius: Any,
    center_x: Any = 0,
    center_y: Any = 0,
    center_z: Any = 0,
) -> str:
    return (
        VBABuilder("Torus")
        .call("Reset")
        .set("Name", name)
        .set("Component", component)
        .set("Material", material)
        .set("Axis", axis)
        .set_value("OuterRadius", outer_radius)
        .set_value("InnerRadius", inner_radius)
        .set_value("Xcenter", center_x)
        .set_value("Ycenter", center_y)
        .set_value("Zcenter", center_z)
        .call("Create")
        .build()
    )


def ecylinder_block(
    name: str,
    component: str,
    material: str,
    axis: str,
    x_radius: Any,
    y_radius: Any,
    range_min: Any,
    range_max: Any,
    center_x: Any = 0,
    center_y: Any = 0,
    center_z: Any = 0,
) -> str:
    return (
        VBABuilder("ECylinder")
        .call("Reset")
        .set("Name", name)
        .set("Component", component)
        .set("Material", material)
        .set("Axis", axis)
        .set_value("XRadius", x_radius)
        .set_value("YRadius", y_radius)
        .set_value("Xcenter", center_x)
        .set_value("Ycenter", center_y)
        .set_value("Zcenter", center_z)
        .set_double(_AXIS_RANGE_PROP[axis], range_min, range_max)
        .call("Create")
        .build()
    )


class BrickInput(ShapeInput):
    x_min: Dimension = Field(description="X range minimum (number or parameter expression).")
    x_max: Dimension = Field(description="X range maximum.")
    y_min: Dimension = Field(description="Y range minimum.")
    y_max: Dimension = Field(description="Y range maximum.")
    z_min: Dimension = Field(description="Z range minimum.")
    z_max: Dimension = Field(description="Z range maximum.")


class CylinderInput(ShapeInput):
    axis: Literal["x", "y", "z"] = Field(description="Cylinder axis.")
    outer_radius: PositiveDimension = Field(description="Outer radius.")
    inner_radius: NonNegativeDimension = Field(
        default=0, description="Inner radius (0 for a solid cylinder)."
    )
    range_min: Dimension = Field(description="Axis range minimum.")
    range_max: Dimension = Field(description="Axis range maximum.")
    center_x: Dimension = Field(default=0, description="Center X coordinate.")
    center_y: Dimension = Field(default=0, description="Center Y coordinate.")
    center_z: Dimension = Field(default=0, description="Center Z coordinate.")
    segments: int = Field(default=0, ge=0, description="Number of segments (0 = automatic).")


class ConeInput(ShapeInput):
    axis: Literal["x", "y", "z"] = Field(description="Cone axis.")
    bottom_radius: NonNegativeDimension = Field(description="Radius at the bottom.")
    top_radius: NonNegativeDimension = Field(description="Radius at the top (0 for a pointed cone).")
    range_min: Dimension = Field(description="Axis range minimum.")
    range_max: Dimension = Field(description="Axis range maximum.")
    center_x: Dimension = Field(default=0, description="Center X coordinate.")
    center_y: Dimension = Field(default=0, description="Center Y coordinate.")
    center_z: Dimension = Field(default=0, description="Center Z coordinate.")
    segments: int = Field(default=0, ge=0, description="Number of segments (0 = automatic).")


class SphereInput(ShapeInput):
    radius: PositiveDimension = Field(description="Sphere radius.")
    center_x: Dimension = Field(default=0, description="Center X coordinate.")
    center_y: Dimension = Field(default=0, description="Center Y coordinate.")
    center_z: Dimension = Field(default=0, description="Center Z coordinate.")
    segments: int = Field(default=0, ge=0, description="Number of segments (0 = automatic).")


class TorusInput(ShapeInput):
    axis: Literal["x", "y", "z"] = Field(description="Torus axis.")
    outer_radius: PositiveDimension = Field(description="Major radius (center to tube center).")
    inner_radius: PositiveDimension = Field(description="Minor radius (tube radius).")
    center_x: Dimension = Field(default=0, description="Center X coordinate.")
    center_y: Dimension = Field(default=0, description="Center Y coordinate.")
    center_z: Dimension = Field(default=0, description="Center Z coordinate.")


class ECylinderInput(ShapeInput):
    axis: Literal["x", "y", "z"] = Field(description="Cylinder axis.")
    x_radius: PositiveDimension = Field(description="Semi-axis length along X.")
    y_radius: PositiveDimension = Field(description="Semi-axis length along Y.")
    range_min: Dimension = Field(description="Axis range minimum.")
    range_max: Dimension = Field(description="Axis range maximum.")
    center_x: Dimension = Field(default=0, description="Center X coordinate.")
    center_y: Dimension = Field(default=0, description="Center Y coordinate.")
    center_z: Dimension = Field(default=0, description="Center Z coordinate.")


class WireInput(ShapeInput):
    radius: PositiveDimension = Field(description="Wire radius.")
    start_x: Dimension = Field(description="Start point X.")
    start_y: Dimension = Field(description="Start point Y.")
    start_z: Dimension = Field(description="Start point Z.")
    end_x: Dimension = Field(description="End point X.")
    end_y: Dimension = Field(description="End point Y.")
    end_z: Dimension = Field(description="End point Z.")


class ComponentInput(ProjectInput):
    name: Name = Field(description="New component name.")


@tool(
    path=("geometry", "create", "brick"),
    description="Create a rectangular brick with parameter-expression capable bounds.",
)
def create_brick(args: BrickInput, ctx: ToolContext) -> dict[str, Any]:
    code = brick_block(
        args.name,
        args.component,
        args.material,
        args.x_min,
        args.x_max,
        args.y_min,
        args.y_max,
        args.z_min,
        args.z_max,
    )
    return add_validated_geometry(
        ctx, args.project_path,
        [(f"Define Brick:{args.name}", code)],
        refs=[f"{args.component}:{args.name}"],
    )


@tool(
    path=("geometry", "create", "cylinder"),
    description="Create a cylinder along an axis with optional inner radius.",
)
def create_cylinder(args: CylinderInput, ctx: ToolContext) -> dict[str, Any]:
    code = cylinder_block(
        args.name,
        args.component,
        args.material,
        args.axis,
        args.outer_radius,
        args.inner_radius,
        args.range_min,
        args.range_max,
        args.center_x,
        args.center_y,
        args.center_z,
        args.segments,
    )
    return add_validated_geometry(
        ctx, args.project_path,
        [(f"Define Cylinder:{args.name}", code)],
        refs=[f"{args.component}:{args.name}"],
    )


@tool(
    path=("geometry", "create", "cone"),
    description="Create a cone or truncated cone.",
)
def create_cone(args: ConeInput, ctx: ToolContext) -> dict[str, Any]:
    code = cone_block(
        args.name,
        args.component,
        args.material,
        args.axis,
        args.bottom_radius,
        args.top_radius,
        args.range_min,
        args.range_max,
        args.center_x,
        args.center_y,
        args.center_z,
        args.segments,
    )
    return add_validated_geometry(
        ctx, args.project_path,
        [(f"Define Cone:{args.name}", code)],
        refs=[f"{args.component}:{args.name}"],
    )


@tool(
    path=("geometry", "create", "sphere"),
    description="Create a sphere.",
)
def create_sphere(args: SphereInput, ctx: ToolContext) -> dict[str, Any]:
    code = sphere_block(
        args.name,
        args.component,
        args.material,
        args.radius,
        args.center_x,
        args.center_y,
        args.center_z,
        args.segments,
    )
    return add_validated_geometry(
        ctx, args.project_path,
        [(f"Define Sphere:{args.name}", code)],
        refs=[f"{args.component}:{args.name}"],
    )


@tool(
    path=("geometry", "create", "torus"),
    description="Create a torus.",
)
def create_torus(args: TorusInput, ctx: ToolContext) -> dict[str, Any]:
    code = torus_block(
        args.name,
        args.component,
        args.material,
        args.axis,
        args.outer_radius,
        args.inner_radius,
        args.center_x,
        args.center_y,
        args.center_z,
    )
    return add_validated_geometry(
        ctx, args.project_path,
        [(f"Define Torus:{args.name}", code)],
        refs=[f"{args.component}:{args.name}"],
    )


@tool(
    path=("geometry", "create", "ecylinder"),
    description="Create an elliptical cylinder.",
)
def create_ecylinder(args: ECylinderInput, ctx: ToolContext) -> dict[str, Any]:
    code = ecylinder_block(
        args.name,
        args.component,
        args.material,
        args.axis,
        args.x_radius,
        args.y_radius,
        args.range_min,
        args.range_max,
        args.center_x,
        args.center_y,
        args.center_z,
    )
    return add_validated_geometry(
        ctx, args.project_path,
        [(f"Define ECylinder:{args.name}", code)],
        refs=[f"{args.component}:{args.name}"],
    )


def _numeric_value(value: Any, field: str) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"{field} must evaluate to a number for wire creation") from None
    if not math.isfinite(number):
        raise ValueError(f"{field} must be finite")
    return number


@tool(
    path=("geometry", "create", "wire"),
    description="Create a bond wire / straight wire between two points.",
)
def create_wire(args: WireInput, ctx: ToolContext) -> dict[str, Any]:
    start_x = _numeric_value(args.start_x, "start_x")
    start_y = _numeric_value(args.start_y, "start_y")
    start_z = _numeric_value(args.start_z, "start_z")
    end_x = _numeric_value(args.end_x, "end_x")
    end_y = _numeric_value(args.end_y, "end_y")
    end_z = _numeric_value(args.end_z, "end_z")
    radius = _numeric_value(args.radius, "radius")
    if radius <= 0:
        raise ValueError("radius must be positive")
    dx = end_x - start_x
    dy = end_y - start_y
    dz = end_z - start_z
    length = math.hypot(dx, dy, dz)
    if not math.isfinite(length) or length <= 0:
        raise ValueError("Wire endpoints must be finite and distinct")
    solid = solid_ref(args.component, args.name)
    steps: list[tuple[str, str]] = [
        (
            f"Define Wire:{args.name}",
            cylinder_block(
                args.name,
                args.component,
                args.material,
                "z",
                radius,
                0,
                0,
                length,
            ),
        )
    ]
    theta = math.degrees(math.acos(max(-1.0, min(1.0, dz / length))))
    phi = math.degrees(math.atan2(dy, dx))
    if abs(theta) > 1e-12:
        steps.append((f"Rotate:{args.name}:y", rotate_block(solid, theta, "y")))
    if abs(phi) > 1e-12:
        steps.append((f"Rotate:{args.name}:z", rotate_block(solid, phi, "z")))
    steps.append(
        (
            f"Translate:{args.name}",
            translate_block(solid, start_x, start_y, start_z),
        )
    )
    return add_validated_geometry(
        ctx, args.project_path, steps,
        refs=[f"{args.component}:{args.name}"],
    )


@tool(
    path=("geometry", "create", "component"),
    description="Create a component in the CST project.",
)
def create_component(args: ComponentInput, ctx: ToolContext) -> dict[str, Any]:
    code = f"Component.New {vba_string_literal(args.name, 'name')}"
    return add_history(
        ctx, args.project_path, f"create component: {args.name}", code
    )


__all__ = [
    "BrickInput",
    "ComponentInput",
    "ConeInput",
    "CylinderInput",
    "ECylinderInput",
    "SphereInput",
    "TorusInput",
    "WireInput",
    "brick_block",
    "cone_block",
    "create_brick",
    "create_component",
    "create_cone",
    "create_cylinder",
    "create_ecylinder",
    "create_sphere",
    "create_torus",
    "create_wire",
    "cylinder_block",
    "ecylinder_block",
    "sphere_block",
    "torus_block",
]
