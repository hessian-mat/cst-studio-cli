from __future__ import annotations

from typing import Any, Literal

from pydantic import Field

from ..vba import VBABuilder, vba_bool, vba_escape
from .helper import (
    add_history,
    add_history_batch,
    to_scaler,
    parse_kv_rows,
    query_kv_lines,
    query_line,
)
from .registry import Dimension, EntityRef, Name, ProjectInput, ToolContext, tool

_MESH_QUERY_FIELDS = [
    ("mesh_type", "Mesh.GetMeshType"),
    ("total_cells", "Mesh.GetNumberOfMeshCells"),
    ("mesh_points", "Mesh.GetNp"),
    ("min_edge_length", "Mesh.GetMinimumEdgeLength"),
    ("max_edge_length", "Mesh.GetMaximumEdgeLength"),
    ("critical_cells", "Mesh.GetNumberOfCriticalCells"),
]


_MESH_TYPE_MAP = {
    "hexahedral": "PBA",
    "tetrahedral": "Tetrahedral",
    "surface": "Surface",
    "hexahedral_tlm": "HexahedralTLM",
}
_MESH_DENSITY_MAP = {"hexahedral": "Hex", "tetrahedral": "Tet"}


class MeshTypeInput(ProjectInput):
    mesh_type: Literal["hexahedral", "tetrahedral", "surface", "hexahedral_tlm"] = Field(
        description="Mesh type."
    )


class MeshDensityInput(ProjectInput):
    mesh_type: Literal["hexahedral", "tetrahedral"] = Field(
        default="hexahedral", description="Mesh settings map."
    )
    steps_per_wave_near: int = Field(default=5, ge=1, description="Steps per wavelength near.")
    steps_per_wave_far: int = Field(default=5, ge=1, description="Steps per wavelength far.")
    steps_per_box_near: int = Field(default=5, ge=1, description="Steps per box near.")
    steps_per_box_far: int = Field(default=1, ge=1, description="Steps per box far.")
    ratio_limit: float = Field(default=10, gt=0, description="Maximum cell ratio limit.")


class MeshAdaptiveInput(ProjectInput):
    enabled: bool = Field(default=True, description="Enable adaptive mesh refinement.")
    max_passes: int = Field(default=3, ge=2, le=100, description="Maximum refinement passes.")
    threshold: float = Field(default=0.02, gt=0, description="Convergence threshold.")


class MeshPmlInput(ProjectInput):
    num_layers: int = Field(default=4, ge=4, le=12, description="Minimum PML layers.")
    reflection_level_db: float = Field(default=-40, ge=-80, le=-20, description="PML reflection level in dB.")


class MeshMinStepInput(ProjectInput):
    num_steps: int = Field(default=5, ge=1, description="Minimum mesh step number.")


class MeshFpbAvoidInput(ProjectInput):
    enabled: bool = Field(default=True, description="Enable FPBA non-regular unite avoidance.")


class MeshRefinementInput(ProjectInput):
    solid: EntityRef = Field(description="Solid reference 'component:solid'.")
    refinement_factor: float = Field(default=2.0, gt=0, description="Local refinement factor.")


class MeshFixpointInput(ProjectInput):
    x: Dimension = Field(description="Fixed point X coordinate.")
    y: Dimension = Field(description="Fixed point Y coordinate.")
    z: Dimension = Field(description="Fixed point Z coordinate.")


class MeshGroupInput(ProjectInput):
    group_name: Name = Field(description="Mesh group name.")
    solids: list[EntityRef] = Field(min_length=1, description="Solids to add to the mesh group.")


class MeshInfoInput(ProjectInput):
    pass


class MeshQualityInput(ProjectInput):
    pass


def _parse_mesh_values(rows: list[str]) -> tuple[dict[str, Any], dict[str, str]]:
    values, errors = parse_kv_rows(rows)
    parsed = {
        key: (value if key == "mesh_type" else to_scaler(value))
        for key, value in values.items()
    }
    if (
        parsed.get("total_cells") == 0
        and isinstance(parsed.get("mesh_points"), (int, float))
        and parsed["mesh_points"] > 0
    ):
        parsed.pop("total_cells", None)
        errors["total_cells"] = (
            "stale cell count (0 cells with mesh points present); query again"
        )
    if parsed.get("mesh_type") == "Tetrahedral" and "mesh_points" in errors:
        # Mesh.GetNp is only implemented for hexahedral meshes; omit this
        # inapplicable hexagonal-only field instead of reporting a bogus error.
        msg = errors["mesh_points"].lower()
        if "hexahedral" in msg or "tetrahedral" in msg:
            errors.pop("mesh_points", None)
    return parsed, errors


@tool(
    path=("mesh", "type"),
    description="Set the mesh type: Hexahedral, Tetrahedral, Surface, or TLM.",
)
def mesh_type(args: MeshTypeInput, ctx: ToolContext) -> dict[str, Any]:
    code = VBABuilder("Mesh").set("MeshType", _MESH_TYPE_MAP[args.mesh_type]).build()
    return add_history(ctx, args.project_path, "Set Mesh Type", code)


@tool(
    path=("mesh", "density"),
    description="Set global mesh density: steps per wavelength and per box, near and far.",
)
def mesh_density(args: MeshDensityInput, ctx: ToolContext) -> dict[str, Any]:
    settings = (
        VBABuilder("MeshSettings")
        .set("SetMeshType", _MESH_DENSITY_MAP[args.mesh_type])
        .call_with_args("Set", "StepsPerWaveNear", str(args.steps_per_wave_near))
        .call_with_args("Set", "StepsPerWaveFar", str(args.steps_per_wave_far))
        .call_with_args("Set", "StepsPerBoxNear", str(args.steps_per_box_near))
        .call_with_args("Set", "StepsPerBoxFar", str(args.steps_per_box_far))
        .build()
    )
    ratio = VBABuilder("Mesh").set_value("RatioLimit", args.ratio_limit).build()
    return add_history(
        ctx, args.project_path, "Set Mesh Density", settings + "\n" + ratio
    )


@tool(
    path=("mesh", "adaptive"),
    description="Configure adaptive mesh refinement passes.",
)
def mesh_adaptive(args: MeshAdaptiveInput, ctx: ToolContext) -> dict[str, Any]:
    if not args.enabled:
        code = "FDSolver.MeshAdaptionTet False"
    else:
        code = (
            "FDSolver.MeshAdaptionTet True\n"
            + VBABuilder("MeshAdaption3D")
            .set("SetType", "HighFrequencyTet")
            .set("SetAdaptionStrategy", "Energy")
            .set_value("Errorlimit", args.threshold)
            .set_value("MaxDeltaS", args.threshold)
            .set_value("MaxPasses", args.max_passes)
            .set_value("MinPasses", 2)
            .build()
        )
    return add_history(ctx, args.project_path, "Set Adaptive Mesh", code)


@tool(
    path=("mesh", "pml"),
    description="Configure PML absorbing layer properties.",
)
def mesh_pml(args: MeshPmlInput, ctx: ToolContext) -> dict[str, Any]:
    # CST Boundary API: Layer(n) and Reflection(r) where r is the amplitude
    # reflection factor (CST default 0.0001 = -80 dB), not dB itself.
    reflection = 10 ** (args.reflection_level_db / 20.0)
    code = (
        VBABuilder("Boundary")
        .set_value("Layer", args.num_layers)
        .set("Reflection", f"{reflection:.6g}")
        .build()
    )
    return add_history(ctx, args.project_path, "Set PML Properties", code)


@tool(
    path=("mesh", "min-step"),
    description="Set the minimum mesh step number.",
)
def mesh_min_step(args: MeshMinStepInput, ctx: ToolContext) -> dict[str, Any]:
    code = f'Mesh.MinimumStepNumber "{args.num_steps}"'
    return add_history(ctx, args.project_path, "set Mesh.MinimumStepNumber", code)


@tool(
    path=("mesh", "fpbavoid"),
    description="Enable or disable FPBA non-regular unite avoidance.",
)
def mesh_fpbavoid(args: MeshFpbAvoidInput, ctx: ToolContext) -> dict[str, Any]:
    code = f"Mesh.FPBAAvoidNonRegUnite {vba_bool(args.enabled)}"
    return add_history(ctx, args.project_path, "set Mesh.FPBAAvoidNonRegUnite", code)


@tool(
    path=("mesh", "refinement"),
    description="Add local mesh refinement to a solid.",
)
def mesh_refinement(args: MeshRefinementInput, ctx: ToolContext) -> dict[str, Any]:
    reference = args.solid
    factor = f"{args.refinement_factor:g}"
    # CST Solid API: SetMeshRefinement(solid, edgeRefine, edgeFact, volumeRefine, volumeFact)
    code = (
        VBABuilder("Solid")
        .set_raw(
            "SetMeshRefinement",
            f'"{vba_escape(reference, "solid")}", True, {factor}, True, {factor}',
        )
        .build()
    )
    return add_history(
        ctx, args.project_path, f"Add Mesh Refinement:{reference}", code
    )


@tool(
    path=("mesh", "fixpoint"),
    description="Add a fixed mesh point at given coordinates.",
)
def mesh_fixpoint(args: MeshFixpointInput, ctx: ToolContext) -> dict[str, Any]:
    builder = VBABuilder("Mesh")
    builder.set_triple("AddFixpoint", args.x, args.y, args.z)
    return add_history(ctx, args.project_path, "Add Fixed Point", builder.build())


@tool(
    path=("mesh", "group"),
    description="Create a mesh group and add items to it.",
)
def mesh_group(args: MeshGroupInput, ctx: ToolContext) -> dict[str, Any]:
    group = vba_escape(args.group_name, "group_name")
    steps: list[tuple[str, str]] = [
        (
            f"create mesh group: {args.group_name}",
            f'Group.Add "{group}", "mesh"',
        )
    ]
    for item in args.solids:
        escaped_item = vba_escape(f"solid${item}", "item")
        steps.append(
            (
                f"add item to group: {args.group_name}",
                f'Group.AddItem "{escaped_item}", "{group}"',
            )
        )
    return add_history_batch(ctx, args.project_path, steps)


@tool(
    path=("mesh", "info"),
    description="Read current mesh statistics and settings.",
)
def mesh_info(args: MeshInfoInput, ctx: ToolContext) -> dict[str, Any]:
    rows = query_line(ctx, query_kv_lines(_MESH_QUERY_FIELDS))
    parsed, errors = _parse_mesh_values(rows)
    result: dict[str, Any] = {"project_path": args.project_path, "values": parsed}
    if errors:
        result["errors"] = errors
    return result


@tool(
    path=("mesh", "quality"),
    description="Read mesh quality metrics: cells, aspect ratios, cells per wavelength.",
)
def mesh_quality(args: MeshQualityInput, ctx: ToolContext) -> dict[str, Any]:
    rows = query_line(ctx, query_kv_lines(_MESH_QUERY_FIELDS))
    parsed, errors = _parse_mesh_values(rows)
    result: dict[str, Any] = {
        "project_path": args.project_path,
        "values": parsed,
        "note": (
            "CST exposes cell counts, edge lengths and critical cells via VBA; "
            "aspect-ratio histograms are not available through this API."
        ),
    }
    if errors:
        result["errors"] = errors
    return result


__all__ = [
    "MeshAdaptiveInput",
    "MeshDensityInput",
    "MeshFixpointInput",
    "MeshFpbAvoidInput",
    "MeshGroupInput",
    "MeshInfoInput",
    "MeshMinStepInput",
    "MeshPmlInput",
    "MeshQualityInput",
    "MeshRefinementInput",
    "MeshTypeInput",
    "mesh_adaptive",
    "mesh_density",
    "mesh_fixpoint",
    "mesh_fpbavoid",
    "mesh_group",
    "mesh_info",
    "mesh_min_step",
    "mesh_pml",
    "mesh_quality",
    "mesh_refinement",
    "mesh_type",
]
