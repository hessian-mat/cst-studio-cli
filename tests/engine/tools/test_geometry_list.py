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
        self.history_kwargs: list[dict] = []
        self.immediate: list[tuple[str, bool, bool]] = []
        self.queries: list[str] = []
        self.query_rows = list(query_rows or [])

    def add_history(
        self, code: str, *, label: str | None = None, timeout=None, validate: bool = True
    ) -> FakeResult:
        self.history.append((label or "", code))
        self.history_kwargs.append({"label": label, "timeout": timeout, "validate": validate})
        return FakeResult(label=label or "cst_cli_1", entrypoint="fake.add_history")

    def execute_now(
        self, code: str, *, wrap: bool = True, validate: bool = False, timeout=None
    ) -> FakeResult:
        self.immediate.append((code, wrap, validate))
        return FakeResult(entrypoint="fake.execute_now")

    def query(self, code: str, *, timeout=None, validate: bool = True) -> list[str]:
        self.queries.append(code)
        return list(self.query_rows)


def run(name: str, payload: dict, *, query_rows=None, project=None):
    tool_def = get_tool(name)
    args = tool_def.input_model.model_validate(payload)
    executor = FakeExecutor(query_rows=query_rows)
    ctx = ToolContext(project=project, executor=executor)
    result = tool_def.handler(args, ctx)
    for (_, code), kwargs in zip(executor.history, executor.history_kwargs):
        if kwargs.get("validate", True):
            validate_vba_input(code)
    for code, _, do_validate in executor.immediate:
        if do_validate:
            validate_vba_input(code)
    return result, executor


BASE = {"project_path": "demo.cst"}


def solid_rows(
    ref: str,
    *,
    solid: int = -1,
    hybrid: int = 0,
    volume: float = 10.0,
    material: str = "Quartz",
    bbox: tuple[float, ...] = (-1, 1, -1, 1, 0, 2),
) -> list[str]:
    return [
        f"{ref}||solid\t{solid}",
        f"{ref}||hybrid\t{hybrid}",
        f"{ref}||volume\t{volume}",
        f"{ref}||material\t{material}",
        f"{ref}||bbox\t" + ",".join(str(x) for x in bbox),
    ]


class FakeTreeModeler:
    def __init__(self, items: list[str]) -> None:
        self.items = items

    def get_tree_items(self) -> list[str]:
        return list(self.items)


class FakeTreeProject:
    def __init__(self, items: list[str]) -> None:
        self.modeler = FakeTreeModeler(items)


def test_geometry_list_filters_component() -> None:
    project = FakeTreeProject(
        [
            "Components\\antenna\\patch",
            "Components\\antenna\\sub\\ground",
            "Components\\other\\box",
            "1D Results\\S-Parameters\\S1,1",
        ]
    )
    result, _ = run("geometry list", BASE, project=project)
    assert result["count"] == 3
    assert result["entities"] == [
        {"component": "antenna", "name": "patch"},
        {"component": "antenna", "name": "sub\\ground"},
        {"component": "other", "name": "box"},
    ]
    assert result["component"] is None
    assert len(result["tree_paths"]) == 3

    result, _ = run("geometry list", {**BASE, "component": "ANTENNA"}, project=project)
    assert result["component"] == "ANTENNA"
    assert result["count"] == 2
    assert [entity["name"] for entity in result["entities"]] == ["patch", "sub\\ground"]

    with pytest.raises(RuntimeError):
        run("geometry list", BASE)
    with pytest.raises(RuntimeError):
        run("geometry list", BASE, project=object())


def test_geometry_list_detail() -> None:
    rows = solid_rows(
        "FSS:yig",
        material="YIG",
        volume=335.3,
        bbox=(-3.75, 3.75, -6.495, 6.495, 3.76, 7.76),
    )
    result, ex = run(
        "geometry list",
        {**BASE, "include_details": True},
        query_rows=rows,
        project=FakeTreeProject(["Components\\FSS\\yig"]),
    )
    entity = result["entities"][0]
    assert entity["kind"] == "solid"
    assert entity["volume"] == 335.3
    assert entity["material"] == "YIG"
    assert entity["bbox"]["z_min"] == 3.76
    assert result["ok"] is True
    assert len(ex.queries) == 1
