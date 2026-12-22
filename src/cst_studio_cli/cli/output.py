from __future__ import annotations

import json
import sys
from typing import Any, Sequence, TextIO

from pydantic import ValidationError

from .errors import CliError, ErrorType
from .settings import CliSettings

FORMATS: tuple[str, ...] = ("text", "json", "json-pretty")
DEFAULT_FORMAT = "text"

FORMAT_ENV_VAR = "CST_FORMAT"

_ASCII_MAP: tuple[tuple[str, str], ...] = (
    ("\u2014", "-"),
    ("\u2013", "-"),
    ("\u2026", "..."),
    ("\u00b7", "-"),
    ("\u00d7", "x"),
    ("\u2265", ">="),
    ("\u2264", "<="),
    ("\u00b1", "+/-"),
    ("\u00b5", "u"),
    ("\u03a9", "ohm"),
    ("\u00b0", "deg"),
    ("\u2192", "->"),
    ("\u00a0", " "),
)


def success(data: Any = None) -> dict[str, Any]:
    return {"status": "success", "data": {} if data is None else data}


def failure(
    error_type: ErrorType | str,
    message: str,
    *,
    details: Any = None,
    hint: str | None = None,
) -> dict[str, Any]:
    value = error_type.value if isinstance(error_type, ErrorType) else str(error_type)
    error: dict[str, Any] = {"type": value, "message": message}
    if details:
        error["details"] = details
    if hint:
        error["hint"] = hint
    return {"status": "error", "error": error}


def env_format() -> str | None:
    try:
        return CliSettings().format
    except ValidationError as exc:
        raise CliError(
            ErrorType.CST_INVALID_ARGUMENT,
            f"{FORMAT_ENV_VAR} requires one of: {', '.join(FORMATS)}",
        ) from exc


def consume_format(argv: Sequence[str]) -> tuple[str, list[str]]:
    fmt: str | None = None
    json_flag = False
    rest: list[str] = []
    index = 0
    while index < len(argv):
        token = argv[index]
        if token == "--json":
            json_flag = True
            index += 1
            continue
        if token in ("-f", "--format"):
            value = argv[index + 1] if index + 1 < len(argv) else None
            if value not in FORMATS:
                raise CliError(
                    ErrorType.CST_INVALID_ARGUMENT,
                    f"{token} requires one of: {', '.join(FORMATS)}",
                )
            fmt = value
            index += 2
            continue
        if token.startswith("--format="):
            value = token.split("=", 1)[1]
            if value not in FORMATS:
                raise CliError(
                    ErrorType.CST_INVALID_ARGUMENT,
                    f"--format requires one of: {', '.join(FORMATS)}",
                )
            fmt = value
            index += 1
            continue
        if token.startswith("-f") and not token.startswith("--") and len(token) > 2:
            value = token[2:]
            if value not in FORMATS:
                raise CliError(
                    ErrorType.CST_INVALID_ARGUMENT,
                    f"-f requires one of: {', '.join(FORMATS)}",
                )
            fmt = value
            index += 1
            continue
        rest.append(token)
        index += 1
    if json_flag:
        chosen = "json"
    elif fmt is not None:
        chosen = fmt
    else:
        chosen = env_format() or DEFAULT_FORMAT
    return chosen, rest


def to_ascii(text: str) -> str:
    for source, replacement in _ASCII_MAP:
        text = text.replace(source, replacement)
    return text.encode("ascii", "replace").decode("ascii")


def _scalar(value: Any) -> str:
    if value is None:
        return ""
    if value is True:
        return "yes"
    if value is False:
        return "no"
    return str(value)


def _render_table(rows: list[dict[str, Any]], indent: int) -> list[str]:
    keys: list[str] = []
    for row in rows:
        for key in row:
            if key not in keys:
                keys.append(key)
    if not keys:
        return []
    body = [[_scalar(row.get(key)) for key in keys] for row in rows]
    widths = [max(len(key), *(len(row[i]) for row in body)) for i, key in enumerate(keys)]
    pad = " " * indent
    lines = [pad + "  ".join(key.ljust(widths[i]) for i, key in enumerate(keys)).rstrip()]
    lines.append(pad + "  ".join("-" * widths[i] for i in range(len(keys))).rstrip())
    for row in body:
        lines.append(pad + "  ".join(row[i].ljust(widths[i]) for i in range(len(keys))).rstrip())
    return lines


def _render_value(value: Any, indent: int, lines: list[str]) -> None:
    pad = " " * indent
    if isinstance(value, dict):
        if not value:
            lines.append(f"{pad}(empty)")
            return
        for key, item in value.items():
            if item is None:
                continue
            if isinstance(item, dict):
                if not item:
                    lines.append(f"{pad}{key}: (empty)")
                else:
                    lines.append(f"{pad}{key}:")
                    _render_value(item, indent + 2, lines)
            elif isinstance(item, list):
                if not item:
                    lines.append(f"{pad}{key}: []")
                elif all(isinstance(row, dict) for row in item):
                    lines.append(f"{pad}{key}:")
                    lines.extend(_render_table(item, indent + 2))
                elif all(not isinstance(row, (dict, list)) for row in item):
                    lines.append(f"{pad}{key}: " + ", ".join(_scalar(row) for row in item))
                else:
                    lines.append(f"{pad}{key}: " + json.dumps(item, ensure_ascii=True, default=str))
            else:
                lines.append(f"{pad}{key}: {_scalar(item)}")
    elif isinstance(value, list):
        if value and all(isinstance(row, dict) for row in value):
            lines.extend(_render_table(value, indent))
        elif all(not isinstance(row, (dict, list)) for row in value):
            lines.append(pad + ", ".join(_scalar(row) for row in value))
        else:
            lines.append(pad + json.dumps(value, ensure_ascii=True, default=str))
    else:
        lines.append(pad + _scalar(value))


def render_data(data: Any) -> str:
    if data is None or data == {} or data == []:
        return "ok"
    lines: list[str] = []
    _render_value(data, 0, lines)
    return to_ascii("\n".join(lines))


def render_error(error: dict[str, Any]) -> str:
    kind = str(error.get("type") or "error")
    message = str(error.get("message") or "")
    lines = [f"error: {kind}"]
    if message:
        lines.append(f"  {message}")
    hint = error.get("hint")
    if hint:
        lines.append(f"  hint: {hint}")
    return to_ascii("\n".join(lines))


def emit(
    payload: dict[str, Any],
    fmt: str,
    *,
    out: TextIO | None = None,
    err: TextIO | None = None,
) -> int:
    out = sys.stdout if out is None else out
    err = sys.stderr if err is None else err
    if fmt in ("json", "json-pretty"):
        text = json.dumps(
            payload,
            ensure_ascii=True,
            default=str,
            indent=2 if fmt == "json-pretty" else None,
        )
        print(text, file=out)
        out.flush()
    elif payload.get("status") == "success":
        body = render_data(payload.get("data"))
        if body:
            print(body, file=out)
            out.flush()
    else:
        report = render_error(payload.get("error") or {})
        if report:
            print(report, file=err)
            err.flush()
    return 0 if payload.get("status") == "success" else 1


__all__ = [
    "DEFAULT_FORMAT",
    "FORMATS",
    "FORMAT_ENV_VAR",
    "consume_format",
    "emit",
    "env_format",
    "failure",
    "render_data",
    "render_error",
    "success",
    "to_ascii",
]
