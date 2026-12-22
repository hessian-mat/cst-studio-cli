from __future__ import annotations

import contextlib
import io
import json
import sys
from typing import Any, Sequence

from cst_studio_cli.cli import main


def run_cli(argv: Sequence[str], *, stdin: str | None = None) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    original_stdin = sys.stdin
    if stdin is not None:
        sys.stdin = io.StringIO(stdin)
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(list(argv))
    finally:
        sys.stdin = original_stdin
    return code, out.getvalue(), err.getvalue()


def run_json(argv: Sequence[str], *, stdin: str | None = None) -> tuple[int, dict[str, Any], str]:
    code, out, err = run_cli([*argv, "--json"], stdin=stdin)
    payload = json.loads(out) if out.strip() else {}
    return code, payload, err
