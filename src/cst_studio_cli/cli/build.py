from __future__ import annotations

import inspect
from pathlib import Path
from typing import Any

import click
import cloup
from click.shell_completion import CompletionItem, get_completion_class
from cloup import OptionGroup

from .. import __version__
from ..engine.tools import all_tools, get_tool
from ..settings import Settings
from ..engine.tools.registry import ToolDef
from . import dispatch
from . import params as params_mod
from . import skill_install as skills_mod
from .errors import ErrorType
from .output import failure, success

PROG = "cst-cli"

COMPLETION_SHELLS: tuple[str, ...] = ("bash", "zsh", "fish", "powershell")
COMPLETE_VAR = f"_{PROG.upper().replace('-', '_')}_COMPLETE"

_ENV_DISPLAY = {"discover": "CST_DISCOVER=0"}


def _environment_help() -> tuple[tuple[str, str], ...]:
    return tuple(
        (_ENV_DISPLAY.get(name, f"CST_{name.upper()}"), field.description or "")
        for name, field in Settings.model_fields.items()
    )


HELP_ENVIRONMENT: tuple[tuple[str, str], ...] = _environment_help()

NAMESPACE_HELP: dict[str, str] = {
    "boundary": "Boundary conditions, background and symmetry settings.",
    "docs": "Offline CST help and VBA reference.",
    "doctor": "Diagnose the CST installation and environment.",
    "env": "CST installation, libraries and Design Environment processes.",
    "geometry": "Geometry creation, booleans, transforms and entity edits.",
    "material": "Material library and material assignment.",
    "mesh": "Mesh settings, refinements and quality.",
    "monitor": "Field, far-field and probe monitors.",
    "parameter": "CST parameter reads and writes.",
    "pick": "Coordinate-based picking and session selection state.",
    "port": "Waveguide, discrete (point/face), lumped, Floquet and plane-wave ports.",
    "project": "Project lifecycle and project-level settings.",
    "result": "Result listing, reads and exports.",
    "python": "Execute Python inside the runtime process.",
    "session": "Attach to, detach from and inspect a CST session.",
    "simulation": "Start, stop, wait and inspect solver runs.",
    "solver": "Solver configuration.",
    "vba": "Raw VBA passthrough and VBA object reference.",
    "skills": "Install and manage the cst-cli agent skill for AI agent harnesses.",
}


MAX_HELP_WIDTH = 200


def _context_settings() -> dict[str, Any]:
    return {"help_option_names": ["-h", "--help"], "max_content_width": MAX_HELP_WIDTH}


def _group_callback(**kwargs: Any) -> None:
    ctx = click.get_current_context()
    if ctx.invoked_subcommand is None:
        click.echo(ctx.get_help())
        ctx.exit(0)


class _FullShortHelpMixin:
    def get_short_help_str(self, limit: int = 45) -> str:
        if self.short_help:
            return inspect.cleandoc(self.short_help)
        if self.help:
            return " ".join(inspect.cleandoc(self.help).partition("\n\n")[0].split())
        return ""


class CliCommand(_FullShortHelpMixin, cloup.Command):
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        settings = {**_context_settings(), **(kwargs.pop("context_settings", None) or {})}
        super().__init__(*args, context_settings=settings, **kwargs)


class CliGroup(_FullShortHelpMixin, cloup.Group):
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        settings = {**_context_settings(), **(kwargs.pop("context_settings", None) or {})}
        kwargs.setdefault("invoke_without_command", True)
        kwargs.setdefault("no_args_is_help", False)
        kwargs.setdefault("callback", _group_callback)
        super().__init__(*args, context_settings=settings, **kwargs)


class RootGroup(CliGroup):
    def format_help(self, ctx: click.Context, formatter: Any) -> None:
        self.format_usage(ctx, formatter)
        self.format_aliases(ctx, formatter)
        self.format_help_text(ctx, formatter)
        self.format_commands(ctx, formatter)
        formatter.write_many_sections(
            [
                cloup.HelpSection(
                    heading="Environment",
                    definitions=[(name, text) for name, text in HELP_ENVIRONMENT],
                )
            ],
            aligned=True,
        )
        self.format_params(ctx, formatter)
        if self.must_show_constraints(ctx):
            self.format_constraints(ctx, formatter)
        self.format_epilog(ctx, formatter)


def _global_options(*, include_version: bool = False) -> list[cloup.Option]:
    group = OptionGroup("Global options")
    options: list[cloup.Option] = [
        cloup.Option(
            ["-f", "--format", "cli_format"],
            type=click.Choice(["text", "json", "json-pretty"]),
            default=None,
            show_default=False,
            help="Output format",
            group=group,
        ),
        cloup.Option(
            ["--json", "cli_json"],
            is_flag=True,
            default=False,
            show_default=False,
            help="Shorthand for --format json",
            group=group,
        ),
        cloup.Option(
            ["-v", "--verbose", "cli_verbose"],
            is_flag=True,
            default=False,
            show_default=False,
            help="Show the VBA script",
            group=group,
        ),
    ]
    if include_version:
        def show_version(ctx: click.Context, param: click.Parameter, value: bool) -> None:
            if not value or ctx.resilient_parsing:
                return
            click.echo(f"{PROG} {__version__}")
            ctx.exit()

        options.append(
            cloup.Option(
                ["-V", "--version"],
                is_flag=True,
                is_eager=True,
                expose_value=False,
                callback=show_version,
                help="Show the version and exit.",
            )
        )
    return options


def _tool_common_options() -> list[cloup.Option]:
    input_group = OptionGroup("Input options")
    options = [
        cloup.Option(
            ["--args-json", "cli_args_json"],
            metavar="JSON",
            default=None,
            help="Inline JSON arguments",
            group=input_group,
        ),
        cloup.Option(
            ["--args-file", "cli_args_file"],
            metavar="PATH",
            default=None,
            help="UTF-8 JSON arguments file",
            group=input_group,
        ),
        cloup.Option(
            ["--args-stdin", "cli_args_stdin"],
            is_flag=True,
            default=False,
            help="Read JSON arguments from stdin",
            group=input_group,
        ),
        cloup.Option(
            ["--dry-run", "cli_dry_run"],
            is_flag=False,
            flag_value=True,
            type=click.BOOL,
            default=None,
            metavar="BOOL",
            help="Validate the call without invoking the tool",
        ),
    ]
    return [*options, *_global_options()]


POSITIONAL_FIELDS: dict[str, tuple[str, ...]] = {
    "docs search": ("query",),
    "docs read": ("topic",),
}


def _make_tool_command(tool_def: ToolDef) -> CliCommand:
    param_group = OptionGroup("Parameters")
    field_options = params_mod.options_for_tool(tool_def, param_group)
    positional = POSITIONAL_FIELDS.get(" ".join(tool_def.path), ())
    arguments = [
        click.Argument([f"cli_pos_{field}"], metavar=field.upper(), required=False)
        for field in positional
    ]
    params = [*arguments, *field_options, *_tool_common_options()]

    def callback(**kwargs: Any) -> dict[str, Any]:
        for field in positional:
            positional_value = kwargs.pop(f"cli_pos_{field}", None)
            if positional_value is not None and kwargs.get(field) is None:
                kwargs[field] = positional_value
        return dispatch.run_tool(tool_def, kwargs)

    return CliCommand(
        tool_def.path[-1],
        callback=callback,
        help=tool_def.description,
        params=params,
    )


def _make_tool_list_command() -> CliCommand:
    def callback(**kwargs: Any) -> dict[str, Any]:
        tools = all_tools()
        data = {
            "count": len(tools),
            "tools": [
                {
                    "name": tool.name,
                    "command": " ".join(tool.path),
                    "description": tool.description,
                }
                for tool in tools
            ],
        }
        return success(data)

    return CliCommand(
        "list",
        callback=callback,
        help="List every supported command.",
        params=_global_options(),
    )


def _complete_tool_name(
    ctx: click.Context, param: click.Parameter, incomplete: str
) -> list[CompletionItem]:
    return [
        CompletionItem(tool.name, help=tool.description)
        for tool in all_tools()
        if tool.name.startswith(incomplete)
    ]


def _make_tool_describe_command() -> CliCommand:
    group = OptionGroup("Parameters")

    def callback(tool_name: str, **kwargs: Any) -> dict[str, Any]:
        try:
            tool_def = get_tool(tool_name)
        except KeyError:
            return failure(
                ErrorType.CST_UNKNOWN_COMMAND,
                f"unknown tool {tool_name!r}",
                hint="run: cst-cli tool list",
            )
        data = {
            "name": tool_def.name,
            "command": " ".join(tool_def.path),
            "description": tool_def.description,
            "requires_project": tool_def.requires_project,
            "parameters": tool_def.input_model.model_json_schema(),
        }
        return success(data)

    option = cloup.Option(
        ["--tool", "tool_name"],
        required=True,
        metavar="NAME",
        help="Tool slug or command path.",
        group=group,
        shell_complete=_complete_tool_name,
    )
    return CliCommand(
        "describe",
        callback=callback,
        help="Show the full reference for one command.",
        params=[option, *_global_options()],
    )


def _meta_tool_group() -> CliGroup:
    group = CliGroup("tool", help="Inspect the tool catalog.", params=_global_options())
    group.add_command(_make_tool_list_command())
    group.add_command(_make_tool_describe_command())
    return group


def _make_completion_command() -> CliCommand:
    def callback(shell: str, **kwargs: Any) -> None:
        ctx = click.get_current_context()
        root = ctx.find_root().command
        completer = get_completion_class(shell)
        if completer is None:
            raise click.BadParameter(f"unsupported shell: {shell}", param_hint="SHELL")
        click.echo(completer(root, {}, PROG, COMPLETE_VAR).source())

    argument = click.Argument(
        ["shell"], metavar="SHELL", type=click.Choice(COMPLETION_SHELLS)
    )
    return CliCommand(
        "completion",
        callback=callback,
        help="Print the shell completion script for bash, zsh, fish or PowerShell.",
        params=[argument, *_global_options()],
    )


SKILL_TARGET_HELP = (
    "Harness to act on; repeatable or comma-separated, 'all' selects every target."
)

SKILL_TARGET_ALL = "all"


def _complete_skill_target(
    ctx: click.Context, param: click.Parameter, incomplete: str
) -> list[CompletionItem]:
    prefix, sep, partial = incomplete.rpartition(",")
    chosen = {part.strip() for part in prefix.split(",")} if sep else set()
    if SKILL_TARGET_ALL in chosen:
        return []
    entries = [(SKILL_TARGET_ALL, "Every supported target")]
    entries.extend((target.name, target.label) for target in skills_mod.TARGETS)
    return [
        CompletionItem(f"{prefix}{sep}{name}" if sep else name, help=label)
        for name, label in entries
        if name not in chosen and name.startswith(partial)
    ]


def _skill_targets_option(group: OptionGroup) -> cloup.Option:
    return cloup.Option(
        ["--target", "skill_targets"],
        multiple=True,
        metavar="NAME",
        help=SKILL_TARGET_HELP,
        shell_complete=_complete_skill_target,
        group=group,
    )


def _skill_scope_option(default: str, group: OptionGroup) -> cloup.Option:
    return cloup.Option(
        ["--scope", "skill_scope"],
        type=click.Choice(skills_mod.SCOPES),
        default=default,
        show_default=True,
        help="Scope to act on: user (machine-wide), project (below --root), or auto (both).",
        group=group,
    )


def _skill_root_option(group: OptionGroup) -> cloup.Option:
    return cloup.Option(
        ["--root", "skill_root"],
        metavar="DIR",
        default=None,
        help="Project directory for project scope (default: the current directory).",
        group=group,
    )


def _skill_targets(kwargs: dict[str, Any]) -> list[str] | None:
    raw = list(kwargs.get("skill_targets") or ())
    return raw or None


def _skills_root(raw: str | None) -> Path | dict[str, Any]:
    root = Path(raw) if raw else Path.cwd()
    if raw is not None and not root.is_dir():
        return failure(
            ErrorType.CST_FILE_NOT_FOUND,
            f"root directory does not exist: {root}",
            hint="pass an existing directory to --root",
        )
    return root


def _skills_data(
    action: str, results: list[dict[str, Any]], *, scope: str, root: Path
) -> dict[str, Any]:
    return {
        "skill": skills_mod.SKILL_NAME,
        "package_version": __version__,
        "action": action,
        "scope": scope,
        "root": str(root),
        "results": results,
    }


def _skills_status_run(
    targets: list[str] | None, scope: str, root: Path, check: bool
) -> dict[str, Any]:
    try:
        rows = skills_mod.status_skill(targets, scope=scope, root=root)
    except ValueError as exc:
        return failure(
            ErrorType.CST_INVALID_ARGUMENT, str(exc), hint="run: cst-cli skills status"
        )
    data = _skills_data("status", rows, scope=scope, root=root)
    if check:
        problems = [row for row in rows if row["status"] not in ("current", "not-detected")]
        if problems:
            return failure(
                ErrorType.CST_EXECUTION_FAILED,
                f"{len(problems)} target(s) are not current.",
                details=data,
                hint="run: cst-cli skills install",
            )
    return success(data)


def _skills_action_run(
    action: str,
    results: list[dict[str, Any]],
    *,
    scope: str,
    root: Path,
    ok_statuses: tuple[str, ...],
    empty_message: str,
    failure_message: str,
    failure_hint: str,
) -> dict[str, Any]:
    data = _skills_data(action, results, scope=scope, root=root)
    if not results:
        data["message"] = empty_message
        return success(data)
    if any(row["status"] in ok_statuses for row in results):
        return success(data)
    return failure(
        ErrorType.CST_EXECUTION_FAILED,
        failure_message,
        details=data,
        hint=failure_hint,
    )


def _make_skills_install_command(name: str, *, update: bool) -> CliCommand:
    group = OptionGroup("Parameters")
    options: list[Any] = [
        _skill_targets_option(group),
        _skill_scope_option("user", group),
        _skill_root_option(group),
    ]
    if not update:
        options.append(
            cloup.Option(
                ["--force"],
                is_flag=True,
                default=False,
                help="Overwrite modified or unmanaged copies.",
                group=group,
            )
        )
    options.extend(_global_options())

    def callback(**kwargs: Any) -> dict[str, Any]:
        root = _skills_root(kwargs.get("skill_root"))
        if not isinstance(root, Path):
            return root
        scope = kwargs.get("skill_scope") or "user"
        try:
            if update:
                results = skills_mod.update_skill(
                    _skill_targets(kwargs), scope=scope, root=root
                )
            else:
                results = skills_mod.install_skill(
                    _skill_targets(kwargs),
                    scope=scope,
                    root=root,
                    force=bool(kwargs.get("force")),
                )
        except ValueError as exc:
            return failure(
                ErrorType.CST_INVALID_ARGUMENT, str(exc), hint="run: cst-cli skills status"
            )
        action = "update" if update else "install"
        return _skills_action_run(
            action,
            results,
            scope=scope,
            root=root,
            ok_statuses=("installed", "updated", "current"),
            empty_message=(
                f"No agent harness detected for {scope} scope. Run `cst-cli skills status` "
                "to list targets, or pass --target NAME to act anyway."
            ),
            failure_message=f"No target was {action}ed.",
            failure_hint="Inspect the results, or re-run with --force to overwrite modified copies.",
        )

    return CliCommand(
        name,
        callback=callback,
        help=(
            "Refresh installed copies of the cst-cli skill from this package."
            if update
            else "Install the cst-cli skill into detected agent harnesses (or the named targets)."
        ),
        params=options,
    )


def _make_skills_status_command() -> CliCommand:
    group = OptionGroup("Parameters")

    def callback(**kwargs: Any) -> dict[str, Any]:
        root = _skills_root(kwargs.get("skill_root"))
        if not isinstance(root, Path):
            return root
        return _skills_status_run(
            _skill_targets(kwargs),
            kwargs.get("skill_scope") or "auto",
            root,
            bool(kwargs.get("check")),
        )

    return CliCommand(
        "status",
        callback=callback,
        help="Show every supported harness, whether it is detected, and its install state.",
        params=[
            _skill_targets_option(group),
            _skill_scope_option("auto", group),
            _skill_root_option(group),
            cloup.Option(
                ["--check"],
                is_flag=True,
                default=False,
                help="Fail unless every detected target is current.",
                group=group,
            ),
            *_global_options(),
        ],
    )


def _make_skills_uninstall_command() -> CliCommand:
    group = OptionGroup("Parameters")

    def callback(**kwargs: Any) -> dict[str, Any]:
        root = _skills_root(kwargs.get("skill_root"))
        if not isinstance(root, Path):
            return root
        scope = kwargs.get("skill_scope") or "user"
        try:
            results = skills_mod.uninstall_skill(
                _skill_targets(kwargs),
                scope=scope,
                root=root,
                force=bool(kwargs.get("force")),
            )
        except ValueError as exc:
            return failure(
                ErrorType.CST_INVALID_ARGUMENT, str(exc), hint="run: cst-cli skills status"
            )
        return _skills_action_run(
            "uninstall",
            results,
            scope=scope,
            root=root,
            ok_statuses=("removed", "absent"),
            empty_message=(
                f"No agent harness detected for {scope} scope. Run `cst-cli skills status` "
                "to list targets, or pass --target NAME to act anyway."
            ),
            failure_message="No target was uninstalled.",
            failure_hint="Inspect the results, or re-run with --force to remove modified copies.",
        )

    return CliCommand(
        "uninstall",
        callback=callback,
        help="Remove only the skill copies and blocks managed by cst-cli skills.",
        params=[
            _skill_targets_option(group),
            _skill_scope_option("user", group),
            _skill_root_option(group),
            cloup.Option(
                ["--force"],
                is_flag=True,
                default=False,
                help="Also remove modified or unmanaged copies.",
                group=group,
            ),
            *_global_options(),
        ],
    )


def _make_skills_path_command() -> CliCommand:
    group = OptionGroup("Parameters")

    def callback(**kwargs: Any) -> dict[str, Any]:
        root = _skills_root(kwargs.get("skill_root"))
        if not isinstance(root, Path):
            return root
        try:
            data = skills_mod.skill_paths(
                _skill_targets(kwargs),
                scope=kwargs.get("skill_scope") or "auto",
                root=root,
            )
        except ValueError as exc:
            return failure(
                ErrorType.CST_INVALID_ARGUMENT, str(exc), hint="run: cst-cli skills status"
            )
        return success(data)

    return CliCommand(
        "path",
        callback=callback,
        help="Print the packaged skill directory and the install locations per harness.",
        params=[
            _skill_targets_option(group),
            _skill_scope_option("auto", group),
            _skill_root_option(group),
            *_global_options(),
        ],
    )


def _skills_default_callback(**kwargs: Any) -> Any:
    ctx = click.get_current_context()
    if ctx.invoked_subcommand is not None:
        return None
    return _skills_status_run(None, "auto", Path.cwd(), False)


def _skills_group() -> CliGroup:
    group = CliGroup(
        "skills",
        help="Install and manage the cst-cli agent skill for AI agent harnesses.",
        params=_global_options(),
        callback=_skills_default_callback,
    )
    group.add_command(_make_skills_install_command("install", update=False))
    group.add_command(_make_skills_install_command("update", update=True))
    group.add_command(_make_skills_status_command())
    group.add_command(_make_skills_uninstall_command())
    group.add_command(_make_skills_path_command())
    return group


def _tool_tree(tools: list[ToolDef]) -> dict[str, Any]:
    tree: dict[str, Any] = {}
    for tool_def in tools:
        node = tree
        for part in tool_def.path[:-1]:
            node = node.setdefault(part, {})
        node[tool_def.path[-1]] = tool_def
    return tree


def _populate(group: CliGroup, tree: dict[str, Any], *, depth: int) -> None:
    for name in sorted(tree):
        node = tree[name]
        if isinstance(node, ToolDef):
            group.add_command(_make_tool_command(node), name)
            continue
        help_text = NAMESPACE_HELP.get(name) if depth == 0 else None
        sub_group = CliGroup(name, help=help_text, params=_global_options())
        _populate(sub_group, node, depth=depth + 1)
        group.add_command(sub_group, name)


def build_cli() -> CliGroup:
    root = RootGroup(
        PROG,
        help="Drive CST Studio Suite from the shell.",
        params=_global_options(include_version=True),
    )
    tree = _tool_tree(all_tools())
    _populate(root, tree, depth=0)
    root.add_command(_meta_tool_group())
    root.add_command(_make_completion_command())
    root.add_command(_skills_group())
    return root


__all__ = [
    "CliCommand",
    "CliGroup",
    "HELP_ENVIRONMENT",
    "NAMESPACE_HELP",
    "PROG",
    "RootGroup",
    "build_cli",
]
