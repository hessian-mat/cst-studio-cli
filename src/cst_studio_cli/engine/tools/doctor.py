from __future__ import annotations

import sys
from typing import Any

from pydantic import Field

from ..core import install
from .registry import ToolContext, ToolInput, tool


class DoctorInput(ToolInput):
    cst_root: str | None = Field(
        default=None,
        description="Optional CST install root to diagnose instead of discovery.",
    )


@tool(
    path=("doctor",),
    description="Diagnose the CST installation, Python runtime compatibility, local help, and materials library.",
)
def doctor(args: DoctorInput, ctx: ToolContext) -> dict[str, Any]:
    info = install.describe_install(args.cst_root)
    python_version = f"{sys.version_info.major}.{sys.version_info.minor}"
    supported = list(info["supported_python_versions"])
    python_supported = (
        python_version in supported if supported else None
    )
    probe = install.probe_cst_imports(
        info["root"] if info["root_exists"] else None
    )
    interface_ok = bool(probe["interface"])
    results_ok = bool(probe["results"])
    if interface_ok:
        diagnosis = "ready"
    elif python_supported is False:
        diagnosis = "python_abi_mismatch"
    elif info["root"] is None:
        diagnosis = "not_found"
    elif not info["root_exists"]:
        diagnosis = "root_missing"
    elif not info["executable_exists"]:
        diagnosis = "executable_missing"
    else:
        diagnosis = "import_failed"
    result: dict[str, Any] = {
        "diagnosis": diagnosis,
        "cst_root": info["root"],
        "cst_root_source": info["source"],
        "cst_exe": info["executable"],
        "python_version": python_version,
        "supported_python_versions": supported,
        "python_version_supported": python_supported,
        "cst_interface_importable": interface_ok,
        "cst_results_importable": results_ok,
        "materials_count": int(info["materials_count"]),
        "help_dir_exists": bool(info["help_dir_exists"]),
    }
    if probe["error"] and diagnosis in {
        "ready",
        "import_failed",
        "python_abi_mismatch",
    }:
        result["error"] = probe["error"]
    return result


__all__ = ["DoctorInput", "doctor"]
