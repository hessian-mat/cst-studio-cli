from __future__ import annotations

import importlib
import os
import time
from pathlib import Path
from typing import Any

from .process import list_cst_processes

_PROJECT_FACTORIES = {
    "mws": "new_mws",
    "ems": "new_ems",
    "ps": "new_ps",
    "mps": "new_mps",
    "cs": "new_cs",
    "pcbs": "new_pcbs",
    "ds": "new_ds",
}


def abs_project_path(path: str | Path) -> str:
    return os.path.abspath(os.path.expanduser(str(path)))


def normalize_project_path(path: str | Path) -> str:
    return os.path.normcase(os.path.normpath(abs_project_path(path)))


def companion_dir(project_path: str | Path) -> Path:
    return Path(abs_project_path(project_path)).with_suffix("")


def find_lock_files(project_path: str | Path) -> list[Path]:
    directory = companion_dir(project_path)
    if not directory.is_dir():
        return []
    return sorted(directory.rglob("*.lok"))


def wait_project_unlocked(
    project_path: str | Path,
    timeout_seconds: float = 10.0,
    poll_interval_seconds: float = 0.5,
) -> dict[str, Any]:
    if poll_interval_seconds <= 0:
        raise ValueError("poll_interval_seconds must be positive")
    started = time.monotonic()
    while True:
        locks = find_lock_files(project_path)
        if not locks:
            return {
                "project_path": abs_project_path(project_path),
                "locked": False,
                "waited_seconds": round(time.monotonic() - started, 3),
                "lock_files": [],
            }
        if time.monotonic() - started >= timeout_seconds:
            raise TimeoutError(
                f"project lock files still exist after {timeout_seconds}s: "
                f"{[lock.as_posix() for lock in locks]}"
            )
        time.sleep(poll_interval_seconds)


def _interface() -> Any:
    try:
        return importlib.import_module("cst.interface")
    except Exception as first_exc:  # noqa: BLE001
        try:
            from . import install

            install.enable_cst_imports()
        except Exception:
            raise RuntimeError(
                f"cst.interface is not importable: {first_exc}"
            ) from first_exc
        try:
            return importlib.import_module("cst.interface")
        except Exception as exc:  # noqa: BLE001
            raise RuntimeError(
                f"cst.interface is not importable: {exc}"
            ) from exc


def design_environment_pid(environment: Any) -> int | None:
    getter = getattr(environment, "pid", None)
    if callable(getter):
        try:
            return int(getter())
        except Exception:  # noqa: BLE001
            return None
    if isinstance(getter, int):
        return getter
    return None


def _running_pids(interface: Any) -> list[int]:
    lister = getattr(interface, "running_design_environments", None)
    if not callable(lister):
        return []
    try:
        raw = list(lister() or [])
    except Exception:  # noqa: BLE001
        return []
    pids: list[int] = []
    for item in raw:
        try:
            pids.append(int(item))
        except (TypeError, ValueError):
            continue
    return pids


def _launch_de(options: list[str] | None = None) -> tuple[Any, dict[str, Any]]:
    interface = _interface()
    launcher = getattr(interface.DesignEnvironment, "new", None)
    if not callable(launcher):
        raise RuntimeError("cst.interface.DesignEnvironment.new is unavailable")
    extra = [str(option) for option in (options or [])]
    try:
        environment = launcher(options=extra)
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(f"could not start the Design Environment: {exc}") from exc
    return environment, {
        "pid": design_environment_pid(environment),
        "started_via": "cst.interface.DesignEnvironment.new",
        "options": extra,
    }


def launch_design_environment(options: list[str] | None = None) -> dict[str, Any]:
    return _launch_de(options)[1]


def _connect_de(
    *, pid: int | None = None, launch: bool = False
) -> tuple[Any, dict[str, Any]]:
    interface = _interface()
    if launch and pid is None:
        return _launch_de()
    target = pid
    if target is None:
        running = _running_pids(interface)
        if not running:
            raise RuntimeError(
                "no running CST Design Environment; pass launch=True to start one"
            )
        target = running[0]
    try:
        environment = interface.DesignEnvironment.connect(int(target))
    except Exception as exc:  # noqa: BLE001
        running = _running_pids(interface)
        raise RuntimeError(
            f"could not connect to CST Design Environment pid {target}: {exc}; "
            f"running pids: {running}"
        ) from exc
    return environment, {
        "pid": design_environment_pid(environment) or int(target),
        "started_via": "cst.interface.DesignEnvironment.connect",
    }


def connect_design_environment(
    pid: int | None = None, launch: bool = False
) -> dict[str, Any]:
    environment, info = _connect_de(pid=pid, launch=launch)
    result = dict(info)
    result["connected"] = True
    result["open_projects"] = list_open_projects(environment)
    return result


def list_open_projects(environment: Any) -> list[str]:
    lister = getattr(environment, "list_open_projects", None)
    if callable(lister):
        try:
            return [str(item) for item in (lister() or [])]
        except Exception:  # noqa: BLE001
            return []
    getter = getattr(environment, "get_open_projects", None)
    if callable(getter):
        projects: list[str] = []
        try:
            raw = list(getter() or [])
        except Exception:  # noqa: BLE001
            return []
        for ref in raw:
            if isinstance(ref, (str, Path)):
                projects.append(str(ref))
                continue
            filename = getattr(ref, "filename", None)
            try:
                projects.append(
                    str(filename()) if callable(filename) else str(ref)
                )
            except Exception:  # noqa: BLE001
                projects.append(str(ref))
        return projects
    return []


_DESIGN_ENVIRONMENT_NAME_HINTS = (
    "cst design environment",
    "cst studio suite",
)


def _is_design_environment_process(process: dict[str, Any]) -> bool:
    name = str(process.get("name") or "").lower()
    return any(hint in name for hint in _DESIGN_ENVIRONMENT_NAME_HINTS)


def list_design_environments() -> dict[str, Any]:
    processes = list_cst_processes()
    interface: Any = None
    interface_error: str | None = None
    try:
        interface = _interface()
    except RuntimeError as exc:
        interface_error = str(exc)
    entries: list[dict[str, Any]] = []
    for process in processes:
        entry = dict(process)
        entry["open_projects"] = []
        if (
            interface is not None
            and process.get("pid") is not None
            and _is_design_environment_process(process)
        ):
            try:
                environment = interface.DesignEnvironment.connect(
                    int(process["pid"])
                )
                entry["open_projects"] = list_open_projects(environment)
            except Exception as exc:  # noqa: BLE001
                entry["open_projects_error"] = str(exc)
        entries.append(entry)
    result: dict[str, Any] = {
        "count": len(entries),
        "design_environments": entries,
    }
    if interface_error is not None:
        result["interface_error"] = interface_error
    return result


def list_visible_projects(environment: Any = None) -> dict[str, Any]:
    if environment is None:
        environment, _info = _connect_de()
    projects = list_open_projects(environment)
    return {"count": len(projects), "projects": projects}


def _active_project(environment: Any) -> Any:
    for attribute in ("active_project", "get_active_project"):
        getter = getattr(environment, attribute, None)
        if callable(getter):
            try:
                project = getter()
            except Exception:  # noqa: BLE001
                continue
            if project is not None:
                return project
    return None


def project_filename(project: Any) -> str | None:
    if project is None:
        return None
    attribute = getattr(project, "filename", None)
    if callable(attribute):
        try:
            return str(attribute())
        except Exception:  # noqa: BLE001
            return None
    if isinstance(attribute, str):
        return attribute
    return None


def _environment_for(environment: Any) -> Any:
    if environment is not None:
        return environment
    environment, _info = _connect_de()
    return environment


def attach_project(project_path: str, environment: Any = None) -> Any:
    path = abs_project_path(project_path)
    expected = normalize_project_path(path)
    design_environment = _environment_for(environment)
    open_paths = list_open_projects(design_environment)
    match = next(
        (
            candidate
            for candidate in open_paths
            if normalize_project_path(candidate) == expected
        ),
        None,
    )
    if match is None:
        raise RuntimeError(
            f"expected project is not open in CST: {path}; "
            f"open projects: {open_paths}"
        )
    active = _active_project(design_environment)
    if active is not None:
        filename = project_filename(active)
        if filename is not None and normalize_project_path(filename) == expected:
            return active
    getter = getattr(design_environment, "get_open_project", None)
    if callable(getter):
        try:
            project = getter(match)
        except Exception as exc:  # noqa: BLE001
            raise RuntimeError(
                f"could not obtain the project handle: {exc}"
            ) from exc
        if project is not None:
            return project
    if active is not None:
        return active
    raise RuntimeError(f"could not obtain a project handle for {path}")


def open_project(project_path: str, environment: Any = None) -> dict[str, Any]:
    path = abs_project_path(project_path)
    if not Path(path).is_file():
        raise FileNotFoundError(f"project file does not exist: {path}")
    design_environment = _environment_for(environment)
    expected = normalize_project_path(path)
    open_paths = list_open_projects(design_environment)
    if any(normalize_project_path(item) == expected for item in open_paths):
        return {"project_path": path, "opened": True, "already_open": True}
    opener = getattr(design_environment, "open_project", None)
    if not callable(opener):
        raise RuntimeError("Design Environment exposes no open_project method")
    try:
        opener(path)
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(f"could not open project: {exc}") from exc
    return {"project_path": path, "opened": True, "already_open": False}


def create_new_project(
    project_path: str, project_type: str, environment: Any = None
) -> dict[str, Any]:
    key = str(project_type).strip().lower()
    factory_name = _PROJECT_FACTORIES.get(key)
    if factory_name is None:
        raise ValueError(
            f"project_type must be one of {', '.join(_PROJECT_FACTORIES)}"
        )
    path = abs_project_path(project_path)
    if Path(path).exists():
        raise FileExistsError(
            f"project already exists: {path}; choose a different path"
        )
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    if environment is None:
        try:
            environment, _info = _connect_de()
        except Exception:  # noqa: BLE001 - no running DE: start a new one
            interface = _interface()
            factory = getattr(interface.DesignEnvironment, "new", None)
            if callable(factory):
                environment = factory()
            else:
                environment = interface.DesignEnvironment()
    factory_method = getattr(environment, factory_name, None)
    if not callable(factory_method):
        raise RuntimeError(
            f"Design Environment does not expose {factory_name}()"
        )
    project = factory_method()
    if project is None:
        raise RuntimeError(f"{factory_name}() returned no project")
    try:
        project.save(path)
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(f"could not save new project: {exc}") from exc
    return {"project_path": path, "project_type": key, "created": True}


def save_project(
    project: Any, project_path: str, output: str | None = None
) -> dict[str, Any]:
    path = abs_project_path(project_path)
    filename = project_filename(project)
    if filename and normalize_project_path(filename) != normalize_project_path(path):
        raise RuntimeError(
            f"attached project {filename} does not match expected project {path}"
        )
    if output:
        target = abs_project_path(output)
        Path(target).parent.mkdir(parents=True, exist_ok=True)
        project.save(target)
    else:
        target = path
        project.save()
    return {"project_path": target, "saved": True}


def close_project(project: Any, save: bool = False) -> dict[str, Any]:
    if save:
        project.save()
    project.close()
    return {"closed": True, "saved": bool(save)}


def project_info(
    project: Any, project_path: str, environment: Any = None
) -> dict[str, Any]:
    project_type: str | None = None
    for attribute in ("get_project_type", "project_type", "get_type"):
        value = getattr(project, attribute, None)
        if callable(value):
            try:
                value = value()
            except Exception:  # noqa: BLE001
                continue
        if isinstance(value, str):
            project_type = value
            break
    result: dict[str, Any] = {
        "project_path": abs_project_path(project_path),
        "current_project": project_filename(project),
        "project_type": project_type,
        "project_open": project is not None,
    }
    if environment is not None:
        result["open_projects"] = list_open_projects(environment)
    return result


def project_tree(project: Any, path: str | None = None) -> dict[str, Any]:
    modeler = getattr(project, "modeler", None) or getattr(project, "model3d", None)
    getter = getattr(modeler, "get_tree_items", None)
    if not callable(getter):
        raise RuntimeError("project.modeler.get_tree_items is unavailable")
    items = [str(item) for item in getter()]
    if path:
        prefix = path.strip("\\/").replace("/", "\\")
        normalized = [item.replace("/", "\\") for item in items]
        filtered = [
            item
            for item, norm in zip(items, normalized)
            if norm == prefix or norm.startswith(prefix + "\\")
        ]
    else:
        filtered = items
    return {"path": path, "count": len(filtered), "items": filtered}


def verify_sole_open_project(
    project_path: str, environment: Any = None
) -> dict[str, Any]:
    path = abs_project_path(project_path)
    expected = normalize_project_path(path)
    design_environment = _environment_for(environment)
    open_paths = list_open_projects(design_environment)
    normalized = [normalize_project_path(item) for item in open_paths]
    if expected not in normalized:
        raise RuntimeError(
            f"expected project is not open in CST: {path}; "
            f"open projects: {open_paths}"
        )
    others = [
        item
        for item, norm in zip(open_paths, normalized)
        if norm != expected
    ]
    if others:
        raise RuntimeError(
            "expected project is not the sole open project; "
            f"other open projects: {others}"
        )
    return {"verified": True, "project_path": path, "open_projects": open_paths}


def inspect_session(
    project_path: str | None = None, environment: Any = None
) -> dict[str, Any]:
    snapshot: dict[str, Any] = {
        "project_path": abs_project_path(project_path) if project_path else None,
    }
    try:
        snapshot["processes"] = list_cst_processes()
    except Exception as exc:  # noqa: BLE001
        snapshot["processes"] = []
        snapshot["process_error"] = str(exc)
    if project_path:
        snapshot["lock_files"] = [
            lock.as_posix() for lock in find_lock_files(project_path)
        ]
    try:
        design_environment = _environment_for(environment)
        open_projects = list_open_projects(design_environment)
        snapshot["connected"] = True
        snapshot["open_projects"] = open_projects
        if project_path:
            expected = normalize_project_path(project_path)
            snapshot["project_open"] = any(
                normalize_project_path(item) == expected
                for item in open_projects
            )
    except Exception as exc:  # noqa: BLE001
        snapshot["connected"] = False
        snapshot["connection_error"] = str(exc)
        snapshot["open_projects"] = []
        if project_path:
            snapshot["project_open"] = False
    return snapshot


__all__ = [
    "abs_project_path",
    "attach_project",
    "close_project",
    "companion_dir",
    "connect_design_environment",
    "create_new_project",
    "design_environment_pid",
    "find_lock_files",
    "inspect_session",
    "launch_design_environment",
    "list_design_environments",
    "list_open_projects",
    "list_visible_projects",
    "normalize_project_path",
    "open_project",
    "project_filename",
    "project_info",
    "project_tree",
    "save_project",
    "verify_sole_open_project",
    "wait_project_unlocked",
]
