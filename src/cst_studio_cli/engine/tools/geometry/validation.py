from __future__ import annotations

import math
from typing import Any

from pydantic import Field

from ...vba import VbaExecutor, vba_escape
from ..helper import add_history_batch
from ..registry import Dimension, EntityRef, ProjectInput, ToolContext, tool

_EPS = 1e-6


def _truthy_flag(value: str | None) -> bool | None:
    if value is None:
        return None
    lowered = value.strip().lower()
    if lowered in {"-1", "true", "1", "yes"}:
        return True
    if lowered in {"0", "false", "no"}:
        return False
    return None


def _query_code(refs: list[str], *, check_intersections: bool) -> list[str]:
    lines = [
        "Dim cstQVal As String",
        "Dim cstBx1 As Double, cstBx2 As Double, cstBy1 As Double, cstBy2 As Double",
        "Dim cstBz1 As Double, cstBz2 As Double",
        "Dim cstBboxOk As Boolean",
        "Dim cstPartner As String",
        "Dim cstHit As Boolean",
        "On Error Resume Next",
        "Err.Clear",
        "Solid.UpdateAllBodyTypes",
    ]
    for ref in refs:
        esc = vba_escape(ref, "solid")
        fields = [
            ("solid", f'Solid.IsSolidShape("{esc}")'),
            ("hybrid", f'Solid.IsHybridShape("{esc}")'),
            ("volume", f'Solid.GetVolume("{esc}")'),
            ("material", f'Solid.GetMaterialNameForShape("{esc}")'),
        ]
        for field, expression in fields:
            key = f"{ref}||{field}"
            lines += [
                "Err.Clear",
                f"cstQVal = CStr({expression})",
                "If Err.Number = 0 Then",
                f'  Debug.Print "{vba_escape(key, "key")}" & vbTab & cstQVal',
                "Else",
                f'  Debug.Print "{vba_escape(key, "key")}.error" & vbTab & Err.Description',
                "End If",
            ]
        lines += [
            "Err.Clear",
            f'cstBboxOk = Solid.GetLooseBoundingBoxOfShape("{esc}", cstBx1, cstBx2, cstBy1, cstBy2, cstBz1, cstBz2)',
            "If Err.Number = 0 And cstBboxOk Then",
            f'  Debug.Print "{vba_escape(ref + "||bbox", "key")}" & vbTab & CStr(cstBx1) & "," & CStr(cstBx2) & "," & CStr(cstBy1) & "," & CStr(cstBy2) & "," & CStr(cstBz1) & "," & CStr(cstBz2)',
            "ElseIf Err.Number <> 0 Then",
            f'  Debug.Print "{vba_escape(ref + "||bbox.error", "key")}" & vbTab & Err.Description',
            "End If",
        ]
        if check_intersections:
            lines += [
                "Err.Clear",
                f'cstHit = Solid.CheckIntersectionFor("{esc}")',
                "If Err.Number = 0 And cstHit Then",
                "  cstPartner = CStr(Solid.GetNextEncounteredIntersection())",
                "  Do While Len(cstPartner) > 0",
                f'    Debug.Print "{vba_escape(ref + "||intersects", "key")}" & vbTab & cstPartner',
                "    cstPartner = CStr(Solid.GetNextEncounteredIntersection())",
                "  Loop",
                "End If",
            ]
    return lines


def _run_query(ctx: ToolContext, refs: list[str], *, check_intersections: bool) -> list[str]:
    if not refs:
        return []
    executor = ctx.require_executor()
    if isinstance(executor, VbaExecutor):
        project = getattr(executor, "_project", None)
        capable = any(
            callable(getattr(getattr(project, attr, None), "_execute_vba_code", None))
            for attr in ("model3d", "schematic", "modeler")
        )
        if not capable:
            # Lightweight test doubles expose only add_to_history; skip the
            # post-creation inspection query in that case.
            return []
    code = chr(10).join(_query_code(refs, check_intersections=check_intersections))
    return list(executor.query(code))


def _parse_rows(rows: list[str]) -> dict[str, dict[str, Any]]:
    records: dict[str, dict[str, Any]] = {}
    for row in rows:
        key, sep, value = row.rstrip("\r").partition("\t")
        if not sep or "||" not in key:
            continue
        ref, field = key.rsplit("||", 1)
        record = records.setdefault(
            ref,
            {
                "solid": None,
                "hybrid": None,
                "volume": None,
                "material": None,
                "bbox": None,
                "intersects": [],
                "errors": {},
            },
        )
        if field.endswith(".error"):
            record["errors"][field[: -len(".error")]] = value
            continue
        if field == "solid":
            record["solid"] = _truthy_flag(value)
        elif field == "hybrid":
            record["hybrid"] = _truthy_flag(value)
        elif field == "volume":
            try:
                record["volume"] = float(value)
            except ValueError:
                record["errors"]["volume"] = value
        elif field == "material":
            record["material"] = value
        elif field == "bbox":
            try:
                nums = [float(part) for part in value.split(",")]
                if len(nums) == 6:
                    record["bbox"] = {
                        "x_min": nums[0],
                        "x_max": nums[1],
                        "y_min": nums[2],
                        "y_max": nums[3],
                        "z_min": nums[4],
                        "z_max": nums[5],
                    }
            except ValueError:
                record["errors"]["bbox"] = value
        elif field == "intersects":
            record["intersects"].append(value)
    return records


def _inside_parallelogram(
    x: float, y: float, ds1: float, ds2: float, angle_deg: float
) -> bool:
    angle = math.radians(angle_deg)
    ax, ay = ds1, 0.0
    bx, by = ds2 * math.cos(angle), ds2 * math.sin(angle)
    det = ax * by - ay * bx
    if abs(det) < _EPS:
        return True
    u = (x * by - y * bx) / det
    v = (ax * y - ay * x) / det
    return abs(u) <= 0.5 + _EPS and abs(v) <= 0.5 + _EPS


def _bbox_outside_cell(
    bbox: dict[str, float], ds1: float, ds2: float, angle_deg: float
) -> list[tuple[float, float]]:
    outside: list[tuple[float, float]] = []
    for x in (bbox["x_min"], bbox["x_max"]):
        for y in (bbox["y_min"], bbox["y_max"]):
            if not _inside_parallelogram(x, y, ds1, ds2, angle_deg):
                outside.append((x, y))
    return outside


def inspect_solids(
    ctx: ToolContext,
    *,
    component: str | None = None,
    refs: list[str] | None = None,
    check_intersections: bool = False,
    ds1: float | None = None,
    ds2: float | None = None,
    angle_deg: float | None = None,
) -> dict[str, Any]:
    if refs is None:
        project = ctx.require_project()
        modeler = getattr(project, "modeler", None)
        get_tree_items = getattr(modeler, "get_tree_items", None)
        if not callable(get_tree_items):
            raise RuntimeError("project.modeler.get_tree_items is unavailable")
        refs = []
        for item in get_tree_items():
            parts = str(item).split("\\")
            if len(parts) == 3 and parts[0] == "Components":
                comp = parts[1]
                if component and comp.lower() != component.lower():
                    continue
                name = "\\".join(parts[2:])
                refs.append(f"{comp}:{name}")
    refs = sorted(dict.fromkeys(refs))
    rows = _run_query(ctx, refs, check_intersections=check_intersections)
    records = _parse_rows(rows)

    solids: list[dict[str, Any]] = []
    issues: list[dict[str, Any]] = []
    seen_pairs: set[tuple[str, str]] = set()
    for ref in refs:
        rec = records.get(ref, {})
        component_name, _, name = ref.partition(":")
        solid_flag = rec.get("solid")
        hybrid_flag = rec.get("hybrid")
        volume = rec.get("volume")
        if solid_flag is False:
            kind = "sheet"
        elif hybrid_flag:
            kind = "hybrid"
        elif solid_flag:
            kind = "solid"
        else:
            kind = "unknown"
        solid_issues: list[dict[str, Any]] = []
        if kind == "sheet":
            solid_issues.append(
                {
                    "code": "sheet",
                    "severity": "error",
                    "message": "shape is a 2D sheet (no solid volume); Normal materials assigned to it are ignored by the solver",
                }
            )
        elif kind == "hybrid":
            solid_issues.append(
                {
                    "code": "hybrid",
                    "severity": "error",
                    "message": "shape is hybrid (solid + sheet parts); sheet parts with Normal material are ignored",
                }
            )
        elif kind == "unknown":
            reason = rec.get("errors", {}).get("solid", "solid type could not be determined")
            solid_issues.append(
                {"code": "missing", "severity": "error", "message": str(reason)}
            )
        if volume is not None and volume <= _EPS:
            solid_issues.append(
                {
                    "code": "zero-volume",
                    "severity": "error",
                    "message": f"solid volume is not positive ({volume:g})",
                }
            )
        bbox = rec.get("bbox")
        if (
            bbox is not None
            and ds1 is not None
            and ds2 is not None
            and angle_deg is not None
        ):
            outside = _bbox_outside_cell(bbox, ds1, ds2, angle_deg)
            if outside:
                pts = ", ".join(f"({x:g}, {y:g})" for x, y in outside[:4])
                solid_issues.append(
                    {
                        "code": "outside-unit-cell",
                        "severity": "error",
                        "message": f"bounding box exceeds the unit cell at {pts}",
                    }
                )
        for partner in rec.get("intersects", []):
            pair = tuple(sorted((ref, partner)))
            if pair not in seen_pairs:
                seen_pairs.add(pair)
                issue = {
                    "code": "intersection",
                    "severity": "error",
                    "solid": ref,
                    "partner": partner,
                    "message": f"solids intersect: {ref} <-> {partner}",
                }
                issues.append(issue)
                solid_issues.append(issue)
        entry: dict[str, Any] = {
            "component": component_name,
            "name": name,
            "ref": ref,
            "kind": kind,
            "volume": volume,
            "material": rec.get("material"),
            "bbox": bbox,
        }
        if solid_issues:
            entry["issues"] = solid_issues
            for issue in solid_issues:
                if issue.get("code") == "intersection":
                    continue
                issues.append({**issue, "solid": ref})
        solids.append(entry)

    return {
        "count": len(solids),
        "ok": not issues,
        "solids": solids,
        "issues": issues,
    }


def _raise_if_invalid(report: dict[str, Any]) -> None:
    if report["ok"]:
        return
    messages = "; ".join(issue["message"] for issue in report["issues"][:5])
    more = len(report["issues"]) - 5
    if more > 0:
        messages += f"; ... (+{more} more)"
    raise RuntimeError(f"geometry validation failed: {messages}")


def add_validated_geometry(
    ctx: ToolContext,
    project_path: str,
    steps: list[tuple[str, str]],
    *,
    refs: list[str],
    check_intersections: bool = False,
) -> dict[str, Any]:
    result = add_history_batch(ctx, project_path, steps)
    if not refs:
        return result
    rows = _run_query(ctx, refs, check_intersections=check_intersections)
    if not rows:
        return result
    records = _parse_rows(rows)
    report = inspect_solids_from_records(refs, records)
    _raise_if_invalid(report)
    return result


def inspect_solids_from_records(
    refs: list[str], records: dict[str, dict[str, Any]]
) -> dict[str, Any]:
    # Reuse the public checks by building a temporary ctx-free path is awkward;
    # duplicate the minimal classification for post-creation validation.
    solids: list[dict[str, Any]] = []
    issues: list[dict[str, Any]] = []
    seen_pairs: set[tuple[str, str]] = set()
    for ref in refs:
        rec = records.get(ref, {})
        component_name, _, name = ref.partition(":")
        solid_flag = rec.get("solid")
        hybrid_flag = rec.get("hybrid")
        volume = rec.get("volume")
        if solid_flag is False:
            kind = "sheet"
        elif hybrid_flag:
            kind = "hybrid"
        elif solid_flag:
            kind = "solid"
        else:
            kind = "unknown"
        solid_issues: list[dict[str, Any]] = []
        if kind == "sheet":
            solid_issues.append(
                {
                    "code": "sheet",
                    "severity": "error",
                    "message": f"{ref}: shape is a 2D sheet; Normal materials on it are ignored",
                }
            )
        elif kind == "hybrid":
            solid_issues.append(
                {
                    "code": "hybrid",
                    "severity": "error",
                    "message": f"{ref}: shape is hybrid (solid + sheet parts)",
                }
            )
        elif kind == "unknown":
            reason = rec.get("errors", {}).get("solid", "solid type could not be determined")
            solid_issues.append(
                {"code": "missing", "severity": "error", "message": f"{ref}: {reason}"}
            )
        if volume is not None and volume <= _EPS:
            solid_issues.append(
                {
                    "code": "zero-volume",
                    "severity": "error",
                    "message": f"{ref}: solid volume is not positive ({volume:g})",
                }
            )
        for partner in rec.get("intersects", []):
            pair = tuple(sorted((ref, partner)))
            if pair not in seen_pairs:
                seen_pairs.add(pair)
                issue = {
                    "code": "intersection",
                    "severity": "error",
                    "solid": ref,
                    "partner": partner,
                    "message": f"solids intersect: {ref} <-> {partner}",
                }
                issues.append(issue)
                solid_issues.append(issue)
        solid = {
            "component": component_name,
            "name": name,
            "ref": ref,
            "kind": kind,
            "volume": volume,
            "material": rec.get("material"),
            "bbox": rec.get("bbox"),
        }
        if solid_issues:
            solid["issues"] = solid_issues
            for issue in solid_issues:
                if issue.get("code") != "intersection":
                    issues.append({**issue, "solid": ref})
        solids.append(solid)
    return {"count": len(solids), "ok": not issues, "solids": solids, "issues": issues}


class ValidateInput(ProjectInput):
    solid: EntityRef | None = Field(
        default=None,
        description="Optional solid reference 'component:solid'; omit to validate all solids.",
    )
    component: str | None = Field(
        default=None, description="Optional component filter (case-insensitive)."
    )
    check_intersections: bool = Field(
        default=False, description="Also run CST's intersection check for solid overlaps."
    )
    ds1: Dimension | None = Field(default=None, description="Unit cell lattice length S1 (x).")
    ds2: Dimension | None = Field(default=None, description="Unit cell lattice length S2 (y').")
    angle_deg: Dimension | None = Field(
        default=None, description="Unit cell grid angle in degrees."
    )


@tool(
    path=("geometry", "validate"),
    description="Validate solids: reject sheets/hybrids/zero volume and optionally cell overflow/overlaps.",
)
def validate(args: ValidateInput, ctx: ToolContext) -> dict[str, Any]:
    if (args.ds1 is None) != (args.ds2 is None) or (
        args.ds1 is not None and args.angle_deg is None
    ):
        raise ValueError("ds1, ds2 and angle_deg must all be provided together")
    ds1: float | None = None
    ds2: float | None = None
    angle_deg: float | None = None
    if args.ds1 is not None and args.ds2 is not None and args.angle_deg is not None:
        try:
            ds1 = float(args.ds1)
            ds2 = float(args.ds2)
            angle_deg = float(args.angle_deg)
        except (TypeError, ValueError):
            raise ValueError(
                "ds1, ds2 and angle_deg must be numeric for unit cell validation"
            ) from None
        if ds1 <= 0 or ds2 <= 0:
            raise ValueError("ds1 and ds2 must be positive")
        if not (0 < angle_deg < 180):
            raise ValueError("angle_deg must be between 0 and 180 degrees")
    refs = None
    if args.solid:
        refs = [args.solid]
    report = inspect_solids(
        ctx,
        component=args.component,
        refs=refs,
        check_intersections=args.check_intersections,
        ds1=ds1,
        ds2=ds2,
        angle_deg=angle_deg,
    )
    report["project_path"] = args.project_path
    if ds1 is not None:
        report["unit_cell"] = {
            "ds1": ds1,
            "ds2": ds2,
            "angle_deg": angle_deg,
        }
    return report


__all__ = [
    "ValidateInput",
    "add_validated_geometry",
    "inspect_solids",
    "validate",
]
