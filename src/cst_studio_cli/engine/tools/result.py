from __future__ import annotations

import csv
import tempfile
import uuid
from pathlib import Path
from typing import Any, Literal

from pydantic import Field, field_validator, model_validator

from ..core import cst as cst_core
from ..core import results as results_core
from ..vba import vba_bool, vba_dimension, vba_escape, vba_number, vba_string_literal
from .helper import execute_now, query_line, to_scaler
from .registry import Dimension, ProjectInput, ToolContext, tool


class OfflineResultInput(ProjectInput):
    module_type: Literal["3d", "schematic"] = Field(
        default="3d", description="Result module to read: 3d (default) or schematic."
    )
    subproject: str | None = Field(
        default=None, description="Optional subproject tree path to load."
    )
    allow_interactive: bool = Field(
        default=False, description="Allow reading a project currently open in CST."
    )


class ResultListSubprojectsInput(ProjectInput):
    allow_interactive: bool = Field(
        default=False, description="Allow reading a project currently open in CST."
    )


class ResultListRunsInput(OfflineResultInput):
    result_path: str | None = Field(
        default=None,
        description="Optional result tree path; omit to list every run ID in the module.",
    )


class ResultListItemsInput(OfflineResultInput):
    result_path: str | None = Field(
        default=None, description="Optional result tree path prefix filter."
    )
    filter: Literal["0d_1d"] | None = Field(
        default=None, description="Optional CST result-tree filter."
    )


class ResultListSparamsInput(OfflineResultInput):
    pass


class ResultListFieldsInput(OfflineResultInput):
    pass


class ResultGet1DInput(OfflineResultInput):
    result_path: str = Field(
        min_length=1,
        description="Exact result tree path (e.g. '1D Results\\S-Parameters\\S1,1').",
    )
    run_id: int = Field(default=0, ge=0, description="Result run ID.")
    load_impedances: bool = Field(default=True, description="Load reference impedance data.")
    max_points: int | None = Field(
        default=None, ge=0, description="Cap the returned samples (0 = all)."
    )
    output: str | None = Field(
        default=None, description="Optional JSON output file path (.json)."
    )


class ResultGet2DInput(OfflineResultInput):
    result_path: str = Field(min_length=1, description="Exact 2D result tree path.")
    output: str | None = Field(
        default=None, description="Optional JSON output file path (.json)."
    )


class ResultShowParametersInput(OfflineResultInput):
    run_id: int = Field(default=0, ge=0, description="Result run ID.")


class ResultExportSparamsInput(OfflineResultInput):
    output: str = Field(min_length=1, description="Output JSON file path (.json).")
    run_id: int = Field(default=0, ge=0, description="Result run ID.")
    result_path: str | None = Field(
        default=None, description="Exact saved S-parameter result path."
    )
    response_port: int | None = Field(
        default=None, ge=1, description="Response port number."
    )
    excitation_port: int | None = Field(
        default=None, ge=1, description="Excitation port number."
    )

    @model_validator(mode="after")
    def _check_selectors(self) -> "ResultExportSparamsInput":
        if not self.result_path and (
            self.response_port is None or self.excitation_port is None
        ):
            raise ValueError(
                "provide result_path or both response_port and excitation_port"
            )
        return self


class ResultExportTouchstoneInput(ProjectInput):
    output: str = Field(min_length=1, description="Output Touchstone file path.")
    impedance: float = Field(default=50.0, gt=0, description="Reference impedance in ohms.")
    parameter_type: Literal["S", "Y", "Z"] = Field(
        default="S", description="Parameter type to export."
    )
    file_format: Literal["RI", "MA", "DB"] = Field(
        default="RI", description="Touchstone data format."
    )
    frequency_range: Literal["full", "limited"] = Field(
        default="full",
        description="Frequency range selector: full, or limited (requires f_min and f_max).",
    )
    f_min: Dimension | None = Field(
        default=None, description="Lower frequency limit for frequency_range='limited'."
    )
    f_max: Dimension | None = Field(
        default=None, description="Upper frequency limit for frequency_range='limited'."
    )
    renormalize: bool = Field(default=False, description="Renormalize to the impedance.")
    use_ar_results: bool = Field(default=False, description="Use AR results.")
    num_samples: int = Field(default=0, ge=0, description="Number of samples (0 = all).")

    @model_validator(mode="after")
    def _check_frequency_range(self) -> "ResultExportTouchstoneInput":
        if self.frequency_range == "limited":
            if self.f_min is None or self.f_max is None:
                raise ValueError(
                    "frequency_range='limited' requires both f_min and f_max"
                )
            if self.num_samples < 1:
                raise ValueError(
                    "frequency_range='limited' requires num_samples >= 1 "
                )
            try:
                low = float(self.f_min)
                high = float(self.f_max)
            except (TypeError, ValueError):
                return self
            if low <= 0 or high <= 0 or low >= high:
                raise ValueError("f_min and f_max must be positive with f_min < f_max")
        elif self.f_min is not None or self.f_max is not None:
            raise ValueError("f_min/f_max are only valid with frequency_range='limited'")
        return self


_FIELD_QUANTITIES = {
    "e-field": "e-field",
    "e_field": "e-field",
    "h-field": "h-field",
    "h_field": "h-field",
    "surface-current": "surface-current",
    "surface_current": "surface-current",
    "current-density": "current-density",
    "current_density": "current-density",
    "power-flow": "power-flow",
    "power_flow": "power-flow",
    "power-loss-density": "power-loss-density",
    "power_loss_density": "power-loss-density",
}


class ResultExportFieldInput(ProjectInput):
    result_path: str = Field(min_length=1, description="Exact 2D/3D field result tree path.")
    output: str = Field(min_length=1, description="Output file path.")
    quantity: str = Field(
        description="Field quantity: e-field, h-field, surface-current, current-density, power-flow, power-loss-density."
    )
    mode: Literal["fixed_number", "fixed_width"] = Field(
        default="fixed_number", description="ASCIIExport sampling mode."
    )
    step_x: float | None = Field(default=None, gt=0, description="Sampling step along X.")
    step_y: float | None = Field(default=None, gt=0, description="Sampling step along Y.")
    step_z: float | None = Field(default=None, gt=0, description="Sampling step along Z.")
    point_file: str | None = Field(default=None, description="Optional point-list file.")
    subvolume: list[float] | None = Field(
        default=None, description="Optional subvolume xmin,xmax,ymin,ymax,zmin,zmax."
    )
    file_format: Literal["ascii", "csv"] = Field(default="ascii", description="Export file type.")
    csv_separator: str = Field(default=",", min_length=1, description="CSV separator.")

    @field_validator("quantity", mode="before")
    @classmethod
    def _normalize_quantity(cls, value: Any) -> Any:
        if isinstance(value, str):
            key = value.strip().lower()
            if key in _FIELD_QUANTITIES:
                return _FIELD_QUANTITIES[key]
        raise ValueError(
            "quantity must be one of: e-field, h-field, surface-current, "
            "current-density, power-flow, power-loss-density"
        )

    @model_validator(mode="after")
    def _check_subvolume(self) -> "ResultExportFieldInput":
        if self.subvolume is not None:
            if len(self.subvolume) != 6:
                raise ValueError(
                    "subvolume must contain xmin,xmax,ymin,ymax,zmin,zmax"
                )
            values = self.subvolume
            if not (
                values[0] < values[1]
                and values[2] < values[3]
                and values[4] < values[5]
            ):
                raise ValueError(
                    "subvolume min must be smaller than max on every axis"
                )
        return self


class ResultExportVoltageInput(ProjectInput):
    result_path: str = Field(min_length=1, description="Exact 0D/1D voltage result tree path.")
    output: str = Field(min_length=1, description="Output file path.")
    file_format: Literal["ascii", "csv"] = Field(default="ascii", description="Export file type.")


class ResultExportFarfieldInput(ProjectInput):
    kind: Literal["cut", "grid"] = Field(
        default="grid", description="Farfield export kind: cut or grid."
    )
    output: str = Field(min_length=1, description="Output file path.")
    result_path: str | None = Field(
        default=None,
        description="Exact Farfields tree path [required for kind='cut'].",
    )
    monitor: str | None = Field(
        default=None,
        description="Farfield monitor name under Farfields for grid export",
    )
    quantity: Literal["realized_gain", "gain", "directivity"] = Field(
        default="realized_gain", description="Plot quantity for grid export."
    )
    file_format: Literal["csv", "ffs"] = Field(
        default="csv", description="Grid export format: csv (ASCIIExport) or ffs (source file)."
    )

    @model_validator(mode="after")
    def _check_kind(self) -> "ResultExportFarfieldInput":
        if self.kind == "cut":
            if not self.result_path:
                raise ValueError(
                    "result_path is required for kind='cut' and must start with 'Farfields\\Farfield Cuts\\'"
                )
            normalized = self.result_path.replace("/", "\\")
            if not normalized.lower().startswith("farfields\\farfield cuts\\"):
                raise ValueError(
                    "result_path must point to a Farfield Cut node under 'Farfields\\Farfield Cuts\\'"
                )
        elif not self.result_path and not self.monitor:
            raise ValueError("grid export requires result_path or monitor")
        return self


class ResultClearInput(ProjectInput):
    pass


def _output_path(output: str, project_path: str | None = None) -> Path:
    target = Path(output).expanduser()
    if not target.is_absolute() and project_path:
        target = Path(project_path).expanduser().resolve().parent / target
    return target.resolve()


def _prepare_output(output: str, project_path: str | None = None) -> Path:
    target = _output_path(output, project_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    return target


def _write_json_file(path: str, payload: dict[str, Any]) -> Path:
    target = Path(path).expanduser()
    if target.suffix.lower() != ".json":
        raise ValueError("output must end with .json")
    target = target.resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    import json

    target.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return target


def ascii_export_vba(
    result_path: str,
    target: Path,
    *,
    mode: str = "FixedNumber",
    step_x: float | None = None,
    step_y: float | None = None,
    step_z: float | None = None,
    point_file: str | None = None,
    subvolume: list[float] | None = None,
    file_type: str = "ascii",
    csv_separator: str = ",",
) -> str:
    tree = vba_escape(result_path, "result_path")
    lines = [
        f'If Not SelectTreeItem("{tree}") Then',
        f'  Err.Raise vbObjectError + 1, , "ASCIIExport: tree item was not selected: {tree}"',
        "End If",
        "With ASCIIExport",
        "  .Reset",
        f'  .FileName "{vba_escape(str(target), "output")}"',
        f'  .Mode "{mode}"',
    ]
    if step_x is not None:
        lines.append(f'  .StepX "{vba_number(step_x, "step_x")}"')
    if step_y is not None:
        lines.append(f'  .StepY "{vba_number(step_y, "step_y")}"')
    if step_z is not None:
        lines.append(f'  .StepZ "{vba_number(step_z, "step_z")}"')
    if point_file:
        lines.append(f'  .SetPointFile "{vba_escape(point_file, "point_file")}"')
    if subvolume:
        values = ", ".join(
            f'"{vba_number(value, "subvolume")}"' for value in subvolume
        )
        lines.append(f"  .SetSubvolume {values}")
    lines.append(f'  .SetFileType "{file_type}"')
    if file_type == "csv":
        lines.append(f'  .SetCsvSeparator "{vba_escape(csv_separator, "csv_separator")}"')
    lines += ["  .Execute", "End With"]
    return "\n".join(lines)


def _infer_field_kind(result_path: str) -> str | None:
    lowered = result_path.lower()
    for token, kind in (
        ("surface current", "surface-current"),
        ("surface-current", "surface-current"),
        ("e-field", "e-field"),
        ("e field", "e-field"),
        ("h-field", "h-field"),
        ("h field", "h-field"),
        ("current density", "current-density"),
        ("current-density", "current-density"),
        ("power loss", "power-loss-density"),
        ("power-loss", "power-loss-density"),
        ("power flow", "power-flow"),
        ("power-flow", "power-flow"),
    ):
        if token in lowered:
            return kind
    return None


def _live_list_fields(args: ResultListFieldsInput, ctx: ToolContext) -> dict[str, Any]:
    lines = [
        "On Error Resume Next",
        "Dim q() As String",
        "Dim qd() As Integer",
        "Dim head As Long",
        "Dim tail As Long",
        "Dim printed As Long",
        "Dim cur As String",
        "Dim d As Integer",
        "Dim child As String",
        "Dim present As Boolean",
        "Const maxDepth = 4",
        "Const maxItems = 2000",
        "ReDim q(0 To 63)",
        "ReDim qd(0 To 63)",
        "head = 0",
        "tail = 0",
        "printed = 0",
        'q(tail) = "2D/3D Results"',
        "qd(tail) = 0",
        "tail = tail + 1",
        "Do While head < tail And printed < maxItems",
        "  cur = q(head)",
        "  d = qd(head)",
        "  head = head + 1",
        "  child = Resulttree.GetFirstChildName(cur)",
        "  present = True",
        "  If d = 0 Then",
        '    present = (child <> "") Or Resulttree.DoesTreeItemExist(cur)',
        "  End If",
        "  If present Then",
        '    Debug.Print CStr(d) & vbTab & cur',
        "    printed = printed + 1",
        "  End If",
        "  If present And d < maxDepth Then",
        '    Do While child <> "" And tail < maxItems',
        "      If tail > UBound(q) Then",
        "        ReDim Preserve q(0 To 2 * tail)",
        "        ReDim Preserve qd(0 To 2 * tail)",
        "      End If",
        "      q(tail) = child",
        "      qd(tail) = d + 1",
        "      tail = tail + 1",
        "      child = Resulttree.GetNextItemName(child)",
        "    Loop",
        "  End If",
        "Loop",
    ]
    rows = query_line(ctx, lines)
    paths: list[str] = []
    for row in rows:
        depth, sep, path = row.strip("\r").partition("\t")
        if not sep:
            continue
        try:
            level = int(depth)
        except ValueError:
            continue
        if level == 0:
            continue
        paths.append(path)
    leaves = [
        path
        for path in paths
        if not any(other.startswith(path + "\\") for other in paths)
    ]
    entries = [
        {
            "result_path": path,
            "result_type": None,
            "field_kind": _infer_field_kind(path),
            "backing_files": [],
        }
        for path in leaves
    ]
    return {
        "project_path": cst_core.abs_project_path(args.project_path),
        "module_type": args.module_type,
        "source": "live_tree_query",
        "count": len(entries),
        "results": entries,
    }


_TOUCHSTONE_RANGE_MAP = {"full": "Full", "limited": "Limited"}
_ASCII_MODE_MAP = {"fixed_number": "FixedNumber", "fixed_width": "FixedWidth"}
_FARFIELD_QUANTITY_MAP = {
    "realized_gain": "realized gain",
    "gain": "gain",
    "directivity": "directivity",
}


def _touchstone_vba(target: Path, args: ResultExportTouchstoneInput) -> str:
    lines = [
        "With TOUCHSTONE",
        "  .Reset",
        f"  .FileName ({vba_string_literal(str(target), 'output')})",
        f'  .Impedance ("{vba_number(args.impedance, "impedance")}")',
        f'  .ExportType ("{args.parameter_type}")',
        f'  .Format ("{args.file_format}")',
        f'  .FrequencyRange ("{_TOUCHSTONE_RANGE_MAP[args.frequency_range]}")',
    ]
    if args.frequency_range == "limited":
        lines += [
            f'  .Fmin ({vba_dimension(args.f_min, "f_min")})',
            f'  .Fmax ({vba_dimension(args.f_max, "f_max")})',
        ]
    lines += [
        f'  .Renormalize ("{vba_bool(args.renormalize)}")',
        f'  .UseARResults ("{vba_bool(args.use_ar_results)}")',
        f'  .SetNSamples ("{args.num_samples}")',
        "  .Write",
        "End With",
    ]
    return "\n".join(lines)


def _farfield_vba(
    args: ResultExportFarfieldInput, target: Path, tree: str
) -> str:
    escaped_tree = vba_escape(tree, "result_path")
    escaped_output = vba_escape(str(target), "output")
    if args.kind == "cut":
        return "\n".join(
            [
                f'SelectTreeItem "{escaped_tree}"',
                "With ASCIIExport",
                "  .Reset",
                f'  .FileName "{escaped_output}"',
                "  .Execute",
                "End With",
            ]
        )
    lines = [
        f'If Not SelectTreeItem("{escaped_tree}") Then',
        f'  Err.Raise vbObjectError + 1, , "Farfield tree item not found: {escaped_tree}"',
        "End If",
    ]
    if args.file_format == "ffs":
        lines += [
            "With FarfieldPlot",
            '  .Plottype ("3d")',
            "  .Plot",
            f'  .ASCIIExportAsSource ("{escaped_output}")',
            "End With",
        ]
    else:
        mode = _FARFIELD_QUANTITY_MAP[args.quantity]
        lines += [
            "With FarfieldPlot",
            '  .Plottype ("3d")',
            f'  .SetPlotMode ("{mode}")',
            "  .SetScaleLinear (False)",
            "  .Plot",
            "End With",
            "With ASCIIExport",
            "  .Reset",
            f'  .FileName ("{escaped_output}")',
            "  .Execute",
            "End With",
        ]
    return "\n".join(lines)


@tool(
    path=("result", "list", "subprojects"),
    description="List subprojects from a CST results project by explicit project_path.",
)
def result_list_subprojects(
    args: ResultListSubprojectsInput, ctx: ToolContext
) -> dict[str, Any]:
    return results_core.list_subprojects(
        args.project_path, allow_interactive=args.allow_interactive
    )


@tool(
    path=("result", "list", "runs"),
    description="List CST result run IDs from a project path.",
)
def result_list_runs(args: ResultListRunsInput, ctx: ToolContext) -> dict[str, Any]:
    return results_core.list_runs(
        args.project_path,
        result_path=args.result_path,
        module_type=args.module_type,
        allow_interactive=args.allow_interactive,
        subproject=args.subproject,
    )


@tool(
    path=("result", "list", "items"),
    description="List result tree items from a project path.",
)
def result_list_items(args: ResultListItemsInput, ctx: ToolContext) -> dict[str, Any]:
    return results_core.list_items(
        args.project_path,
        result_path=args.result_path,
        tree_filter=("0D/1D" if args.filter == "0d_1d" else args.filter),
        module_type=args.module_type,
        allow_interactive=args.allow_interactive,
        subproject=args.subproject,
    )


@tool(
    path=("result", "list", "sparams"),
    description="List regular-port and Floquet S/Y/Z parameter result paths with their available run ids.",
)
def result_list_sparams(
    args: ResultListSparamsInput, ctx: ToolContext
) -> dict[str, Any]:
    return results_core.list_sparams(
        args.project_path,
        module_type=args.module_type,
        allow_interactive=args.allow_interactive,
        subproject=args.subproject,
    )


@tool(
    path=("result", "list", "fields"),
    description="List 2D/3D field result nodes from a results project with their official result type, field quantity and backing files.",
)
def result_list_fields(
    args: ResultListFieldsInput, ctx: ToolContext
) -> dict[str, Any]:
    try:
        return results_core.list_fields(
            args.project_path,
            module_type=args.module_type,
            allow_interactive=args.allow_interactive,
            subproject=args.subproject,
        )
    except results_core.FieldResultsUnavailable:
        return _live_list_fields(args, ctx)


@tool(
    path=("result", "get", "1d"),
    description="Read a 0D/1D result item from a project path and return it as JSON.",
)
def result_get_1d(args: ResultGet1DInput, ctx: ToolContext) -> dict[str, Any]:
    return results_core.get_1d(
        args.project_path,
        args.result_path,
        run_id=args.run_id,
        module_type=args.module_type,
        load_impedances=args.load_impedances,
        allow_interactive=args.allow_interactive,
        subproject=args.subproject,
        max_points=args.max_points,
        output=args.output,
    )


@tool(
    path=("result", "get", "2d"),
    description="Export a 2D result item to JSON from a project path.",
)
def result_get_2d(args: ResultGet2DInput, ctx: ToolContext) -> dict[str, Any]:
    try:
        return results_core.get_2d(
            args.project_path,
            args.result_path,
            module_type=args.module_type,
            allow_interactive=args.allow_interactive,
            subproject=args.subproject,
            output=args.output,
        )
    except results_core.Result2DUnavailable:
        pass
    temp_csv = Path(tempfile.gettempdir()) / f"cst_result2d_{uuid.uuid4().hex}.csv"
    try:
        code = ascii_export_vba(
            args.result_path,
            temp_csv,
            mode="FixedNumber",
            file_type="csv",
            csv_separator=",",
        )
        executed = execute_now(ctx, args.project_path, code, validate=True)
        if not temp_csv.is_file():
            raise RuntimeError("CST did not produce the 2D ASCII export file")
        rows: list[list[Any]] = []
        for row in csv.reader(
            temp_csv.read_text(encoding="utf-8", errors="replace").splitlines()
        ):
            rows.append(
                [to_scaler(cell.strip()) if cell.strip() else None for cell in row]
            )
        payload: dict[str, Any] = {
            "project_path": cst_core.abs_project_path(args.project_path),
            "module_type": args.module_type,
            "result_path": args.result_path,
            "source": "live_ascii_export",
            "rows": rows,
            "row_count": len(rows),
        }
        if args.output:
            target = _write_json_file(args.output, payload)
            payload["output"] = str(target)
        payload["entrypoint"] = executed["entrypoint"]
        return payload
    finally:
        try:
            temp_csv.unlink(missing_ok=True)
        except OSError:
            pass


@tool(
    path=("result", "show-parameters"),
    description="Read the parameter combination for a result run ID.",
)
def result_show_parameters(
    args: ResultShowParametersInput, ctx: ToolContext
) -> dict[str, Any]:
    return results_core.show_parameters(
        args.project_path,
        args.run_id,
        module_type=args.module_type,
        allow_interactive=args.allow_interactive,
        subproject=args.subproject,
    )


@tool(
    path=("result", "export", "sparams"),
    description="Export one saved S-parameter curve to JSON by exact result_path or by response/excitation port selectors.",
)
def result_export_sparams(
    args: ResultExportSparamsInput, ctx: ToolContext
) -> dict[str, Any]:
    return results_core.export_sparams(
        args.project_path,
        args.output,
        run_id=args.run_id,
        result_path=args.result_path,
        response_port=args.response_port,
        excitation_port=args.excitation_port,
        module_type=args.module_type,
        allow_interactive=args.allow_interactive,
        subproject=args.subproject,
    )


@tool(
    path=("result", "export", "touchstone"),
    description="Export S/Y/Z parameters of an opened results project through CST's TOUCHSTONE export.",
)
def result_export_touchstone(
    args: ResultExportTouchstoneInput, ctx: ToolContext
) -> dict[str, Any]:
    target = _prepare_output(args.output, args.project_path)
    code = _touchstone_vba(target, args)
    executed = execute_now(ctx, args.project_path, code, validate=True)
    return {
        "project_path": cst_core.abs_project_path(args.project_path),
        "output": str(target),
        "impedance": args.impedance,
        "parameter_type": args.parameter_type,
        "file_format": args.file_format,
        "frequency_range": args.frequency_range,
        "entrypoint": executed["entrypoint"],
    }


@tool(
    path=("result", "export", "field"),
    description="Export an exact 2D/3D field result node through ASCIIExport; --quantity selects the field quantity.",
)
def result_export_field(
    args: ResultExportFieldInput, ctx: ToolContext
) -> dict[str, Any]:
    target = _prepare_output(args.output)
    code = ascii_export_vba(
        args.result_path,
        target,
        mode=_ASCII_MODE_MAP[args.mode],
        step_x=args.step_x,
        step_y=args.step_y,
        step_z=args.step_z,
        point_file=args.point_file,
        subvolume=args.subvolume,
        file_type=args.file_format,
        csv_separator=args.csv_separator,
    )
    executed = execute_now(ctx, args.project_path, code, validate=True)
    return {
        "project_path": cst_core.abs_project_path(args.project_path),
        "result_path": args.result_path,
        "output": str(target),
        "quantity": args.quantity,
        "file_format": args.file_format,
        "entrypoint": executed["entrypoint"],
    }


@tool(
    path=("result", "export", "voltage"),
    description="Export an existing voltage result by its exact full 0D/1D ResultTree path through ASCIIExport.",
)
def result_export_voltage(
    args: ResultExportVoltageInput, ctx: ToolContext
) -> dict[str, Any]:
    target = _prepare_output(args.output)
    code = ascii_export_vba(
        args.result_path,
        target,
        mode="FixedNumber",
        file_type=args.file_format,
        csv_separator=",",
    )
    executed = execute_now(ctx, args.project_path, code, validate=True)
    return {
        "project_path": cst_core.abs_project_path(args.project_path),
        "result_path": args.result_path,
        "output": str(target),
        "file_format": args.file_format,
        "entrypoint": executed["entrypoint"],
    }


@tool(
    path=("result", "export", "farfield"),
    description="Export farfield data; --kind selects cut or grid export.",
)
def result_export_farfield(
    args: ResultExportFarfieldInput, ctx: ToolContext
) -> dict[str, Any]:
    if args.kind == "cut":
        tree = str(args.result_path)
    else:
        if args.result_path:
            tree = args.result_path
        else:
            monitor = str(args.monitor)
            tree = (
                monitor
                if monitor.lower().startswith("farfields\\")
                else f"Farfields\\{monitor}"
            )
    target = _prepare_output(args.output)
    code = _farfield_vba(args, target, tree)
    executed = execute_now(ctx, args.project_path, code, validate=True)
    payload: dict[str, Any] = {
        "project_path": cst_core.abs_project_path(args.project_path),
        "kind": args.kind,
        "result_path": tree,
        "output": str(target),
        "entrypoint": executed["entrypoint"],
    }
    if args.kind == "grid":
        payload["quantity"] = args.quantity
        payload["file_format"] = args.file_format
    return payload


@tool(
    path=("result", "clear"),
    description="Delete simulation results from the current CST project.",
)
def result_clear(args: ResultClearInput, ctx: ToolContext) -> dict[str, Any]:
    executed = execute_now(ctx, args.project_path, "DeleteResults", validate=True)
    return {
        "project_path": cst_core.abs_project_path(args.project_path),
        "cleared": True,
        "entrypoint": executed["entrypoint"],
    }


__all__ = [
    "OfflineResultInput",
    "ResultClearInput",
    "ResultExportFarfieldInput",
    "ResultExportFieldInput",
    "ResultExportSparamsInput",
    "ResultExportTouchstoneInput",
    "ResultExportVoltageInput",
    "ResultGet1DInput",
    "ResultGet2DInput",
    "ResultListFieldsInput",
    "ResultListItemsInput",
    "ResultListRunsInput",
    "ResultListSparamsInput",
    "ResultListSubprojectsInput",
    "ResultShowParametersInput",
    "ascii_export_vba",
    "result_clear",
    "result_export_farfield",
    "result_export_field",
    "result_export_sparams",
    "result_export_touchstone",
    "result_export_voltage",
    "result_get_1d",
    "result_get_2d",
    "result_list_fields",
    "result_list_items",
    "result_list_runs",
    "result_list_sparams",
    "result_list_subprojects",
    "result_show_parameters",
]
