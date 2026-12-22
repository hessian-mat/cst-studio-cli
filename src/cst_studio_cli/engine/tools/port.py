from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

from pydantic import Field

from ..vba import VBABuilder
from .helper import add_history, query_line, to_scaler
from .registry import Dimension, Name, ProjectInput, ToolContext, tool

Orientation = Literal["xmin", "xmax", "ymin", "ymax", "zmin", "zmax"]
DiscreteType = Literal["s_parameter", "voltage", "current"]
LumpedType = Literal["r", "l", "c", "rlc_serial", "rlc_parallel"]

_COORDINATES_MAP = {"free": "Free", "full": "Full", "picks": "Picks"}
_DISCRETE_TYPE_MAP = {
    "s_parameter": "Sparameter",
    "voltage": "Voltage",
    "current": "Current",
}


class WaveguidePortInput(ProjectInput):
    port_number: int = Field(ge=1, le=999, description="Port number.")
    orientation: Orientation = Field(description="Port orientation face.")
    x_min: Dimension = Field(description="X range minimum.")
    x_max: Dimension = Field(description="X range maximum.")
    y_min: Dimension = Field(description="Y range minimum.")
    y_max: Dimension = Field(description="Y range maximum.")
    z_min: Dimension = Field(description="Z range minimum.")
    z_max: Dimension = Field(description="Z range maximum.")
    num_modes: int = Field(default=1, ge=1, description="Number of modes.")
    coordinates: Literal["free", "full", "picks"] = Field(
        default="free", description="Port coordinates mode."
    )


class DiscretePortInput(ProjectInput):
    port_number: int = Field(ge=1, le=999, description="Port number.")
    port_type: DiscreteType = Field(default="s_parameter", description="Discrete port type.")
    impedance: float = Field(default=50.0, gt=0, description="Reference impedance in ohms.")
    x1: Dimension = Field(description="Start point X.")
    y1: Dimension = Field(description="Start point Y.")
    z1: Dimension = Field(description="Start point Z.")
    x2: Dimension = Field(description="End point X.")
    y2: Dimension = Field(description="End point Y.")
    z2: Dimension = Field(description="End point Z.")


class LumpedElementInput(ProjectInput):
    name: Name = Field(description="Lumped element name.")
    element_type: LumpedType = Field(description="Element type.")
    value: Dimension = Field(description="Element value (R, L, C or R part of an RLC element).")
    x1: Dimension = Field(description="Start point X.")
    y1: Dimension = Field(description="Start point Y.")
    z1: Dimension = Field(description="Start point Z.")
    x2: Dimension = Field(description="End point X.")
    y2: Dimension = Field(description="End point Y.")
    z2: Dimension = Field(description="End point Z.")


class PlaneWaveInput(ProjectInput):
    polarization: Literal["linear", "circular"] = Field(
        default="linear", description="Plane wave polarization."
    )
    theta_deg: float = Field(default=0, description="Incidence theta angle in degrees.")
    phi_deg: float = Field(default=0, description="Incidence phi angle in degrees.")
    e_theta: float = Field(default=1.0, description="Theta field amplitude.")
    e_phi: float = Field(default=0.0, description="Phi field amplitude.")


class FloquetPortInput(ProjectInput):
    orientation: Literal["zmin", "zmax"] = Field(description="Floquet port side.")
    num_modes: int = Field(default=2, ge=1, description="Number of Floquet modes considered.")


class MultipinPortInput(ProjectInput):
    port_number: int = Field(ge=1, le=999, description="Port number.")
    orientation: Orientation = Field(description="Port orientation face.")
    x_min: Dimension = Field(description="X range minimum.")
    x_max: Dimension = Field(description="X range maximum.")
    y_min: Dimension = Field(description="Y range minimum.")
    y_max: Dimension = Field(description="Y range maximum.")
    z_min: Dimension = Field(description="Z range minimum.")
    z_max: Dimension = Field(description="Z range maximum.")
    num_modes: int = Field(default=1, ge=1, le=10, description="Number of modes.")


class PortListInput(ProjectInput):
    pass


class PortDeleteInput(ProjectInput):
    port_number: int = Field(ge=1, le=999, description="Port number to delete.")


@tool(
    path=("port", "create", "waveguide"),
    description="Define a waveguide port on a boundary face.",
)
def create_waveguide(args: WaveguidePortInput, ctx: ToolContext) -> dict[str, Any]:
    code = (
        VBABuilder("Port")
        .call("Reset")
        .set_value("PortNumber", args.port_number)
        .set("Label", "")
        .set("Coordinates", _COORDINATES_MAP[args.coordinates])
        .set("Orientation", args.orientation)
        .set_double("Xrange", args.x_min, args.x_max)
        .set_double("Yrange", args.y_min, args.y_max)
        .set_double("Zrange", args.z_min, args.z_max)
        .set_value("NumberOfModes", args.num_modes)
        .call("Create")
        .build()
    )
    return add_history(
        ctx, args.project_path, f"Define Port:{args.port_number}", code
    )


@tool(
    path=("port", "create", "discrete"),
    description="Add a discrete (lumped) port between two points.",
)
def create_discrete(args: DiscretePortInput, ctx: ToolContext) -> dict[str, Any]:
    cst_type = _DISCRETE_TYPE_MAP[args.port_type]
    code = (
        VBABuilder("DiscretePort")
        .call("Reset")
        .set_value("PortNumber", args.port_number)
        .set("Type", cst_type)
        .set_value("Impedance", args.impedance)
        .set_value("Voltage", 1.0)
        .set_value("Current", 1.0)
        .set_point("SetP1", args.x1, args.y1, args.z1)
        .set_point("SetP2", args.x2, args.y2, args.z2)
        .set("InvertDirection", "False")
        .set("LocalCoordinates", "False")
        .set_bool("Monitor", True)
        .set_value("Radius", 0.01)
        .call("Create")
        .build()
    )
    return add_history(
        ctx, args.project_path, f"Define Discrete Port:{args.port_number}", code
    )


@tool(
    path=("port", "create", "lumped"),
    description="Add a lumped R, L, C, or RLC element between two points.",
)
def create_lumped(args: LumpedElementInput, ctx: ToolContext) -> dict[str, Any]:
    cst_type = "rlcparallel" if args.element_type == "rlc_parallel" else "rlcserial"
    resistance: Any = 0
    inductance: Any = 0
    capacitance: Any = 0
    if args.element_type == "r":
        resistance = args.value
    elif args.element_type == "l":
        inductance = args.value
    elif args.element_type == "c":
        capacitance = args.value
    else:
        resistance = args.value
    code = (
        VBABuilder("LumpedElement")
        .call("Reset")
        .set("SetName", args.name)
        .set("SetType", cst_type)
        .set_value("SetR", resistance)
        .set_value("SetL", inductance)
        .set_value("SetC", capacitance)
        .set_point("SetP1", args.x1, args.y1, args.z1)
        .set_point("SetP2", args.x2, args.y2, args.z2)
        .call("Create")
        .build()
    )
    return add_history(
        ctx, args.project_path, f"Define Lumped Element:{args.name}", code
    )


@tool(
    path=("port", "create", "plane-wave"),
    description="Add a plane-wave excitation with direction and polarization.",
)
def create_plane_wave(args: PlaneWaveInput, ctx: ToolContext) -> dict[str, Any]:
    builder = (
        VBABuilder("PlaneWave")
        .call("Reset")
        .set("Normal", "z")
        .set("Polarization", args.polarization)
    )
    if args.polarization == "circular":
        builder.set("CircularPolarization", "Left")
    else:
        builder.set_value("EFieldVector", args.e_theta)
    builder.set_value("Theta", args.theta_deg).set_value("Phi", args.phi_deg).set_value(
        "PolarizationAngle", 0
    ).set_value("EFieldAmplitudeTheta", args.e_theta).set_value(
        "EFieldAmplitudePhi", args.e_phi
    ).call("Store")
    return add_history(ctx, args.project_path, "Add Plane Wave", builder.build())


@tool(
    path=("port", "create", "floquet"),
    description="Add a Floquet port for periodic structures.",
)
def create_floquet(args: FloquetPortInput, ctx: ToolContext) -> dict[str, Any]:
    port = "Zmin" if args.orientation == "zmin" else "Zmax"
    code = (
        VBABuilder("FloquetPort")
        .set("Port", port)
        .set_value("SetNumberOfModesConsidered", args.num_modes)
        .build()
    )
    return add_history(
        ctx, args.project_path, f"Add Floquet Port:{args.orientation}", code
    )


@tool(
    path=("port", "create", "multipin"),
    description="Add a waveguide port with multiple mode monitoring.",
)
def create_multipin(args: MultipinPortInput, ctx: ToolContext) -> dict[str, Any]:
    code = (
        VBABuilder("Port")
        .call("Reset")
        .set_value("PortNumber", args.port_number)
        .set("Label", "")
        .set("Orientation", args.orientation)
        .set_double("Xrange", args.x_min, args.x_max)
        .set_double("Yrange", args.y_min, args.y_max)
        .set_double("Zrange", args.z_min, args.z_max)
        .set_value("NumberOfModes", args.num_modes)
        .call("Create")
        .build()
    )
    return add_history(
        ctx, args.project_path, f"Define Port:{args.port_number}", code
    )


def _floquet_ports_from_tree(ctx: ToolContext, project_path: str) -> list[str]:
    if not Path(project_path).expanduser().is_file() and ctx.project is None:
        return []
    try:
        project = ctx.require_project(project_path)
        modeler = getattr(project, "modeler", None)
        getter = getattr(modeler, "get_tree_items", None)
        if not callable(getter):
            return []
        items = [str(item) for item in getter()]
    except Exception:  # noqa: BLE001 - best effort, regular ports still work
        return []
    names: set[str] = set()
    for item in items:
        parts = item.split("\\")
        if len(parts) >= 2 and parts[0] == "Ports":
            leaf = parts[1].strip()
            lowered = leaf.lower()
            if lowered in {"zmin", "zmax"} or lowered.startswith("floquet"):
                names.add(leaf)
    return sorted(names, key=lambda name: ({"zmin": 0, "zmax": 1}.get(name.lower(), 2), name.lower()))


@tool(
    path=("port", "list"),
    description="List regular and Floquet ports defined in the current project.",
)
def port_list(args: PortListInput, ctx: ToolContext) -> dict[str, Any]:
    lines = [
        "Dim cstQPortCount As Long",
        "Dim cstQPortIndex As Long",
        "Dim cstQPortNumber As Long",
        "cstQPortCount = Port.StartPortNumberIteration()",
        "For cstQPortIndex = 1 To cstQPortCount",
        "  cstQPortNumber = Port.GetNextPortNumber()",
        '  Debug.Print "port" & vbTab & CStr(cstQPortNumber)',
        "Next cstQPortIndex",
    ]
    rows = query_line(ctx, lines)
    ports: list[Any] = []
    for row in rows:
        key, sep, value = row.rstrip("\r").partition("\t")
        if sep and key == "port":
            ports.append(to_scaler(value))
    floquet_ports = _floquet_ports_from_tree(ctx, args.project_path)
    return {
        "project_path": args.project_path,
        "count": len(ports) + len(floquet_ports),
        "ports": ports,
        "floquet_ports": floquet_ports,
    }


@tool(
    path=("port", "delete"),
    description="Delete a port by its number.",
)
def port_delete(args: PortDeleteInput, ctx: ToolContext) -> dict[str, Any]:
    code = (
        VBABuilder("Port")
        .call("Reset")
        .set_value("PortNumber", args.port_number)
        .call("Delete")
        .build()
    )
    return add_history(
        ctx, args.project_path, f"delete port: {args.port_number}", code
    )


__all__ = [
    "DiscretePortInput",
    "FloquetPortInput",
    "LumpedElementInput",
    "MultipinPortInput",
    "PlaneWaveInput",
    "PortDeleteInput",
    "PortListInput",
    "WaveguidePortInput",
    "create_discrete",
    "create_floquet",
    "create_lumped",
    "create_multipin",
    "create_plane_wave",
    "create_waveguide",
    "port_delete",
    "port_list",
]
