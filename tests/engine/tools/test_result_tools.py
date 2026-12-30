from __future__ import annotations

import json
import re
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
    def __init__(
        self,
        query_rows: list[str] | None = None,
        query_error: Exception | None = None,
    ) -> None:
        self.history: list[tuple[str, str]] = []
        self.immediate: list[str] = []
        self.queries: list[str] = []
        self.query_rows = list(query_rows or [])
        self.query_error = query_error

    def add_history(self, code: str, *, label=None, timeout=None, validate: bool = True):
        self.history.append((label or "", code))
        return FakeExecResult(label=label or "cst_cli_1", entrypoint="fake.add_history")

    def execute_now(self, code: str, **kwargs) -> FakeExecResult:
        self.immediate.append(code)
        return FakeExecResult(entrypoint="fake.execute_now")

    def query(self, code: str, **kwargs) -> list[str]:
        self.queries.append(code)
        if self.query_error is not None:
            raise self.query_error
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
    ) -> None:
        self.treepath = treepath
        self.title = treepath.rsplit("\\", 1)[-1]
        self.xlabel = "Frequency"
        self.ylabel = "Magnitude"
        self.run_id = run_id
        self._xdata = xdata or [1.0, 2.0]
        self._ydata = ydata if ydata is not None else [0.5 + 0.25j, 1.0 + 0.0j]
        self._params = params or {"L": 10.0}

    @property
    def length(self) -> int:
        return min(len(self._xdata), len(self._ydata))

    def get_xdata(self) -> list[float]:
        return list(self._xdata)

    def get_ydata(self) -> list[Any]:
        return list(self._ydata)

    def get_parameter_combination(self) -> dict[str, Any]:
        return dict(self._params)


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
            ]
        )
        self.runs = {
            "1D Results\\S-Parameters\\S1,1": [0, 1],
            "1D Results\\Y Matrix\\Y1,1": [0],
            "1D Results\\Z Matrix\\Z1,1": [0],
            "1D Results\\Adaptive Meshing\\f=10\\S-Parameters\\S1,1": [0],
            "1D Results\\Efficiencies\\Tot. Efficiency [1]": [0],
            "1D Results\\Schematic\\V1": [0],
        }
        self.params = {0: {"L": 10.0}, 1: {"L": 12.5}}
        self.calls: list[tuple] = []

    def get_tree_items(self) -> list[str]:
        self.calls.append(("get_tree_items",))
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


def install_fake_results(monkeypatch) -> FakeModule:
    module_3d = FakeModule()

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
    args = tool_def.input_model.model_validate(
        {"project_path": project_path or "demo.cst", **payload}
        if "project_path" not in payload
        else payload
    )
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


class CsvWriterExecutor(FakeExecutor):
    """Writes ``content`` to the file named by the generated VBA ``.FileName``."""

    def __init__(self, content: str) -> None:
        super().__init__()
        self.content = content

    def execute_now(self, code: str, **kwargs) -> FakeExecResult:
        self.immediate.append(code)
        match = re.search(r'\.FileName\s*\(?"([^"]+)"', code)
        assert match
        Path(match.group(1)).write_text(self.content, encoding="utf-8")
        return FakeExecResult(entrypoint="fake.execute_now")


FARFIELD_CSV = (
    "Theta [deg.]  Phi   [deg.]  Abs(Grlz)[dBi   ]   Abs(Theta)[dBi   ]  "
    "Phase(Theta)[deg.]  Abs(Phi  )[dBi   ]  Phase(Phi  )[deg.]  Ax.Ratio[dB    ]\n"
    "------------------------------------------------------------------------------------------------------------------------------------------------------\n"
    "   0.000   0.000   7.449e+00   7.449e+00   247.224   -6.759e+01   104.012   4.000e+01\n"
    "   0.000   180.000   7.300e+00   7.300e+00   246.000   -6.700e+01   100.000   3.900e+01\n"
    "   5.000   0.000   7.331e+00   7.331e+00   246.903   -6.766e+01   104.520   4.000e+01\n"
)


def test_result_list_merges_curves_and_live_tree(monkeypatch, project_file: str) -> None:
    install_fake_results(monkeypatch)
    rows = [
        "0\t2D/3D Results",
        "1\t2D/3D Results\\E-Field",
        "2\t2D/3D Results\\E-Field\\e-field (f=10) [1]",
        "1\t2D/3D Results\\H-Field",
        "2\t2D/3D Results\\H-Field\\h-field (f=10) [1]",
        "0\tFarfields",
        "1\tFarfields\\farfield (f=4.2) [1]",
    ]
    executor = FakeExecutor(query_rows=rows)
    result, _ = run_tool("result list", {}, executor=executor, project_path=project_file)
    assert result["count"] == 8  # 5 curve + 2 field + 1 farfield
    by_path = {item["result_path"]: item for item in result["items"]}
    s11 = by_path["1D Results\\S-Parameters\\S1,1"]
    assert s11["type"] == "curve"
    assert s11["source"] == "cst.results"
    assert s11["run_ids"] == [0, 1]
    assert "branch" not in s11
    efield = by_path["2D/3D Results\\E-Field\\e-field (f=10) [1]"]
    assert efield["type"] == "field"
    assert efield["field_type"] == "e-field"
    assert efield["source"] == "live_tree_query"
    assert "run_ids" not in efield
    farfield = by_path["Farfields\\farfield (f=4.2) [1]"]
    assert farfield["type"] == "farfield"
    assert farfield["field_type"] is None
    assert farfield["source"] == "live_tree_query"
    assert "run_ids" not in farfield
    assert "live_tree_error" not in result
    query = executor.queries[0]
    assert "Resulttree.GetFirstChildName" in query
    assert '"2D/3D Results"' in query
    assert '"Farfields"' in query


def test_result_list_filters_and_live_error(monkeypatch, project_file: str) -> None:
    install_fake_results(monkeypatch)
    rows = ["0\tFarfields", "1\tFarfields\\farfield (f=4.2) [1]"]
    result, _ = run_tool(
        "result list",
        {"result_path": "Farfields"},
        executor=FakeExecutor(query_rows=rows),
        project_path=project_file,
    )
    assert [item["result_path"] for item in result["items"]] == [
        "Farfields\\farfield (f=4.2) [1]"
    ]

    result, _ = run_tool(
        "result list",
        {"result_path": "1D Results\\S-Parameters"},
        executor=FakeExecutor(query_rows=[]),
        project_path=project_file,
    )
    assert [item["result_path"] for item in result["items"]] == [
        "1D Results\\S-Parameters\\S1,1"
    ]

    result, _ = run_tool(
        "result list",
        {"type": "field"},
        executor=FakeExecutor(query_rows=rows),
        project_path=project_file,
    )
    assert result["count"] == 0

    result, _ = run_tool(
        "result list",
        {"type": "curve"},
        executor=FakeExecutor(query_rows=[]),
        project_path=project_file,
    )
    assert result["count"] == 5
    by_path = {item["result_path"]: item for item in result["items"]}
    assert by_path["1D Results\\S-Parameters\\S1,1"]["run_ids"] == [0, 1]
    assert by_path["1D Results\\Y Matrix\\Y1,1"]["run_ids"] == [0]

    # A failing live tree query (project not open in CST) keeps the 1D items and says why.
    failing = FakeExecutor(
        query_error=RuntimeError("expected project is not open in CST: demo.cst")
    )
    result, _ = run_tool("result list", {}, executor=failing, project_path=project_file)
    assert result["count"] == 5
    assert "expected project is not open in CST" in result["live_tree_error"]

    result, _ = run_tool(
        "result list",
        {"module_type": "schematic"},
        executor=FakeExecutor(query_rows=[]),
        project_path=project_file,
    )
    assert [item["result_path"] for item in result["items"]] == [
        "1D Results\\Schematic\\V1"
    ]


def test_result_runs_and_parameters(monkeypatch, project_file: str) -> None:
    module = install_fake_results(monkeypatch)
    result, _ = run_tool("result runs", {}, project_path=project_file)
    assert result["run_ids"] == [0, 1]
    assert result["count"] == 2
    assert result["subprojects"] == ["SubA", "SubB"]
    assert result["result_path"] is None

    result, _ = run_tool(
        "result runs",
        {"result_path": "1D Results\\S-Parameters\\S1,1"},
        project_path=project_file,
    )
    assert result["run_ids"] == [0, 1]

    result, _ = run_tool("result runs", {"run_id": 1}, project_path=project_file)
    assert result["run_id"] == 1
    assert result["parameters"] == {"L": 12.5}
    assert ("get_parameter_combination", 1) in module.calls


def test_result_get_curve(monkeypatch, tmp_path: Path, project_file: str) -> None:
    install_fake_results(monkeypatch)
    result, _ = run_tool(
        "result get",
        {"result_path": "1D Results\\S-Parameters\\S1,1", "run_id": 0},
        project_path=project_file,
    )
    assert result["type"] == "curve"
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
        "result get",
        {"result_path": "1D Results\\S-Parameters\\S1,1", "max_points": 1},
        project_path=project_file,
    )
    assert result["returned_points"] == 1
    assert result["truncated"] is True
    assert len(result["ydata"]) == 1

    result, _ = run_tool(
        "result get",
        {"result_path": "1D Results\\S-Parameters\\S1,1", "max_points": 0},
        project_path=project_file,
    )
    assert len(result["ydata"]) == 2
    assert "truncated" not in result

    out = tmp_path / "curve.json"
    result, _ = run_tool(
        "result get",
        {"result_path": "1D Results\\S-Parameters\\S1,1", "output": str(out)},
        project_path=project_file,
    )
    assert result["output"] == str(out.resolve())

    # A relative --output resolves against the project directory.
    result, _ = run_tool(
        "result get",
        {"result_path": "1D Results\\S-Parameters\\S1,1", "output": "rel_curve.json"},
        project_path=project_file,
    )
    assert result["output"] == str((tmp_path / "rel_curve.json").resolve())
    assert (tmp_path / "rel_curve.json").is_file()
    saved = json.loads(out.read_text(encoding="utf-8"))
    assert saved["status"] == "success"
    assert saved["data"]["type"] == "curve"
    assert saved["data"]["ydata"][0] == {"real": 0.5, "imag": 0.25}

    with pytest.raises(ValueError, match="end with .json"):
        run_tool(
            "result get",
            {"result_path": "1D Results\\S-Parameters\\S1,1", "output": str(tmp_path / "a.txt")},
            project_path=project_file,
        )

    result, _ = run_tool(
        "result get",
        {"module_type": "schematic", "result_path": "1D Results\\Schematic\\V1"},
        project_path=project_file,
    )
    assert result["type"] == "curve"
    assert result["result_path"] == "1D Results\\Schematic\\V1"


def test_result_get_scalar_value(monkeypatch, project_file: str) -> None:
    module = install_fake_results(monkeypatch)
    original = module.get_result_item

    def get_result_item(treepath, run_id=0, load_impedances=True):
        if treepath == "1D Results\\Mode Frequencies\\Mode 1":
            item = FakeItem(treepath, run_id=run_id, params={"L": 10.0})
            item.get_xdata = lambda: []
            item.get_ydata = lambda: 21.198555655958224
            return item
        return original(treepath, run_id, load_impedances)

    module.get_result_item = get_result_item
    result, _ = run_tool(
        "result get",
        {"result_path": "1D Results\\Mode Frequencies\\Mode 1", "run_id": 1},
        project_path=project_file,
    )
    assert result["xdata"] == []
    assert result["ydata"] == [21.198555655958224]
    assert result["length"] == 1


def test_result_get_field_table(monkeypatch, tmp_path: Path, project_file: str) -> None:
    install_fake_results(monkeypatch)
    executor = CsvWriterExecutor("x,y,val\n1,0,3.5\n2,0,4\n")
    out = tmp_path / "field.json"
    result, _ = run_tool(
        "result get",
        {
            "result_path": "2D/3D Results\\E-Field\\e-field (f=10) [1]",
            "output": str(out),
        },
        executor=executor,
        project_path=project_file,
    )
    assert result["type"] == "field"
    assert result["source"] == "live_ascii_export"
    assert result["row_count"] == 2
    assert result["rows"] == [[1, 0, 3.5], [2, 0, 4]]
    assert result["header"] == ["x,y,val"]
    assert result["entrypoint"] == "fake.execute_now"
    assert out.is_file()
    saved = json.loads(out.read_text(encoding="utf-8"))
    assert saved["status"] == "success"
    assert saved["data"]["rows"][0] == [1, 0, 3.5]
    code = executor.immediate[-1]
    assert "SelectTreeItem" in code
    assert "ASCIIExport" in code
    assert "2D/3D Results\\E-Field\\e-field (f=10) [1]" in code


def test_result_get_farfield_grid(monkeypatch, project_file: str) -> None:
    install_fake_results(monkeypatch)
    executor = CsvWriterExecutor(FARFIELD_CSV)
    result, _ = run_tool(
        "result get",
        {"result_path": "Farfields\\farfield (f=4.2) [1]", "quantity": "gain"},
        executor=executor,
        project_path=project_file,
    )
    assert result["type"] == "farfield"
    assert result["quantity"] == "gain"
    assert result["source"] == "live_ascii_export"
    assert result["theta_deg"] == [0.0, 5.0]
    assert result["phi_deg"] == [0.0, 180.0]
    assert result["columns"] == [
        "theta_deg",
        "phi_deg",
        "abs_value_db",
        "abs_theta_db",
        "phase_theta_deg",
        "abs_phi_db",
        "phase_phi_deg",
        "axial_ratio_db",
    ]
    assert result["row_count"] == 3
    assert result["rows"][0][0] == 0.0
    assert result["rows"][2][0] == 5.0
    assert len(result["header"]) == 1
    code = executor.immediate[-1]
    assert "FarfieldPlot" in code
    assert '.SetPlotMode ("gain")' in code
    assert "ASCIIExport" in code


def test_result_get_farfield_cut_node(monkeypatch, project_file: str) -> None:
    install_fake_results(monkeypatch)
    executor = CsvWriterExecutor("Theta  Abs(Grlz)\n 0.0 7.4\n 5.0 7.2\n")
    result, _ = run_tool(
        "result get",
        {"result_path": "Farfields\\Farfield Cuts\\Excitation [1]\\Phi=0\\farfield (f=13)"},
        executor=executor,
        project_path=project_file,
    )
    assert result["type"] == "farfield"
    assert result["source"] == "live_ascii_export"
    assert result["row_count"] == 2
    assert result["rows"][0] == [0, 7.4]
    code = executor.immediate[-1]
    assert "FarfieldPlot" not in code
    assert "ASCIIExport" in code
    assert "Farfield Cuts" in code


def test_result_export_touchstone(tmp_path: Path) -> None:
    project_path = str(tmp_path / "proj" / "demo.cst")
    executor = FakeExecutor()
    target = tmp_path / "proj" / "design.s2p"
    result, ex = run_tool(
        "result export",
        {
            "output": "design.s2p",
            "file_format": "touchstone",
            "impedance": 50,
            "parameter_type": "S",
            "touchstone_format": "RI",
            "num_samples": 2,
        },
        executor=executor,
        project_path=project_path,
    )
    assert result["output"] == str(target.resolve())
    assert result["file_format"] == "touchstone"
    assert result["parameter_type"] == "S"
    assert result["impedance"] == 50.0
    code = ex.immediate[-1]
    assert "With TOUCHSTONE" in code
    assert f'.FileName ("{target.with_suffix("").resolve()}")' in code
    assert '  .Impedance ("50")' in code
    assert '  .ExportType ("S")' in code
    assert '  .Format ("RI")' in code
    assert '  .FrequencyRange ("Full")' in code
    assert '  .Renormalize ("False")' in code
    assert '  .SetNSamples ("2")' in code
    assert "  .Write" in code
    assert ".Fmin" not in code

    result, ex = run_tool(
        "result export",
        {
            "output": str(tmp_path / "proj" / "design_tl.s2p"),
            "file_format": "touchstone",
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
            "result export",
            {"output": "x.s2p", "file_format": "touchstone", "frequency_range": "limited"},
            executor=executor,
            project_path=project_path,
        )
    with pytest.raises(ValidationError):
        run_tool(
            "result export",
            {
                "output": "x.s2p",
                "file_format": "touchstone",
                "frequency_range": "limited",
                "f_min": 9.5,
                "f_max": 11.0,
            },
            executor=executor,
            project_path=project_path,
        )
    with pytest.raises(ValidationError):
        run_tool(
            "result export",
            {"output": "x.s2p", "file_format": "touchstone", "frequency_range": "Bogus"},
            executor=executor,
            project_path=project_path,
        )
    with pytest.raises(ValidationError):
        run_tool(
            "result export",
            {
                "output": "x.s2p",
                "file_format": "touchstone",
                "result_path": "1D Results\\S-Parameters\\S1,1",
            },
            executor=executor,
            project_path=project_path,
        )


def test_result_export_ascii_nodes(tmp_path: Path) -> None:
    executor = FakeExecutor()
    out = tmp_path / "field.csv"
    result, ex = run_tool(
        "result export",
        {
            "result_path": "2D/3D Results\\E-Field\\e-field (f=10) [1]",
            "output": str(out),
            "file_format": "csv",
            "mode": "fixed_width",
            "step_x": 1.5,
            "step_y": 2,
            "subvolume": [0, 10, 0, 5, 0, 2],
        },
        executor=executor,
    )
    assert result["file_format"] == "csv"
    assert result["type"] == "field"
    code = ex.immediate[-1]
    assert 'SelectTreeItem("2D/3D Results\\E-Field\\e-field (f=10) [1]")' in code
    assert "With ASCIIExport" in code
    assert f'.FileName "{out.resolve()}"' in code
    assert '  .Mode "FixedWidth"' in code
    assert '  .StepX "1.5"' in code
    assert '  .StepY "2"' in code
    assert '  .SetSubvolume "0", "10", "0", "5", "0", "2"' in code
    assert '  .SetFileType "csv"' in code
    assert '  .SetCsvSeparator ","' in code
    assert "  .Execute" in code

    out2 = tmp_path / "voltage.txt"
    result, ex = run_tool(
        "result export",
        {
            "result_path": "1D Results\\Port signals\\Port1 Voltage",
            "output": str(out2),
            "file_format": "ascii",
        },
        executor=executor,
    )
    assert result["output"] == str(out2.resolve())
    code = ex.immediate[-1]
    assert 'SelectTreeItem("1D Results\\Port signals\\Port1 Voltage")' in code
    assert '  .Mode "FixedNumber"' in code
    assert '  .SetFileType "ascii"' in code

    with pytest.raises(ValidationError):
        run_tool(
            "result export",
            {"result_path": "x", "output": "y", "subvolume": [0, 1, 0, 1, 0]},
            executor=executor,
        )
    with pytest.raises(ValidationError):
        run_tool(
            "result export",
            {"result_path": "2D/3D Results\\E-Field\\e", "output": "y", "file_format": "ffs"},
            executor=executor,
        )
    with pytest.raises(ValidationError):
        run_tool(
            "result export",
            {"result_path": "2D/3D Results\\E-Field\\e", "output": "y", "quantity": "gain"},
            executor=executor,
        )
    with pytest.raises(ValidationError):
        run_tool("result export", {"output": "y"}, executor=executor)


def test_result_export_farfield(tmp_path: Path) -> None:
    executor = FakeExecutor()
    cut_path = "Farfields\\Farfield Cuts\\Excitation [1]\\Phi=0\\farfield (f=13)"
    out = tmp_path / "cut.csv"
    result, ex = run_tool(
        "result export",
        {"result_path": cut_path, "output": str(out)},
        executor=executor,
    )
    assert result["type"] == "farfield"
    code = ex.immediate[-1]
    assert f'SelectTreeItem "{cut_path}"' in code
    assert "With ASCIIExport" in code
    assert f'.FileName "{out.resolve()}"' in code

    out_grid = tmp_path / "grid.csv"
    result, ex = run_tool(
        "result export",
        {
            "result_path": "Farfields\\farfield (f=3) [1]",
            "quantity": "gain",
            "file_format": "csv",
            "output": str(out_grid),
        },
        executor=executor,
    )
    assert result["result_path"] == "Farfields\\farfield (f=3) [1]"
    assert result["quantity"] == "gain"
    code = ex.immediate[-1]
    assert 'If Not SelectTreeItem("Farfields\\farfield (f=3) [1]") Then' in code
    assert '  .SetPlotMode ("gain")' in code
    assert "  .SetScaleLinear (False)" in code
    assert "  .Plot" in code
    assert "With ASCIIExport" in code

    out_ffs = tmp_path / "grid.ffs"
    result, ex = run_tool(
        "result export",
        {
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
        run_tool(
            "result export",
            {
                "result_path": "Farfields\\farfield (f=3) [1]",
                "file_format": "ascii",
                "output": "x.txt",
            },
            executor=executor,
        )
    with pytest.raises(ValidationError):
        run_tool(
            "result export",
            {
                "result_path": "Farfields\\Farfield Cuts\\Excitation [1]\\Phi=0\\farfield (f=13)",
                "file_format": "ffs",
                "output": "x.ffs",
            },
            executor=executor,
        )


def test_result_option_validation(monkeypatch, project_file: str) -> None:
    install_fake_results(monkeypatch)
    # result get: options only apply to their result type
    with pytest.raises(ValidationError):
        run_tool(
            "result get",
            {"result_path": "1D Results\\S-Parameters\\S1,1", "quantity": "gain"},
            project_path=project_file,
        )
    with pytest.raises(ValidationError):
        run_tool(
            "result get",
            {"result_path": "Farfields\\farfield (f=4.2) [1]", "max_points": 5},
            project_path=project_file,
        )
    with pytest.raises(ValidationError):
        run_tool(
            "result get",
            {"result_path": "Farfields\\farfield (f=4.2) [1]", "run_id": 1},
            project_path=project_file,
        )
    with pytest.raises(ValidationError):
        run_tool(
            "result get",
            {
                "result_path": "2D/3D Results\\E-Field\\e-field (f=10) [1]",
                "module_type": "schematic",
            },
            project_path=project_file,
        )

    # result export: touchstone / sampling / quantity groups are mutually exclusive
    executor = FakeExecutor()
    with pytest.raises(ValidationError):
        run_tool(
            "result export",
            {"file_format": "touchstone", "output": "x.s2p", "step_x": 1.0},
            executor=executor,
            project_path=project_file,
        )
    with pytest.raises(ValidationError):
        run_tool(
            "result export",
            {
                "result_path": "2D/3D Results\\E-Field\\e-field (f=10) [1]",
                "output": "x.csv",
                "impedance": 75,
            },
            executor=executor,
            project_path=project_file,
        )
    with pytest.raises(ValidationError):
        run_tool(
            "result export",
            {
                "result_path": "Farfields\\farfield (f=4.2) [1]",
                "output": "x.csv",
                "step_x": 1.0,
            },
            executor=executor,
            project_path=project_file,
        )
    with pytest.raises(ValidationError):
        run_tool(
            "result export",
            {
                "result_path": "Farfields\\farfield (f=4.2) [1]",
                "file_format": "ffs",
                "output": "x.ffs",
                "quantity": "gain",
            },
            executor=executor,
            project_path=project_file,
        )
    with pytest.raises(ValidationError):
        run_tool(
            "result export",
            {
                "result_path": "Farfields\\Farfield Cuts\\Excitation [1]\\Phi=0\\farfield (f=13)",
                "output": "x.csv",
                "quantity": "gain",
            },
            executor=executor,
            project_path=project_file,
        )


def test_result_clear() -> None:
    executor = FakeExecutor()
    result, ex = run_tool("result clear", {}, executor=executor)
    assert result["cleared"] is True
    assert ex.immediate[-1] == "DeleteResults"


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
