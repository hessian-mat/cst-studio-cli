from __future__ import annotations

from typing import Literal

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

OutputFormat = Literal["text", "json", "json-pretty"]


class CliSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="CST_",
        env_ignore_empty=True,
        case_sensitive=False,
        extra="ignore",
    )

    format: OutputFormat | None = None

    @field_validator("format", mode="before")
    @classmethod
    def _blank_is_unset(cls, value: object) -> object:
        if isinstance(value, str):
            stripped = value.strip()
            if not stripped:
                return None
            return stripped
        return value


__all__ = ["CliSettings", "OutputFormat"]
