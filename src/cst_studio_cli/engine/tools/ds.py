from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

from pydantic import Field, field_validator, model_validator

from ..core.schematic import (
    CSTSchematicVBA,
    SchematicEndpoint,
    canonical_component_type,
)
from .helper import execute_now
from .parameter import ParamName
from .project import CapacitanceUnit, FrequencyUnit, InductanceUnit, ResistanceUnit
from .registry import Dimension, Name, ProjectInput, ToolContext, ToolInput, tool

BlockType = Literal["touchstone", "mws", "mws_file", "simulation_project_reference"]


class _PositionedInput(ProjectInput):
    x: int = Field(default=50000, description="Schematic X position.")
    y: int = Field(default=50000, description="Schematic Y position.")


class DsCreateResistorInput(_PositionedInput):
    name: Name = Field(description="Block name.")
    resistance: Dimension = Field(description="Resistance.")
    unit: ResistanceUnit = Field(default="Ohm", description="Resistance unit (case-sensitive).")


class DsCreateCapacitorInput(_PositionedInput):
    name: Name = Field(description="Block name.")
    capacitance: Dimension = Field(description="Capacitance.")
    unit: CapacitanceUnit = Field(default="pF", description="Capacitance unit (case-sensitive).")


class DsCreateInductorInput(_PositionedInput):
    name: Name = Field(description="Block name.")
    inductance: Dimension = Field(description="Inductance.")
    unit: InductanceUnit = Field(default="nH", description="Inductance unit (case-sensitive).")


class DsCreateDiodeInput(_PositionedInput):
    name: Name = Field(default="D1", description="Diode name.")
    spice_netlist: str | None = Field(
        default=None, description="SPICE netlist to import."
    )
    subcircuit_name: str = Field(default="", description="Subcircuit name.")
    dialect: str = Field(default="Combined", min_length=1, description="SPICE dialect.")
    model_type_index: int | None = Field(
        default=None, ge=0, description="Model Type index."
    )


class DsCreateGroundInput(_PositionedInput):
    name: Name = Field(default="GND1", description="Ground name.")


class DsCreatePortInput(_PositionedInput):
    name: Name = Field(description="Port name.")
    label: str | None = Field(default=None, description="Port label.")
    rotation: float = Field(default=0, description="Rotation in degrees.")
    number_of_ports: int | None = Field(default=None, ge=1, description="Number of ports.")
    differential: bool | None = Field(default=None, description="Differential flag.")
    common_reference: bool | None = Field(default=None, description="Common-reference flag.")


class SchematicEndpointInput(ToolInput):
    component_type: str = Field(
        default="Block",
        min_length=1,
        description='CST component type: "Block", "Probe" or "Externalport" (case-insensitive).',
    )
    name: str = Field(min_length=1, description="Component name.")
    port_index: int = Field(default=0, ge=0, description="Port index.")

    @field_validator("component_type", mode="before")
    @classmethod
    def _canonical_component_type(cls, value: Any) -> str:
        return canonical_component_type(value)


class DsConnectInput(ProjectInput):
    endpoints: list[SchematicEndpointInput] = Field(
        min_length=2, description="Endpoints to connect."
    )
    net: str = Field(default="", description="Net name.")
    new_subnet: bool = Field(default=False, description="Create a new subnet.")


class DsInsertBlockInput(_PositionedInput):
    name: Name = Field(description="Block name.")
    input: str = Field(min_length=1, description="File to insert.")
    type: BlockType = Field(default="touchstone", description="Block type.")
    relative_path: bool = Field(default=False, description="Store a project-relative path.")
    cache_files: bool | None = Field(default=None, description="Cache the file in the project.")
    simulation_task: str | None = Field(default=None, description="Simulation task name.")


class DsSweepFreqInput(ProjectInput):
    task: str = Field(default="SPara1", min_length=1, description="Task name.")
    f_min: float = Field(default=0.0, ge=0, description="Minimum frequency.")
    f_max: float = Field(default=10.0, gt=0, description="Maximum frequency.")
    samples: int = Field(default=101, ge=1, description="Frequency samples.")
    unit: FrequencyUnit = Field(default="GHz", description="Frequency unit (case-sensitive).")
    circuit_simulator: str = Field(default="cst", min_length=1, description="Circuit simulator.")
    broadband_sweep: bool = Field(default=False, description="Broadband sweep flag.")
    update_existing: bool = Field(default=True, description="Update an existing task.")

    @model_validator(mode="after")
    def _check_range(self) -> "DsSweepFreqInput":
        if self.f_max <= self.f_min:
            raise ValueError("f_max must be greater than f_min")
        return self


class DsSweepParamInput(ProjectInput):
    task: str = Field(default="PowerSweep1", min_length=1, description="Task name.")
    parameter: ParamName = Field(default="input_power_dbm", description="Parameter name.")
    points: list[Dimension] = Field(
        default_factory=lambda: [-20, -10, 0, 10],
        min_length=1,
        description="Parameter values.",
    )
    sequence: str = Field(default="Power", min_length=1, description="Sequence name.")
    simulation_type: str = Field(default="", description="Simulation type.")
    start: bool = Field(default=False, description="Start the sweep.")


class DsSimulateInput(ProjectInput):
    task: str | None = Field(
        default=None, description="Task to run (omit to update all results)."
    )


class DsExportTouchstoneInput(ProjectInput):
    result_path: str = Field(min_length=1, description="Schematic result tree path.")
    output: str = Field(
        min_length=1, description="Output file name without extension."
    )
    impedance: float = Field(default=50.0, gt=0, description="Reference impedance in ohms.")


def _execute_schematic(
    ctx: ToolContext, project_path: str, code: str
) -> dict[str, Any]:
    return execute_now(ctx, project_path, code, validate=True, target="ds")


@tool(
    path=("ds", "create", "resistor"),
    description="Add a resistor block.",
)
def ds_create_resistor(args: DsCreateResistorInput, ctx: ToolContext) -> dict[str, Any]:
    code = CSTSchematicVBA.resistor(
        name=args.name, resistance=args.resistance, unit=args.unit, x=args.x, y=args.y
    )
    result = _execute_schematic(ctx, args.project_path, code)
    return {"project_path": args.project_path, "name": args.name, **result}


@tool(
    path=("ds", "create", "capacitor"),
    description="Add a capacitor block.",
)
def ds_create_capacitor(args: DsCreateCapacitorInput, ctx: ToolContext) -> dict[str, Any]:
    code = CSTSchematicVBA.capacitor(
        name=args.name, capacitance=args.capacitance, unit=args.unit, x=args.x, y=args.y
    )
    result = _execute_schematic(ctx, args.project_path, code)
    return {"project_path": args.project_path, "name": args.name, **result}


@tool(
    path=("ds", "create", "inductor"),
    description="Add an inductor block.",
)
def ds_create_inductor(args: DsCreateInductorInput, ctx: ToolContext) -> dict[str, Any]:
    code = CSTSchematicVBA.inductor(
        name=args.name, inductance=args.inductance, unit=args.unit, x=args.x, y=args.y
    )
    result = _execute_schematic(ctx, args.project_path, code)
    return {"project_path": args.project_path, "name": args.name, **result}


@tool(
    path=("ds", "create", "diode"),
    description="Add a diode block, or import a SPICE model with --spice-netlist.",
)
def ds_create_diode(args: DsCreateDiodeInput, ctx: ToolContext) -> dict[str, Any]:
    netlist = (args.spice_netlist or "").strip()
    if netlist:
        code = CSTSchematicVBA.import_spice_model(
            spice_netlist=netlist,
            subcircuit_name=args.subcircuit_name,
            dialect=args.dialect,
        )
        result = _execute_schematic(ctx, args.project_path, code)
        return {
            "project_path": args.project_path,
            "spice_model_imported": True,
            "subcircuit_name": args.subcircuit_name,
            **result,
        }
    code = CSTSchematicVBA.diode(
        name=args.name,
        x=args.x,
        y=args.y,
        model_type_index=args.model_type_index,
    )
    result = _execute_schematic(ctx, args.project_path, code)
    return {
        "project_path": args.project_path,
        "name": args.name,
        "spice_model_imported": False,
        **result,
    }


@tool(
    path=("ds", "create", "ground"),
    description="Add a ground block.",
)
def ds_create_ground(args: DsCreateGroundInput, ctx: ToolContext) -> dict[str, Any]:
    code = CSTSchematicVBA.ground(name=args.name, x=args.x, y=args.y)
    result = _execute_schematic(ctx, args.project_path, code)
    return {"project_path": args.project_path, "name": args.name, **result}


@tool(
    path=("ds", "create", "port"),
    description="Add an external port block.",
)
def ds_create_port(args: DsCreatePortInput, ctx: ToolContext) -> dict[str, Any]:
    code = CSTSchematicVBA.external_port(
        name=args.name,
        x=args.x,
        y=args.y,
        label=args.label,
        rotation=args.rotation,
        number_of_ports=args.number_of_ports,
        differential=args.differential,
        common_reference=args.common_reference,
    )
    result = _execute_schematic(ctx, args.project_path, code)
    return {"project_path": args.project_path, "name": args.name, **result}


@tool(
    path=("ds", "connect"),
    description="Connect component ports into one net.",
)
def ds_connect(args: DsConnectInput, ctx: ToolContext) -> dict[str, Any]:
    endpoints = [
        SchematicEndpoint(
            component_type=item.component_type,
            name=item.name,
            port_index=item.port_index,
        )
        for item in args.endpoints
    ]
    code = CSTSchematicVBA.connect(
        endpoints, net_name=args.net, create_new_subnet=args.new_subnet
    )
    result = _execute_schematic(ctx, args.project_path, code)
    return {
        "project_path": args.project_path,
        "endpoints": len(endpoints),
        "net": args.net or None,
        **result,
    }


@tool(
    path=("ds", "insert-block"),
    description="Insert a Touchstone or model block.",
)
def ds_insert_block(args: DsInsertBlockInput, ctx: ToolContext) -> dict[str, Any]:
    source = Path(args.input).expanduser()
    if args.relative_path:
        file_path = args.input
    else:
        if not source.exists():
            raise FileNotFoundError(f"{source} does not exist")
        if not source.is_file():
            raise ValueError(f"{source} is not a file")
        file_path = str(source)
    code = CSTSchematicVBA.block(
        name=args.name,
        block_type=args.type,
        x=args.x,
        y=args.y,
        file_path=file_path,
        relative_path=args.relative_path,
        cache_files=args.cache_files,
        simulation_task=args.simulation_task,
    )
    result = _execute_schematic(ctx, args.project_path, code)
    return {
        "project_path": args.project_path,
        "name": args.name,
        "type": args.type,
        "input": file_path,
        **result,
    }


@tool(
    path=("ds", "sweep", "freq"),
    description="Configure an S-parameter frequency sweep task.",
)
def ds_sweep_freq(args: DsSweepFreqInput, ctx: ToolContext) -> dict[str, Any]:
    code = CSTSchematicVBA.frequency_sweep(
        task_name=args.task,
        fmin=args.f_min,
        fmax=args.f_max,
        samples=args.samples,
        unit=args.unit,
        circuit_simulator=args.circuit_simulator,
        broadband_sweep=args.broadband_sweep,
        update_existing=args.update_existing,
    )
    result = _execute_schematic(ctx, args.project_path, code)
    return {
        "project_path": args.project_path,
        "task": args.task,
        "f_min": args.f_min,
        "f_max": args.f_max,
        "samples": args.samples,
        "unit": args.unit,
        **result,
    }


@tool(
    path=("ds", "sweep", "param"),
    description="Configure a parameter sweep task.",
)
def ds_sweep_param(args: DsSweepParamInput, ctx: ToolContext) -> dict[str, Any]:
    code = CSTSchematicVBA.parameter_sweep(
        sweep_task_name=args.task,
        sequence_name=args.sequence,
        parameter_name=args.parameter,
        points=list(args.points),
        simulation_type=args.simulation_type,
        start=args.start,
    )
    result = _execute_schematic(ctx, args.project_path, code)
    return {
        "project_path": args.project_path,
        "task": args.task,
        "parameter": args.parameter,
        "points": len(args.points),
        "sequence": args.sequence,
        "started": args.start,
        **result,
    }


def _schematic_interface(project: Any) -> Any:
    schematic = getattr(project, "schematic", None)
    if schematic is None:
        raise RuntimeError(
            "the attached CST project does not expose a Design Studio schematic interface"
        )
    return schematic


@tool(
    path=("ds", "simulate"),
    description="Simulate a circuit task, or update all schematic results.",
)
def ds_simulate(args: DsSimulateInput, ctx: ToolContext) -> dict[str, Any]:
    project = ctx.require_project()
    schematic = _schematic_interface(project)
    task = (args.task or "").strip() or None
    try:
        if task:
            simulation_task = schematic.SimulationTask
            simulation_task.Reset()
            simulation_task.Name(task)
            simulation_task.Update()
        else:
            schematic.UpdateResults()
    except Exception as exc:  # noqa: BLE001 - surface CST failure
        raise RuntimeError(f"Design Studio simulation failed: {exc}") from exc
    return {
        "project_path": args.project_path,
        "task": task,
        "ran": task is not None,
        "updated_all": task is None,
    }


@tool(
    path=("ds", "export-touchstone"),
    description="Export a schematic result tree item to Touchstone.",
)
def ds_export_touchstone(
    args: DsExportTouchstoneInput, ctx: ToolContext
) -> dict[str, Any]:
    project = ctx.require_project()
    schematic = _schematic_interface(project)
    try:
        exported = schematic.TouchstoneExport(
            args.result_path, args.output, str(args.impedance)
        )
    except Exception as exc:  # noqa: BLE001 - surface CST failure
        raise RuntimeError(f"Touchstone export failed: {exc}") from exc
    if not exported:
        raise RuntimeError(f"CST refused the Touchstone export of {args.result_path}")
    return {
        "project_path": args.project_path,
        "result_path": args.result_path,
        "output": args.output,
        "impedance": args.impedance,
        "exported": True,
    }


__all__ = [
    "BlockType",
    "DsConnectInput",
    "DsCreateCapacitorInput",
    "DsCreateDiodeInput",
    "DsCreateGroundInput",
    "DsCreateInductorInput",
    "DsCreatePortInput",
    "DsCreateResistorInput",
    "DsExportTouchstoneInput",
    "DsInsertBlockInput",
    "DsSimulateInput",
    "DsSweepFreqInput",
    "DsSweepParamInput",
    "SchematicEndpointInput",
    "ds_connect",
    "ds_create_capacitor",
    "ds_create_diode",
    "ds_create_ground",
    "ds_create_inductor",
    "ds_create_port",
    "ds_create_resistor",
    "ds_export_touchstone",
    "ds_insert_block",
    "ds_simulate",
    "ds_sweep_freq",
    "ds_sweep_param",
]
