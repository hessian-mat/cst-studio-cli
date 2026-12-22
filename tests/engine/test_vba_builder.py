from __future__ import annotations

import pytest

from cst_studio_cli.engine.vba import (
    VBABuilder,
    VBAScript,
    VbaValidationError,
    component_name_pair,
    solid_ref,
)


def test_builder_renders_with_block() -> None:
    b = (
        VBABuilder("Brick")
        .call("Reset")
        .set("Name", "patch")
        .set("Component", "comp")
        .set("Material", "PEC")
        .set_value("Xmin", 0)
        .set_value("Xmax", "L/2")
        .set_double("Yrange", 0, "W")
        .set_triple("Zrange", "0", "h/2", 3)
        .call("Create")
    )
    assert b.build() == (
        "With Brick\n"
        "  .Reset\n"
        '  .Name "patch"\n'
        '  .Component "comp"\n'
        '  .Material "PEC"\n'
        '  .Xmin "0"\n'
        '  .Xmax "L/2"\n'
        '  .Yrange "0", "W"\n'
        '  .Zrange "0", "h/2", "3"\n'
        "  .Create\n"
        "End With"
    )
    assert str(b) == b.build()


def test_builder_misc_properties() -> None:
    b = (
        VBABuilder("Probe")
        .set_number("PortNumber", "2")
        .set_bool("AutoLabel", True)
        .set_raw("Xpos", '"0"')
        .call_with_args("Add", "a", 'b"c')
        .call_with_args("Reset")
        .set_point("SetP1", 0, "y", 1.5)
    )
    assert b.build() == (
        "With Probe\n"
        '  .PortNumber "2"\n'
        '  .AutoLabel "True"\n'
        '  .Xpos "0"\n'
        '  .Add "a", "b""c"\n'
        "  .Reset\n"
        '  .SetP1 False, "0", "y", "1.5"\n'
        "End With"
    )


def test_builder_raw_lines_precede_with_block() -> None:
    b = (
        VBABuilder("Brick")
        .raw_line("Mesh.SetCreator \"High Frequency\"")
        .set("Name", "b1")
    )
    assert b.build() == (
        'Mesh.SetCreator "High Frequency"\n'
        "With Brick\n"
        '  .Name "b1"\n'
        "End With"
    )


def test_builder_reset_clears_state() -> None:
    b = VBABuilder("Brick").set("Name", "a")
    assert b.reset().call("Reset").build() == "With Brick\n  .Reset\nEnd With"


def test_builder_rejects_injection_and_bad_values() -> None:
    with pytest.raises(VbaValidationError):
        VBABuilder("Brick\nEnd With")
    with pytest.raises(VbaValidationError):
        VBABuilder("Brick").set("Name\nShell", "x")
    with pytest.raises(VbaValidationError):
        VBABuilder("Brick").call("Create\nEnd Sub")
    with pytest.raises(VbaValidationError):
        VBABuilder("Brick").set("Name", 123)  # type: ignore[arg-type]
    with pytest.raises(VbaValidationError):
        VBABuilder("Brick").set_value("Xmax", True)
    with pytest.raises(VbaValidationError):
        VBABuilder("Brick").set_value("Xmax", "L/2\nW")
    with pytest.raises(VbaValidationError):
        VBABuilder("Brick").set_point("Other", 0, 0, 0)
    with pytest.raises(VbaValidationError):
        VBABuilder("Brick").set_raw("Name", 'Shell "calc"')
    with pytest.raises(VbaValidationError):
        VBABuilder("Brick").raw_line('cmd.exe /c whoami')
    with pytest.raises(VbaValidationError):
        VBABuilder("Brick").call_with_args("Add", 1)  # type: ignore[arg-type]


def test_script_concatenates_blocks_comments_and_raw() -> None:
    script = VBAScript()
    script.add_comment("Define brick\nwith parameters")
    script.add_block(VBABuilder("Brick").call("Reset").set("Name", "b1").call("Create"))
    script.add_blank()
    script.add_raw('Mesh.SetCreator "High Frequency"')
    assert script.build() == (
        "' Define brick with parameters\n"
        "\n"
        "With Brick\n"
        "  .Reset\n"
        '  .Name "b1"\n'
        "  .Create\n"
        "End With\n"
        "\n"
        '\nMesh.SetCreator "High Frequency"'
    )
    assert str(script) == script.build()


def test_component_helpers() -> None:
    assert component_name_pair("comp", "solid") == ("comp", "solid")
    assert solid_ref("comp", "solid") == "comp:solid"
    with pytest.raises(VbaValidationError):
        solid_ref("comp\nX", "solid")
