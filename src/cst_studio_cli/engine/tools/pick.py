from __future__ import annotations

from typing import Any, Literal

from pydantic import Field, model_validator

from ..vba import dimension_expression, vba_escape, vba_int
from .helper import execute_now, parse_kv_rows, query_line, to_scaler
from .registry import Dimension, EntityRef, ProjectInput, ToolContext, tool

ResolveType = Literal["edge", "face"]
PickType = Literal["edge", "face", "point"]


class PickResolveInput(ProjectInput):
    type: ResolveType = Field(description="Geometry element type to resolve: edge or face.")
    solid: EntityRef = Field(description="Solid reference 'component:solid'.")
    x: Dimension = Field(description="Global X coordinate of a point on the element.")
    y: Dimension = Field(description="Global Y coordinate of a point on the element.")
    z: Dimension = Field(description="Global Z coordinate of a point on the element.")


class PickAddInput(ProjectInput):
    type: PickType = Field(description="What to pick: edge, face or point.")
    solid: EntityRef | None = Field(
        default=None,
        description="Solid reference 'component:solid' (required for edge/face, unused for point).",
    )
    x: Dimension | None = Field(default=None, description="Global X coordinate (coordinate mode).")
    y: Dimension | None = Field(default=None, description="Global Y coordinate (coordinate mode).")
    z: Dimension | None = Field(default=None, description="Global Z coordinate (coordinate mode).")
    id: int | None = Field(
        default=None,
        ge=0,
        description="Edge or face id (id mode; alternative to x/y/z).",
    )
    vertex: int | None = Field(
        default=None,
        ge=0,
        description="Start vertex id (edge id mode only).",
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
            if self.solid is not None:
                raise ValueError("solid is not used with type='point'")
            if self.id is not None or self.vertex is not None:
                raise ValueError("id/vertex are not used with type='point'")
            if not has_coords:
                raise ValueError("x, y and z are required with type='point'")
            return self
        if self.solid is None:
            raise ValueError(f"solid is required with type='{self.type}'")
        if has_coords and self.id is not None:
            raise ValueError("use either x/y/z (coordinate mode) or id (id mode), not both")
        if not has_coords and self.id is None:
            raise ValueError("give either x/y/z (coordinate mode) or id (id mode)")
        if self.type == "edge":
            if self.id is not None and self.vertex is None:
                raise ValueError("vertex is required with id mode for type='edge'")
            if self.id is None and self.vertex is not None:
                raise ValueError("vertex is only valid with id mode for type='edge'")
        elif self.vertex is not None:
            raise ValueError("vertex is only valid for type='edge'")
        return self


class PickListInput(ProjectInput):
    pass


class PickClearInput(ProjectInput):
    pass


def _solid_literal(solid: str) -> str:
    return '"' + vba_escape(solid, "solid") + '"'


def _point_args(x: Any, y: Any, z: Any) -> str:
    return (
        f"{dimension_expression(x, 'x')}, "
        f"{dimension_expression(y, 'y')}, "
        f"{dimension_expression(z, 'z')}"
    )


def _resolve_query(solid: str, kind: ResolveType, x: Any, y: Any, z: Any) -> str:
    function = "GetEdgeIdFromPoint" if kind == "edge" else "GetFaceIdFromPoint"
    return "\n".join(
        [
            "Dim cstQPickId As Long",
            "On Error Resume Next",
            "Err.Clear",
            f"cstQPickId = Pick.{function}({_solid_literal(solid)}, {_point_args(x, y, z)})",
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
    description=(
        "Resolve the nearest edge or face id at a global coordinate on a solid "
        "(read-only; does not change the current selection)."
    ),
)
def pick_resolve(args: PickResolveInput, ctx: ToolContext) -> dict[str, Any]:
    element_id = resolve_element_id(ctx, args.solid, args.type, args.x, args.y, args.z)
    if element_id < 0:
        raise ValueError(f"could not resolve {args.type} on solid: {args.solid}")
    payload: dict[str, Any] = {
        "project_path": args.project_path,
        "type": args.type,
        "solid": args.solid,
    }
    payload[f"{args.type}_id"] = element_id
    return payload


@tool(
    path=("pick", "add"),
    description=(
        "Add an edge, face or point to the active CST selection by coordinate or id "
        "(session-only selection state; does not create history)."
    ),
)
def pick_add(args: PickAddInput, ctx: ToolContext) -> dict[str, Any]:
    before = _query_pick_state(ctx)
    lines: list[str] = []
    if args.clear:
        lines.append("Pick.ClearAllPicks")
    if args.type == "point":
        lines.append(
            f"Pick.PickPointFromCoordinates {_point_args(args.x, args.y, args.z)}"
        )
        count_key = "points"
    elif args.type == "edge":
        if args.id is not None:
            lines.append(
                f"Pick.PickEdgeFromId {_solid_literal(str(args.solid))}, "
                f'"{vba_int(args.id, "id")}", "{vba_int(args.vertex, "vertex")}"'
            )
        else:
            lines.append(
                f"Pick.PickEdgeFromPoint {_solid_literal(str(args.solid))}, "
                f"{_point_args(args.x, args.y, args.z)}"
            )
        count_key = "edges"
    else:
        if args.id is not None:
            lines.append(
                f"Pick.PickFaceFromId {_solid_literal(str(args.solid))}, "
                f'"{vba_int(args.id, "id")}"'
            )
        else:
            lines.append(
                f"Pick.PickFaceFromPoint {_solid_literal(str(args.solid))}, "
                f"{_point_args(args.x, args.y, args.z)}"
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

    if args.type in ("edge", "face") and args.id is None:
        try:
            nearest = resolve_element_id(ctx, str(args.solid), args.type, args.x, args.y, args.z)
        except Exception:  # noqa: BLE001 - warning only, the pick already happened
            nearest = None
        picked_id = added["edge_id"] if args.type == "edge" else added["face_id"]
        if nearest >= 0 and nearest != picked_id:
            payload["warning"] = (
                f"point may not lie on the picked {args.type}: picked "
                f"{args.type} {picked_id}, nearest is {nearest}"
            )
    return payload


@tool(
    path=("pick", "list"),
    description="List the edges, faces and points currently picked in the CST session.",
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
    description="Clear all picks (edges, faces and points) in the CST session.",
)
def pick_clear(args: PickClearInput, ctx: ToolContext) -> dict[str, Any]:
    executed = execute_now(ctx, args.project_path, "Pick.ClearAllPicks", validate=True)
    return {
        "project_path": args.project_path,
        "cleared": True,
        "entrypoint": executed["entrypoint"],
    }


__all__ = [
    "PickAddInput",
    "resolve_element_id",
    "PickClearInput",
    "PickListInput",
    "PickResolveInput",
    "pick_add",
    "pick_clear",
    "pick_list",
    "pick_resolve",
]
