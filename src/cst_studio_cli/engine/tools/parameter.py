from __future__ import annotations

from typing import Annotated, Any

from pydantic import Field, StringConstraints, model_validator

from ..vba import vba_escape
from ..vba.safety import dimension_expression
from .helper import add_history, execute_now, query_line, to_scaler
from .registry import Dimension, ProjectInput, ToolContext, tool

ParamName = Annotated[str, StringConstraints(pattern=r"^[A-Za-z_][A-Za-z0-9_]*$")]


class ParameterListInput(ProjectInput):
    pass


class ParameterGetInput(ProjectInput):
    name: ParamName = Field(description="Parameter name.")


class ParameterSetInput(ProjectInput):
    name: ParamName = Field(description="Parameter name.")
    value: Dimension = Field(description="Parameter value (number or expression).")


class ParameterSetBatchInput(ProjectInput):
    names: list[ParamName] = Field(min_length=1, description="Parameter names.")
    values: list[Dimension] = Field(min_length=1, description="Parameter values or expressions.")

    @model_validator(mode="after")
    def _check_lengths(self) -> "ParameterSetBatchInput":
        if len(self.names) != len(self.values):
            raise ValueError("names and values must have the same length")
        return self


class ParameterDeleteInput(ProjectInput):
    name: ParamName = Field(description="Parameter name to delete.")


def batch_parameters_vba(names: list[str], values: list[Any]) -> str:
    count = len(names)
    lines = [
        f"Dim names(1 To {count}) As String",
        f"Dim values(1 To {count}) As String",
    ]
    for index, (name, value) in enumerate(zip(names, values), start=1):
        escaped_name = vba_escape(name, "name")
        escaped_value = vba_escape(dimension_expression(value, "value"), "value")
        lines.append(f'names({index}) = "{escaped_name}"')
        lines.append(f'values({index}) = "{escaped_value}"')
    lines.append("StoreParameters names, values")
    return "\n".join(lines)


@tool(
    path=("parameter", "list"),
    description="List design parameters with their expressions and evaluated values.",
)
def parameter_list(args: ParameterListInput, ctx: ToolContext) -> dict[str, Any]:
    lines = [
        "Dim cstQParamCount As Long",
        "Dim cstQParamIndex As Long",
        "Dim cstQParamName As String",
        "Dim cstQParamValue As Double",
        "cstQParamCount = GetNumberOfParameters()",
        "For cstQParamIndex = 0 To cstQParamCount - 1",
        "  cstQParamName = GetParameterName(cstQParamIndex)",
        "  cstQParamValue = GetParameterNValue(cstQParamIndex)",
        '  Debug.Print "PARAM" & vbTab & cstQParamName & vbTab & CStr(cstQParamValue)',
        "Next cstQParamIndex",
    ]
    rows = query_line(ctx, lines)
    parameters: list[dict[str, Any]] = []
    for row in rows:
        parts = row.split("\t")
        if len(parts) >= 3 and parts[0] == "PARAM":
            parameters.append(
                {"name": parts[1], "value": to_scaler(parts[2])}
            )
    return {
        "project_path": args.project_path,
        "count": len(parameters),
        "parameters": parameters,
    }


@tool(
    path=("parameter", "get"),
    description="Read one design parameter's expression and evaluated numeric value.",
)
def parameter_get(args: ParameterGetInput, ctx: ToolContext) -> dict[str, Any]:
    lines = [
        "Dim cstQParam As Double",
        f'cstQParam = RestoreParameter("{args.name}")',
        'Debug.Print "value" & vbTab & CStr(cstQParam)',
    ]
    rows = query_line(ctx, lines)
    value: Any = None
    found = False
    for row in rows:
        key, sep, raw = row.rstrip("\r").partition("\t")
        if sep and key == "value":
            value = to_scaler(raw)
            found = True
            break
    if not found:
        raise ValueError("parameter query returned no value")
    return {
        "project_path": args.project_path,
        "name": args.name,
        "value": value,
    }


@tool(
    path=("parameter", "set"),
    description="Set or create one design parameter; the value may be a numeric expression.",
)
def parameter_set(args: ParameterSetInput, ctx: ToolContext) -> dict[str, Any]:
    expression = dimension_expression(args.value, "value")
    code = (
        f'StoreParameter "{vba_escape(args.name, "name")}", '
        f'"{vba_escape(expression, "value")}"'
    )
    result = execute_now(ctx, args.project_path, code)
    result.update({"name": args.name, "value": args.value})
    return result


@tool(
    path=("parameter", "set-batch"),
    description="Define multiple design parameters in one StoreParameters history step.",
)
def parameter_set_batch(args: ParameterSetBatchInput, ctx: ToolContext) -> dict[str, Any]:
    code = batch_parameters_vba(args.names, args.values)
    return add_history(ctx, args.project_path, "Define Parameters", code)


@tool(
    path=("parameter", "delete"),
    description="Delete a design parameter from the project.",
)
def parameter_delete(args: ParameterDeleteInput, ctx: ToolContext) -> dict[str, Any]:
    code = f'DeleteParameter "{vba_escape(args.name, "name")}"'
    result = execute_now(ctx, args.project_path, code)
    result["name"] = args.name
    return result


__all__ = [
    "ParamName",
    "ParameterDeleteInput",
    "ParameterGetInput",
    "ParameterListInput",
    "ParameterSetBatchInput",
    "ParameterSetInput",
    "batch_parameters_vba",
    "parameter_delete",
    "parameter_get",
    "parameter_list",
    "parameter_set",
    "parameter_set_batch",
]
