from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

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


def test_material_list_bundled_and_library(tmp_path: Path, monkeypatch) -> None:
    result, _ = run("material list", {"source": "bundled"})
    assert result["source"] == "bundled"
    assert result["category"] == "all"
    assert result["count"] == 38
    assert any(material["name"] == "Copper" for material in result["materials"])
    assert all("category" in material for material in result["materials"])

    result, _ = run("material list", {"source": "bundled", "type": "metal"})
    assert result["category"] == "metal"
    assert result["count"] == 8
    assert any(material["name"] == "Copper" for material in result["materials"])

    result, _ = run("material list", {"source": "bundled", "type": "ferrite"})
    assert result["count"] == 5

    (tmp_path / "FR4.mtd").write_text("", encoding="utf-8")
    (tmp_path / "Air.mtd").write_text("", encoding="utf-8")
    (tmp_path / "notes.txt").write_text("", encoding="utf-8")
    monkeypatch.setenv("CST_MATERIALS_LIBRARY", str(tmp_path))
    result, _ = run("material list", {"source": "library"})
    assert result["source"] == "library"
    assert result["count"] == 2
    assert result["materials"] == ["Air", "FR4"]

    with pytest.raises(ValueError):
        run("material list", {"source": "library", "type": "metal"})

    monkeypatch.setenv("CST_MATERIALS_LIBRARY", str(tmp_path / "missing"))
    with pytest.raises(FileNotFoundError):
        run("material list", {"source": "library"})

    monkeypatch.delenv("CST_MATERIALS_LIBRARY")
    monkeypatch.delenv("CST_INSTALL_ROOT", raising=False)
    monkeypatch.setenv("CST_DISCOVER", "0")
    with pytest.raises(FileNotFoundError):
        run("material list", {"source": "library"})


def test_material_info_lookup() -> None:
    result, _ = run("material info", {"name": "copper"})
    assert result["name"] == "Copper"
    assert result["category"] == "metals"
    assert "conductivity" in result["properties"]
    with pytest.raises(ValueError):
        run("material info", {"name": "Unobtainium"})


def _project_material_rows() -> list[str]:
    rows = [
        "M\t0\tVacuum\tNormal",
        "M\t1\tYIG\tNormal",
        "P\tVacuum\tepsilon_x\t1",
        "P\tVacuum\tepsilon_y\t1",
        "P\tVacuum\tepsilon_z\t1",
        "P\tVacuum\tmu_x\t1",
        "P\tVacuum\tmu_y\t1",
        "P\tVacuum\tmu_z\t1",
        "P\tVacuum\tsigma_x\t0",
        "P\tVacuum\tsigma_y\t0",
        "P\tVacuum\tsigma_z\t0",
        "P\tYIG\tepsilon_x\t15.37",
        "P\tYIG\tepsilon_y\t15.37",
        "P\tYIG\tepsilon_z\t15.37",
        "P\tYIG\tmu_x\t1",
        "P\tYIG\tmu_y\t1",
        "P\tYIG\tmu_z\t1",
        "P\tYIG\tsigma_x\t0",
        "P\tYIG\tsigma_y\t0",
        "P\tYIG\tsigma_z\t0",
        "P\tYIG\tsigma_m_x\t0",
        "P\tYIG\tsigma_m_y\t0",
        "P\tYIG\tsigma_m_z\t0",
        "P\tYIG\tcolour_r\t0.4",
        "P\tYIG\tcolour_g\t0.2",
        "P\tYIG\tcolour_b\t0.8",
    ]
    return rows


def _write_project_history(tmp_path: Path) -> str:
    project_path = tmp_path / "demo.cst"
    history_path = tmp_path / "demo" / "Model" / "3D" / "ModelHistory.json"
    history_path.parent.mkdir(parents=True)
    history = {
        "general": {},
        "history": [
            {
                "caption": "Define Material:YIG",
                "type": "vba",
                "code": [
                    "With Material",
                    "  .Reset",
                    '  .Name "YIG"',
                    '  .Type "Normal"',
                    '  .Epsilon "15.37"',
                    '  .Mu "1"',
                    '  .TanD "0.0001"',
                    '  .TanDGiven "True"',
                    '  .DispModelMu "Gyrotropic"',
                    '  .UseSISystem "False"',
                    '  .GyroMuFreq "10"',
                    '  .DispCoeff1Mu "2"',
                    '  .DispCoeff2Mu "1799.99"',
                    '  .DispCoeff3Mu "10"',
                    '  .DispCoeff4Mu "929.032"',
                    "  .Create",
                    "End With",
                ],
            }
        ],
    }
    history_path.write_text(json.dumps(history), encoding="utf-8")
    return str(project_path)


def test_material_list_project_source(tmp_path: Path) -> None:
    project_path = _write_project_history(tmp_path)
    rows = _project_material_rows()

    result, ex = run(
        "material list",
        {"source": "project", "project_path": project_path},
        query_rows=rows,
    )
    assert result["source"] == "project"
    assert result["detail"] == "names"
    assert result["count"] == 2
    assert result["materials"][0] == {"name": "Vacuum", "type": "Normal", "builtin": True}
    assert result["materials"][1] == {"name": "YIG", "type": "Normal", "builtin": False}
    assert "properties" not in result["materials"][0]
    assert "GETOFNUMBER" not in ex.queries[0]
    assert "GetNumberOfMaterials" in ex.queries[0]
    assert "GetEpsilon" not in ex.queries[0]

    result, ex = run(
        "material list",
        {"source": "project", "project_path": project_path, "detail": "summary"},
        query_rows=rows,
    )
    assert "GetEpsilon" in ex.queries[0]
    yig = result["materials"][1]
    assert yig["properties"]["epsilon"] == 15.37
    assert yig["properties"]["tan_d_e"] == 0.0001
    assert "saturation_magnetization_4pi_ms_g" not in yig["properties"]

    result, _ = run(
        "material list",
        {"source": "project", "project_path": project_path, "detail": "full"},
        query_rows=rows,
    )
    yig = result["materials"][1]
    props = yig["properties"]
    assert props["epsilon"] == 15.37
    assert props["mu"] == 1
    assert props["tan_d_e"] == 0.0001
    assert props["dispersion_mu_model"] == "Gyrotropic"
    assert props["lande_g"] == 2
    assert props["saturation_magnetization_4pi_ms_g"] == 1799.99
    assert props["linewidth_oe"] == 10
    assert props["applied_field_oe"] == 929.032
    assert props["use_si_system"] is False
    assert props["colour"] == [0.4, 0.2, 0.8]

    with pytest.raises(ValidationError):
        run("material list", {"source": "project"})
    with pytest.raises(ValidationError):
        run(
            "material list",
            {"source": "project", "project_path": project_path, "type": "ferrite"},
        )


def test_material_info_vector_bias_history(tmp_path: Path) -> None:
    project_path = tmp_path / "vec.cst"
    history_path = tmp_path / "vec" / "Model" / "3D" / "ModelHistory.json"
    history_path.parent.mkdir(parents=True)
    history = {
        "general": {},
        "history": [
            {
                "caption": "Define Material:YIG",
                "type": "vba",
                "code": [
                    "With Material",
                    "  .Reset",
                    '  .Name "YIG"',
                    '  .Type "Normal"',
                    '  .DispModelMu "Gyrotropic"',
                    '  .DispCoeff4Mu "0"',
                    '  .DispCoeff4MuX "0"',
                    '  .DispCoeff4MuY "0"',
                    '  .DispCoeff4MuZ "929.532"',
                    "  .Create",
                    "End With",
                ],
            }
        ],
    }
    history_path.write_text(json.dumps(history), encoding="utf-8")
    result, _ = run(
        "material info",
        {"name": "YIG", "project_path": str(project_path)},
        query_rows=_project_material_rows(),
    )
    props = result["properties"]
    assert props["applied_field_oe"] == 929.532
    assert props["applied_field_axis"] == "z"
    assert "applied_field_z_oe" not in props


def test_material_info_project_source(tmp_path: Path) -> None:
    project_path = _write_project_history(tmp_path)
    rows = _project_material_rows()

    result, ex = run(
        "material info",
        {"name": "yig", "project_path": project_path},
        query_rows=rows,
    )
    assert result["name"] == "YIG"
    assert result["source"] == "project"
    assert result["category"] == "project"
    assert result["type"] == "Normal"
    assert result["definition_source"] == "live+history"
    props = result["properties"]
    assert props["epsilon"] == 15.37
    assert props["tan_d_e"] == 0.0001
    assert props["dispersion_mu_model"] == "Gyrotropic"
    assert props["saturation_magnetization_4pi_ms_g"] == 1799.99
    assert props["applied_field_oe"] == 929.032
    assert "GetEpsilon" in ex.queries[0]

    # Explicit source bundled keeps the old bundled lookup.
    bundled, _ = run(
        "material info",
        {"name": "copper", "source": "bundled", "project_path": project_path},
        query_rows=rows,
    )
    assert bundled["category"] == "metals"

    with pytest.raises(ValueError, match="available"):
        run(
            "material info",
            {"name": "Missing", "source": "project", "project_path": project_path},
            query_rows=rows,
        )
    with pytest.raises(ValidationError):
        run("material info", {"name": "YIG", "source": "project"})

    # Without a history file, only live properties are reported.
    other_project = str(tmp_path / "fresh.cst")
    result, _ = run(
        "material info",
        {"name": "YIG", "source": "project", "project_path": other_project},
        query_rows=rows,
    )
    assert result["definition_source"] == "live"
    assert "tan_d_e" not in result["properties"]
    assert result["properties"]["epsilon"] == 15.37


def test_material_project_query_errors() -> None:
    with pytest.raises(RuntimeError, match="failed to query materials"):
        run(
            "material list",
            {"source": "project", "project_path": "missing.cst"},
            query_rows=["E\tno active project"],
        )


def test_material_load_assign_delete(tmp_path: Path, monkeypatch) -> None:
    library = tmp_path / "library"
    library.mkdir()
    (library / "FR4.mtd").write_text(
        "[Definition]\n"
        '     .FrqType "all"\n'
        '     .Type "Normal"\n'
        '     .Epsilon "4.4"\n'
        '     .Mu "1.0"\n'
        "     .Create\n"
        "[Type]\n",
        encoding="utf-8",
    )
    (library / "Copper (annealed).mtd").write_text(
        "[Definition]\n"
        '     .FrqType "all"\n'
        '     .Type "Lossy metal"\n'
        '     .Kappa "5.8e+007"\n'
        "     .Create\n"
        "[Attributes]\n",
        encoding="utf-8",
    )
    from cst_studio_cli.engine.tools import material as material_tools

    monkeypatch.setattr(material_tools, "_library_dir", lambda: library)

    _, ex = run(
        "material load",
        {**BASE, "library_name": "FR4", "target_name": "sub1"},
    )
    assert ex.history[0][0] == "Define Material:sub1"
    assert ex.history[0][1] == (
        "With Material\n"
        "  .Reset\n"
        '  .Name "sub1"\n'
        '  .FrqType "all"\n'
        '  .Type "Normal"\n'
        '  .Epsilon "4.4"\n'
        '  .Mu "1.0"\n'
        "  .Create\n"
        "End With"
    )

    _, ex = run("material load", {**BASE, "library_name": "FR4"})
    assert ex.history[0][0] == "Define Material:FR4"
    assert '  .Name "FR4"' in ex.history[0][1]

    # library names containing parentheses must be accepted
    result, ex = run(
        "material load",
        {**BASE, "library_name": "Copper (annealed)", "target_name": "Copper"},
    )
    assert result["steps"][0]["history_name"] == "Define Material:Copper"
    assert '  .Type "Lossy metal"' in ex.history[0][1]

    with pytest.raises(FileNotFoundError):
        run("material load", {**BASE, "library_name": "Missing"})

    _, ex = run(
        "material assign",
        {**BASE, "solid": "component1:patch", "material": "FR4"},
    )
    assert ex.history[0][0] == "change material: component1:patch"
    assert ex.history[0][1] == 'Solid.ChangeMaterial "component1:patch", "FR4"'
    with pytest.raises(ValidationError):
        run("material assign", {**BASE, "solid": "1bad", "material": "FR4"})

    _, ex = run("material delete", {**BASE, "name": "FR4"})
    assert ex.history[0][0] == "delete material: FR4"
    assert ex.history[0][1] == 'With Material\n  .Delete "FR4"\nEnd With'


def test_material_create_basic_and_lossy_metal() -> None:
    _, ex = run("material create", {**BASE, "name": "my_mat"})
    assert ex.history[0][0] == "Define Material:my_mat"
    assert ex.history[0][1] == (
        "With Material\n"
        "  .Reset\n"
        '  .Name "my_mat"\n'
        '  .Type "Normal"\n'
        '  .Colour "0.6", "0.6", "0.6"\n'
        '  .Transparency "0"\n'
        '  .Epsilon "1"\n'
        '  .Mu "1"\n'
        '  .Sigma "0"\n'
        '  .TanD "0"\n'
        '  .TanDFreq "0"\n'
        '  .TanDGiven "False"\n'
        '  .TanDModel "ConstTanD"\n'
        '  .TanDM "0"\n'
        '  .TanDMFreq "0"\n'
        '  .TanDMGiven "False"\n'
        "  .Create\n"
        "End With"
    )

    _, ex = run(
        "material create",
        {**BASE, "name": "lossy", "model": "lossy_metal", "conductivity": 5.8e7},
    )
    code = ex.history[0][1]
    assert '  .Type "Lossy metal"' in code
    assert '  .Sigma "58000000"' in code
    assert '  .Mu "1"' in code
    with pytest.raises(ValidationError):
        run("material create", {**BASE, "name": "lossy", "model": "lossy_metal"})
    with pytest.raises(ValidationError):
        run(
            "material create",
            {**BASE, "name": "lossy", "model": "lossy_metal", "conductivity": 0},
        )


def test_material_create_anisotropic_and_dispersive() -> None:
    _, ex = run(
        "material create",
        {
            **BASE,
            "name": "aniso",
            "model": "anisotropic",
            "epsilon_x": 2, "epsilon_y": 3, "epsilon_z": 4,
            "mu_x": 1, "mu_y": 1, "mu_z": 1,
            "tan_d_x": 0.01,
        },
    )
    code = ex.history[0][1]
    assert '  .Type "Anisotropic"' in code
    assert '  .EpsilonX "2"' in code
    assert '  .EpsilonZ "4"' in code
    assert '  .MuZ "1"' in code
    assert '  .TanDX "0.01"' in code
    with pytest.raises(ValidationError):
        run(
            "material create",
            {**BASE, "name": "aniso", "model": "anisotropic", "epsilon_x": 2},
        )

    _, ex = run(
        "material create",
        {
            **BASE,
            "name": "deb",
            "model": "debye",
            "epsilon_inf": 4,
            "delta_epsilon": 2,
            "relaxation_time_ps": 10,
            "order": 2,
            "debye_tan_d": 0.01,
        },
    )
    code = ex.history[0][1]
    assert '  .SetDispersionModelEps "Debye 2nd Order"' in code
    assert '  .EpsilonInfinity "4"' in code
    assert '  .DispEps "2"' in code
    assert '  .DispCoeff0Eps "10"' in code
    assert '  .TanDe "0.01"' in code
    _, ex = run(
        "material create",
        {
            **BASE, "name": "deb2", "model": "debye",
            "epsilon_inf": 4, "delta_epsilon": 2, "relaxation_time_ps": 10,
        },
    )
    assert '  .SetDispersionModelEps "Debye 1st Order"' in ex.history[0][1]
    assert ".TanDe" not in ex.history[0][1]
    with pytest.raises(ValidationError):
        run(
            "material create",
            {**BASE, "name": "deb", "model": "debye", "epsilon_inf": 4},
        )

    _, ex = run(
        "material create",
        {
            **BASE,
            "name": "lor",
            "model": "lorentz",
            "epsilon_inf": 4,
            "delta_epsilon": 2,
            "resonant_freq_ghz": 3.5,
            "damping_freq_ghz": 0.2,
        },
    )
    code = ex.history[0][1]
    assert '  .SetDispersionModelEps "Lorentz"' in code
    assert '  .LorentzEpsInf "4"' in code
    assert '  .LorentzDispEps "2"' in code
    assert '  .LorentzFreqEps "3.5"' in code
    assert '  .LorentzGamma0Eps "0.2"' in code

    _, ex = run(
        "material create",
        {
            **BASE, "name": "dru", "model": "drude",
            "plasma_freq_ghz": 10, "collision_freq_ghz": 1,
        },
    )
    code = ex.history[0][1]
    assert '  .SetDispersionModelEps "Drude"' in code
    assert '  .DrudeFreqEps "10"' in code
    assert '  .DrudeGammaEps "1"' in code

    _, ex = run(
        "material create",
        {
            **BASE,
            "name": "fer",
            "model": "ferrite",
            "epsilon": 10,
            "tan_d_e": 0.0001,
            "saturation_magnetization_ka_m": 140,
            "linewidth_oe": 50,
            "applied_field_ka_m": 100,
        },
    )
    code = ex.history[0][1]
    assert '  .DispModelMu "Gyrotropic"' in code
    assert '  .UseSISystem "False"' in code
    assert '  .DispCoeff1Mu "2"' in code
    assert '  .DispCoeff2Mu "1759.29"' in code
    assert '  .DispCoeff3Mu "50"' in code
    assert '  .DispCoeff4Mu "0"' in code
    assert '  .DispCoeff4MuX "0"' in code
    assert '  .DispCoeff4MuY "0"' in code
    assert '  .DispCoeff4MuZ "1256.64"' in code

    _, ex = run(
        "material create",
        {
            **BASE,
            "name": "fer_x",
            "model": "ferrite",
            "saturation_magnetization_ka_m": 140,
            "linewidth_oe": 50,
            "applied_field_ka_m": 100,
            "applied_field_axis": "x",
        },
    )
    code = ex.history[0][1]
    assert '  .DispCoeff4Mu "0"' in code
    assert '  .DispCoeff4MuX "1256.64"' in code
    assert '  .DispCoeff4MuY "0"' in code
    assert '  .DispCoeff4MuZ "0"' in code

    _, ex = run(
        "material create",
        {
            **BASE,
            "name": "tmp",
            "model": "temp_dependent",
            "epsilon": 4,
            "conductivity": 0.01,
            "temp_coeff_epsilon_ppm_k": -50,
            "temp_coeff_conductivity": 0.001,
            "reference_temp_c": 25,
        },
    )
    code = ex.history[0][1]
    assert '  .Epsilon "4"' in code
    assert '  .Sigma "0.01"' in code
    assert '  .ReferenceTemperature "25"' in code
    assert '  .TempCoeffEpsilon "-50"' in code
    assert '  .TempCoeffConductivity "0.001"' in code

    _, ex = run(
        "material create",
        {
            **BASE,
            "name": "cc",
            "model": "cole_cole",
            "epsilon_inf": 4,
            "delta_epsilon": 2,
            "relaxation_time_ps": 10,
            "alpha": 0.3,
        },
    )
    code = ex.history[0][1]
    assert '  .SetDispersionModelEps "Cole Cole 1st Order"' in code
    assert '  .Alpha "0.3"' in code
    with pytest.raises(ValidationError):
        run(
            "material create",
            {**BASE, "name": "cc", "model": "cole_cole", "epsilon_inf": 4},
        )
