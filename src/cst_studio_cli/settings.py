from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import Field, ValidationError, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

OutputFormat = Literal["text", "json", "json-pretty"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="CST_",
        env_ignore_empty=True,
        case_sensitive=False,
        extra="ignore",
    )

    format: OutputFormat | None = Field(
        default=None,
        description="Default output format: text, json or json-pretty.",
    )
    project_path: Path | None = Field(
        default=None,
        description="Default .cst project when a required project_path argument is omitted.",
    )
    install_root: Path | None = Field(
        default=None,
        description="Pin the CST Studio Suite installation instead of discovering one.",
    )
    discover: bool = Field(
        default=True,
        description="Skip scanning Program Files for a CST installation.",
    )
    materials_library: Path | None = Field(
        default=None,
        description="Override the materials library directory.",
    )
    help_root: Path | None = Field(
        default=None,
        description="Override the local CST help root directory.",
    )
    design_environment_exe: Path | None = Field(
        default=None,
        description="Override the Design Environment executable path.",
    )

    @field_validator("format", "project_path", mode="before")
    @classmethod
    def _blank_is_unset(cls, value: object) -> object:
        if isinstance(value, str):
            stripped = value.strip()
            return stripped or None
        return value


def default_project_path() -> str | None:
    try:
        project_path = Settings().project_path
    except ValidationError:
        return None
    return str(project_path) if project_path is not None else None


__all__ = ["OutputFormat", "Settings", "default_project_path"]
