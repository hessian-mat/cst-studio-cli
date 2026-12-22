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


def test_boundary_conditions_and_background() -> None:
    result, ex = run("boundary conditions", {})
    assert ex.history[0][0] == "define boundary"
    assert last_code(ex) == (
        "With Boundary\n"
        '  .Xmin "expanded open"\n'
        '  .Xmax "expanded open"\n'
        '  .Ymin "expanded open"\n'
        '  .Ymax "expanded open"\n'
        '  .Zmin "expanded open"\n'
        '  .Zmax "expanded open"\n'
        '  .Xsymmetry "none"\n'
        '  .Ysymmetry "none"\n'
        '  .Zsymmetry "none"\n'
        "End With"
    )
    assert result["steps"][0]["history_name"] == "define boundary"

    _, ex = run(
        "boundary conditions",
        {"x_min": "electric", "x_symmetry": "magnetic"},
    )
    assert '  .Xmin "electric"' in last_code(ex)
    assert '  .Xsymmetry "magnetic"' in last_code(ex)

    _, ex = run("boundary background", {})
    assert last_code(ex) == (
        "With Background\n"
        "  .Reset\n"
        '  .Type "Normal"\n'
        '  .Epsilon "1"\n'
        '  .Mu "1"\n'
        "End With"
    )

    _, ex = run("boundary background", {"background_type": "pec"})
    code = last_code(ex)
    assert '  .Type "PEC"' in code
    assert ".Epsilon" not in code
    assert ".Apply" not in code

    _, ex = run("boundary conditions", {"x_min": "expanded_open"})
    assert '  .Xmin "expanded open"' in last_code(ex)
    with pytest.raises(ValidationError):
        run("boundary conditions", {"x_min": "open (add space)"})


def test_boundary_space_symmetry_periodic_floquet_open_bc() -> None:
    _, ex = run("boundary space", {})
    assert ex.history[0][0] == "Set Background Space"
    assert last_code(ex) == (
        "With Background\n"
        "  .ResetBackground\n"
        '  .XminSpace "30"\n'
        '  .XmaxSpace "30"\n'
        '  .YminSpace "30"\n'
        '  .YmaxSpace "30"\n'
        '  .ZminSpace "50"\n'
        '  .ZmaxSpace "100"\n'
        '  .ApplyInAllDirections "False"\n'
        "End With"
    )

    _, ex = run("boundary symmetry", {"x_plane": "electric", "z_plane": "magnetic"})
    assert last_code(ex) == (
        "With Boundary\n"
        '  .Xsymmetry "electric"\n'
        '  .Ysymmetry "none"\n'
        '  .Zsymmetry "magnetic"\n'
        "End With"
    )

    _, ex = run("boundary periodic", {"phase_x_deg": 30})
    assert last_code(ex) == (
        "With Boundary\n"
        '  .Xmin "periodic"\n'
        '  .Xmax "periodic"\n'
        '  .Ymin "periodic"\n'
        '  .Ymax "periodic"\n'
        '  .XPeriodicShift "30"\n'
        '  .YPeriodicShift "0"\n'
        "End With"
    )

    _, ex = run("boundary floquet", {"num_modes": 4, "scan_theta_deg": 15, "scan_phi_deg": 20})
    assert last_code(ex) == (
        "With FloquetPort\n"
        "  .Reset\n"
        '  .SetDialogTheta "15"\n'
        '  .SetDialogPhi "20"\n'
        '  .Port "Zmin"\n'
        '  .SetNumberOfModesConsidered "4"\n'
        '  .Port "Zmax"\n'
        '  .SetNumberOfModesConsidered "4"\n'
        "End With"
    )

    _, ex = run("boundary open-bc", {"enabled": False})
    assert last_code(ex) == "FDSolver.ExtrudeOpenBC False"
    assert ex.history[0][0] == "set FDSolver ExtrudeOpenBC"

    with pytest.raises(ValidationError):
        run("boundary conditions", {"x_min": "bogus"})
    with pytest.raises(ValidationError):
        run("boundary floquet", {"scan_theta_deg": 100})


def test_boundary_unit_cell_fit_bbox_and_hexagonal_with_floquet() -> None:
    result, ex = run("boundary unit-cell", {})
    assert ex.history[0][0] == "set unit cell boundary"
    assert last_code(ex) == (
        "With Boundary\n"
        '  .Xmin "unit cell"\n'
        '  .Xmax "unit cell"\n'
        '  .Ymin "unit cell"\n'
        '  .Ymax "unit cell"\n'
        '  .Zmin "expanded open"\n'
        '  .Zmax "expanded open"\n'
        '  .Xsymmetry "none"\n'
        '  .Ysymmetry "none"\n'
        '  .Zsymmetry "none"\n'
        '  .ApplyInAllDirections "False"\n'
        '  .XPeriodicShift "0"\n'
        '  .YPeriodicShift "0"\n'
        '  .ZPeriodicShift "0"\n'
        '  .PeriodicUseConstantAngles "False"\n'
        '  .SetPeriodicBoundaryAngles "0", "0"\n'
        '  .SetPeriodicBoundaryAnglesDirection "outward"\n'
        '  .UnitCellFitToBoundingBox "True"\n'
        '  .UnitCellDs1 "0"\n'
        '  .UnitCellDs2 "0"\n'
        '  .UnitCellAngle "90"\n'
        "End With"
    )
    assert result["steps"][0]["history_name"] == "set unit cell boundary"
    assert result["unit_cell"]["fit_to_bounding_box"] is True
    assert "floquet" not in result

    result, ex = run(
        "boundary unit-cell",
        {
            "fit_to_bounding_box": False,
            "lattice": "hexagonal",
            "period": 7.5,
            "phase_x_deg": 30,
            "with_floquet": True,
            "num_modes": 4,
            "scan_theta_deg": 10,
            "scan_phi_deg": 20,
        },
    )
    code = last_code(ex)
    assert '  .XPeriodicShift "30"' in code
    assert '  .UnitCellFitToBoundingBox "False"' in code
    assert '  .UnitCellDs1 "7.5"' in code
    assert '  .UnitCellDs2 "7.5"' in code
    assert '  .UnitCellAngle "60"' in code
    assert "With FloquetPort\n" in code
    assert '  .SetDialogTheta "10"' in code
    assert '  .SetDialogPhi "20"' in code
    assert '  .SetNumberOfModesConsidered "4"' in code
    assert result["unit_cell"]["lattice"] == "hexagonal"
    assert result["unit_cell"]["angle_deg"] == 60
    assert result["floquet"] == {
        "zmin_modes": 4,
        "zmax_modes": 4,
        "theta_deg": 10,
        "phi_deg": 20,
    }


def test_boundary_unit_cell_rhombic_expressions_and_z_keep() -> None:
    _, ex = run(
        "boundary unit-cell",
        {
            "fit_to_bounding_box": False,
            "lattice": "rhombic",
            "ds1": "period_x",
            "ds2": "period_y",
            "angle_deg": 70,
            "z_bc": "keep",
        },
    )
    code = last_code(ex)
    assert '  .UnitCellDs1 "period_x"' in code
    assert '  .UnitCellDs2 "period_y"' in code
    assert '  .UnitCellAngle "70"' in code
    assert ".Zmin" not in code
    assert ".Zmax" not in code

    _, ex = run(
        "boundary unit-cell",
        {"fit_to_bounding_box": False, "ds1": 4.0, "ds2": 5.0},
    )
    code = last_code(ex)
    assert '  .UnitCellDs1 "4"' in code
    assert '  .UnitCellDs2 "5"' in code
    assert '  .UnitCellAngle "90"' in code

    _, ex = run(
        "boundary unit-cell",
        {"fit_to_bounding_box": False, "lattice": "rectangular", "ds1": 4, "ds2": 5},
    )
    assert '  .UnitCellAngle "90"' in last_code(ex)

    tool_def = get_tool("boundary unit-cell")
    assert tool_def.dry_run is not None
    args = tool_def.input_model.model_validate(
        {
            "project_path": "demo.cst",
            "fit_to_bounding_box": False,
            "lattice": "hexagonal",
            "period": 7.5,
        }
    )
    planned = tool_def.dry_run(args)
    assert '.UnitCellDs1 "7.5"' in planned["vba"]
    assert '.UnitCellAngle "60"' in planned["vba"]


def test_boundary_unit_cell_validation() -> None:
    bad_payloads = [
        {"ds1": 7.5},
        {"lattice": "hexagonal"},
        {"fit_to_bounding_box": False},
        {"fit_to_bounding_box": False, "ds1": 7.5},
        {"fit_to_bounding_box": False, "period": 7.5, "ds1": 7.5},
        {"fit_to_bounding_box": False, "period": 7.5, "lattice": "rhombic"},
        {"fit_to_bounding_box": False, "period": 7.5, "angle_deg": 90},
        {
            "fit_to_bounding_box": False,
            "lattice": "hexagonal",
            "ds1": 7.5,
            "ds2": 8.0,
        },
        {
            "fit_to_bounding_box": False,
            "lattice": "hexagonal",
            "ds1": 7.5,
            "ds2": 7.5,
            "angle_deg": 90,
        },
        {
            "fit_to_bounding_box": False,
            "lattice": "rectangular",
            "ds1": 4,
            "ds2": 5,
            "angle_deg": 60,
        },
        {
            "fit_to_bounding_box": False,
            "lattice": "rhombic",
            "ds1": 4,
            "ds2": 5,
        },
        {
            "fit_to_bounding_box": False,
            "lattice": "rhombic",
            "ds1": 4,
            "ds2": 5,
            "angle_deg": 180,
        },
        {"fit_to_bounding_box": False, "ds1": -1, "ds2": 5},
        {"with_floquet": True, "num_modes": 0},
        {"with_floquet": True, "scan_theta_deg": 100},
    ]
    for payload in bad_payloads:
        with pytest.raises(ValidationError):
            run("boundary unit-cell", payload)
