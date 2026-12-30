from __future__ import annotations

from dataclasses import dataclass

import pytest

from cst_studio_cli.engine.tools.registry import ToolContext, get_tool
from cst_studio_cli.engine.vba import validate_vba_input


@dataclass
class FakeResult:
    label: str | None = None
    entrypoint: str = "fake"


class FakeExecutor:
    def __init__(self, query_rows: list[str] | None = None) -> None:
        self.history: list[tuple[str, str]] = []
        self.queries: list[str] = []
        self.query_rows = list(query_rows or [])

    def add_history(self, code: str, *, label: str | None = None, **_kwargs):
        self.history.append((label or "", code))
        return FakeResult(label=label or "cst_cli_1")


    def query(self, code: str, **_kwargs) -> list[str]:
        self.queries.append(code)
        return list(self.query_rows)


class FakeModeler:
    def __init__(self, items: list[str]) -> None:
        self.items = items

    def get_tree_items(self) -> list[str]:
        return list(self.items)


class FakeProject:
    def __init__(self, items: list[str]) -> None:
        self.modeler = FakeModeler(items)


BASE = {"project_path": "demo.cst"}


def run(name: str, payload: dict, rows: list[str], items: list[str] | None = None):
    tool_def = get_tool(name)
    args = tool_def.input_model.model_validate(payload)
    executor = FakeExecutor(query_rows=rows)
    project = FakeProject(items or [])
    result = tool_def.handler(args, ToolContext(project=project, executor=executor))
    for _, code in executor.history:
        validate_vba_input(code)
    for code in executor.queries:
        validate_vba_input(code)
    return result, executor


def solid_rows(ref: str, *, solid: int = -1, hybrid: int = 0, volume: float = 10.0,
               material: str = "Quartz", bbox: tuple[float, ...] = (-1, 1, -1, 1, 0, 2)) -> list[str]:
    return [
        f"{ref}||solid\t{solid}",
        f"{ref}||hybrid\t{hybrid}",
        f"{ref}||volume\t{volume}",
        f"{ref}||material\t{material}",
        f"{ref}||bbox\t" + ",".join(str(x) for x in bbox),
    ]


def test_geometry_validate_reports_solid_and_sheet() -> None:
    rows = solid_rows("FSS:yig", material="YIG", volume=335.3) + solid_rows(
        "FSS:sheet", solid=0, volume=0, material="Quartz"
    )
    result, ex = run(
        "geometry validate",
        BASE,
        rows,
        items=[
            "Components\\FSS\\yig",
            "Components\\FSS\\sheet",
            "Components\\FSS\\yig\\faces",
            "1D Results\\S-Parameters\\S1,1",
        ],
    )
    assert result["count"] == 2
    assert result["ok"] is False
    kinds = {item["ref"]: item["type"] for item in result["solids"]}
    assert kinds == {"FSS:yig": "solid", "FSS:sheet": "sheet"}
    codes = {(issue["code"], issue.get("solid")) for issue in result["issues"]}
    assert ("sheet", "FSS:sheet") in codes
    assert ("zero-volume", "FSS:sheet") in codes
    # The inspection VBA is safe and asks CST for the solid checks.
    query = ex.queries[0]
    assert "Solid.UpdateAllBodyTypes" in query
    assert "Solid.IsSolidShape" in query
    assert "Solid.GetMaterialNameForShape" in query
    assert "Solid.GetLooseBoundingBoxOfShape" in query


def test_geometry_validate_unit_cell_bounds_and_intersections() -> None:
    rows = solid_rows(
        "FSS:a", bbox=(-1, 1, -1, 1, 0, 1)
    ) + solid_rows(
        "FSS:b", bbox=(10, 12, 0, 1, 0, 1)
    ) + ["FSS:b||intersects\tFSS:a"]
    result, ex = run(
        "geometry validate",
        {**BASE, "ds1": 4.0, "ds2": 4.0, "angle_deg": 90.0, "check_intersections": True},
        rows,
        items=["Components\\FSS\\a", "Components\\FSS\\b"],
    )
    assert result["ok"] is False
    assert "CheckIntersectionFor" in ex.queries[0]
    codes = {issue["code"] for issue in result["issues"]}
    assert "outside-unit-cell" in codes
    assert "intersection" in codes
    assert result["unit_cell"] == {"ds1": 4.0, "ds2": 4.0, "angle_deg": 90.0}

    # Inside the cell and no intersections -> ok
    rows_ok = solid_rows("FSS:a", bbox=(-1, 1, -1, 1, 0, 1))
    result, _ = run(
        "geometry validate",
        {**BASE, "ds1": 4.0, "ds2": 4.0, "angle_deg": 90.0},
        rows_ok,
        items=["Components\\FSS\\a"],
    )
    assert result["ok"] is True


def test_geometry_validate_rejects_incomplete_unit_cell() -> None:
    with pytest.raises(ValueError):
        run("geometry validate", {**BASE, "ds1": 4.0}, [], items=[])


def test_geometry_create_extrude_auto_validation() -> None:
    square = [[0, 0], [1, 0], [1, 1], [0, 1]]
    good = solid_rows("component1:plate", volume=2.0, material="PEC", bbox=(0, 1, 0, 1, 0, 2))
    result, ex = run(
        "geometry create extrude",
        {**BASE, "name": "plate", "points": square, "height": 2},
        good,
    )
    assert result["steps"][0]["history_name"] == "Define Extrude:plate"
    assert len(ex.queries) == 1

    bad = solid_rows("component1:plate", solid=0, volume=0, material="Quartz")
    with pytest.raises(RuntimeError, match="geometry validation failed"):
        run(
            "geometry create extrude",
            {**BASE, "name": "plate", "points": square, "height": 2},
            bad,
        )

    # No query rows (lightweight test double) -> skip validation cleanly.
    result, _ = run("geometry create extrude", {**BASE, "name": "plate", "points": square, "height": 2}, [])
    assert result["steps"][0]["history_name"] == "Define Extrude:plate"


def test_geometry_create_extrude_faces_and_rotate_auto_validation() -> None:
    rows = solid_rows("component1:post", volume=24.0, material="PEC", bbox=(0, 4, 0, 3, 1, 3))
    result, ex = run(
        "geometry create extrude",
        {**BASE, "name": "post", "faces": ["component1:base:1"], "height": 2},
        rows,
    )
    assert [step["history_name"] for step in result["steps"]] == [
        "Pick:extrude faces",
        "Define Extrude:post",
    ]
    assert len(ex.queries) == 1

    rows = solid_rows("component1:posts", volume=12.0, material="PEC", bbox=(0, 4, 0, 3, 1, 2)) + solid_rows(
        "component1:posts_1", volume=1.0, material="PEC", bbox=(2, 3, 0, 1, 1, 2)
    )
    result, ex = run(
        "geometry create extrude",
        {
            **BASE,
            "name": "posts",
            "faces": ["component1:a:1", "component1:b:1"],
            "height": 1,
        },
        rows,
    )
    assert [step["history_name"] for step in result["steps"]] == [
        "Pick:extrude faces",
        "Define Extrude:posts",
    ]
    assert len(ex.queries) == 1

    rows = solid_rows("component1:knob", volume=3.927, material="PEC", bbox=(0, 3, 0, 3, 0, 1))
    result, ex = run(
        "geometry create rotate",
        {
            **BASE,
            "name": "knob",
            "points": [[2, 0], [3, 0], [3, 1], [2, 1]],
            "angle": 90,
        },
        rows,
    )
    assert result["steps"][0]["history_name"] == "Define Rotate:knob"
    assert len(ex.queries) == 1


def test_face_spec_coordinate_resolution() -> None:
    rows = ["id\t60"]
    for ref in ("component1:box", "component1:joined", "component1:post",
                "component1:knob", "component1:posts", "component1:posts_1"):
        rows += solid_rows(ref, volume=2.0, material="PEC", bbox=(0, 1, 0, 1, 0, 2))
    result, ex = run(
        "geometry loft",
        {**BASE, "name": "joined", "faces": ["component1:box@0.5,0.5,1"]},
        rows,
    )
    assert [step["history_name"] for step in result["steps"]] == [
        "Pick:loft faces",
        "Loft:joined",
        "Clear picks",
    ]
    assert 'Pick.GetFaceIdFromPoint("component1:box", 0.5, 0.5, 1)' in ex.queries[0]
    assert ex.history[0][1] == (
        "Pick.ClearAllPicks\n"
        'Pick.PickFaceFromId "component1:box", "60"'
    )

    result, ex = run(
        "geometry create extrude",
        {**BASE, "name": "post", "faces": ["component1:box@0,0,-t"], "height": 2},
        rows,
    )
    assert [step["history_name"] for step in result["steps"]] == [
        "Pick:extrude faces",
        "Define Extrude:post",
    ]
    assert 'Pick.GetFaceIdFromPoint("component1:box", 0, 0, -t)' in ex.queries[0]
    assert ex.history[0][1] == (
        "Pick.ClearAllPicks\n"
        'Pick.PickFaceFromId "component1:box", "60"'
    )

    result, ex = run(
        "geometry create rotate",
        {**BASE, "name": "knob", "face": "component1:box@0.5,0.5,1", "angle": 90},
        rows,
    )
    assert [step["history_name"] for step in result["steps"]] == [
        "Pick:rotate face and axis",
        "Define Rotate:knob",
    ]
    assert ex.history[0][1].startswith(
        "Pick.ClearAllPicks\n"
        'Pick.PickFaceFromId "component1:box", "60"\n'
        "Pick.AddEdge"
    )

    result, ex = run(
        "geometry create extrude",
        {**BASE, "name": "posts", "height": 1, "faces": [
            "component1:box@0.5,0.5,1", "component1:box:60"
        ]},
        rows,
    )
    assert ex.history[0][1] == (
        "Pick.ClearAllPicks\n"
        'Pick.PickFaceFromId "component1:box", "60"\n'
        'Pick.PickFaceFromId "component1:box", "60"'
    )

    with pytest.raises(ValueError, match="could not resolve face"):
        run(
            "geometry loft",
            {**BASE, "name": "joined", "faces": ["component1:box@0.5,0.5,1"]},
            ["id\t-1"],
        )


def test_geometry_thicken_sheet_auto_validation() -> None:
    rows = solid_rows(
        "component1:sheet1", volume=16.0, material="PEC", bbox=(0, 4, 20, 24, -0.5, 0.5)
    )
    result, ex = run(
        "geometry thicken-sheet",
        {**BASE, "solid": "component1:sheet1", "thickness": 1},
        rows,
    )
    assert result["steps"][0]["history_name"] == "Thicken sheet:component1:sheet1"
    assert len(ex.queries) == 1


def test_geometry_chamfer_face_coordinate_resolution() -> None:
    rows = ["id\t3"] + solid_rows(
        "component1:b2", volume=500.0, material="PEC", bbox=(0, 10, 20, 30, 0, 5)
    )
    result, ex = run(
        "geometry chamfer",
        {
            **BASE,
            "solid": "component1:b2",
            "depth": 1,
            "face": "component1:b2@0,25,2.5",
            "edges": ["component1:b2@0,20,2.5"],
        },
        rows,
    )
    assert [step["history_name"] for step in result["steps"]] == [
        "Pick:chamfer edges",
        "Chamfer:component1:b2",
        "Clear picks",
    ]
    assert 'Pick.GetFaceIdFromPoint("component1:b2", 0, 25, 2.5)' in ex.queries[0]
    assert ex.history[1][1] == 'Solid.ChamferEdge "1", "45", False, 3'
    assert len(ex.queries) == 2

    rows = solid_rows(
        "component1:b1", volume=500.0, material="PEC", bbox=(0, 10, 0, 10, 0, 5)
    )
    result, ex = run(
        "geometry fillet",
        {**BASE, "solid": "component1:b1", "radius": 1, "edges": ["component1:b1@0,0,2.5"]},
        rows,
    )
    assert result["steps"][1]["history_name"] == "Fillet:component1:b1"
    assert len(ex.queries) == 1
