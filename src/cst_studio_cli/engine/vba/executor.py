from __future__ import annotations

import locale
import re
import tempfile
import time as _time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterable

from .safety import VbaValidationError, validate_vba_input

_DEFAULT_TIMEOUT = 30.0
_QUERY_FILE_WAIT_LIMIT = 2.0
_QUERY_POLL_INTERVAL = 0.01

_EXECUTOR_CANDIDATES: tuple[tuple[str, str, str], ...] = (
    ("model3d._execute_vba_code", "model3d", "_execute_vba_code"),
    ("schematic.execute_vba_code", "schematic", "execute_vba_code"),
    ("modeler._execute_vba_code", "modeler", "_execute_vba_code"),
)
#: Design Studio schematics only expose schematic.execute_vba_code.
_SCHEMATIC_EXECUTOR_CANDIDATES: tuple[tuple[str, str, str], ...] = (
    ("schematic.execute_vba_code", "schematic", "execute_vba_code"),
)

_HISTORY_CANDIDATES: tuple[tuple[str, str], ...] = (
    ("modeler.add_to_history", "modeler"),
    ("model3d.add_to_history", "model3d"),
)

_SUB_MAIN_DECL_RE = re.compile(r"(?im)^\s*(?:public\s+|private\s+)?sub\s+main\b")
_SUB_MAIN_WRAP_RE = re.compile(
    r"(?is)^\s*sub\s+main\s*(?:\(\s*\))?[ \t]*\r?\n(.*?)\s*end\s+sub\s*$"
)
_DEBUG_PRINT_RE = re.compile(r"(?im)^(\s*)(?:Debug\.Print|MsgBox)\s+(.+)$")
_REM_RE = re.compile(r"(?i)rem(\s|$)")
_OPTION_RE = re.compile(r"(?i)option\s+\w+")


class VbaExecutionError(RuntimeError):
    def __init__(
        self,
        message: str,
        *,
        entrypoint: str | None = None,
        code: str | None = None,
        label: str | None = None,
        timed_out: bool = False,
        execution_state: str | None = None,
    ) -> None:
        super().__init__(message)
        self.entrypoint = entrypoint
        self.code = code
        self.label = label
        self.timed_out = timed_out
        if execution_state is not None:
            self.execution_state = execution_state
        elif timed_out:
            self.execution_state = "unknown"
        else:
            self.execution_state = None


@dataclass(frozen=True)
class ExecutionResult:
    entrypoint: str
    value: Any = None
    label: str | None = None


def _is_timeout(exc: Exception) -> bool:
    message = str(exc).lower()
    return isinstance(exc, TimeoutError) or "timeout" in message or "timed out" in message


def _combine_code(vba: str | Iterable[str]) -> str:
    if isinstance(vba, str):
        code = vba
    else:
        code = "\n".join(str(line) for line in vba)
    code = code.strip()
    if not code:
        raise VbaValidationError("VBA code must not be empty")
    return code


def wrap_sub_main(code: str) -> str:
    if not isinstance(code, str):
        raise VbaValidationError("VBA code must be a string")
    body = code.strip()
    if not body:
        raise VbaValidationError("VBA code must not be empty")
    if _SUB_MAIN_DECL_RE.search(body):
        return body if body.endswith("\n") else body + "\n"
    return f"Sub Main()\n{body}\nEnd Sub\n"


def strip_sub_main(code: str) -> str:
    lines = code.strip().splitlines()
    prefix: list[str] = []
    idx = 0
    while idx < len(lines):
        stripped = lines[idx].strip()
        if not stripped or stripped.startswith("'") or _REM_RE.match(stripped):
            if stripped:
                prefix.append(stripped)
        elif not _OPTION_RE.match(stripped):
            break
        idx += 1
    rest = "\n".join(lines[idx:])
    match = _SUB_MAIN_WRAP_RE.search(rest)
    if match:
        body = match.group(1).strip()
        return "\n".join([*prefix, body]).strip() + "\n"
    return code


class VbaExecutor:
    def __init__(
        self,
        project: Any,
        *,
        work_dir: str | Path | None = None,
        label_prefix: str = "cst_cli",
        default_timeout: float = _DEFAULT_TIMEOUT,
        target: str = "mws",
    ) -> None:
        if not isinstance(label_prefix, str) or not label_prefix.strip():
            raise VbaValidationError("label_prefix must be a non-empty string")
        if default_timeout < 0:
            raise ValueError("default_timeout must be non-negative")
        if target not in ("mws", "ds"):
            raise ValueError("target must be 'mws' or 'ds'")
        self._project = project
        self._work_dir = Path(work_dir) if work_dir is not None else None
        self._label_prefix = label_prefix
        self._default_timeout = float(default_timeout)
        self._target = target
        self._executor_candidates = (
            _SCHEMATIC_EXECUTOR_CANDIDATES if target == "ds" else _EXECUTOR_CANDIDATES
        )
        self._history_seq = 0

    def add_history(
        self,
        vba: str | Iterable[str],
        *,
        label: str | None = None,
        timeout: float | None = None,
        validate: bool = True,
    ) -> ExecutionResult:
        if self._target == "ds":
            raise VbaExecutionError(
                "Design Studio schematics have no VBA history; execute the code immediately instead"
            )
        code = _combine_code(vba)
        bare = strip_sub_main(code).strip("\n")
        if not bare.strip():
            raise VbaValidationError("VBA code must not be empty")
        if validate:
            validate_vba_input(bare)
        hist_label = self._next_label(label)
        resolved_timeout = self._resolve_timeout(timeout)

        entrypoint: str | None = None
        add: Callable[..., Any] | None = None
        for candidate_name, attribute in _HISTORY_CANDIDATES:
            target = getattr(self._project, attribute, None)
            candidate = getattr(target, "add_to_history", None)
            if callable(candidate):
                entrypoint = candidate_name
                add = candidate
                break
        if add is None or entrypoint is None:
            raise VbaExecutionError(
                "project exposes no add_to_history entrypoint",
                code=bare,
                label=hist_label,
            )
        try:
            result = add(hist_label, bare, timeout=resolved_timeout)
        except Exception as exc:  # noqa: BLE001 - surface CST failure as channel error
            raise self._exec_error(
                exc, entrypoint=entrypoint, code=code, label=hist_label
            ) from exc
        value = str(result) if result not in (None, "") else "ok"
        return ExecutionResult(entrypoint=entrypoint, value=value, label=hist_label)

    def execute(
        self,
        vba: str | Iterable[str],
        *,
        use_history: bool = False,
        validate: bool = True,
        timeout: float | None = None,
        label: str | None = None,
    ) -> ExecutionResult:
        if use_history:
            return self.add_history(vba, label=label, timeout=timeout, validate=validate)
        code = _combine_code(vba)
        if validate:
            validate_vba_input(code)
        return self._immediate(code, timeout=self._resolve_timeout(timeout))

    def execute_now(
        self,
        vba: str | Iterable[str],
        *,
        wrap: bool = True,
        validate: bool = True,
        timeout: float | None = None,
    ) -> ExecutionResult:
        code = _combine_code(vba)
        if validate:
            validate_vba_input(code)
        return self._immediate(code, timeout=self._resolve_timeout(timeout), wrap=wrap)

    def run_builder(
        self,
        builder: Any,
        *,
        use_history: bool = True,
        label: str | None = None,
        timeout: float | None = None,
        validate: bool = True,
    ) -> ExecutionResult:
        code = builder.build() if hasattr(builder, "build") else str(builder)
        return self.execute(
            code, use_history=use_history, validate=validate, timeout=timeout, label=label
        )


    def query(
        self,
        code: str,
        *,
        timeout: float | None = None,
        validate: bool = True,
    ) -> list[str]:
        code = _combine_code(code)
        if validate:
            validate_vba_input(code)
        resolved_timeout = self._resolve_timeout(timeout)
        output_path = self._query_path()
        escaped_path = str(output_path).replace('"', '""')
        body = strip_sub_main(code).strip("\n")
        body = _DEBUG_PRINT_RE.sub(r"\1Print #cstRtQueryFile, \2", body)
        wrapped = (
            "Dim cstRtQueryFile As Integer\n"
            "Dim cstQueryError As String\n"
            "cstRtQueryFile = FreeFile\n"
            f'Open "{escaped_path}" For Output As #cstRtQueryFile\n'
            "On Error GoTo cstQueryFailed\n"
            + body
            + "\n"
            "Close #cstRtQueryFile\n"
            "Exit Sub\n"
            "cstQueryFailed:\n"
            "cstQueryError = Err.Description\n"
            "Close #cstRtQueryFile\n"
            "Err.Raise vbObjectError + 1, , cstQueryError"
        )
        try:
            output_path.unlink(missing_ok=True)
            self._immediate(wrapped, timeout=resolved_timeout)
            deadline = _time.monotonic() + min(resolved_timeout, _QUERY_FILE_WAIT_LIMIT)
            while not output_path.is_file() and _time.monotonic() < deadline:
                _time.sleep(_QUERY_POLL_INTERVAL)
            if not output_path.is_file():
                raise VbaExecutionError(
                    "immediate VBA did not produce the query output file"
                )
            raw = output_path.read_bytes()
            for encoding in (
                "utf-8-sig",
                locale.getpreferredencoding(False),
                "mbcs",
                "cp1252",
            ):
                try:
                    return raw.decode(encoding).splitlines()
                except (LookupError, UnicodeDecodeError):
                    continue
            return raw.decode("utf-8", errors="replace").splitlines()
        finally:
            try:
                output_path.unlink(missing_ok=True)
            except OSError:
                pass

    def _immediate(
        self, code: str, *, timeout: float, wrap: bool = True
    ) -> ExecutionResult:
        wrapped = wrap_sub_main(code) if wrap else code
        entrypoint: str | None = None
        executor: Callable[..., Any] | None = None
        for candidate_name, attribute, method in self._executor_candidates:
            target = getattr(self._project, attribute, None)
            candidate = getattr(target, method, None)
            if callable(candidate):
                entrypoint = candidate_name
                executor = candidate
                break
        if executor is None or entrypoint is None:
            raise VbaExecutionError(
                f"active CST project exposes no immediate VBA executor for target {self._target!r}",
                code=code,
            )
        try:
            value = executor(wrapped, timeout=timeout)
        except Exception as exc:  # noqa: BLE001 - surface CST failure as channel error
            raise self._exec_error(exc, entrypoint=entrypoint, code=code) from exc
        if value is False:
            raise VbaExecutionError(
                f"{entrypoint} rejected immediate VBA execution",
                entrypoint=entrypoint,
                code=code,
            )
        return ExecutionResult(entrypoint=entrypoint, value=value)

    def _resolve_timeout(self, timeout: float | None) -> float:
        if timeout is None:
            return self._default_timeout
        if timeout < 0:
            raise ValueError("timeout must be non-negative")
        return float(timeout)

    def _query_path(self) -> Path:
        base = self._work_dir
        if base is None:
            base = Path(tempfile.gettempdir())
        else:
            base.mkdir(parents=True, exist_ok=True)
        return base / f"query_{uuid.uuid4().hex}.txt"

    def _next_label(self, label: str | None) -> str:
        if label is not None:
            if (
                not isinstance(label, str)
                or not label.strip()
                or "\n" in label
                or "\r" in label
            ):
                raise VbaValidationError("history label must be a non-empty single line")
            return label
        self._history_seq += 1
        return f"{self._label_prefix}_{self._history_seq}"

    @staticmethod
    def _exec_error(
        exc: Exception,
        *,
        entrypoint: str,
        code: str,
        label: str | None = None,
    ) -> VbaExecutionError:
        timed_out = _is_timeout(exc)
        return VbaExecutionError(
            str(exc),
            entrypoint=entrypoint,
            code=code,
            label=label,
            timed_out=timed_out,
            execution_state="unknown" if timed_out else None,
        )


__all__ = [
    "ExecutionResult",
    "VbaExecutionError",
    "VbaExecutor",
    "strip_sub_main",
    "wrap_sub_main",
]
