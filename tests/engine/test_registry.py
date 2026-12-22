from __future__ import annotations

import pytest

from cst_studio_cli.engine.tools import geometry  # noqa: F401  (registers tools)
from cst_studio_cli.engine.tools import registry
from cst_studio_cli.engine.tools.registry import all_tools, get_tool, tool


class DummyInput(registry.ToolInput):
    value: int = 0


def test_registry_lookup_by_slug_and_path() -> None:
    by_slug = get_tool("geometry-create-brick")
    by_path = get_tool("geometry create brick")
    assert by_slug is by_path
    assert by_slug.path == ("geometry", "create", "brick")
    assert by_slug.requires_project is True
    with pytest.raises(KeyError):
        get_tool("no-such-tool")
    with pytest.raises(KeyError):
        get_tool("  ")


def test_tool_decorator_rejects_bad_handlers() -> None:
    with pytest.raises(ValueError):
        tool(path=(), description="x")

    def wrong_input(value: str) -> dict:  # noqa: ANN001, ARG001
        return {}

    with pytest.raises(TypeError):
        tool(path=("_test", "bad", "input"), description="x")(wrong_input)

    def handler(args: DummyInput) -> dict:  # noqa: ANN001, ARG001
        return {}

    name = "_test-dummy"
    try:
        registered = tool(path=("_test", "dummy"), description="test tool")(handler)
        assert registered is handler
        assert get_tool(name).requires_project is False
        with pytest.raises(ValueError):
            tool(path=("_test", "dummy"), description="dup")(handler)
    finally:
        registry._TOOLS.pop(name, None)


def test_all_tools_sorted_unique() -> None:
    tools = all_tools()
    names = [item.name for item in tools]
    assert len(names) == len(set(names))
    paths = [item.path for item in tools]
    assert paths == sorted(paths)
    assert "geometry-create-brick" in names
