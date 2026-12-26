from __future__ import annotations

from cli_util import run_json


def test_tool_list_and_describe_meta() -> None:
    code, payload, _ = run_json(["tool", "list"])
    assert code == 0
    data = payload["data"]
    assert data["count"] == 143
    assert len(data["tools"]) == 143
    brick = next(item for item in data["tools"] if item["name"] == "geometry-create-brick")
    assert brick["command"] == "geometry create brick"
    assert brick["description"].startswith("Create a rectangular brick")
    assert all(item["description"] for item in data["tools"])

    code, payload, _ = run_json(["tool", "describe", "--tool", "geometry-create-brick"])
    assert code == 0
    described = payload["data"]
    assert described["name"] == "geometry-create-brick"
    assert described["command"] == "geometry create brick"
    assert described["requires_project"] is True
    properties = described["parameters"]["properties"]
    assert "x_min" in properties and "project_path" in properties

    code, payload, _ = run_json(["tool", "describe", "--tool", "no-such-tool"])
    assert code == 1
    assert payload["error"]["type"] == "unknown_command"
    assert "no-such-tool" in payload["error"]["message"]
