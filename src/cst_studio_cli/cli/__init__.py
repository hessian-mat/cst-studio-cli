from __future__ import annotations

import os
import sys
from typing import Any, Sequence

import click
from click.exceptions import NoSuchCommand

from .build import PROG, build_cli
from . import dispatch
from .dispatch import exception_envelope
from .errors import CliError, ErrorType
from .output import DEFAULT_FORMAT, consume_format, emit, env_format, failure


def _click_error_envelope(exc: click.ClickException) -> dict[str, Any]:
    if isinstance(exc, NoSuchCommand):
        error_type = ErrorType.CST_UNKNOWN_COMMAND
    else:
        error_type = ErrorType.CST_INVALID_ARGUMENT
    details: dict[str, Any] | None = None
    ctx = getattr(exc, "ctx", None)
    if ctx is not None:
        try:
            usage = ctx.get_usage().strip()
        except Exception:  # noqa: BLE001 - usage is optional context
            usage = ""
        if usage:
            details = {"usage": usage}
    return failure(error_type, exc.format_message(), details=details)


def _silence_stdout() -> None:
    try:
        devnull = os.open(os.devnull, os.O_WRONLY)
        try:
            os.dup2(devnull, sys.stdout.fileno())
        finally:
            os.close(devnull)
    except Exception:  # noqa: BLE001 - best effort on a dead pipe
        pass


def _consume_verbose(argv: list[str]) -> tuple[bool, list[str]]:
    verbose = False
    rest: list[str] = []
    for token in argv:
        if token in ("-v", "--verbose"):
            verbose = True
        else:
            rest.append(token)
    return verbose, rest


def _error_format(argv: list[str]) -> str:
    if "--json" in argv:
        return "json"
    try:
        return env_format() or DEFAULT_FORMAT
    except CliError:
        return DEFAULT_FORMAT


def _main(argv: list[str]) -> int:
    try:
        fmt, rest = consume_format(argv)
    except CliError as exc:
        return emit(exception_envelope(exc), _error_format(argv))

    verbose, rest = _consume_verbose(rest)
    token = dispatch.set_verbose(verbose)
    try:
        root = build_cli()
        result = root.main(args=rest, prog_name=PROG, standalone_mode=False)
    except click.ClickException as exc:
        return emit(_click_error_envelope(exc), fmt)
    except click.Abort:
        return emit(failure(ErrorType.CST_EXECUTION_FAILED, "aborted"), fmt)
    except KeyboardInterrupt:
        return 1
    except Exception as exc:  # noqa: BLE001 - always answer one envelope
        return emit(
            failure(
                ErrorType.CST_EXECUTION_FAILED,
                f"unhandled {type(exc).__name__}: {exc}",
                details={"exception": type(exc).__name__},
            ),
            fmt,
        )
    finally:
        dispatch.reset_verbose(token)

    if isinstance(result, dict) and result.get("status") in ("success", "error"):
        return emit(result, fmt)
    if isinstance(result, int):
        return result
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    try:
        return _main(args)
    except BrokenPipeError:
        _silence_stdout()
        return 0


__all__ = ["main", "PROG"]
