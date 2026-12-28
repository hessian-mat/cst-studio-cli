from __future__ import annotations

from typing import Any, Literal

from pydantic import Field, field_validator, model_validator

from ...vba import (
    VBABuilder,
    dimension_expression,
    is_dimension_number,
    validate_name,
    vba_escape,
)
from ..helper import add_history
from .validation import add_validated_geometry
from ..registry import (
    Dimension,
    EntityRef,
    FaceSpec,
    Name,
    ProjectInput,
    ToolContext,
    tool,
)
from .common import ShapeInput, dimension_combine, parse_face_spec

_OFFSET_KEYS = {"x": "x_offset", "y": "y_offset", "z": "z_offset"}
_EXTRUDE_PLANES = {
    "z": ((1, 0, 0), (0, 1, 0)),
    "x": ((0, 1, 0), (0, 0, 1)),
    "y": ((1, 0, 0), (0, 0, -1)),
}
_ORIGIN_AXIS = {"z": 2, "x": 0, "y": 1}


def _signed_area(points: list[tuple[float, float]]) -> float:
    return 0.5 * sum(
        x0 * y1 - x1 * y0
        for (x0, y0), (x1, y1) in zip(points, points[1:] + points[:1])
    )


def _normalize_ring(
    points: Any, label: str, *, reverse: bool = False
) -> list[tuple[Any, Any]]:
    if not isinstance(points, (list, tuple)) or len(points) < 3:
        raise ValueError(f"{label} must contain at least 3 [x, y] points")
    ring: list[tuple[Any, Any]] = []
    for index, point in enumerate(points):
        if not isinstance(point, (list, tuple)) or len(point) != 2:
            raise ValueError(f"{label}[{index}] must be an [x, y] pair")
        ring.append((point[0], point[1]))
    numeric = all(
        is_dimension_number(x) and is_dimension_number(y) for x, y in ring
    )
    if numeric:
        area = _signed_area([(float(x), float(y)) for x, y in ring])
        if area == 0:
            raise ValueError(f"{label} must enclose a non-zero area")
        if area < 0:
            ring = ring[::-1]
    if reverse:
        ring = ring[::-1]
    return ring


def _is_zero_dimension(value: Any) -> bool:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value) == 0.0
    return isinstance(value, str) and value.strip() in {"0", "0.0"}


def normalize_extrude_args(
    axis: str,
    offsets: dict[str, Any],
    points: Any,
    holes: Any,
    *,
    reverse: bool = False,
) -> tuple[Any, list[tuple[Any, Any]], list[list[tuple[Any, Any]]]]:
    for other_axis, key in _OFFSET_KEYS.items():
        if other_axis != axis and not _is_zero_dimension(offsets[key]):
            raise ValueError(
                f"{key} only applies to axis='{other_axis}'; "
                f"use {_OFFSET_KEYS[axis]} for axis='{axis}'"
            )
    active_offset = offsets[_OFFSET_KEYS[axis]]
    outer = _normalize_ring(points, "points", reverse=reverse)
    normalized_holes: list[list[tuple[Any, Any]]] = []
    for index, raw_hole in enumerate(holes or []):
        normalized_holes.append(
            _normalize_ring(raw_hole, f"holes[{index}]", reverse=reverse)
        )
    return active_offset, outer, normalized_holes


def rectangle_block(
    name: str, curve: str, x_min: Any, x_max: Any, y_min: Any, y_max: Any
) -> str:
    return (
        VBABuilder("Rectangle")
        .call("Reset")
        .set("Name", name)
        .set("Curve", curve)
        .set_double("Xrange", x_min, x_max)
        .set_double("Yrange", y_min, y_max)
        .call("Create")
        .build()
    )


def polygon3d_block(
    name: str,
    curve: str,
    points: list[tuple[Any, Any, Any]],
    *,
    version: bool = True,
) -> str:
    builder = VBABuilder("Polygon3D").call("Reset")
    if version:
        builder.set_raw("Version", "10")
    builder.set("Name", name).set("Curve", curve)
    for point in points:
        builder.set_triple("Point", point[0], point[1], point[2])
    return builder.call("Create").build()


def analytical_curve_block(
    name: str,
    curve: str,
    law_x: str,
    law_y: str,
    law_z: str,
    param_start: Any,
    param_end: Any,
) -> str:
    return (
        VBABuilder("AnalyticalCurve")
        .call("Reset")
        .set("Name", name)
        .set("Curve", curve)
        .set("LawX", law_x)
        .set("LawY", law_y)
        .set("LawZ", law_z)
        .set_double("ParameterRange", param_start, param_end)
        .call("Create")
        .build()
    )


def face_block(component: str, name: str, curve_names: list[str]) -> str:
    reference = curve_names[0]
    if ":" not in reference:
        reference = f"Curves:{reference}"
    builder = (
        VBABuilder("CoverCurve")
        .call("Reset")
        .set("Name", name)
        .set("Component", component)
        .set("Curve", reference)
    )
    return builder.call("Create").build()


def extrude_block(
    name: str,
    component: str,
    material: str,
    height: Any,
    axis: str,
    offset: Any,
    points: list[tuple[Any, Any]],
    *,
    twist: Any = 0,
    taper: Any = 0,
) -> str:
    u_vec, v_vec = _EXTRUDE_PLANES[axis]
    origin = [0, 0, 0]
    origin[_ORIGIN_AXIS[axis]] = offset
    builder = (
        VBABuilder("Extrude")
        .call("Reset")
        .set("Name", name)
        .set("Component", component)
        .set("Material", material)
        .set("Mode", "pointlist")
        .set_value("Height", height)
    )
    if not _is_zero_dimension(twist):
        builder.set_value("Twist", twist)
    if not _is_zero_dimension(taper):
        builder.set_value("Taper", taper)
    builder.set_triple("Origin", *origin)
    builder.set_triple("Uvector", *u_vec)
    builder.set_triple("Vvector", *v_vec)
    builder.set_double("Point", *points[0])
    for point in points[1:]:
        builder.set_double("LineTo", *point)
    builder.set_double("LineTo", *points[0])
    return builder.call("Create").build()


def _pick_face_line(component: str, solid: str, face_id: str) -> str:
    ref = f"{component}:{solid}"
    return (
        f'Pick.PickFaceFromId "{vba_escape(ref, "solid")}", '
        f'"{vba_escape(face_id, "face_id")}"'
    )


def extrude_faces_block(
    name: str,
    component: str,
    material: str,
    height: Any,
    *,
    face_count: int,
    twist: Any = 0,
    taper: Any = 0,
    delete_base_face: bool = False,
    clear_picked_face: bool = True,
) -> str:
    builder = (
        VBABuilder("Extrude")
        .call("Reset")
        .set("Name", name)
        .set("Component", component)
        .set("Material", material)
        .set("Mode", "multiplepicks" if face_count > 1 else "Picks")
        .set_value("Height", height)
    )
    if face_count > 1:
        builder.set_value("NumberOfPickedFaces", face_count)
    builder.set_value("Twist", twist)
    builder.set_value("Taper", taper)
    builder.set_bool("UsePicksForHeight", False)
    builder.set_bool("DeleteBaseFaceSolid", delete_base_face)
    builder.set_bool("ClearPickedFace", clear_picked_face)
    return builder.call("Create").build()


_ROTATE_PLANES = {
    "z": ((1, 0, 0), (0, 0, 1)),
    "x": ((0, 1, 0), (1, 0, 0)),
    "y": ((1, 0, 0), (0, 1, 0)),
}
_ROTATE_AXIS_DIR = {"x": (1, 0, 0), "y": (0, 1, 0), "z": (0, 0, 1)}


def rotate_profile_block(
    name: str,
    component: str,
    material: str,
    points: list[tuple[Any, Any]],
    *,
    angle: Any,
    start_angle: Any,
    height: Any,
    radius_ratio: Any,
    origin: tuple[Any, Any, Any],
    axis: str,
    steps: int,
    segmented_profile: bool,
    split_closed_edges: bool,
    simplify_solid: bool,
    use_advanced_segmented_rotation: bool,
    delete_base_face: bool,
    clear_picked_face: bool,
) -> str:
    r_vec, z_vec = _ROTATE_PLANES[axis]
    builder = (
        VBABuilder("Rotate")
        .call("Reset")
        .set("Name", name)
        .set("Component", component)
        .set("Material", material)
        .set("Mode", "pointlist")
        .set_value("Angle", angle)
        .set_value("StartAngle", start_angle)
        .set_value("Height", height)
        .set_value("RadiusRatio", radius_ratio)
        .set_triple("Origin", *origin)
        .set_triple("Rvector", *r_vec)
        .set_triple("Zvector", *z_vec)
        .set_value("NSteps", steps)
        .set_bool("SegmentedProfile", segmented_profile)
        .set_bool("SplitClosedEdges", split_closed_edges)
        .set_bool("SimplifySolid", simplify_solid)
        .set_bool("UseAdvancedSegmentedRotation", use_advanced_segmented_rotation)
        .set_bool("DeleteBaseFaceSolid", delete_base_face)
        .set_bool("ClearPickedFace", clear_picked_face)
    )
    builder.set_double("Point", *points[0])
    for point in points[1:]:
        builder.set_double("LineTo", *point)
    builder.set_double("LineTo", *points[0])
    return builder.call("Create").build()


def rotate_picks_block(
    name: str,
    component: str,
    material: str,
    *,
    angle: Any,
    height: Any,
    radius_ratio: Any,
    steps: int,
    segmented_profile: bool,
    split_closed_edges: bool,
    simplify_solid: bool,
    use_advanced_segmented_rotation: bool,
    delete_base_face: bool,
    clear_picked_face: bool,
) -> str:
    return (
        VBABuilder("Rotate")
        .call("Reset")
        .set("Name", name)
        .set("Component", component)
        .set("Material", material)
        .set("Mode", "Picks")
        .set_value("Angle", angle)
        .set_value("Height", height)
        .set_value("RadiusRatio", radius_ratio)
        .set_value("NSteps", steps)
        .set_bool("SegmentedProfile", segmented_profile)
        .set_bool("SplitClosedEdges", split_closed_edges)
        .set_bool("SimplifySolid", simplify_solid)
        .set_bool("UseAdvancedSegmentedRotation", use_advanced_segmented_rotation)
        .set_bool("DeleteBaseFaceSolid", delete_base_face)
        .set_bool("ClearPickedFace", clear_picked_face)
        .call("Create")
        .build()
    )


def extrude_curve_block(
    name: str,
    component: str,
    material: str,
    height: Any,
    curve: str,
    item: str,
) -> str:
    return (
        VBABuilder("ExtrudeCurve")
        .call("Reset")
        .set("Name", name)
        .set("Component", component)
        .set("Material", material)
        .set_value("Thickness", height)
        .set_value("Twistangle", 0)
        .set_value("Taperangle", 0)
        .set("Curve", f"{curve}:{item}")
        .call("Create")
        .build()
    )


def subtract_line(target_ref: str, tool_ref: str) -> str:
    return (
        f'Solid.Subtract "{vba_escape(target_ref, "target")}", '
        f'"{vba_escape(tool_ref, "tool")}"'
    )


def _profile_point_fn(axis: str, offset: Any):
    if axis == "x":
        return lambda point: (offset, point[0], point[1])
    if axis == "y":
        return lambda point: (point[0], offset, -point[1])
    return lambda point: (point[0], point[1], offset)


class RectangleInput(ProjectInput):
    name: Name = Field(description="Rectangle name.")
    curve_container: Name = Field(default="Curves", description="Curve container name.")
    x_min: Dimension = Field(description="X range minimum.")
    x_max: Dimension = Field(description="X range maximum.")
    y_min: Dimension = Field(description="Y range minimum.")
    y_max: Dimension = Field(description="Y range maximum.")


class PolygonInput(ProjectInput):
    name: Name = Field(description="Polygon curve name.")
    curve_container: Name = Field(default="Curves", description="Curve container name.")
    points: list[tuple[Dimension, Dimension, Dimension]] = Field(
        min_length=1, description="3D polygon points [x, y, z] (numbers or expressions)."
    )


class CurveInput(ProjectInput):
    name: Name = Field(description="Analytical curve name.")
    curve_container: Name = Field(default="Curves", description="Curve container name.")
    law_x: str = Field(min_length=1, description="X law as an expression of t.")
    law_y: str = Field(min_length=1, description="Y law as an expression of t.")
    law_z: str = Field(min_length=1, description="Z law as an expression of t.")
    param_start: Dimension = Field(description="Parameter t start.")
    param_end: Dimension = Field(description="Parameter t end.")


class FaceInput(ProjectInput):
    component: Name = Field(default="component1", description="Component name.")
    name: Name = Field(description="Face name.")
    curves: list[EntityRef] = Field(
        min_length=1,
        description="Closed curve reference: 'container:item' or a curve name.",
    )

    @field_validator("curves")
    @classmethod
    def _single_curve(cls, value: list[str]) -> list[str]:
        if len(value) != 1:
            raise ValueError(
                "CST CoverCurve accepts exactly one closed curve reference "
                "('container:item' or a name in the default 'Curves' container); "
                "use a curve container whose items form one closed loop"
            )
        return value


class ExtrudeInput(ShapeInput):
    points: list[tuple[Dimension, Dimension]] = Field(
        default_factory=list,
        description="Profile polygon as [x, y] coordinate pairs (profile mode).",
    )
    faces: list[FaceSpec] = Field(
        default_factory=list,
        description=(
            "Faces to extrude as 'component:name:face_id' (repeatable --faces); "
            "picked-face mode, cannot be combined with points."
        ),
    )
    height: Dimension | None = Field(
        default=None, description="Extrusion height (required; parameter expressions allowed)."
    )
    axis: Literal["x", "y", "z"] = Field(default="z", description="Extrusion axis (profile plane normal).")
    x_offset: Dimension = Field(default=0, description="Base-plane position on X (only for axis='x').")
    y_offset: Dimension = Field(default=0, description="Base-plane position on Y (only for axis='y').")
    z_offset: Dimension = Field(default=0, description="Base-plane position on Z (only for axis='z').")
    holes: list[list[tuple[Dimension, Dimension]]] = Field(
        default_factory=list, description="Optional hole polygons, extruded and subtracted."
    )
    twist: Dimension = Field(
        default=0, description="Twist angle in degrees around the extrusion direction."
    )
    taper: Dimension = Field(
        default=0, description="Taper: enlargement of the extruded profile during extrusion."
    )
    delete_base_face: bool = Field(
        default=False, description="Delete the base face solid after extrusion (faces mode)."
    )
    clear_picked_face: bool = Field(
        default=True, description="Clear the picked faces after extrusion (faces mode)."
    )

    @model_validator(mode="after")
    def _validate_extrude(self) -> "ExtrudeInput":
        if self.faces and self.points:
            raise ValueError(
                "give either points (profile mode) or faces (picked-face mode), not both"
            )
        if not self.faces and not self.points:
            raise ValueError("points or faces is required")
        offsets = {
            "x_offset": self.x_offset,
            "y_offset": self.y_offset,
            "z_offset": self.z_offset,
        }
        if self.faces:
            if self.holes:
                raise ValueError("holes only apply to profile (points) mode")
            if self.height is None:
                raise ValueError("height is required with faces")
            for other_axis, key in _OFFSET_KEYS.items():
                if not _is_zero_dimension(offsets[key]):
                    raise ValueError(f"{key} only applies to profile (points) mode")
            return self
        if len(self.points) < 3:
            raise ValueError("points must contain at least 3 [x, y] points")
        if self.height is None:
            raise ValueError("height is required with points")
        if self.delete_base_face:
            raise ValueError("delete_base_face only applies to faces mode")
        for other_axis, key in _OFFSET_KEYS.items():
            if other_axis != self.axis and not _is_zero_dimension(offsets[key]):
                raise ValueError(
                    f"{key} only applies to axis='{other_axis}'; "
                    f"use {_OFFSET_KEYS[self.axis]} for axis='{self.axis}'"
                )
        return self


class PolygonExtrudeInput(ShapeInput):
    points: list[tuple[Dimension, Dimension]] = Field(
        min_length=3, description="Profile polygon as [x, y] coordinate pairs."
    )
    height: Dimension = Field(description="Extrusion thickness.")
    axis: Literal["x", "y", "z"] = Field(default="z", description="Extrusion axis (profile plane normal).")
    x_offset: Dimension = Field(default=0, description="Base-plane position on X (only for axis='x').")
    y_offset: Dimension = Field(default=0, description="Base-plane position on Y (only for axis='y').")
    z_offset: Dimension = Field(default=0, description="Base-plane position on Z (only for axis='z').")
    holes: list[list[tuple[Dimension, Dimension]]] = Field(
        default_factory=list, description="Optional hole polygons, extruded and subtracted."
    )
    extrude_direction: Literal["up", "down"] = Field(
        default="up", description="Extrusion direction along the axis."
    )
    curve_container: Name | None = Field(
        default=None, description="Curve container name (default '<name>_curves')."
    )

    @model_validator(mode="after")
    def _validate_offsets(self) -> "PolygonExtrudeInput":
        offsets = {
            "x_offset": self.x_offset,
            "y_offset": self.y_offset,
            "z_offset": self.z_offset,
        }
        for other_axis, key in _OFFSET_KEYS.items():
            if other_axis != self.axis and not _is_zero_dimension(offsets[key]):
                raise ValueError(
                    f"{key} only applies to axis='{other_axis}'; "
                    f"use {_OFFSET_KEYS[self.axis]} for axis='{self.axis}'"
                )
        return self


@tool(
    path=("geometry", "create", "rectangle"),
    description="Create a 2D rectangle on a curve in the CST project.",
)
def create_rectangle(args: RectangleInput, ctx: ToolContext) -> dict[str, Any]:
    code = rectangle_block(
        args.name, args.curve_container, args.x_min, args.x_max, args.y_min, args.y_max
    )
    return add_history(ctx, args.project_path, f"Define Rectangle:{args.name}", code)


@tool(
    path=("geometry", "create", "polygon"),
    description="Define a 3D polygon curve from a list of points.",
)
def create_polygon(args: PolygonInput, ctx: ToolContext) -> dict[str, Any]:
    points = [(p[0], p[1], p[2]) for p in args.points]
    code = polygon3d_block(args.name, args.curve_container, points)
    return add_history(ctx, args.project_path, f"Define Polygon3D: {args.name}", code)


@tool(
    path=("geometry", "create", "curve"),
    description="Define an analytical curve using parametric equations.",
)
def create_curve(args: CurveInput, ctx: ToolContext) -> dict[str, Any]:
    code = analytical_curve_block(
        args.name,
        args.curve_container,
        args.law_x,
        args.law_y,
        args.law_z,
        args.param_start,
        args.param_end,
    )
    return add_history(
        ctx, args.project_path, f"Define AnalyticalCurve: {args.name}", code
    )


@tool(
    path=("geometry", "create", "face"),
    description="Create a planar face from a closed curve.",
)
def create_face(args: FaceInput, ctx: ToolContext) -> dict[str, Any]:
    code = face_block(args.component, args.name, args.curves)
    return add_history(ctx, args.project_path, f"Define Face:{args.name}", code)


@tool(
    path=("geometry", "create", "extrude"),
    description="Extrude a 2D profile polygon or picked faces into a 3D solid.",
)
def create_extrude(args: ExtrudeInput, ctx: ToolContext) -> dict[str, Any]:
    if args.faces:
        parsed = [parse_face_spec(face) for face in args.faces]
        picks = ["Pick.ClearAllPicks"] + [
            _pick_face_line(component, solid, face_id)
            for component, solid, face_id in parsed
        ]
        steps: list[tuple[str, str]] = [
            ("Pick:extrude faces", "\n".join(picks)),
            (
                f"Define Extrude:{args.name}",
                extrude_faces_block(
                    args.name,
                    args.component,
                    args.material,
                    args.height,
                    face_count=len(parsed),
                    twist=args.twist,
                    taper=args.taper,
                    delete_base_face=args.delete_base_face,
                    clear_picked_face=args.clear_picked_face,
                ),
            ),
        ]
        refs = [f"{args.component}:{args.name}"] + [
            f"{args.component}:{args.name}_{index}"
            for index in range(1, len(parsed))
        ]
        return add_validated_geometry(ctx, args.project_path, steps, refs=refs)

    offsets = {
        "x_offset": args.x_offset,
        "y_offset": args.y_offset,
        "z_offset": args.z_offset,
    }
    offset, points, holes = normalize_extrude_args(
        args.axis, offsets, args.points, args.holes
    )
    steps = [
        (
            f"Define Extrude:{args.name}",
            extrude_block(
                args.name,
                args.component,
                args.material,
                args.height,
                args.axis,
                offset,
                points,
                twist=args.twist,
                taper=args.taper,
            ),
        )
    ]
    for index, hole in enumerate(holes, start=1):
        hole_name = f"{args.name}_hole{index}"
        validate_name(hole_name, "hole name")
        steps.append(
            (
                f"Define Extrude:{hole_name}",
                extrude_block(
                    hole_name,
                    args.component,
                    args.material,
                    args.height,
                    args.axis,
                    offset,
                    hole,
                    twist=args.twist,
                    taper=args.taper,
                ),
            )
        )
        steps.append(
            (
                f"boolean subtract: {args.name} - {hole_name}",
                subtract_line(
                    f"{args.component}:{args.name}",
                    f"{args.component}:{hole_name}",
                ),
            )
        )
    return add_validated_geometry(
        ctx, args.project_path, steps, refs=[f"{args.component}:{args.name}"]
    )


@tool(
    path=("geometry", "create", "polygon-extrude"),
    description="Create a polygon profile and extrude it along an axis in one step.",
)
def create_polygon_extrude(args: PolygonExtrudeInput, ctx: ToolContext) -> dict[str, Any]:
    offsets = {
        "x_offset": args.x_offset,
        "y_offset": args.y_offset,
        "z_offset": args.z_offset,
    }
    reverse = args.extrude_direction == "down"
    offset, points, holes = normalize_extrude_args(
        args.axis, offsets, args.points, args.holes, reverse=reverse
    )
    curve = args.curve_container or f"{args.name}_curves"
    validate_name(curve, "curve")
    point_fn = _profile_point_fn(args.axis, offset)
    steps: list[tuple[str, str]] = [
        (
            f"New Curve:{curve}",
            f'Curve.NewCurve "{vba_escape(curve, "curve")}"',
        )
    ]

    def add_profile(solid_name: str, item: str, ring: list[tuple[float, float]]) -> None:
        pts3 = [point_fn(point) for point in ring]
        steps.append(
            (
                f"Define Polygon3D:{item}",
                polygon3d_block(item, curve, [*pts3, pts3[0]], version=False),
            )
        )
        steps.append(
            (
                f"Define Extrude:{solid_name}",
                extrude_curve_block(
                    solid_name,
                    args.component,
                    args.material,
                    args.height,
                    curve,
                    item,
                ),
            )
        )

    add_profile(args.name, f"{args.name}_profile", points)
    for index, hole in enumerate(holes, start=1):
        hole_name = f"{args.name}_hole{index}"
        validate_name(hole_name, "hole name")
        add_profile(hole_name, f"{hole_name}_profile", hole)
        steps.append(
            (
                f"boolean subtract: {args.name} - {hole_name}",
                subtract_line(
                    f"{args.component}:{args.name}",
                    f"{args.component}:{hole_name}",
                ),
            )
        )
    return add_validated_geometry(
        ctx, args.project_path, steps, refs=[f"{args.component}:{args.name}"]
    )


class RotateInput(ShapeInput):
    points: list[tuple[Dimension, Dimension]] = Field(
        default_factory=list,
        description=(
            "Profile polygon as [u, v] coordinate pairs in the rotation plane "
            "(profile mode): u along the radial vector, v along the rotation axis."
        ),
    )
    faces: list[FaceSpec] = Field(
        default_factory=list,
        description=(
            "Face to rotate as 'component:name:face_id' (exactly one face; "
            "picked-face mode), cannot be combined with points."
        ),
    )
    angle: Dimension = Field(description="Rotation angle in degrees.")
    axis: Literal["x", "y", "z"] = Field(
        default="z", description="Rotation axis direction, through the origin point."
    )
    origin_x: Dimension = Field(default=0, description="Rotation origin / axis point X.")
    origin_y: Dimension = Field(default=0, description="Rotation origin / axis point Y.")
    origin_z: Dimension = Field(default=0, description="Rotation origin / axis point Z.")
    start_angle: Dimension = Field(
        default=0, description="Start angle in degrees (profile mode only)."
    )
    height: Dimension = Field(
        default=0, description="Helix height along the rotation axis (0 = flat rotation)."
    )
    radius_ratio: Dimension = Field(
        default=1.0, description="Radius ratio after 360 degrees (1.0 = constant radius)."
    )
    steps: int = Field(
        default=0, ge=0, description="NSteps: 0 = analytical shape, >0 = segmented approximation."
    )
    segmented_profile: bool = Field(
        default=False, description="Rotate using the defined number of segments."
    )
    split_closed_edges: bool = Field(
        default=True, description="Split edges of the rotated base face to limit spline complexity."
    )
    simplify_solid: bool = Field(
        default=True, description="Reduce the number of spline faces in the new solid."
    )
    use_advanced_segmented_rotation: bool = Field(
        default=True, description="Use the advanced segmented rotation mode."
    )
    delete_base_face: bool = Field(
        default=False, description="Delete the base face solid after rotation."
    )
    clear_picked_face: bool = Field(
        default=True, description="Clear the picked face after rotation (faces mode)."
    )

    @model_validator(mode="after")
    def _validate_rotate(self) -> "RotateInput":
        if self.faces and self.points:
            raise ValueError(
                "give either points (profile mode) or faces (picked-face mode), not both"
            )
        if not self.faces and not self.points:
            raise ValueError("points or faces is required")
        if self.faces:
            if len(self.faces) != 1:
                raise ValueError("faces mode accepts exactly one face")
            if not _is_zero_dimension(self.start_angle):
                raise ValueError("start_angle only applies to profile (points) mode")
            return self
        if len(self.points) < 3:
            raise ValueError("points must contain at least 3 [u, v] points")
        return self


@tool(
    path=("geometry", "create", "rotate"),
    description=(
        "Create a solid by rotating a 2D profile polygon or a picked face around an axis."
    ),
)
def create_rotate(args: RotateInput, ctx: ToolContext) -> dict[str, Any]:
    origin = (args.origin_x, args.origin_y, args.origin_z)
    if args.faces:
        component, solid, face_id = parse_face_spec(args.faces[0])
        delta = _ROTATE_AXIS_DIR[args.axis]
        end = tuple(
            dimension_combine(coordinate, "+", step) if step else coordinate
            for coordinate, step in zip(origin, delta)
        )
        axis_line = ", ".join(
            dimension_expression(value, field)
            for value, field in zip(
                (*origin, *end),
                ("origin_x", "origin_y", "origin_z", "axis_x", "axis_y", "axis_z"),
            )
        )
        picks = [
            "Pick.ClearAllPicks",
            _pick_face_line(component, solid, face_id),
            f"Pick.AddEdge {axis_line}",
        ]
        steps = [
            ("Pick:rotate face and axis", "\n".join(picks)),
            (
                f"Define Rotate:{args.name}",
                rotate_picks_block(
                    args.name,
                    args.component,
                    args.material,
                    angle=args.angle,
                    height=args.height,
                    radius_ratio=args.radius_ratio,
                    steps=args.steps,
                    segmented_profile=args.segmented_profile,
                    split_closed_edges=args.split_closed_edges,
                    simplify_solid=args.simplify_solid,
                    use_advanced_segmented_rotation=args.use_advanced_segmented_rotation,
                    delete_base_face=args.delete_base_face,
                    clear_picked_face=args.clear_picked_face,
                ),
            ),
        ]
        return add_validated_geometry(
            ctx, args.project_path, steps, refs=[f"{args.component}:{args.name}"]
        )

    ring = _normalize_ring(args.points, "points")
    steps = [
        (
            f"Define Rotate:{args.name}",
            rotate_profile_block(
                args.name,
                args.component,
                args.material,
                ring,
                angle=args.angle,
                start_angle=args.start_angle,
                height=args.height,
                radius_ratio=args.radius_ratio,
                origin=origin,
                axis=args.axis,
                steps=args.steps,
                segmented_profile=args.segmented_profile,
                split_closed_edges=args.split_closed_edges,
                simplify_solid=args.simplify_solid,
                use_advanced_segmented_rotation=args.use_advanced_segmented_rotation,
                delete_base_face=args.delete_base_face,
                clear_picked_face=args.clear_picked_face,
            ),
        )
    ]
    return add_validated_geometry(
        ctx, args.project_path, steps, refs=[f"{args.component}:{args.name}"]
    )


__all__ = [
    "CurveInput",
    "ExtrudeInput",
    "FaceInput",
    "PolygonExtrudeInput",
    "PolygonInput",
    "RectangleInput",
    "RotateInput",
    "analytical_curve_block",
    "create_curve",
    "create_extrude",
    "create_face",
    "create_polygon",
    "create_polygon_extrude",
    "create_rectangle",
    "create_rotate",
    "extrude_block",
    "extrude_curve_block",
    "extrude_faces_block",
    "face_block",
    "normalize_extrude_args",
    "polygon3d_block",
    "rectangle_block",
    "rotate_picks_block",
    "rotate_profile_block",
    "subtract_line",
]
