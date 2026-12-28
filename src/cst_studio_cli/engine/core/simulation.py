from __future__ import annotations

import re
import time
from pathlib import Path
from typing import Any

_TIMESTAMP_RE = re.compile(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\s+(.*)$")
_ADAPTIVE_PASS_RE = re.compile(r"Adaptive mesh refinement pass\s+(\d+)")
_MESH_CELLS_RE = re.compile(r"Number of mesh cells\s*:\s*(\d+)")
_DELTA_RE = re.compile(r"All S-Parameters\s*:\s*([-+0-9.eE]+)")
_CALCULATION_RE = re.compile(
    r"Calculation\s+(\d+)\s+of\s+(?:max\.\s*)?(\d+)\s*\(Frequency:\s*([-+0-9.]+)\s*GHz\)"
)
_TAIL_BYTES = 256 * 1024


def solver_log_path(project_path: str | Path) -> Path:
    project = Path(project_path).expanduser().resolve()
    return project.parent / project.stem / "Result" / "Model.log"


def read_solver_progress(project_path: str | Path) -> dict[str, Any]:
    log_path = solver_log_path(project_path)
    payload: dict[str, Any] = {
        "log_path": str(log_path),
        "log_found": False,
        "phase": "unknown",
    }
    if not log_path.is_file():
        return payload
    try:
        stat = log_path.stat()
        with log_path.open("rb") as handle:
            if stat.st_size > _TAIL_BYTES:
                handle.seek(-_TAIL_BYTES, 2)
                raw = handle.read()
                raw = raw.split(b"\n", 1)[-1]
            else:
                raw = handle.read()
    except OSError as exc:  # noqa: BLE001
        payload["log_found"] = True
        payload["log_error"] = str(exc)
        return payload
    payload["log_found"] = True
    payload["log_updated_seconds_ago"] = round(max(0.0, time.time() - stat.st_mtime), 1)
    lines = raw.decode("utf-8", errors="replace").splitlines()
    phase = "unknown"
    adaptive: dict[str, Any] = {}
    progress: dict[str, Any] = {}
    pending_delta = False
    last_line = ""
    for line in lines:
        stripped = line.rstrip("\r").strip()
        if not stripped or set(stripped) <= {"-", "="}:
            continue
        last_line = stripped
        match = _TIMESTAMP_RE.match(stripped)
        message = match.group(1).strip() if match else stripped
        if "Adaptive mesh refinement pass" in message:
            pending_delta = False
            pass_match = _ADAPTIVE_PASS_RE.search(message)
            if pass_match:
                adaptive["pass"] = int(pass_match.group(1))
            phase = "adaptive_meshing"
            continue
        if "Number of mesh cells" in message:
            cells_match = _MESH_CELLS_RE.search(message)
            if cells_match:
                adaptive["mesh_cells"] = int(cells_match.group(1))
            continue
        if message.startswith("Delta calculation"):
            pending_delta = True
            continue
        if pending_delta:
            delta_match = _DELTA_RE.search(message)
            if delta_match:
                try:
                    adaptive["delta_s"] = float(delta_match.group(1))
                except ValueError:
                    pass
                pending_delta = False
                continue
        if "Calculation" in message:
            pending_delta = False
            calc_match = _CALCULATION_RE.search(message)
            if calc_match:
                progress = {
                    "calculation": int(calc_match.group(1)),
                    "total": int(calc_match.group(2)),
                    "frequency_ghz": float(calc_match.group(3)),
                }
                phase = "frequency_sweep"
            continue
        if "Running postprocessing" in message:
            phase = "postprocessing"
            continue
        if "Postprocessing finished" in message:
            phase = "finished"
            continue
        if "Solver finished at" in message:
            phase = "finished"
            continue
        if "*** Error ***" in message or message.startswith("Error while"):
            phase = "error"
            continue
        if "Solver started at" in message or "calculation cycle started" in message:
            phase = "started"
            adaptive = {}
            progress = {}
            pending_delta = False
            continue
    payload["phase"] = phase
    if adaptive:
        payload["adaptive"] = adaptive
    if progress:
        payload["progress"] = progress
    if last_line:
        payload["last_log_line"] = last_line
    return payload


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
    "read_solver_progress",
    "resume_solver",
    "solver_log_path",
    "start_solver",
    "stop_solver",
]
