from __future__ import annotations

from dataclasses import dataclass

import pytest
from pydantic import ValidationError

from cst_studio_cli.engine.tools import all_tools, get_tool
from cst_studio_cli.engine.tools.registry import ToolContext
from cst_studio_cli.engine.vba import validate_vba_input


@dataclass
class FakeResult:
    label: str | None = None
    entrypoint: str = "fake"


class FakeExecutor:
    def __init__(self, query_responses: list[list[str]] | None = None) -> None:
        self.history: list[tuple[str, str]] = []
        self.immediate: list[str] = []
        self.queries: list[str] = []
        self.query_responses = [list(rows) for rows in (query_responses or [])]
        self._query_index = 0

    def add_history(self, code: str, *, label: str | None = None, **_kwargs: object) -> FakeResult:
        self.history.append((label or "", code))
        return FakeResult(label=label, entrypoint="fake.add_history")

    def execute_now(self, code: str, **_kwargs: object) -> FakeResult:
        self.immediate.append(code)
        return FakeResult(entrypoint="fake.execute_now")

    def query(self, code: str, **_kwargs: object) -> list[str]:
        self.queries.append(code)
        index = min(self._query_index, len(self.query_responses) - 1)
        self._query_index += 1
        if not self.query_responses:
            return []
        return list(self.query_responses[index])


def run(
    name: str,
    payload: dict | None = None,
    *,
    query_responses: list[list[str]] | None = None,
):
    tool_def = get_tool(name)
    args = tool_def.input_model.model_validate(
        {"project_path": "demo.cst", **(payload or {})}
    )
    executor = FakeExecutor(query_responses=query_responses)
    result = tool_def.handler(args, ToolContext(executor=executor))
    for _, code in executor.history:
        validate_vba_input(code)
    for code in executor.immediate:
        validate_vba_input(code)
    for code in executor.queries:
        validate_vba_input(code)
    return result, executor


EMPTY_STATE = [
    "count.edges\t0",
    "count.faces\t0",
    "count.points\t0",
]


def test_pick_tools_registered() -> None:
    names = {" ".join(item.path) for item in all_tools()}
    assert {"pick resolve", "pick add", "pick list", "pick clear"} <= names


def test_pick_resolve_edge_and_face() -> None:
    result, ex = run(
        "pick resolve",
        {"type": "edge", "at": "ground:ground@-32,0,-t"},
        query_responses=[["id\t140"]],
    )
    assert result == {
        "project_path": "demo.cst",
        "type": "edge",
        "solid": "ground:ground",
        "edge_id": 140,
    }
    assert 'Pick.GetEdgeIdFromPoint("ground:ground", -32, 0, -t)' in ex.queries[0]

    result, ex = run(
        "pick resolve",
        {"type": "face", "at": "ground:ground@20,0,-0.035"},
        query_responses=[["id\t60"]],
    )
    assert result == {
        "project_path": "demo.cst",
        "type": "face",
        "solid": "ground:ground",
        "face_id": 60,
    }
    assert 'Pick.GetFaceIdFromPoint("ground:ground", 20, 0, -0.035)' in ex.queries[0]


def test_pick_resolve_rejects_unresolved_and_validates_input() -> None:
    with pytest.raises(ValueError, match="could not resolve edge"):
        run(
            "pick resolve",
            {"type": "edge", "at": "ground:ground@0,0,0"},
            query_responses=[["id\t-1"]],
        )

    with pytest.raises(RuntimeError, match="boom"):
        run(
            "pick resolve",
            {"type": "edge", "at": "ground:ground@0,0,0"},
            query_responses=[["id.error\tboom"]],
        )

    model = get_tool("pick resolve").input_model
    for bad in (
        {"type": "edge"},
        {"type": "edge", "solid": "ground:ground", "x": 0, "y": 0, "z": 0},
        {"type": "edge", "at": "ground:ground@0,0"},
        {"type": "edge", "at": "ground@0,0,0"},
        {"type": "vertex", "at": "ground:ground@0,0,0"},
    ):
        with pytest.raises(ValidationError):
            model.model_validate({"project_path": "demo.cst", **bad})


def test_pick_add_edge_by_point_and_clear() -> None:
    after = [
        "count.edges\t1",
        "count.faces\t0",
        "count.points\t0",
        "edge\t0\tground:ground\t140\t90",
    ]
    result, ex = run(
        "pick add",
        {"type": "edge", "at": "ground:ground@-32,0,-0.035"},
        query_responses=[EMPTY_STATE, after, ["id\t140"]],
    )
    assert ex.immediate == ['Pick.PickEdgeFromPoint "ground:ground", -32, 0, -0.035']
    assert result["picked"] == {"edges": 1, "faces": 0, "points": 0}
    assert result["added"] == {
        "type": "edge",
        "solid": "ground:ground",
        "edge_id": 140,
        "vertex_id": 90,
    }
    assert "warning" not in result

    # clear=True must start from a fresh selection
    result, ex = run(
        "pick add",
        {"type": "edge", "at": "ground:ground@-32,0,-t", "clear": True},
        query_responses=[
            [
                "count.edges\t2",
                "count.faces\t0",
                "count.points\t0",
                "edge\t0\tground:ground\t140\t90",
                "edge\t1\tground:ground\t126\t80",
            ],
            after,
            ["id\t140"],
        ],
    )
    assert ex.immediate == [
        'Pick.ClearAllPicks\nPick.PickEdgeFromPoint "ground:ground", -32, 0, -t'
    ]
    assert result["added"]["edge_id"] == 140


def test_pick_add_marks_off_edge_points_with_warning() -> None:
    after = [
        "count.edges\t1",
        "count.faces\t0",
        "count.points\t0",
        "edge\t0\tground:ground\t106\t61",
    ]
    result, _ = run(
        "pick add",
        {"type": "edge", "at": "ground:ground@0,0,20"},
        query_responses=[EMPTY_STATE, after, ["id\t130"]],
    )
    assert result["added"]["edge_id"] == 106
    assert "warning" in result
    assert "nearest is 130" in result["warning"]


def test_pick_add_edge_and_face_by_id() -> None:
    after_edge = [
        "count.edges\t1",
        "count.faces\t0",
        "count.points\t0",
        "edge\t0\tground:ground\t140\t90",
    ]
    result, ex = run(
        "pick add",
        {"type": "edge", "solid": "ground:ground", "id": 140, "vertex": 90},
        query_responses=[EMPTY_STATE, after_edge],
    )
    assert ex.immediate == ['Pick.PickEdgeFromId "ground:ground", "140", "90"']
    assert result["added"]["vertex_id"] == 90

    after_face = [
        "count.edges\t0",
        "count.faces\t1",
        "count.points\t0",
        "face\t0\tground:ground\t60\t4819.92",
    ]
    result, ex = run(
        "pick add",
        {"type": "face", "solid": "ground:ground", "id": 60},
        query_responses=[EMPTY_STATE, after_face],
    )
    assert ex.immediate == ['Pick.PickFaceFromId "ground:ground", "60"']
    assert result["added"] == {
        "type": "face",
        "solid": "ground:ground",
        "face_id": 60,
        "area": 4819.92,
    }


def test_pick_add_face_by_point_and_point() -> None:
    after_face = [
        "count.edges\t0",
        "count.faces\t1",
        "count.points\t0",
        "face\t0\tground:ground\t60\t4819.92",
    ]
    result, ex = run(
        "pick add",
        {"type": "face", "at": "ground:ground@20,0,-0.035"},
        query_responses=[EMPTY_STATE, after_face, ["id\t60"]],
    )
    assert ex.immediate == ['Pick.PickFaceFromPoint "ground:ground", 20, 0, -0.035']
    assert "warning" not in result

    after_point = ["count.edges\t0", "count.faces\t0", "count.points\t1", "point\t0\t1\t2\t3"]
    result, ex = run(
        "pick add",
        {"type": "point", "x": 1, "y": 2, "z": 3},
        query_responses=[EMPTY_STATE, after_point],
    )
    assert ex.immediate == ["Pick.PickPointFromCoordinates 1, 2, 3"]
    assert result["added"] == {"type": "point", "x": 1.0, "y": 2.0, "z": 3.0}


def test_pick_add_reports_failed_pick_and_validates_inputs() -> None:
    with pytest.raises(RuntimeError, match="pick did not add a edge"):
        run(
            "pick add",
            {"type": "edge", "at": "ground:ground@0,0,0"},
            query_responses=[EMPTY_STATE, EMPTY_STATE, ["id\t0"]],
        )

    invalid_payloads = [
        {"type": "edge"},
        {"type": "edge", "solid": "ground:ground"},
        {"type": "edge", "x": 0, "y": 0, "z": 0},
        {"type": "edge", "at": "ground:ground@0,0,0", "solid": "ground:ground"},
        {"type": "edge", "at": "ground:ground@0,0,0", "x": 0, "y": 0, "z": 0},
        {"type": "edge", "at": "ground:ground@0,0,0", "id": 1, "vertex": 2},
        {"type": "edge", "at": "ground:ground@0,0,0", "vertex": 90},
        {"type": "edge", "at": "ground:ground@0,0"},
        {"type": "edge", "solid": "ground:ground", "id": 140},
        {"type": "edge", "id": 140, "vertex": 90},
        {"type": "face", "solid": "ground:ground", "id": 60, "vertex": 3},
        {"type": "face", "id": 60},
        {"type": "face", "at": "ground:ground@0,0,0", "vertex": 3},
        {"type": "point", "at": "ground:ground@0,0,0"},
        {"type": "point", "solid": "ground:ground", "x": 0, "y": 0, "z": 0},
        {"type": "point", "x": 0, "y": 0, "z": 0, "id": 1},
        {"type": "point", "x": 0, "y": 0},
        {"type": "point"},
        {"type": "vertex", "at": "ground:ground@0,0,0"},
    ]
    model = get_tool("pick add").input_model
    for payload in invalid_payloads:
        with pytest.raises(ValidationError):
            model.model_validate({"project_path": "demo.cst", **payload})


def test_pick_list_and_clear() -> None:
    rows = [
        "count.edges\t1",
        "count.faces\t1",
        "count.points\t1",
        "edge\t0\tground:ground\t140\t90",
        "face\t0\tground:ground\t60\t4819.92",
        "point\t0\t-32\t0\t-0.035",
    ]
    result, _ = run("pick list", query_responses=[rows])
    assert result["counts"] == {"edges": 1, "faces": 1, "points": 1}
    assert result["edges"] == [{"solid": "ground:ground", "edge_id": 140, "vertex_id": 90}]
    assert result["faces"] == [{"solid": "ground:ground", "face_id": 60, "area": 4819.92}]
    assert result["points"] == [{"x": -32.0, "y": 0.0, "z": -0.035}]

    result, ex = run("pick clear")
    assert ex.immediate == ["Pick.ClearAllPicks"]
    assert result["cleared"] is True
