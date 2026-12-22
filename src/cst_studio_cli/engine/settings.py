"""CST runtime settings loaded from ``CST_*`` environment variables."""

from __future__ import annotations

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class CstSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="CST_",
        env_ignore_empty=True,
        case_sensitive=False,
        extra="ignore",
    )

    materials_library: Path | None = None
    install_root: Path | None = None
    help_root: Path | None = None
    design_environment_exe: Path | None = None
    discover: bool = True


__all__ = ["CstSettings"]
