from __future__ import annotations

from typing import Any

from pydantic import Field

from cli_util import run_json
from cst_studio_cli.engine.tools import registry
from cst_studio_cli.engine.tools.registry import ToolInput, tool


class _ProbeInput(ToolInput):
    mode: str = Field(default="ok")


def test_dry_run_validates_arguments_without_invoking_handler() -> None:
    invoked: list[str] = []

    @tool(path=("_cli_probe_dry_run", "run"), description="probe")
    def probe(args: _ProbeInput, ctx: Any) -> dict[str, Any]:  # noqa: ARG001
        invoked.append(args.mode)
        raise RuntimeError("handler must not run during --dry-run")

    try:
        code, payload, err = run_json(
            ["_cli_probe_dry_run", "run", "--mode", "runtime", "--dry-run"]
        )
        assert code == 0
        assert err == ""
        assert payload["data"]["dry_run"] is True
        assert payload["data"]["args"] == {"mode": "runtime"}
        assert invoked == []
    finally:
        registry._TOOLS.pop("_cli_probe_dry_run-run", None)
