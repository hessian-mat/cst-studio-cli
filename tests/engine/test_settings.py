from __future__ import annotations

from pathlib import Path

from cst_studio_cli.engine.settings import CstSettings


def _clear_env(monkeypatch) -> None:
    for name in ("CST_MATERIALS_LIBRARY", "CST_INSTALL_ROOT"):
        monkeypatch.delenv(name, raising=False)


def test_defaults_are_none(monkeypatch) -> None:
    _clear_env(monkeypatch)
    settings = CstSettings()
    assert settings.materials_library is None
    assert settings.install_root is None


def test_reads_environment_paths(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("CST_MATERIALS_LIBRARY", str(tmp_path))
    monkeypatch.setenv("CST_INSTALL_ROOT", "/opt/cst")
    settings = CstSettings()
    assert settings.materials_library == tmp_path
    assert settings.install_root == Path("/opt/cst")

    # No module-level cache: a new construction sees the current environment.
    monkeypatch.setenv("CST_INSTALL_ROOT", "/other")
    assert CstSettings().install_root == Path("/other")


def test_empty_and_unrelated_variables(monkeypatch) -> None:
    monkeypatch.setenv("CST_MATERIALS_LIBRARY", "")
    monkeypatch.setenv("CST_INSTALL_ROOT", "")
    monkeypatch.setenv("CST_UNRELATED_SETTING", "ignored")
    settings = CstSettings()
    assert settings.materials_library is None
    assert settings.install_root is None
