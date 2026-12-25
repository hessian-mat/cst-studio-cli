from __future__ import annotations

import json
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from pydantic import Field

from cli_util import run_json
from cst_studio_cli.engine.tools import registry
from cst_studio_cli.engine.tools.registry import ProjectInput, ToolInput, tool

_COMMAND = "_cli_probe_env_project"


class _RequiredProjectInput(ProjectInput):
    mode: str = Field(default="ok")


class _OptionalProjectInput(ToolInput):
    project_path: str | None = Field(default=None, description="Optional .cst project.")
    mode: str = Field(default="ok")


class _NoProjectInput(ToolInput):
    mode: str = Field(default="ok")


@contextmanager
def _probe(model: type[ToolInput], name: str) -> Iterator[tuple[str, ...]]:
    def handler(args: Any, ctx: Any) -> dict[str, Any]:  # noqa: ARG001
        return {"mode": args.mode}

    handler.__annotations__ = {"args": model, "ctx": Any, "return": dict[str, Any]}
    tool(path=(_COMMAND, name), description="probe")(handler)
    slug = f"{_COMMAND}-{name}"
    try:
        yield (_COMMAND, name)
    finally:
        registry._TOOLS.pop(slug, None)


def test_missing_project_path_fails_without_env(monkeypatch) -> None:
    monkeypatch.delenv("CST_PROJECT_PATH", raising=False)
    with _probe(_RequiredProjectInput, "required") as command:
        code, payload, err = run_json([*command, "--dry-run"])
    assert code == 1
    assert err == ""
    assert payload["status"] == "error"
    assert payload["error"]["type"] == "invalid_argument"
    assert "project_path" in payload["error"]["message"]


def test_env_project_path_fills_omitted_argument(monkeypatch, tmp_path: Path) -> None:
    project = tmp_path / "demo.cst"
    monkeypatch.setenv("CST_PROJECT_PATH", str(project))
    with _probe(_RequiredProjectInput, "env") as command:
        code, payload, err = run_json([*command, "--mode", "runtime", "--dry-run"])
    assert code == 0
    assert err == ""
    args = payload["data"]["args"]
    assert args["project_path"] == str(project)
    assert args["mode"] == "runtime"


def test_explicit_flag_and_args_json_override_env_project_path(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("CST_PROJECT_PATH", str(tmp_path / "env.cst"))
    with _probe(_RequiredProjectInput, "override") as command:
        code, payload, _ = run_json(
            [*command, "--project-path", str(tmp_path / "flag.cst"), "--dry-run"]
        )
        assert code == 0
        assert payload["data"]["args"]["project_path"] == str(tmp_path / "flag.cst")

        args_json = json.dumps({"project_path": str(tmp_path / "json.cst")})
        code, payload, _ = run_json([*command, "--args-json", args_json, "--dry-run"])
        assert code == 0
        assert payload["data"]["args"]["project_path"] == str(tmp_path / "json.cst")


def test_blank_env_project_path_is_ignored(monkeypatch) -> None:
    monkeypatch.setenv("CST_PROJECT_PATH", "   ")
    with _probe(_RequiredProjectInput, "blank") as command:
        code, payload, _ = run_json([*command, "--dry-run"])
    assert code == 1
    assert payload["error"]["type"] == "invalid_argument"
    assert "project_path" in payload["error"]["message"]


def test_tool_without_project_path_is_untouched(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("CST_PROJECT_PATH", str(tmp_path / "env.cst"))
    with _probe(_NoProjectInput, "noproj") as command:
        code, payload, _ = run_json([*command, "--dry-run"])
    assert code == 0
    assert payload["data"]["args"] == {"mode": "ok"}


def test_optional_project_path_is_not_filled(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("CST_PROJECT_PATH", str(tmp_path / "demo.cst"))
    with _probe(_OptionalProjectInput, "optional") as command:
        code, payload, _ = run_json([*command, "--dry-run"])
        assert code == 0
        assert payload["data"]["args"]["project_path"] is None

        # A real optional-project tool keeps its explicit opt-in semantics too.
        code, payload, _ = run_json(["material", "info", "--name", "Aluminum", "--dry-run"])
        assert code == 0
        assert payload["data"]["args"]["project_path"] is None


def test_batch_steps_inherit_env_project_path(monkeypatch, tmp_path: Path) -> None:
    project = tmp_path / "env.cst"
    monkeypatch.setenv("CST_PROJECT_PATH", str(project))
    batch_file = tmp_path / "batch.json"
    with _probe(_RequiredProjectInput, "batch") as command:
        own = tmp_path / "own.cst"
        batch_file.write_text(
            json.dumps(
                {
                    "steps": [
                        {"tool": " ".join(command), "args": {"mode": "inherited"}},
                        {
                            "tool": " ".join(command),
                            "args": {"mode": "explicit", "project_path": str(own)},
                        },
                        {"tool": "material info", "args": {"name": "Aluminum"}},
                    ]
                }
            ),
            encoding="utf-8",
        )
        code, payload, err = run_json(["batch", "--file-path", str(batch_file), "--dry-run"])
    assert code == 0
    assert err == ""
    steps = payload["data"]["steps"]
    assert steps[0]["args"]["project_path"] == str(project)
    assert steps[0]["args"]["mode"] == "inherited"
    assert steps[1]["args"]["project_path"] == str(own)
    assert steps[1]["args"]["mode"] == "explicit"
    # Optional project_path tools keep opt-in semantics inside batch steps as well.
    assert steps[2]["args"]["project_path"] is None


def test_batch_step_missing_project_path_fails_without_env(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.delenv("CST_PROJECT_PATH", raising=False)
    batch_file = tmp_path / "batch.json"
    with _probe(_RequiredProjectInput, "batchfail") as command:
        batch_file.write_text(
            json.dumps({"steps": [{"tool": " ".join(command), "args": {"mode": "x"}}]}),
            encoding="utf-8",
        )
        code, payload, _ = run_json(["batch", "--file-path", str(batch_file), "--dry-run"])
    assert code == 1
    assert payload["error"]["type"] == "invalid_argument"
    assert "step 1" in payload["error"]["message"]
    assert "project_path" in payload["error"]["message"]
