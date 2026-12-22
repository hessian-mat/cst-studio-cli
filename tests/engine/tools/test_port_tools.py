from __future__ import annotations

from dataclasses import dataclass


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


def test_port_create_waveguide_discrete_lumped() -> None:
    _, ex = run(
        "port create waveguide",
        {
            "port_number": 1,
            "orientation": "zmax",
            "x_min": 0, "x_max": 0,
            "y_min": 0, "y_max": 10,
            "z_min": 0, "z_max": 10,
            "num_modes": 2,
        },
    )
    assert ex.history[0][0] == "Define Port:1"
    assert last_code(ex) == (
        "With Port\n"
        "  .Reset\n"
        '  .PortNumber "1"\n'
        '  .Label ""\n'
        '  .Coordinates "Free"\n'
        '  .Orientation "zmax"\n'
        '  .Xrange "0", "0"\n'
        '  .Yrange "0", "10"\n'
        '  .Zrange "0", "10"\n'
        '  .NumberOfModes "2"\n'
        "  .Create\n"
        "End With"
    )

    _, ex = run(
        "port create discrete",
        {
            "port_number": 2,
            "port_type": "voltage",
            "x1": 0, "y1": 0, "z1": 0,
            "x2": 0, "y2": 0, "z2": 1,
        },
    )
    code = last_code(ex)
    assert code.startswith("With DiscretePort\n  .Reset\n")
    assert '  .PortNumber "2"' in code
    assert '  .Type "Voltage"' in code
    assert '  .Impedance "50"' in code
    assert '  .SetP1 False, "0", "0", "0"' in code
    assert '  .SetP2 False, "0", "0", "1"' in code
    assert '  .Monitor "True"' in code
    assert "  .Create\nEnd With" in code

    _, ex = run(
        "port create lumped",
        {
            "name": "L1",
            "element_type": "r",
            "value": 50,
            "x1": 0, "y1": 0, "z1": 0,
            "x2": 0, "y2": 0, "z2": 1,
        },
    )
    assert ex.history[0][0] == "Define Lumped Element:L1"
    code = last_code(ex)
    assert '  .SetName "L1"' in code
    assert '  .SetType "rlcserial"' in code
    assert '  .SetR "50"' in code
    assert '  .SetL "0"' in code
    assert '  .SetC "0"' in code
    assert '  .SetP1 False, "0", "0", "0"' in code
    assert "  .Create\nEnd With" in code

    payload = {
        "name": "C1", "element_type": "c", "value": "1p",
        "x1": 0, "y1": 0, "z1": 0, "x2": 0, "y2": 0, "z2": 1,
    }
    _, ex = run("port create lumped", payload)
    code = last_code(ex)
    assert '  .SetC "1p"' in code
    assert '  .SetR "0"' in code
    _, ex = run("port create lumped", {**payload, "element_type": "rlc_parallel"})
    assert '  .SetType "rlcparallel"' in last_code(ex)


def test_port_plane_wave_floquet_multipin_list_delete() -> None:
    _, ex = run("port create plane-wave", {})
    assert ex.history[0][0] == "Add Plane Wave"
    assert last_code(ex) == (
        "With PlaneWave\n"
        "  .Reset\n"
        '  .Normal "z"\n'
        '  .Polarization "linear"\n'
        '  .EFieldVector "1"\n'
        '  .Theta "0"\n'
        '  .Phi "0"\n'
        '  .PolarizationAngle "0"\n'
        '  .EFieldAmplitudeTheta "1"\n'
        '  .EFieldAmplitudePhi "0"\n'
        "  .Store\n"
        "End With"
    )
    _, ex = run("port create plane-wave", {"polarization": "circular"})
    code = last_code(ex)
    assert '  .CircularPolarization "Left"' in code
    assert ".EFieldVector" not in code

    _, ex = run("port create floquet", {"orientation": "zmax", "num_modes": 3})
    assert last_code(ex) == (
        "With FloquetPort\n"
        '  .Port "Zmax"\n'
        '  .SetNumberOfModesConsidered "3"\n'
        "End With"
    )
    _, ex = run("port create floquet", {"orientation": "zmin", "num_modes": 2})
    code = last_code(ex)
    assert '  .Port "Zmin"' in code
    assert ".Reset" not in code

    _, ex = run(
        "port create multipin",
        {
            "port_number": 3,
            "orientation": "xmin",
            "x_min": 0, "x_max": 1,
            "y_min": 0, "y_max": 2,
            "z_min": 0, "z_max": 3,
        },
    )
    code = last_code(ex)
    assert '  .PortNumber "3"' in code
    assert '  .Orientation "xmin"' in code
    assert '  .Xrange "0", "1"' in code
    assert '  .NumberOfModes "1"' in code
    assert ".Coordinates" not in code

    result, ex = run(
        "port list", {}, query_rows=["port\t1", "port\t2", "noise"]
    )
    assert "Port.StartPortNumberIteration()" in ex.queries[0]
    assert result == {
        "project_path": "demo.cst",
        "count": 2,
        "ports": [1, 2],
        "floquet_ports": [],
    }

    class FakeModeler:
        def get_tree_items(self):
            return ["Ports", "Ports\\Zmax", "Ports\\Zmin", "Ports\\P1", "Components\\A"]

    class FakeProject:
        modeler = FakeModeler()

    tool_def = get_tool("port list")
    args = tool_def.input_model.model_validate({"project_path": "demo.cst"})
    executor = FakeExecutor(query_rows=["port\t1"])
    result = tool_def.handler(
        args,
        ToolContext(executor=executor, project=FakeProject(), project_path="demo.cst"),
    )
    assert result["ports"] == [1]
    assert result["floquet_ports"] == ["Zmin", "Zmax"]
    assert result["count"] == 3

    _, ex = run("port delete", {"port_number": 3})
    assert ex.history[0][0] == "delete port: 3"
    assert last_code(ex) == (
        "With Port\n"
        "  .Reset\n"
        '  .PortNumber "3"\n'
        "  .Delete\n"
        "End With"
    )
