from __future__ import annotations

from typing import Any, Literal

from pydantic import Field, model_validator

from ..vba import VBABuilder, vba_bool
from .helper import add_history
from .registry import Dimension, PositiveDimension, ProjectInput, ToolContext, tool

BoundaryType = Literal[
    "electric",
    "magnetic",
    "tangential",
    "normal",
    "open",
    "expanded_open",
    "periodic",
    "conducting_wall",
    "unit_cell",
]
SymmetryType = Literal["none", "electric", "magnetic"]


_CST_BOUNDARY_FACE = {
    "expanded_open": "expanded open",
    "conducting_wall": "conducting wall",
    "unit_cell": "unit cell",
}


def _cst_boundary_type(value: str) -> str:
    return _CST_BOUNDARY_FACE.get(value, value)


def boundary_conditions_block(
    x_min: str, x_max: str, y_min: str, y_max: str, z_min: str, z_max: str,
    x_symmetry: str, y_symmetry: str, z_symmetry: str,
) -> str:
    return (
        VBABuilder("Boundary")
        .set("Xmin", _cst_boundary_type(x_min))
        .set("Xmax", _cst_boundary_type(x_max))
        .set("Ymin", _cst_boundary_type(y_min))
        .set("Ymax", _cst_boundary_type(y_max))
        .set("Zmin", _cst_boundary_type(z_min))
        .set("Zmax", _cst_boundary_type(z_max))
        .set("Xsymmetry", x_symmetry)
        .set("Ysymmetry", y_symmetry)
        .set("Zsymmetry", z_symmetry)
        .build()
    )


class BoundaryConditionsInput(ProjectInput):
    x_min: BoundaryType = Field(default="expanded_open", description="Boundary type on the X min face.")
    x_max: BoundaryType = Field(default="expanded_open", description="Boundary type on the X max face.")
    y_min: BoundaryType = Field(default="expanded_open", description="Boundary type on the Y min face.")
    y_max: BoundaryType = Field(default="expanded_open", description="Boundary type on the Y max face.")
    z_min: BoundaryType = Field(default="expanded_open", description="Boundary type on the Z min face.")
    z_max: BoundaryType = Field(default="expanded_open", description="Boundary type on the Z max face.")
    x_symmetry: SymmetryType = Field(default="none", description="Symmetry on the X plane.")
    y_symmetry: SymmetryType = Field(default="none", description="Symmetry on the Y plane.")
    z_symmetry: SymmetryType = Field(default="none", description="Symmetry on the Z plane.")


class BackgroundInput(ProjectInput):
    background_type: Literal["normal", "pec"] = Field(
        default="normal", description="Background type: normal or pec."
    )
    epsilon: float = Field(default=1.0, ge=0, description="Relative permittivity (Normal only).")
    mu: float = Field(default=1.0, ge=0, description="Relative permeability (Normal only).")


class SpaceInput(ProjectInput):
    x_min_space: Dimension = Field(default=30, description="Background space at X min.")
    x_max_space: Dimension = Field(default=30, description="Background space at X max.")
    y_min_space: Dimension = Field(default=30, description="Background space at Y min.")
    y_max_space: Dimension = Field(default=30, description="Background space at Y max.")
    z_min_space: Dimension = Field(default=50, description="Background space at Z min.")
    z_max_space: Dimension = Field(default=100, description="Background space at Z max.")


class SymmetryInput(ProjectInput):
    x_plane: SymmetryType = Field(default="none", description="Symmetry on the X plane.")
    y_plane: SymmetryType = Field(default="none", description="Symmetry on the Y plane.")
    z_plane: SymmetryType = Field(default="none", description="Symmetry on the Z plane.")


class PeriodicInput(ProjectInput):
    phase_x_deg: float = Field(default=0, description="Phase shift along X in degrees.")
    phase_y_deg: float = Field(default=0, description="Phase shift along Y in degrees.")


class FloquetBoundaryInput(ProjectInput):
    num_modes: int = Field(default=2, ge=2, le=20, description="Number of Floquet modes considered.")
    scan_theta_deg: float = Field(default=0, ge=-90, le=90, description="Scan angle theta in degrees.")
    scan_phi_deg: float = Field(default=0, ge=-360, le=360, description="Scan angle phi in degrees.")


def _floquet_port_block(num_modes: int, theta_deg: float, phi_deg: float) -> str:
    return (
        VBABuilder("FloquetPort")
        .call("Reset")
        .set_value("SetDialogTheta", theta_deg)
        .set_value("SetDialogPhi", phi_deg)
        .set("Port", "Zmin")
        .set_value("SetNumberOfModesConsidered", num_modes)
        .set("Port", "Zmax")
        .set_value("SetNumberOfModesConsidered", num_modes)
        .build()
    )


def _numeric_value(value: Any) -> float | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    return None


UnitCellLattice = Literal["rectangular", "rhombic", "hexagonal"]


class UnitCellInput(ProjectInput):
    fit_to_bounding_box: bool = Field(
        default=True,
        description="Fit the unit cell to the model bounding box (rectangular cell).",
    )
    lattice: UnitCellLattice | None = Field(
        default=None,
        description="Lattice type: rectangular (90 deg), rhombic, or hexagonal (60 deg).",
    )
    ds1: PositiveDimension | None = Field(
        default=None,
        description="Lattice length S1 along X (required when fit_to_bounding_box is False).",
    )
    ds2: PositiveDimension | None = Field(
        default=None,
        description="Lattice length S2 along Y' (required when fit_to_bounding_box is False).",
    )
    angle_deg: Dimension | None = Field(
        default=None,
        description="Grid angle between S1 and S2 in degrees (0..180).",
    )
    period: PositiveDimension | None = Field(
        default=None,
        description="Hexagonal shortcut: sets ds1=ds2=period and angle_deg=60.",
    )
    phase_x_deg: float = Field(
        default=0, description="Periodic phase shift along X in degrees."
    )
    phase_y_deg: float = Field(
        default=0, description="Periodic phase shift along Y in degrees."
    )
    z_bc: Literal["expanded_open", "open", "keep"] = Field(
        default="expanded_open",
        description="Boundary condition to set on Zmin/Zmax, or 'keep' to leave them unchanged.",
    )
    with_floquet: bool = Field(
        default=False,
        description="Also configure Floquet ports on Zmin/Zmax and the scan angle.",
    )
    num_modes: int = Field(
        default=2, ge=1, le=20, description="Floquet modes considered per port."
    )
    scan_theta_deg: float = Field(
        default=0, ge=-90, le=90, description="Floquet scan angle theta in degrees."
    )
    scan_phi_deg: float = Field(
        default=0, ge=-360, le=360, description="Floquet scan angle phi in degrees."
    )

    @model_validator(mode="after")
    def _validate_unit_cell(self) -> "UnitCellInput":
        explicit = set(self.model_fields_set)
        if self.fit_to_bounding_box:
            conflicts = [
                name
                for name in ("lattice", "ds1", "ds2", "angle_deg", "period")
                if name in explicit
            ]
            if conflicts:
                raise ValueError(
                    f"{', '.join(conflicts)} cannot be set when fit_to_bounding_box "
                    "is True; set fit_to_bounding_box False to define an explicit lattice"
                )
            return self

        if self.period is not None:
            if "ds1" in explicit or "ds2" in explicit:
                raise ValueError("period cannot be combined with ds1 or ds2")
            if self.lattice not in (None, "hexagonal"):
                raise ValueError("period is only valid for lattice 'hexagonal'")
            if "angle_deg" in explicit and self.angle_deg is not None:
                angle = _numeric_value(self.angle_deg)
                if angle is not None and abs(angle - 60.0) > 1e-9:
                    raise ValueError("hexagonal lattice requires angle_deg=60")
            self.ds1 = self.period
            self.ds2 = self.period
            self.lattice = "hexagonal"

        if self.ds1 is None or self.ds2 is None:
            raise ValueError(
                "ds1 and ds2 are required when fit_to_bounding_box is False "
                "(or pass period for a hexagonal lattice)"
            )

        if self.lattice == "hexagonal":
            if "angle_deg" in explicit and self.angle_deg is not None:
                angle = _numeric_value(self.angle_deg)
                if angle is not None and abs(angle - 60.0) > 1e-9:
                    raise ValueError("hexagonal lattice requires angle_deg=60")
            if self.angle_deg is None:
                self.angle_deg = 60
        elif self.lattice == "rectangular":
            if "angle_deg" in explicit and self.angle_deg is not None:
                angle = _numeric_value(self.angle_deg)
                if angle is not None and abs(angle - 90.0) > 1e-9:
                    raise ValueError("rectangular lattice requires angle_deg=90")
            if self.angle_deg is None:
                self.angle_deg = 90
        elif self.lattice == "rhombic":
            if self.angle_deg is None:
                raise ValueError("rhombic lattice requires angle_deg")
        elif self.angle_deg is None:
            self.angle_deg = 90

        if self.lattice == "hexagonal":
            ds1_num = _numeric_value(self.ds1)
            ds2_num = _numeric_value(self.ds2)
            if (
                ds1_num is not None
                and ds2_num is not None
                and abs(ds1_num - ds2_num) > 1e-9
            ):
                raise ValueError(
                    "hexagonal lattice requires ds1 == ds2 (or pass a single period)"
                )

        angle = _numeric_value(self.angle_deg)
        if angle is not None and not (0.0 < angle < 180.0):
            raise ValueError("angle_deg must be between 0 and 180 degrees")
        return self


class OpenBcInput(ProjectInput):
    enabled: bool = Field(default=True, description="Enable the FD solver extruded open boundary.")


@tool(
    path=("boundary", "conditions"),
    description="Set boundary conditions for all six faces and symmetries.",
)
def conditions(args: BoundaryConditionsInput, ctx: ToolContext) -> dict[str, Any]:
    code = boundary_conditions_block(
        args.x_min,
        args.x_max,
        args.y_min,
        args.y_max,
        args.z_min,
        args.z_max,
        args.x_symmetry,
        args.y_symmetry,
        args.z_symmetry,
    )
    return add_history(ctx, args.project_path, "define boundary", code)


@tool(
    path=("boundary", "background"),
    description="Set the background type (Normal or PEC).",
)
def background(args: BackgroundInput, ctx: ToolContext) -> dict[str, Any]:
    cst_type = "Normal" if args.background_type == "normal" else "PEC"
    builder = VBABuilder("Background").call("Reset").set("Type", cst_type)
    if args.background_type == "normal":
        builder.set_value("Epsilon", args.epsilon).set_value("Mu", args.mu)
    return add_history(ctx, args.project_path, "define background", builder.build())


@tool(
    path=("boundary", "space"),
    description="Set background space distances on all six sides.",
)
def space(args: SpaceInput, ctx: ToolContext) -> dict[str, Any]:
    code = (
        VBABuilder("Background")
        .call("ResetBackground")
        .set_value("XminSpace", args.x_min_space)
        .set_value("XmaxSpace", args.x_max_space)
        .set_value("YminSpace", args.y_min_space)
        .set_value("YmaxSpace", args.y_max_space)
        .set_value("ZminSpace", args.z_min_space)
        .set_value("ZmaxSpace", args.z_max_space)
        .set("ApplyInAllDirections", "False")
        .build()
    )
    return add_history(ctx, args.project_path, "Set Background Space", code)


@tool(
    path=("boundary", "symmetry"),
    description="Set symmetry planes for the bounding box.",
)
def symmetry(args: SymmetryInput, ctx: ToolContext) -> dict[str, Any]:
    code = (
        VBABuilder("Boundary")
        .set("Xsymmetry", args.x_plane)
        .set("Ysymmetry", args.y_plane)
        .set("Zsymmetry", args.z_plane)
        .build()
    )
    return add_history(ctx, args.project_path, "set symmetry", code)


@tool(
    path=("boundary", "periodic"),
    description="Configure periodic boundaries with optional phase shift.",
)
def periodic(args: PeriodicInput, ctx: ToolContext) -> dict[str, Any]:
    code = (
        VBABuilder("Boundary")
        .set("Xmin", "periodic")
        .set("Xmax", "periodic")
        .set("Ymin", "periodic")
        .set("Ymax", "periodic")
        .set_value("XPeriodicShift", args.phase_x_deg)
        .set_value("YPeriodicShift", args.phase_y_deg)
        .build()
    )
    return add_history(ctx, args.project_path, "set periodic boundary", code)


@tool(
    path=("boundary", "floquet"),
    description="Configure advanced Floquet port settings: mode count and scan angle.",
)
def floquet(args: FloquetBoundaryInput, ctx: ToolContext) -> dict[str, Any]:
    code = _floquet_port_block(args.num_modes, args.scan_theta_deg, args.scan_phi_deg)
    return add_history(ctx, args.project_path, "set floquet port advanced", code)


def _unit_cell_boundary_block(args: UnitCellInput) -> str:
    builder = (
        VBABuilder("Boundary")
        .set("Xmin", "unit cell")
        .set("Xmax", "unit cell")
        .set("Ymin", "unit cell")
        .set("Ymax", "unit cell")
    )
    if args.z_bc != "keep":
        z_bc = "expanded open" if args.z_bc == "expanded_open" else args.z_bc
        builder.set("Zmin", z_bc).set("Zmax", z_bc)
    builder.set("Xsymmetry", "none").set("Ysymmetry", "none").set("Zsymmetry", "none")
    builder.set("ApplyInAllDirections", "False")
    builder.set_value("XPeriodicShift", args.phase_x_deg)
    builder.set_value("YPeriodicShift", args.phase_y_deg)
    builder.set_value("ZPeriodicShift", 0)
    builder.set("PeriodicUseConstantAngles", "False")
    builder.set_double("SetPeriodicBoundaryAngles", 0.0, 0.0)
    builder.set("SetPeriodicBoundaryAnglesDirection", "outward")
    builder.set_bool("UnitCellFitToBoundingBox", args.fit_to_bounding_box)
    if args.fit_to_bounding_box:
        ds1: Any = 0
        ds2: Any = 0
        angle: Any = 90
    else:
        ds1 = args.ds1
        ds2 = args.ds2
        angle = args.angle_deg
    builder.set_value("UnitCellDs1", ds1)
    builder.set_value("UnitCellDs2", ds2)
    builder.set_value("UnitCellAngle", angle)
    return builder.build()


def _unit_cell_vba(args: UnitCellInput) -> str:
    code = _unit_cell_boundary_block(args)
    if args.with_floquet:
        code += "\n\n" + _floquet_port_block(
            args.num_modes, args.scan_theta_deg, args.scan_phi_deg
        )
    return code


@tool(
    path=("boundary", "unit-cell"),
    description=(
        "Configure a Floquet unit-cell boundary with rectangular, rhombic or "
        "hexagonal lattice vectors, optionally with Floquet ports."
    ),
    dry_run=lambda args: {"vba": _unit_cell_vba(args)},
)
def unit_cell(args: UnitCellInput, ctx: ToolContext) -> dict[str, Any]:
    code = _unit_cell_vba(args)
    result = add_history(ctx, args.project_path, "set unit cell boundary", code)
    if args.fit_to_bounding_box:
        ds1: Any = 0
        ds2: Any = 0
        angle: Any = 90
    else:
        ds1 = args.ds1
        ds2 = args.ds2
        angle = args.angle_deg
    result["unit_cell"] = {
        "fit_to_bounding_box": args.fit_to_bounding_box,
        "lattice": args.lattice,
        "ds1": ds1,
        "ds2": ds2,
        "angle_deg": angle,
        "phase_x_deg": args.phase_x_deg,
        "phase_y_deg": args.phase_y_deg,
        "z_bc": args.z_bc,
    }
    if args.with_floquet:
        result["floquet"] = {
            "zmin_modes": args.num_modes,
            "zmax_modes": args.num_modes,
            "theta_deg": args.scan_theta_deg,
            "phi_deg": args.scan_phi_deg,
        }
    return result


@tool(
    path=("boundary", "open-bc"),
    description="Enable or disable the FD solver extruded open boundary.",
)
def open_bc(args: OpenBcInput, ctx: ToolContext) -> dict[str, Any]:
    code = f"FDSolver.ExtrudeOpenBC {vba_bool(args.enabled)}"
    return add_history(ctx, args.project_path, "set FDSolver ExtrudeOpenBC", code)


__all__ = [
    "BackgroundInput",
    "BoundaryConditionsInput",
    "FloquetBoundaryInput",
    "OpenBcInput",
    "PeriodicInput",
    "SpaceInput",
    "SymmetryInput",
    "UnitCellInput",
    "background",
    "boundary_conditions_block",
    "conditions",
    "floquet",
    "open_bc",
    "periodic",
    "space",
    "symmetry",
    "unit_cell",
]
