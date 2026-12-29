from __future__ import annotations

import math
from pathlib import Path
from typing import Any, Literal

from pydantic import Field

from ..vba import VBABuilder, vba_dimension
from .helper import add_history, add_history_batch, query_line, to_scaler
from .pick import CLEAR_PICKS_STEP, parse_point_spec, pick_edges_code
from .registry import Dimension, Name, PointSpec, ProjectInput, ToolContext, tool

Orientation = Literal["xmin", "xmax", "ymin", "ymax", "zmin", "zmax"]
DiscreteType = Literal["s_parameter", "voltage", "current"]
FacePortFaceType = Literal["linear", "curved"]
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
    label: str = Field(default="", description="Optional port label.")
    port_type: DiscreteType = Field(default="s_parameter", description="Discrete port type.")
    impedance: float = Field(default=50.0, gt=0, description="Reference impedance in ohms.")
    voltage_amplitude: float = Field(
        default=1.0, description="Voltage amplitude (voltage type)."
    )
    current_amplitude: float = Field(
        default=1.0, description="Current amplitude (current type)."
    )
    monitor: bool = Field(
        default=True, description="Monitor voltage and current of the port."
    )
    radius: float = Field(default=0.01, gt=0, description="Discrete port radius.")
    invert_direction: bool = Field(
        default=False, description="Reverse the orientation of the port."
    )
    local_coordinates: bool = Field(default=False, description="Use local coordinates.")
    x1: Dimension = Field(description="Start point X.")
    y1: Dimension = Field(description="Start point Y.")
    z1: Dimension = Field(description="Start point Z.")
    x2: Dimension = Field(description="End point X.")
    y2: Dimension = Field(description="End point Y.")
    z2: Dimension = Field(description="End point Z.")


class DiscreteFacePortInput(ProjectInput):
    port_number: int = Field(ge=1, le=999, description="Port number.")
    port_type: DiscreteType = Field(
        default="s_parameter", description="Discrete face port type."
    )
    impedance: float = Field(default=50.0, gt=0, description="Reference impedance in ohms.")
    voltage_amplitude: float = Field(
        default=1.0, description="Voltage amplitude (voltage type)."
    )
    current_amplitude: float = Field(
        default=1.0, description="Current amplitude (current type)."
    )
    monitor: bool = Field(
        default=True, description="Monitor voltage and current of the port."
    )
    center_edge: bool = Field(
        default=True, description="Excite at the center edge of the port."
    )
    local_coordinates: bool = Field(default=False, description="Use local coordinates.")
    invert_direction: bool = Field(
        default=False, description="Reverse the orientation of the port."
    )
    use_projection: bool = Field(
        default=False, description="Project one picked edge onto the other."
    )
    reverse_projection: bool = Field(
        default=False, description="Project the second picked edge onto the first."
    )
    face_type: FacePortFaceType = Field(
        default="linear", description="Port face geometry: linear or curved."
    )
    allow_full_size: bool = Field(
        default=True,
        description=(
            "Let the active port area extend over the complete port face "
            "(tetrahedral frequency-domain solver)."
        ),
    )
    label: str = Field(default="", description="Optional port label.")
    edge1: PointSpec = Field(
        description="First port edge as 'component:solid@x,y,z' (a point on the edge)."
    )
    edge2: PointSpec = Field(
        description="Second port edge as 'component:solid@x,y,z' (a point on the edge)."
    )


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
    reference_frequency: float = Field(
        default=1.0,
        gt=0,
        description="Reference frequency for circular polarization, in project frequency units.",
    )


class FloquetPortInput(ProjectInput):
    orientation: Literal["zmin", "zmax"] = Field(description="Floquet port side.")
    num_modes: int = Field(default=2, ge=1, description="Number of Floquet modes considered.")


class PortListInput(ProjectInput):
    details: bool = Field(
        default=False,
        description=(
            "Include label, center, face-port type/size and discrete-face-port "
            "properties for each port number."
        ),
    )


class PortDeleteInput(ProjectInput):
    port_number: int = Field(ge=1, le=999, description="Port number to delete.")


def _port_block(
    *,
    port_number: int,
    orientation: Orientation,
    x_min: Any,
    x_max: Any,
    y_min: Any,
    y_max: Any,
    z_min: Any,
    z_max: Any,
    num_modes: int,
    coordinates: Literal["free", "full", "picks"] = "free",
) -> str:
    return (
        VBABuilder("Port")
        .call("Reset")
        .set_value("PortNumber", port_number)
        .set("Label", "")
        .set("Coordinates", _COORDINATES_MAP[coordinates])
        .set("Orientation", orientation)
        .set_double("Xrange", x_min, x_max)
        .set_double("Yrange", y_min, y_max)
        .set_double("Zrange", z_min, z_max)
        .set_value("NumberOfModes", num_modes)
        .call("Create")
        .build()
    )


@tool(
    path=("port", "create", "waveguide"),
    description="Define a waveguide port on a boundary face.",
)
def create_waveguide(args: WaveguidePortInput, ctx: ToolContext) -> dict[str, Any]:
    code = _port_block(
        port_number=args.port_number,
        orientation=args.orientation,
        x_min=args.x_min,
        x_max=args.x_max,
        y_min=args.y_min,
        y_max=args.y_max,
        z_min=args.z_min,
        z_max=args.z_max,
        num_modes=args.num_modes,
        coordinates=args.coordinates,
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
        .set("Label", args.label)
        .set("Type", cst_type)
        .set_value("Impedance", args.impedance)
        .set_value("Voltage", args.voltage_amplitude)
        .set_value("Current", args.current_amplitude)
        .set_point("SetP1", args.x1, args.y1, args.z1)
        .set_point("SetP2", args.x2, args.y2, args.z2)
        .set_bool("InvertDirection", args.invert_direction)
        .set_bool("LocalCoordinates", args.local_coordinates)
        .set_bool("Monitor", args.monitor)
        .set_value("Radius", args.radius)
        .call("Create")
        .build()
    )
    return add_history(
        ctx, args.project_path, f"Define Discrete Port:{args.port_number}", code
    )


@tool(
    path=("port", "create", "discrete-face"),
    description=(
        "Add a discrete face port between two picked edges of solids."
    ),
)
def create_discrete_face(args: DiscreteFacePortInput, ctx: ToolContext) -> dict[str, Any]:
    component1, solid1, (x1, y1, z1) = parse_point_spec(args.edge1)
    component2, solid2, (x2, y2, z2) = parse_point_spec(args.edge2)
    pick_code = pick_edges_code(
        [
            (component1, solid1, x1, y1, z1),
            (component2, solid2, x2, y2, z2),
        ]
    )
    port_code = (
        VBABuilder("DiscreteFacePort")
        .call("Reset")
        .set_value("PortNumber", args.port_number)
        .set("Label", args.label)
        .set("Type", _DISCRETE_TYPE_MAP[args.port_type])
        .set_value("Impedance", args.impedance)
        .set_value("VoltageAmplitude", args.voltage_amplitude)
        .set_value("CurrentAmplitude", args.current_amplitude)
        .set_bool("Monitor", args.monitor)
        .set_bool("CenterEdge", args.center_edge)
        .set_raw(
            "SetP1",
            f'"True", {vba_dimension(x1, "edge1")}, '
            f'{vba_dimension(y1, "edge1")}, {vba_dimension(z1, "edge1")}',
        )
        .set_raw(
            "SetP2",
            f'"True", {vba_dimension(x2, "edge2")}, '
            f'{vba_dimension(y2, "edge2")}, {vba_dimension(z2, "edge2")}',
        )
        .set_bool("LocalCoordinates", args.local_coordinates)
        .set_bool("InvertDirection", args.invert_direction)
        .set_bool("UseProjection", args.use_projection)
        .set_bool("ReverseProjection", args.reverse_projection)
        .set("FaceType", "Curved" if args.face_type == "curved" else "Linear")
        .set_bool("AllowFullSize", args.allow_full_size)
        .call("Create")
        .build()
    )
    steps = [
        ("Pick:discrete face port edges", pick_code),
        (f"Define Discrete Face Port:{args.port_number}", port_code),
        CLEAR_PICKS_STEP,
    ]
    return add_history_batch(ctx, args.project_path, steps)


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


def _plane_wave_vectors(
    theta_deg: float, phi_deg: float, e_theta: float, e_phi: float
) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
    theta = math.radians(theta_deg)
    phi = math.radians(phi_deg)
    normal = (
        math.sin(theta) * math.cos(phi),
        math.sin(theta) * math.sin(phi),
        math.cos(theta),
    )
    theta_hat = (
        math.cos(theta) * math.cos(phi),
        math.cos(theta) * math.sin(phi),
        -math.sin(theta),
    )
    phi_hat = (-math.sin(phi), math.cos(phi), 0.0)
    evec = tuple(e_theta * t + e_phi * p for t, p in zip(theta_hat, phi_hat))
    norm = math.sqrt(sum(component * component for component in evec))
    if norm < 1e-12:
        evec = theta_hat
    else:
        evec = tuple(component / norm for component in evec)
    return normal, evec  # type: ignore[return-value]


def _vba_vector(values: tuple[float, float, float]) -> str:
    return ", ".join(f"{component:.6g}" for component in values)


@tool(
    path=("port", "create", "plane-wave"),
    description="Add a plane-wave excitation with direction and polarization.",
)
def create_plane_wave(args: PlaneWaveInput, ctx: ToolContext) -> dict[str, Any]:
    normal, evec = _plane_wave_vectors(
        args.theta_deg, args.phi_deg, args.e_theta, args.e_phi
    )
    builder = (
        VBABuilder("PlaneWave")
        .call("Reset")
        .set_raw("Normal", _vba_vector(normal))
        .set_raw("EVector", _vba_vector(evec))
        .set("Polarization", "Circular" if args.polarization == "circular" else "Linear")
    )
    if args.polarization == "circular":
        builder.set("CircularDirection", "Left")
        builder.set_value("ReferenceFrequency", args.reference_frequency)
    builder.call("Store")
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


def _port_details_query_lines() -> list[str]:
    return [
        "Dim cstQPortCount As Long",
        "Dim cstQPortIndex As Long",
        "Dim cstQPortNumber As Long",
        "Dim cstQLabel As String",
        "Dim cstQCenterX As Double",
        "Dim cstQCenterY As Double",
        "Dim cstQCenterZ As Double",
        "Dim cstQFaceType As Long",
        "Dim cstQSize1 As Double",
        "Dim cstQSize2 As Double",
        "Dim cstQPropType As String",
        "Dim cstQImpedance As Double",
        "Dim cstQCurrent As Double",
        "Dim cstQVoltage As Double",
        "Dim cstQVPortImp As Double",
        "Dim cstQMonitor As Boolean",
        "Dim cstQOk As Boolean",
        "On Error Resume Next",
        "cstQPortCount = Port.StartPortNumberIteration()",
        "For cstQPortIndex = 1 To cstQPortCount",
        "  cstQPortNumber = Port.GetNextPortNumber()",
        '  cstQLabel = ""',
        "  Err.Clear",
        "  cstQLabel = Port.GetLabel(cstQPortNumber)",
        "  cstQCenterX = 0 : cstQCenterY = 0 : cstQCenterZ = 0",
        "  Err.Clear",
        "  cstQOk = Port.GetPortCenterCoordinates(cstQPortNumber, cstQCenterX, cstQCenterY, cstQCenterZ)",
        "  cstQFaceType = 0 : cstQSize1 = 0 : cstQSize2 = 0",
        "  Err.Clear",
        "  cstQOk = Port.GetFacePortTypeAndSize(cstQPortNumber, cstQFaceType, cstQSize1, cstQSize2)",
        '  cstQPropType = "" : cstQImpedance = 0 : cstQCurrent = 0 : cstQVoltage = 0 : cstQVPortImp = 0 : cstQMonitor = False',
        "  Err.Clear",
        "  cstQOk = DiscreteFacePort.GetProperties(CStr(cstQPortNumber), cstQPropType, cstQImpedance, cstQCurrent, cstQVoltage, cstQVPortImp, cstQMonitor)",
        '  Debug.Print "port" & vbTab & CStr(cstQPortNumber) & vbTab & cstQLabel & vbTab & CStr(cstQCenterX) & vbTab & CStr(cstQCenterY) & vbTab & CStr(cstQCenterZ) & vbTab & CStr(cstQFaceType) & vbTab & CStr(cstQSize1) & vbTab & CStr(cstQSize2) & vbTab & cstQPropType & vbTab & CStr(cstQImpedance) & vbTab & CStr(cstQMonitor)',
        "Next cstQPortIndex",
    ]


def _parse_port_details(rows: list[str]) -> list[dict[str, Any]]:
    details: list[dict[str, Any]] = []
    for row in rows:
        parts = [part.strip() for part in row.rstrip("\r\n").split("\t")]
        if len(parts) < 12 or parts[0] != "port":
            continue
        port_number = to_scaler(parts[1])
        face_type = to_scaler(parts[6])
        has_face = isinstance(face_type, int) and face_type > 0
        prop_type = parts[9]
        # VBA CStr(Boolean) prints "True"/"False" or "-1"/"0" depending on host.
        monitor_raw = parts[11].lower()
        monitor = monitor_raw in ("true", "-1", "1") if prop_type else None
        details.append(
            {
                "port": port_number,
                "label": parts[2],
                "center": [
                    to_scaler(parts[3]),
                    to_scaler(parts[4]),
                    to_scaler(parts[5]),
                ],
                "face_port_type": face_type if has_face else None,
                "size1": to_scaler(parts[7]) if has_face else None,
                "size2": to_scaler(parts[8]) if has_face else None,
                "type": prop_type or None,
                "impedance": to_scaler(parts[10]) if prop_type else None,
                "monitor": monitor,
            }
        )
    return details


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
    payload: dict[str, Any] = {
        "project_path": args.project_path,
        "count": len(ports) + len(floquet_ports),
        "ports": ports,
        "floquet_ports": floquet_ports,
    }
    if args.details:
        detail_rows = query_line(ctx, _port_details_query_lines())
        payload["details"] = _parse_port_details(detail_rows)
    return payload


@tool(
    path=("port", "delete"),
    description="Delete a port by its number.",
)
def port_delete(args: PortDeleteInput, ctx: ToolContext) -> dict[str, Any]:
    code = VBABuilder("Port").set_raw("Delete", str(args.port_number)).build()
    return add_history(
        ctx, args.project_path, f"delete port: {args.port_number}", code
    )


__all__ = [
    "DiscreteFacePortInput",
    "DiscretePortInput",
    "FloquetPortInput",
    "LumpedElementInput",
    "PlaneWaveInput",
    "PortDeleteInput",
    "PortListInput",
    "WaveguidePortInput",
    "create_discrete",
    "create_discrete_face",
    "create_floquet",
    "create_lumped",
    "create_plane_wave",
    "create_waveguide",
    "port_delete",
    "port_list",
]
