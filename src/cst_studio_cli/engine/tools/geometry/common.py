from __future__ import annotations

import re
from typing import Any

from pydantic import Field

from ...vba import VbaValidationError, validate_name, vba_escape
from ...vba.safety import dimension_expression, is_dimension_number
from ..pick import resolve_element_id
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
            "face must be 'component:solid:face_id' or 'component:solid@x,y,z', "
            f"got {face!r}"
        )
    component, name, face_id = parts
    validate_name(component, "component")
    validate_name(name, "solid")
    if not _FACE_ID_RE.match(face_id):
        raise VbaValidationError(f"Invalid face_id {face_id!r}")
    return component, name, face_id


def parse_face_at(face: str) -> tuple[str, str, tuple[str, str, str]]:
    ref, marker, coords = face.partition("@")
    if not marker:
        raise VbaValidationError(
            f"face must be 'component:solid@x,y,z', got {face!r}"
        )
    parts = ref.split(":")
    if len(parts) != 2:
        raise VbaValidationError(
            f"face must be 'component:solid@x,y,z', got {face!r}"
        )
    component, name = parts
    validate_name(component, "component")
    validate_name(name, "solid")
    xyz = coords.split(",")
    if len(xyz) != 3 or any(not value.strip() for value in xyz):
        raise VbaValidationError(f"face coordinates must be 'x,y,z', got {coords!r}")
    values = tuple(
        dimension_expression(value.strip(), "face coordinate") for value in xyz
    )
    return component, name, (values[0], values[1], values[2])


def resolve_face_specs(
    ctx: Any, faces: list[str]
) -> list[tuple[str, str, str]]:
    resolved: list[tuple[str, str, str]] = []
    for face in faces:
        if "@" in face:
            component, name, (x, y, z) = parse_face_at(face)
            face_id = resolve_element_id(
                ctx, f"{component}:{name}", "face", x, y, z
            )
            if face_id < 0:
                raise ValueError(
                    f"could not resolve face on solid {component}:{name} at {x},{y},{z}"
                )
            resolved.append((component, name, str(face_id)))
        else:
            resolved.append(parse_face_spec(face))
    return resolved


def pick_face_line(component: str, solid: str, face_id: str = "1") -> str:
    ref = f"{component}:{solid}"
    return (
        f'Pick.PickFaceFromId "{vba_escape(ref, "solid")}", '
        f'"{vba_escape(face_id, "face_id")}"'
    )


def pick_faces_code(faces: list[tuple[str, str, str]]) -> str:
    lines = ["Pick.ClearAllPicks"]
    lines.extend(pick_face_line(component, solid, face_id) for component, solid, face_id in faces)
    return "\n".join(lines)


__all__ = [
    "ShapeInput",
    "dimension_combine",
    "parse_face_at",
    "parse_face_spec",
    "pick_face_line",
    "pick_faces_code",
    "resolve_face_specs",
]
