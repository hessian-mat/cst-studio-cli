from __future__ import annotations

import csv
import json
import re
import tempfile
import uuid
from pathlib import Path
from typing import Any, Literal

from pydantic import Field, model_validator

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


class ResultListInput(OfflineResultInput):
    result_path: str | None = Field(
        default=None,
        description=(
            "Optional result tree path prefix filter, e.g. '1D Results\\S-Parameters' "
            "or 'Farfields'."
        ),
    )
    type: Literal["curve", "field", "farfield"] | None = Field(
        default=None,
        description="Optional result type filter: curve (1D), field (2D/3D), farfield.",
    )


class ResultGetInput(OfflineResultInput):
    result_path: str = Field(
        min_length=1,
        description=(
            "Exact result tree path: '1D Results\\...' (curve), '2D/3D Results\\...' "
            "(field node) or 'Farfields\\...' (far-field monitor or cut)."
        ),
    )
    run_id: int = Field(default=0, ge=0, description="Result run ID for 1D curve items.")
    max_points: int | None = Field(
        default=None,
        ge=0,
        description="Cap the returned samples for 1D curve items (0 = all).",
    )
    quantity: Literal["realized_gain", "gain", "directivity"] | None = Field(
        default=None,
        description="Plot quantity for far-field monitors (default realized_gain).",
    )
    output: str | None = Field(
        default=None,
        description=(
            "Optional JSON output file path (.json); the file holds the standard "
            "{status, data} document."
        ),
    )

    @model_validator(mode="after")
    def _check_type(self) -> "ResultGetInput":
        path = _normalize_path(self.result_path)
        result_type = _classify(path)[1]
        is_monitor = result_type == "farfield" and len(path.split("\\")) == 2
        if result_type != "curve":
            if self.run_id != 0:
                raise ValueError("run_id only applies to 1D curve results")
            if self.max_points is not None:
                raise ValueError("max_points only applies to 1D curve results")
            if self.module_type != "3d" or self.subproject is not None:
                raise ValueError("module_type/subproject only apply to 1D curve results")
        if self.quantity is not None and not is_monitor:
            raise ValueError("quantity only applies to far-field monitors")
        return self


class ResultRunsInput(OfflineResultInput):
    result_path: str | None = Field(
        default=None,
        description=(
            "Optional result tree path to list run IDs for; omit for every run ID in "
            "the module."
        ),
    )
    run_id: int | None = Field(
        default=None,
        ge=0,
        description="Optional run ID to read the parameter combination for.",
    )


class ResultExportInput(ProjectInput):
    output: str = Field(min_length=1, description="Output file path.")
    result_path: str | None = Field(
        default=None,
        description="Exact result tree path; required unless file_format='touchstone'.",
    )
    file_format: Literal["csv", "ascii", "ffs", "touchstone"] = Field(
        default="csv",
        description=(
            "Export format: csv/ascii (CST ASCIIExport of the selected result node), "
            "ffs (far-field source file) or touchstone (S/Y/Z parameters)."
        ),
    )
    quantity: Literal["realized_gain", "gain", "directivity"] | None = Field(
        default=None,
        description="Plot quantity for far-field monitors (default realized_gain).",
    )
    mode: Literal["fixed_number", "fixed_width"] = Field(
        default="fixed_number", description="ASCIIExport sampling mode."
    )
    step_x: float | None = Field(
        default=None, gt=0,
        description="Sampling step along X.",
    )
    step_y: float | None = Field(
        default=None, gt=0,
        description="Sampling step along Y.",
    )
    step_z: float | None = Field(
        default=None, gt=0,
        description="Sampling step along Z.",
    )
    point_file: str | None = Field(default=None, description="Optional point-list file.")
    subvolume: list[float] | None = Field(
        default=None, description="Optional subvolume xmin,xmax,ymin,ymax,zmin,zmax."
    )
    impedance: float = Field(
        default=50.0, gt=0, description="Reference impedance in ohms (touchstone)."
    )
    parameter_type: Literal["S", "Y", "Z"] = Field(
        default="S", description="Parameter type (touchstone)."
    )
    touchstone_format: Literal["RI", "MA", "DB"] = Field(
        default="RI", description="Touchstone data format (touchstone)."
    )
    frequency_range: Literal["full", "limited"] = Field(
        default="full",
        description="Frequency range (touchstone): full, or limited (requires f_min/f_max).",
    )
    f_min: Dimension | None = Field(
        default=None, description="Lower frequency limit for frequency_range='limited'."
    )
    f_max: Dimension | None = Field(
        default=None, description="Upper frequency limit for frequency_range='limited'."
    )
    renormalize: bool = Field(
        default=False, description="Renormalize to the impedance (touchstone)."
    )
    use_ar_results: bool = Field(default=False, description="Use AR results (touchstone).")
    num_samples: int = Field(
        default=0, ge=0, description="Number of samples, 0 = all (touchstone)."
    )

    @model_validator(mode="after")
    def _check_subvolume(self) -> "ResultExportInput":
        if self.subvolume is not None:
            if len(self.subvolume) != 6:
                raise ValueError("subvolume must contain xmin,xmax,ymin,ymax,zmin,zmax")
            values = self.subvolume
            if not (
                values[0] < values[1]
                and values[2] < values[3]
                and values[4] < values[5]
            ):
                raise ValueError("subvolume min must be smaller than max on every axis")
        return self

    @model_validator(mode="after")
    def _check_frequency_range(self) -> "ResultExportInput":
        if self.frequency_range == "limited":
            if self.f_min is None or self.f_max is None:
                raise ValueError("frequency_range='limited' requires both f_min and f_max")
            if self.num_samples < 1:
                raise ValueError("frequency_range='limited' requires num_samples >= 1")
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

    @model_validator(mode="after")
    def _check_selection(self) -> "ResultExportInput":
        sampling_used = (
            self.mode != "fixed_number"
            or self.step_x is not None
            or self.step_y is not None
            or self.step_z is not None
            or self.point_file is not None
            or self.subvolume is not None
        )
        touchstone_used = (
            self.impedance != 50.0
            or self.parameter_type != "S"
            or self.touchstone_format != "RI"
            or self.frequency_range != "full"
            or self.f_min is not None
            or self.f_max is not None
            or self.renormalize
            or self.use_ar_results
            or self.num_samples != 0
        )
        if self.file_format == "touchstone":
            if self.result_path:
                raise ValueError("result_path is not used with file_format='touchstone'")
            if sampling_used or self.quantity is not None:
                raise ValueError(
                    "sampling options and quantity are not used with "
                    "file_format='touchstone'"
                )
            return self
        if not self.result_path:
            raise ValueError("result_path is required unless file_format='touchstone'")
        if touchstone_used:
            raise ValueError(
                "impedance/parameter_type/touchstone_format/frequency_range/f_min/f_max/"
                "renormalize/use_ar_results/num_samples require file_format='touchstone'"
            )
        path = _normalize_path(self.result_path)
        result_type = _classify(path)[1]
        is_monitor = result_type == "farfield" and len(path.split("\\")) == 2
        if self.file_format == "ffs" and not is_monitor:
            raise ValueError("file_format='ffs' is only valid for far-field monitor nodes")
        if self.file_format == "ascii" and is_monitor:
            raise ValueError("far-field monitors are exported as file_format='csv' or 'ffs'")
        if sampling_used and result_type == "farfield":
            raise ValueError("sampling options only apply to 2D/3D field and 1D result nodes")
        if self.quantity is not None and not (is_monitor and self.file_format == "csv"):
            raise ValueError(
                "quantity only applies to far-field monitor grid exports (file_format='csv')"
            )
        return self


class ResultClearInput(ProjectInput):
    pass


_TOUCHSTONE_RANGE_MAP = {"full": "Full", "limited": "Limited"}
_ASCII_MODE_MAP = {"fixed_number": "FixedNumber", "fixed_width": "FixedWidth"}
_FARFIELD_QUANTITY_MAP = {
    "realized_gain": "realized gain",
    "gain": "gain",
    "directivity": "directivity",
}
_FARFIELD_COLUMNS = [
    "theta_deg",
    "phi_deg",
    "abs_value_db",
    "abs_theta_db",
    "phase_theta_deg",
    "abs_phi_db",
    "phase_phi_deg",
    "axial_ratio_db",
]


def _normalize_path(result_path: str) -> str:
    path = result_path.strip()
    if path[:5].lower() == "2d/3d":
        path = path[:5] + path[5:].replace("/", "\\")
    else:
        path = path.replace("/", "\\")
    return path.strip("\\")


def _classify(result_path: str) -> tuple[str, str]:
    normalized = _normalize_path(result_path)
    parts = normalized.split("\\")
    head = parts[0].lower() if parts else ""
    if head == "farfields":
        return "farfields", "farfield"
    if head == "2d/3d results":
        if len(parts) > 1 and parts[1].lower() == "farfields":
            return "farfields", "farfield"
        return "2d3d", "field"
    if head == "1d results":
        return "1d", "curve"
    return head.replace(" ", "-") or "other", "curve"


_FIELD_DEFAULT_SAMPLES = 11
_TOUCHSTONE_SUFFIX_RE = re.compile(r"\.s\d+p$", re.IGNORECASE)


def _touchstone_base_path(target: Path) -> Path:
    if _TOUCHSTONE_SUFFIX_RE.search(target.name):
        return target.with_name(_TOUCHSTONE_SUFFIX_RE.sub("", target.name))
    return target


def _written_touchstone_path(base: Path, requested: Path) -> Path:
    matches = [
        p for p in base.parent.glob(base.name + ".s*p")
        if re.fullmatch(re.escape(base.name) + r"\.s\d+p", p.name, re.IGNORECASE)
    ]
    if matches:
        return max(matches, key=lambda p: p.stat().st_mtime)
    return requested


def _output_path(output: str, project_path: str | None = None) -> Path:
    target = Path(output).expanduser()
    if not target.is_absolute() and project_path:
        target = Path(project_path).expanduser().resolve().parent / target
    return target.resolve()


def _prepare_output(output: str, project_path: str | None = None) -> Path:
    target = _output_path(output, project_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    return target


def _json_output_path(output: str, project_path: str | None = None) -> Path:
    target = _output_path(output, project_path)
    if target.suffix.lower() != ".json":
        raise ValueError("output must end with .json")
    target.parent.mkdir(parents=True, exist_ok=True)
    return target


def _write_json_document(path: str | Path, payload: dict[str, Any]) -> Path:
    target = Path(path)
    document = {"status": "success", "data": payload}
    target.write_text(
        json.dumps(document, ensure_ascii=False, indent=2), encoding="utf-8"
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


def _infer_field_type(result_path: str) -> str | None:
    lowered = result_path.lower()
    for token, field_type in (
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
            return field_type
    return None


def _live_tree_query_lines() -> list[str]:
    return [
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
        'q(tail) = "Farfields"',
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


def _live_tree_entries(ctx: ToolContext) -> list[dict[str, Any]]:
    rows = query_line(ctx, _live_tree_query_lines())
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
    entries: list[dict[str, Any]] = []
    for path in leaves:
        _, result_type = _classify(path)
        entries.append(
            {
                "result_path": path,
                "type": result_type,
                "field_type": _infer_field_type(path) if result_type == "field" else None,
                "source": "live_tree_query",
            }
        )
    return entries


def _parse_numeric_table(text: str) -> tuple[list[str], list[list[Any]]]:
    header: list[str] = []
    rows: list[list[Any]] = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if set(stripped) <= {"-", " "}:
            continue
        tokens = next(csv.reader([stripped])) if "," in stripped else stripped.split()
        tokens = [token.strip() for token in tokens if token.strip() != ""]
        try:
            [float(token) for token in tokens]
        except ValueError:
            header.append(stripped)
            continue
        rows.append([to_scaler(token) for token in tokens])
    return header, rows


def _farfield_grid_vba(tree: str, target: Path, quantity: str) -> str:
    escaped_tree = vba_escape(tree, "result_path")
    escaped_output = vba_escape(str(target), "output")
    mode = _FARFIELD_QUANTITY_MAP[quantity]
    return "\n".join(
        [
            f'If Not SelectTreeItem("{escaped_tree}") Then',
            f'  Err.Raise vbObjectError + 1, , "Farfield tree item not found: {escaped_tree}"',
            "End If",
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
    )


def _farfield_source_vba(tree: str, target: Path) -> str:
    escaped_tree = vba_escape(tree, "result_path")
    escaped_output = vba_escape(str(target), "output")
    return "\n".join(
        [
            f'If Not SelectTreeItem("{escaped_tree}") Then',
            f'  Err.Raise vbObjectError + 1, , "Farfield tree item not found: {escaped_tree}"',
            "End If",
            "With FarfieldPlot",
            '  .Plottype ("3d")',
            "  .Plot",
            f'  .ASCIIExportAsSource ("{escaped_output}")',
            "End With",
        ]
    )


def _farfield_cut_vba(tree: str, target: Path) -> str:
    escaped_tree = vba_escape(tree, "result_path")
    escaped_output = vba_escape(str(target), "output")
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


def _touchstone_vba(target: Path, args: ResultExportInput) -> str:
    lines = [
        "With TOUCHSTONE",
        "  .Reset",
        f"  .FileName ({vba_string_literal(str(target), 'output')})",
        f'  .Impedance ("{vba_number(args.impedance, "impedance")}")',
        f'  .ExportType ("{args.parameter_type}")',
        f'  .Format ("{args.touchstone_format}")',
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


def _live_table_payload(
    args: ProjectInput, ctx: ToolContext, result_path: str, result_type: str
) -> dict[str, Any]:
    temp_csv = Path(tempfile.gettempdir()) / f"cst_result_{uuid.uuid4().hex}.csv"
    field_steps = (
        {"step_x": _FIELD_DEFAULT_SAMPLES, "step_y": _FIELD_DEFAULT_SAMPLES,
         "step_z": _FIELD_DEFAULT_SAMPLES}
        if result_type == "field" else {}
    )
    try:
        code = ascii_export_vba(
            result_path,
            temp_csv,
            mode="FixedNumber",
            file_type="csv",
            csv_separator=",",
            **field_steps,
        )
        executed = execute_now(ctx, args.project_path, code, validate=True)
        if not temp_csv.is_file():
            raise RuntimeError(f"CST did not produce an ASCII export for {result_path!r}")
        text = temp_csv.read_text(encoding="utf-8", errors="replace")
    finally:
        try:
            temp_csv.unlink(missing_ok=True)
        except OSError:
            pass
    header, rows = _parse_numeric_table(text)
    payload: dict[str, Any] = {
        "project_path": cst_core.abs_project_path(args.project_path),
        "type": result_type,
        "result_path": result_path,
        "source": "live_ascii_export",
        "rows": rows,
        "row_count": len(rows),
        "entrypoint": executed["entrypoint"],
    }
    if header:
        payload["header"] = header
    return payload


def _farfield_grid_payload(
    args: ResultGetInput, ctx: ToolContext, result_path: str
) -> dict[str, Any]:
    quantity = args.quantity or "realized_gain"
    temp_csv = Path(tempfile.gettempdir()) / f"cst_farfield_{uuid.uuid4().hex}.csv"
    try:
        code = _farfield_grid_vba(result_path, temp_csv, quantity)
        executed = execute_now(ctx, args.project_path, code, validate=True)
        if not temp_csv.is_file():
            raise RuntimeError(f"CST did not export far-field data for {result_path!r}")
        text = temp_csv.read_text(encoding="utf-8", errors="replace")
    finally:
        try:
            temp_csv.unlink(missing_ok=True)
        except OSError:
            pass
    header, rows = _parse_numeric_table(text)
    thetas = sorted({row[0] for row in rows if len(row) >= 8})
    phis = sorted({row[1] for row in rows if len(row) >= 8})
    payload: dict[str, Any] = {
        "project_path": cst_core.abs_project_path(args.project_path),
        "type": "farfield",
        "result_path": result_path,
        "source": "live_ascii_export",
        "quantity": quantity,
        "theta_deg": thetas,
        "phi_deg": phis,
        "columns": _FARFIELD_COLUMNS,
        "rows": rows,
        "row_count": len(rows),
        "entrypoint": executed["entrypoint"],
    }
    if header:
        payload["header"] = header
    return payload


@tool(
    path=("result", "list"),
    description=(
        "List result tree items: 1D results read from the project file, plus 2D/3D "
        "field and far-field nodes from the live CST result tree when the project is open."
    ),
)
def result_list(args: ResultListInput, ctx: ToolContext) -> dict[str, Any]:
    one_d = results_core.list_items(
        args.project_path,
        module_type=args.module_type,
        subproject=args.subproject,
        run_ids=True,
    )
    entries: list[dict[str, Any]] = []
    for item in one_d["items"]:
        path = item["result_path"]
        _, result_type = _classify(path)
        entries.append(
            {
                "result_path": path,
                "type": result_type,
                "field_type": None,
                "run_ids": item.get("run_ids", []),
                "source": "cst.results",
            }
        )
    live_error: str | None = None
    try:
        entries.extend(_live_tree_entries(ctx))
    except Exception as exc:  # noqa: BLE001 - live tree query needs an open project
        live_error = str(exc)
    seen: set[str] = set()
    merged: list[dict[str, Any]] = []
    for entry in entries:
        path = entry["result_path"]
        if path in seen:
            continue
        seen.add(path)
        merged.append(entry)
    prefix = _normalize_path(args.result_path) if args.result_path else ""
    if prefix:
        merged = [
            entry
            for entry in merged
            if entry["result_path"] == prefix
            or entry["result_path"].startswith(prefix + "\\")
        ]
    if args.type:
        merged = [entry for entry in merged if entry["type"] == args.type]
    merged.sort(key=lambda entry: entry["result_path"])
    payload: dict[str, Any] = {
        "project_path": cst_core.abs_project_path(args.project_path),
        "result_path": args.result_path,
        "type": args.type,
        "count": len(merged),
        "items": merged,
    }
    if live_error:
        payload["live_tree_error"] = live_error
    return payload


@tool(
    path=("result", "get"),
    description=(
        "Read one result item: 1D curves from the project file, 2D/3D field nodes and "
        "far-field monitors through the live CST modeler."
    ),
)
def result_get(args: ResultGetInput, ctx: ToolContext) -> dict[str, Any]:
    path = _normalize_path(args.result_path)
    _, result_type = _classify(path)
    if result_type == "curve":
        payload = results_core.get_1d(
            args.project_path,
            path,
            run_id=args.run_id,
            module_type=args.module_type,
            subproject=args.subproject,
            max_points=args.max_points,
        )
        payload["type"] = "curve"
    elif result_type == "farfield" and path.count("\\") == 1:
        payload = _farfield_grid_payload(args, ctx, path)
    else:
        payload = _live_table_payload(args, ctx, path, result_type)
    if args.output:
        target = _json_output_path(args.output, args.project_path)
        payload["output"] = str(target)
        _write_json_document(target, payload)
    return payload


@tool(
    path=("result", "export"),
    description=(
        "Export a result item through CST's exporters: csv/ascii (ASCIIExport of the "
        "selected node), ffs (far-field source file) or touchstone (S/Y/Z parameters)."
    ),
)
def result_export(args: ResultExportInput, ctx: ToolContext) -> dict[str, Any]:
    target = _prepare_output(args.output, args.project_path)
    if args.file_format == "touchstone":
        base = _touchstone_base_path(target)
        code = _touchstone_vba(base, args)
        executed = execute_now(ctx, args.project_path, code, validate=True)
        actual = _written_touchstone_path(base, target)
        return {
            "project_path": cst_core.abs_project_path(args.project_path),
            "file_format": "touchstone",
            "output": str(actual),
            "impedance": args.impedance,
            "parameter_type": args.parameter_type,
            "touchstone_format": args.touchstone_format,
            "frequency_range": args.frequency_range,
            "entrypoint": executed["entrypoint"],
        }
    path = _normalize_path(str(args.result_path))
    _, result_type = _classify(path)
    if result_type == "farfield":
        is_monitor = path.count("\\") == 1
        if args.file_format == "ffs":
            code = _farfield_source_vba(path, target)
        elif is_monitor:
            code = _farfield_grid_vba(path, target, args.quantity or "realized_gain")
        else:
            code = _farfield_cut_vba(path, target)
        executed = execute_now(ctx, args.project_path, code, validate=True)
        payload: dict[str, Any] = {
            "project_path": cst_core.abs_project_path(args.project_path),
            "file_format": args.file_format,
            "type": result_type,
            "result_path": path,
            "output": str(target),
            "entrypoint": executed["entrypoint"],
        }
        if is_monitor and args.file_format == "csv":
            payload["quantity"] = args.quantity or "realized_gain"
        return payload
    file_type = "csv" if args.file_format == "csv" else "ascii"
    step_x, step_y, step_z = args.step_x, args.step_y, args.step_z
    if result_type == "field":
        default = _FIELD_DEFAULT_SAMPLES if args.mode == "fixed_number" else 1.0
        step_x = default if step_x is None else step_x
        step_y = default if step_y is None else step_y
        step_z = default if step_z is None else step_z
    code = ascii_export_vba(
        path,
        target,
        mode=_ASCII_MODE_MAP[args.mode],
        step_x=step_x,
        step_y=step_y,
        step_z=step_z,
        point_file=args.point_file,
        subvolume=args.subvolume,
        file_type=file_type,
    )
    executed = execute_now(ctx, args.project_path, code, validate=True)
    return {
        "project_path": cst_core.abs_project_path(args.project_path),
        "file_format": args.file_format,
        "type": result_type,
        "result_path": path,
        "output": str(target),
        "entrypoint": executed["entrypoint"],
    }


@tool(
    path=("result", "runs"),
    description=(
        "List result run IDs and subprojects of a project; with --run-id also return "
        "that run's parameter combination."
    ),
)
def result_runs(args: ResultRunsInput, ctx: ToolContext) -> dict[str, Any]:
    runs = results_core.list_runs(
        args.project_path,
        result_path=args.result_path,
        module_type=args.module_type,
        subproject=args.subproject,
    )
    subprojects = results_core.list_subprojects(args.project_path)
    payload: dict[str, Any] = {
        "project_path": runs["project_path"],
        "module_type": runs["module_type"],
        "result_path": args.result_path,
        "count": runs["count"],
        "run_ids": runs["run_ids"],
        "subprojects": subprojects["subprojects"],
    }
    if args.run_id is not None:
        params = results_core.show_parameters(
            args.project_path,
            args.run_id,
            module_type=args.module_type,
            subproject=args.subproject,
        )
        payload["run_id"] = args.run_id
        payload["parameters"] = params["parameters"]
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
    "ResultExportInput",
    "ResultGetInput",
    "ResultListInput",
    "ResultRunsInput",
    "ascii_export_vba",
    "result_clear",
    "result_export",
    "result_get",
    "result_list",
    "result_runs",
]
