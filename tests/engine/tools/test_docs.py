from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from cst_studio_cli.engine.tools.registry import ToolContext, get_tool


def run(name: str, payload: dict):
    tool_def = get_tool(name)
    args = tool_def.input_model.model_validate(payload)
    return tool_def.handler(args, ToolContext())


@pytest.fixture
def help_tree(tmp_path: Path, monkeypatch) -> Path:
    root = tmp_path / "Online Help"
    python_dir = root / "Python"
    python_dir.mkdir(parents=True)
    (python_dir / "extrude.html").write_text(
        "<html><head><title>Polygon ExtrudeCurve</title></head><body>"
        "<p>Use ExtrudeCurve with a Polygon3D profile; call Create.</p>"
        "<script>hidden token zzz</script>"
        "<p>" + ("Detailed documentation text. " * 10) + "</p>"
        "</body></html>",
        encoding="utf-8",
    )
    vba_dir = root / "mergedProjects" / "VBA_3D"
    vba_dir.mkdir(parents=True)
    (vba_dir / "brick.htm").write_text(
        "<html><head><title>Brick Object</title></head><body>"
        "<p>Defines a rectangular brick.</p>"
        "<p>Reset</p><p>Name ( name brickname )</p><p>Create</p>"
        "</body></html>",
        encoding="utf-8",
    )
    static_dir = python_dir / "_static"
    static_dir.mkdir()
    (static_dir / "noise.html").write_text(
        "<html><head><title>Polygon ExtrudeCurve noise</title></head>"
        "<body>noise</body></html>",
        encoding="utf-8",
    )
    (python_dir / "search.html").write_text(
        "<html><head><title>search</title></head><body>search</body></html>",
        encoding="utf-8",
    )
    (python_dir / "note.txt").write_text("not help", encoding="utf-8")
    (tmp_path / "secret.html").write_text(
        "<html><body>secret</body></html>", encoding="utf-8"
    )
    monkeypatch.setenv("CST_HELP_ROOT", str(root))
    monkeypatch.delenv("CST_INSTALL_ROOT", raising=False)
    return root


def test_docs_search(help_tree: Path) -> None:
    result = run("docs search", {"query": "Polygon ExtrudeCurve"})
    assert result["indexed_topics"] == 2
    assert result["query_words"] == ["polygon", "extrudecurve"]
    assert result["count"] == 1
    assert result["topics"] == ["Python/extrude.html"]
    entry = result["results"][0]
    assert entry["title"] == "Polygon ExtrudeCurve"
    assert entry["match"] == "title"
    assert "ExtrudeCurve" in entry["snippet"]
    assert result["help_root"] == str(help_tree.resolve())
    assert result["installation"] == str(help_tree.resolve().parent)

    # Multi-word AND semantics: title word + body word.
    result = run("docs search", {"query": "brick reset"})
    assert result["count"] == 1
    assert result["topics"] == ["mergedProjects/VBA_3D/brick.htm"]
    assert result["results"][0]["match"] == "title+body"

    # Script text is skipped from the index.
    assert run("docs search", {"query": "zzz"})["count"] == 0

    # Words must all match the same topic.
    assert run("docs search", {"query": "brick extrude"})["count"] == 0

    result = run("docs search", {"query": "create", "max_results": 1})
    assert result["count"] == 2
    assert len(result["topics"]) == 1

    with pytest.raises(ValueError, match="topic name"):
        run("docs search", {"query": "!!!"})
    with pytest.raises(ValidationError):
        run("docs search", {"query": ""})
    with pytest.raises(ValidationError):
        run("docs search", {"query": "brick", "max_results": 0})


def test_docs_read_pagination_and_validation(help_tree: Path) -> None:
    full = run("docs read", {"topic": "Python/extrude.html"})
    assert "Use ExtrudeCurve with a Polygon3D profile" in full["text"]
    assert full["next_offset"] is None
    assert full["total_chars"] == len(full["text"])
    assert full["offset"] == 0
    assert full["topic"] == "Python/extrude.html"

    first = run(
        "docs read", {"topic": "Python/extrude.html", "offset": 0, "max_chars": 100}
    )
    assert len(first["text"]) == 100
    assert first["next_offset"] == 100
    second = run(
        "docs read",
        {
            "topic": "Python/extrude.html",
            "offset": first["next_offset"],
            "max_chars": 20000,
        },
    )
    assert second["next_offset"] is None
    assert first["text"] + second["text"] == full["text"]

    with pytest.raises(ValueError, match="inside the installed Online Help"):
        run("docs read", {"topic": "../secret.html"})
    with pytest.raises(ValueError, match="inside the installed Online Help"):
        run("docs read", {"topic": "Python/note.txt"})
    with pytest.raises(FileNotFoundError):
        run("docs read", {"topic": "Python/missing.html"})
    with pytest.raises(ValidationError):
        run("docs read", {"topic": "Python/extrude.html", "offset": -1})
    with pytest.raises(ValidationError):
        run("docs read", {"topic": "Python/extrude.html", "max_chars": 10})


def test_docs_root_resolution(help_tree: Path, monkeypatch) -> None:
    # CST_INSTALL_ROOT -> <root>/Online Help
    monkeypatch.delenv("CST_HELP_ROOT")
    monkeypatch.setenv("CST_INSTALL_ROOT", str(help_tree.parent))
    result = run("docs search", {"query": "brick"})
    assert result["topics"] == ["mergedProjects/VBA_3D/brick.htm"]

    # Neither variable set and discovery disabled
    monkeypatch.delenv("CST_INSTALL_ROOT")
    monkeypatch.setenv("CST_DISCOVER", "0")
    with pytest.raises(FileNotFoundError, match="CST installation not found"):
        run("docs search", {"query": "brick"})
    monkeypatch.delenv("CST_DISCOVER")

    # Install root without Online Help
    monkeypatch.setenv("CST_INSTALL_ROOT", str(help_tree.parent / "missing"))
    with pytest.raises(FileNotFoundError, match="not found"):
        run("docs read", {"topic": "Python/extrude.html"})


def test_docs_vba(help_tree: Path) -> None:
    result = run("docs vba", {"object_name": "Brick"})
    assert result["object_name"] == "Brick"
    assert result["category"] == "geometry"
    assert result["methods"]
    assert result["usage_example"].startswith("With Brick")
    assert result["topic"] == "mergedProjects/VBA_3D/brick.htm"
    result = run("docs vba", {"object_name": "brick"})
    assert result["object_name"] == "Brick"
    with pytest.raises(ValueError, match="not found"):
        run("docs vba", {"object_name": "NoSuchObject"})
    with pytest.raises(ValidationError):
        run("docs vba", {"object_name": ""})
