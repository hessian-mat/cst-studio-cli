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


def test_vba_execute_and_add_history() -> None:
    result, ex = run(
        "vba execute", {**BASE, "code": 'Print "hi"'}
    )
    assert ex.immediate == [('Print "hi"', True, True)]
    assert result["entrypoint"] == "fake.execute_now"
    assert result["executed"] is True

    _, ex = run(
        "vba execute",
        {**BASE, "code": 'Shell "calc"', "validate": False},
    )
    assert ex.immediate == [('Shell "calc"', True, False)]

    result, ex = run(
        "vba add-history",
        {**BASE, "code": "With Brick\n  .Reset\nEnd With", "label": "My Brick"},
    )
    assert ex.history == [("My Brick", "With Brick\n  .Reset\nEnd With")]
    assert result["steps"] == [
        {"history_name": "My Brick", "entrypoint": "fake.add_history"}
    ]
    assert ex.history_kwargs[-1]["validate"] is True

    _, ex = run(
        "vba add-history",
        {**BASE, "code": "DeleteResults", "validate": False},
    )
    assert ex.history_kwargs[-1]["label"] is None
    assert ex.history_kwargs[-1]["validate"] is False


def test_vba_help_and_objects(tmp_path, monkeypatch) -> None:
    help_root = tmp_path / "Online Help"
    vba = help_root / "mergedProjects" / "VBA_3D"
    brick = vba / "common_vbabasicsolids" / "common_vbabrick_object.htm"
    brick.parent.mkdir(parents=True)
    brick.write_text(
        "<html><head><title>Brick Object</title></head><body>"
        "<p>Defines a brick.</p><p>Reset</p><p>Name ( name brickname )</p><p>Create</p>"
        "</body></html>",
        encoding="utf-8",
    )
    material = vba / "special_vbalayer" / "special_vbalayer_material_object.htm"
    material.parent.mkdir(parents=True)
    material.write_text(
        "<html><head><title>Material Object</title></head><body>"
        "<p>Defines a material.</p><p>Reset</p><p>Name ( name materialname )</p>"
        "</body></html>",
        encoding="utf-8",
    )
    monkeypatch.setenv("CST_HELP_ROOT", str(help_root))

    result, _ = run("docs vba", {"object_name": "Brick"})
    assert result["object_name"] == "Brick"
    assert result["category"] == "geometry"
    assert "brick" in result["description"].lower()
    assert result["methods"]
    assert result["usage_example"].startswith("With Brick")

    result, _ = run("docs vba", {"object_name": "brick"})
    assert result["object_name"] == "Brick"

    with pytest.raises(ValueError, match="not found"):
        run("docs vba", {"object_name": "NoSuchObject"})

    result, _ = run("vba objects", {})
    assert result["category"] == "all"
    assert "geometry" in result["categories"]
    assert "Brick" in result["categories"]["geometry"]

    result, _ = run("vba objects", {"category": "material"})
    assert result["category"] == "material"
    assert result["count"] > 0
    assert "Material" in result["objects"]

    with pytest.raises(ValueError, match="Unknown category"):
        run("vba objects", {"category": "nope"})
