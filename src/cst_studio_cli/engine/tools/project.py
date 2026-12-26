from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import Field, StringConstraints, field_validator, model_validator

from ..core import backup as backup_core
from ..core import capture as capture_core
from ..core import cst as cst_core
from ..vba import VBABuilder, vba_bool, vba_dimension, vba_escape
from .helper import add_history, query_line
from .registry import Dimension, ProjectInput, ToolContext, ToolInput, tool

LengthUnit = Literal["nm", "um", "mm", "cm", "m", "mil", "in", "ft"]
FrequencyUnit = Literal["Hz", "kHz", "MHz", "GHz", "THz", "PHz"]
TimeUnit = Literal["fs", "ps", "ns", "us", "ms", "s"]
TemperatureUnit = Literal["degC", "K", "degF"]
VoltageUnit = Literal["nV", "uV", "mV", "V", "kV", "MV"]
CurrentUnit = Literal["nA", "uA", "mA", "A", "kA", "MA"]
ResistanceUnit = Literal["uOhm", "mOhm", "Ohm", "kOhm", "MOhm", "GOhm"]
ConductanceUnit = Literal["nS", "uS", "mS", "S"]
CapacitanceUnit = Literal["fF", "pF", "nF", "uF", "mF", "F"]
InductanceUnit = Literal["pH", "nH", "uH", "mH", "H"]
PostProcessOperation = Literal["vswr", "yz_matrices"]


class ProjectCreateInput(ProjectInput):
    project_type: Literal["mws", "ems", "ps", "mps", "cs", "pcbs", "ds"] = Field(
        default="mws", description="CST project type."
    )


class ProjectOpenInput(ProjectInput):
    pass


class ProjectCloseInput(ProjectInput):
    save: bool = Field(default=False, description="Save the project before closing it.")


class ProjectSaveInput(ProjectInput):
    output: str | None = Field(
        default=None, description="Optional save-as path; omit to save in place."
    )


BackupLabel = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,39}$",
    ),
]


class ProjectBackupCreateInput(ProjectInput):
    label: BackupLabel | None = Field(
        default=None,
        description="Optional label appended to the archive name (1-40 letters, digits, '.', '_' or '-').",
    )
    include_results: bool = Field(
        default=False,
        description="Include the companion Result directory instead of skipping it.",
    )
    backup_dir: str | None = Field(
        default=None,
        description="Backup root directory (default: <project_dir>/backups/<project_name>/).",
    )


class ProjectBackupRestoreInput(ProjectInput):
    backup_path: str = Field(min_length=1, description="Path to the backup .zip archive.")
    force: bool = Field(
        default=False, description="Overwrite an existing target project (.cst and companion directory)."
    )


class ProjectInfoInput(ProjectInput):
    pass


class ProjectListInput(ToolInput):
    pass


class ProjectTreeInput(ProjectInput):
    path: str | None = Field(
        default=None, description="Optional subtree path to filter the tree items."
    )


class ProjectVerifyInput(ProjectInput):
    pass


class ProjectWaitUnlockedInput(ProjectInput):
    timeout_seconds: float = Field(
        default=10.0, ge=0, description="Maximum time to wait for locks to clear."
    )
    poll_interval_seconds: float = Field(
        default=0.5, gt=0, description="Polling interval while waiting."
    )


class ProjectRebuildModelInput(ProjectInput):
    full_rebuild: bool = Field(
        default=False,
        description="Replay all history and delete all results instead of incremental rebuild.",
    )


class ProjectUnitsInput(ProjectInput):
    length: LengthUnit = Field(default="mm", description="Length unit (case-sensitive).")
    frequency: FrequencyUnit = Field(default="GHz", description="Frequency unit (case-sensitive).")
    voltage: VoltageUnit = Field(default="V", description="Voltage unit (case-sensitive).")
    resistance: ResistanceUnit = Field(default="Ohm", description="Resistance unit (case-sensitive).")
    inductance: InductanceUnit = Field(default="nH", description="Inductance unit (case-sensitive).")
    temperature: TemperatureUnit = Field(default="degC", description="Temperature unit (case-sensitive).")
    time: TimeUnit = Field(default="ns", description="Time unit (case-sensitive).")
    current: CurrentUnit = Field(default="A", description="Current unit (case-sensitive).")
    conductance: ConductanceUnit = Field(default="S", description="Conductance unit (case-sensitive).")
    capacitance: CapacitanceUnit = Field(default="pF", description="Capacitance unit (case-sensitive).")


class ProjectFrequencyInput(ProjectInput):
    f_min: Dimension = Field(description="Minimum frequency.")
    f_max: Dimension = Field(description="Maximum frequency.")

    @model_validator(mode="after")
    def _check_range(self) -> "ProjectFrequencyInput":
        try:
            low = float(self.f_min)
            high = float(self.f_max)
        except (TypeError, ValueError):
            return self
        if low <= 0 or high <= 0:
            raise ValueError("f_min and f_max must be positive")
        if low >= high:
            raise ValueError(f"f_min ({self.f_min}) must be less than f_max ({self.f_max})")
        return self


class ProjectBoundingBoxInput(ProjectInput):
    enabled: bool = Field(default=True, description="Show (True) or hide (False) the bounding box.")


class ProjectPostprocessInput(ProjectInput):
    operation: PostProcessOperation = Field(description="Post-processing operation name.")
    enabled: bool = Field(default=True, description="Activate or deactivate the operation.")


class ProjectCaptureViewInput(ProjectInput):
    output_dir: str | None = Field(
        default=None,
        description="Output directory (default: <project_dir>/exports/screenshots/).",
    )
    output_prefix: str = Field(
        default="view", description="Filename prefix for output files."
    )
    view_type: Literal["preset", "custom"] = Field(
        default="preset", description="View type: preset (custom is not supported by CST)."
    )
    preset_name: str = Field(
        default="Isometric",
        description=(
            "Preset name, or comma-separated list for batch capture. Valid presets: "
            "Front, Back, Top, Bottom, Left, Right, Isometric, Perspective."
        ),
    )
    azimuth_deg: float = Field(default=45.0, description="Azimuth angle in degrees (custom mode).")
    elevation_deg: float = Field(default=30.0, description="Elevation angle in degrees (custom mode).")
    zoom: float = Field(default=1.0, gt=0, description="Zoom scale.")
    mode: Literal["save", "inline", "both"] = Field(
        default="save", description="Output mode: save to disk, inline base64, or both."
    )
    image_width: int = Field(default=1920, ge=1, description="Image width in pixels.")
    image_height: int = Field(default=1080, ge=1, description="Image height in pixels.")

    @field_validator("preset_name")
    @classmethod
    def _validate_preset_name(cls, value: str) -> str:
        presets = [part.strip() for part in value.split(",") if part.strip()]
        if not presets:
            raise ValueError("preset_name must name at least one preset")
        for name in presets:
            if name not in capture_core.VALID_PRESETS:
                raise ValueError(
                    f"Invalid preset '{name}'; must be one of "
                    f"{sorted(capture_core.VALID_PRESETS)}"
                )
        return value


def _resolve_project(args: Any, ctx: ToolContext) -> Any:
    return ctx.require_project(args.project_path)


@tool(
    path=("project", "create"),
    description="Create a new CST project (mws, ems, ps, mps, cs, pcbs, ds) at a project path.",
)
def project_create(args: ProjectCreateInput, ctx: ToolContext) -> dict[str, Any]:
    return cst_core.create_new_project(
        args.project_path, args.project_type, ctx.environment
    )


@tool(
    path=("project", "open"),
    description="Open an existing CST project in the running Design Environment.",
)
def project_open(args: ProjectOpenInput, ctx: ToolContext) -> dict[str, Any]:
    return cst_core.open_project(args.project_path, ctx.environment)


@tool(
    path=("project", "close"),
    description="Close the current CST project and release its resources.",
)
def project_close(args: ProjectCloseInput, ctx: ToolContext) -> dict[str, Any]:
    project = _resolve_project(args, ctx)
    result = cst_core.close_project(project, save=args.save)
    result["project_path"] = cst_core.abs_project_path(args.project_path)
    return result


@tool(
    path=("project", "save"),
    description="Verify project identity and save in place, or save-as to --output.",
)
def project_save(args: ProjectSaveInput, ctx: ToolContext) -> dict[str, Any]:
    project = _resolve_project(args, ctx)
    return cst_core.save_project(project, args.project_path, args.output)


def _save_if_open(ctx: ToolContext, project_path: str) -> bool:
    locks = cst_core.find_lock_files(project_path)
    if not locks:
        return False
    project = ctx.require_project(project_path)
    cst_core.save_project(project, project_path)
    return True


@tool(
    path=("project", "backup", "create"),
    description=(
        "Create a timestamped zip backup of a project (.cst file plus companion directory)."
    ),
    dry_run=lambda args: backup_core.plan_backup(
        args.project_path,
        backup_dir=args.backup_dir,
        label=args.label,
        include_results=args.include_results,
    ),
)
def project_backup_create(
    args: ProjectBackupCreateInput, ctx: ToolContext
) -> dict[str, Any]:
    saved = _save_if_open(ctx, args.project_path)
    result = backup_core.create_backup(
        args.project_path,
        backup_dir=args.backup_dir,
        label=args.label,
        include_results=args.include_results,
    )
    result["saved_before_copy"] = saved
    return result


@tool(
    path=("project", "backup", "restore"),
    description=(
        "Restore a .cst project from a backup archive; an existing target requires --force."
    ),
    dry_run=lambda args: backup_core.plan_restore(
        args.backup_path, args.project_path, force=args.force
    ),
)
def project_backup_restore(
    args: ProjectBackupRestoreInput, ctx: ToolContext
) -> dict[str, Any]:
    return backup_core.restore_backup(
        args.backup_path, args.project_path, force=args.force
    )


@tool(
    path=("project", "info"),
    description="Show the current project's path, type, connection mode, and status.",
)
def project_info(args: ProjectInfoInput, ctx: ToolContext) -> dict[str, Any]:
    project = _resolve_project(args, ctx)
    return cst_core.project_info(project, args.project_path, ctx.environment)


@tool(
    path=("project", "list"),
    description="List CST projects visible through the running Design Environment.",
)
def project_list(args: ProjectListInput, ctx: ToolContext) -> dict[str, Any]:
    return cst_core.list_visible_projects(ctx.environment)


@tool(
    path=("project", "tree"),
    description="List items in the CST project navigation tree, optionally under a subtree path.",
)
def project_tree(args: ProjectTreeInput, ctx: ToolContext) -> dict[str, Any]:
    project = _resolve_project(args, ctx)
    result = cst_core.project_tree(project, args.path)
    result["project_path"] = cst_core.abs_project_path(args.project_path)
    return result


@tool(
    path=("project", "verify"),
    description="Verify the expected project is the sole open CST project before writes.",
)
def project_verify(args: ProjectVerifyInput, ctx: ToolContext) -> dict[str, Any]:
    return cst_core.verify_sole_open_project(args.project_path, ctx.environment)


@tool(
    path=("project", "wait-unlocked"),
    description="Wait until a project companion directory has no .lok files.",
)
def project_wait_unlocked(
    args: ProjectWaitUnlockedInput, ctx: ToolContext
) -> dict[str, Any]:
    return cst_core.wait_project_unlocked(
        args.project_path,
        timeout_seconds=args.timeout_seconds,
        poll_interval_seconds=args.poll_interval_seconds,
    )


@tool(
    path=("project", "rebuild-model"),
    description="Rebuild the CST model after parameter changes without starting the solver.",
)
def project_rebuild_model(
    args: ProjectRebuildModelInput, ctx: ToolContext
) -> dict[str, Any]:
    command = (
        "Rebuild"
        if args.full_rebuild
        else "RebuildOnParametricChange(False, False)"
    )
    rows = query_line(ctx, [f"Debug.Print CStr({command})"])
    returned = rows[0].strip() if rows else ""
    if returned.lower() not in {"true", "-1"}:
        raise RuntimeError(f"{command} did not return True (got {returned!r})")
    return {
        "project_path": cst_core.abs_project_path(args.project_path),
        "model_rebuilt": True,
        "full_rebuild": bool(args.full_rebuild),
        "results_policy": "delete_all" if args.full_rebuild else "delete_invalidated",
    }


@tool(
    path=("project", "units"),
    description="Set the CST project unit system.",
)
def project_units(args: ProjectUnitsInput, ctx: ToolContext) -> dict[str, Any]:
    builder = VBABuilder("Units")
    for unit_name, value in (
        ("Length", args.length),
        ("Frequency", args.frequency),
        ("Voltage", args.voltage),
        ("Resistance", args.resistance),
        ("Inductance", args.inductance),
        ("Temperature", args.temperature),
        ("Time", args.time),
        ("Current", args.current),
        ("Conductance", args.conductance),
        ("Capacitance", args.capacitance),
    ):
        builder.call_with_args("SetUnit", unit_name, value)
    return add_history(ctx, args.project_path, "Define Units", builder.build())


@tool(
    path=("project", "frequency"),
    description="Set the simulation frequency range.",
)
def project_frequency(args: ProjectFrequencyInput, ctx: ToolContext) -> dict[str, Any]:
    code = (
        f"Solver.FrequencyRange {vba_dimension(args.f_min)}, "
        f"{vba_dimension(args.f_max)}"
    )
    return add_history(ctx, args.project_path, "define frequency range", code)


@tool(
    path=("project", "bounding-box"),
    description="Show or hide the bounding box explicitly.",
)
def project_bounding_box(
    args: ProjectBoundingBoxInput, ctx: ToolContext
) -> dict[str, Any]:
    code = f'Plot.DrawBox "{vba_bool(args.enabled)}"'
    return add_history(ctx, args.project_path, "set bounding box", code)


@tool(
    path=("project", "postprocess"),
    description="Activate or deactivate a post-processing operation.",
)
def project_postprocess(
    args: ProjectPostprocessInput, ctx: ToolContext
) -> dict[str, Any]:
    cst_operation = {"vswr": "VSWR", "yz_matrices": "YZ-matrices"}[args.operation]
    flag = "true" if args.enabled else "false"
    code = (
        f'PostProcess1D.ActivateOperation '
        f'"{vba_escape(cst_operation, "operation")}", "{flag}"'
    )
    return add_history(
        ctx, args.project_path, f"activate post process: {cst_operation}", code
    )


@tool(
    path=("project", "capture-view"),
    description="Capture 3D model views as PNG + JSON metadata using preset or custom angles.",
)
def project_capture_view(
    args: ProjectCaptureViewInput, ctx: ToolContext
) -> dict[str, Any]:
    project = _resolve_project(args, ctx)
    return capture_core.capture_views(
        project,
        project_path=args.project_path,
        output_dir=args.output_dir,
        output_prefix=args.output_prefix,
        preset_name=args.preset_name,
        view_type=args.view_type,
        azimuth=args.azimuth_deg,
        elevation=args.elevation_deg,
        zoom=args.zoom,
        mode=args.mode,
        image_width=args.image_width,
        image_height=args.image_height,
    )


__all__ = [
    "BackupLabel",
    "ProjectBackupCreateInput",
    "ProjectBackupRestoreInput",
    "ProjectBoundingBoxInput",
    "ProjectCaptureViewInput",
    "ProjectCloseInput",
    "ProjectCreateInput",
    "ProjectFrequencyInput",
    "ProjectInfoInput",
    "ProjectListInput",
    "ProjectOpenInput",
    "ProjectPostprocessInput",
    "ProjectRebuildModelInput",
    "ProjectSaveInput",
    "ProjectTreeInput",
    "ProjectUnitsInput",
    "ProjectVerifyInput",
    "ProjectWaitUnlockedInput",
    "project_backup_create",
    "project_backup_restore",
    "project_bounding_box",
    "project_capture_view",
    "project_close",
    "project_create",
    "project_frequency",
    "project_info",
    "project_list",
    "project_open",
    "project_postprocess",
    "project_rebuild_model",
    "project_save",
    "project_tree",
    "project_units",
    "project_verify",
    "project_wait_unlocked",
]
