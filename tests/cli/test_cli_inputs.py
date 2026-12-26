from __future__ import annotations

import json
from pathlib import Path

from cli_util import run_cli, run_json

BRICK_ARGS = [
    "geometry",
    "create",
    "brick",
    "--project-path",
    "demo.cst",
    "--name",
    "patch",
    "--x-min",
    "0",
    "--x-max",
    "L/2",
    "--y-min",
    "0",
    "--y-max",
    "10",
    "--z-min",
    "0",
    "--z-max",
    "h",
]


def test_direct_flags_dry_run_returns_model_dump() -> None:
    code, payload, err = run_json([*BRICK_ARGS, "--dry-run"])
    assert code == 0
    assert err == ""
    data = payload["data"]
    assert data["dry_run"] is True
    assert data["args"]["x_max"] == "L/2"
    assert data["args"]["component"] == "component1"
    assert data["args"]["material"] == "PEC"


def test_optional_bool_value() -> None:
    base = ["session", "detach", "--project-path", "demo.cst", "--dry-run", "--json"]
    code, out, _ = run_cli(base)
    assert code == 0
    assert json.loads(out)["data"]["args"]["wait_unlock"] is True

    code, out, _ = run_cli([*base, "--wait-unlock", "false"])
    assert json.loads(out)["data"]["args"]["wait_unlock"] is False

    code, out, _ = run_cli([*base, "--wait-unlock=false"])
    assert json.loads(out)["data"]["args"]["wait_unlock"] is False


def test_short_option_names_model_copy_validate() -> None:
    base = ["material", "create", "--project-path", "demo.cst", "--dry-run", "--json"]
    code, out, _ = run_cli(
        [*base, "--name", "lossy", "--model", "lossy_metal", "--conductivity", "5.8e7"]
    )
    assert code == 0
    args = json.loads(out)["data"]["args"]
    assert args["model"] == "lossy_metal"
    assert args["conductivity"] == 5.8e7

    code, out, _ = run_cli(
        [
            "material", "create", "--args-json",
            '{"project_path": "demo.cst", "name": "lossy", "model": "lossy_metal", "conductivity": 5.8e7}',
            "--dry-run", "--json",
        ]
    )
    assert code == 0
    assert json.loads(out)["data"]["args"]["model"] == "lossy_metal"

    code, out, _ = run_cli(
        [
            "geometry", "transform", "translate", "--project-path", "demo.cst",
            "--solid", "comp:s1", "--dx", "1", "--dy", "0", "--dz", "0",
            "--copy", "true", "--dry-run", "--json",
        ]
    )
    assert code == 0
    assert json.loads(out)["data"]["args"]["copy"] is True

    code, out, _ = run_cli(
        [
            "vba", "execute", "--project-path", "demo.cst",
            "--code", "Sub Main()\nEnd Sub", "--validate", "false", "--dry-run", "--json",
        ]
    )
    assert code == 0
    assert json.loads(out)["data"]["args"]["validate"] is False


def test_repeatable_list_and_json_fallback() -> None:
    base = ["parameter", "set-batch", "--project-path", "demo.cst", "--dry-run", "--json"]

    code, out, _ = run_cli(
        [*base, "--names", "L", "--names", "W", "--values", "10", "--values", "h/2"]
    )
    assert code == 0
    args = json.loads(out)["data"]["args"]
    assert args["names"] == ["L", "W"]
    assert args["values"] == ["10", "h/2"]

    code, out, _ = run_cli([*base, "--names", "L", "--names", "W", "--values", '[10, "h/2"]'])
    assert code == 0
    assert json.loads(out)["data"]["args"]["values"] == [10, "h/2"]


def test_nested_json_option() -> None:
    args = [
        "geometry",
        "create",
        "extrude",
        "--project-path",
        "demo.cst",
        "--name",
        "profile",
        "--points",
        "[[0, 0], [1, 0], [1, 1]]",
        "--height",
        "2",
        "--dry-run",
        "--json",
    ]
    code, out, err = run_cli(args)
    assert code == 0
    assert err == ""
    payload = json.loads(out)
    assert payload["data"]["args"]["points"] == [[0.0, 0.0], [1.0, 0.0], [1.0, 1.0]]
    assert payload["data"]["args"]["axis"] == "z"

    bad = [*args]
    bad[bad.index("[[0, 0], [1, 0], [1, 1]]")] = "not-json"
    code, out, _ = run_cli(bad)
    payload = json.loads(out)
    assert code == 1
    assert payload["error"]["type"] == "invalid_argument"
    assert "JSON" in payload["error"]["message"]


def test_args_json_file_stdin_merge_and_filter(tmp_path) -> None:
    code, payload, _ = run_json(["python", "--args-json", '{"code": "result = 2"}'])
    assert code == 0
    assert payload["data"]["result"] == 2

    args_file = tmp_path / "args.json"
    args_file.write_text('{"code": "result = 3"}', encoding="utf-8-sig")
    code, payload, _ = run_json(["python", "--args-file", str(args_file)])
    assert code == 0
    assert payload["data"]["result"] == 3

    code, payload, _ = run_json(
        ["python", "--args-stdin"], stdin='{"code": "result = 4"}'
    )
    assert code == 0
    assert payload["data"]["result"] == 4

    # stdin < --args-json
    code, payload, _ = run_json(
        ["python", "--args-stdin", "--args-json", '{"code": "result = 2"}'],
        stdin='{"code": "result = 1"}',
    )
    assert payload["data"]["result"] == 2

    # --args-json < --args-file
    args_file.write_text('{"code": "result = 3"}', encoding="utf-8")
    code, payload, _ = run_json(
        ["python", "--args-json", '{"code": "result = 2"}', "--args-file", str(args_file)]
    )
    assert payload["data"]["result"] == 3

    # --args-file < direct flags
    code, payload, _ = run_json(
        ["python", "--code", "result = 9", "--args-file", str(args_file)]
    )
    assert payload["data"]["result"] == 9

    # Unknown keys (e.g. a previous envelope) are rejected before validation, never dropped.
    code, payload, _ = run_json(
        ["python", "--args-json", '{"code": "result = 5", "status": "error", "data": {}}']
    )
    assert code == 1
    assert payload["error"]["type"] == "invalid_argument"
    message = payload["error"]["message"]
    assert message.startswith("unknown arguments:")
    assert "status" in message and "data" in message
    fields = {item["field"] for item in payload["error"]["details"]["errors"]}
    assert {"status", "data"} <= fields

    args_file.write_text('{"code": "result = 6", "extra": true}', encoding="utf-8")
    code, payload, _ = run_json(["python", "--args-file", str(args_file)])
    assert code == 1
    assert payload["error"]["type"] == "invalid_argument"
    assert payload["error"]["message"] == "unknown argument: extra"
    assert {item["field"] for item in payload["error"]["details"]["errors"]} == {"extra"}

    code, payload, _ = run_json(
        ["python", "--args-stdin"], stdin='{"code": "result = 7", "bogus": 1}'
    )
    assert code == 1
    assert payload["error"]["type"] == "invalid_argument"
    assert payload["error"]["message"] == "unknown argument: bogus"
    assert {item["field"] for item in payload["error"]["details"]["errors"]} == {"bogus"}


def test_unknown_key_typo_is_rejected_with_field_detail() -> None:
    code, payload, _ = run_json(
        [
            "geometry", "create", "brick",
            "--args-json",
            '{"project_path": "demo.cst", "name": "patch", "x_min": 0, "x_max": 20, '
            '"y_min": 0, "y_mxa": 10, "z_min": 0, "z_max": 1}',
            "--dry-run",
        ]
    )
    assert code == 1
    assert payload["error"]["type"] == "invalid_argument"
    assert payload["error"]["message"].startswith("unknown argument: y_mxa;")
    assert "y_max: Field required" in payload["error"]["message"]
    errors = {item["field"]: item for item in payload["error"]["details"]["errors"]}
    assert errors["y_mxa"]["type"] == "extra_forbidden"
    assert "y_max" in errors


def test_input_errors(tmp_path) -> None:
    code, payload, _ = run_json(["python", "--args-json", "{bad"])
    assert code == 1
    assert payload["error"]["type"] == "invalid_argument"

    code, payload, _ = run_json(["python", "--args-json", "[1, 2]"])
    assert code == 1
    assert payload["error"]["type"] == "invalid_argument"

    code, payload, _ = run_json(["python", "--args-stdin"], stdin="[1, 2]")
    assert code == 1
    assert payload["error"]["type"] == "invalid_argument"

    code, payload, _ = run_json(["python", "--args-file", str(tmp_path / "missing.json")])
    assert code == 1
    assert payload["error"]["type"] == "file_not_found"

    bad_file = tmp_path / "bad.json"
    bad_file.write_text("{bad", encoding="utf-8")
    code, payload, _ = run_json(["python", "--args-file", str(bad_file)])
    assert code == 1
    assert payload["error"]["type"] == "invalid_argument"


def test_validation_error_details() -> None:
    code, payload, _ = run_json(["geometry", "create", "brick", "--dry-run"])
    assert code == 1
    error = payload["error"]
    assert error["type"] == "invalid_argument"
    fields = {item["field"] for item in error["details"]["errors"]}
    assert {"project_path", "name", "x_min"} <= fields


def test_tool_flags_never_collide_with_cli_options() -> None:
    from cst_studio_cli.cli.build import _context_settings, _tool_common_options
    from cst_studio_cli.cli.params import flag_name
    from cst_studio_cli.engine.tools import all_tools

    reserved = set(_context_settings()["help_option_names"])
    for option in _tool_common_options():
        reserved.update(option.opts)
        reserved.update(option.secondary_opts)

    collisions = [
        f"{' '.join(tool.path)}: {field} -> --{flag_name(field)}"
        for tool in all_tools()
        for field in tool.input_model.model_fields
        if f"--{flag_name(field)}" in reserved
    ]
    assert not collisions, (
        "tool parameters collide with CLI options; rename the field or the CLI option: "
        + ", ".join(collisions)
    )


def test_export_file_format_flag_is_plain() -> None:
    code, out, _ = run_cli(["geometry", "export", "--help"])
    assert code == 0
    assert "--file-format" in out

    code, payload, _ = run_json(
        [
            "geometry",
            "export",
            "--project-path",
            "demo.cst",
            "--file-format",
            "stl",
            "--output",
            "out.stl",
            "--component",
            "component1:patch",
            "--dry-run",
        ]
    )
    assert code == 0
    assert payload["data"]["args"]["file_format"] == "stl"


def test_docs_search_read_accept_positional_arguments(
    tmp_path: Path, monkeypatch
) -> None:
    root = tmp_path / "help"
    python_dir = root / "Python"
    python_dir.mkdir(parents=True)
    (python_dir / "ascii.html").write_text(
        "<html><head><title>ASCIIExport Object</title></head><body>"
        "<p>Export result data as an ASCII file.</p></body></html>",
        encoding="utf-8",
    )
    monkeypatch.setenv("CST_HELP_ROOT", str(root))

    code, payload, err = run_json(["docs", "search", "ASCIIExport"])
    assert code == 0
    assert err == ""
    assert payload["status"] == "success"
    assert payload["data"]["count"] == 1
    assert payload["data"]["topics"] == ["Python/ascii.html"]

    code, payload, _ = run_json(["docs", "search", "--query", "ASCIIExport"])
    assert code == 0
    assert payload["data"]["count"] == 1

    code, payload, err = run_json(["docs", "read", "Python/ascii.html"])
    assert code == 0
    assert err == ""
    assert "Export result data as an ASCII file." in payload["data"]["text"]

    code, payload, _ = run_json(
        ["docs", "read", "--topic", "Python/ascii.html", "--max-chars", "100"]
    )
    assert code == 0
    assert len(payload["data"]["text"]) <= 100


def test_geometry_subtract_uses_plain_tool_flag() -> None:
    code, payload, err = run_json(
        [
            "geometry",
            "subtract",
            "--project-path",
            "demo.cst",
            "--target",
            "component1:a",
            "--tool",
            "component1:b",
            "--dry-run",
        ]
    )
    assert code == 0
    assert err == ""
    assert payload["status"] == "success"
    args = payload["data"]["args"]
    assert args["target"] == "component1:a"
    assert args["tool"] == "component1:b"
