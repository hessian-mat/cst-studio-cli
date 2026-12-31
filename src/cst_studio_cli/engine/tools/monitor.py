from __future__ import annotations

from typing import Any, Literal

from pydantic import Field, model_validator

from ..vba import VBABuilder, vba_dimension, vba_escape
from .helper import add_history, query_line
from .registry import Dimension, ProjectInput, ToolContext, tool


class FarfieldMonitorInput(ProjectInput):
    f_min: Dimension = Field(description="Minimum frequency.")
    f_max: Dimension = Field(description="Maximum frequency.")
    step: Dimension = Field(default=1, description="Frequency step.")
    subvolume_x_min: Dimension = Field(default=-105, description="Subvolume X minimum.")
    subvolume_x_max: Dimension = Field(default=105, description="Subvolume X maximum.")
    subvolume_y_min: Dimension = Field(default=-105, description="Subvolume Y minimum.")
    subvolume_y_max: Dimension = Field(default=105, description="Subvolume Y maximum.")
    subvolume_z_min: Dimension = Field(default=0, description="Subvolume Z minimum.")
    subvolume_z_max: Dimension = Field(default=445, description="Subvolume Z maximum.")
    compute_nearfield: bool = Field(default=True, description="Compute nearfield.")


class FieldMonitorInput(ProjectInput):
    quantity: Literal["E", "H"] = Field(description="Field quantity to monitor.")
    f_min: Dimension = Field(description="Minimum frequency.")
    f_max: Dimension = Field(description="Maximum frequency.")
    step: Dimension = Field(default=1.0, description="Frequency step (when num_samples is not given).")
    num_samples: int | None = Field(
        default=None, ge=1, description="Fixed number of frequency samples."
    )

    @model_validator(mode="after")
    def _check_range(self) -> "FieldMonitorInput":
        try:
            start = float(self.f_min)
            end = float(self.f_max)
        except (TypeError, ValueError):
            return self
        if start > end:
            raise ValueError(
                f"f_min ({self.f_min}) must be <= f_max ({self.f_max})"
            )
        return self


class ProbeSetInput(ProjectInput):
    quantity: Literal["E", "H"] = Field(description="Field quantity to probe.")
    x: Dimension = Field(description="Probe X position.")
    y: Dimension = Field(description="Probe Y position.")
    z: Dimension = Field(description="Probe Z position.")


class ProbeDeleteInput(ProjectInput):
    probe_id: str = Field(min_length=1, description="Probe ID to delete.")


class MonitorDeleteInput(ProjectInput):
    name: str = Field(min_length=1, description="Monitor name to delete.")


class MonitorListInput(ProjectInput):
    pass


def _quoted_values(values: tuple[Any, ...]) -> str:
    return ", ".join(vba_dimension(value) for value in values)


def _is_single_frequency(f_min: Any, f_max: Any) -> bool:
    try:
        return float(f_min) == float(f_max)
    except (TypeError, ValueError):
        return f_min == f_max


def _frequency_label(value: Any) -> str:
    try:
        return f"{float(value):g}"
    except (TypeError, ValueError):
        return str(value)


@tool(
    path=("monitor", "create", "farfield"),
    description="Set a farfield monitor over a frequency range.",
)
def create_farfield(args: FarfieldMonitorInput, ctx: ToolContext) -> dict[str, Any]:
    builder = (
        VBABuilder("Monitor")
        .call("Reset")
        .set("Domain", "Frequency")
        .set("FieldType", "Farfield")
        .set("ExportFarfieldSource", "False")
        .set("UseSubvolume", "False")
        .set("Coordinates", "Structure")
        .set_raw(
            "SetSubvolume",
            _quoted_values(
                (
                    args.subvolume_x_min,
                    args.subvolume_x_max,
                    args.subvolume_y_min,
                    args.subvolume_y_max,
                    args.subvolume_z_min,
                    args.subvolume_z_max,
                )
            ),
        )
        .set_raw("SetSubvolumeOffset", '"10", "10", "10", "10", "10", "10"')
        .set("SetSubvolumeInflateWithOffset", "False")
        .set("SetSubvolumeOffsetType", "FractionOfWavelength")
        .set_bool("EnableNearfieldCalculation", args.compute_nearfield)
    )
    if _is_single_frequency(args.f_min, args.f_max):
        builder.set("Name", f"farfield (f={_frequency_label(args.f_min)})")
        builder.set_raw("MonitorValue", vba_dimension(args.f_min))
        builder.call("Create")
    else:
        builder.set_raw(
            "CreateUsingLinearStep",
            _quoted_values((args.f_min, args.f_max, args.step)),
        )
    return add_history(ctx, args.project_path, "Set Farfield Monitor", builder.build())


@tool(
    path=("monitor", "create", "field"),
    description="Create an E-field or H-field monitor over a frequency range.",
)
def create_field(args: FieldMonitorInput, ctx: ToolContext) -> dict[str, Any]:
    single_frequency = _is_single_frequency(args.f_min, args.f_max)
    builder = (
        VBABuilder("Monitor")
        .call("Reset")
        .set("Domain", "Frequency")
        .set("FieldType", f"{args.quantity}field")
        .set("Dimension", "Volume")
    )
    if single_frequency:
        builder.set("Name", f"{args.quantity.lower()}-field (f={_frequency_label(args.f_min)})")
        builder.set_raw("MonitorValue", vba_dimension(args.f_min))
        builder.call("Create")
    elif args.num_samples is not None:
        builder.set_raw(
            "CreateUsingLinearSamples",
            _quoted_values((args.f_min, args.f_max, args.num_samples)),
        )
    else:
        builder.set_raw(
            "CreateUsingLinearStep",
            _quoted_values((args.f_min, args.f_max, args.step)),
        )
    return add_history(
        ctx, args.project_path, f"Set {args.quantity}field Monitor", builder.build()
    )


@tool(
    path=("monitor", "probe", "set"),
    description="Set a field probe at a specified position.",
)
def probe_set(args: ProbeSetInput, ctx: ToolContext) -> dict[str, Any]:
    code = "\n".join(
        [
            "Probe.Reset",
            "Probe.AutoLabel 1",
            f'Probe.Field "{args.quantity}field"',
            'Probe.Orientation "All"',
            f"Probe.Xpos {vba_dimension(args.x, 'x')}",
            f"Probe.Ypos {vba_dimension(args.y, 'y')}",
            f"Probe.Zpos {vba_dimension(args.z, 'z')}",
            "Probe.Create",
        ]
    )
    return add_history(
        ctx, args.project_path, f"Set{args.quantity}Probe", code
    )


@tool(
    path=("monitor", "probe", "delete"),
    description="Delete a field probe by its ID.",
)
def probe_delete(args: ProbeDeleteInput, ctx: ToolContext) -> dict[str, Any]:
    code = f'Probe.DeleteById "{vba_escape(args.probe_id, "probe_id")}"'
    return add_history(
        ctx, args.project_path, f"DeleteProbe{args.probe_id}", code
    )


@tool(
    path=("monitor", "delete"),
    description="Delete a monitor by name.",
)
def monitor_delete(args: MonitorDeleteInput, ctx: ToolContext) -> dict[str, Any]:
    code = f'Monitor.Delete "{vba_escape(args.name, "name")}"'
    return add_history(
        ctx, args.project_path, f"delete monitor: {args.name}", code
    )


@tool(
    path=("monitor", "list"),
    description="List configured monitors with their name, type, domain, and frequencies.",
)
def monitor_list(args: MonitorListInput, ctx: ToolContext) -> dict[str, Any]:
    lines = [
        "Dim cstQMonitorIndex As Long",
        "For cstQMonitorIndex = 0 To Monitor.GetNumberOfMonitors - 1",
        (
            '  Debug.Print "MONITOR" & vbTab & '
            "Monitor.GetMonitorNameFromIndex(cstQMonitorIndex) & vbTab & "
            "Monitor.GetMonitorTypeFromIndex(cstQMonitorIndex) & vbTab & "
            "Monitor.GetMonitorDomainFromIndex(cstQMonitorIndex) & vbTab & "
            "CStr(Monitor.GetMonitorFrequencyFromIndex(cstQMonitorIndex))"
        ),
        "Next cstQMonitorIndex",
    ]
    rows = query_line(ctx, lines)
    monitors: list[dict[str, Any]] = []
    for row in rows:
        parts = row.split("\t")
        if len(parts) >= 5 and parts[0] == "MONITOR":
            raw_frequency = parts[4].strip()
            try:
                frequency: Any = float(raw_frequency)
            except ValueError:
                frequency = raw_frequency
            monitors.append(
                {
                    "name": parts[1],
                    "type": parts[2],
                    "domain": parts[3],
                    "frequency": frequency,
                }
            )
    return {
        "project_path": args.project_path,
        "count": len(monitors),
        "monitors": monitors,
    }


__all__ = [
    "FarfieldMonitorInput",
    "FieldMonitorInput",
    "MonitorDeleteInput",
    "MonitorListInput",
    "ProbeDeleteInput",
    "ProbeSetInput",
    "create_farfield",
    "create_field",
    "monitor_delete",
    "monitor_list",
    "probe_delete",
    "probe_set",
]
