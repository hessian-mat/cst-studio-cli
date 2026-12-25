from __future__ import annotations

from cli_util import run_cli


def test_version_flag_prints_version() -> None:
    from cst_studio_cli import __version__

    for flag in ("-V", "--version"):
        code, out, err = run_cli([flag])
        assert code == 0
        assert err == ""
        assert out.strip() == f"cst-cli {__version__}"


def test_help_shows_namespaces_and_global_options() -> None:
    code, out, err = run_cli(["--help"])
    assert code == 0
    assert err == ""
    assert "Usage: cst-cli" in out
    assert "geometry" in out and "tool" in out
    assert "-f, --format" in out and "--json" in out
    assert "-v, --verbose" in out


def test_tool_help_lists_parameters_and_input_options() -> None:
    code, out, err = run_cli(["geometry", "create", "brick", "--help"])
    assert code == 0
    assert err == ""
    for heading in ("Parameters:", "Input options:", "Global options:", "Other options:"):
        assert heading in out
    for flag in (
        "--project-path",
        "--name",
        "--x-min",
        "--args-json",
        "--args-file",
        "--args-stdin",
        "--dry-run",
    ):
        assert flag in out
    assert "Usage: cst-cli geometry create brick" in out


def test_group_without_subcommand_prints_help() -> None:
    code, out, _ = run_cli(["geometry"])
    assert code == 0
    assert "Commands:" in out
    assert "create" in out


def test_no_args_prints_root_help() -> None:
    code, out, err = run_cli([])
    assert code == 0
    assert err == ""
    assert "Usage: cst-cli" in out


def test_root_help_lists_environment_variables_legacy_style() -> None:
    code, out, err = run_cli(["--help"])
    assert code == 0
    assert err == ""
    assert "Commands:" in out
    assert "Environment:" in out
    assert "Global options:" in out
    assert out.index("Commands:") < out.index("Environment:") < out.index("Global options:")
    for name in (
        "CST_FORMAT",
        "CST_PROJECT_PATH",
        "CST_INSTALL_ROOT",
        "CST_DISCOVER=0",
        "CST_MATERIALS_LIBRARY",
        "CST_HELP_ROOT",
        "CST_DESIGN_ENVIRONMENT_EXE",
    ):
        assert name in out
    for argv in (
        ["geometry", "--help"],
        ["geometry", "create", "brick", "--help"],
        ["tool", "list", "--help"],
    ):
        code, sub, _ = run_cli(argv)
        assert code == 0
        assert "Environment:" not in sub
        assert "CST_INSTALL_ROOT" not in sub


def test_command_listings_do_not_truncate_descriptions() -> None:
    code, out, err = run_cli(["--help"])
    assert code == 0
    assert err == ""
    flat = " ".join(out.split())
    assert "compatibility,..." not in flat
    assert "local help, and materials library." in flat
    assert "CST Python packages available." in flat
    code, out, _ = run_cli(["geometry", "--help"])
    assert code == 0
    flat = " ".join(out.split())
    assert "CAD file (STEP, IGES, STL, SAT, DXF, OBJ) into the project." in flat
    assert "DXF, OBJ) into the..." not in flat


def test_help_respects_terminal_width(monkeypatch) -> None:
    monkeypatch.setenv("COLUMNS", "50")
    code, narrow, _ = run_cli(["--help"])
    assert code == 0
    assert max(len(line) for line in narrow.splitlines()) <= 50

    monkeypatch.setenv("COLUMNS", "140")
    code, wide, _ = run_cli(["--help"])
    assert code == 0
    assert max(len(line) for line in wide.splitlines()) > 80
    assert "local help, and materials library." in wide
