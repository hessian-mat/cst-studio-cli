from __future__ import annotations

from typing import Any, Literal

from pydantic import Field, model_validator

from ..vba import (
    VbaValidationError,
    dimension_expression,
    validate_name,
    vba_escape,
    vba_int,
)
from .helper import execute_now, parse_kv_rows, query_line, to_scaler
from .registry import Dimension, EntityRef, PointSpec, ProjectInput, ToolContext, tool

ResolveType = Literal["edge", "face"]
PickType = Literal["edge", "face", "point"]


class PickResolveInput(ProjectInput):
    type: ResolveType = Field(description="Geometry element type to resolve: edge or face.")
    at: PointSpec = Field(
        description="Point spec 'component:solid@x,y,z' on the element."
    )


class PickAddInput(ProjectInput):
    type: PickType = Field(description="What to pick: edge, face or point.")
    at: PointSpec | None = Field(
        default=None,
        description="Edge/face point spec 'component:solid@x,y,z' (coordinate mode).",
    )
    solid: EntityRef | None = Field(
        default=None,
        description="Solid reference 'component:solid' (id mode only).",
    )
    id: int | None = Field(
        default=None,
        ge=0,
        description="Edge or face id (id mode).",
    )
    vertex: int | None = Field(
        default=None,
        ge=0,
        description="Start vertex id (edge id mode only).",
    )
    x: Dimension | None = Field(
        default=None, description="Global X coordinate (type='point' only)."
    )
    y: Dimension | None = Field(
        default=None, description="Global Y coordinate (type='point' only)."
    )
    z: Dimension | None = Field(
        default=None, description="Global Z coordinate (type='point' only)."
    )
    clear: bool = Field(
        default=False,
        description="Clear existing picks before adding this one.",
    )

    @model_validator(mode="after")
    def _check_args(self) -> "PickAddInput":
        given = [self.x is not None, self.y is not None, self.z is not None]
        if any(given) and not all(given):
            raise ValueError("x, y and z must be given together")
        has_coords = all(given)
        if self.type == "point":
            if self.at is not None:
                raise ValueError("at is not used with type='point'; use x/y/z")
            if self.solid is not None or self.id is not None or self.vertex is not None:
                raise ValueError("solid/id/vertex are not used with type='point'")
            if not has_coords:
                raise ValueError("x, y and z are required with type='point'")
            return self
        if has_coords:
            raise ValueError(
                "x, y and z only apply to type='point'; use at 'component:solid@x,y,z'"
            )
        if self.at is not None and self.id is not None:
            raise ValueError("use either at (coordinate mode) or id (id mode), not both")
        if self.at is None and self.id is None:
            raise ValueError(
                "give at 'component:solid@x,y,z' (coordinate mode) or id (id mode)"
            )
        if self.at is not None:
            if self.solid is not None or self.vertex is not None:
                raise ValueError("solid/vertex only apply to id mode")
            return self
        if self.solid is None:
            raise ValueError(f"solid is required with id mode for type='{self.type}'")
        if self.type == "edge":
            if self.vertex is None:
                raise ValueError("vertex is required with id mode for type='edge'")
        elif self.vertex is not None:
            raise ValueError("vertex is only valid for type='edge'")
        return self


class PickListInput(ProjectInput):
    pass


class PickClearInput(ProjectInput):
    pass


CLEAR_PICKS_STEP: tuple[str, str] = ("Clear picks", "Pick.ClearAllPicks")


def solid_literal(solid: str) -> str:
    return '"' + vba_escape(solid, "solid") + '"'


def point_args(x: Any, y: Any, z: Any) -> str:
    return (
        f"{dimension_expression(x, 'x')}, "
        f"{dimension_expression(y, 'y')}, "
        f"{dimension_expression(z, 'z')}"
    )


def parse_point_spec(spec: str) -> tuple[str, str, tuple[str, str, str]]:
    ref, marker, coords = spec.partition("@")
    parts = ref.split(":")
    if not marker or len(parts) != 2:
        raise VbaValidationError(f"point spec must be 'component:solid@x,y,z', got {spec!r}")
    component, solid = parts
    validate_name(component, "component")
    validate_name(solid, "solid")
    xyz = [part.strip() for part in coords.split(",")]
    if len(xyz) != 3 or any(not part for part in xyz):
        raise VbaValidationError(f"point coordinates must be 'x,y,z', got {coords!r}")
    values = tuple(dimension_expression(part, "point coordinate") for part in xyz)
    return component, solid, (values[0], values[1], values[2])


def parse_edge_spec(
    spec: str,
) -> tuple[str, str, tuple[str, str, str] | None, tuple[int, int] | None]:
    if "@" in spec:
        component, solid, coords = parse_point_spec(spec)
        return component, solid, coords, None
    parts = spec.split(":")
    if len(parts) != 4:
        raise VbaValidationError(
            "edge spec must be 'component:solid@x,y,z' or "
            f"'component:solid:edge_id:vertex_id', got {spec!r}"
        )
    component, solid, edge_text, vertex_text = parts
    validate_name(component, "component")
    validate_name(solid, "solid")
    edge_id = vba_int(edge_text, "edge_id")
    vertex_id = vba_int(vertex_text, "vertex_id")
    if edge_id < 0 or vertex_id < 0:
        raise VbaValidationError(f"edge_id and vertex_id must be non-negative, got {spec!r}")
    return component, solid, None, (edge_id, vertex_id)


def pick_edge_specs_code(specs: list[str]) -> str:
    lines = ["Pick.ClearAllPicks"]
    for spec in specs:
        component, solid, coords, ids = parse_edge_spec(spec)
        ref = f"{component}:{solid}"
        if coords is not None:
            lines.append(
                f"Pick.PickEdgeFromPoint {solid_literal(ref)}, {point_args(*coords)}"
            )
        else:
            assert ids is not None
            edge_id, vertex_id = ids
            lines.append(
                f"Pick.PickEdgeFromId {solid_literal(ref)}, "
                f'"{edge_id}", "{vertex_id}"'
            )
    return "\n".join(lines)


def pick_face_line(component: str, solid: str, face_id: str = "1") -> str:
    ref = f"{component}:{solid}"
    return (
        f'Pick.PickFaceFromId {solid_literal(ref)}, '
        f'"{vba_escape(face_id, "face_id")}"'
    )


def pick_faces_code(faces: list[tuple[str, str, str]]) -> str:
    lines = ["Pick.ClearAllPicks"]
    lines.extend(
        pick_face_line(component, solid, face_id)
        for component, solid, face_id in faces
    )
    return "\n".join(lines)


def pick_edges_code(edges: list[tuple[str, str, Any, Any, Any]]) -> str:
    lines = ["Pick.ClearAllPicks"]
    for component, solid, x, y, z in edges:
        ref = f"{component}:{solid}"
        lines.append(
            f"Pick.PickEdgeFromPoint {solid_literal(ref)}, {point_args(x, y, z)}"
        )
    return "\n".join(lines)


def _resolve_query(solid: str, kind: ResolveType, x: Any, y: Any, z: Any) -> str:
    function = "GetEdgeIdFromPoint" if kind == "edge" else "GetFaceIdFromPoint"
    return "\n".join(
        [
            "Dim cstQPickId As Long",
            "On Error Resume Next",
            "Err.Clear",
            f"cstQPickId = Pick.{function}({solid_literal(solid)}, {point_args(x, y, z)})",
            "If Err.Number = 0 Then",
            '  Debug.Print "id" & vbTab & CStr(cstQPickId)',
            "Else",
            '  Debug.Print "id.error" & vbTab & Err.Description',
            "End If",
        ]
    )


def resolve_element_id(
    ctx: ToolContext, solid: str, kind: ResolveType, x: Any, y: Any, z: Any
) -> int:
    rows = query_line(ctx, _resolve_query(solid, kind, x, y, z))
    values, errors = parse_kv_rows(rows)
    if "id" in errors:
        raise RuntimeError(errors["id"])
    if "id" not in values:
        raise RuntimeError("pick resolve query returned no result")
    element_id = to_scaler(values["id"])
    if not isinstance(element_id, int):
        raise RuntimeError(f"pick resolve returned an invalid id: {values['id']!r}")
    return element_id


def _pick_state_query() -> list[str]:
    return [
        "Dim cstQCount As Long",
        "Dim cstQIdx As Long",
        "Dim cstQShape As String",
        "Dim cstQEdge As Long",
        "Dim cstQVertex As Long",
        "Dim cstQFace As Long",
        "Dim cstQArea As Double",
        "Dim cstQPointX As Double",
        "Dim cstQPointY As Double",
        "Dim cstQPointZ As Double",
        "",
        "cstQCount = Pick.GetNumberOfPickedEdges",
        'Debug.Print "count.edges" & vbTab & CStr(cstQCount)',
        "For cstQIdx = 0 To cstQCount - 1",
        "  cstQShape = Pick.GetPickedEdgeByIndex(cstQIdx, cstQEdge, cstQVertex)",
        '  Debug.Print "edge" & vbTab & CStr(cstQIdx) & vbTab & cstQShape & vbTab & CStr(cstQEdge) & vbTab & CStr(cstQVertex)',
        "Next",
        "",
        "cstQCount = Pick.GetNumberOfPickedFaces",
        'Debug.Print "count.faces" & vbTab & CStr(cstQCount)',
        "For cstQIdx = 0 To cstQCount - 1",
        "  cstQShape = Pick.GetPickedFaceByIndex(cstQIdx, cstQFace)",
        "  cstQArea = Pick.GetPickedFaceAreaByIndex(cstQIdx)",
        '  Debug.Print "face" & vbTab & CStr(cstQIdx) & vbTab & cstQShape & vbTab & CStr(cstQFace) & vbTab & CStr(cstQArea)',
        "Next",
        "",
        "cstQCount = Pick.GetNumberOfPickedPoints",
        'Debug.Print "count.points" & vbTab & CStr(cstQCount)',
        "For cstQIdx = 0 To cstQCount - 1",
        "  cstQPointX = Pick.GetPickpointCoordinatesCompByIndex(cstQIdx, 0)",
        "  cstQPointY = Pick.GetPickpointCoordinatesCompByIndex(cstQIdx, 1)",
        "  cstQPointZ = Pick.GetPickpointCoordinatesCompByIndex(cstQIdx, 2)",
        '  Debug.Print "point" & vbTab & CStr(cstQIdx) & vbTab & CStr(cstQPointX) & vbTab & CStr(cstQPointY) & vbTab & CStr(cstQPointZ)',
        "Next",
    ]


def _empty_state() -> dict[str, Any]:
    return {
        "edges": [],
        "faces": [],
        "points": [],
        "counts": {"edges": 0, "faces": 0, "points": 0},
    }


def _parse_pick_state(rows: list[str]) -> dict[str, Any]:
    state = _empty_state()
    for row in rows:
        parts = [part.strip() for part in row.rstrip("\r\n").split("\t")]
        if not parts:
            continue
        key = parts[0]
        if key == "count.edges" and len(parts) >= 2:
            state["counts"]["edges"] = int(to_scaler(parts[1]))
        elif key == "count.faces" and len(parts) >= 2:
            state["counts"]["faces"] = int(to_scaler(parts[1]))
        elif key == "count.points" and len(parts) >= 2:
            state["counts"]["points"] = int(to_scaler(parts[1]))
        elif key == "edge" and len(parts) >= 5:
            state["edges"].append(
                {
                    "solid": parts[2],
                    "edge_id": int(to_scaler(parts[3])),
                    "vertex_id": int(to_scaler(parts[4])),
                }
            )
        elif key == "face" and len(parts) >= 5:
            state["faces"].append(
                {
                    "solid": parts[2],
                    "face_id": int(to_scaler(parts[3])),
                    "area": to_scaler(parts[4]),
                }
            )
        elif key == "point" and len(parts) >= 5:
            state["points"].append(
                {
                    "x": to_scaler(parts[2]),
                    "y": to_scaler(parts[3]),
                    "z": to_scaler(parts[4]),
                }
            )
    for kind, key in (("edges", "edges"), ("faces", "faces"), ("points", "points")):
        if state["counts"][kind] != len(state[key]):
            raise RuntimeError(
                f"pick state is inconsistent: reported {state['counts'][kind]} "
                f"{kind} but listed {len(state[key])}"
            )
    return state


def _query_pick_state(ctx: ToolContext) -> dict[str, Any]:
    return _parse_pick_state(query_line(ctx, _pick_state_query()))


@tool(
    path=("pick", "resolve"),
    description="Resolve an edge or face id at a point on a solid.",
)
def pick_resolve(args: PickResolveInput, ctx: ToolContext) -> dict[str, Any]:
    component, solid_name, (x, y, z) = parse_point_spec(args.at)
    solid_ref = f"{component}:{solid_name}"
    element_id = resolve_element_id(ctx, solid_ref, args.type, x, y, z)
    if element_id < 0:
        raise ValueError(f"could not resolve {args.type} on solid: {solid_ref}")
    payload: dict[str, Any] = {
        "project_path": args.project_path,
        "type": args.type,
        "solid": solid_ref,
    }
    payload[f"{args.type}_id"] = element_id
    return payload


@tool(
    path=("pick", "add"),
    description="Add an edge, face or point to the CST selection.",
)
def pick_add(args: PickAddInput, ctx: ToolContext) -> dict[str, Any]:
    before = _query_pick_state(ctx)
    lines: list[str] = []
    if args.clear:
        lines.append("Pick.ClearAllPicks")
    solid_ref: str | None = None
    px = py = pz = None
    if args.type == "point":
        lines.append(f"Pick.PickPointFromCoordinates {point_args(args.x, args.y, args.z)}")
        count_key = "points"
    else:
        if args.at is not None:
            component, solid_name, (px, py, pz) = parse_point_spec(args.at)
            solid_ref = f"{component}:{solid_name}"
        else:
            solid_ref = str(args.solid)
        if args.type == "edge":
            if args.id is not None:
                lines.append(
                    f"Pick.PickEdgeFromId {solid_literal(solid_ref)}, "
                    f'"{vba_int(args.id, "id")}", "{vba_int(args.vertex, "vertex")}"'
                )
            else:
                lines.append(
                    f"Pick.PickEdgeFromPoint {solid_literal(solid_ref)}, "
                    f"{point_args(px, py, pz)}"
                )
            count_key = "edges"
        else:
            if args.id is not None:
                lines.append(
                    f"Pick.PickFaceFromId {solid_literal(solid_ref)}, "
                    f'"{vba_int(args.id, "id")}"'
                )
            else:
                lines.append(
                    f"Pick.PickFaceFromPoint {solid_literal(solid_ref)}, "
                    f"{point_args(px, py, pz)}"
                )
            count_key = "faces"

    executed = execute_now(ctx, args.project_path, "\n".join(lines), validate=True)
    after = _query_pick_state(ctx)

    expected = 1 if args.clear else before["counts"][count_key] + 1
    actual = after["counts"][count_key]
    if actual != expected:
        raise RuntimeError(
            f"pick did not add a {args.type}: expected {expected} picked "
            f"{count_key}, got {actual}"
        )
    added = dict(after[count_key][-1])
    added = {"type": args.type, **added}

    payload: dict[str, Any] = {
        "project_path": args.project_path,
        "picked": dict(after["counts"]),
        "added": added,
        "entrypoint": executed["entrypoint"],
    }

    if args.type in ("edge", "face") and args.at is not None:
        try:
            nearest = resolve_element_id(ctx, str(solid_ref), args.type, px, py, pz)
        except Exception:  # noqa: BLE001 - warning only, the pick already happened
            nearest = None
        picked_id = added["edge_id"] if args.type == "edge" else added["face_id"]
        if nearest is not None and nearest >= 0 and nearest != picked_id:
            payload["warning"] = (
                f"point may not lie on the picked {args.type}: picked "
                f"{args.type} {picked_id}, nearest is {nearest}"
            )
    return payload


@tool(
    path=("pick", "list"),
    description="List picked edges, faces and points.",
)
def pick_list(args: PickListInput, ctx: ToolContext) -> dict[str, Any]:
    state = _query_pick_state(ctx)
    return {
        "project_path": args.project_path,
        "edges": state["edges"],
        "faces": state["faces"],
        "points": state["points"],
        "counts": state["counts"],
    }


@tool(
    path=("pick", "clear"),
    description="Clear all picks in the CST session.",
)
def pick_clear(args: PickClearInput, ctx: ToolContext) -> dict[str, Any]:
    executed = execute_now(ctx, args.project_path, "Pick.ClearAllPicks", validate=True)
    return {
        "project_path": args.project_path,
        "cleared": True,
        "entrypoint": executed["entrypoint"],
    }


__all__ = [
    "CLEAR_PICKS_STEP",
    "PickAddInput",
    "PickClearInput",
    "PickListInput",
    "PickResolveInput",
    "parse_edge_spec",
    "parse_point_spec",
    "pick_add",
    "pick_clear",
    "pick_edge_specs_code",
    "pick_edges_code",
    "pick_face_line",
    "pick_faces_code",
    "pick_list",
    "pick_resolve",
    "point_args",
    "resolve_element_id",
    "solid_literal",
]
