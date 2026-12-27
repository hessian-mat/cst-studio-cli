from __future__ import annotations

import json
import sys
import types
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from cst_studio_cli.engine.core import results as results_core
from cst_studio_cli.engine.tools.registry import ToolContext, get_tool
from cst_studio_cli.engine.vba import validate_vba_input


@dataclass
class FakeExecResult:
    label: str | None = None
    entrypoint: str = "fake"


class FakeExecutor:
    def __init__(self, query_rows: list[str] | None = None) -> None:
        self.history: list[tuple[str, str]] = []
        self.immediate: list[str] = []
        self.queries: list[str] = []
        self.query_rows = list(query_rows or [])

    def add_history(self, code: str, *, label=None, timeout=None, validate: bool = True):
        self.history.append((label or "", code))
        return FakeExecResult(label=label or "cst_cli_1", entrypoint="fake.add_history")

    def execute_now(self, code: str, **kwargs) -> FakeExecResult:
        self.immediate.append(code)
        return FakeExecResult(entrypoint="fake.execute_now")

    def query(self, code: str, **kwargs) -> list[str]:
        self.queries.append(code)
        return list(self.query_rows)


class FakeItem:
    def __init__(
        self,
        treepath: str,
        *,
        xdata: list[float] | None = None,
        ydata: list[Any] | None = None,
        run_id: int = 0,
        params: dict[str, Any] | None = None,
        result_type: str | None = None,
    ) -> None:
        self.treepath = treepath
        self.title = treepath.rsplit("\\", 1)[-1]
        self.xlabel = "Frequency"
        self.ylabel = "Magnitude"
        self.run_id = run_id
        self._xdata = xdata or [1.0, 2.0]
        self._ydata = ydata if ydata is not None else [0.5 + 0.25j, 1.0 + 0.0j]
        self._params = params or {"L": 10.0}
        self._result_type = result_type

    @property
    def length(self) -> int:
        return min(len(self._xdata), len(self._ydata))

    def get_xdata(self) -> list[float]:
        return list(self._xdata)

    def get_ydata(self) -> list[Any]:
        return list(self._ydata)

    def get_parameter_combination(self) -> dict[str, Any]:
        return dict(self._params)

    def get_result_type(self) -> str | None:
        return self._result_type

    def get_backing_files(self) -> list[str]:
        return ["result.rex"] if self._result_type else []


class FakeResult2D:
    title = "e-field"
    xlabel = "x"
    ylabel = "y"
    xunit = "mm"
    yunit = "mm"
    dataunit = "V/m"
    xmin = 0.0
    xmax = 1.0
    ymin = 0.0
    ymax = 2.0
    nx = 2
    ny = 2

    def get_xpositions(self) -> list[float]:
        return [0.0, 1.0]

    def get_ypositions(self) -> list[float]:
        return [0.0, 2.0]

    def get_data(self) -> list[list[float]]:
        return [[1.0, 2.0], [3.0, 4.0]]


class FakeModule:
    def __init__(self, items: list[str] | None = None) -> None:
        self.items = list(
            items
            if items is not None
            else [
                "1D Results\\S-Parameters\\S1,1",
                "1D Results\\Y Matrix\\Y1,1",
                "1D Results\\Z Matrix\\Z1,1",
                "1D Results\\Adaptive Meshing\\f=10\\S-Parameters\\S1,1",
                "1D Results\\Efficiencies\\Tot. Efficiency [1]",
                "2D/3D Results\\E-Field\\e-field (f=10) [1]",
            ]
        )
        self.runs = {
            "1D Results\\S-Parameters\\S1,1": [0, 1],
            "1D Results\\Y Matrix\\Y1,1": [0],
            "1D Results\\Z Matrix\\Z1,1": [0],
            "1D Results\\Adaptive Meshing\\f=10\\S-Parameters\\S1,1": [0],
            "1D Results\\Efficiencies\\Tot. Efficiency [1]": [0],
        }
        self.params = {0: {"L": 10.0}, 1: {"L": 12.5}}
        self.calls: list[tuple] = []
        self.has_2d = True

    def get_tree_items(self, filter: str | None = None) -> list[str]:
        self.calls.append(("get_tree_items", filter))
        if filter not in (None, "0D/1D"):
            raise ValueError("supported filter options for get_tree_items are: '0D/1D'.")
        return list(self.items)

    def get_run_ids(self, treepath: str) -> list[int]:
        self.calls.append(("get_run_ids", treepath))
        if treepath not in self.runs:
            raise ValueError(f"no runs for {treepath}")
        return list(self.runs[treepath])

    def get_all_run_ids(self) -> list[int]:
        self.calls.append(("get_all_run_ids",))
        values: set[int] = set()
        for runs in self.runs.values():
            values.update(runs)
        return sorted(values)

    def get_result_item(
        self, treepath: str, run_id: int = 0, load_impedances: bool = True
    ) -> FakeItem:
        self.calls.append(("get_result_item", treepath, run_id, load_impedances))
        if treepath not in self.runs:
            raise ValueError(f"result item not found: {treepath}")
        return FakeItem(treepath, run_id=run_id, params=self.params.get(run_id, {}))

    def get_parameter_combination(self, run_id: int) -> dict[str, Any]:
        self.calls.append(("get_parameter_combination", run_id))
        if run_id not in self.params:
            raise ValueError(f"no parameter combination for run {run_id}")
        return dict(self.params[run_id])

    def get_result2d_item(self, treepath: str) -> FakeResult2D:
        self.calls.append(("get_result2d_item", treepath))
        if not self.has_2d:
            raise AttributeError("get_result2d_item")
        return FakeResult2D()


class FakeProjectFile:
    last_path: str | None = None
    last_allow_interactive: bool | None = None
    module_3d = FakeModule()
    module_schematic = FakeModule(["1D Results\\Schematic\\V1"])

    def __init__(self, path: str, allow_interactive: bool = False) -> None:
        FakeProjectFile.last_path = path
        FakeProjectFile.last_allow_interactive = allow_interactive
        self.path = path
        self.loaded_subproject: str | None = None

    def list_subprojects(self) -> list[str]:
        return ["SubA", "SubB"]

    def load_subproject(self, sub: str) -> "FakeProjectFile":
        self.loaded_subproject = sub
        return self

    def get_3d(self) -> FakeModule:
        return self.module_3d

    def get_schematic(self) -> FakeModule:
        return self.module_schematic


def install_fake_results(monkeypatch, *, has_2d: bool = True, fields_supported: bool = False) -> None:
    module_3d = FakeModule()
    module_3d.has_2d = has_2d
    if not has_2d:
        module_3d.get_result2d_item = None  # type: ignore[assignment]
    if fields_supported:
        class FieldModule(FakeModule):
            def get_tree_items(self, filter: str | None = None) -> list[str]:
                if filter in ("2D/3D", "2D/3D recursive"):
                    return ["2D/3D Results\\E-Field\\e-field (f=10) [1]"]
                return super().get_tree_items(filter)

            def get_result_item(self, treepath: str, run_id: int = 0, load_impedances: bool = True):
                return FakeItem(treepath, result_type="Efield3D")

        module_3d = FieldModule()

    class ProjectFile(FakeProjectFile):
        pass

    ProjectFile.module_3d = module_3d
    cst_pkg = types.ModuleType("cst")
    cst_pkg.__path__ = []  # type: ignore[attr-defined]
    results_mod = types.ModuleType("cst.results")
    results_mod.ProjectFile = ProjectFile  # type: ignore[attr-defined]
    cst_pkg.results = results_mod  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "cst", cst_pkg)
    monkeypatch.setitem(sys.modules, "cst.results", results_mod)
    monkeypatch.setattr(
        results_core.install,
        "enable_cst_imports",
        lambda root=None: Path("/fake-cst-root"),
    )
    return module_3d


def run_tool(
    name: str,
    payload: dict,
    *,
    executor: FakeExecutor | None = None,
    project_path: str | None = None,
):
    tool_def = get_tool(name)
    args = tool_def.input_model.model_validate({"project_path": project_path or "demo.cst", **payload} if "project_path" not in payload else payload)
    ex = executor or FakeExecutor()
    ctx = ToolContext(executor=ex, project_path=project_path or "demo.cst")
    result = tool_def.handler(args, ctx)
    for code in ex.immediate:
        validate_vba_input(code)
    return result, ex


@pytest.fixture
def project_file(tmp_path: Path) -> str:
    path = tmp_path / "demo.cst"
    path.write_text("", encoding="utf-8")
    return str(path)


def test_result_list_subprojects_runs_items(monkeypatch, project_file: str) -> None:
    install_fake_results(monkeypatch)

    result, _ = run_tool(
        "result list subprojects",
        {},
        project_path=project_file,
    )
    assert result["count"] == 2
    assert result["subprojects"] == ["SubA", "SubB"]
    assert FakeProjectFile.last_path == str(Path(project_file).resolve())
    assert FakeProjectFile.last_allow_interactive is False

    result, _ = run_tool("result list runs", {"result_path": "1D Results\\S-Parameters\\S1,1"}, project_path=project_file)
    assert result["run_ids"] == [0, 1]
    assert result["count"] == 2

    result, _ = run_tool("result list runs", {}, project_path=project_file)
    assert result["run_ids"] == [0, 1]
    assert result["result_path"] is None

    result, _ = run_tool(
        "result list items",
        {"result_path": "1D Results\\S-Parameters", "filter": "0d_1d"},
        project_path=project_file,
    )
    assert result["count"] == 1
    assert result["items"] == ["1D Results\\S-Parameters\\S1,1"]
    assert result["filter"] == "0D/1D"

    result, _ = run_tool(
        "result list items",
        {"module_type": "schematic"},
        project_path=project_file,
    )
    assert result["module_type"] == "schematic"
    assert result["items"] == ["1D Results\\Schematic\\V1"]


def test_result_show_parameters_list_sparams(monkeypatch, project_file: str) -> None:
    module = install_fake_results(monkeypatch)
    result, _ = run_tool(
        "result show-parameters", {"run_id": 1}, project_path=project_file
    )
    assert result["run_id"] == 1
    assert result["parameters"] == {"L": 12.5}
    assert ("get_parameter_combination", 1) in module.calls

    result, _ = run_tool("result list sparams", {}, project_path=project_file)
    assert result["count"] == 4
    kinds = {entry["result_path"]: entry["kind"] for entry in result["results"]}
    assert kinds["1D Results\\S-Parameters\\S1,1"] == "S"
    assert kinds["1D Results\\Y Matrix\\Y1,1"] == "Y"
    assert kinds["1D Results\\Z Matrix\\Z1,1"] == "Z"
    assert kinds["1D Results\\Adaptive Meshing\\f=10\\S-Parameters\\S1,1"] == "S"
    assert all("run_ids" in entry for entry in result["results"])


def test_result_get_1d_and_export_sparams(monkeypatch, tmp_path: Path, project_file: str) -> None:
    install_fake_results(monkeypatch)
    result, _ = run_tool(
        "result get 1d",
        {"result_path": "1D Results\\S-Parameters\\S1,1", "run_id": 0},
        project_path=project_file,
    )
    assert result["result_path"] == "1D Results\\S-Parameters\\S1,1"
    assert result["xdata"] == [1.0, 2.0]
    assert result["ydata"] == [
        {"real": 0.5, "imag": 0.25},
        {"real": 1.0, "imag": 0.0},
    ]
    assert result["length"] == 2
    assert result["parameter_combination"] == {"L": 10.0}
    assert result["run_id"] == 0

    result, _ = run_tool(
        "result get 1d",
        {"result_path": "1D Results\\S-Parameters\\S1,1", "max_points": 1},
        project_path=project_file,
    )
    assert result["returned_points"] == 1
    assert result["truncated"] is True
    assert len(result["ydata"]) == 1

    result, _ = run_tool(
        "result get 1d",
        {"result_path": "1D Results\\S-Parameters\\S1,1", "max_points": 0},
        project_path=project_file,
    )
    assert len(result["ydata"]) == 2
    assert "truncated" not in result

    out = tmp_path / "curve.json"
    result, _ = run_tool(
        "result get 1d",
        {"result_path": "1D Results\\S-Parameters\\S1,1", "output": str(out)},
        project_path=project_file,
    )
    assert result["output"] == str(out.resolve())
    saved = json.loads(out.read_text(encoding="utf-8"))
    assert saved["ydata"][0] == {"real": 0.5, "imag": 0.25}

    with pytest.raises(ValidationError):
        run_tool(
            "result export sparams",
            {"output": str(tmp_path / "a.json")},
            project_path=project_file,
        )
    out2 = tmp_path / "s11.json"
    result, _ = run_tool(
        "result export sparams",
        {"output": str(out2), "response_port": 1, "excitation_port": 1},
        project_path=project_file,
    )
    assert result["result_path"] == "1D Results\\S-Parameters\\S1,1"
    assert result["point_count"] == 2
    assert json.loads(out2.read_text(encoding="utf-8"))["xdata"] == [1.0, 2.0]
    with pytest.raises(ValueError, match="end with .json"):
        run_tool(
            "result export sparams",
            {"output": str(tmp_path / "a.txt"), "result_path": "1D Results\\S-Parameters\\S1,1"},
            project_path=project_file,
        )


def test_result_get_2d_offline_and_live_fallback(
    monkeypatch, tmp_path: Path, project_file: str
) -> None:
    install_fake_results(monkeypatch, has_2d=True)
    result, _ = run_tool(
        "result get 2d",
        {"result_path": "2D/3D Results\\E-Field\\e-field (f=10) [1]"},
        project_path=project_file,
    )
    assert result["nx"] == 2 and result["ny"] == 2
    assert result["data"] == [[1.0, 2.0], [3.0, 4.0]]
    assert result["xpositions"] == [0.0, 1.0]
    out = tmp_path / "r2d.json"
    result, _ = run_tool(
        "result get 2d",
        {"result_path": "2D/3D Results\\E-Field\\e-field (f=10) [1]", "output": str(out)},
        project_path=project_file,
    )
    assert out.is_file()

    # Live fallback when the CST 2025 cst.results binding has no 2D API.
    install_fake_results(monkeypatch, has_2d=False)
    import re

    class CsvWriterExecutor(FakeExecutor):
        def execute_now(self, code: str, **kwargs) -> FakeExecResult:
            self.immediate.append(code)
            match = re.search(r'\.FileName "([^"]+)"', code)
            assert match
            Path(match.group(1)).write_text("x,y,val\n1,0,3.5\n2,0,4\n", encoding="utf-8")
            return FakeExecResult(entrypoint="fake.execute_now")

    executor = CsvWriterExecutor()
    result, _ = run_tool(
        "result get 2d",
        {"result_path": "2D/3D Results\\E-Field\\e-field (f=10) [1]"},
        executor=executor,
        project_path=project_file,
    )
    assert result["source"] == "live_ascii_export"
    assert result["row_count"] == 3
    assert result["rows"][1] == [1, 0, 3.5]
    assert result["entrypoint"] == "fake.execute_now"


def test_result_list_fields_offline_and_live(
    monkeypatch, project_file: str
) -> None:
    install_fake_results(monkeypatch, fields_supported=True)
    result, _ = run_tool("result list fields", {}, project_path=project_file)
    assert result["source"] == "cst.results"
    assert result["count"] == 1
    entry = result["results"][0]
    assert entry["result_type"] == "Efield3D"
    assert entry["field_kind"] == "e-field"
    assert entry["backing_files"] == ["result.rex"]

    # Live tree-query fallback (CST 2025 cst.results rejects 2D/3D filters).
    install_fake_results(monkeypatch, fields_supported=False)
    rows = [
        "0\t2D/3D Results",
        "1\t2D/3D Results\\E-Field",
        "2\t2D/3D Results\\E-Field\\e-field (f=10) [1]",
        "1\t2D/3D Results\\H-Field",
        "2\t2D/3D Results\\H-Field\\h-field (f=10) [1]",
    ]
    executor = FakeExecutor(query_rows=rows)
    result, _ = run_tool(
        "result list fields",
        {},
        executor=executor,
        project_path=project_file,
    )
    assert result["source"] == "live_tree_query"
    assert result["count"] == 2
    assert [entry["result_path"] for entry in result["results"]] == [
        "2D/3D Results\\E-Field\\e-field (f=10) [1]",
        "2D/3D Results\\H-Field\\h-field (f=10) [1]",
    ]
    assert result["results"][0]["field_kind"] == "e-field"
    assert result["results"][1]["field_kind"] == "h-field"
    assert "Resulttree.GetFirstChildName" in executor.queries[0]


def test_result_export_touchstone(tmp_path: Path) -> None:
    project_path = str(tmp_path / "proj" / "demo.cst")
    executor = FakeExecutor()
    result, ex = run_tool(
        "result export touchstone",
        {
            "output": "design.s2p",
            "impedance": 50,
            "parameter_type": "S",
            "file_format": "RI",
            "num_samples": 2,
        },
        executor=executor,
        project_path=project_path,
    )
    target = tmp_path / "proj" / "design.s2p"
    assert result["output"] == str(target.resolve())
    assert result["parameter_type"] == "S"
    assert result["impedance"] == 50.0
    code = ex.immediate[-1]
    assert "With TOUCHSTONE" in code
    assert f'.FileName ("{target.resolve()}")' in code
    assert '  .Impedance ("50")' in code
    assert '  .ExportType ("S")' in code
    assert '  .Format ("RI")' in code
    assert '  .FrequencyRange ("Full")' in code
    assert '  .Renormalize ("False")' in code
    assert '  .SetNSamples ("2")' in code
    assert "  .Write" in code
    assert ".Fmin" not in code

    result, ex = run_tool(
        "result export touchstone",
        {
            "output": "design_tl.s2p",
            "frequency_range": "limited",
            "f_min": 9.5,
            "f_max": 11.0,
            "num_samples": 21,
        },
        executor=executor,
        project_path=project_path,
    )
    assert result["frequency_range"] == "limited"
    code = ex.immediate[-1]
    assert '  .FrequencyRange ("Limited")' in code
    assert '  .Fmin ("9.5")' in code
    assert '  .Fmax ("11")' in code
    assert '  .SetNSamples ("21")' in code
    with pytest.raises(ValidationError):
        run_tool(
            "result export touchstone",
            {"output": "x.s2p", "frequency_range": "limited"},
            executor=executor,
            project_path=project_path,
        )
    with pytest.raises(ValidationError):
        run_tool(
            "result export touchstone",
            {
                "output": "x.s2p",
                "frequency_range": "limited",
                "f_min": 9.5,
                "f_max": 11.0,
            },
            executor=executor,
            project_path=project_path,
        )
    with pytest.raises(ValidationError):
        run_tool(
            "result export touchstone",
            {"output": "x.s2p", "frequency_range": "Bogus"},
            executor=executor,
            project_path=project_path,
        )


def test_result_export_field_voltage_clear(tmp_path: Path) -> None:
    out = tmp_path / "field.csv"
    executor = FakeExecutor()
    result, ex = run_tool(
        "result export field",
        {
            "result_path": "2D/3D Results\\E-Field\\e-field (f=10) [1]",
            "output": str(out),
            "quantity": "e_field",
            "mode": "fixed_width",
            "step_x": 1.5,
            "step_y": 2,
            "subvolume": [0, 10, 0, 5, 0, 2],
            "file_format": "csv",
            "csv_separator": ";",
        },
        executor=executor,
    )
    assert result["quantity"] == "e-field"
    assert result["file_format"] == "csv"
    code = ex.immediate[-1]
    assert 'SelectTreeItem("2D/3D Results\\E-Field\\e-field (f=10) [1]")' in code
    assert "With ASCIIExport" in code
    assert f'.FileName "{out.resolve()}"' in code
    assert '  .Mode "FixedWidth"' in code
    assert '  .StepX "1.5"' in code
    assert '  .StepY "2"' in code
    assert '  .SetSubvolume "0", "10", "0", "5", "0", "2"' in code
    assert '  .SetFileType "csv"' in code
    assert '  .SetCsvSeparator ";"' in code
    assert "  .Execute" in code

    with pytest.raises(ValidationError):
        run_tool("result export field", {"result_path": "x", "output": "y", "quantity": "bogus"}, executor=executor)
    with pytest.raises(ValidationError):
        run_tool(
            "result export field",
            {"result_path": "x", "output": "y", "quantity": "e-field", "subvolume": [0, 1, 0, 1, 0]},
            executor=executor,
        )

    out2 = tmp_path / "voltage.txt"
    result, ex = run_tool(
        "result export voltage",
        {"result_path": "1D Results\\Port signals\\Port1 Voltage", "output": str(out2)},
        executor=executor,
    )
    assert result["output"] == str(out2.resolve())
    code = ex.immediate[-1]
    assert 'SelectTreeItem("1D Results\\Port signals\\Port1 Voltage")' in code
    assert '  .Mode "FixedNumber"' in code
    assert '  .SetFileType "ascii"' in code

    result, ex = run_tool("result clear", {}, executor=executor)
    assert result["cleared"] is True
    assert ex.immediate[-1] == "DeleteResults"


def test_result_export_farfield(tmp_path: Path) -> None:
    executor = FakeExecutor()
    cut_path = "Farfields\\Farfield Cuts\\Excitation [1]\\Phi=0\\farfield (f=13)"
    out = tmp_path / "cut.json"
    result, ex = run_tool(
        "result export farfield",
        {"kind": "cut", "result_path": cut_path, "output": str(out)},
        executor=executor,
    )
    assert result["kind"] == "cut"
    code = ex.immediate[-1]
    assert f'SelectTreeItem "{cut_path}"' in code
    assert "With ASCIIExport" in code
    assert f'.FileName "{out.resolve()}"' in code

    out_grid = tmp_path / "grid.csv"
    result, ex = run_tool(
        "result export farfield",
        {
            "kind": "grid",
            "monitor": "farfield (f=3) [1]",
            "quantity": "gain",
            "file_format": "csv",
            "output": str(out_grid),
        },
        executor=executor,
    )
    assert result["result_path"] == "Farfields\\farfield (f=3) [1]"
    code = ex.immediate[-1]
    assert 'If Not SelectTreeItem("Farfields\\farfield (f=3) [1]") Then' in code
    assert '  .SetPlotMode ("gain")' in code
    assert "  .SetScaleLinear (False)" in code
    assert "  .Plot" in code
    assert "With ASCIIExport" in code

    out_ffs = tmp_path / "grid.ffs"
    result, ex = run_tool(
        "result export farfield",
        {
            "kind": "grid",
            "result_path": "Farfields\\farfield (f=3) [1]",
            "file_format": "ffs",
            "output": str(out_ffs),
        },
        executor=executor,
    )
    code = ex.immediate[-1]
    assert "With FarfieldPlot" in code
    assert "  .Plot" in code
    assert f'.ASCIIExportAsSource ("{out_ffs.resolve()}")' in code
    assert "ASCIIExport" not in code.replace("ASCIIExportAsSource", "")

    with pytest.raises(ValidationError):
        run_tool("result export farfield", {"kind": "cut", "output": "x"}, executor=executor)
    with pytest.raises(ValidationError):
        run_tool(
            "result export farfield",
            {"kind": "cut", "result_path": "Farfields\\farfield (f=3)", "output": "x"},
            executor=executor,
        )
    with pytest.raises(ValidationError):
        run_tool("result export farfield", {"kind": "grid", "output": "x"}, executor=executor)


def test_results_auto_enable_interactive_when_project_is_open(monkeypatch, tmp_path) -> None:
    path = tmp_path / "open.cst"
    path.write_text("", encoding="utf-8")

    class InteractiveOnlyProject(FakeProjectFile):
        def __init__(self, path: str, allow_interactive: bool = False) -> None:
            if not allow_interactive:
                raise RuntimeError(
                    "Project is opened in CST Studio Suite. "
                    "Consider using the setting 'allow_interactive=True' to open the project."
                )
            super().__init__(path, allow_interactive=allow_interactive)

    def install(project_cls) -> None:
        cst_pkg = types.ModuleType("cst")
        cst_pkg.__path__ = []  # type: ignore[attr-defined]
        results_mod = types.ModuleType("cst.results")
        results_mod.ProjectFile = project_cls  # type: ignore[attr-defined]
        cst_pkg.results = results_mod  # type: ignore[attr-defined]
        monkeypatch.setitem(sys.modules, "cst", cst_pkg)
        monkeypatch.setitem(sys.modules, "cst.results", results_mod)
        monkeypatch.setattr(
            results_core.install, "enable_cst_imports", lambda root=None: Path("/fake-cst-root")
        )

    install(InteractiveOnlyProject)

    result = results_core.list_subprojects(str(path))
    assert result["count"] == 2
    assert FakeProjectFile.last_allow_interactive is True

    class AlwaysLockedProject(FakeProjectFile):
        def __init__(self, path: str, allow_interactive: bool = False) -> None:
            raise RuntimeError(
                "Project is opened in CST Studio Suite. "
                "Consider using the setting 'allow_interactive=True' to open the project."
            )

    install(AlwaysLockedProject)
    with pytest.raises(RuntimeError, match="close the project in CST") as excinfo:
        results_core.list_subprojects(str(path))
    assert "also failed" in str(excinfo.value)

    class BrokenProject(FakeProjectFile):
        def __init__(self, path: str, allow_interactive: bool = False) -> None:
            raise RuntimeError("results file is corrupted")

    install(BrokenProject)
    with pytest.raises(RuntimeError, match="results file is corrupted") as excinfo:
        results_core.list_subprojects(str(path))
    assert "also failed" not in str(excinfo.value)
