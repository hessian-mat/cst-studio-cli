from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Literal

from pydantic import Field, field_validator, model_validator

from ..vba import VBABuilder, vba_dimension, vba_string_literal
from .helper import add_history, parse_kv_rows, query_kv_lines, query_line, to_scaler
from .registry import Dimension, ProjectInput, ToolContext, tool

SolverType = Literal[
    "HF Time Domain",
    "HF Eigenmode",
    "HF Frequency Domain",
    "HF IntegralEq",
    "HF Multilayer",
    "HF Asymptotic",
    "LF EStatic",
    "LF MStatic",
    "LF Stationary Current",
    "LF Frequency Domain",
    "LF Time Domain (MQS)",
    "PT Tracking",
    "PT Wakefields",
    "PT PIC",
    "Thermal Steady State",
    "Thermal Transient",
    "Mechanics",
]

StimulationPort = Literal["all", "all_floquet", "list", "plane_wave"]

_SOLVER_INFO_FIELDS = [
    ("solver_type", "GetSolverType()"),
    ("fmin", "Solver.GetFmin"),
    ("fmax", "Solver.GetFmax"),
    ("n_frequency_samples", "Solver.GetNFsamples"),
    ("number_of_ports", "Solver.GetNumberOfPorts"),
    ("stimulation_port", "Solver.GetStimulationPort"),
    ("last_solver_time_s", "Solver.GetLastSolverTime"),
]


_FD_BLOCK_RE = re.compile(r"With\s+FDSolver\b(.*?)\bEnd With", re.DOTALL)
_FD_INTERVAL_RE = re.compile(
    r'\.AddSampleInterval\s+"([^"]*)"\s*,\s*"([^"]*)"\s*,\s*"([^"]+)"\s*,'
    r'\s*"([^"]+)"\s*,\s*"?([A-Za-z]+)"?'
)


def _last_match(pattern: str, text: str) -> str | None:
    matches = re.findall(pattern, text)
    if not matches:
        return None
    value = matches[-1]
    if isinstance(value, tuple):
        return value
    return value.strip()


def _fd_solver_config(project_path: str) -> dict[str, Any] | None:
    path = Path(project_path).expanduser()
    model_mod = path.with_suffix("") / "Model" / "3D" / "Model.mod"
    if not model_mod.is_file():
        return None
    try:
        text = model_mod.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    blocks = _FD_BLOCK_RE.findall(text)
    if not blocks:
        return None
    block = blocks[-1]

    def number(pattern: str, source: str = block) -> int | None:
        raw = _last_match(pattern, source)
        if raw is None:
            return None
        try:
            return int(float(raw))
        except (TypeError, ValueError):
            return None

    freq_samples = number(r'\.FrequencySamples\s+"([^"]+)"')
    if freq_samples is None:
        freq_samples = number(r'\.FrequencySamples\s+"([^"]+)"', text)
    result_samples = number(r'\.SetNumberOfResultDataSamples\s+"([^"]+)"')
    if result_samples is None:
        result_samples = number(r'\.SetNumberOfResultDataSamples\s+"([^"]+)"', text)
    intervals: list[dict[str, Any]] = []
    for lo, hi, n_raw, mode, adaptation in _FD_INTERVAL_RE.findall(block):
        try:
            n = int(float(n_raw))
        except ValueError:
            continue
        intervals.append(
            {
                "min": lo,
                "max": hi,
                "samples": n,
                "mode": mode,
                "adaptation": adaptation,
            }
        )
    solver_samples = (
        sum(item["samples"] for item in intervals)
        if intervals
        else freq_samples
    )
    method = _last_match(r'\.SetMethod\s+"([^"]+)"\s*,\s*"([^"]+)"', block)
    if method is None:
        method = _last_match(r'\.SetMethod\s+"([^"]+)"\s*,\s*"([^"]+)"', text)
    mesh_type = method[0].strip() if isinstance(method, tuple) else None
    sweep_type = method[1].strip() if isinstance(method, tuple) else None
    if all(
        value is None
        for value in (freq_samples, result_samples, solver_samples, mesh_type, sweep_type)
    ):
        return None
    return {
        "frequency_samples": freq_samples,
        "result_data_samples": result_samples,
        "solver_samples": solver_samples,
        "mesh_type": mesh_type,
        "sweep_type": sweep_type,
        "sample_intervals": intervals,
    }


def _port_count_from_tree(ctx: ToolContext, project_path: str) -> int | None:
    if not Path(project_path).expanduser().is_file():
        return None
    try:
        project = ctx.require_project(project_path)
    except Exception:  # noqa: BLE001
        return None
    modeler = getattr(project, "modeler", None)
    getter = getattr(modeler, "get_tree_items", None)
    if not callable(getter):
        return None
    try:
        items = [str(item) for item in getter()]
    except Exception:  # noqa: BLE001
        return None
    names: set[str] = set()
    for item in items:
        parts = item.split("\\")
        if len(parts) >= 2 and parts[0] == "Ports":
            names.add(parts[1])
    return len(names)


_STIMULATION_TARGET_MAP = {
    "all": "All",
    "all_floquet": "All+Floquet",
    "list": "List",
    "plane_wave": "Plane wave",
}
_FD_MESH_MAP = {"tetrahedral": "Tetrahedral", "hexahedral": "Hexahedral"}
_MULTILAYER_SWEEP_MAP = {"interpolated": "General purpose", "discrete": "Discrete samples only"}
_PRECONDITIONER_MAP = {"ilu": "Type 1", "multilevel": "Type 2"}


class SolverTypeInput(ProjectInput):
    solver_type: SolverType = Field(
        examples=["HF Time Domain"],
        description="CST solver type name passed to ChangeSolverType.",
    )


class SolverOptionsInput(ProjectInput):
    stimulation_target: StimulationPort = Field(
        default="all", description="Stimulation port selector."
    )
    stimulation_mode: str = Field(
        default="All",
        description="Stimulation mode selector: 'All' or a positive mode number (e.g. '1').",
    )
    steady_state_limit: float = Field(default=-40, description="Steady-state limit in dB.")
    mesh_adaptation: bool = Field(default=False, description="Enable mesh adaptation.")
    auto_norm_impedance: bool = Field(default=True, description="Normalize S-parameters automatically.")
    norming_impedance: float = Field(default=50, gt=0, description="Norming impedance in ohms.")
    calculate_modes_only: bool = Field(default=False, description="Calculate modes only.")
    s_para_symmetry: bool = Field(default=False, description="Use S-parameter symmetry.")
    store_td_results: bool = Field(default=False, description="Store time-domain results in cache.")
    run_discretizer_only: bool = Field(default=False, description="Run the discretizer only.")
    full_deembedding: bool = Field(default=False, description="Enable full de-embedding.")
    superimpose_plw: bool = Field(default=False, description="Superimpose plane-wave excitation.")
    use_sensitivity: bool = Field(default=False, description="Use sensitivity analysis.")
    num_pulse_widths: int | None = Field(
        default=None,
        ge=1,
        description="Maximum number of pulse widths (Solver.NumberOfPulseWidths).",
    )

    @field_validator("stimulation_mode", mode="before")
    @classmethod
    def _validate_stimulation_mode(cls, value: Any) -> Any:
        if isinstance(value, int) and not isinstance(value, bool):
            value = str(value)
        if isinstance(value, str):
            text = value.strip()
            if text == "All" or (text.isdigit() and int(text) >= 1):
                return text
        raise ValueError("stimulation_mode must be 'All' or a positive mode number")


class SolverAccelerationInput(ProjectInput):
    use_parallelization: bool = Field(default=True, description="Enable parallelization.")
    max_threads: int = Field(default=1024, ge=1, description="Maximum number of threads.")
    max_cpu_devices: int = Field(default=2, ge=1, description="Maximum number of CPU devices.")
    remote_calc: bool = Field(default=False, description="Enable remote calculation.")
    use_distributed: bool = Field(default=False, description="Enable distributed computing.")
    max_distributed_ports: int = Field(default=64, ge=1, description="Maximum distributed computing ports.")
    distribute_matrix: bool = Field(default=True, description="Distribute matrix calculation.")
    mpi_parallel: bool = Field(default=False, description="Enable MPI parallelization.")
    auto_mpi: bool = Field(default=False, description="Enable automatic MPI.")
    hardware_accel: bool = Field(default=True, description="Enable hardware acceleration.")
    max_gpus: int = Field(default=4, ge=1, description="Maximum number of GPUs.")


class TimeDomainInput(ProjectInput):
    accuracy: float = Field(default=-40, ge=-80, le=0, description="Steady-state accuracy in dB.")
    stimulation_port: int = Field(default=1, ge=1, description="Stimulation port number.")
    normalize_to_fixed_impedance: bool = Field(
        default=True, description="Normalize to a fixed reference impedance."
    )
    fixed_impedance: float = Field(default=50.0, gt=0, description="Fixed reference impedance in ohms.")


class FrequencyDomainInput(ProjectInput):
    accuracy: float = Field(default=1e-6, gt=0, description="Solver accuracy.")
    f_min: Dimension = Field(default=0, description="Minimum frequency.")
    f_max: Dimension = Field(description="Maximum frequency.")
    num_samples: int = Field(default=1001, ge=1, description="Number of frequency samples.")
    sweep_type: Literal["interpolated", "discrete", "general_purpose"] = Field(
        default="interpolated", description="Frequency sweep type."
    )
    mesh_type: Literal["tetrahedral", "hexahedral"] = Field(
        default="tetrahedral", description="Mesh type used by the frequency-domain solver."
    )

    @model_validator(mode="after")
    def _check_range(self) -> "FrequencyDomainInput":
        try:
            low = float(self.f_min)
            high = float(self.f_max)
        except (TypeError, ValueError):
            return self
        if low < 0 or high <= 0:
            raise ValueError("f_min must be >= 0 and f_max must be > 0")
        if low >= high:
            raise ValueError(f"f_min ({self.f_min}) must be less than f_max ({self.f_max})")
        return self


class EigenmodeInput(ProjectInput):
    num_modes: int = Field(default=5, ge=1, le=1000, description="Number of modes.")
    accuracy: float = Field(default=1e-6, gt=0, description="Solver accuracy.")
    f_min: Dimension = Field(default=0, description="Minimum frequency.")


class EigenmodeAdvancedInput(ProjectInput):
    num_modes: int = Field(default=5, ge=1, le=50, description="Number of modes.")
    frequency_estimate_ghz: Dimension | None = Field(
        default=None, description="Optional target frequency estimate."
    )
    accuracy: float = Field(default=1e-6, gt=0, description="Solver accuracy.")
    solver_order: int = Field(default=1, ge=1, le=3, description="Solver order (1-3).")


class IntegralEquationInput(ProjectInput):
    accuracy: float = Field(default=1e-3, gt=0, description="Solver accuracy.")
    max_iterations: int = Field(default=1000, ge=1, le=100000, description="Maximum iterations.")


class IntegralEquationAdvancedInput(ProjectInput):
    accuracy: float = Field(default=1e-3, gt=0, description="Solver accuracy.")
    max_iterations: int = Field(default=1000, ge=1, le=100000, description="Maximum iterations.")
    preconditioner: Literal["ilu", "multilevel"] = Field(default="ilu", description="Preconditioner type.")
    low_frequency_stabilization: bool = Field(default=False, description="Enable low-frequency stabilization.")


class MultilayerInput(ProjectInput):
    f_min: Dimension = Field(default=0, description="Minimum frequency.")
    f_max: Dimension = Field(description="Maximum frequency.")
    num_samples: int = Field(default=501, ge=1, description="Number of frequency samples.")
    sweep_type: Literal["interpolated", "discrete"] = Field(
        default="interpolated", description="Frequency sweep type."
    )

    @model_validator(mode="after")
    def _check_range(self) -> "MultilayerInput":
        try:
            low = float(self.f_min)
            high = float(self.f_max)
        except (TypeError, ValueError):
            return self
        if low < 0 or high <= 0:
            raise ValueError("f_min must be >= 0 and f_max must be > 0")
        if low >= high:
            raise ValueError(f"f_min ({self.f_min}) must be less than f_max ({self.f_max})")
        return self


class SolverInfoInput(ProjectInput):
    pass


@tool(
    path=("solver", "type"),
    description="Change the CST solver type.",
)
def solver_type(args: SolverTypeInput, ctx: ToolContext) -> dict[str, Any]:
    code = f"ChangeSolverType({vba_string_literal(args.solver_type, 'solver_type')})"
    return add_history(
        ctx, args.project_path, f"change solver type to {args.solver_type}", code
    )


@tool(
    path=("solver", "options"),
    description="Configure time-domain solver settings.",
)
def solver_options(args: SolverOptionsInput, ctx: ToolContext) -> dict[str, Any]:
    builder = (
        VBABuilder("Solver")
        .set("Method", "Hexahedral")
        .set("CalculationType", "TD-S")
        .set("StimulationPort", _STIMULATION_TARGET_MAP[args.stimulation_target])
        .set("StimulationMode", args.stimulation_mode)
        .set_value("SteadyStateLimit", args.steady_state_limit)
        .set_bool("MeshAdaption", args.mesh_adaptation)
        .set_bool("AutoNormImpedance", args.auto_norm_impedance)
        .set_value("NormingImpedance", args.norming_impedance)
        .set_bool("CalculateModesOnly", args.calculate_modes_only)
        .set_bool("SParaSymmetry", args.s_para_symmetry)
        .set_bool("StoreTDResultsInCache", args.store_td_results)
        .set_bool("RunDiscretizerOnly", args.run_discretizer_only)
        .set_bool("FullDeembedding", args.full_deembedding)
        .set_bool("SuperimposePLWExcitation", args.superimpose_plw)
        .set_bool("UseSensitivityAnalysis", args.use_sensitivity)
    )
    if args.num_pulse_widths is not None:
        builder.set_value("NumberOfPulseWidths", args.num_pulse_widths)
    code = 'Mesh.SetCreator "High Frequency"\n' + builder.build()
    return add_history(ctx, args.project_path, "Define Solver", code)


@tool(
    path=("solver", "acceleration"),
    description="Configure solver parallelization and hardware acceleration.",
)
def solver_acceleration(args: SolverAccelerationInput, ctx: ToolContext) -> dict[str, Any]:
    code = (
        VBABuilder("Solver")
        .set_bool("UseParallelization", args.use_parallelization)
        .set_value("MaximumNumberOfThreads", args.max_threads)
        .set_value("MaximumNumberOfCPUDevices", args.max_cpu_devices)
        .set_bool("RemoteCalculation", args.remote_calc)
        .set_bool("UseDistributedComputing", args.use_distributed)
        .set_value("MaxNumberOfDistributedComputingPorts", args.max_distributed_ports)
        .set_bool("DistributeMatrixCalculation", args.distribute_matrix)
        .set_bool("MPIParallelization", args.mpi_parallel)
        .set_bool("AutomaticMPI", args.auto_mpi)
        .set_bool("HardwareAcceleration", args.hardware_accel)
        .set_value("MaximumNumberOfGPUs", args.max_gpus)
        .build()
    )
    return add_history(ctx, args.project_path, "Set Solver Acceleration", code)


@tool(
    path=("solver", "td"),
    description="Configure the time-domain solver.",
)
def solver_time_domain(args: TimeDomainInput, ctx: ToolContext) -> dict[str, Any]:
    builder = (
        VBABuilder("Solver")
        .set("SteadyStateLimit", str(int(round(args.accuracy))))
        .set_value("StimulationPort", args.stimulation_port)
        .set_bool("AutoNormImpedance", args.normalize_to_fixed_impedance)
    )
    if args.normalize_to_fixed_impedance:
        builder.set_value("NormingImpedance", args.fixed_impedance)
    return add_history(
        ctx, args.project_path, "Configure Time Domain Solver", builder.build()
    )


@tool(
    path=("solver", "fd"),
    description="Configure the frequency-domain solver.",
)
def solver_frequency_domain(args: FrequencyDomainInput, ctx: ToolContext) -> dict[str, Any]:
    sweep_map = {
        "interpolated": "General purpose",
        "general_purpose": "General purpose",
        "discrete": "Discrete samples only",
    }
    f_min = vba_dimension(args.f_min, "f_min")
    f_max = vba_dimension(args.f_max, "f_max")
    samples = vba_dimension(args.num_samples, "num_samples")
    builder = (
        VBABuilder("FDSolver")
        .call("Reset")
        .call_with_args("SetMethod", _FD_MESH_MAP[args.mesh_type], sweep_map[args.sweep_type])
        .set_value("AccuracyTet", args.accuracy)
        .set_value("AccuracyHex", args.accuracy)
        .set_value("FrequencySamples", args.num_samples)
        .set_raw("Stimulation", '"All+Floquet", "All"')
    )
    if args.sweep_type == "discrete":
        # Clear CST's default automatic sampling interval, otherwise it is
        # kept alongside the explicit interval and the solver runs twice the
        # requested number of samples.
        builder.call_with_args("ResetSampleIntervals", "all")
        builder.set_raw(
            "AddSampleInterval",
            f"{f_min}, {f_max}, {samples}, \"Equidistant\", False",
        )
    builder.set_value("SetNumberOfResultDataSamples", args.num_samples).set(
        "SetResultDataSamplingMode", "Frequency (linear)"
    )
    code = f"Solver.FrequencyRange {f_min}, {f_max}\n" + builder.build()
    return add_history(
        ctx, args.project_path, "Configure Frequency Domain Solver", code
    )


@tool(
    path=("solver", "eigenmode"),
    description="Configure the eigenmode solver.",
)
def solver_eigenmode(args: EigenmodeInput, ctx: ToolContext) -> dict[str, Any]:
    builder = (
        VBABuilder("EigenmodeSolver")
        .set_value("SetNumberOfModes", args.num_modes)
        .set_value("SetAccuracy", args.accuracy)
    )
    try:
        nonzero = float(args.f_min) != 0
    except (TypeError, ValueError):
        nonzero = True
    if nonzero:
        builder.set_raw(
            "SetFrequencyTarget", f"True, {vba_dimension(args.f_min, 'f_min')}"
        )
    return add_history(ctx, args.project_path, "Configure Eigenmode Solver", builder.build())


@tool(
    path=("solver", "eigenmode-advanced"),
    description="Configure advanced eigenmode settings for higher-order modes.",
)
def solver_eigenmode_advanced(args: EigenmodeAdvancedInput, ctx: ToolContext) -> dict[str, Any]:
    builder = (
        VBABuilder("EigenmodeSolver")
        .set_value("SetNumberOfModes", args.num_modes)
    )
    if args.frequency_estimate_ghz is not None:
        builder.set_raw(
            "SetFrequencyTarget",
            f"True, {vba_dimension(args.frequency_estimate_ghz, 'frequency_estimate_ghz')}",
        )
    builder.set_value("SetAccuracy", args.accuracy).set_bool(
        "SetMeshAdaptationHex", False
    ).set_value("SetOrderTet", args.solver_order)
    return add_history(
        ctx, args.project_path, "Configure Eigenmode Solver (Advanced)", builder.build()
    )


@tool(
    path=("solver", "ie"),
    description="Configure the integral equation solver.",
)
def solver_ie(args: IntegralEquationInput, ctx: ToolContext) -> dict[str, Any]:
    code = "\n".join(
        (
            VBABuilder("IESolver")
            .set("SetAccuracySetting", "Custom")
            .set_value("SetiMoMACC_I", args.accuracy)
            .build(),
            VBABuilder("FDSolver")
            .set_value("MaxIterations", args.max_iterations)
            .build(),
        )
    )
    return add_history(
        ctx, args.project_path, "Configure Integral Equation Solver", code
    )


@tool(
    path=("solver", "ie-advanced"),
    description="Configure advanced IE settings: preconditioner, MLFMM, and more.",
)
def solver_ie_advanced(args: IntegralEquationAdvancedInput, ctx: ToolContext) -> dict[str, Any]:
    code = "\n".join(
        (
            VBABuilder("IESolver")
            .set("SetAccuracySetting", "Custom")
            .set_value("SetiMoMACC_I", args.accuracy)
            .set("PreconditionerType", _PRECONDITIONER_MAP[args.preconditioner])
            .set_bool("LowFrequencyStabilization", args.low_frequency_stabilization)
            .build(),
            VBABuilder("FDSolver")
            .set_value("MaxIterations", args.max_iterations)
            .build(),
        )
    )
    return add_history(
        ctx, args.project_path, "Configure Integral Equation Solver (Advanced)", code
    )


@tool(
    path=("solver", "multilayer"),
    description="Configure the planar multilayer solver.",
)
def solver_multilayer(args: MultilayerInput, ctx: ToolContext) -> dict[str, Any]:
    f_min = vba_dimension(args.f_min, "f_min")
    f_max = vba_dimension(args.f_max, "f_max")
    fd_block = (
        VBABuilder("FDSolver")
        .call("Reset")
        .call_with_args("SetMethod", 'Hexahedral', _MULTILAYER_SWEEP_MAP[args.sweep_type])
        .set_value("FrequencySamples", args.num_samples)
        .build()
    )
    ie_block = VBABuilder("IESolver").set_bool("Multilayer", True).build()
    code = f"Solver.FrequencyRange {f_min}, {f_max}\n{fd_block}\n{ie_block}"
    return add_history(ctx, args.project_path, "Configure Multilayer Solver", code)


@tool(
    path=("solver", "info"),
    description="Read current solver configuration and status.",
)
def solver_info(args: SolverInfoInput, ctx: ToolContext) -> dict[str, Any]:
    rows = query_line(ctx, query_kv_lines(_SOLVER_INFO_FIELDS))
    values, errors = parse_kv_rows(rows)
    parsed = {
        key: (value if key == "solver_type" else to_scaler(value))
        for key, value in values.items()
    }
    if parsed.get("solver_type") == "HF Frequency Domain":
        fd = _fd_solver_config(args.project_path)
        if fd is not None:
            if fd["solver_samples"] is not None:
                parsed["n_frequency_samples"] = fd["solver_samples"]
                errors.pop("n_frequency_samples", None)
            for source_key, output_key in (
                ("frequency_samples", "fd_frequency_samples"),
                ("result_data_samples", "fd_result_data_samples"),
                ("mesh_type", "fd_mesh_type"),
                ("sweep_type", "fd_sweep_type"),
            ):
                if fd[source_key] is not None:
                    parsed[output_key] = fd[source_key]
    samples = parsed.get("n_frequency_samples")
    if not isinstance(samples, (int, float)) or samples <= 0:
        fallback = _fd_solver_config(args.project_path)
        if fallback is not None and fallback["solver_samples"] is not None:
            parsed["n_frequency_samples"] = fallback["solver_samples"]
            errors.pop("n_frequency_samples", None)
    ports = parsed.get("number_of_ports")
    if not isinstance(ports, (int, float)) or ports <= 0:
        fallback = _port_count_from_tree(ctx, args.project_path)
        if fallback is not None:
            parsed["number_of_ports"] = fallback
            errors.pop("number_of_ports", None)
    result: dict[str, Any] = {
        "project_path": args.project_path,
        "values": parsed,
    }
    if errors:
        result["errors"] = errors
    return result


__all__ = [
    "EigenmodeAdvancedInput",
    "EigenmodeInput",
    "FrequencyDomainInput",
    "IntegralEquationAdvancedInput",
    "IntegralEquationInput",
    "MultilayerInput",
    "SolverAccelerationInput",
    "SolverInfoInput",
    "SolverOptionsInput",
    "SolverTypeInput",
    "TimeDomainInput",
    "solver_acceleration",
    "solver_eigenmode",
    "solver_eigenmode_advanced",
    "solver_frequency_domain",
    "solver_ie",
    "solver_ie_advanced",
    "solver_info",
    "solver_multilayer",
    "solver_options",
    "solver_time_domain",
    "solver_type",
]
