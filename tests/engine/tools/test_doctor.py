from __future__ import annotations

import sys
import types
from pathlib import Path

from cst_studio_cli.engine.core import install
from cst_studio_cli.engine.tools.registry import ToolContext, get_tool

CURRENT_PYTHON = f"{sys.version_info.major}.{sys.version_info.minor}"


def run_doctor(payload: dict | None = None) -> dict:
    tool_def = get_tool("doctor")
    args = tool_def.input_model.model_validate(payload or {})
    return tool_def.handler(args, ToolContext())


def clean_env(monkeypatch) -> None:
    for name in (
        "CST_INSTALL_ROOT",
        "CST_DESIGN_ENVIRONMENT_EXE",
        "CST_MATERIALS_LIBRARY",
        "CST_HELP_ROOT",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("CST_DISCOVER", "0")


def make_install(
    base: Path,
    name: str = "CST Studio Suite 2026",
    *,
    interfaces: tuple[str, ...] = ("3.11", "3.12"),
    exe: bool = True,
    materials: int = 2,
    help_dir: bool = True,
) -> Path:
    root = base / name
    amd64 = root / "AMD64"
    amd64.mkdir(parents=True)
    if exe:
        (amd64 / install.DE_EXE_NAME).write_text("", encoding="utf-8")
    for version in interfaces:
        minor = version.split(".")[-1]
        (amd64 / f"_cst_interface.cp3{minor}-win_amd64.pyd").write_text(
            "", encoding="utf-8"
        )
    if materials is not None:
        library = root / "Library" / "Materials"
        library.mkdir(parents=True)
        for index in range(materials):
            (library / f"m{index}.mtd").write_text("", encoding="utf-8")
    if help_dir:
        (root / "Online Help").mkdir(parents=True, exist_ok=True)
    return root


def fake_cst_modules(
    monkeypatch, *, interface: bool = True, results: bool = True
) -> None:
    cst_pkg = types.ModuleType("cst")
    cst_pkg.__path__ = []  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "cst", cst_pkg)
    if interface:
        module = types.ModuleType("cst.interface")
        cst_pkg.interface = module  # type: ignore[attr-defined]
        monkeypatch.setitem(sys.modules, "cst.interface", module)
    else:
        monkeypatch.setitem(sys.modules, "cst.interface", None)
    if results:
        module = types.ModuleType("cst.results")
        cst_pkg.results = module  # type: ignore[attr-defined]
        monkeypatch.setitem(sys.modules, "cst.results", module)
    else:
        monkeypatch.setitem(sys.modules, "cst.results", None)


def test_doctor_ready(tmp_path: Path, monkeypatch) -> None:
    clean_env(monkeypatch)
    root = make_install(tmp_path)
    monkeypatch.setenv("CST_INSTALL_ROOT", str(root))
    fake_cst_modules(monkeypatch)
    result = run_doctor()
    assert set(result) == {
        "diagnosis",
        "cst_root",
        "cst_root_source",
        "cst_exe",
        "python_version",
        "supported_python_versions",
        "python_version_supported",
        "cst_interface_importable",
        "cst_results_importable",
        "materials_count",
        "help_dir_exists",
    }
    assert result["diagnosis"] == "ready"
    assert result["cst_root"] == str(root)
    assert result["cst_root_source"] == "env:CST_INSTALL_ROOT"
    assert result["cst_exe"] == str(root / "AMD64" / install.DE_EXE_NAME)
    assert result["python_version"] == CURRENT_PYTHON
    assert result["supported_python_versions"] == ["3.11", "3.12"]
    assert result["python_version_supported"] is (
        CURRENT_PYTHON in {"3.11", "3.12"}
    )
    assert result["cst_interface_importable"] is True
    assert result["cst_results_importable"] is True
    assert result["materials_count"] == 2
    assert result["help_dir_exists"] is True


def test_doctor_python_abi_mismatch(tmp_path: Path, monkeypatch) -> None:
    clean_env(monkeypatch)
    root = make_install(tmp_path, interfaces=("3.9",))
    monkeypatch.setenv("CST_INSTALL_ROOT", str(root))
    fake_cst_modules(monkeypatch, interface=False, results=False)
    result = run_doctor()
    assert result["diagnosis"] == "python_abi_mismatch"
    assert result["supported_python_versions"] == ["3.9"]
    assert result["python_version_supported"] is False
    assert result["cst_interface_importable"] is False
    assert "cst.interface" in result["error"]


def test_doctor_import_failed(tmp_path: Path, monkeypatch) -> None:
    clean_env(monkeypatch)
    root = make_install(tmp_path, interfaces=(CURRENT_PYTHON,))
    monkeypatch.setenv("CST_INSTALL_ROOT", str(root))
    fake_cst_modules(monkeypatch, interface=False, results=False)
    result = run_doctor()
    assert result["diagnosis"] == "import_failed"
    assert result["python_version_supported"] is True
    assert result["cst_interface_importable"] is False
    assert result["cst_results_importable"] is False
    assert "cst.interface" in result["error"]
    assert "cst.results" in result["error"]


def test_doctor_root_missing(tmp_path: Path, monkeypatch) -> None:
    clean_env(monkeypatch)
    missing = tmp_path / "missing"
    monkeypatch.setenv("CST_INSTALL_ROOT", str(missing))
    fake_cst_modules(monkeypatch, interface=False, results=False)
    result = run_doctor()
    assert result["diagnosis"] == "root_missing"
    assert result["cst_root"] == str(missing)
    assert result["cst_root_source"] == "env:CST_INSTALL_ROOT"
    assert result["cst_exe"] == str(missing / "AMD64" / install.DE_EXE_NAME)
    assert result["supported_python_versions"] == []
    assert result["python_version_supported"] is None
    assert result["materials_count"] == 0
    assert result["help_dir_exists"] is False
    assert "error" not in result


def test_doctor_executable_missing(tmp_path: Path, monkeypatch) -> None:
    clean_env(monkeypatch)
    root = make_install(tmp_path, interfaces=(CURRENT_PYTHON,), exe=False)
    monkeypatch.setenv("CST_INSTALL_ROOT", str(root))
    fake_cst_modules(monkeypatch, interface=False, results=False)
    result = run_doctor()
    assert result["diagnosis"] == "executable_missing"
    assert result["cst_root"] == str(root)
    assert result["cst_exe"] == str(root / "AMD64" / install.DE_EXE_NAME)
    assert result["python_version_supported"] is True
    assert "error" not in result


def test_doctor_not_found(monkeypatch) -> None:
    clean_env(monkeypatch)
    fake_cst_modules(monkeypatch, interface=False, results=False)
    result = run_doctor()
    assert result["diagnosis"] == "not_found"
    assert result["cst_root"] is None
    assert result["cst_root_source"] == "unresolved"
    assert result["cst_exe"] is None
    assert result["supported_python_versions"] == []
    assert result["python_version_supported"] is None
    assert result["materials_count"] == 0
    assert result["help_dir_exists"] is False
    assert "error" not in result


def test_doctor_discovery_argument_and_materials_override(
    tmp_path: Path, monkeypatch
) -> None:
    clean_env(monkeypatch)
    monkeypatch.setenv("CST_DISCOVER", "1")
    programs = tmp_path / "ProgramFiles"
    root = make_install(
        programs, name="CST Studio Suite 2025", interfaces=(CURRENT_PYTHON,), materials=3
    )
    monkeypatch.setattr(install, "_install_bases", lambda: [programs])
    fake_cst_modules(monkeypatch)
    result = run_doctor()
    assert result["diagnosis"] == "ready"
    assert result["cst_root"] == str(root)
    assert result["cst_root_source"] == "discovered"
    assert result["materials_count"] == 3

    override = tmp_path / "my_materials"
    override.mkdir()
    (override / "only.mtd").write_text("", encoding="utf-8")
    monkeypatch.setenv("CST_MATERIALS_LIBRARY", str(override))
    result = run_doctor()
    assert result["materials_count"] == 1

    fake_cst_modules(monkeypatch, interface=False, results=False)
    missing = tmp_path / "other_missing"
    result = run_doctor({"cst_root": str(missing)})
    assert result["diagnosis"] == "root_missing"
    assert result["cst_root_source"] == "argument"
    assert result["cst_root"] == str(missing)


def test_doctor_design_environment_exe_source(tmp_path: Path, monkeypatch) -> None:
    clean_env(monkeypatch)
    root = make_install(tmp_path, interfaces=(CURRENT_PYTHON,))
    exe = root / "AMD64" / install.DE_EXE_NAME
    monkeypatch.setenv("CST_DESIGN_ENVIRONMENT_EXE", str(exe))
    fake_cst_modules(monkeypatch)
    result = run_doctor()
    assert result["cst_root"] == str(root)
    assert result["cst_root_source"] == "env:CST_DESIGN_ENVIRONMENT_EXE"
    assert result["diagnosis"] == "ready"
