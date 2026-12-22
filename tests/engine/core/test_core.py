from __future__ import annotations

import sys
import types
from pathlib import Path

import pytest

from cst_studio_cli.engine.core import cst as cst_core
from cst_studio_cli.engine.core import install


class FakeProject:
    def __init__(self, path: str = "demo.cst", project_type: str = "MWS") -> None:
        self.path = path
        self.project_type = project_type
        self.saved: list[str | None] = []
        self.closed = False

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


class FakeModeler:
    def __init__(self, items: list[str] | None = None) -> None:
        self.items = items or []

    def get_tree_items(self) -> list[str]:
        return list(self.items)


class FakeEnvironment:
    def __init__(
        self,
        pid: int = 123,
        open_projects: list[str] | None = None,
        active: FakeProject | None = None,
    ) -> None:
        self._pid = pid
        self._open = list(open_projects or [])
        self._active = active
        self.opened: list[str] = []
        self.created: list[str] = []
        self._handles: dict[str, FakeProject] = {}

    def pid(self) -> int:
        return self._pid

    def list_open_projects(self) -> list[str]:
        return list(self._open)

    def active_project(self) -> FakeProject | None:
        return self._active

    def get_open_project(self, path: str) -> FakeProject:
        if path in self._handles:
            return self._handles[path]
        project = FakeProject(path=path)
        self._handles[path] = project
        return project

    def open_project(self, path: str) -> FakeProject:
        self.opened.append(path)
        self._open.append(path)
        project = FakeProject(path=path)
        self._handles[path] = project
        return project

    def new_mws(self) -> FakeProject:
        self.created.append("mws")
        return FakeProject(project_type="MWS")

    def new_ems(self) -> FakeProject:
        self.created.append("ems")
        return FakeProject(project_type="EMS")


def _install_fake_interface(
    monkeypatch,
    *,
    running: list[int],
    open_projects: list[str] | None = None,
) -> None:
    class FakeDE:
        def __init__(self, pid: int, options: list[str] | None = None) -> None:
            self._pid = pid
            self.options = options or []
            self.open_projects_list = list(open_projects or [])

        def pid(self) -> int:
            return self._pid

        def list_open_projects(self) -> list[str]:
            return list(self.open_projects_list)

    class DesignEnvironment:
        @staticmethod
        def connect(pid: int) -> FakeDE:
            if pid == 999:
                raise RuntimeError("bad pid")
            return FakeDE(pid)

        @staticmethod
        def new(options: list[str] | None = None) -> FakeDE:
            return FakeDE(4242, options)

    interface = types.ModuleType("cst.interface")
    interface.DesignEnvironment = DesignEnvironment  # type: ignore[attr-defined]
    interface.running_design_environments = lambda: list(running)  # type: ignore[attr-defined]
    cst_pkg = types.ModuleType("cst")
    cst_pkg.__path__ = []  # type: ignore[attr-defined]
    cst_pkg.interface = interface  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "cst", cst_pkg)
    monkeypatch.setitem(sys.modules, "cst.interface", interface)


def _install_factory_interface(monkeypatch, *, running: list[int]) -> dict:
    state = {"new_called": False, "connected_pids": [], "new_mws_called": False}

    class FactoryProject:
        def __init__(self) -> None:
            self.saved: list[str] = []

        def save(self, target: str | None = None) -> None:
            if target:
                self.saved.append(target)
                Path(target).parent.mkdir(parents=True, exist_ok=True)
                Path(target).write_text("", encoding="utf-8")

    class FakeDE:
        def __init__(self, pid: int) -> None:
            self._pid = pid

        def pid(self) -> int:
            return self._pid

        def new_mws(self) -> FactoryProject:
            state["new_mws_called"] = True
            return FactoryProject()

    class DesignEnvironment:
        @staticmethod
        def connect(pid: int) -> FakeDE:
            state["connected_pids"].append(pid)
            return FakeDE(pid)

        @staticmethod
        def new() -> FakeDE:
            state["new_called"] = True
            return FakeDE(9001)

    interface = types.ModuleType("cst.interface")
    interface.DesignEnvironment = DesignEnvironment  # type: ignore[attr-defined]
    interface.running_design_environments = lambda: list(running)  # type: ignore[attr-defined]
    cst_pkg = types.ModuleType("cst")
    cst_pkg.__path__ = []  # type: ignore[attr-defined]
    cst_pkg.interface = interface  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "cst", cst_pkg)
    monkeypatch.setitem(sys.modules, "cst.interface", interface)
    return state


def test_interface_enables_cst_imports_when_missing(monkeypatch) -> None:
    monkeypatch.setitem(sys.modules, "cst", None)
    monkeypatch.setitem(sys.modules, "cst.interface", None)
    calls = []

    def fake_enable(root=None):
        calls.append(root)
        interface = types.ModuleType("cst.interface")
        cst_pkg = types.ModuleType("cst")
        cst_pkg.__path__ = []  # type: ignore[attr-defined]
        cst_pkg.interface = interface  # type: ignore[attr-defined]
        monkeypatch.setitem(sys.modules, "cst", cst_pkg)
        monkeypatch.setitem(sys.modules, "cst.interface", interface)
        return Path("/fake")

    monkeypatch.setattr(install, "enable_cst_imports", fake_enable)
    returned = cst_core._interface()
    assert calls == [None]
    assert returned is sys.modules["cst.interface"]


def test_lock_files_and_wait_unlocked(tmp_path: Path) -> None:
    project = tmp_path / "demo.cst"
    project.write_text("", encoding="utf-8")
    companion = tmp_path / "demo"
    companion.mkdir()
    assert cst_core.find_lock_files(str(project)) == []

    lock = companion / "sub" / "x.lok"
    lock.parent.mkdir()
    lock.write_text("", encoding="utf-8")
    assert cst_core.find_lock_files(str(project)) == [lock]
    with pytest.raises(TimeoutError):
        cst_core.wait_project_unlocked(
            str(project), timeout_seconds=0.05, poll_interval_seconds=0.01
        )
    lock.unlink()
    result = cst_core.wait_project_unlocked(
        str(project), timeout_seconds=0.05, poll_interval_seconds=0.01
    )
    assert result["locked"] is False
    assert result["lock_files"] == []
    assert result["waited_seconds"] >= 0
    with pytest.raises(ValueError):
        cst_core.wait_project_unlocked(str(project), poll_interval_seconds=0)


def test_connect_launch_and_missing_interface(monkeypatch) -> None:
    _install_fake_interface(
        monkeypatch, running=[111, 222], open_projects=["/p/a.cst"]
    )
    info = cst_core.connect_design_environment()
    assert info["pid"] == 111
    assert info["connected"] is True
    assert info["open_projects"] == ["/p/a.cst"]

    info = cst_core.connect_design_environment(pid=222)
    assert info["pid"] == 222

    launched = cst_core.launch_design_environment(["-foo"])
    assert launched["pid"] == 4242
    assert launched["options"] == ["-foo"]
    assert launched["started_via"] == "cst.interface.DesignEnvironment.new"

    info = cst_core.connect_design_environment(launch=True)
    assert info["pid"] == 4242
    assert info["started_via"] == "cst.interface.DesignEnvironment.new"

    with pytest.raises(RuntimeError, match="bad pid"):
        cst_core.connect_design_environment(pid=999)

    _install_fake_interface(monkeypatch, running=[])
    with pytest.raises(RuntimeError, match="no running CST Design Environment"):
        cst_core.connect_design_environment()

    monkeypatch.setitem(sys.modules, "cst", None)
    monkeypatch.setitem(sys.modules, "cst.interface", None)
    with pytest.raises(RuntimeError, match="not importable"):
        cst_core.connect_design_environment()


def test_list_design_environments(monkeypatch) -> None:
    monkeypatch.setattr(
        cst_core,
        "list_cst_processes",
        lambda: [
            {"pid": 111, "name": "CST DESIGN ENVIRONMENT_AMD64.EXE"},
            {"pid": 999, "name": "CST DESIGN ENVIRONMENT_AMD64.EXE"},
        ],
    )
    _install_fake_interface(monkeypatch, running=[111], open_projects=["/p/a.cst"])
    result = cst_core.list_design_environments()
    assert result["count"] == 2
    assert result["design_environments"][0]["pid"] == 111
    assert result["design_environments"][0]["open_projects"] == ["/p/a.cst"]
    assert "open_projects_error" in result["design_environments"][1]

    monkeypatch.setitem(sys.modules, "cst", None)
    monkeypatch.setitem(sys.modules, "cst.interface", None)
    result = cst_core.list_design_environments()
    assert result["count"] == 2
    assert "interface_error" in result


def test_list_open_projects_fallback() -> None:
    class Ref:
        def filename(self) -> str:
            return "/p/ref.cst"

    class Env:
        def get_open_projects(self) -> list[object]:
            return ["/p/str.cst", Ref()]

    assert cst_core.list_open_projects(Env()) == ["/p/str.cst", "/p/ref.cst"]
    assert cst_core.list_open_projects(object()) == []


def test_attach_open_save_close_info_tree(tmp_path: Path) -> None:
    project_path = str(tmp_path / "demo.cst")
    expected = cst_core.abs_project_path(project_path)
    project = FakeProject(path=expected)
    project.modeler = FakeModeler(
        ["Components\\antenna\\patch", "Components\\antenna\\sub\\gnd", "Ports\\P1"]
    )
    env = FakeEnvironment(open_projects=[expected], active=project)

    assert cst_core.attach_project(project_path, env) is project
    with pytest.raises(RuntimeError, match="not open"):
        cst_core.attach_project(str(tmp_path / "other.cst"), env)

    # get_open_project fallback when active project has a different filename
    env2 = FakeEnvironment(open_projects=[expected], active=None)
    env2._handles[expected] = project
    assert cst_core.attach_project(project_path, env2) is project

    # open: missing file
    with pytest.raises(FileNotFoundError):
        cst_core.open_project(str(tmp_path / "missing.cst"), FakeEnvironment())
    Path(project_path).write_text("", encoding="utf-8")
    env3 = FakeEnvironment(open_projects=[])
    opened = cst_core.open_project(project_path, env3)
    assert opened == {"project_path": expected, "opened": True, "already_open": False}
    assert env3.opened == [expected]
    env4 = FakeEnvironment(open_projects=[expected])
    assert cst_core.open_project(project_path, env4)["already_open"] is True
    assert env4.opened == []

    # save in place and save-as, with identity check
    saved = cst_core.save_project(project, project_path)
    assert saved["saved"] is True
    assert project.saved == [None]
    output = str(tmp_path / "out" / "copy.cst")
    saved = cst_core.save_project(project, project_path, output)
    assert saved["project_path"] == cst_core.abs_project_path(output)
    assert project.saved[-1] == cst_core.abs_project_path(output)
    wrong = FakeProject(path="/elsewhere/x.cst")
    with pytest.raises(RuntimeError, match="does not match"):
        cst_core.save_project(wrong, project_path)

    closed = cst_core.close_project(project, save=True)
    assert closed == {"closed": True, "saved": True}
    assert project.closed is True
    assert project.saved[-1] is None

    info = cst_core.project_info(project, project_path, env)
    assert info["current_project"] == expected
    assert info["project_type"] == "MWS"
    assert info["project_open"] is True
    assert info["open_projects"] == [expected]

    tree = cst_core.project_tree(project, "Components\\antenna")
    assert tree["count"] == 2
    assert tree["items"] == [
        "Components\\antenna\\patch",
        "Components\\antenna\\sub\\gnd",
    ]
    assert cst_core.project_tree(project)["count"] == 3


def test_create_new_project_and_verify_and_list_visible(tmp_path: Path) -> None:
    env = FakeEnvironment()
    target = str(tmp_path / "new" / "demo.cst")
    result = cst_core.create_new_project(target, "EMS", env)
    assert result == {
        "project_path": cst_core.abs_project_path(target),
        "project_type": "ems",
        "created": True,
    }
    assert env.created == ["ems"]
    Path(target).parent.mkdir(parents=True, exist_ok=True)
    Path(target).write_text("", encoding="utf-8")
    with pytest.raises(FileExistsError):
        cst_core.create_new_project(target, "ems", env)
    with pytest.raises(ValueError):
        cst_core.create_new_project(str(tmp_path / "x.cst"), "bad", env)

    existing = cst_core.abs_project_path(target)
    env2 = FakeEnvironment(open_projects=[existing])
    verified = cst_core.verify_sole_open_project(target, env2)
    assert verified["verified"] is True
    env3 = FakeEnvironment(open_projects=[existing, "/other.cst"])
    with pytest.raises(RuntimeError, match="sole open project"):
        cst_core.verify_sole_open_project(target, env3)
    env4 = FakeEnvironment(open_projects=[])
    with pytest.raises(RuntimeError, match="not open"):
        cst_core.verify_sole_open_project(target, env4)

    visible = cst_core.list_visible_projects(env2)
    assert visible == {"count": 1, "projects": [existing]}


def test_create_new_project_reuses_running_de(tmp_path: Path, monkeypatch) -> None:
    state = _install_factory_interface(monkeypatch, running=[555])
    target = str(tmp_path / "new" / "demo.cst")
    result = cst_core.create_new_project(target, "mws")
    assert result["created"] is True
    assert state["new_called"] is False
    assert state["connected_pids"] == [555]
    assert state["new_mws_called"] is True
    assert Path(target).is_file()


def test_create_new_project_starts_new_de_when_none_running(
    tmp_path: Path, monkeypatch
) -> None:
    state = _install_factory_interface(monkeypatch, running=[])
    target = str(tmp_path / "new2" / "demo.cst")
    result = cst_core.create_new_project(target, "mws")
    assert result["created"] is True
    assert state["new_called"] is True
    assert state["connected_pids"] == []
    assert Path(target).is_file()


def test_inspect_session(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(
        cst_core,
        "list_cst_processes",
        lambda: [{"pid": 1, "name": "CST DESIGN ENVIRONMENT_AMD64.EXE"}],
    )
    project = tmp_path / "demo.cst"
    project.write_text("", encoding="utf-8")
    env = FakeEnvironment(open_projects=[str(project)])
    snapshot = cst_core.inspect_session(str(project), env)
    assert snapshot["connected"] is True
    assert snapshot["project_open"] is True
    assert snapshot["open_projects"] == [str(project)]
    assert snapshot["lock_files"] == []
    assert snapshot["processes"][0]["pid"] == 1

    monkeypatch.setitem(sys.modules, "cst", None)
    monkeypatch.setitem(sys.modules, "cst.interface", None)
    offline = cst_core.inspect_session(None, None)
    assert offline["connected"] is False
    assert "connection_error" in offline
