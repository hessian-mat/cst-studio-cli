from __future__ import annotations

import contextlib
import importlib
import io
from pathlib import Path
from typing import Any

from . import install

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


def _load_project(
    project_path: str | Path,
    *,
    subproject: str | None = None,
) -> tuple[Any, Path]:
    path = _resolve(project_path)
    if not path.is_file():
        raise FileNotFoundError(f"project file does not exist: {path}")
    results = _results_module()
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            project = results.ProjectFile(str(path), allow_interactive=False)
    except Exception as exc:  # noqa: BLE001
        message = str(exc)
        interactive_hint = (
            "opened in CST" in message or "allow_interactive" in message
        )
        if not interactive_hint:
            raise RuntimeError(
                f"could not open results project {path}: {message}"
            ) from exc
        # cst.results refuses to read a project that is open in CST; retry through
        # the running CST instance instead of failing.
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                project = results.ProjectFile(str(path), allow_interactive=True)
        except Exception as retry_exc:  # noqa: BLE001
            raise RuntimeError(
                f"could not open results project {path}: {message}; reading it "
                f"from the open CST project also failed: {retry_exc}. "
                "Hint: close the project in CST and retry."
            ) from retry_exc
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


def list_subprojects(project_path: str) -> dict[str, Any]:
    project, path = _load_project(project_path)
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
    module_type: str = "3d",
    subproject: str | None = None,
    run_ids: bool = False,
) -> dict[str, Any]:
    project, path = _load_project(
        project_path,
        subproject=subproject,
    )
    module, normalized = _result_module(project, module_type)
    try:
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
    entries: list[dict[str, Any]] = []
    for item in items:
        entry: dict[str, Any] = {"result_path": item}
        if run_ids:
            try:
                entry["run_ids"] = [
                    int(value) for value in (module.get_run_ids(item) or [])
                ]
            except Exception:  # noqa: BLE001
                entry["run_ids"] = []
        entries.append(entry)
    return {
        "project_path": str(path),
        "module_type": normalized,
        "result_path": result_path,
        "count": len(entries),
        "items": entries,
    }


def list_runs(
    project_path: str,
    *,
    result_path: str | None = None,
    module_type: str = "3d",
    subproject: str | None = None,
) -> dict[str, Any]:
    project, path = _load_project(
        project_path,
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


def show_parameters(
    project_path: str,
    run_id: int,
    *,
    module_type: str = "3d",
    subproject: str | None = None,
) -> dict[str, Any]:
    project, path = _load_project(
        project_path,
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


def _as_series(value: Any) -> list[Any]:
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        return list(value)
    try:
        return list(value)
    except TypeError:
        return [value]


def get_1d(
    project_path: str,
    result_path: str,
    *,
    run_id: int = 0,
    module_type: str = "3d",
    subproject: str | None = None,
    max_points: int | None = None,
) -> dict[str, Any]:
    project, path = _load_project(
        project_path,
        subproject=subproject,
    )
    module, normalized = _result_module(project, module_type)
    try:
        item = module.get_result_item(result_path, run_id=int(run_id), load_impedances=True)
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(
            f"could not read result item {result_path!r}: {exc}"
        ) from exc
    xdata = _as_series(item.get_xdata())
    ydata = _as_series(item.get_ydata())
    length = min(len(xdata), len(ydata)) if xdata else len(ydata)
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
    return payload


__all__ = [
    "get_1d",
    "list_items",
    "list_runs",
    "list_subprojects",
    "serialize_value",
    "show_parameters",
]
