from __future__ import annotations

import re
from pathlib import Path

import pytest

from cst_studio_cli.engine.vba import (
    VBABuilder,
    VbaExecutionError,
    VbaExecutor,
    VbaValidationError,
    strip_sub_main,
    wrap_sub_main,
)


class Modeler:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, float | None]] = []
        self.fail: Exception | None = None

    def add_to_history(self, name: str, code: str, timeout: float | None = None) -> None:
        if self.fail is not None:
            raise self.fail
        self.calls.append((name, code, timeout))


class Model3d:
    def __init__(self) -> None:
        self.codes: list[tuple[str, float | None]] = []
        self.result: object = True
        self.fail: Exception | None = None

    def _execute_vba_code(self, code: str, timeout: float | None = None) -> object:
        self.codes.append((code, timeout))
        if self.fail is not None:
            raise self.fail
        return self.result


class Schematic:
    def __init__(self) -> None:
        self.codes: list[tuple[str, float | None]] = []

    def execute_vba_code(self, code: str, timeout: float | None = None) -> bool:
        self.codes.append((code, timeout))
        return True


class Project:
    def __init__(self) -> None:
        self.modeler = Modeler()
        self.model3d = Model3d()
        self.schematic = Schematic()


def test_wrap_sub_main() -> None:
    assert wrap_sub_main("Print 1") == "Sub Main()\nPrint 1\nEnd Sub\n"
    already = "Sub Main\nPrint 1\nEnd Sub"
    assert wrap_sub_main(already) == "Sub Main\nPrint 1\nEnd Sub\n"
    # A comment mentioning Sub Main does not suppress wrapping.
    comment = "' Sub Main is described here\nPrint 1"
    assert wrap_sub_main(comment) == f"Sub Main()\n{comment}\nEnd Sub\n"
    with pytest.raises(VbaValidationError):
        wrap_sub_main("  ")
    with pytest.raises(VbaValidationError):
        wrap_sub_main(None)  # type: ignore[arg-type]


def test_strip_sub_main() -> None:
    assert strip_sub_main("Sub Main()\nPrint 1\nEnd Sub") == "Print 1\n"
    assert strip_sub_main("Sub Main\nx = 1\nEnd Sub") == "x = 1\n"
    prefixed = "' note\nOption Explicit\nSub Main()\nPrint 1\nEnd Sub"
    assert strip_sub_main(prefixed) == "' note\nPrint 1\n"
    assert strip_sub_main("Print 1") == "Print 1"


def test_add_history_strips_wrapper_and_passes_timeout() -> None:
    project = Project()
    exe = VbaExecutor(project)
    code = "Sub Main()\nWith Brick\n  .Reset\nEnd With\nEnd Sub"
    result = exe.add_history(code, label="Define Brick: b")
    assert result.entrypoint == "modeler.add_to_history"
    assert result.label == "Define Brick: b"
    assert project.modeler.calls == [
        ("Define Brick: b", "With Brick\n  .Reset\nEnd With", 30.0)
    ]


def test_add_history_joins_lines_and_generates_labels() -> None:
    project = Project()
    exe = VbaExecutor(project, label_prefix="hist", default_timeout=12.5)
    exe.add_history(["With Brick", "  .Reset", "End With"])
    exe.add_history("With Brick\n  .Reset\nEnd With", timeout=5)
    assert project.modeler.calls == [
        ("hist_1", "With Brick\n  .Reset\nEnd With", 12.5),
        ("hist_2", "With Brick\n  .Reset\nEnd With", 5.0),
    ]


def test_add_history_falls_back_to_model3d_entrypoint() -> None:
    class Model3dOnly:
        def __init__(self) -> None:
            self.calls: list[tuple[str, str, float | None]] = []

        def add_to_history(self, name: str, code: str, timeout: float | None = None) -> None:
            self.calls.append((name, code, timeout))

    class Project:
        def __init__(self) -> None:
            self.model3d = Model3dOnly()

    project = Project()
    exe = VbaExecutor(project)
    result = exe.add_history("x = 1")
    assert result.entrypoint == "model3d.add_to_history"
    assert project.model3d.calls == [("cst_cli_1", "x = 1", 30.0)]


def test_add_history_validation_and_failures() -> None:
    project = Project()
    exe = VbaExecutor(project)

    with pytest.raises(VbaValidationError):
        exe.add_history('Shell "calc"')
    with pytest.raises(VbaValidationError):
        exe.add_history("   ")
    with pytest.raises(VbaValidationError):
        exe.add_history("x = 1", label="")
    with pytest.raises(VbaValidationError):
        exe.add_history("x = 1", label="a\nb")
    assert project.modeler.calls == []

    with pytest.raises(VbaExecutionError):
        VbaExecutor(object()).add_history("x = 1")

    project.modeler.fail = RuntimeError("boom")
    with pytest.raises(VbaExecutionError, match="boom") as caught:
        exe.add_history("x = 1", label="h")
    err = caught.value
    assert err.entrypoint == "modeler.add_to_history"
    assert err.label == "h"
    assert err.code == "x = 1"
    assert err.timed_out is False

    project.modeler.fail = TimeoutError("call timed out after 30s")
    with pytest.raises(VbaExecutionError) as caught:
        exe.add_history("x = 1")
    assert caught.value.timed_out is True
    assert caught.value.execution_state == "unknown"

    # A failed history write is not replayed through model3d.
    assert project.model3d.codes == []


def test_execute_defaults_to_immediate_model3d() -> None:
    project = Project()
    exe = VbaExecutor(project)
    result = exe.execute('Print "hi"')
    assert result.entrypoint == "model3d._execute_vba_code"
    assert result.value is True
    assert project.model3d.codes == [('Sub Main()\nPrint "hi"\nEnd Sub\n', 30.0)]
    assert project.schematic.codes == []
    assert project.modeler.calls == []


def test_execute_now_wrap_flag_and_validation() -> None:
    project = Project()
    exe = VbaExecutor(project)
    with pytest.raises(VbaValidationError):
        exe.execute('Shell "calc"')
    assert project.model3d.codes == []

    exe.execute_now("Print 1", wrap=False)
    assert project.model3d.codes[-1][0] == "Print 1"

    exe.execute("x = 1", use_history=True, label="L")
    assert project.modeler.calls[-1][0] == "L"
    assert project.modeler.calls[-1][1] == "x = 1"


def test_execute_falls_back_to_schematic_then_modeler() -> None:
    class SchematicOnly:
        def __init__(self) -> None:
            self.schematic = Schematic()

    p = SchematicOnly()
    res = VbaExecutor(p).execute("x = 1")
    assert res.entrypoint == "schematic.execute_vba_code"
    assert p.schematic.codes == [("Sub Main()\nx = 1\nEnd Sub\n", 30.0)]
    class ModelerOnly:
        def __init__(self) -> None:
            self.modeler = Modeler()

        def _execute_vba_code(self, code: str, timeout: float | None = None) -> bool:
            return True

    class Bare:
        def __init__(self) -> None:
            self.modeler = ModelerOnly()

    res = VbaExecutor(Bare()).execute("x = 1")
    assert res.entrypoint == "modeler._execute_vba_code"

    with pytest.raises(VbaExecutionError):
        VbaExecutor(object()).execute("x = 1")


def test_execute_failure_is_not_retried_and_false_is_rejected() -> None:
    project = Project()
    exe = VbaExecutor(project)

    project.model3d.fail = TimeoutError("timed out")
    with pytest.raises(VbaExecutionError) as caught:
        exe.execute("x = 1")
    assert caught.value.timed_out is True
    assert caught.value.execution_state == "unknown"
    assert caught.value.entrypoint == "model3d._execute_vba_code"
    assert project.schematic.codes == []

    project.model3d.fail = None
    project.model3d.result = False
    with pytest.raises(VbaExecutionError, match="rejected"):
        exe.execute("x = 1")


def test_run_builder_defaults_to_history() -> None:
    project = Project()
    exe = VbaExecutor(project)
    builder = VBABuilder("Brick").call("Reset").set("Name", "b").call("Create")
    result = exe.run_builder(builder)
    assert result.entrypoint == "modeler.add_to_history"
    assert project.modeler.calls[0][1].startswith("With Brick\n")

    exe.run_builder(builder, use_history=False)
    assert project.model3d.codes[-1][0].startswith("Sub Main()\nWith Brick\n")


def test_constructor_validates_arguments() -> None:
    with pytest.raises(VbaValidationError):
        VbaExecutor(Project(), label_prefix="  ")
    with pytest.raises(ValueError):
        VbaExecutor(Project(), default_timeout=-1)
    exe = VbaExecutor(Project())
    with pytest.raises(ValueError):
        exe.execute("x = 1", timeout=-1)


class WriterModel3d:
    def __init__(self, rows: list[str]) -> None:
        self.rows = rows
        self.code: str | None = None

    def _execute_vba_code(self, code: str, timeout: float | None = None) -> bool:
        self.code = code
        match = re.search(r'Open "(.*?)" For Output As #cstRtQueryFile', code)
        assert match is not None
        path = Path(match.group(1).replace('""', '"'))
        path.write_text("\n".join(self.rows), encoding="utf-8")
        return True


class WriterProject:
    def __init__(self, rows: list[str]) -> None:
        self.model3d = WriterModel3d(rows)


def test_query_rewrites_debug_print_and_cleans_up(tmp_path: Path) -> None:
    project = WriterProject(["A\t1", "B\t2"])
    exe = VbaExecutor(project, work_dir=tmp_path)
    lines = exe.query('Debug.Print "A" & vbTab & "1"')
    assert lines == ["A\t1", "B\t2"]
    code = project.model3d.code
    assert code is not None
    assert code.startswith("Sub Main()\n")
    assert 'Print #cstRtQueryFile, "A" & vbTab & "1"' in code
    assert "On Error GoTo cstQueryFailed" in code
    assert list(tmp_path.iterdir()) == []


def test_query_rewrites_msgbox_and_accepts_direct_print(tmp_path: Path) -> None:
    project = WriterProject([])
    exe = VbaExecutor(project, work_dir=tmp_path)
    assert exe.query('MsgBox "hi"') == []
    assert 'Print #cstRtQueryFile, "hi"' in (project.model3d.code or "")
    assert exe.query('Print #cstRtQueryFile, "direct"') == []
    assert 'Print #cstRtQueryFile, "direct"' in (project.model3d.code or "")


def test_query_times_out_without_output_file() -> None:
    class Silent:
        def _execute_vba_code(self, code: str, timeout: float | None = None) -> bool:
            return True

    class P:
        def __init__(self) -> None:
            self.model3d = Silent()

    exe = VbaExecutor(P())
    with pytest.raises(VbaExecutionError, match="did not produce"):
        exe.query('Debug.Print "x"', timeout=0.02)


def test_query_validates_code(tmp_path: Path) -> None:
    exe = VbaExecutor(WriterProject([]), work_dir=tmp_path)
    with pytest.raises(VbaValidationError):
        exe.query('Shell "calc"')
    with pytest.raises(VbaValidationError):
        exe.query("   ")


def test_query_propagates_timeout_from_executor() -> None:
    class Slow:
        def _execute_vba_code(self, code: str, timeout: float | None = None) -> bool:
            raise TimeoutError("timed out")

    class P:
        def __init__(self) -> None:
            self.model3d = Slow()

    with pytest.raises(VbaExecutionError) as caught:
        VbaExecutor(P()).query('Debug.Print "x"')
    assert caught.value.timed_out is True


def test_ds_target_only_uses_schematic_even_with_model3d() -> None:
    project = Project()
    exe = VbaExecutor(project, target="ds")
    result = exe.execute("x = 1")
    assert result.entrypoint == "schematic.execute_vba_code"
    assert project.model3d.codes == []
    assert project.modeler.calls == []
    assert project.schematic.codes == [("Sub Main()\nx = 1\nEnd Sub\n", 30.0)]


def test_ds_target_requires_schematic_and_refuses_history() -> None:
    class Model3dOnly:
        def __init__(self) -> None:
            self.model3d = Model3d()

    with pytest.raises(VbaExecutionError, match="target 'ds'"):
        VbaExecutor(Model3dOnly(), target="ds").execute("x = 1")

    project = Project()
    exe = VbaExecutor(project, target="ds")
    with pytest.raises(VbaExecutionError, match="no VBA history"):
        exe.add_history("x = 1")
    assert project.modeler.calls == []


def test_invalid_executor_target_is_rejected() -> None:
    with pytest.raises(ValueError, match="target"):
        VbaExecutor(Project(), target="study")
