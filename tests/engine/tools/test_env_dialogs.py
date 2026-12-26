from __future__ import annotations

import pytest
from pydantic import ValidationError

from cst_studio_cli.engine.core import dialogs as dialogs_core
from cst_studio_cli.engine.tools.registry import ToolContext, get_tool


def run_tool(name: str, payload: dict) -> dict:
    tool_def = get_tool(name)
    args = tool_def.input_model.model_validate(payload)
    return tool_def.handler(args, ToolContext())


def test_env_dialogs_tools(monkeypatch) -> None:
    dismissed = [
        {
            "title": "Results May Get Incompatible With Model",
            "class": "#32770",
            "texts": ["Results may get incompatible", "OK"],
            "full_text": "Results may get incompatible\nOK",
            "match": "cst_process",
            "action": "clicked_ok",
        }
    ]
    monkeypatch.setattr(dialogs_core, "dismiss_cst_dialogs", lambda: dismissed)
    monkeypatch.setattr(dialogs_core, "is_supported", lambda: True)
    result = run_tool("env dialogs dismiss", {})
    assert result["count"] == 1
    assert result["dialogs"] == dismissed
    assert result["platform_supported"] is True

    seen: dict = {}

    def fake_start(poll_interval):
        seen["poll"] = poll_interval
        return {"started": True, "pid": 123, "log_path": "watcher.log"}

    monkeypatch.setattr(dialogs_core, "start_watcher", fake_start)
    result = run_tool("env dialogs watch", {"poll_interval_seconds": 0.25})
    assert seen["poll"] == 0.25
    assert result["started"] is True
    with pytest.raises(ValidationError):
        run_tool("env dialogs watch", {"poll_interval_seconds": 0})

    monkeypatch.setattr(
        dialogs_core,
        "stop_watcher",
        lambda: {
            "stopped": True,
            "was_running": True,
            "pid": 123,
            "dismissed_count": 1,
            "log": [{"title": "CST Error"}],
        },
    )
    result = run_tool("env dialogs stop", {})
    assert result["stopped"] is True
    assert result["dismissed_count"] == 1
    assert result["log"] == [{"title": "CST Error"}]
