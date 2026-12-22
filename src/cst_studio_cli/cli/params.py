from __future__ import annotations

import enum
import json
import types
import typing
from typing import Any

import click
import cloup
from cloup import OptionGroup

from ..engine.tools.registry import ToolDef

RESERVED_FLAGS = frozenset(
    {"format", "json", "args-json", "args-file", "args-stdin", "dry-run", "help"}
)


def flag_name(field_name: str) -> str:
    dashed = field_name.replace("_", "-")
    if dashed in RESERVED_FLAGS:
        return f"tool-{dashed}"
    return dashed


def _strip_annotated(annotation: Any) -> Any:
    while hasattr(annotation, "__metadata__"):
        annotation = annotation.__origin__
    return annotation


def _unwrap_optional(annotation: Any) -> Any:
    annotation = _strip_annotated(annotation)
    origin = typing.get_origin(annotation)
    if origin in (typing.Union, types.UnionType):
        args = [arg for arg in typing.get_args(annotation) if arg is not type(None)]
        if len(args) == 1:
            return _unwrap_optional(args[0])
    return annotation


def _literal_choices(annotation: Any) -> list[str] | None:
    annotation = _unwrap_optional(annotation)
    if typing.get_origin(annotation) is typing.Literal:
        return [str(value) for value in typing.get_args(annotation)]
    if isinstance(annotation, type) and issubclass(annotation, enum.Enum):
        return [str(member.value) for member in annotation]
    return None


def _is_bool(annotation: Any) -> bool:
    return _unwrap_optional(annotation) is bool


def _is_simple_scalar(annotation: Any) -> bool:
    annotation = _strip_annotated(annotation)
    annotation = _unwrap_optional(annotation)
    if annotation in (str, int, float, bool):
        return True
    if typing.get_origin(annotation) is typing.Literal:
        return True
    if isinstance(annotation, type) and issubclass(annotation, enum.Enum):
        return True
    origin = typing.get_origin(annotation)
    if origin in (typing.Union, types.UnionType):
        args = [arg for arg in typing.get_args(annotation) if arg is not type(None)]
        return bool(args) and all(_is_simple_scalar(arg) for arg in args)
    return False


def is_flat_list(annotation: Any) -> bool:
    inner = _unwrap_optional(annotation)
    if typing.get_origin(inner) is not list:
        return False
    args = typing.get_args(inner)
    return bool(args) and _is_simple_scalar(args[0])


def _is_json_like(annotation: Any) -> bool:
    inner = _unwrap_optional(annotation)
    origin = typing.get_origin(inner)
    if origin in (list, dict):
        return True
    return "list[" in str(inner) or "dict[" in str(inner)


class JsonParamType(click.ParamType):
    name = "JSON"

    def convert(self, value: Any, param: click.Parameter | None, ctx: click.Context | None) -> Any:
        if not isinstance(value, str):
            return value
        try:
            return json.loads(value)
        except json.JSONDecodeError as exc:
            self.fail(f"{value!r} is not valid JSON ({exc.msg})", param, ctx)


def _help_text(name: str, field: Any) -> str | None:
    parts: list[str] = []
    description = (field.description or "").strip()
    if description:
        parts.append(description)
    if field.is_required():
        parts.append("[required]")
    else:
        default = field.default
        if field.default_factory is None and default is not None and not isinstance(default, (list, dict)):
            parts.append(f"[default: {default}]")
    return " ".join(parts) or None


def option_for_field(name: str, field: Any, group: OptionGroup) -> cloup.Option:
    annotation = field.annotation
    kwargs: dict[str, Any] = {
        "help": _help_text(name, field),
        "required": False,
        "default": None,
        "show_default": False,
        "group": group,
    }
    choices = _literal_choices(annotation)
    if choices:
        kwargs["type"] = click.Choice(choices)
    elif _is_bool(annotation):
        kwargs.update(is_flag=False, flag_value=True, type=click.BOOL, metavar="BOOL")
    elif _unwrap_optional(annotation) is int:
        kwargs["type"] = click.INT
    elif _unwrap_optional(annotation) is float:
        kwargs["type"] = click.FLOAT
    elif is_flat_list(annotation):
        kwargs.update(multiple=True, type=click.STRING)
    elif _is_json_like(annotation):
        kwargs["type"] = JsonParamType()
        kwargs["metavar"] = "JSON"
    else:
        kwargs["type"] = click.STRING
    return cloup.Option([f"--{flag_name(name)}", name], **kwargs)


def options_for_tool(tool_def: ToolDef, group: OptionGroup) -> list[cloup.Option]:
    return [
        option_for_field(name, field, group)
        for name, field in tool_def.input_model.model_fields.items()
    ]


def normalize_direct_value(name: str, field: Any, value: Any) -> Any:
    if is_flat_list(field.annotation) and isinstance(value, tuple):
        if not value:
            return None
        if len(value) == 1 and isinstance(value[0], str) and value[0].lstrip().startswith("["):
            try:
                parsed = json.loads(value[0])
            except json.JSONDecodeError as exc:
                raise ValueError(f"--{flag_name(name)}: invalid JSON array: {exc.msg}") from exc
            if not isinstance(parsed, list):
                raise ValueError(f"--{flag_name(name)}: expected a JSON array")
            return parsed
        return list(value)
    return value


__all__ = [
    "JsonParamType",
    "flag_name",
    "is_flat_list",
    "normalize_direct_value",
    "option_for_field",
    "options_for_tool",
]
