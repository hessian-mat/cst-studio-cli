from __future__ import annotations

from typing import Any, Literal

from pydantic import Field, field_validator

from ...vba import VBABuilder
from ..helper import add_history
from ..registry import Name, ProjectInput, ToolContext, tool

_IMPORT_OBJECTS = {
    "sat": "SAT",
    "stp": "STEP",
    "stl": "STL",
    "igs": "IGES",
    "dxf": "DXF",
    "obj": "OBJ",
}
_EXPORT_OBJECTS = {
    "stl": "STL",
    "sat": "SAT",
    "stp": "STEP",
    "igs": "IGES",
    "obj": "OBJ",
    "nas": "NASTRAN",
}
_FORMAT_ALIASES = {
    "step": "stp",
    "iges": "igs",
    "nastran": "nas",
    "stereolithography": "stl",
}


def import_cad_block(
    file_path: str, fmt: str, component: str
) -> str:
    builder = (
        VBABuilder(_IMPORT_OBJECTS[fmt])
        .call("Reset")
        .set("FileName", file_path)
        .set("Name", component)
        .set("Component", component)
    )
    if fmt == "stl":
        builder.set("ScaleToUnit", "True")
    elif fmt in {"stp", "sat", "igs"}:
        builder.set("Healing", "True")
    return builder.call("Read").build()


def export_cad_block(
    file_path: str, fmt: str, component: str | None = None
) -> str:
    builder = (
        VBABuilder(_EXPORT_OBJECTS[fmt])
        .call("Reset")
        .set("FileName", file_path)
    )
    if component:
        builder.set("Component", component)
    return builder.call("Write").build()


class ImportInput(ProjectInput):
    file_format: Literal["sat", "stp", "stl", "igs", "dxf", "obj"] = Field(
        description="CAD format: sat, stp (STEP), stl, igs (IGES), dxf, or obj."
    )
    file_path: str = Field(min_length=1, description="Path to the CAD file to import.")
    component: Name = Field(
        default="Import", description="Component (and imported name) for the CAD file."
    )

    @field_validator("file_format", mode="before")
    @classmethod
    def _normalize_format(cls, value: Any) -> Any:
        if isinstance(value, str):
            text = value.strip().lower()
            return _FORMAT_ALIASES.get(text, text)
        return value


class ExportInput(ProjectInput):
    file_format: Literal["stl", "sat", "stp", "igs", "obj", "nas"] = Field(
        description="CAD format: stl, sat, stp (STEP), igs (IGES), obj, or nas (NASTRAN)."
    )
    output: str = Field(min_length=1, description="Output CAD file path.")
    component: Name | None = Field(
        default=None, description="Restrict export to one component."
    )

    @field_validator("file_format", mode="before")
    @classmethod
    def _normalize_format(cls, value: Any) -> Any:
        if isinstance(value, str):
            text = value.strip().lower()
            return _FORMAT_ALIASES.get(text, text)
        return value


@tool(
    path=("geometry", "import"),
    description="Import a CAD file (STEP, IGES, STL, SAT, DXF, OBJ) into the project.",
)
def import_cad(args: ImportInput, ctx: ToolContext) -> dict[str, Any]:
    code = import_cad_block(args.file_path, args.file_format, args.component)
    return add_history(
        ctx,
        args.project_path,
        f"Import {args.file_format.upper()}: {args.file_path}",
        code,
    )


@tool(
    path=("geometry", "export"),
    description="Export the model or a component to a CAD format.",
)
def export_cad(args: ExportInput, ctx: ToolContext) -> dict[str, Any]:
    code = export_cad_block(args.output, args.file_format, args.component)
    return add_history(
        ctx,
        args.project_path,
        f"Export {args.file_format.upper()}: {args.output}",
        code,
    )


__all__ = [
    "ExportInput",
    "ImportInput",
    "export_cad",
    "export_cad_block",
    "import_cad",
    "import_cad_block",
]
