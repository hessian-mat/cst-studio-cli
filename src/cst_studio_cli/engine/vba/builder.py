from __future__ import annotations

import re
from typing import Any

from .safety import (
    VbaValidationError,
    validate_name,
    validate_vba_input,
    vba_dimension,
    vba_escape,
)

_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _require_identifier(value: Any, label: str) -> str:
    if not isinstance(value, str) or not _IDENT_RE.match(value):
        raise VbaValidationError(
            f"Invalid VBA {label} {value!r}: expected an identifier"
        )
    return value


class VBABuilder:
    def __init__(self, obj_name: str) -> None:
        self._obj_name = _require_identifier(obj_name, "object name")
        self._lines: list[str] = []
        self._with_block: list[str] = []

    def reset(self) -> VBABuilder:
        self._lines = []
        self._with_block = []
        return self

    def raw_line(self, line: str) -> VBABuilder:
        validate_vba_input(line)
        self._lines.append(line)
        return self

    def set(self, prop: str, value: str) -> VBABuilder:
        _require_identifier(prop, "property")
        self._with_block.append(f'.{prop} "{vba_escape(value, prop)}"')
        return self

    def set_value(self, prop: str, value: Any) -> VBABuilder:
        _require_identifier(prop, "property")
        self._with_block.append(f".{prop} {vba_dimension(value, prop)}")
        return self

    def set_number(self, prop: str, value: Any) -> VBABuilder:
        return self.set_value(prop, value)

    def set_double(self, prop: str, v1: Any, v2: Any) -> VBABuilder:
        _require_identifier(prop, "property")
        self._with_block.append(
            f".{prop} {vba_dimension(v1, prop)}, {vba_dimension(v2, prop)}"
        )
        return self

    def set_triple(self, prop: str, v1: Any, v2: Any, v3: Any) -> VBABuilder:
        _require_identifier(prop, "property")
        self._with_block.append(
            f".{prop} {vba_dimension(v1, prop)}, {vba_dimension(v2, prop)}, "
            f"{vba_dimension(v3, prop)}"
        )
        return self

    def set_point(self, prop: str, x: Any, y: Any, z: Any) -> VBABuilder:
        _require_identifier(prop, "property")
        if prop not in {"SetP1", "SetP2"}:
            raise VbaValidationError("Use SetP1 or SetP2 for point properties")
        self._with_block.append(
            f".{prop} False, {vba_dimension(x, prop)}, "
            f"{vba_dimension(y, prop)}, {vba_dimension(z, prop)}"
        )
        return self

    def set_bool(self, prop: str, value: bool) -> VBABuilder:
        _require_identifier(prop, "property")
        self._with_block.append(f'.{prop} "{"True" if value else "False"}"')
        return self

    def set_raw(self, prop: str, raw_value: str) -> VBABuilder:
        _require_identifier(prop, "property")
        validate_vba_input(raw_value)
        self._with_block.append(f".{prop} {raw_value}")
        return self

    def call(self, method: str) -> VBABuilder:
        _require_identifier(method, "method")
        self._with_block.append(f".{method}")
        return self

    def call_with_args(self, method: str, *args: str) -> VBABuilder:
        _require_identifier(method, "method")
        if args:
            arg_str = ", ".join(f'"{vba_escape(arg, method)}"' for arg in args)
            self._with_block.append(f".{method} {arg_str}")
        else:
            self._with_block.append(f".{method}")
        return self

    def build(self) -> str:
        lines = list(self._lines)
        if self._with_block:
            lines.append(f"With {self._obj_name}")
            lines.extend(f"  {stmt}" for stmt in self._with_block)
            lines.append("End With")
        return "\n".join(lines)

    def __str__(self) -> str:
        return self.build()


class VBAScript:
    def __init__(self) -> None:
        self._blocks: list[str] = []

    def add_block(self, builder: VBABuilder) -> VBAScript:
        self._blocks.append(builder.build())
        return self

    def add_raw(self, code: str) -> VBAScript:
        validate_vba_input(code)
        self._blocks.append(code)
        return self

    def add_comment(self, comment: str) -> VBAScript:
        flat = " ".join(comment.replace("\x00", " ").splitlines())
        self._blocks.append(f"' {vba_escape(flat, 'comment')}")
        return self

    def add_blank(self) -> VBAScript:
        self._blocks.append("")
        return self

    def build(self) -> str:
        out = ""
        for block in self._blocks:
            if block == "":
                if out:
                    out += "\n"
                continue
            if out:
                out += "\n\n"
            out += block
        return out

    def __str__(self) -> str:
        return self.build()


def component_name_pair(component: str, solid: str) -> tuple[str, str]:
    validate_name(component, "component")
    validate_name(solid, "solid")
    return component, solid


def solid_ref(component: str, solid: str) -> str:
    validate_name(component, "component")
    validate_name(solid, "solid")
    return f"{component}:{solid}"


__all__ = [
    "VBABuilder",
    "VBAScript",
    "component_name_pair",
    "solid_ref",
]
