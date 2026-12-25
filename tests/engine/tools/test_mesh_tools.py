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


def test_mesh_type_density_adaptive_pml() -> None:
    _, ex = run("mesh type", {"mesh_type": "tetrahedral"})
    assert ex.history[0][0] == "Set Mesh Type"
    assert last_code(ex) == 'With Mesh\n  .MeshType "Tetrahedral"\nEnd With'

    _, ex = run("mesh type", {"mesh_type": "hexahedral"})
    assert last_code(ex) == 'With Mesh\n  .MeshType "PBA"\nEnd With'
    _, ex = run("mesh type", {"mesh_type": "hexahedral_tlm"})
    assert last_code(ex) == 'With Mesh\n  .MeshType "HexahedralTLM"\nEnd With'

    _, ex = run("mesh density", {})
    assert ex.history[0][0] == "Set Mesh Density"
    assert last_code(ex) == (
        "With MeshSettings\n"
        '  .SetMeshType "Hex"\n'
        '  .Set "StepsPerWaveNear", "5"\n'
        '  .Set "StepsPerWaveFar", "5"\n'
        '  .Set "StepsPerBoxNear", "5"\n'
        '  .Set "StepsPerBoxFar", "1"\n'
        "End With\n"
        "With Mesh\n"
        '  .RatioLimit "10"\n'
        "End With"
    )

    _, ex = run("mesh adaptive", {})
    assert last_code(ex) == (
        "FDSolver.MeshAdaptionTet True\n"
        "With MeshAdaption3D\n"
        '  .SetType "HighFrequencyTet"\n'
        '  .SetAdaptionStrategy "Energy"\n'
        '  .Errorlimit "0.02"\n'
        '  .MaxDeltaS "0.02"\n'
        '  .MaxPasses "3"\n'
        '  .MinPasses "2"\n'
        "End With"
    )
    _, ex = run("mesh adaptive", {"enabled": False})
    assert last_code(ex) == "FDSolver.MeshAdaptionTet False"
    with pytest.raises(ValidationError):
        run("mesh adaptive", {"max_passes": 1})

    _, ex = run("mesh pml", {})
    assert last_code(ex) == (
        "With Boundary\n"
        '  .Layer "4"\n'
        '  .Reflection "0.01"\n'
        "End With"
    )
    with pytest.raises(ValidationError):
        run("mesh pml", {"num_layers": 2})
    with pytest.raises(ValidationError):
        run("mesh type", {"mesh_type": "bogus"})


def test_mesh_min_step_fpbavoid_refinement_fixpoint_group() -> None:
    _, ex = run("mesh min-step", {"num_steps": 7})
    assert ex.history[0][0] == "set Mesh.MinimumStepNumber"
    assert last_code(ex) == 'Mesh.MinimumStepNumber "7"'

    _, ex = run("mesh fpbavoid", {"enabled": False})
    assert last_code(ex) == "Mesh.FPBAAvoidNonRegUnite False"

    _, ex = run(
        "mesh refinement",
        {"solid": "comp:s1", "refinement_factor": 2.5},
    )
    assert ex.history[0][0] == "Add Mesh Refinement:comp:s1"
    assert last_code(ex) == (
        "With Solid\n"
        '  .SetMeshRefinement "comp:s1", True, 2.5, True, 2.5\n'
        "End With"
    )

    _, ex = run(
        "mesh fixpoint",
        {"x": 1, "y": "y0", "z": 0},
    )
    assert ex.history[0][0] == "Add Fixed Point"
    assert last_code(ex) == (
        "With Mesh\n"
        '  .AddFixpoint "1", "y0", "0"\n'
        "End With"
    )
    _, ex = run("mesh fixpoint", {"x": 1, "y": 2, "z": 3})
    assert ex.history[0][0] == "Add Fixed Point"
    assert ".FixedPointName" not in last_code(ex)

    result, ex = run(
        "mesh group",
        {"group_name": "g", "solids": ["component1:s1", "component1:s2"]},
    )
    assert [label for label, _ in ex.history] == [
        "create mesh group: g",
        "add item to group: g",
        "add item to group: g",
    ]
    assert ex.history[0][1] == 'Group.Add "g", "mesh"'
    assert ex.history[1][1] == 'Group.AddItem "solid$component1:s1", "g"'
    assert result["steps"][2]["history_name"] == "add item to group: g"


def test_mesh_info_and_quality_queries() -> None:
    rows = [
        "mesh_type\tPBA",
        "total_cells\t0",
        "mesh_points\t1234",
        "min_edge_length\t0.1",
        "max_edge_length\t1.234",
        "critical_cells\t5",
    ]
    result, ex = run("mesh info", {}, query_rows=rows)
    assert len(ex.queries) == 1
    assert result["values"] == {
        "mesh_type": "PBA",
        "mesh_points": 1234,
        "min_edge_length": 0.1,
        "max_edge_length": 1.234,
        "critical_cells": 5,
    }
    assert "total_cells" in result["errors"]

    result, _ = run(
        "mesh quality",
        {},
        query_rows=["total_cells\t5000", "mesh_points\t6000", "critical_cells\t2"],
    )
    assert result["values"]["total_cells"] == 5000
    assert "aspect-ratio" in result["note"]


def test_mesh_info_tetrahedral_omits_hex_only_mesh_points() -> None:
    rows = [
        "mesh_type\tTetrahedral",
        "total_cells\t142732",
        "mesh_points.error\tThis mesh command only works with the hexahedral mesh. Currently the tetrahedral mesh is active.",
        "min_edge_length\t0.0776",
        "max_edge_length\t4.604",
        "critical_cells\t0",
    ]
    result, ex = run("mesh info", {}, query_rows=rows)
    assert len(ex.queries) == 1
    assert result["values"] == {
        "mesh_type": "Tetrahedral",
        "total_cells": 142732,
        "min_edge_length": 0.0776,
        "max_edge_length": 4.604,
        "critical_cells": 0,
    }
    assert "errors" not in result
    assert "mesh_points" not in result["values"]
