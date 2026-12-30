from __future__ import annotations

from typing import Any

from ..vba import vba_number, vba_string_literal

SWEEP_SIMULATION_TYPES: dict[str, str] = {
    "transient": "Transient",
    "frequency-domain": "Frequency",
    "eigenmode": "Eigenmode",
}

ACTIVE_SOLVER_SWEEP_TYPES: dict[str, str] = {
    "HF Time Domain": "transient",
    "HF Frequency Domain": "frequency-domain",
    "HF Eigenmode": "eigenmode",
}

DEFAULT_SIMULATION_TYPE = "transient"

RESULT_FOLDERS: tuple[str, ...] = ("1D Results", "2D/3D Results", "Farfields")

NON_RESULT_ITEMS: frozenset[str] = frozenset({"Materials"})


def sweep_type_for_solver(solver_type: str | None) -> str | None:
    if not solver_type:
        return None
    return ACTIVE_SOLVER_SWEEP_TYPES.get(solver_type.strip())


def sequence_name(parameter: str) -> str:
    return f"cst_cli_{parameter}"


def build_parameter_sweep_vba(
    parameter: str,
    start: Any,
    stop: Any,
    steps: int,
    *,
    simulation_type: str = DEFAULT_SIMULATION_TYPE,
    clear_existing: bool = True,
) -> str:
    if simulation_type not in SWEEP_SIMULATION_TYPES:
        raise ValueError(
            f"unsupported simulation_type {simulation_type!r}; "
            f"expected one of {sorted(SWEEP_SIMULATION_TYPES)}"
        )
    steps_int = int(steps)
    if steps_int < 2:
        raise ValueError("a parameter sweep needs at least 2 steps")
    sequence = sequence_name(parameter)
    lines = [
        "With ParameterSweep",
        f"  .SetSimulationType {vba_string_literal(SWEEP_SIMULATION_TYPES[simulation_type], 'simulation_type')}",
    ]
    if clear_existing:
        lines.append("  .DeleteAllSequences")
    else:
        lines += [
            "  On Error Resume Next",
            f"  .DeleteSequence {vba_string_literal(sequence, 'sequence')}",
            "  On Error GoTo 0",
        ]
    lines += [
        f"  .AddSequence {vba_string_literal(sequence, 'sequence')}",
        (
            f"  .AddParameter_Samples {vba_string_literal(sequence, 'sequence')}, "
            f"{vba_string_literal(parameter, 'parameter')}, "
            f"{vba_number(start, 'start')}, {vba_number(stop, 'stop')}, "
            f"{steps_int}, False"
        ),
        "End With",
    ]
    return "\n".join(lines)


__all__ = [
    "ACTIVE_SOLVER_SWEEP_TYPES",
    "DEFAULT_SIMULATION_TYPE",
    "NON_RESULT_ITEMS",
    "RESULT_FOLDERS",
    "SWEEP_SIMULATION_TYPES",
    "build_parameter_sweep_vba",
    "sequence_name",
    "sweep_type_for_solver",
]
