from __future__ import annotations

from typing import Any

from pydantic import Field

from ..core import helpdocs
from .registry import ToolContext, ToolInput, tool
from .vba import build_usage_example, find_vba_object, load_vba_reference


class DocsSearchInput(ToolInput):
    query: str = Field(
        min_length=1,
        description="Search query words (all words must appear, case-insensitive).",
    )
    max_results: int = Field(
        default=15, ge=1, le=50, description="Maximum number of results to return."
    )


class DocsReadInput(ToolInput):
    topic: str = Field(
        min_length=1, description="Help topic path (relative to the Online Help root)."
    )
    offset: int = Field(
        default=0, ge=0, description="Character offset to start reading from."
    )
    max_chars: int = Field(
        default=10000, ge=100, le=20000, description="Maximum characters to return."
    )


class DocsVbaInput(ToolInput):
    object_name: str = Field(min_length=1, description="CST VBA object name.")


@tool(
    path=("docs", "search"),
    description="Full-text search of the installed official CST Python/VBA help offline.",
)
def docs_search(args: DocsSearchInput, ctx: ToolContext) -> dict[str, Any]:
    return helpdocs.search_help(args.query, limit=args.max_results)


@tool(
    path=("docs", "read"),
    description="Read a paginated official local CST help topic.",
)
def docs_read(args: DocsReadInput, ctx: ToolContext) -> dict[str, Any]:
    return helpdocs.read_help(args.topic, offset=args.offset, max_chars=args.max_chars)


@tool(
    path=("docs", "vba"),
    description="Get VBA reference documentation for a CST object.",
)
def docs_vba(args: DocsVbaInput, ctx: ToolContext) -> dict[str, Any]:
    found = find_vba_object(args.object_name)
    if found is None:
        available = sorted(
            name
            for objects in load_vba_reference().values()
            for name in objects
        )
        preview = ", ".join(available[:20]) + ("..." if len(available) > 20 else "")
        raise ValueError(
            f"VBA object '{args.object_name}' not found in the installed CST Online Help; "
            f"available objects include: {preview}"
        )
    category, name, data = found
    methods = list(data.get("methods", []))
    result = {
        "object_name": name,
        "category": category,
        "description": data.get("description", ""),
        "methods": methods,
        "usage_example": build_usage_example(name, methods),
    }
    if data.get("topic"):
        result["topic"] = data["topic"]
    return result


__all__ = [
    "DocsReadInput",
    "DocsSearchInput",
    "DocsVbaInput",
    "docs_read",
    "docs_search",
    "docs_vba",
]
