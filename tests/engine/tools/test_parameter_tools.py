from __future__ import annotations

from dataclasses import dataclass

import pytest
from pydantic import ValidationError

from cst_studio_cli.engine.tools.registry import ToolContext, get_tool
from cst_studio_cli.engine.vba import validate_vba_input


@dataclass
class FakeResult:
    label: str | None = None
    entrypoint: str = "fake"


class FakeExecutor:
    def __init__(self, query_rows: list[str] | None = None) -> None:
        self.history: list[tuple[str, str]] = []
        self.immediate: list[str] = []
        self.queries: list[str] = []
        self.query_rows = list(query_rows or [])

    def add_history(self, code: str, *, label: str | None = None, **_kwargs: object) -> FakeResult:
        self.history.append((label or "", code))
        return FakeResult(label=label, entrypoint="fake.add_history")

    def execute_now(self, code: str, **_kwargs: object) -> FakeResult:
        self.immediate.append(code)
        return FakeResult(entrypoint="fake.execute_now")

    def query(self, code: str, **_kwargs: object) -> list[str]:
        self.queries.append(code)
        return list(self.query_rows)


def run(name: str, payload: dict, *, query_rows: list[str] | None = None):
    tool_def = get_tool(name)
    args = tool_def.input_model.model_validate(
        {"project_path": "demo.cst", **payload}
    )
    executor = FakeExecutor(query_rows=query_rows)
    result = tool_def.handler(args, ToolContext(executor=executor))
    for _, code in executor.history:
        validate_vba_input(code)
    for code in executor.immediate:
        validate_vba_input(code)
    return result, executor


def last_code(executor: FakeExecutor) -> str:
    return executor.history[-1][1]


def test_parameter_list_and_get_queries() -> None:
    result, ex = run(
        "parameter list",
        {},
        query_rows=["PARAM\tL\t10", "PARAM\tW\t2.5", "ignored"],
    )
    assert "GetNumberOfParameters()" in ex.queries[0]
    assert result == {
        "project_path": "demo.cst",
        "count": 2,
        "parameters": [{"name": "L", "value": 10}, {"name": "W", "value": 2.5}],
    }

    result, ex = run("parameter get", {"name": "L"}, query_rows=["value\t3.2"])
    assert 'RestoreParameter("L")' in ex.queries[0]
    assert result == {"project_path": "demo.cst", "name": "L", "value": 3.2}

    with pytest.raises(ValueError):
        run("parameter get", {"name": "L"}, query_rows=[])
    with pytest.raises(ValidationError):
        run("parameter get", {"name": "1bad"})


def test_parameter_set_batch_delete() -> None:
    result, ex = run("parameter set", {"name": "g", "value": "L/2"})
    assert ex.immediate == ['StoreParameter "g", "L/2"']
    assert ex.history == []
    assert result["entrypoint"] == "fake.execute_now"
    assert result["name"] == "g"
    assert result["value"] == "L/2"

    _, ex = run("parameter set-batch", {"names": ["L", "W"], "values": [10, "h/2"]})
    assert ex.history[0][0] == "Define Parameters"
    assert last_code(ex) == (
        "Dim names(1 To 2) As String\n"
        "Dim values(1 To 2) As String\n"
        'names(1) = "L"\n'
        'values(1) = "10"\n'
        'names(2) = "W"\n'
        'values(2) = "h/2"\n'
        "StoreParameters names, values"
    )
    with pytest.raises(ValidationError):
        run("parameter set-batch", {"names": ["L"], "values": [1, 2]})
    with pytest.raises(ValidationError):
        run("parameter set-batch", {"names": [], "values": []})

    result, ex = run("parameter delete", {"name": "L"})
    assert ex.immediate == ['DeleteParameter "L"']
    assert result["name"] == "L"
