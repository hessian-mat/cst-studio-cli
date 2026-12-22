from __future__ import annotations

import math
import re
from typing import Any


class VbaValidationError(ValueError):
    """A value or VBA fragment is unsafe or malformed to embed in generated VBA."""


_FORBIDDEN_CHARS = {
    "\r": "carriage return",
    "\n": "line feed",
    "\x00": "NUL",
    chr(0x2028): "line separator",
    chr(0x2029): "paragraph separator",
    "\x0b": "vertical tab",
    "\x0c": "form feed",
    "\x85": "next line",
}


def vba_escape(value: Any, field: str = "value") -> str:
    if not isinstance(value, str):
        raise VbaValidationError(f"{field} must be a string, got {type(value).__name__}")
    for ch, label in _FORBIDDEN_CHARS.items():
        if ch in value:
            raise VbaValidationError(f"{field} must not contain a {label} character")
    return value.replace('"', '""')


def vba_string_literal(value: Any, field: str = "value") -> str:
    return '"' + vba_escape(value, field) + '"'


def validate_tree_path(value: Any, field: str = "tree_path") -> str:
    if not isinstance(value, str) or not value.strip():
        raise VbaValidationError(f"{field} must be a non-empty string")
    if len(value) > 1024:
        raise VbaValidationError(f"{field} is too long (max 1024 characters)")
    return vba_escape(value, field)


def validate_file_path_arg(value: Any, field: str = "file_path") -> str:
    if not isinstance(value, str) or not value.strip():
        raise VbaValidationError(f"{field} must be a non-empty string")
    if len(value) > 4096:
        raise VbaValidationError(f"{field} is too long (max 4096 characters)")
    if '"' in value:
        raise VbaValidationError(f"{field} must not contain a double quote")
    return vba_escape(value, field)


def vba_number(value: Any, field: str = "value") -> str:
    if isinstance(value, bool):
        raise VbaValidationError(f"{field} must be a number, not a boolean")
    try:
        num = float(value)
    except (TypeError, ValueError):
        raise VbaValidationError(f"{field} must be a number, got {value!r}") from None
    if math.isnan(num) or math.isinf(num):
        raise VbaValidationError(f"{field} must be a finite number")
    if num == int(num) and abs(num) < 1e15:
        return str(int(num))
    return repr(num)


def vba_int(value: Any, field: str = "value") -> int:
    if isinstance(value, bool):
        raise VbaValidationError(f"{field} must be an integer, not a boolean")
    if isinstance(value, int):
        return value
    try:
        num = float(value)
    except (TypeError, ValueError):
        raise VbaValidationError(f"{field} must be an integer, got {value!r}") from None
    if not math.isfinite(num) or num != int(num):
        raise VbaValidationError(f"{field} must be an integer, got {value!r}")
    return int(num)


def vba_bool(value: Any) -> str:
    return "True" if bool(value) else "False"


def is_dimension_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def dimension_expression(value: Any, field: str = "value") -> str:
    if isinstance(value, bool):
        raise VbaValidationError(f"{field} must be a number or parameter expression, got {value!r}")
    if isinstance(value, str):
        expression = value.strip()
        if not expression:
            raise VbaValidationError(f"{field} expression must not be empty")
        if "\n" in expression or "\r" in expression:
            raise VbaValidationError(f"{field} expression must not contain line breaks")
        vba_escape(expression, field)
        return expression
    if is_dimension_number(value):
        return vba_number(value, field)
    raise VbaValidationError(
        f"{field} must be a number or parameter expression, got {value!r}"
    )


def vba_dimension(value: Any, field: str = "value") -> str:
    return '"' + vba_escape(dimension_expression(value, field), field) + '"'


_VALID_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_ .-]{0,99}$")


def validate_name(name: str, label: str = "name") -> str:
    if not isinstance(name, str) or not name:
        raise VbaValidationError(f"{label} cannot be empty")
    if not _VALID_NAME_RE.match(name):
        raise VbaValidationError(
            f"Invalid {label} '{name}': must start with letter/underscore, "
            "contain only alphanumeric, underscore, space, dot, hyphen, max 100 chars"
        )
    return name


_STMT_START = r"(?:^|:|\bThen\b|\bElse\b)[ \t]*(?:\d+[ \t]+)?"

_DANGEROUS_VBA_PATTERNS = [
    # process / program execution
    r"\bShell\b",
    r"\bShellExecute\w*\b",
    r"\bWScript\b",
    r"\bPowerShell\b",
    r"\bSendKeys\b",
    r"\bAppActivate\b",
    r"\bRunAndWait\b",
    r"\bAddClientCommandLine\b",
    r"\bDDE\w*\b",
    # COM automation
    r"\bCreateObject\b",
    r"\bGetObject\b",
    r"\bNew\s+(?:Scripting|IWshRuntimeLibrary|Shell32|MSXML2|WinHttp|ADODB)\b",
    # .NET process / reflection / IO
    r"\bProcess\s*\.\s*Start\b",
    r"\bSystem\s*\.\s*(?:Diagnostics|IO|Reflection|Net)\b",
    # native Win32 API
    r"\bDeclare\s+(?:PtrSafe\s+)?(?:Sub|Function)\b",
    r"\bPtrSafe\b",
    r'\bLib\s+"',
    # indirect execution
    r"\bCallByName\b",
    r"\bApplication\s*\.\s*Run\b",
    r"\bRunScript\b",
    r"\bRunMacro\b",
    r"\bMacro(?:Run|Open)\w*\b",
    r"\bExecuteGlobal\b",
    # filesystem
    r"(?<![.\w])Open\b.*?\b(?:For|As)\b",
    r"\bKill\b",
    r"\bFileCopy\b",
    r"\bMkDir\b",
    r"\bRmDir\b",
    _STMT_START + r"Name[ \t]+(?!As\b)\S.*?[ \t]+As\b",
    r"\bSetAttr\b",
    r"\bChDir\b",
    r"\bChDrive\b",
    r"\bEnviron\b",
]

_RAW_DANGEROUS_VBA_PATTERNS = [
    r"(?:'|\bRem\b)\s*#\s*(?:Reference|Language|Uses)\b",
    r"\bcmd\.exe\b",
    r"\bcmd\s*/[ck]\b",
    r"\bPowerShell\b",
    r"\bWScript\b",
    r"\bmshta\b",
]

_DANGEROUS_VBA_RE = re.compile(
    "|".join(_DANGEROUS_VBA_PATTERNS), re.IGNORECASE | re.MULTILINE
)
_RAW_DANGEROUS_VBA_RE = re.compile(
    "|".join(_RAW_DANGEROUS_VBA_PATTERNS), re.IGNORECASE | re.MULTILINE
)

_LINE_CONTINUATION_RE = re.compile(r"[ \t]+_[ \t]*\n")
_ENDS_WITH_CONTINUATION_RE = re.compile(r"[ \t]+_[ \t]*$")
_REM_RE = re.compile(r"Rem\b", re.IGNORECASE)
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def _normalize_newlines(code: str) -> str:
    return code.replace("\r\n", "\n").replace("\r", "\n")


def _mask_line(line: str, continued: bool, brackets: bool) -> str:
    out: list[str] = []
    i, n = 0, len(line)
    stmt_start = not continued
    while i < n:
        ch = line[i]
        if ch == '"':
            j = i + 1
            while j < n:
                if line[j] == '"':
                    if j + 1 < n and line[j + 1] == '"':
                        j += 2
                        continue
                    break
                j += 1
            closed = j < n
            out.append('"' + " " * (min(j, n) - i - 1) + ('"' if closed else ""))
            i = j + 1
            stmt_start = False
            continue
        if ch == "'":
            break
        if brackets and ch == "[":
            j = line.find("]", i + 1)
            j = n - 1 if j < 0 else j
            out.append(line[i : j + 1])
            i = j + 1
            stmt_start = False
            continue
        if (
            stmt_start
            and _REM_RE.match(line, i)
            and (i == 0 or not (line[i - 1].isalnum() or line[i - 1] == "_"))
        ):
            break
        if ch == ":":
            stmt_start = True
        elif not ch.isspace():
            stmt_start = False
        out.append(ch)
        i += 1
    return "".join(out)


def _mask_code(code: str, brackets: bool) -> str:
    masked: list[str] = []
    continued = False
    for line in code.split("\n"):
        m = _mask_line(line, continued, brackets)
        masked.append(m)
        continued = bool(_ENDS_WITH_CONTINUATION_RE.search(m))
    return _LINE_CONTINUATION_RE.sub(" ", "\n".join(masked))


def validate_vba_input(vba_code: str) -> str:
    """Scan raw VBA for dangerous patterns; return the code unchanged if safe."""
    if not isinstance(vba_code, str):
        raise VbaValidationError("VBA code must be a string")
    if _CONTROL_CHARS_RE.search(vba_code):
        raise VbaValidationError(
            "VBA code contains control characters (e.g. NUL), which are not allowed."
        )
    normalized = _normalize_newlines(vba_code)
    match = _RAW_DANGEROUS_VBA_RE.search(_LINE_CONTINUATION_RE.sub(" ", normalized))
    if not match:
        # Mask both ways so tokenizer ambiguity in `[...]` can't hide code.
        for brackets in (False, True):
            match = _DANGEROUS_VBA_RE.search(_mask_code(normalized, brackets))
            if match:
                break
    if match:
        raise VbaValidationError(
            f"VBA code contains potentially dangerous pattern: '{match.group().strip()}'."
        )
    return vba_code


__all__ = [
    "VbaValidationError",
    "dimension_expression",
    "is_dimension_number",
    "validate_file_path_arg",
    "validate_name",
    "validate_tree_path",
    "validate_vba_input",
    "vba_bool",
    "vba_dimension",
    "vba_escape",
    "vba_int",
    "vba_number",
    "vba_string_literal",
]
