from __future__ import annotations

import contextlib
import importlib
import io
import json
from pathlib import Path
from typing import Any

from . import install

SPARAM_PREFIXES = ("\\S-Parameters\\", "\\Y Matrix\\", "\\Z Matrix\\")


class Result2DUnavailable(RuntimeError):
    """The installed cst.results binding exposes no 2D result API."""


class FieldResultsUnavailable(RuntimeError):
    """The installed cst.results binding cannot enumerate 2D/3D field nodes."""


def serialize_value(value: Any) -> Any:
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, complex):
        return {"real": float(value.real), "imag": float(value.imag)}
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, (list, tuple)):
        return [serialize_value(item) for item in value]
    if isinstance(value, dict):
        return {str(key): serialize_value(item) for key, item in value.items()}
    item = getattr(value, "item", None)
    if callable(item):
        try:
            return serialize_value(item())
        except Exception:  # noqa: BLE001
            pass
    tolist = getattr(value, "tolist", None)
    if callable(tolist):
        try:
            return serialize_value(tolist())
        except Exception:  # noqa: BLE001
            pass
    return str(value)


def _results_module() -> Any:
    install.enable_cst_imports()
    try:
        return importlib.import_module("cst.results")
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(f"cst.results is not importable: {exc}") from exc


def _resolve(project_path: str | Path) -> Path:
    return Path(project_path).expanduser().resolve()


def _project_open_in_cst(path: Path) -> bool:
    try:
        from . import cst as cst_core

        info = cst_core.list_design_environments()
    except Exception:  # noqa: BLE001 - detection is best-effort
        return False
    try:
        target = cst_core.normalize_project_path(str(path))
    except Exception:  # noqa: BLE001
        return False
    for env in info.get("design_environments", []) or []:
        for open_path in env.get("open_projects", []) or []:
            try:
                if cst_core.normalize_project_path(str(open_path)) == target:
                    return True
            except Exception:  # noqa: BLE001
                continue
    return False


def _load_project(
    project_path: str | Path,
    *,
    allow_interactive: bool = False,
    subproject: str | None = None,
) -> tuple[Any, Path]:
    path = _resolve(project_path)
    if not path.is_file():
        raise FileNotFoundError(f"project file does not exist: {path}")
    results = _results_module()
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            project = results.ProjectFile(
                str(path), allow_interactive=bool(allow_interactive)
            )
    except Exception as exc:  # noqa: BLE001
        message = str(exc)
        interactive_hint = (
            "opened in CST" in message or "allow_interactive" in message
        )
        if interactive_hint and not allow_interactive:
            if _project_open_in_cst(path):
                try:
                    with contextlib.redirect_stdout(io.StringIO()):
                        project = results.ProjectFile(str(path), allow_interactive=True)
                except Exception as retry_exc:  # noqa: BLE001
                    raise RuntimeError(
                        f"could not open results project {path}: {retry_exc}"
                    ) from retry_exc
            else:
                raise RuntimeError(
                    f"could not open results project {path}: {message}. "
                    "Hint: the project is open in CST; pass --allow-interactive true "
                    "or close the project first."
                ) from exc
        else:
            raise RuntimeError(
                f"could not open results project {path}: {message}"
            ) from exc
    if subproject:
        try:
            project = project.load_subproject(subproject)
        except Exception as exc:  # noqa: BLE001
            raise RuntimeError(
                f"could not load subproject {subproject!r}: {exc}"
            ) from exc
    return project, path


def _result_module(project: Any, module_type: str) -> tuple[Any, str]:
    key = str(module_type or "3d").lower()
    if key == "schematic":
        return project.get_schematic(), "schematic"
    if key == "3d":
        return project.get_3d(), "3d"
    raise ValueError("module_type must be '3d' or 'schematic'")


def _write_json(path: str | Path, payload: dict[str, Any]) -> Path:
    target = Path(path).expanduser()
    if target.suffix.lower() != ".json":
        raise ValueError("output must end with .json")
    target = target.resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return target


def list_subprojects(
    project_path: str, *, allow_interactive: bool = False
) -> dict[str, Any]:
    project, path = _load_project(
        project_path, allow_interactive=allow_interactive
    )
    try:
        subprojects = [str(item) for item in (project.list_subprojects() or [])]
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(f"could not list subprojects: {exc}") from exc
    return {
        "project_path": str(path),
        "count": len(subprojects),
        "subprojects": subprojects,
    }


def list_items(
    project_path: str,
    *,
    result_path: str | None = None,
    tree_filter: str | None = None,
    module_type: str = "3d",
    allow_interactive: bool = False,
    subproject: str | None = None,
) -> dict[str, Any]:
    project, path = _load_project(
        project_path,
        allow_interactive=allow_interactive,
        subproject=subproject,
    )
    module, normalized = _result_module(project, module_type)
    try:
        if tree_filter:
            items = [str(item) for item in module.get_tree_items(filter=tree_filter)]
        else:
            items = [str(item) for item in module.get_tree_items()]
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(f"could not list result tree items: {exc}") from exc
    if result_path:
        prefix = str(result_path).strip("\\/")
        items = [
            item
            for item in items
            if item == prefix or item.startswith(prefix + "\\")
        ]
    return {
        "project_path": str(path),
        "module_type": normalized,
        "result_path": result_path,
        "filter": tree_filter,
        "count": len(items),
        "items": items,
    }


def list_runs(
    project_path: str,
    *,
    result_path: str | None = None,
    module_type: str = "3d",
    allow_interactive: bool = False,
    subproject: str | None = None,
) -> dict[str, Any]:
    project, path = _load_project(
        project_path,
        allow_interactive=allow_interactive,
        subproject=subproject,
    )
    module, normalized = _result_module(project, module_type)
    try:
        if result_path:
            raw = module.get_run_ids(result_path)
        else:
            getter = getattr(module, "get_all_run_ids", None)
            raw = getter() if callable(getter) else []
        run_ids = [int(item) for item in (raw or [])]
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(f"could not list result run IDs: {exc}") from exc
    return {
        "project_path": str(path),
        "module_type": normalized,
        "result_path": result_path,
        "count": len(run_ids),
        "run_ids": run_ids,
    }


def list_sparams(
    project_path: str,
    *,
    module_type: str = "3d",
    allow_interactive: bool = False,
    subproject: str | None = None,
) -> dict[str, Any]:
    project, path = _load_project(
        project_path,
        allow_interactive=allow_interactive,
        subproject=subproject,
    )
    module, normalized = _result_module(project, module_type)
    try:
        items = [str(item) for item in module.get_tree_items()]
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(f"could not list result tree items: {exc}") from exc
    results: list[dict[str, Any]] = []
    for item in items:
        norm = "\\" + item
        matched = next(
            (prefix for prefix in SPARAM_PREFIXES if prefix in norm), None
        )
        if matched is None:
            continue
        kind = {"\\S-Parameters\\": "S", "\\Y Matrix\\": "Y", "\\Z Matrix\\": "Z"}[
            matched
        ]
        try:
            runs = [int(value) for value in (module.get_run_ids(item) or [])]
        except Exception:  # noqa: BLE001
            runs = []
        results.append({"result_path": item, "kind": kind, "run_ids": runs})
    return {
        "project_path": str(path),
        "module_type": normalized,
        "count": len(results),
        "results": results,
    }


def show_parameters(
    project_path: str,
    run_id: int,
    *,
    module_type: str = "3d",
    allow_interactive: bool = False,
    subproject: str | None = None,
) -> dict[str, Any]:
    project, path = _load_project(
        project_path,
        allow_interactive=allow_interactive,
        subproject=subproject,
    )
    module, normalized = _result_module(project, module_type)
    try:
        parameters = module.get_parameter_combination(int(run_id))
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(
            f"could not read parameter combination for run {run_id}: {exc}"
        ) from exc
    return {
        "project_path": str(path),
        "module_type": normalized,
        "run_id": int(run_id),
        "parameters": serialize_value(parameters),
    }


def get_1d(
    project_path: str,
    result_path: str,
    *,
    run_id: int = 0,
    module_type: str = "3d",
    load_impedances: bool = True,
    allow_interactive: bool = False,
    subproject: str | None = None,
    max_points: int | None = None,
    output: str | None = None,
) -> dict[str, Any]:
    project, path = _load_project(
        project_path,
        allow_interactive=allow_interactive,
        subproject=subproject,
    )
    module, normalized = _result_module(project, module_type)
    try:
        item = module.get_result_item(
            result_path,
            run_id=int(run_id),
            load_impedances=bool(load_impedances),
        )
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(
            f"could not read result item {result_path!r}: {exc}"
        ) from exc
    xdata = list(item.get_xdata() or [])
    ydata = list(item.get_ydata() or [])
    length = min(len(xdata), len(ydata))
    xdata = serialize_value(xdata[:length])
    ydata = serialize_value(ydata[:length])
    payload: dict[str, Any] = {
        "project_path": str(path),
        "module_type": normalized,
        "result_path": str(getattr(item, "treepath", result_path)),
        "title": str(getattr(item, "title", "")),
        "xlabel": str(getattr(item, "xlabel", "")),
        "ylabel": str(getattr(item, "ylabel", "")),
        "run_id": int(getattr(item, "run_id", run_id)),
        "length": length,
        "xdata": xdata,
        "ydata": ydata,
    }
    try:
        payload["parameter_combination"] = serialize_value(
            item.get_parameter_combination()
        )
    except Exception:  # noqa: BLE001
        pass
    if max_points is not None and int(max_points) > 0:
        returned = max(0, min(length, int(max_points)))
        payload["xdata"] = xdata[:returned]
        payload["ydata"] = ydata[:returned]
        payload.update(
            {
                "returned_points": returned,
                "truncated": returned < length,
                "max_points": int(max_points),
            }
        )
    if output:
        target = _write_json(output, payload)
        payload["output"] = str(target)
    return payload


def export_sparams(
    project_path: str,
    output: str,
    *,
    run_id: int = 0,
    result_path: str | None = None,
    response_port: int | None = None,
    excitation_port: int | None = None,
    module_type: str = "3d",
    allow_interactive: bool = False,
    subproject: str | None = None,
) -> dict[str, Any]:
    if not result_path:
        if response_port is None or excitation_port is None:
            raise ValueError(
                "provide result_path or both response_port and excitation_port"
            )
        result_path = f"1D Results\\S-Parameters\\S{response_port},{excitation_port}"
    payload = get_1d(
        project_path,
        result_path,
        run_id=run_id,
        module_type=module_type,
        allow_interactive=allow_interactive,
        subproject=subproject,
    )
    target = _write_json(output, payload)
    return {
        "project_path": payload["project_path"],
        "module_type": payload["module_type"],
        "result_path": payload["result_path"],
        "run_id": payload["run_id"],
        "point_count": len(payload["xdata"]),
        "output": str(target),
    }


def get_2d(
    project_path: str,
    result_path: str,
    *,
    module_type: str = "3d",
    allow_interactive: bool = False,
    subproject: str | None = None,
    output: str | None = None,
) -> dict[str, Any]:
    project, path = _load_project(
        project_path,
        allow_interactive=allow_interactive,
        subproject=subproject,
    )
    module, normalized = _result_module(project, module_type)
    getter = getattr(module, "get_result2d_item", None)
    if not callable(getter):
        raise Result2DUnavailable(
            "cst.results does not expose 2D result items on this CST version"
        )
    try:
        item = getter(result_path)
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(
            f"could not read 2D result item {result_path!r}: {exc}"
        ) from exc
    payload: dict[str, Any] = {
        "project_path": str(path),
        "module_type": normalized,
        "result_path": result_path,
    }
    for attribute in (
        "title",
        "xlabel",
        "ylabel",
        "xunit",
        "yunit",
        "dataunit",
        "xmin",
        "xmax",
        "ymin",
        "ymax",
        "nx",
        "ny",
    ):
        if hasattr(item, attribute):
            payload[attribute] = serialize_value(getattr(item, attribute))
    for method_name, key in (
        ("get_xpositions", "xpositions"),
        ("get_ypositions", "ypositions"),
        ("get_data", "data"),
    ):
        method = getattr(item, method_name, None)
        if callable(method):
            payload[key] = serialize_value(method())
    if output:
        target = _write_json(output, payload)
        payload["output"] = str(target)
    return payload


_FIELD_TYPE_KIND = {
    "Efield2D": "e-field",
    "Efield2DTD": "e-field",
    "Efield3D": "e-field",
    "Efield3DTD": "e-field",
    "Efield3D_tet": "e-field",
    "Efield3D_srf": "e-field",
    "Hfield2D": "h-field",
    "Hfield2DTD": "h-field",
    "Hfield3D": "h-field",
    "Hfield3DTD": "h-field",
    "Hfield3D_tet": "h-field",
    "Hfield3D_srf": "h-field",
    "SurfaceCurrent": "surface-current",
    "SurfaceCurrentTD": "surface-current",
    "SurfaceCurrent_tet": "surface-current",
    "SurfaceCurrent_srf": "surface-current",
    "Pfield2D": "power-flow",
    "Pfield2DTD": "power-flow",
    "Pfield3D": "power-flow",
    "Pfield3DTD": "power-flow",
    "Pfield3D_tet": "power-flow",
    "Current3D": "current-density",
    "Current3DTD": "current-density",
    "Current3D_tet": "current-density",
    "PowerLoss3D": "power-loss-density",
    "PowerLoss3DTD": "power-loss-density",
    "PowerLoss3D_tet": "power-loss-density",
}


def list_fields(
    project_path: str,
    *,
    module_type: str = "3d",
    allow_interactive: bool = False,
    subproject: str | None = None,
) -> dict[str, Any]:
    project, path = _load_project(
        project_path,
        allow_interactive=allow_interactive,
        subproject=subproject,
    )
    module, normalized = _result_module(project, module_type)
    items: list[str] | None = None
    last_error: Exception | None = None
    for filter_name in ("2D/3D", "2D/3D recursive"):
        try:
            items = [
                str(item)
                for item in module.get_tree_items(filter=filter_name)
            ]
            break
        except Exception as exc:  # noqa: BLE001
            last_error = exc
    if items is None:
        raise FieldResultsUnavailable(
            f"cst.results cannot enumerate 2D/3D field nodes: {last_error}"
        )
    results: list[dict[str, Any]] = []
    for result_path in items:
        result_type: str | None = None
        backing_files: list[str] = []
        item = None
        for getter in (
            lambda: module.get_result_item(result_path, run_id=0),
            lambda: module.get_result_item(result_path),
        ):
            try:
                item = getter()
                break
            except Exception:  # noqa: BLE001
                item = None
        if item is not None:
            for name in ("get_result_type", "result_type"):
                attribute = getattr(item, name, None)
                if callable(attribute):
                    try:
                        attribute = attribute()
                    except Exception:  # noqa: BLE001
                        attribute = None
                if isinstance(attribute, str) and attribute:
                    result_type = attribute
                    break
            for name in ("get_backing_files", "backing_files"):
                attribute = getattr(item, name, None)
                if callable(attribute):
                    try:
                        attribute = attribute()
                    except Exception:  # noqa: BLE001
                        attribute = None
                if attribute:
                    backing_files = [str(value) for value in attribute]
                    break
        results.append(
            {
                "result_path": result_path,
                "result_type": result_type,
                "field_kind": _FIELD_TYPE_KIND.get(result_type or ""),
                "backing_files": backing_files,
            }
        )
    return {
        "project_path": str(path),
        "module_type": normalized,
        "source": "cst.results",
        "count": len(results),
        "results": results,
    }


__all__ = [
    "FieldResultsUnavailable",
    "Result2DUnavailable",
    "export_sparams",
    "get_1d",
    "get_2d",
    "list_fields",
    "list_items",
    "list_runs",
    "list_sparams",
    "list_subprojects",
    "serialize_value",
    "show_parameters",
]
