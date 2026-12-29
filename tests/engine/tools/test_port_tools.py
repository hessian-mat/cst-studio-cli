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
    def __init__(
        self,
        query_rows: list[str] | None = None,
        query_responses: list[list[str]] | None = None,
    ) -> None:
        self.history: list[tuple[str, str]] = []
        self.immediate: list[str] = []
        self.queries: list[str] = []
        self.query_rows = list(query_rows or [])
        self.query_responses = (
            [list(rows) for rows in query_responses] if query_responses else None
        )
        self._query_index = 0

    def add_history(self, code: str, *, label: str | None = None, **_kwargs: object) -> FakeResult:
        self.history.append((label or "", code))
        return FakeResult(label=label, entrypoint="fake.add_history")

    def execute_now(self, code: str, **_kwargs: object) -> FakeResult:
        self.immediate.append(code)
        return FakeResult(entrypoint="fake.execute_now")

    def query(self, code: str, **_kwargs: object) -> list[str]:
        self.queries.append(code)
        if self.query_responses is not None:
            index = min(self._query_index, len(self.query_responses) - 1)
            self._query_index += 1
            return list(self.query_responses[index])
        return list(self.query_rows)


def run(
    name: str,
    payload: dict,
    *,
    query_rows: list[str] | None = None,
    query_responses: list[list[str]] | None = None,
):
    tool_def = get_tool(name)
    args = tool_def.input_model.model_validate(
        {"project_path": "demo.cst", **payload}
    )
    executor = FakeExecutor(query_rows=query_rows, query_responses=query_responses)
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
    assert '  .Label ""' in code
    assert '  .Type "Voltage"' in code
    assert '  .Impedance "50"' in code
    assert '  .SetP1 False, "0", "0", "0"' in code
    assert '  .SetP2 False, "0", "0", "1"' in code
    assert '  .InvertDirection "False"' in code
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


def test_port_plane_wave_floquet_list_delete() -> None:
    _, ex = run("port create plane-wave", {})
    assert ex.history[0][0] == "Add Plane Wave"
    assert last_code(ex) == (
        "With PlaneWave\n"
        "  .Reset\n"
        "  .Normal 0, 0, 1\n"
        "  .EVector 1, 0, 0\n"
        '  .Polarization "Linear"\n'
        "  .Store\n"
        "End With"
    )
    _, ex = run("port create plane-wave", {"polarization": "circular"})
    code = last_code(ex)
    assert '  .Polarization "Circular"' in code
    assert '  .CircularDirection "Left"' in code
    assert '  .ReferenceFrequency "1"' in code
    assert "  .EVector" in code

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
        "  .Delete 3\n"
        "End With"
    )


def test_port_create_discrete_face() -> None:
    result, ex = run(
        "port create discrete-face",
        {
            "port_number": 1,
            "port_type": "s_parameter",
            "impedance": 50,
            "monitor": True,
            "center_edge": True,
            "edge1": "ground:ground@-Lcpw,0,-t",
            "edge2": "ground:ground@-Lcpw-Wg,0,-t",
        },
    )
    assert [label for label, _ in ex.history] == [
        "Pick:discrete face port edges",
        "Define Discrete Face Port:1",
        "Clear picks",
    ]
    assert ex.history[0][1] == (
        "Pick.ClearAllPicks\n"
        'Pick.PickEdgeFromPoint "ground:ground", -Lcpw, 0, -t\n'
        'Pick.PickEdgeFromPoint "ground:ground", -Lcpw-Wg, 0, -t'
    )
    assert ex.history[1][1] == (
        "With DiscreteFacePort\n"
        "  .Reset\n"
        '  .PortNumber "1"\n'
        '  .Label ""\n'
        '  .Type "Sparameter"\n'
        '  .Impedance "50"\n'
        '  .VoltageAmplitude "1"\n'
        '  .CurrentAmplitude "1"\n'
        '  .Monitor "True"\n'
        '  .CenterEdge "True"\n'
        '  .SetP1 "True", "-Lcpw", "0", "-t"\n'
        '  .SetP2 "True", "-Lcpw-Wg", "0", "-t"\n'
        '  .LocalCoordinates "False"\n'
        '  .InvertDirection "False"\n'
        '  .UseProjection "False"\n'
        '  .ReverseProjection "False"\n'
        '  .FaceType "Linear"\n'
        '  .AllowFullSize "True"\n'
        "  .Create\n"
        "End With"
    )
    assert ex.history[2][1] == "Pick.ClearAllPicks"
    assert [step["history_name"] for step in result["steps"]] == [
        "Pick:discrete face port edges",
        "Define Discrete Face Port:1",
        "Clear picks",
    ]

    _, ex = run(
        "port create discrete-face",
        {
            "port_number": 2,
            "port_type": "current",
            "impedance": 75,
            "voltage_amplitude": 2.5,
            "current_amplitude": 0.5,
            "monitor": False,
            "center_edge": False,
            "local_coordinates": True,
            "invert_direction": True,
            "use_projection": True,
            "reverse_projection": True,
            "face_type": "curved",
            "allow_full_size": False,
            "label": "feed",
            "edge1": "component1:box@1,2,3",
            "edge2": "component1:box@1,2,4",
        },
    )
    code = ex.history[1][1]
    assert '  .PortNumber "2"\n' in code
    assert '  .Label "feed"\n' in code
    assert '  .Type "Current"\n' in code
    assert '  .Impedance "75"\n' in code
    assert '  .VoltageAmplitude "2.5"\n' in code
    assert '  .CurrentAmplitude "0.5"\n' in code
    assert '  .Monitor "False"\n' in code
    assert '  .CenterEdge "False"\n' in code
    assert '  .SetP1 "True", "1", "2", "3"\n' in code
    assert '  .SetP2 "True", "1", "2", "4"\n' in code
    assert '  .LocalCoordinates "True"\n' in code
    assert '  .InvertDirection "True"\n' in code
    assert '  .UseProjection "True"\n' in code
    assert '  .ReverseProjection "True"\n' in code
    assert '  .FaceType "Curved"\n' in code
    assert '  .AllowFullSize "False"\n' in code
    assert ex.history[0][1] == (
        "Pick.ClearAllPicks\n"
        'Pick.PickEdgeFromPoint "component1:box", 1, 2, 3\n'
        'Pick.PickEdgeFromPoint "component1:box", 1, 2, 4'
    )

    for bad in (
        {"port_number": 1, "edge1": "ground:ground", "edge2": "ground:ground@0,0,0"},
        {"port_number": 1, "edge1": "ground:ground@0,0", "edge2": "ground:ground@0,0,0"},
        {"port_number": 1, "edge1": "ground@0,0,0", "edge2": "ground:ground@0,0,0"},
        {"port_number": 1, "port_type": "lumped", "edge1": "a:b@0,0,0", "edge2": "a:b@0,0,1"},
        {"port_number": 1, "edge1": "a:b@0,0,0"},
    ):
        with pytest.raises(ValidationError):
            run("port create discrete-face", bad)


def test_port_list_details() -> None:
    basic = ["port\t1"]
    detail = "port\t1\tfeed\t-32.3\t0\t-0.035\t4\t2.6\t0.6\tSParameter\t50\tTrue"
    result, ex = run(
        "port list", {"details": True}, query_responses=[basic, [detail]]
    )
    assert result["ports"] == [1]
    assert result["details"] == [
        {
            "port": 1,
            "label": "feed",
            "center": [-32.3, 0.0, -0.035],
            "face_port_type": 4,
            "size1": 2.6,
            "size2": 0.6,
            "type": "SParameter",
            "impedance": 50.0,
            "monitor": True,
        }
    ]
    assert "Port.StartPortNumberIteration()" in ex.queries[0]
    assert "GetPortCenterCoordinates" in ex.queries[1]
    assert "GetFacePortTypeAndSize" in ex.queries[1]
    assert "DiscreteFacePort.GetProperties" in ex.queries[1]

    # Non-face port row: no face-port type/size and no face properties.
    result, _ = run(
        "port list",
        {"details": True},
        query_responses=[basic, ["port\t2\t\t1\t2\t3\t0\t0\t0\t\t0\tFalse"]],
    )
    row = result["details"][0]
    assert row["face_port_type"] is None
    assert row["size1"] is None
    assert row["size2"] is None
    assert row["type"] is None
    assert row["impedance"] is None
    assert row["monitor"] is None


def test_port_create_discrete_options() -> None:
    _, ex = run(
        "port create discrete",
        {
            "port_number": 2,
            "port_type": "s_parameter",
            "impedance": 75,
            "voltage_amplitude": 2.0,
            "current_amplitude": 0.5,
            "monitor": False,
            "radius": 0.05,
            "invert_direction": True,
            "local_coordinates": True,
            "label": "feed",
            "x1": 0, "y1": 0, "z1": 0,
            "x2": 0, "y2": 0, "z2": 1,
        },
    )
    code = last_code(ex)
    assert '  .Label "feed"\n' in code
    assert '  .Impedance "75"\n' in code
    assert '  .Voltage "2"\n' in code
    assert '  .Current "0.5"\n' in code
    assert '  .InvertDirection "True"\n' in code
    assert '  .LocalCoordinates "True"\n' in code
    assert '  .Monitor "False"\n' in code
    assert '  .Radius "0.05"\n' in code
