from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from cst_studio_cli.cli.settings import CliSettings
from cst_studio_cli.engine.settings import CstSettings
from cst_studio_cli.settings import Settings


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


def test_settings_single_class_and_aliases() -> None:
    assert CstSettings is Settings
    assert CliSettings is Settings


def test_reads_all_environment_variables_case_insensitively(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("cst_format", "json")
    monkeypatch.setenv("cst_install_root", str(tmp_path / "root"))
    monkeypatch.setenv("cst_help_root", str(tmp_path / "help"))
    monkeypatch.setenv("cst_design_environment_exe", str(tmp_path / "de.exe"))
    monkeypatch.setenv("cst_materials_library", str(tmp_path / "materials"))
    monkeypatch.setenv("CST_DISCOVER", "false")
    settings = Settings()
    assert settings.format == "json"
    assert settings.install_root == tmp_path / "root"
    assert settings.help_root == tmp_path / "help"
    assert settings.design_environment_exe == tmp_path / "de.exe"
    assert settings.materials_library == tmp_path / "materials"
    assert settings.discover is False


@pytest.mark.parametrize("value", ["0", "false", "no", "off"])
def test_discover_boolean_spellings(monkeypatch, value: str) -> None:
    monkeypatch.setenv("CST_DISCOVER", value)
    assert Settings().discover is False


def test_format_blank_is_unset_and_invalid_rejected(monkeypatch) -> None:
    monkeypatch.setenv("CST_FORMAT", "   ")
    assert Settings().format is None
    monkeypatch.setenv("CST_FORMAT", "yaml")
    with pytest.raises(ValidationError):
        Settings()


def test_help_environment_is_generated_from_settings() -> None:
    from cst_studio_cli.cli.build import HELP_ENVIRONMENT

    names = dict(HELP_ENVIRONMENT)
    assert set(names) == {
        "CST_FORMAT",
        "CST_PROJECT_PATH",
        "CST_INSTALL_ROOT",
        "CST_DISCOVER=0",
        "CST_MATERIALS_LIBRARY",
        "CST_HELP_ROOT",
        "CST_DESIGN_ENVIRONMENT_EXE",
    }
    assert all(text for text in names.values())


def test_project_path_path_env_is_read_and_blank_is_unset(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("CST_PROJECT_PATH", str(tmp_path / "demo.cst"))
    assert Settings().project_path == tmp_path / "demo.cst"
    monkeypatch.setenv("CST_PROJECT_PATH", "   ")
    assert Settings().project_path is None


def test_default_project_path_helper(monkeypatch, tmp_path: Path) -> None:
    from cst_studio_cli.settings import default_project_path

    monkeypatch.delenv("CST_PROJECT_PATH", raising=False)
    assert default_project_path() is None

    monkeypatch.setenv("CST_PROJECT_PATH", str(tmp_path / "demo.cst"))
    assert default_project_path() == str(tmp_path / "demo.cst")

    # A malformed unrelated CST_* variable must not leak into unrelated tools.
    monkeypatch.setenv("CST_DISCOVER", "maybe")
    assert default_project_path() is None
