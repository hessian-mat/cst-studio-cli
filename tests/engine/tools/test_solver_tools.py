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


def test_solver_type_options_acceleration() -> None:
    _, ex = run("solver type", {"solver_type": "HF Time Domain"})
    assert ex.history[0][0] == "change solver type to HF Time Domain"
    assert last_code(ex) == 'ChangeSolverType("HF Time Domain")'

    _, ex = run("solver options", {})
    assert ex.history[0][0] == "Define Solver"
    code = last_code(ex)
    assert code.startswith('Mesh.SetCreator "High Frequency"\nWith Solver\n  .Method "Hexahedral"')
    assert '  .CalculationType "TD-S"' in code
    assert '  .StimulationPort "All"' in code
    assert '  .SteadyStateLimit "-40"' in code
    assert '  .MeshAdaption "False"' in code
    assert '  .AutoNormImpedance "True"' in code
    assert '  .NormingImpedance "50"' in code
    assert '  .UseSensitivityAnalysis "False"' in code

    _, ex = run("solver options", {"num_pulse_widths": 80})
    assert '  .NumberOfPulseWidths "80"' in last_code(ex)

    _, ex = run("solver options", {"stimulation_target": "all_floquet", "stimulation_mode": 1})
    code = last_code(ex)
    assert '  .StimulationPort "All+Floquet"' in code
    assert '  .StimulationMode "1"' in code
    with pytest.raises(ValidationError):
        run("solver options", {"stimulation_target": "Zmin"})
    with pytest.raises(ValidationError):
        run("solver options", {"stimulation_mode": "first"})
    with pytest.raises(ValidationError):
        run("solver type", {"solver_type": "Tetrahedral"})

    _, ex = run("solver acceleration", {})
    assert ex.history[0][0] == "Set Solver Acceleration"
    code = last_code(ex)
    assert '  .UseParallelization "True"' in code
    assert '  .MaximumNumberOfThreads "1024"' in code
    assert '  .MaximumNumberOfCPUDevices "2"' in code
    assert '  .HardwareAcceleration "True"' in code
    assert '  .MaximumNumberOfGPUs "4"' in code


def test_solver_td_fd_eigenmode_ie_multilayer() -> None:
    _, ex = run("solver td", {})
    assert ex.history[0][0] == "Configure Time Domain Solver"
    assert last_code(ex) == (
        "With Solver\n"
        "  .SteadyStateLimit \"-40\"\n"
        '  .StimulationPort "1"\n'
        '  .AutoNormImpedance "True"\n'
        '  .NormingImpedance "50"\n'
        "End With"
    )

    _, ex = run(
        "solver td",
        {"accuracy": -30, "stimulation_port": 2, "normalize_to_fixed_impedance": False},
    )
    code = last_code(ex)
    assert '  .SteadyStateLimit "-30"' in code
    assert '  .StimulationPort "2"' in code
    assert '  .AutoNormImpedance "False"' in code
    assert ".NormingImpedance" not in code

    _, ex = run("solver fd", {"f_max": 10})
    assert ex.history[0][0] == "Configure Frequency Domain Solver"
    assert last_code(ex) == (
        'Solver.FrequencyRange "0", "10"\n'
        "With FDSolver\n"
        "  .Reset\n"
        '  .SetMethod "Tetrahedral", "General purpose"\n'
        '  .AccuracyTet "1e-06"\n'
        '  .AccuracyHex "1e-06"\n'
        '  .FrequencySamples "1001"\n'
        '  .Stimulation "All+Floquet", "All"\n'
        '  .SetNumberOfResultDataSamples "1001"\n'
        '  .SetResultDataSamplingMode "Frequency (linear)"\n'
        "End With"
    )
    _, ex = run(
        "solver fd",
        {"f_min": 5, "f_max": 15, "num_samples": 201, "sweep_type": "discrete",
         "mesh_type": "hexahedral"},
    )
    code = last_code(ex)
    assert '  .SetMethod "Hexahedral", "Discrete samples only"' in code
    assert '  .ResetSampleIntervals "all"' in code
    assert code.index('  .ResetSampleIntervals "all"') < code.index(
        '  .AddSampleInterval "5", "15", "201", "Equidistant", False'
    )
    assert '  .AddSampleInterval "5", "15", "201", "Equidistant", False' in code
    with pytest.raises(ValidationError):
        run("solver fd", {"f_min": 10, "f_max": 10})

    _, ex = run("solver eigenmode", {})
    assert last_code(ex) == (
        "With EigenmodeSolver\n"
        '  .SetNumberOfModes "5"\n'
        '  .SetAccuracy "1e-06"\n'
        "End With"
    )
    _, ex = run("solver eigenmode", {"f_min": 2.5})
    assert '  .SetFrequencyTarget True, "2.5"' in last_code(ex)

    _, ex = run(
        "solver eigenmode-advanced",
        {"num_modes": 4, "frequency_estimate_ghz": 2.5, "solver_order": 2},
    )
    assert last_code(ex) == (
        "With EigenmodeSolver\n"
        '  .SetNumberOfModes "4"\n'
        '  .SetFrequencyTarget True, "2.5"\n'
        '  .SetAccuracy "1e-06"\n'
        '  .SetMeshAdaptationHex "False"\n'
        '  .SetOrderTet "2"\n'
        "End With"
    )
    _, ex = run("solver eigenmode-advanced", {})
    assert ".SetFrequencyTarget" not in last_code(ex)

    _, ex = run("solver ie", {})
    assert last_code(ex) == (
        "With IESolver\n"
        '  .SetAccuracySetting "Custom"\n'
        '  .SetiMoMACC_I "0.001"\n'
        "End With\n"
        "With FDSolver\n"
        '  .MaxIterations "1000"\n'
        "End With"
    )

    _, ex = run("solver ie-advanced", {})
    assert last_code(ex) == (
        "With IESolver\n"
        '  .SetAccuracySetting "Custom"\n'
        '  .SetiMoMACC_I "0.001"\n'
        '  .PreconditionerType "Type 1"\n'
        '  .LowFrequencyStabilization "False"\n'
        "End With\n"
        "With FDSolver\n"
        '  .MaxIterations "1000"\n'
        "End With"
    )

    _, ex = run("solver multilayer", {"f_max": 12})
    assert last_code(ex) == (
        'Solver.FrequencyRange "0", "12"\n'
        "With FDSolver\n"
        "  .Reset\n"
        '  .SetMethod "Hexahedral", "General purpose"\n'
        '  .FrequencySamples "501"\n'
        "End With\n"
        "With IESolver\n"
        '  .Multilayer "True"\n'
        "End With"
    )
    with pytest.raises(ValidationError):
        run("solver multilayer", {"f_max": -1})


def test_solver_info_query() -> None:
    rows = [
        "solver_type\tHF Time Domain",
        "fmin\t1.5",
        "fmax\t6",
        "n_frequency_samples\t1001",
        "number_of_ports\t2",
        "stimulation_port.error\tno such method",
    ]
    result, ex = run("solver info", {}, query_rows=rows)
    assert len(ex.queries) == 1
    assert 'Debug.Print "solver_type"' in ex.queries[0]
    assert result["values"] == {
        "solver_type": "HF Time Domain",
        "fmin": 1.5,
        "fmax": 6,
        "n_frequency_samples": 1001,
        "number_of_ports": 2,
    }
    assert result["errors"] == {"stimulation_port": "no such method"}


def test_solver_info_fd_sample_and_port_fallbacks(tmp_path) -> None:
    project = tmp_path / "p.cst"
    project.write_text("", encoding="utf-8")
    mod_dir = tmp_path / "p" / "Model" / "3D"
    mod_dir.mkdir(parents=True)
    (mod_dir / "Model.mod").write_text(
        'With FDSolver\n'
        '  .FrequencySamples "51"\n'
        '  .SetNumberOfResultDataSamples "201"\n'
        'End With\n',
        encoding="utf-8",
    )

    class FakeModeler:
        def get_tree_items(self):
            return ["Ports", "Ports\\Zmin", "Ports\\Zmax", "Components\\A"]

    class FakeProject:
        modeler = FakeModeler()

    tool_def = get_tool("solver info")
    args = tool_def.input_model.model_validate({"project_path": str(project)})
    executor = FakeExecutor(query_rows=[
        "solver_type\tHF Frequency Domain",
        "fmin\t8",
        "fmax\t12",
        "n_frequency_samples\t-1",
        "number_of_ports\t0",
    ])
    result = tool_def.handler(
        args, ToolContext(executor=executor, project=FakeProject(), project_path=str(project))
    )
    assert result["values"]["n_frequency_samples"] == 51
    assert result["values"]["fd_frequency_samples"] == 51
    assert result["values"]["fd_result_data_samples"] == 201
    assert result["values"]["number_of_ports"] == 2
    assert "errors" not in result

    # Expanded CST state with an automatic interval plus an explicit one:
    # the solver actually runs 8 samples even though FrequencySamples says 4.
    (mod_dir / "Model.mod").write_text(
        'With FDSolver\n'
        '  .FrequencySamples "4"\n'
        '  .SetMethod "Tetrahedral", "Discrete samples only"\n'
        '  .AddSampleInterval "", "", "4", "Automatic", "False"\n'
        '  .AddSampleInterval "9.5", "11", "4", "Equidistant", "False"\n'
        '  .SetNumberOfResultDataSamples "4"\n'
        'End With\n',
        encoding="utf-8",
    )
    result = tool_def.handler(
        args, ToolContext(executor=executor, project=FakeProject(), project_path=str(project))
    )
    values = result["values"]
    assert values["n_frequency_samples"] == 8
    assert values["fd_frequency_samples"] == 4
    assert values["fd_result_data_samples"] == 4
    assert values["fd_sweep_type"] == "Discrete samples only"
    assert values["fd_mesh_type"] == "Tetrahedral"
