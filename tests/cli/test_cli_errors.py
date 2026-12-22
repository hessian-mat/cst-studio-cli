from __future__ import annotations

from typing import Any

from pydantic import Field

from cli_util import run_json
from cst_studio_cli.engine.tools import registry
from cst_studio_cli.engine.tools.registry import ToolInput, tool


def test_unknown_command_is_unknown_command_envelope() -> None:
    code, payload, err = run_json(["geometry", "nope"])
    assert code == 1
    assert err == ""
    assert payload["status"] == "error"
    assert payload["error"]["type"] == "unknown_command"
    assert "nope" in payload["error"]["message"]
    assert "usage" in payload["error"]["details"]


def test_unknown_option_is_invalid_argument_envelope() -> None:
    code, payload, err = run_json(["geometry", "create", "brick", "--bogus"])
    assert code == 1
    assert err == ""
    assert payload["error"]["type"] == "invalid_argument"
    assert "--bogus" in payload["error"]["message"]
    assert payload["error"]["details"]["usage"].startswith("Usage: cst-cli")


def test_missing_meta_option_is_invalid_argument() -> None:
    code, payload, _ = run_json(["tool", "describe"])
    assert code == 1
    assert payload["error"]["type"] == "invalid_argument"


class _ProbeInput(ToolInput):
    mode: str = Field(default="ok")


def test_handler_exceptions_are_classified() -> None:
    @tool(path=("_cli_probe_errors", "run"), description="probe")
    def probe(args: _ProbeInput, ctx: Any) -> dict[str, Any]:  # noqa: ARG001
        if args.mode == "value":
            raise ValueError("bad value")
        if args.mode == "file":
            raise FileNotFoundError("missing.cst")
        if args.mode == "dep":
            raise RuntimeError("cst.interface is not importable: no cst")
        if args.mode == "runtime":
            raise RuntimeError("kernel panic")
        if args.mode == "executor":
            ctx.require_executor()
        return {"ok": True}

    try:
        expected = {
            "value": "invalid_argument",
            "file": "file_not_found",
            "dep": "dependency_unavailable",
            "runtime": "execution_failed",
        }
        for mode, error_type in expected.items():
            code, payload, err = run_json(["_cli_probe_errors", "run", "--mode", mode])
            assert code == 1
            assert err == ""
            assert payload["error"]["type"] == error_type, (mode, payload)

        code, payload, _ = run_json(["_cli_probe_errors", "run", "--mode", "ok"])
        assert code == 0
        assert payload["data"] == {"ok": True}

        # Without a project path the lazy executor has nothing to attach.
        code, payload, _ = run_json(["_cli_probe_errors", "run", "--mode", "executor"])
        assert code == 1
        assert payload["error"]["type"] == "execution_failed"
        assert "no CST project" in payload["error"]["message"]
    finally:
        registry._TOOLS.pop("_cli_probe_errors-run", None)
