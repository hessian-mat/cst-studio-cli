from __future__ import annotations

import base64
import json
import tempfile
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

VALID_PRESETS = frozenset(
    {"Front", "Back", "Top", "Bottom", "Left", "Right", "Isometric", "Perspective"}
)
_RESERVED_VIEWS = {"Isometric": "Perspective"}


def _plot_object(project: Any) -> Any:
    for attribute in ("modeler", "model3d"):
        target = getattr(project, attribute, None)
        plot = getattr(target, "Plot", None)
        if plot is not None:
            return plot
    raise RuntimeError("project exposes no Plot object for view capture")


def _safe_prefix(prefix: str | None) -> str:
    text = str(prefix or "view").strip()
    cleaned = "".join(
        character if (character.isalnum() or character in "._-") else "_"
        for character in text
    ).strip("._-")
    return cleaned[:80] or "view"


def _default_output_dir(project_path: str) -> Path:
    path = Path(project_path).expanduser().resolve()
    if path.parent.name.lower() == "projects":
        return path.parent.parent / "exports" / "screenshots"
    return path.parent / "exports" / "screenshots"


def _capture_one(
    plot: Any,
    *,
    project_path: str,
    out_dir: Path,
    prefix: str,
    preset_name: str,
    batch: bool,
    mode: str,
    image_width: int,
    image_height: int,
    view_type: str,
    zoom: float,
) -> dict[str, Any]:
    reserved = _RESERVED_VIEWS.get(preset_name, preset_name)
    plot.RestoreView(reserved)
    zoom_to_structure = getattr(plot, "ZoomToStructure", None)
    if callable(zoom_to_structure):
        zoom_to_structure()
    update = getattr(plot, "Update", None)
    if callable(update):
        try:
            update()
        except Exception:  # noqa: BLE001 - Update is best-effort
            pass
    image_size = {"width": int(image_width), "height": int(image_height)}
    view_params = {
        "preset_name": preset_name,
        "azimuth": None,
        "elevation": None,
        "zoom": float(zoom),
    }
    absolute_project = str(Path(project_path).expanduser().resolve())
    timestamp = datetime.now()
    stamp = timestamp.strftime("%Y%m%d_%H%M%S")
    if mode == "inline":
        temp_path = (
            Path(tempfile.gettempdir())
            / f"cst_capture_{uuid.uuid4().hex}.png"
        )
        try:
            plot.ExportImage(str(temp_path), image_width, image_height)
            if not temp_path.is_file():
                raise RuntimeError("CST did not create the captured image")
            encoded = base64.b64encode(temp_path.read_bytes()).decode("ascii")
        finally:
            try:
                temp_path.unlink(missing_ok=True)
            except OSError:
                pass
        return {
            "project_path": absolute_project,
            "image_path": None,
            "metadata_path": None,
            "view_type": view_type,
            "view_params": view_params,
            "mode": mode,
            "image_size": image_size,
            "image_data_base64": encoded,
        }
    effective_prefix = f"{prefix}_{preset_name.lower()}" if batch else prefix
    png_path = out_dir / f"{effective_prefix}_{stamp}.png"
    json_path = png_path.with_suffix(".json")
    plot.ExportImage(str(png_path), image_width, image_height)
    if not png_path.is_file():
        raise RuntimeError(f"CST did not create the image file: {png_path}")
    payload: dict[str, Any] = {
        "project_path": absolute_project,
        "image_path": str(png_path.resolve()),
        "metadata_path": str(json_path.resolve()),
        "view_type": view_type,
        "view_params": view_params,
        "mode": mode,
        "image_size": image_size,
    }
    metadata = {
        **payload,
        "timestamp": timestamp.isoformat(timespec="seconds"),
    }
    try:
        json_path.write_text(
            json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    except OSError:
        pass
    if mode == "both":
        try:
            payload["image_data_base64"] = base64.b64encode(
                png_path.read_bytes()
            ).decode("ascii")
        except OSError:
            pass
    return payload


def capture_views(
    project: Any,
    *,
    project_path: str,
    output_dir: str | None = None,
    output_prefix: str = "view",
    preset_name: str = "Isometric",
    view_type: str = "preset",
    azimuth: float = 45.0,
    elevation: float = 30.0,
    zoom: float = 1.0,
    mode: str = "save",
    image_width: int = 1920,
    image_height: int = 1080,
) -> dict[str, Any]:
    if view_type not in {"preset", "custom"}:
        raise ValueError("view_type must be 'preset' or 'custom'")
    if view_type == "custom":
        raise ValueError(
            "custom view not supported: CST exposes no azimuth/elevation camera "
            "control; use view_type='preset'"
        )
    if zoom <= 0:
        raise ValueError(f"zoom must be > 0, got {zoom}")
    if mode not in {"save", "inline", "both"}:
        raise ValueError("mode must be 'save', 'inline', or 'both'")
    presets = [part.strip() for part in str(preset_name).split(",") if part.strip()]
    if not presets:
        raise ValueError("preset_name must name at least one preset")
    for name in presets:
        if name not in VALID_PRESETS:
            raise ValueError(
                f"Invalid preset '{name}'; must be one of {sorted(VALID_PRESETS)}"
            )
    plot = _plot_object(project)
    out_dir = (
        Path(output_dir).expanduser().resolve()
        if output_dir
        else _default_output_dir(project_path)
    )
    if mode != "inline":
        out_dir.mkdir(parents=True, exist_ok=True)
    prefix = _safe_prefix(output_prefix)
    batch = len(presets) > 1
    results = [
        _capture_one(
            plot,
            project_path=project_path,
            out_dir=out_dir,
            prefix=prefix,
            preset_name=name,
            batch=batch,
            mode=mode,
            image_width=image_width,
            image_height=image_height,
            view_type=view_type,
            zoom=zoom,
        )
        for name in presets
    ]
    if not batch:
        return results[0]
    return {
        "project_path": str(Path(project_path).expanduser().resolve()),
        "multi": True,
        "total": len(results),
        "count": len(results),
        "output_dir": str(out_dir),
        "results": results,
    }


__all__ = ["VALID_PRESETS", "capture_views"]
