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


def test_monitor_create_farfield_and_field() -> None:
    _, ex = run(
        "monitor create farfield",
        {"f_min": 2, "f_max": 4, "step": 0.5},
    )
    assert ex.history[0][0] == "Set Farfield Monitor"
    code = last_code(ex)
    assert code.startswith("With Monitor\n  .Reset\n")
    assert '  .Domain "Frequency"' in code
    assert '  .FieldType "Farfield"' in code
    assert '  .SetSubvolume "-105", "105", "-105", "105", "0", "445"' in code
    assert '  .SetSubvolumeOffset "10", "10", "10", "10", "10", "10"' in code
    assert '  .EnableNearfieldCalculation "True"' in code
    assert '  .CreateUsingLinearStep "2", "4", "0.5"' in code
    assert ".Create " not in code

    _, ex = run("monitor create farfield", {"f_min": 2.4, "f_max": 2.4})
    code = last_code(ex)
    assert '  .Name "farfield (f=2.4)"' in code
    assert '  .MonitorValue "2.4"' in code
    assert code.endswith('  .Create\nEnd With')
    assert ".CreateUsingLinearStep" not in code

    _, ex = run(
        "monitor create field",
        {"quantity": "E", "f_min": 1, "f_max": 2},
    )
    assert ex.history[0][0] == "Set Efield Monitor"
    assert last_code(ex) == (
        "With Monitor\n"
        "  .Reset\n"
        '  .Domain "Frequency"\n'
        '  .FieldType "Efield"\n'
        '  .Dimension "Volume"\n'
        '  .CreateUsingLinearStep "1", "2", "1"\n'
        "End With"
    )

    _, ex = run(
        "monitor create field",
        {"quantity": "H", "f_min": 1, "f_max": 5, "num_samples": 9},
    )
    code = last_code(ex)
    assert '  .FieldType "Hfield"' in code
    assert '  .CreateUsingLinearSamples "1", "5", "9"' in code
    assert ".CreateUsingLinearStep" not in code

    _, ex = run(
        "monitor create field",
        {"quantity": "E", "f_min": 2, "f_max": 2},
    )
    assert last_code(ex) == (
        "With Monitor\n"
        "  .Reset\n"
        '  .Domain "Frequency"\n'
        '  .FieldType "Efield"\n'
        '  .Dimension "Volume"\n'
        '  .Name "e-field (f=2)"\n'
        '  .MonitorValue "2"\n'
        "  .Create\n"
        "End With"
    )
    with pytest.raises(ValidationError):
        run(
            "monitor create field",
            {"quantity": "E", "f_min": 5, "f_max": 2},
        )


def test_monitor_probe_delete_list() -> None:
    _, ex = run("monitor probe set", {"quantity": "H", "x": 1, "y": 2, "z": "z0"})
    assert ex.history[0][0] == "SetHProbe"
    assert last_code(ex) == (
        "Probe.Reset\n"
        "Probe.AutoLabel 1\n"
        'Probe.Field "Hfield"\n'
        'Probe.Orientation "All"\n'
        'Probe.Xpos "1"\n'
        'Probe.Ypos "2"\n'
        'Probe.Zpos "z0"\n'
        "Probe.Create"
    )

    _, ex = run("monitor probe delete", {"probe_id": "3"})
    assert last_code(ex) == 'Probe.DeleteById "3"'
    assert ex.history[0][0] == "DeleteProbe3"

    _, ex = run("monitor delete", {"name": "farfield (f=3) [1]"})
    assert ex.history[0][0] == "delete monitor: farfield (f=3) [1]"
    assert last_code(ex) == 'Monitor.Delete "farfield (f=3) [1]"'

    rows = [
        "MONITOR\tfield (f=3) [1]\tEfield\tFrequency\t3",
        "MONITOR\tfarfield (f=5)\tFarfield\tFrequency\t5.0",
        "bad row",
    ]
    result, ex = run("monitor list", {}, query_rows=rows)
    assert "Monitor.GetNumberOfMonitors" in ex.queries[0]
    assert result["count"] == 2
    assert result["monitors"][0] == {
        "name": "field (f=3) [1]",
        "type": "Efield",
        "domain": "Frequency",
        "frequency": 3.0,
    }
    assert result["monitors"][1]["name"] == "farfield (f=5)"
