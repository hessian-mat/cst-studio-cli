from __future__ import annotations

import json

from cli_util import run_cli, run_json

from cst_studio_cli.cli.output import render_data


def test_record_lists_render_vertically() -> None:
    data = {"rows": [{"a": 1, "b": 2}, {"a": 3, "b": 4}]}
    text = render_data(data)
    assert text == (
        "rows:\n"
        "  - a: 1\n"
        "    b: 2\n"
        "  - a: 3\n"
        "    b: 4"
    )

    wide = {
        "design_environments": [
            {"pid": 6476, "exe": "x" * 200, "open_projects": []},
            {"pid": 6552, "exe": "y", "open_projects_error": "boom"},
        ]
    }
    text = render_data(wide)
    assert "design_environments:\n  - pid: 6476\n    exe: " in text
    assert "\n  - pid: 6552\n    exe: y\n" in text
    assert "    open_projects_error: boom" in text
    assert "|" not in text and "---" not in text


def test_success_envelope_is_minimal() -> None:
    code, payload, err = run_json(["python", "--code", "result = 1 + 1"])
    assert code == 0
    assert err == ""
    assert set(payload) == {"status", "data"}
    data = payload["data"]
    assert data["result"] == 2
    assert data["stdout"] == ""
    assert data["stderr"] == ""
    assert data["variables"] == {}
    assert isinstance(data["cst_imports_enabled"], bool)
    assert set(data) == {"result", "stdout", "stderr", "cst_imports_enabled", "variables"}

    code, out, _ = run_cli(["python", "--code", "result = 1 + 1", "--json"])
    assert code == 0
    assert len(out.strip().splitlines()) == 1


def test_error_envelope_and_text_mode(tmp_path, monkeypatch) -> None:
    help_root = tmp_path / "Online Help"
    help_root.mkdir()
    monkeypatch.setenv("CST_HELP_ROOT", str(help_root))
    code, payload, err = run_json(["docs", "vba", "--object-name", "NoSuchObject"])
    assert code == 1
    assert err == ""
    assert payload["status"] == "error"
    assert payload["error"]["type"] == "invalid_argument"
    assert "NoSuchObject" in payload["error"]["message"]
    assert set(payload["error"]) == {"type", "message"}

    code, out, err = run_cli(["docs", "vba", "--object-name", "NoSuchObject"])
    assert code == 1
    assert out == ""
    assert "error: invalid_argument" in err
    assert "NoSuchObject" in err


def test_default_output_is_text() -> None:
    code, out, err = run_cli(["python", "--code", "result = 1"])
    assert code == 0
    assert err == ""
    assert "result: 1" in out
    with_error = json.dumps({"unexpected": True})
    assert with_error not in out


def test_format_flag_before_after_and_precedence(monkeypatch) -> None:
    code, out, _ = run_cli(["-f", "json", "python", "--code", "result = 1"])
    assert code == 0 and json.loads(out)["data"]["result"] == 1

    code, out, _ = run_cli(["python", "--code", "result = 1", "-f", "json"])
    assert code == 0 and json.loads(out)["data"]["result"] == 1

    code, out, _ = run_cli(
        ["--json", "--format", "text", "python", "--code", "result = 1"]
    )
    assert code == 0 and json.loads(out)["data"]["result"] == 1

    code, pretty, _ = run_cli(
        ["python", "--code", "result = 1", "-f", "json-pretty"]
    )
    assert code == 0
    assert pretty.startswith('{\n  "status"')
    assert json.loads(pretty)["data"]["result"] == 1


def test_format_env_var_sets_default_and_flags_win(monkeypatch) -> None:
    monkeypatch.setenv("CST_FORMAT", "json")
    code, out, err = run_cli(["python", "--code", "result = 1"])
    assert code == 0 and err == ""
    assert json.loads(out)["data"]["result"] == 1

    # Explicit flags override the environment.
    code, out, err = run_cli(["-f", "text", "python", "--code", "result = 1"])
    assert code == 0 and err == ""
    assert "result: 1" in out

    monkeypatch.setenv("CST_FORMAT", "json-pretty")
    code, out, _ = run_cli(["python", "--code", "result = 1"])
    assert code == 0
    assert out.startswith('{\n  "status"')

    # Help output stays plain text.
    code, out, _ = run_cli(["--help"])
    assert code == 0 and "Usage: cst-cli" in out

    # Blank values behave like an unset variable.
    monkeypatch.setenv("CST_FORMAT", "   ")
    code, out, _ = run_cli(["python", "--code", "result = 1"])
    assert code == 0 and "result: 1" in out


def test_invalid_format_env_var_is_an_envelope(monkeypatch) -> None:
    monkeypatch.setenv("CST_FORMAT", "yaml")
    code, out, err = run_cli(["python", "--code", "result = 1"])
    assert code == 1 and out == ""
    assert "error: invalid_argument" in err
    assert "CST_FORMAT" in err

    # An explicit flag overrides a broken environment value.
    code, out, err = run_cli(["--json", "python", "--code", "result = 1"])
    assert code == 0 and err == ""
    assert json.loads(out)["data"]["result"] == 1

    # Errors raised before format resolution honour a valid CST_FORMAT.
    monkeypatch.setenv("CST_FORMAT", "json")
    code, out, err = run_cli(["--format", "bogus", "python", "--code", "result = 1"])
    assert code == 1 and err == ""
    assert json.loads(out)["error"]["type"] == "invalid_argument"


def test_invalid_format_value_is_an_envelope() -> None:
    code, payload, err = run_json(
        ["--format", "bogus", "python", "--code", "result = 1"]
    )
    assert code == 1
    assert err == ""
    assert payload["error"]["type"] == "invalid_argument"
    assert "--format" in payload["error"]["message"]

    code, out, err = run_cli(
        ["--format", "bogus", "python", "--code", "result = 1"]
    )
    assert code == 1
    assert out == ""
    assert "error: invalid_argument" in err
