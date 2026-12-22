from __future__ import annotations

import pytest

from cst_studio_cli.engine.core import cst as cst_core
from cst_studio_cli.engine.tools.registry import ToolContext


class FakeProject:
    pass


def test_require_project_attaches_once_from_project_path(monkeypatch) -> None:
    calls: list[tuple[str, object]] = []
    project = FakeProject()

    def fake_attach(path: str, environment=None):
        calls.append((path, environment))
        return project

    monkeypatch.setattr(cst_core, "attach_project", fake_attach)
    ctx = ToolContext(project_path="demo.cst")
    assert ctx.require_project() is project
    assert ctx.require_project("other.cst") is project
    assert calls == [("demo.cst", None)]
    assert ctx.project is project


def test_require_project_prefers_explicit_path(monkeypatch) -> None:
    calls: list[str] = []
    project = FakeProject()

    def fake_attach(path: str, environment=None):
        calls.append(path)
        return project

    monkeypatch.setattr(cst_core, "attach_project", fake_attach)
    ctx = ToolContext()
    assert ctx.require_project("given.cst") is project
    assert calls == ["given.cst"]


def test_require_executor_uses_lazy_project(monkeypatch) -> None:
    project = FakeProject()
    monkeypatch.setattr(
        cst_core, "attach_project", lambda path, environment=None: project
    )
    ctx = ToolContext(project_path="demo.cst")
    executor = ctx.require_executor()
    assert executor is ctx.require_executor()
    assert executor._project is project
    assert ctx.project is project


def test_missing_project_path_still_raises() -> None:
    with pytest.raises(RuntimeError, match="no CST project"):
        ToolContext().require_project()
    with pytest.raises(RuntimeError, match="no CST project"):
        ToolContext().require_executor()


def test_require_executor_caches_for_injected_project() -> None:
    project = FakeProject()
    ctx = ToolContext(project=project)
    executor = ctx.require_executor()
    assert executor is ctx.require_executor()
    assert executor._project is project
    with pytest.raises(RuntimeError):
        ToolContext().require_executor()
