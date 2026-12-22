from __future__ import annotations

import re
from typing import Any

from pydantic import Field

from ...vba import VbaValidationError, validate_name
from ...vba.safety import dimension_expression, is_dimension_number
from ..registry import Name, ProjectInput

_FACE_ID_RE = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")


class ShapeInput(ProjectInput):
    name: Name = Field(description="Solid name.")
    component: Name = Field(default="component1", description="Component name.")
    material: Name = Field(default="PEC", description="Material name.")


def dimension_combine(left: Any, operator: str, right: Any) -> Any:
    if is_dimension_number(left) and is_dimension_number(right):
        if operator == "+":
            return left + right
        if operator == "-":
            return left - right
        raise ValueError(f"unsupported dimension operator {operator!r}")
    return f"({dimension_expression(left)}){operator}({dimension_expression(right)})"


def parse_face_spec(face: str) -> tuple[str, str, str]:
    parts = face.split(":")
    if len(parts) != 3:
        raise VbaValidationError(
            f"face must be 'component:solid:face_id', got {face!r}"
        )
    component, name, face_id = parts
    validate_name(component, "component")
    validate_name(name, "solid")
    if not _FACE_ID_RE.match(face_id):
        raise VbaValidationError(f"Invalid face_id {face_id!r}")
    return component, name, face_id


__all__ = [
    "ShapeInput",
    "dimension_combine",
    "parse_face_spec",
]
