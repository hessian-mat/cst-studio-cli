from __future__ import annotations

import builtins
import contextlib
import io
import types
from pathlib import Path
from typing import Any

from pydantic import Field

from ..core import install
from .registry import ToolContext, ToolInput, tool

_INJECTED_NAMES = frozenset(
    {"__builtins__", "project", "prj", "model3d", "executor", "result"}
)
_CST_IMPORTS_ATTEMPTED = False
_CST_ROOT: Path | None = None


def _ensure_cst_libraries() -> Path | None:
    global _CST_IMPORTS_ATTEMPTED, _CST_ROOT
    if not _CST_IMPORTS_ATTEMPTED:
        _CST_IMPORTS_ATTEMPTED = True
        try:
            _CST_ROOT = install.enable_cst_imports()
        except Exception:  # noqa: BLE001 - plain Python usage without CST
            _CST_ROOT = None
    return _CST_ROOT


def _json_safe(value: Any) -> Any:
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if hasattr(value, "tolist"):
        try:
            return _json_safe(value.tolist())
        except Exception:  # noqa: BLE001
            pass
    return repr(value)


def _is_definition(value: Any) -> bool:
    return isinstance(value, (types.ModuleType, type)) or callable(value)


class PythonInput(ToolInput):
    code: str = Field(
        min_length=1,
        description="Python source. Assign `result` to return structured data.",
    )
    project_path: str | None = Field(
        default=None,
        description="Optional .cst project to attach and expose as `project`.",
    )


@tool(
    path=("python",),
    description=(
        "Execute Python in the CLI process with the CST Python packages available."
    ),
)
def python_exec(args: PythonInput, ctx: ToolContext) -> dict[str, Any]:
    cst_root = _ensure_cst_libraries()
    if ctx.project is None:
        path = args.project_path or ctx.project_path
        if path:
            ctx.require_project(path)
    stdout = io.StringIO()
    stderr = io.StringIO()
    namespace: dict[str, Any] = {"__builtins__": builtins, "result": None}
    if ctx.project is not None:
        namespace["project"] = ctx.project
        namespace["prj"] = ctx.project
        namespace["model3d"] = getattr(ctx.project, "model3d", None)
    if ctx.executor is not None:
        namespace["executor"] = ctx.executor
    try:
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            exec(
                compile(args.code, "<cst-runtime-python>", "exec"),
                namespace,
                namespace,
            )
    except KeyboardInterrupt:
        raise
    except BaseException as exc:  # noqa: BLE001 - report user code errors as data
        raise RuntimeError(f"{type(exc).__name__}: {exc}") from exc
    variables = {
        name: _json_safe(value)
        for name, value in namespace.items()
        if not name.startswith("_")
        and name not in _INJECTED_NAMES
        and not _is_definition(value)
    }
    return {
        "result": _json_safe(namespace.get("result")),
        "stdout": stdout.getvalue(),
        "stderr": stderr.getvalue(),
        "cst_imports_enabled": cst_root is not None,
        "variables": variables,
    }


__all__ = ["PythonInput", "python_exec"]
