from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from cst_studio_cli.engine.core import cst as cst_core
from cst_studio_cli.engine.tools.registry import ToolContext, get_tool
from cst_studio_cli.engine.vba import validate_vba_input


@dataclass
class FakeResult:
    label: str | None = None
    entrypoint: str = "fake"


class FakeExecutor:
    def __init__(self, query_rows: list[str] | None = None) -> None:
        self.history: list[tuple[str, str]] = []
        self.immediate: list[str] = []
        self.queries: list[str] = []
        self.query_rows = list(query_rows or [])

    def add_history(self, code: str, *, label=None, timeout=None, validate: bool = True) -> FakeResult:
        self.history.append((label or "", code))
        return FakeResult(label=label or "cst_cli_1", entrypoint="fake.add_history")

    def execute_now(self, code: str, **_kwargs) -> FakeResult:
        self.immediate.append(code)
        return FakeResult(entrypoint="fake.execute_now")

    def query(self, code: str, **_kwargs) -> list[str]:
        self.queries.append(code)
        return list(self.query_rows)


class FakeModeler:
    def __init__(self, items: list[str] | None = None) -> None:
        self.items = list(items or [])

    def get_tree_items(self) -> list[str]:
        return list(self.items)


class ToolProject:
    def __init__(self, path: str = "demo.cst", project_type: str = "MWS") -> None:
        self.path = path
        self.project_type = project_type
        self.saved: list[str | None] = []
        self.closed = False
        self.modeler = FakeModeler(
            ["Components\\antenna\\patch", "Components\\antenna\\sub\\gnd", "Ports\\P1"]
        )

    def filename(self) -> str:
        return self.path

    def save(self, target: str | None = None) -> None:
        self.saved.append(target)
        if target:
            Path(target).parent.mkdir(parents=True, exist_ok=True)
            Path(target).write_text("", encoding="utf-8")

    def close(self) -> None:
        self.closed = True

    def get_project_type(self) -> str:
        return self.project_type


class FakeEnvironment:
    def __init__(
        self,
        open_projects: list[str] | None = None,
        active: Any = None,
    ) -> None:
        self._open = list(open_projects or [])
        self._active = active
        self.opened: list[str] = []
        self.created: list[str] = []
        self._handles: dict[str, Any] = {}

    def list_open_projects(self) -> list[str]:
        return list(self._open)

    def active_project(self) -> Any:
        return self._active

    def open_project(self, path: str) -> Any:
        self.opened.append(path)
        self._open.append(path)
        project = ToolProject(path=path)
        self._handles[path] = project
        return project

    def get_open_project(self, path: str) -> Any:
        if path in self._handles:
            return self._handles[path]
        project = ToolProject(path=path)
        self._handles[path] = project
        return project

    def new_mws(self) -> ToolProject:
        self.created.append("mws")
        return ToolProject(project_type="MWS")

    def new_ems(self) -> ToolProject:
        self.created.append("ems")
        return ToolProject(project_type="EMS")


def run_tool(
    name: str,
    payload: dict,
    *,
    project: Any = None,
    environment: Any = None,
    executor: FakeExecutor | None = None,
    query_rows: list[str] | None = None,
):
    tool_def = get_tool(name)
    args = tool_def.input_model.model_validate(payload)
    ex = executor or FakeExecutor(query_rows=query_rows)
    ctx = ToolContext(project=project, executor=ex, environment=environment)
    result = tool_def.handler(args, ctx)
    for _, code in ex.history:
        validate_vba_input(code)
    return result, ex


BASE = {"project_path": "demo.cst"}


def test_project_units_frequency_bounding_box_postprocess() -> None:
    _, ex = run_tool("project units", BASE)
    assert ex.history[0][0] == "Define Units"
    assert ex.history[0][1] == (
        "With Units\n"
        '  .SetUnit "Length", "mm"\n'
        '  .SetUnit "Frequency", "GHz"\n'
        '  .SetUnit "Voltage", "V"\n'
        '  .SetUnit "Resistance", "Ohm"\n'
        '  .SetUnit "Inductance", "nH"\n'
        '  .SetUnit "Temperature", "degC"\n'
        '  .SetUnit "Time", "ns"\n'
        '  .SetUnit "Current", "A"\n'
        '  .SetUnit "Conductance", "S"\n'
        '  .SetUnit "Capacitance", "pF"\n'
        "End With"
    )

    _, ex = run_tool(
        "project frequency", {**BASE, "f_min": 2, "f_max": 10}
    )
    assert ex.history[0][0] == "define frequency range"
    assert ex.history[0][1] == 'Solver.FrequencyRange "2", "10"'
    with pytest.raises(ValidationError):
        run_tool("project frequency", {**BASE, "f_min": 10, "f_max": 10})
    with pytest.raises(ValidationError):
        run_tool("project frequency", {**BASE, "f_min": -1, "f_max": 10})

    _, ex = run_tool("project bounding-box", {**BASE, "enabled": False})
    assert ex.history[0][0] == "set bounding box"
    assert ex.history[0][1] == 'Plot.DrawBox "False"'

    _, ex = run_tool(
        "project postprocess",
        {**BASE, "operation": "vswr", "enabled": False},
    )
    assert ex.history[0][0] == "activate post process: VSWR"
    assert ex.history[0][1] == 'PostProcess1D.ActivateOperation "VSWR", "false"'
    with pytest.raises(ValidationError):
        run_tool("project postprocess", {**BASE, "operation": "0D Results"})
    with pytest.raises(ValidationError):
        run_tool("project units", {**BASE, "length": "MM"})


def test_project_rebuild_model() -> None:
    result, ex = run_tool(
        "project rebuild-model",
        {**BASE, "project_path": "/proj/demo.cst"},
        query_rows=["True"],
    )
    assert ex.queries == ["Debug.Print CStr(RebuildOnParametricChange(False, False))"]
    assert result["model_rebuilt"] is True
    assert result["full_rebuild"] is False
    assert result["results_policy"] == "delete_invalidated"

    result, ex = run_tool(
        "project rebuild-model",
        {**BASE, "full_rebuild": True},
        query_rows=["-1"],
    )
    assert ex.queries == ["Debug.Print CStr(Rebuild)"]
    assert result["results_policy"] == "delete_all"

    with pytest.raises(RuntimeError, match="did not return True"):
        run_tool("project rebuild-model", BASE, query_rows=["False"])
    with pytest.raises(RuntimeError, match="did not return True"):
        run_tool("project rebuild-model", BASE, query_rows=[])


def test_project_save_close_info_tree(tmp_path: Path) -> None:
    project_dir = tmp_path / "proj"
    project_path = str(project_dir / "demo.cst")
    expected = cst_core.abs_project_path(project_path)
    project = ToolProject(path=expected)

    result, _ = run_tool(
        "project save", {"project_path": project_path}, project=project
    )
    assert result == {"project_path": expected, "saved": True}
    assert project.saved == [None]

    output = str(tmp_path / "out" / "copy.cst")
    result, _ = run_tool(
        "project save",
        {"project_path": project_path, "output": output},
        project=project,
    )
    assert result["project_path"] == cst_core.abs_project_path(output)
    assert project.saved[-1] == cst_core.abs_project_path(output)

    wrong = ToolProject(path="/elsewhere/other.cst")
    with pytest.raises(RuntimeError, match="does not match"):
        run_tool("project save", {"project_path": project_path}, project=wrong)

    result, _ = run_tool(
        "project close",
        {"project_path": project_path, "save": True},
        project=project,
    )
    assert result == {"closed": True, "saved": True, "project_path": expected}
    assert project.closed is True
    assert project.saved[-1] is None

    env = FakeEnvironment(open_projects=[expected])
    info, _ = run_tool(
        "project info",
        {"project_path": project_path},
        project=project,
        environment=env,
    )
    assert info["current_project"] == expected
    assert info["project_type"] == "MWS"
    assert info["project_open"] is True
    assert info["open_projects"] == [expected]

    tree, _ = run_tool(
        "project tree",
        {"project_path": project_path, "path": "Components\\antenna"},
        project=project,
    )
    assert tree["count"] == 2
    assert tree["items"] == [
        "Components\\antenna\\patch",
        "Components\\antenna\\sub\\gnd",
    ]
    assert tree["project_path"] == expected

    # Resolve the project from the environment when ctx.project is absent.
    env2 = FakeEnvironment(open_projects=[expected], active=project)
    info, _ = run_tool(
        "project info", {"project_path": project_path}, environment=env2
    )
    assert info["current_project"] == expected


def test_project_create_open_list_verify_wait(tmp_path: Path) -> None:
    target = str(tmp_path / "newdir" / "demo.cst")
    env = FakeEnvironment()
    result, _ = run_tool(
        "project create",
        {"project_path": target, "project_type": "ems"},
        environment=env,
    )
    assert result == {
        "project_path": cst_core.abs_project_path(target),
        "project_type": "ems",
        "created": True,
    }
    assert env.created == ["ems"]
    with pytest.raises(ValidationError):
        run_tool("project create", {"project_path": target, "project_type": "bogus"})

    project_path = str(tmp_path / "demo.cst")
    Path(project_path).write_text("", encoding="utf-8")
    expected = cst_core.abs_project_path(project_path)
    env_open = FakeEnvironment(open_projects=[])
    result, _ = run_tool(
        "project open", {"project_path": project_path}, environment=env_open
    )
    assert result == {
        "project_path": expected,
        "opened": True,
        "already_open": False,
    }
    assert env_open.opened == [expected]

    result, _ = run_tool("project list", {}, environment=FakeEnvironment(["/a.cst", "/b.cst"]))
    assert result == {"count": 2, "projects": ["/a.cst", "/b.cst"]}

    result, _ = run_tool(
        "project verify",
        {"project_path": project_path},
        environment=FakeEnvironment([expected]),
    )
    assert result["verified"] is True
    with pytest.raises(RuntimeError, match="sole open project"):
        run_tool(
            "project verify",
            {"project_path": project_path},
            environment=FakeEnvironment([expected, "/other.cst"]),
        )

    result, _ = run_tool(
        "project wait-unlocked",
        {"project_path": project_path, "timeout_seconds": 0.05, "poll_interval_seconds": 0.01},
    )
    assert result["locked"] is False
    assert result["project_path"] == expected


def _fake_project_tree(root: Path, name: str = "demo") -> Path:
    root.mkdir(parents=True, exist_ok=True)
    project_path = root / f"{name}.cst"
    project_path.write_bytes(b"cst-bytes")
    companion = root / name
    (companion / "Model").mkdir(parents=True)
    (companion / "Model" / "prj.bin").write_bytes(b"model")
    return project_path


def test_project_backup_create_saves_open_project_then_archives(tmp_path: Path) -> None:
    project_path = _fake_project_tree(tmp_path / "work")
    companion = tmp_path / "work" / "demo"
    (companion / "Model" / "session.lok").write_text("lock", encoding="utf-8")
    project = ToolProject(path=cst_core.abs_project_path(str(project_path)))

    result, _ = run_tool(
        "project backup create",
        {"project_path": str(project_path), "label": "manual"},
        project=project,
    )
    assert project.saved == [None]
    assert result["saved_before_copy"] is True
    assert result["label"] == "manual"
    assert result["excluded"] == ["Model/session.lok"]
    assert Path(result["backup_path"]).is_file()

    (companion / "Model" / "session.lok").unlink()
    offline, _ = run_tool("project backup create", {"project_path": str(project_path)})
    assert offline["saved_before_copy"] is False
    assert Path(offline["backup_path"]).is_file()
    assert offline["backup_path"] != result["backup_path"]

    with pytest.raises(ValidationError):
        run_tool("project backup create", {"project_path": str(project_path), "label": "bad label!"})


def test_project_backup_restore_round_trip(tmp_path: Path) -> None:
    project_path = _fake_project_tree(tmp_path / "work")
    created, _ = run_tool("project backup create", {"project_path": str(project_path)})

    target = tmp_path / "restore" / "demo_copy.cst"
    restored, _ = run_tool(
        "project backup restore",
        {"project_path": str(target), "backup_path": created["backup_path"]},
    )
    assert restored["project_path"] == str(target)
    assert restored["overwritten"] is False
    assert target.read_bytes() == b"cst-bytes"
    assert (
        tmp_path / "restore" / "demo_copy" / "Model" / "prj.bin"
    ).read_bytes() == b"model"

    with pytest.raises(ValueError, match="--force"):
        run_tool(
            "project backup restore",
            {"project_path": str(target), "backup_path": created["backup_path"]},
        )
    forced, _ = run_tool(
        "project backup restore",
        {"project_path": str(target), "backup_path": created["backup_path"], "force": True},
    )
    assert forced["overwritten"] is True
