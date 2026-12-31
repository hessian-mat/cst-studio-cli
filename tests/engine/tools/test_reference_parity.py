from __future__ import annotations

import importlib.util
from pathlib import Path

from cst_studio_cli.engine.tools import all_tools, get_tool

REPO_ROOT = Path(__file__).resolve().parents[3]
REFERENCE_PATH = REPO_ROOT / "docs" / "reference.md"
GENERATOR_PATH = REPO_ROOT / "scripts" / "gen_reference.py"
META_COMMANDS = {
    "tool list",
    "tool describe",
    "skills install",
    "skills update",
    "skills status",
    "skills uninstall",
    "skills path",
}


def _load_generator():
    spec = importlib.util.spec_from_file_location("gen_reference", GENERATOR_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _documented_commands() -> list[str]:
    return [
        line[4:].strip()
        for line in REFERENCE_PATH.read_text(encoding="utf-8").splitlines()
        if line.startswith("### ")
    ]


def test_reference_matches_generator() -> None:
    generator = _load_generator()
    assert REFERENCE_PATH.read_text(encoding="utf-8") == generator.render_reference(), (
        "docs/reference.md is stale; run: python scripts/gen_reference.py"
    )


def test_reference_lists_every_command_once() -> None:
    documented = _documented_commands()
    assert len(documented) == len(set(documented))
    unique = set(documented)
    registered = {" ".join(item.path) for item in all_tools()}
    assert unique == registered | META_COMMANDS
    assert len(all_tools()) == 164
    assert "boundary unit-cell" in unique
    assert "geometry create brick" in unique
    assert "tool template" not in unique


def test_every_documented_tool_is_resolvable() -> None:
    for command in _documented_commands():
        if command in META_COMMANDS:
            continue
        assert get_tool(command).path == tuple(command.split())


def test_reference_covers_each_group() -> None:
    text = REFERENCE_PATH.read_text(encoding="utf-8")
    groups = {item.path[0] for item in all_tools()} | {"tool"}
    for group in groups:
        assert f"\n## {group}\n" in text
        assert f"### {group} " in text or f"### {group}\n" in text
    counts = {
        "geometry": 43,
        "material": 6,
        "vba": 3,
        "boundary": 8,
        "solver": 11,
        "mesh": 11,
        "port": 8,
        "monitor": 6,
        "parameter": 5,
        "project": 17,
        "result": 5,
        "simulation": 10,
        "env": 6,
        "session": 3,
        "docs": 3,
        "ds": 12,
        "pick": 4,
    }
    for group, expected in counts.items():
        actual = sum(1 for item in all_tools() if item.path[0] == group)
        assert actual == expected, f"{group}: expected {expected}, found {actual}"
