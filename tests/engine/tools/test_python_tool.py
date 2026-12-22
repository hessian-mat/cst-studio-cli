from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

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


def test_python_tool(tmp_path) -> None:
    project = ToolProject(path="/proj/demo.cst")
    code = (
        "result = {'x': 1}\n"
        "print('hi')\n"
        "import sys\n"
        "print('warn', file=sys.stderr)\n"
        "y = 5\n"
    )
    result, _ = run_tool("python", {"code": code}, project=project)
    assert result["result"] == {"x": 1}
    assert result["stdout"] == "hi\n"
    assert result["stderr"] == "warn\n"
    assert result["variables"] == {"y": 5}
    assert isinstance(result["cst_imports_enabled"], bool)

    result, _ = run_tool(
        "python", {"code": "result = project.filename()"}, project=project
    )
    assert result["result"] == "/proj/demo.cst"
    assert "project" not in result["variables"]

    p = tmp_path / "x"
    result, _ = run_tool(
        "python",
        {
            "code": (
                "from pathlib import Path\n"
                f"result = {{'p': Path({str(p)!r})}}\n"
                "z = (1, 2)"
            )
        },
    )
    assert result["result"] == {"p": str(p)}
    assert result["variables"] == {"z": [1, 2]}

    with pytest.raises(RuntimeError, match="SystemExit"):
        run_tool("python", {"code": "raise SystemExit(3)"})
    with pytest.raises(RuntimeError, match="SyntaxError"):
        run_tool("python", {"code": "def broken(:\n    pass"})
    with pytest.raises(RuntimeError, match="ValueError: boom"):
        run_tool("python", {"code": "raise ValueError('boom')"})


def test_python_tool_attaches_project_path(monkeypatch, tmp_path) -> None:
    from cst_studio_cli.engine.core import cst as cst_core

    project_path = str(tmp_path / "demo.cst")
    project = ToolProject(path=project_path)
    calls: list[tuple[str, object]] = []

    def fake_attach(path, environment=None):
        calls.append((path, environment))
        return project

    monkeypatch.setattr(cst_core, "attach_project", fake_attach)
    result, _ = run_tool(
        "python",
        {"code": "result = project.filename()", "project_path": project_path},
    )
    assert result["result"] == project_path
    assert calls == [(project_path, None)]
