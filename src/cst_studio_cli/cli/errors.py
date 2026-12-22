from __future__ import annotations

from enum import Enum
from typing import Any


class ErrorType(str, Enum):
    CST_UNKNOWN_COMMAND = "unknown_command"  # Unknown command
    CST_INVALID_ARGUMENT = "invalid_argument"  # Invalid input: args, JSON, etc.
    CST_FILE_NOT_FOUND = "file_not_found"  # File or path does not exist
    # CST_PIPE_NOT_SUPPORTED = "pipe_not_supported"  # Operation does not support piping
    CST_DEPENDENCY_UNAVAILABLE = "dependency_unavailable"  # Dependency unavailable, e.g. cst.interface cannot be imported
    CST_EXECUTION_FAILED = "execution_failed"  # Handler execution failed; fallback error


class CliError(Exception):
    def __init__(
        self,
        error_type: ErrorType,
        message: str,
        *,
        details: Any = None,
        hint: str | None = None,
    ) -> None:
        super().__init__(message)
        self.error_type = error_type
        self.message = message
        self.details = details
        self.hint = hint
