from __future__ import annotations

from typing import Any, Literal

from pydantic import Field, model_validator

from ...vba import VBABuilder
from ..helper import add_history
from ..registry import EntityRef, Name, ProjectInput, ToolContext, tool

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
    "nas": "NASTRAN",
}
def import_cad_block(
    file_path: str,
    fmt: str,
    name: str | None = None,
    component: str | None = None,
) -> str:
    builder = VBABuilder(_IMPORT_OBJECTS[fmt]).call("Reset").set("FileName", file_path)
    if fmt == "stl":
        object_name = name or component or "Import"
        component_name = component or name or "Import"
        builder.set("Name", object_name).set("Component", component_name).set(
            "ScaleToUnit", "True"
        )
    elif fmt in {"igs", "obj"}:
        builder.set("Name", name or "Import")
    elif fmt == "stp":
        builder.set("Healing", "True")
    return builder.call("Read").build()


def export_cad_block(
    file_path: str,
    fmt: str,
    component: str | None = None,
    solid: str | None = None,
) -> str:
    builder = VBABuilder(_EXPORT_OBJECTS[fmt]).call("Reset").set("FileName", file_path)
    if fmt == "stl":
        if solid is None or ":" not in solid:
            raise ValueError(
                "STL export writes a single solid: pass solid as 'component:solid'"
            )
        comp, solid_name = solid.split(":", 1)
        builder.set("Name", solid_name).set("Component", comp).call("Write")
        return builder.build()
    if component:
        builder.set("Write", component)
    else:
        builder.call("WriteAll")
    return builder.build()


class ImportInput(ProjectInput):
    file_format: Literal["sat", "stp", "stl", "igs", "dxf", "obj"] = Field(
        description="CAD format: sat, stp (STEP), stl, igs (IGES), dxf, or obj."
    )
    file_path: str = Field(min_length=1, description="Path to the CAD file to import.")
    name: Name | None = Field(
        default=None,
        description="Imported object name (STL, IGES and OBJ); default 'Import'.",
    )
    component: Name | None = Field(
        default=None,
        description="Target component name (STL only); default uses the object name.",
    )

    @model_validator(mode="after")
    def _check_target(self) -> "ImportInput":
        if self.file_format == "stl":
            return self
        if self.component is not None:
            raise ValueError(
                f"{self.file_format.upper()} import has no component property; "
                "use name (igs/obj) or omit both (stp/sat/dxf)"
            )
        if self.file_format in {"stp", "sat", "dxf"} and self.name is not None:
            raise ValueError(
                f"CST 2025 {self.file_format.upper()} import has no name property; omit name"
            )
        return self


class ExportInput(ProjectInput):
    file_format: Literal["stl", "sat", "stp", "igs", "nas"] = Field(
        description="CAD format: stl, sat, stp (STEP), igs (IGES), or nas (NASTRAN)."
    )
    output: str = Field(min_length=1, description="Output CAD file path.")
    component: Name | None = Field(
        default=None,
        description=(
            "Component name to export (non-STL formats); omit to export the whole model."
        ),
    )
    solid: EntityRef | None = Field(
        default=None,
        description="Solid reference 'component:solid' to export (STL only).",
    )

    @model_validator(mode="after")
    def _check_target(self) -> "ExportInput":
        if self.file_format == "stl":
            if self.component is not None:
                raise ValueError(
                    "component is not used for STL export; pass solid as 'component:solid'"
                )
            if not self.solid or ":" not in self.solid:
                raise ValueError(
                    "STL export writes a single solid: pass solid as 'component:solid'"
                )
            return self
        if self.solid is not None:
            raise ValueError(
                "solid only applies to STL export; use component for other formats"
            )
        return self


@tool(
    path=("geometry", "import"),
    description="Import a CAD file (STEP, IGES, STL, SAT, DXF, OBJ) into the project.",
)
def import_cad(args: ImportInput, ctx: ToolContext) -> dict[str, Any]:
    code = import_cad_block(args.file_path, args.file_format, args.name, args.component)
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
    code = export_cad_block(args.output, args.file_format, args.component, args.solid)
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
