from __future__ import annotations

import base64
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from cst_studio_cli.engine.tools.registry import ToolContext, get_tool


def run_tool(name: str, payload: dict, *, project: object = None) -> dict:
    tool_def = get_tool(name)
    args = tool_def.input_model.model_validate(payload)
    return tool_def.handler(args, ToolContext(project=project))


class FakePlot:
    def __init__(self) -> None:
        self.calls: list[tuple] = []

    def RestoreView(self, name: str) -> None:
        self.calls.append(("RestoreView", name))

    def ZoomToStructure(self) -> None:
        self.calls.append(("ZoomToStructure",))

    def Update(self) -> None:
        self.calls.append(("Update",))

    def ExportImage(self, path: str, width: int, height: int) -> None:
        self.calls.append(("ExportImage", path, width, height))
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"PNG")


class FakeCaptureProject:
    def __init__(self) -> None:
        self.plot = FakePlot()
        self.modeler = SimpleNamespace(Plot=self.plot)


def test_capture_view_single_preset_save(tmp_path: Path) -> None:
    project = FakeCaptureProject()
    out_dir = tmp_path / "shots"
    result = run_tool(
        "project capture-view",
        {
            "project_path": str(tmp_path / "proj" / "demo.cst"),
            "output_dir": str(out_dir),
            "output_prefix": "snap",
            "preset_name": "Isometric",
            "image_width": 640,
            "image_height": 480,
        },
        project=project,
    )
    image_path = Path(result["image_path"])
    metadata_path = Path(result["metadata_path"])
    assert image_path.is_file()
    assert image_path.parent == out_dir
    assert image_path.name.startswith("snap_")
    assert image_path.suffix == ".png"
    assert metadata_path.is_file()
    saved = json.loads(metadata_path.read_text(encoding="utf-8"))
    assert saved["view_type"] == "preset"
    assert saved["view_params"]["preset_name"] == "Isometric"
    assert saved["image_size"] == {"width": 640, "height": 480}
    assert saved["project_path"] == str(
        (tmp_path / "proj" / "demo.cst").resolve()
    )
    assert "timestamp" in saved

    calls = project.plot.calls
    assert calls[0] == ("RestoreView", "Perspective")
    assert ("ZoomToStructure",) in calls
    export = [call for call in calls if call[0] == "ExportImage"][0]
    assert export[1] == str(image_path)
    assert export[2:] == (640, 480)


def test_capture_view_batch_inline_both_and_default_dir(tmp_path: Path) -> None:
    project = FakeCaptureProject()
    out_dir = tmp_path / "batch"
    result = run_tool(
        "project capture-view",
        {
            "project_path": str(tmp_path / "demo.cst"),
            "output_dir": str(out_dir),
            "preset_name": "Front,Top",
        },
        project=project,
    )
    assert result["multi"] is True
    assert result["total"] == 2
    assert result["count"] == 2
    assert len(result["results"]) == 2
    names = [Path(entry["image_path"]).name for entry in result["results"]]
    assert names[0].startswith("view_front_")
    assert names[1].startswith("view_top_")
    restored = [call[1] for call in project.plot.calls if call[0] == "RestoreView"]
    assert restored == ["Front", "Top"]

    inline_project = FakeCaptureProject()
    result = run_tool(
        "project capture-view",
        {
            "project_path": str(tmp_path / "run" / "projects" / "working.cst"),
            "mode": "inline",
            "preset_name": "Top",
        },
        project=inline_project,
    )
    assert result["image_path"] is None
    assert result["metadata_path"] is None
    assert result["image_data_base64"] == base64.b64encode(b"PNG").decode("ascii")

    both_project = FakeCaptureProject()
    result = run_tool(
        "project capture-view",
        {
            "project_path": str(tmp_path / "run" / "projects" / "working.cst"),
            "mode": "both",
            "preset_name": "Front",
        },
        project=both_project,
    )
    expected_dir = tmp_path / "run" / "exports" / "screenshots"
    assert Path(result["image_path"]).parent == expected_dir
    assert result["image_data_base64"] == base64.b64encode(b"PNG").decode("ascii")


def test_capture_view_errors(tmp_path: Path) -> None:
    project = FakeCaptureProject()
    base = {"project_path": str(tmp_path / "demo.cst"), "output_dir": str(tmp_path / "x")}
    with pytest.raises(ValueError, match="Invalid preset"):
        run_tool("project capture-view", {**base, "preset_name": "Bogus"}, project=project)
    with pytest.raises(ValueError, match="custom view not supported"):
        run_tool("project capture-view", {**base, "view_type": "custom"}, project=project)
    with pytest.raises(ValidationError):
        run_tool("project capture-view", {**base, "zoom": 0}, project=project)
    with pytest.raises(RuntimeError, match="no Plot object"):
        run_tool("project capture-view", base, project=object())
