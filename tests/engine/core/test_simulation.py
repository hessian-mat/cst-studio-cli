from __future__ import annotations

import pytest

from cst_studio_cli.engine.core import simulation as simulation_core


def test_solver_control_helpers() -> None:
    class Modeler:
        def __init__(self) -> None:
            self.calls: list[str] = []
            self.running = True

        def is_solver_running(self) -> bool:
            self.calls.append("status")
            return self.running

        def start_solver(self) -> None:
            self.calls.append("start")

        def pause_solver(self) -> None:
            self.calls.append("pause")

        def resume_solver(self) -> None:
            self.calls.append("resume")

        def abort_solver(self) -> None:
            self.calls.append("abort")

    class Project:
        def __init__(self) -> None:
            self.modeler = Modeler()

    class Model3dOnly:
        class model3d:
            @staticmethod
            def stop_solver() -> None:
                pass

    project = Project()
    assert simulation_core.is_solver_running(project) is True
    assert simulation_core.start_solver(project) is True
    assert simulation_core.pause_solver(project) is True
    assert simulation_core.resume_solver(project) is True
    assert simulation_core.stop_solver(project) is True
    assert project.modeler.calls == ["status", "start", "pause", "resume", "abort"]
    assert simulation_core.stop_solver(Model3dOnly()) is True

    class Failing:
        class modeler:
            @staticmethod
            def start_solver() -> None:
                raise RuntimeError("nope")

    with pytest.raises(RuntimeError, match="modeler.start_solver failed: nope"):
        simulation_core.start_solver(Failing())
    with pytest.raises(RuntimeError, match="no solver method"):
        simulation_core.is_solver_running(object())
