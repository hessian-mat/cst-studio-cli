from __future__ import annotations

import zipfile
from pathlib import Path

from cli_util import run_json


def _make_project(root: Path, name: str = "patch") -> Path:
    root.mkdir(parents=True, exist_ok=True)
    project = root / f"{name}.cst"
    project.write_bytes(b"CST-BYTES")
    companion = root / name
    (companion / "Model").mkdir(parents=True)
    (companion / "Model" / "m.bin").write_bytes(b"model")
    (companion / "Result").mkdir()
    (companion / "Result" / "r.dat").write_bytes(b"results")
    return project


def test_backup_create_and_restore_cli(tmp_path: Path) -> None:
    project = _make_project(tmp_path / "work")
    code, payload, err = run_json(
        ["project", "backup", "create", "--project-path", str(project), "--label", "cli-test"]
    )
    assert code == 0
    assert err == ""
    data = payload["data"]
    archive = Path(data["backup_path"])
    assert archive.is_file()
    assert data["label"] == "cli-test"
    assert data["excluded"] == ["Result"]
    assert data["saved_before_copy"] is False
    assert data["files"] == 2
    with zipfile.ZipFile(archive) as zf:
        names = set(zf.namelist())
    assert names == {"manifest.json", "patch.cst", "patch/Model/m.bin"}

    target = tmp_path / "out" / "restored.cst"
    code, payload, err = run_json(
        [
            "project", "backup", "restore",
            "--project-path", str(target),
            "--backup-path", str(archive),
        ]
    )
    assert code == 0
    assert err == ""
    restored = payload["data"]
    assert restored["overwritten"] is False
    assert restored["source_project_path"] == str(project)
    assert restored["results_included"] is False
    assert target.read_bytes() == b"CST-BYTES"
    assert (tmp_path / "out" / "restored" / "Model" / "m.bin").read_bytes() == b"model"
    assert not (tmp_path / "out" / "restored" / "Result").exists()

    code, payload, _ = run_json(
        [
            "project", "backup", "restore",
            "--project-path", str(target),
            "--backup-path", str(archive),
        ]
    )
    assert code == 1
    assert payload["error"]["type"] == "invalid_argument"
    assert "--force" in payload["error"]["message"]

    code, payload, _ = run_json(
        [
            "project", "backup", "restore",
            "--project-path", str(target),
            "--backup-path", str(archive),
            "--force",
        ]
    )
    assert code == 0
    assert payload["data"]["overwritten"] is True


def test_backup_create_dry_run_and_errors(tmp_path: Path) -> None:
    project = _make_project(tmp_path / "work")
    code, payload, err = run_json(
        ["project", "backup", "create", "--project-path", str(project), "--dry-run"]
    )
    assert code == 0
    assert err == ""
    data = payload["data"]
    assert data["dry_run"] is True
    assert data["args"]["label"] is None
    assert data["files"] == 2
    assert data["excluded"] == ["Result"]
    assert data["locked"] is False
    assert not (tmp_path / "work" / "backups").exists()

    code, payload, _ = run_json(
        ["project", "backup", "create", "--project-path", str(tmp_path / "missing.cst")]
    )
    assert code == 1
    assert payload["error"]["type"] == "file_not_found"

    code, payload, _ = run_json(
        ["project", "backup", "create", "--project-path", str(project), "--label", "bad label!"]
    )
    assert code == 1
    assert payload["error"]["type"] == "invalid_argument"

    code, payload, _ = run_json(
        [
            "project", "backup", "restore",
            "--project-path", str(tmp_path / "x.cst"),
            "--backup-path", str(tmp_path / "nope.zip"),
        ]
    )
    assert code == 1
    assert payload["error"]["type"] == "file_not_found"


def test_backup_restore_dry_run_reports_plan(tmp_path: Path) -> None:
    project = _make_project(tmp_path / "work")
    code, payload, _ = run_json(
        ["project", "backup", "create", "--project-path", str(project)]
    )
    archive = payload["data"]["backup_path"]
    target = tmp_path / "out" / "restored.cst"
    code, payload, err = run_json(
        [
            "project", "backup", "restore",
            "--project-path", str(target),
            "--backup-path", archive,
            "--dry-run",
        ]
    )
    assert code == 0
    assert err == ""
    data = payload["data"]
    assert data["dry_run"] is True
    assert data["files"] == 2
    assert data["target_exists"] is False
    assert data["overwrites_target"] is False
    assert not target.exists()
