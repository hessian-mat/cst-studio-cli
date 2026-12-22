from __future__ import annotations

from typing import Any


def _call_solver(project: Any, *method_names: str) -> Any:
    for name in method_names:
        for attribute in ("modeler", "model3d"):
            target = getattr(project, attribute, None)
            method = getattr(target, name, None) if target is not None else None
            if callable(method):
                try:
                    return method()
                except Exception as exc:  # noqa: BLE001 - surface CST failure
                    raise RuntimeError(f"{attribute}.{name} failed: {exc}") from exc
    raise RuntimeError(
        f"project exposes no solver method ({' / '.join(method_names)})"
    )


def is_solver_running(project: Any) -> bool:
    return bool(_call_solver(project, "is_solver_running"))


def start_solver(project: Any) -> bool:
    _call_solver(project, "start_solver")
    return True


def pause_solver(project: Any) -> bool:
    _call_solver(project, "pause_solver")
    return True


def resume_solver(project: Any) -> bool:
    _call_solver(project, "resume_solver")
    return True


def stop_solver(project: Any) -> bool:
    _call_solver(project, "abort_solver", "stop_solver")
    return True


__all__ = [
    "is_solver_running",
    "pause_solver",
    "resume_solver",
    "start_solver",
    "stop_solver",
]
