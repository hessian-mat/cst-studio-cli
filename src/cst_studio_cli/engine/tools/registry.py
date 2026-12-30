from __future__ import annotations

import inspect
import warnings
from dataclasses import dataclass
from typing import (
    Annotated,
    Any,
    Callable,
    Union,
    get_type_hints,
)

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StrictFloat,
    StrictInt,
    StrictStr,
    StringConstraints,
)

from ..vba.safety import dimension_expression, is_dimension_number

# Some tool inputs use short field names that shadow deprecated Pydantic v1
# helpers on BaseModel (copy/validate); they are plain fields here.
warnings.filterwarnings(
    "ignore",
    message=r'Field name "(copy|validate)" in ".*" shadows an attribute in parent ".*"',
    category=UserWarning,
)


def _check_dimension(value: Any) -> Any:
    dimension_expression(value)
    return value


def _check_positive_dimension(value: Any) -> Any:
    if is_dimension_number(value) and float(value) <= 0:
        raise ValueError("must be a positive number or parameter expression")
    return value


def _check_non_negative_dimension(value: Any) -> Any:
    if is_dimension_number(value) and float(value) < 0:
        raise ValueError("must be a non-negative number or parameter expression")
    return value


Dimension = Annotated[
    Union[StrictInt, StrictFloat, StrictStr],
    AfterValidator(_check_dimension),
]
PositiveDimension = Annotated[Dimension, AfterValidator(_check_positive_dimension)]
NonNegativeDimension = Annotated[
    Dimension, AfterValidator(_check_non_negative_dimension)
]

Name = Annotated[
    str,
    StringConstraints(pattern=r"^[A-Za-z_][A-Za-z0-9_ .-]{0,99}$"),
]
EntityRef = Annotated[
    str,
    StringConstraints(
        pattern=r"^[A-Za-z_][A-Za-z0-9_ .-]{0,99}(?::[A-Za-z_][A-Za-z0-9_ .-]{0,99})?$"
    ),
]
_ELEMENT_REF_PATTERN = (
    r"^[A-Za-z_][A-Za-z0-9_ .-]{0,99}"
    r":[A-Za-z_][A-Za-z0-9_ .-]{0,99}"
)
_POINT_SUFFIX_PATTERN = r"@[^:@\r\n]+,[^:@\r\n]+,[^:@\r\n]+"
FaceSpec = Annotated[
    str,
    StringConstraints(
        pattern=(
            _ELEMENT_REF_PATTERN
            + r"(?::[A-Za-z0-9_.-]{1,64}|"
            + _POINT_SUFFIX_PATTERN
            + r")$"
        )
    ),
]
PointSpec = Annotated[
    str,
    StringConstraints(pattern=_ELEMENT_REF_PATTERN + _POINT_SUFFIX_PATTERN + r"$"),
]
EdgeSpec = Annotated[
    str,
    StringConstraints(
        pattern=(
            _ELEMENT_REF_PATTERN
            + r"(?::[0-9]+:[0-9]+|"
            + _POINT_SUFFIX_PATTERN
            + r")$"
        )
    ),
]


class ToolInput(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True,
        allow_inf_nan=False,
    )


class ProjectInput(ToolInput):
    project_path: str = Field(
        min_length=1,
        description="Path to the target .cst project.",
    )


@dataclass
class ToolContext:
    project: Any = None
    executor: Any = None
    environment: Any = None
    project_path: str | None = None
    verbose: bool = False

    def require_project(self, project_path: str | None = None) -> Any:
        if self.project is None:
            path = project_path or self.project_path
            if not path:
                raise RuntimeError("no CST project is attached to this tool context")
            from ..core import cst as cst_core

            self.project = cst_core.attach_project(path, self.environment)
        return self.project

    def require_executor(self, target: str = "mws") -> Any:
        if self.executor is None:
            project = self.require_project()
            from ..vba import VbaExecutor

            self.executor = VbaExecutor(project, target=target)
        return self.executor


ToolHandler = Callable[[Any, ToolContext], dict[str, Any]]
DryRunPlanner = Callable[[Any], dict[str, Any]]


@dataclass(frozen=True)
class ToolDef:
    name: str
    path: tuple[str, ...]
    description: str
    input_model: type[ToolInput]
    handler: ToolHandler
    requires_project: bool
    dry_run: DryRunPlanner | None = None


_TOOLS: dict[str, ToolDef] = {}


def tool(
    *,
    path: str | tuple[str, ...],
    description: str,
    dry_run: DryRunPlanner | None = None,
) -> Callable[[ToolHandler], ToolHandler]:
    parts = tuple(path.split()) if isinstance(path, str) else tuple(str(p) for p in path)
    if not parts or any(not part for part in parts):
        raise ValueError("tool path must be a non-empty sequence of names")
    name = "-".join(parts)

    def decorator(func: ToolHandler) -> ToolHandler:
        signature = inspect.signature(func)
        params = list(signature.parameters.values())
        if not params:
            raise TypeError(f"{func.__qualname__}: handler needs an argument model parameter")
        try:
            hints = get_type_hints(func)
        except Exception as exc:  # noqa: BLE001 - report annotation resolution failures
            raise TypeError(
                f"{func.__qualname__}: cannot resolve annotations: {exc}"
            ) from exc
        model = hints.get(params[0].name)
        if not (isinstance(model, type) and issubclass(model, ToolInput)):
            raise TypeError(
                f"{func.__qualname__}: first parameter must be annotated with a ToolInput subclass"
            )
        if name in _TOOLS:
            raise ValueError(f"tool {name!r} is already registered")
        _TOOLS[name] = ToolDef(
            name=name,
            path=parts,
            description=description,
            input_model=model,
            handler=func,
            requires_project=issubclass(model, ProjectInput),
            dry_run=dry_run,
        )
        return func

    return decorator


def all_tools() -> list[ToolDef]:
    return sorted(_TOOLS.values(), key=lambda item: item.path)


def get_tool(name_or_path: str) -> ToolDef:
    if not isinstance(name_or_path, str) or not name_or_path.strip():
        raise KeyError(name_or_path)
    key = name_or_path.strip()
    if key in _TOOLS:
        return _TOOLS[key]
    slug = "-".join(key.split())
    if slug in _TOOLS:
        return _TOOLS[slug]
    raise KeyError(name_or_path)


__all__ = [
    "Dimension",
    "DryRunPlanner",
    "EntityRef",
    "EdgeSpec",
    "FaceSpec",
    "Name",
    "PointSpec",
    "NonNegativeDimension",
    "PositiveDimension",
    "ProjectInput",
    "ToolContext",
    "ToolDef",
    "ToolHandler",
    "ToolInput",
    "all_tools",
    "get_tool",
    "tool",
]
