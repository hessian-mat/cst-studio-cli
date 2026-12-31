from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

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
        self.immediate: list[str] = []
        self.queries: list[str] = []
        self.query_rows = list(query_rows or [])

    def execute_now(self, code: str, **kwargs: Any) -> FakeResult:
        self.immediate.append(code)
        return FakeResult(entrypoint="fake.execute_now")

    def query(self, code: str, **_kwargs: Any) -> list[str]:
        self.queries.append(code)
        return list(self.query_rows)


class FakeSimulationTask:
    def __init__(self, calls: list[tuple]) -> None:
        self.calls = calls

    def Reset(self) -> None:
        self.calls.append(("reset",))

    def Name(self, value: str) -> None:
        self.calls.append(("name", value))

    def Update(self) -> None:
        self.calls.append(("update",))


class FakeSchematic:
    def __init__(self, accept_export: bool = True) -> None:
        self.codes: list[tuple[str, float | None]] = []
        self.calls: list[tuple] = []
        self.accept_export = accept_export

    def execute_vba_code(self, code: str, timeout: float | None = None) -> bool:
        self.codes.append((code, timeout))
        return True

    @property
    def SimulationTask(self) -> FakeSimulationTask:
        return FakeSimulationTask(self.calls)

    def UpdateResults(self) -> None:
        self.calls.append(("update_results",))

    def TouchstoneExport(self, tree: str, output: str, impedance: str) -> bool:
        self.calls.append(("touchstone", tree, output, impedance))
        return self.accept_export


class FakeModel3d:
    def __init__(self) -> None:
        self.codes: list[tuple[str, float | None]] = []

    def _execute_vba_code(self, code: str, timeout: float | None = None) -> bool:
        self.codes.append((code, timeout))
        return True


class DsProject:
    def __init__(self, *, accept_export: bool = True, schematic: bool = True) -> None:
        self.model3d = FakeModel3d()
        if schematic:
            self.schematic = FakeSchematic(accept_export=accept_export)


def run_tool(
    name: str,
    payload: dict,
    *,
    project: Any = None,
    executor: FakeExecutor | None = None,
    real_executor: bool = False,
):
    tool_def = get_tool(name)
    args = tool_def.input_model.model_validate(payload)
    if real_executor:
        ex = None
        ctx = ToolContext(project=project)
    else:
        ex = executor or FakeExecutor()
        ctx = ToolContext(project=project, executor=ex)
    result = tool_def.handler(args, ctx)
    if ex is not None:
        for code in ex.immediate:
            validate_vba_input(code)
    return result, ex


BASE = {"project_path": "demo.cst"}


def test_ds_tools_are_registered() -> None:
    commands = sorted(
        " ".join(item.path) for item in __import__(
            "cst_studio_cli.engine.tools", fromlist=["all_tools"]
        ).all_tools() if item.path[0] == "ds"
    )
    assert commands == [
        "ds connect",
        "ds create capacitor",
        "ds create diode",
        "ds create ground",
        "ds create inductor",
        "ds create port",
        "ds create resistor",
        "ds export-touchstone",
        "ds insert-block",
        "ds simulate",
        "ds sweep freq",
        "ds sweep param",
    ]
    assert get_tool("ds-insert-block").path == ("ds", "insert-block")
    assert get_tool("ds create resistor").requires_project is True


def test_ds_create_resistor_runs_on_schematic_only() -> None:
    project = DsProject()
    result, _ = run_tool(
        "ds create resistor",
        {**BASE, "name": "R1", "resistance": 50},
        project=project,
        real_executor=True,
    )
    assert result["project_path"] == "demo.cst"
    assert result["name"] == "R1"
    assert result["entrypoint"] == "schematic.execute_vba_code"
    assert project.model3d.codes == []
    assert len(project.schematic.codes) == 1
    code, timeout = project.schematic.codes[0]
    assert timeout == 30.0
    assert code == (
        "Sub Main()\n"
        "With Block\n"
        "    .Reset\n"
        '    .Type("CircuitBasic\\Resistor")\n'
        '    .Name("R1")\n'
        "    .Position(50000, 50000)\n"
        "    .Create\n"
        '    .SetLocalUnitForProperty("Resistance", "Ohm")\n'
        '    .SetDoubleProperty("Resistance", "50")\n'
        "End With\n"
        'ReportInformationToWindow("created block R1")\n'
        "End Sub\n"
    )


def test_ds_create_passives_and_ground_emit_block_vba() -> None:
    _, ex = run_tool(
        "ds create capacitor",
        {**BASE, "name": "C1", "capacitance": "1.5", "unit": "pF", "x": 1000, "y": 2000},
    )
    assert '    .Type("CircuitBasic\\Capacitor")' in ex.immediate[0]
    assert "    .Position(1000, 2000)\n    .Rotate(90)\n" in ex.immediate[0]
    assert '.SetDoubleProperty("Capacitance", "1.5")' in ex.immediate[0]
    assert '.SetLocalUnitForProperty("Capacitance", "pF")' in ex.immediate[0]

    _, ex = run_tool(
        "ds create inductor", {**BASE, "name": "L1", "inductance": "2.2", "unit": "nH"}
    )
    assert '    .Type("CircuitBasic\\Inductor")' in ex.immediate[0]
    assert '.SetDoubleProperty("Inductance", "2.2")' in ex.immediate[0]

    _, ex = run_tool("ds create ground", {**BASE})
    assert '    .Type("Ground")' in ex.immediate[0]
    assert '    .Name("GND1")' in ex.immediate[0]

    for tool_name, value_key, bad_unit in [
        ("ds create resistor", "resistance", "ohm"),
        ("ds create capacitor", "capacitance", "pf"),
        ("ds create inductor", "inductance", "nh"),
        ("ds sweep freq", None, "ghz"),
    ]:
        model = get_tool(tool_name).input_model
        payload = {**BASE, "unit": bad_unit}
        if value_key is not None:
            payload["name"] = "X1"
            payload[value_key] = 1
        with pytest.raises(ValidationError):
            model.model_validate(payload)


def test_ds_create_resistor_accepts_parameter_expression() -> None:
    _, ex = run_tool(
        "ds create resistor", {**BASE, "name": "R1", "resistance": "R_opt*2"}
    )
    assert '.SetDoubleProperty("Resistance", "R_opt*2")' in ex.immediate[0]


def test_ds_create_diode_plain_and_spice_import() -> None:
    _, ex = run_tool(
        "ds create diode",
        {**BASE, "name": "D1", "model_type_index": 2},
    )
    assert '    .Type("CircuitSemi\\Diode")' in ex.immediate[0]
    assert '.SetIntegerProperty("Model Type", "2")' in ex.immediate[0]

    result, ex = run_tool(
        "ds create diode",
        {
            **BASE,
            "spice_netlist": ".model DMOD D(Is=1e-14)\r\n.model D2 D(Is=1e-12)",
            "subcircuit_name": "dsub",
            "dialect": "PSpice",
        },
    )
    assert result["spice_model_imported"] is True
    assert result["subcircuit_name"] == "dsub"
    code = ex.immediate[0]
    assert code.startswith("ImportSPICEFromString(")
    assert '".model DMOD D(Is=1e-14)" & vbCrLf & ".model D2 D(Is=1e-12)"' in code
    assert '"dsub", "PSpice")' in code


def test_ds_create_port_uses_external_port_object() -> None:
    _, ex = run_tool(
        "ds create port",
        {
            **BASE,
            "name": "P1",
            "label": "in",
            "rotation": 90,
            "number_of_ports": 2,
            "differential": True,
            "common_reference": False,
        },
    )
    code = ex.immediate[0]
    assert code.startswith("With ExternalPort\n")
    assert '    .Name("P1")' in code
    assert "    .SetNumberOfPorts(2)" in code
    assert "    .SetDifferential(True)" in code
    assert "    .SetCommonReference(False)" in code
    assert "    .Rotate(90)" in code
    assert '    .SetLabel("in")' in code


def test_ds_connect_builds_net_vba() -> None:
    _, ex = run_tool(
        "ds connect",
        {
            **BASE,
            "endpoints": [
                {"component_type": "block", "name": "R1", "port_index": 0},
                {"component_type": "BLOCK", "name": "C1", "port_index": 1},
            ],
            "net": "in-net",
            "new_subnet": True,
        },
    )
    code = ex.immediate[0]
    assert "Dim ComponentPorts_in_net(1, 2) As Variant" in code
    assert 'ComponentPorts_in_net(0, 0) = "Block"' in code
    assert 'ComponentPorts_in_net(0, 1) = "R1"' in code
    assert "ComponentPorts_in_net(0, 2) = 0" in code
    assert 'ComponentPorts_in_net(1, 0) = "Block"' in code
    assert 'ComponentPorts_in_net(1, 2) = 1' in code
    assert '.AddComponentPorts("", ComponentPorts_in_net, True)' in code
    assert '.Rename GeneratedNetName_in_net, "in-net"' in code

    model = get_tool("ds connect").input_model
    with pytest.raises(ValidationError):
        model.model_validate({**BASE, "endpoints": [{"name": "R1"}]})
    with pytest.raises(ValidationError):
        model.model_validate(
            {
                **BASE,
                "endpoints": [
                    {"component_type": "ExtPort", "name": "P1"},
                    {"name": "R1"},
                ],
            }
        )


def test_ds_connect_accepts_external_port_component_type() -> None:
    _, ex = run_tool(
        "ds connect",
        {
            **BASE,
            "endpoints": [
                {"component_type": "externalport", "name": "P1", "port_index": 0},
                {"component_type": "probe", "name": "PR1", "port_index": 0},
            ],
        },
    )
    code = ex.immediate[0]
    assert 'ComponentPorts_auto(0, 0) = "Externalport"' in code
    assert 'ComponentPorts_auto(1, 0) = "Probe"' in code


def test_ds_insert_block_validates_and_resolves_path(tmp_path: Path) -> None:
    touchstone = tmp_path / "block.s2p"
    touchstone.write_text("! data", encoding="utf-8")

    _, ex = run_tool(
        "ds insert-block",
        {**BASE, "name": "B1", "input": str(touchstone), "cache_files": True},
    )
    code = ex.immediate[0]
    assert '    .Type("Touchstone")' in code
    assert "    .SetRelativePath(False)" in code
    assert f'    .SetFile("{touchstone}")' in code
    assert "    .SetCacheFiles(True)" in code

    _, ex = run_tool(
        "ds insert-block",
        {
            **BASE,
            "name": "B2",
            "input": "blocks\\amp.s2p",
            "type": "mws_file",
            "relative_path": True,
            "simulation_task": "SPara1",
        },
    )
    code = ex.immediate[0]
    assert '    .Type("CSTMWSFile")' in code
    assert "    .SetRelativePath(True)" in code
    assert '    .SetFile("blocks\\amp.s2p")' in code
    assert '    .SetSimulationTask("SPara1")' in code

    with pytest.raises(FileNotFoundError, match="does not exist"):
        run_tool(
            "ds insert-block",
            {**BASE, "name": "B3", "input": str(tmp_path / "missing.s2p")},
        )
    with pytest.raises(ValueError, match="not a file"):
        run_tool("ds insert-block", {**BASE, "name": "B3", "input": str(tmp_path)})
    with pytest.raises(ValidationError):
        get_tool("ds insert-block").input_model.model_validate(
            {**BASE, "name": "B3", "input": "x.s2p", "type": "unknown"}
        )


def test_ds_sweep_freq_builds_simulation_task_vba() -> None:
    result, ex = run_tool(
        "ds sweep freq",
        {**BASE, "task": "SPara1", "f_min": 0.1, "f_max": 6, "samples": 201},
    )
    code = ex.immediate[0]
    assert code.startswith("With SimulationTask\n")
    assert '    .Name("SPara1")' in code
    assert "    If Not .DoesExist Then" in code
    assert '        .Type("S-Parameters")' in code
    assert '    .SetLocalUnit("Frequency", "GHz")' in code
    assert '    .SetProperty("fmin", "0.1")' in code
    assert '    .SetProperty("fmax", "6")' in code
    assert "    .SetSweepData(0.1, 6, 201)" in code
    assert '    .SetProperty("circuit simulator", "cst")' in code
    assert '    .SetProperty("broadband sweep", "False")' in code
    assert result["task"] == "SPara1"
    assert result["samples"] == 201

    _, ex = run_tool(
        "ds sweep freq",
        {**BASE, "f_max": 5, "update_existing": False, "broadband_sweep": True},
    )
    code = ex.immediate[0]
    assert "DoesExist" not in code
    assert '    .Type("S-Parameters")\n    .Create' in code
    assert '.SetProperty("broadband sweep", "True")' in code

    with pytest.raises(ValidationError, match="f_max must be greater than f_min"):
        get_tool("ds sweep freq").input_model.model_validate(
            {**BASE, "f_min": 5, "f_max": 5}
        )


def test_ds_sweep_param_uses_arbitrary_points_sequence() -> None:
    result, ex = run_tool("ds sweep param", {**BASE})
    code = ex.immediate[0]
    assert 'StoreParameter "input_power_dbm", "-20"' in code
    assert '    .Name("PowerSweep1")' in code
    assert '        .Type("parameter sweep")' in code
    assert '    .SetSimulationType("PowerSweep1")' in code
    assert '    .AddSequence("Power")' in code
    assert (
        '    .AddParameter_ArbitraryPoints("Power", "input_power_dbm", '
        '"-20 ; -10 ; 0 ; 10")'
    ) in code
    assert ".Start" not in code
    assert result["points"] == 4
    assert result["started"] is False

    _, ex = run_tool(
        "ds sweep param",
        {
            **BASE,
            "task": "Pin",
            "parameter": "pin",
            "points": [-10, 0, 10],
            "sequence": "PinSeq",
            "simulation_type": "S-Parameters",
            "start": True,
        },
    )
    code = ex.immediate[0]
    assert '    .SetSimulationType("S-Parameters")' in code
    assert '    .AddSequence("PinSeq")' in code
    assert '"-10 ; 0 ; 10"' in code
    assert "    .Start\nEnd With" in code


def test_ds_simulate_task_and_update_all() -> None:
    project = DsProject()
    result, _ = run_tool("ds simulate", {**BASE, "task": "SPara1"}, project=project)
    assert result == {
        "project_path": "demo.cst",
        "task": "SPara1",
        "ran": True,
        "updated_all": False,
    }
    assert project.schematic.calls == [("reset",), ("name", "SPara1"), ("update",)]

    project = DsProject()
    result, _ = run_tool("ds simulate", BASE, project=project)
    assert result["task"] is None
    assert result["ran"] is False
    assert result["updated_all"] is True
    assert project.schematic.calls == [("update_results",)]

    with pytest.raises(RuntimeError, match="schematic interface"):
        run_tool("ds simulate", BASE, project=DsProject(schematic=False))


def test_ds_export_touchstone_calls_schematic_api() -> None:
    project = DsProject()
    result, _ = run_tool(
        "ds export-touchstone",
        {
            **BASE,
            "result_path": "1D Results\\S-Parameters\\S2,1",
            "output": "D:\\work\\exports\\s21",
        },
        project=project,
    )
    assert result["exported"] is True
    assert result["impedance"] == 50.0
    assert project.schematic.calls == [
        ("touchstone", "1D Results\\S-Parameters\\S2,1", "D:\\work\\exports\\s21", "50.0")
    ]

    refused = DsProject(accept_export=False)
    with pytest.raises(RuntimeError, match="refused the Touchstone export"):
        run_tool(
            "ds export-touchstone",
            {**BASE, "result_path": "1D Results\\S-Parameters\\S1,1", "output": "out"},
            project=refused,
        )

    with pytest.raises(RuntimeError, match="schematic interface"):
        run_tool(
            "ds export-touchstone",
            {**BASE, "result_path": "1D Results\\S-Parameters\\S1,1", "output": "out"},
            project=DsProject(schematic=False),
        )


def test_vba_execute_target_ds_and_title() -> None:
    result, ex = run_tool(
        "vba execute",
        {
            **BASE,
            "code": 'StoreDoubleParameter "L", "1.2"',
            "target": "ds",
            "title": "set L",
        },
    )
    assert result["executed"] is True
    assert ex.immediate == [
        'ReportInformationToWindow("set L")\nStoreDoubleParameter "L", "1.2"'
    ]


def test_vba_execute_target_ds_uses_schematic_executor() -> None:
    project = DsProject()
    tool_def = get_tool("vba execute")
    args = tool_def.input_model.model_validate(
        {**BASE, "code": "Print 1", "target": "ds"}
    )
    result = tool_def.handler(args, ToolContext(project=project))
    assert result["entrypoint"] == "schematic.execute_vba_code"
    assert project.model3d.codes == []
    assert project.schematic.codes == [("Sub Main()\nPrint 1\nEnd Sub\n", 30.0)]
