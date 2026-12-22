from __future__ import annotations

import importlib
import os
import re
import sys
from pathlib import Path
from typing import Any

from ..settings import CstSettings

DE_EXE_NAME = "CST DESIGN ENVIRONMENT_AMD64.exe"
_INTERFACE_RE = re.compile(r"_cst_interface\.cp3(?P<minor>\d+)-")


def is_cst_root(path: Path | str | None) -> bool:
    if not path:
        return False
    try:
        root = Path(path)
    except (OSError, ValueError):
        return False
    return (root / "AMD64" / DE_EXE_NAME).is_file()


def _version_key(name: str) -> tuple[int, ...]:
    numbers = re.findall(r"\d+", name)
    return tuple(int(item) for item in numbers) or (0,)


def _install_bases() -> list[Path]:
    bases: list[Path] = []

    def add(candidate: Path | str | None) -> None:
        if not candidate:
            return
        path = Path(candidate)
        if path not in bases:
            bases.append(path)

    for variable in ("ProgramFiles", "ProgramFiles(x86)", "ProgramW6432"):
        add(os.environ.get(variable))

    if os.name == "nt":
        drives: list[str] = []
        listdrives = getattr(os, "listdrives", None)
        if callable(listdrives):
            try:
                drives = list(listdrives())
            except OSError:
                drives = []
        if not drives:
            drives = [
                f"{letter}:\\"
                for letter in "CDEFGHIJKLMNOPQRSTUVWXYZ"
            ]
        for drive in drives:
            for sub in ("Program Files", "Program Files (x86)"):
                add(Path(drive) / sub)
    else:
        try:
            mounts = sorted(Path("/mnt").glob("*"))
        except OSError:
            mounts = []
        for mount in mounts:
            for sub in ("Program Files", "Program Files (x86)"):
                add(mount / sub)

    return bases


def candidate_roots() -> list[Path]:
    settings = CstSettings()
    roots: list[Path] = []

    def add(candidate: Path | None) -> None:
        if candidate is not None and candidate not in roots:
            roots.append(candidate)

    if settings.install_root is not None:
        add(settings.install_root.expanduser())
    if settings.design_environment_exe is not None:
        add(settings.design_environment_exe.expanduser().parent.parent)
    if settings.discover:
        for base in _install_bases():
            try:
                found = sorted(
                    base.glob("CST Studio Suite*"),
                    key=lambda path: _version_key(path.name),
                    reverse=True,
                )
            except OSError:
                continue
            for child in found:
                add(child)
    return roots


def discover_root() -> tuple[Path | None, str]:
    settings = CstSettings()
    if settings.install_root is not None:
        return settings.install_root.expanduser(), "env:CST_INSTALL_ROOT"
    if settings.design_environment_exe is not None:
        return (
            settings.design_environment_exe.expanduser().parent.parent,
            "env:CST_DESIGN_ENVIRONMENT_EXE",
        )
    if settings.discover:
        for candidate in candidate_roots():
            if is_cst_root(candidate):
                return candidate, "discovered"
    return None, "unresolved"


def python_cst_libraries(root: Path | str) -> Path:
    return Path(root) / "AMD64" / "python_cst_libraries"


def supported_python_versions(root: Path | str | None) -> list[str]:
    if not root:
        return []
    amd64 = Path(root) / "AMD64"
    if not amd64.is_dir():
        return []
    versions: list[str] = []
    try:
        entries = list(amd64.iterdir())
    except OSError:
        return []
    for entry in entries:
        match = _INTERFACE_RE.match(entry.name)
        if not match:
            continue
        version = f"3.{match.group('minor')}"
        if version not in versions:
            versions.append(version)
    return sorted(versions, key=lambda item: _version_key(item))


def materials_library(root: Path | str | None = None) -> Path | None:
    settings = CstSettings()
    if settings.materials_library is not None:
        candidate = settings.materials_library.expanduser()
        return candidate if candidate.is_dir() else None
    if root:
        candidate = Path(root) / "Library" / "Materials"
        return candidate if candidate.is_dir() else None
    return None


def count_materials(library: Path | None) -> int:
    if library is None:
        return 0
    try:
        return sum(1 for _ in library.glob("*.mtd"))
    except OSError:
        return 0


def _enable_cst_paths(root: Path | str) -> None:
    root_path = Path(root)
    libraries = python_cst_libraries(root_path)
    if libraries.is_dir():
        text = str(libraries)
        if text not in sys.path:
            sys.path.insert(0, text)
    amd64 = root_path / "AMD64"
    if amd64.is_dir():
        amd64_text = str(amd64)
        path_entries = os.environ.get("PATH", "").split(os.pathsep)
        if amd64_text not in path_entries:
            os.environ["PATH"] = amd64_text + os.pathsep + os.environ.get("PATH", "")
        add_dll_directory = getattr(os, "add_dll_directory", None)
        if callable(add_dll_directory):
            try:
                add_dll_directory(amd64_text)
            except OSError:
                pass


def enable_cst_imports(root: Path | str | None = None) -> Path:
    """Add the CST Python libraries to sys.path / DLL search and return the root."""
    if root is None:
        found, _source = discover_root()
    else:
        found = Path(root).expanduser()
    if found is None:
        raise RuntimeError(
            "CST installation not found; set CST_INSTALL_ROOT or CST_DISCOVER"
        )
    root_path = Path(found)
    if not root_path.is_dir():
        raise RuntimeError(f"CST installation directory not found: {root_path}")
    _enable_cst_paths(root_path)
    return root_path


def probe_cst_imports(root: Path | str | None = None) -> dict[str, Any]:
    if root is not None:
        _enable_cst_paths(root)
    interface_ok = False
    results_ok = False
    errors: list[str] = []
    try:
        importlib.import_module("cst.interface")
        interface_ok = True
    except Exception as exc:  # noqa: BLE001 - import probe records failures
        errors.append(f"cst.interface: {exc}")
    try:
        importlib.import_module("cst.results")
        results_ok = True
    except Exception as exc:  # noqa: BLE001
        errors.append(f"cst.results: {exc}")
    return {
        "interface": interface_ok,
        "results": results_ok,
        "error": "; ".join(errors) if errors else None,
    }


def describe_install(root: Path | str | None = None) -> dict[str, Any]:
    if root is None:
        found, source = discover_root()
    else:
        found, source = Path(root).expanduser(), "argument"
    root_path = Path(found) if found is not None else None
    root_exists = bool(root_path and root_path.is_dir())
    executable = (
        root_path / "AMD64" / DE_EXE_NAME if root_path is not None else None
    )
    executable_exists = bool(executable and executable.is_file())
    supported = (
        supported_python_versions(root_path) if root_path is not None else []
    )
    library = materials_library(root_path)
    help_dir = root_path / "Online Help" if root_path is not None else None
    return {
        "root": str(root_path) if root_path is not None else None,
        "source": source,
        "root_exists": root_exists,
        "executable": str(executable) if executable is not None else None,
        "executable_exists": executable_exists,
        "supported_python_versions": supported,
        "materials_count": count_materials(library),
        "materials_library": str(library) if library is not None else None,
        "help_dir_exists": bool(help_dir and help_dir.is_dir()),
    }


__all__ = [
    "DE_EXE_NAME",
    "candidate_roots",
    "count_materials",
    "describe_install",
    "discover_root",
    "enable_cst_imports",
    "is_cst_root",
    "materials_library",
    "probe_cst_imports",
    "python_cst_libraries",
    "supported_python_versions",
]
