from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from cli_util import run_cli, run_json


def _write(tmp_path: Path, payload: Any) -> str:
    path = tmp_path / "batch.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    return str(path)


def test_batch_runs_steps_in_order_and_reports_summary(tmp_path: Path) -> None:
    path = _write(
        tmp_path,
        {
            "steps": [
                {"tool": "python", "args": {"code": "result = 1 + 1"}},
                {"tool": "python", "args": {"code": "result = 2 + 3"}},
            ]
        },
    )
    code, payload, err = run_json(["batch", "--file-path", path])
    assert code == 0
    assert err == ""
    assert payload["status"] == "success"
    data = payload["data"]
    assert data["file"] == str(Path(path).resolve())
    assert data["total"] == 2
    assert data["succeeded"] == 2
    assert data["failed"] == 0
    assert data["elapsed_seconds"] >= 0
    steps = data["steps"]
    assert [step["step"] for step in steps] == [1, 2]
    assert [step["tool"] for step in steps] == ["python", "python"]
    assert [step["status"] for step in steps] == ["success", "success"]
    assert [step["data"]["result"] for step in steps] == [2, 5]
    assert [step["data"]["stdout"] for step in steps] == ["", ""]


def test_batch_accepts_bare_list_and_tool_slug(tmp_path: Path) -> None:
    path = _write(
        tmp_path,
        [
            {"tool": "python", "args": {"code": "result = 'a'"}},
            {"tool": "python", "args": {"code": "result = 'b'"}},
        ],
    )
    code, payload, err = run_json(["batch", "--file-path", path])
    assert code == 0
    assert err == ""
    steps = payload["data"]["steps"]
    assert [step["data"]["result"] for step in steps] == ["a", "b"]


def test_batch_stops_at_first_failure_and_returns_step_report(tmp_path: Path) -> None:
    path = _write(
        tmp_path,
        {
            "steps": [
                {"tool": "python", "args": {"code": "result = 1"}},
                {"tool": "python", "args": {"code": "raise ValueError('boom')"}},
                {"tool": "python", "args": {"code": "result = 3"}},
            ]
        },
    )
    code, payload, err = run_json(["batch", "--file-path", path])
    assert code == 1
    assert err == ""
    assert payload["status"] == "error"
    error = payload["error"]
    assert error["type"] == "execution_failed"
    assert "step 2 of 3 (python)" in error["message"]
    assert "boom" in error["message"]
    details = error["details"]
    assert details["total"] == 3
    assert details["succeeded"] == 1
    assert details["failed"] == 1
    assert [step["status"] for step in details["steps"]] == ["success", "error"]
    assert details["steps"][1]["error"]["type"] == "execution_failed"


def test_batch_validates_every_step_before_running_any(tmp_path: Path) -> None:
    marker = tmp_path / "ran.txt"
    path = _write(
        tmp_path,
        {
            "steps": [
                {
                    "tool": "python",
                    "args": {"code": f"result = open({marker.as_posix()!r}, 'w').write('x')"},
                },
                {"tool": "geometry create brick", "args": {"project_path": "demo.cst"}},
            ]
        },
    )
    code, payload, err = run_json(["batch", "--file-path", path])
    assert code == 1
    assert err == ""
    error = payload["error"]
    assert error["type"] == "invalid_argument"
    assert "step 2 (geometry create brick)" in error["message"]
    assert "Field required" in error["message"]
    assert not marker.exists()


def test_batch_rejects_unknown_tool_and_bad_step_shape(tmp_path: Path) -> None:
    path = _write(
        tmp_path,
        {"steps": [{"tool": "python", "args": {"code": "result = 1"}}, {"tool": "no such tool"}]},
    )
    code, payload, _ = run_json(["batch", "--file-path", path])
    assert code == 1
    assert payload["error"]["type"] == "invalid_argument"
    assert "step 2 (no such tool): unknown tool" in payload["error"]["message"]

    path = _write(tmp_path, {"steps": [{"tool": "python"}]})
    code, payload, _ = run_json(["batch", "--file-path", path])
    assert code == 1
    assert payload["error"]["type"] == "invalid_argument"
    assert "step 1 (python): code: Field required" in payload["error"]["message"]

    path = _write(tmp_path, {"steps": [{"tool": "python", "arg": {"code": "x"}}]})
    code, payload, _ = run_json(["batch", "--file-path", path])
    assert code == 1
    assert payload["error"]["type"] == "invalid_argument"
    assert "arg" in payload["error"]["message"]

    path = _write(tmp_path, {"steps": [{"tool": "python", "args": {"code": "result = 1"}}], "extra": 1})
    code, payload, _ = run_json(["batch", "--file-path", path])
    assert code == 1
    assert payload["error"]["type"] == "invalid_argument"
    assert "extra" in payload["error"]["message"]


def test_batch_file_errors(tmp_path: Path) -> None:
    missing = tmp_path / "missing.json"
    code, payload, _ = run_json(["batch", "--file-path", str(missing)])
    assert code == 1
    assert payload["error"]["type"] == "file_not_found"
    assert "batch file not found" in payload["error"]["message"]

    broken = tmp_path / "broken.json"
    broken.write_text("{not json", encoding="utf-8")
    code, payload, _ = run_json(["batch", "--file-path", str(broken)])
    assert code == 1
    assert payload["error"]["type"] == "invalid_argument"
    assert "not valid JSON" in payload["error"]["message"]

    empty = _write(tmp_path, {"steps": []})
    code, payload, _ = run_json(["batch", "--file-path", empty])
    assert code == 1
    assert payload["error"]["type"] == "invalid_argument"

    code, payload, _ = run_json(["batch"])
    assert code == 1
    assert payload["error"]["type"] == "invalid_argument"
    assert "file" in payload["error"]["message"]


def test_batch_help_lists_file_option() -> None:
    code, out, err = run_cli(["batch", "--help"])
    assert code == 0
    assert err == ""
    assert "Usage: cst-cli batch" in out
    assert "--file-path" in out


def test_batch_dry_run_plans_steps_without_running_any(tmp_path: Path) -> None:
    marker = tmp_path / "ran.txt"
    path = _write(
        tmp_path,
        {
            "steps": [
                {
                    "tool": "python",
                    "args": {"code": f"result = open({marker.as_posix()!r}, 'w').write('x')"},
                },
                {
                    "tool": "geometry create brick",
                    "args": {
                        "project_path": "demo.cst",
                        "name": "patch",
                        "x_min": 0,
                        "x_max": "L/2",
                        "y_min": 0,
                        "y_max": 10,
                        "z_min": 0,
                        "z_max": "h",
                    },
                },
            ],
        },
    )
    code, payload, err = run_json(["batch", "--file-path", path, "--dry-run"])
    assert code == 0
    assert err == ""
    assert payload["status"] == "success"
    data = payload["data"]
    assert data["dry_run"] is True
    assert data["args"] == {"file_path": str(Path(path).resolve())}
    assert data["total"] == 2
    steps = data["steps"]
    assert [step["step"] for step in steps] == [1, 2]
    assert [step["tool"] for step in steps] == ["python", "geometry create brick"]
    assert [step["status"] for step in steps] == ["planned", "planned"]
    assert steps[1]["args"]["project_path"] == "demo.cst"
    assert steps[1]["args"]["x_max"] == "L/2"
    assert steps[1]["args"]["component"] == "component1"
    assert not marker.exists()


def test_batch_dry_run_reports_invalid_step(tmp_path: Path) -> None:
    path = _write(
        tmp_path,
        {"steps": [{"tool": "python", "args": {"code": "result = 1"}}, {"tool": "no such tool"}]},
    )
    code, payload, _ = run_json(["batch", "--file-path", path, "--dry-run"])
    assert code == 1
    assert payload["status"] == "error"
    assert payload["error"]["type"] == "invalid_argument"
    assert "step 2 (no such tool)" in payload["error"]["message"]


def test_batch_text_output_stays_single_document(tmp_path: Path) -> None:
    path = _write(tmp_path, {"steps": [{"tool": "python", "args": {"code": "result = 7"}}]})
    code, out, err = run_cli(["batch", "--file-path", path])
    assert code == 0
    assert err == ""
    assert "total: 1" in out
    assert "succeeded: 1" in out

    path = _write(
        tmp_path, {"steps": [{"tool": "python", "args": {"code": "raise RuntimeError('nope')"}}]}
    )
    code, out, err = run_cli(["batch", "--file-path", path])
    assert code == 1
    assert out == ""
    assert "error: execution_failed" in err
    assert "nope" in err
