from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any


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


def test_session_tools(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(cst_core, "list_cst_processes", lambda: [])
    project_path = str(tmp_path / "demo.cst")
    Path(project_path).write_text("", encoding="utf-8")
    expected = cst_core.abs_project_path(project_path)

    env = FakeEnvironment(open_projects=[])
    result, _ = run_tool(
        "session attach", {"project_path": project_path}, environment=env
    )
    assert result["opened"] is True
    assert result["already_open"] is False
    assert result["inspection"]["connected"] is True
    assert result["inspection"]["project_open"] is True

    project = ToolProject(path=expected)
    result, _ = run_tool(
        "session detach",
        {"project_path": project_path, "save": False},
        project=project,
        environment=env,
    )
    assert result["closed"] is True
    assert result["saved"] is False
    assert result["unlock"]["locked"] is False
    assert result["project_path"] == expected
    assert project.closed is True

    project2 = ToolProject(path=expected)
    result, _ = run_tool(
        "session detach",
        {"project_path": project_path, "save": True, "wait_unlock": False},
        project=project2,
    )
    assert result == {
        "closed": True,
        "saved": True,
        "project_path": expected,
    }
    assert project2.saved == [None]

    status_env = FakeEnvironment(open_projects=[expected])
    result, _ = run_tool(
        "session status",
        {"project_path": project_path},
        environment=status_env,
    )
    assert result["connected"] is True
    assert result["project_open"] is True
    assert result["processes"] == []
