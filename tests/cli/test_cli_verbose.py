from __future__ import annotations

import json
from typing import Any

from pydantic import Field

from cli_util import run_cli
from cst_studio_cli.engine.tools import registry
from cst_studio_cli.engine.tools.helper import show_vba
from cst_studio_cli.engine.tools.registry import ToolInput, tool


class _ProbeInput(ToolInput):
    mode: str = Field(default="vba")


def test_verbose_echoes_vba_to_stderr() -> None:
    @tool(path=("_cli_probe_verbose", "run"), description="probe")
    def probe(args: _ProbeInput, ctx: Any) -> dict[str, Any]:
        show_vba(ctx, "With Probe\n  .Reset\nEnd With", label="probe")
        return {"ok": True}

    try:
        # Accepted before the command; stdout keeps the normal envelope.
        code, out, err = run_cli(["-v", "_cli_probe_verbose", "run", "--mode", "vba"])
        assert code == 0
        assert "ok: yes" in out
        assert err.splitlines()[0] == "probe" and "With Probe" in err and ".Reset" in err
        assert "[vba]" not in err

        # Accepted after the command, with long and short spelling.
        code, out, err = run_cli(["_cli_probe_verbose", "run", "--mode", "vba", "--verbose"])
        assert code == 0 and "With Probe" in err
        code, out, err = run_cli(["_cli_probe_verbose", "run", "--mode", "vba", "-v", "--json"])
        assert code == 0 and json.loads(out)["data"] == {"ok": True}
        assert "probe" in err and "[vba]" not in err

        # Silent without the flag.
        code, out, err = run_cli(["_cli_probe_verbose", "run", "--mode", "vba"])
        assert code == 0 and err == ""
    finally:
        registry._TOOLS.pop("_cli_probe_verbose-run", None)
