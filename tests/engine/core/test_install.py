from __future__ import annotations

import sys
from pathlib import Path

from cst_studio_cli.engine.core import install

CURRENT_PYTHON = f"{sys.version_info.major}.{sys.version_info.minor}"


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


def test_install_candidate_roots_precedence(tmp_path: Path, monkeypatch) -> None:
    clean_env(monkeypatch)
    root = make_install(tmp_path, interfaces=(CURRENT_PYTHON,))
    monkeypatch.setattr(install, "_install_bases", lambda: [tmp_path])
    monkeypatch.setenv("CST_DISCOVER", "1")
    roots = install.candidate_roots()
    assert root in roots
    discovered, source = install.discover_root()
    assert (discovered, source) == (root, "discovered")

    monkeypatch.setenv("CST_INSTALL_ROOT", str(root))
    assert install.discover_root() == (root, "env:CST_INSTALL_ROOT")
    assert install.is_cst_root(root) is True
    assert install.is_cst_root(tmp_path / "nope") is False
    assert install.supported_python_versions(root) == [CURRENT_PYTHON]
