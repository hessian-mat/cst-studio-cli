from __future__ import annotations

import pytest

from cst_studio_cli.engine.vba import safety
from cst_studio_cli.engine.vba.safety import (
    VbaValidationError,
    dimension_expression,
    validate_name,
    validate_vba_input,
    vba_dimension,
    vba_escape,
    vba_number,
    vba_string_literal,
)


def test_vba_escape_doubles_quotes_and_rejects_bad_input() -> None:
    assert vba_escape('a"b') == 'a""b'
    assert vba_string_literal('a"b') == '"a""b"'
    with pytest.raises(VbaValidationError):
        vba_escape("line\nbreak")
    with pytest.raises(VbaValidationError):
        vba_escape(12)


def test_vba_number_formatting() -> None:
    assert vba_number(10) == "10"
    assert vba_number(10.0) == "10"
    assert vba_number(1.25) == "1.25"
    assert vba_number("3.5") == "3.5"
    for bad in (True, float("nan"), float("inf"), "abc", None):
        with pytest.raises(VbaValidationError):
            vba_number(bad)


def test_dimension_expression_and_rendering() -> None:
    assert dimension_expression(10) == "10"
    assert dimension_expression(2.5) == "2.5"
    assert dimension_expression("  L/2 ") == "L/2"
    assert vba_dimension(10) == '"10"'
    assert vba_dimension("L/2") == '"L/2"'
    assert vba_dimension('a"b') == '"a""b"'

    for bad in ("", "   ", "L/2\nW", True, None, [1]):
        with pytest.raises(VbaValidationError):
            dimension_expression(bad)


def test_validate_name() -> None:
    assert validate_name("patch") == "patch"
    assert validate_name("my_patch.v1-a") == "my_patch.v1-a"
    assert validate_name("sub patch") == "sub patch"
    for bad in ("", "1st", "a\nb", "a/b"):
        with pytest.raises(VbaValidationError):
            validate_name(bad)


def test_validate_vba_input_blocks_dangerous_patterns() -> None:
    dangerous = [
        'Shell "calc.exe"',
        'Open "x.txt" For Output As #1',
        'Set x = CreateObject("WScript.Shell")',
        "x = Process.Start(\"cmd\")",
        'Declare PtrSafe Sub Foo Lib "user32" ()',
        "cmd.exe /c dir",
        'Environ("USERNAME")',
    ]
    for code in dangerous:
        with pytest.raises(VbaValidationError):
            validate_vba_input(code)


def test_validate_vba_input_allows_regular_history_code() -> None:
    code = (
        "With Brick\n"
        "  .Reset\n"
        '  .Name "patch"\n'
        '  .Xrange "0", "L/2"\n'
        "  .Create\n"
        "End With"
    )
    assert validate_vba_input(code) == code

    # Strings and comments are masked before the dangerous-pattern scan.
    quoted = 'With Brick\n  .Name "Open x For Output As #1"\nEnd With'
    assert validate_vba_input(quoted) == quoted
    comment = "' Kill the old name for output\nWith Brick\nEnd With"
    assert validate_vba_input(comment) == comment


def test_module_does_not_import_cst() -> None:
    import sys

    assert "cst" not in sys.modules
    assert safety.__name__ == "cst_studio_cli.engine.vba.safety"
