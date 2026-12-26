from __future__ import annotations

import hashlib
import json
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import pytest

from cst_studio_cli.engine.core import backup as backup_core

FIXED = datetime(2026, 12, 26, 8, 0, 0, tzinfo=timezone.utc)
STAMP = "20261226T080000Z"


def _make_project(root: Path, name: str = "patch") -> Path:
    root.mkdir(parents=True, exist_ok=True)
    project = root / f"{name}.cst"
    project.write_bytes(b"CST-PROJECT-BYTES")
    companion = root / name
    (companion / "Model").mkdir(parents=True)
    (companion / "Model" / "model.bin").write_bytes(b"model-data")
    (companion / "Result").mkdir()
    (companion / "Result" / "big.dat").write_bytes(b"result-data" * 10)
    (companion / "Model" / "session.lok").write_text("lock", encoding="utf-8")
    return project


def _manifest(zip_path: Path) -> dict:
    with zipfile.ZipFile(zip_path) as archive:
        return json.loads(archive.read("manifest.json").decode("utf-8"))


def _write_archive(path: Path, entries: dict[str, bytes]) -> None:
    with zipfile.ZipFile(path, "w") as archive:
        for name, data in entries.items():
            archive.writestr(name, data)


def _raw_archive(path: Path, manifest: object, extra: dict[str, bytes]) -> None:
    entries = {"manifest.json": json.dumps(manifest).encode("utf-8"), **extra}
    _write_archive(path, entries)


@pytest.fixture
def fixed_now(monkeypatch):
    monkeypatch.setattr(backup_core, "_utc_now", lambda: FIXED)
    return FIXED


def test_create_backup_default_skips_results_and_locks(tmp_path: Path, fixed_now) -> None:
    project = _make_project(tmp_path / "work")
    result = backup_core.create_backup(project)

    backup_dir = tmp_path / "work" / "backups" / "patch"
    archive_path = backup_dir / f"{STAMP}.zip"
    assert result["backup_path"] == str(archive_path)
    assert result["backup_dir"] == str(backup_dir)
    assert result["project_path"] == str(project)
    assert result["label"] is None
    assert result["include_results"] is False
    assert result["files"] == 2
    assert result["bytes"] == len(b"CST-PROJECT-BYTES") + len(b"model-data")
    assert result["excluded"] == ["Model/session.lok", "Result"]
    assert result["created_utc"] == "2026-12-26T08:00:00Z"
    assert result["cst_sha256"] == hashlib.sha256(b"CST-PROJECT-BYTES").hexdigest()

    assert sorted(p.name for p in backup_dir.iterdir()) == [f"{STAMP}.zip"]
    with zipfile.ZipFile(archive_path) as archive:
        names = set(archive.namelist())
        assert names == {"manifest.json", "patch.cst", "patch/Model/model.bin"}
        assert archive.read("patch.cst") == b"CST-PROJECT-BYTES"
        assert archive.read("patch/Model/model.bin") == b"model-data"

    manifest = _manifest(archive_path)
    assert manifest["format"] == 1
    assert manifest["project_name"] == "patch"
    assert manifest["project_path"] == str(project)
    assert manifest["label"] is None
    assert manifest["include_results"] is False
    assert manifest["excluded"] == ["Model/session.lok", "Result"]
    assert manifest["files"] == 2
    assert manifest["bytes"] == result["bytes"]
    assert manifest["cst_sha256"] == result["cst_sha256"]
    assert manifest["cli_version"]


def test_create_backup_include_results_label_and_collision(
    tmp_path: Path, fixed_now
) -> None:
    project = _make_project(tmp_path / "work")

    result = backup_core.create_backup(project, label="pre-sweep", include_results=True)
    archive_path = Path(result["backup_path"])
    assert archive_path.name == f"{STAMP}-pre-sweep.zip"
    assert result["include_results"] is True
    assert result["excluded"] == ["Model/session.lok"]
    with zipfile.ZipFile(archive_path) as archive:
        assert "patch/Result/big.dat" in archive.namelist()
        assert not any(name.endswith(".lok") for name in archive.namelist())
    assert _manifest(archive_path)["include_results"] is True

    again = backup_core.create_backup(project, label="pre-sweep")
    assert Path(again["backup_path"]).name == f"{STAMP}-pre-sweep-2.zip"


def test_create_backup_custom_dir_and_guards(tmp_path: Path, fixed_now) -> None:
    project = _make_project(tmp_path / "work")

    custom = backup_core.create_backup(project, backup_dir=str(tmp_path / "elsewhere"))
    assert Path(custom["backup_path"]).parent == tmp_path / "elsewhere"
    assert Path(custom["backup_path"]).is_file()

    with pytest.raises(ValueError, match="outside the project companion directory"):
        backup_core.create_backup(project, backup_dir=str(tmp_path / "work" / "patch"))

    with pytest.raises(FileNotFoundError):
        backup_core.create_backup(tmp_path / "work" / "missing.cst")

    with pytest.raises(ValueError, match=r"must end with \.cst"):
        backup_core.create_backup(tmp_path / "work" / "patch.txt")

    with pytest.raises(ValueError, match="label"):
        backup_core.create_backup(project, label="bad label!")

    bare = tmp_path / "bare" / "only.cst"
    bare.parent.mkdir()
    bare.write_bytes(b"solo")
    result = backup_core.create_backup(bare)
    assert result["files"] == 1
    with zipfile.ZipFile(result["backup_path"]) as archive:
        assert set(archive.namelist()) == {"manifest.json", "only.cst"}


def test_plan_backup_does_not_write(tmp_path: Path, fixed_now) -> None:
    project = _make_project(tmp_path / "work")
    plan = backup_core.plan_backup(project, label="pre")

    assert plan["backup_path"] == str(
        tmp_path / "work" / "backups" / "patch" / f"{STAMP}-pre.zip"
    )
    assert plan["files"] == 2
    assert plan["bytes"] == len(b"CST-PROJECT-BYTES") + len(b"model-data")
    assert plan["excluded"] == ["Model/session.lok", "Result"]
    assert plan["locked"] is True
    assert plan["lock_files"] == [
        (tmp_path / "work" / "patch" / "Model" / "session.lok").as_posix()
    ]
    assert not (tmp_path / "work" / "backups").exists()

    with pytest.raises(FileNotFoundError):
        backup_core.plan_backup(tmp_path / "work" / "missing.cst")


def test_restore_to_new_path(tmp_path: Path, fixed_now) -> None:
    project = _make_project(tmp_path / "work1")
    created = backup_core.create_backup(project, label="snap")
    archive_path = created["backup_path"]

    target = tmp_path / "work2" / "restored.cst"
    result = backup_core.restore_backup(archive_path, target)

    assert result["project_path"] == str(target)
    assert result["backup_path"] == str(archive_path)
    assert result["source_project_path"] == str(project)
    assert result["label"] == "snap"
    assert result["results_included"] is False
    assert result["overwritten"] is False
    assert result["files"] == 2
    assert target.read_bytes() == b"CST-PROJECT-BYTES"
    assert (
        tmp_path / "work2" / "restored" / "Model" / "model.bin"
    ).read_bytes() == b"model-data"
    assert not (tmp_path / "work2" / "restored" / "Result").exists()
    assert not list((tmp_path / "work2" / "restored").rglob("*.lok"))
    assert not list((tmp_path / "work2").glob(".cst-restore-*"))


def test_restore_requires_force_to_overwrite(tmp_path: Path, fixed_now) -> None:
    project = _make_project(tmp_path / "work1")
    archive_path = backup_core.create_backup(project)["backup_path"]

    target = tmp_path / "work2" / "restored.cst"
    backup_core.restore_backup(archive_path, target)
    target.write_bytes(b"edited")
    extra = tmp_path / "work2" / "restored" / "extra.txt"
    extra.write_text("extra", encoding="utf-8")

    with pytest.raises(ValueError, match="--force"):
        backup_core.restore_backup(archive_path, target)
    assert target.read_bytes() == b"edited"
    assert extra.exists()

    result = backup_core.restore_backup(archive_path, target, force=True)
    assert result["overwritten"] is True
    assert target.read_bytes() == b"CST-PROJECT-BYTES"
    assert not extra.exists()

    orphan = tmp_path / "work3" / "orphan.cst"
    (tmp_path / "work3" / "orphan").mkdir(parents=True)
    with pytest.raises(ValueError, match="--force"):
        backup_core.restore_backup(archive_path, orphan)


def test_restore_rejects_locked_target(tmp_path: Path, fixed_now) -> None:
    project = _make_project(tmp_path / "work1")
    archive_path = backup_core.create_backup(project)["backup_path"]

    target = tmp_path / "work2" / "restored.cst"
    companion = tmp_path / "work2" / "restored"
    companion.mkdir(parents=True)
    (companion / "session.lok").write_text("lock", encoding="utf-8")
    with pytest.raises(RuntimeError, match="lock files"):
        backup_core.restore_backup(archive_path, target, force=True)
    assert not target.exists()


def test_restore_rejects_bad_archives(tmp_path: Path, fixed_now) -> None:
    project = _make_project(tmp_path / "work1")
    good = backup_core.create_backup(project)["backup_path"]
    target = tmp_path / "work" / "restored.cst"
    manifest = _manifest(Path(good))

    # Missing manifest.
    no_manifest = tmp_path / "no-manifest.zip"
    _write_archive(no_manifest, {"patch.cst": b"x"})
    with pytest.raises(ValueError, match="missing manifest.json"):
        backup_core.restore_backup(no_manifest, target)

    # Not a zip at all.
    not_zip = tmp_path / "not-zip.zip"
    not_zip.write_text("plain text", encoding="utf-8")
    with pytest.raises(ValueError, match="not a valid zip file"):
        backup_core.restore_backup(not_zip, target)

    # Zip-slip path.
    slip = tmp_path / "slip.zip"
    _raw_archive(
        slip,
        manifest,
        {"../evil.txt": b"pwned", "patch.cst": b"x", "patch/a.txt": b"y"},
    )
    with pytest.raises(ValueError, match="unsafe path"):
        backup_core.restore_backup(slip, target)
    assert not (tmp_path / "evil.txt").exists()
    assert not target.exists()

    # Unexpected entry outside the project prefix.
    stray = tmp_path / "stray.zip"
    _raw_archive(
        stray, manifest, {"patch.cst": b"x", "patch/a.txt": b"y", "other/z.txt": b"z"}
    )
    with pytest.raises(ValueError, match="unexpected entry"):
        backup_core.restore_backup(stray, target)

    # Missing project file.
    missing = tmp_path / "missing-project.zip"
    _raw_archive(missing, manifest, {"patch/a.txt": b"y"})
    with pytest.raises(ValueError, match="missing patch.cst"):
        backup_core.restore_backup(missing, target)

    # Unsupported manifest format.
    bad_format = tmp_path / "bad-format.zip"
    _raw_archive(bad_format, {**manifest, "format": 99}, {"patch.cst": b"x"})
    with pytest.raises(ValueError, match="unsupported backup manifest"):
        backup_core.restore_backup(bad_format, target)

    # Missing archive and bad suffix.
    with pytest.raises(FileNotFoundError):
        backup_core.restore_backup(tmp_path / "nope.zip", target)
    with pytest.raises(ValueError, match=r"must end with \.cst"):
        backup_core.restore_backup(good, tmp_path / "restored.txt")

    assert not target.exists()


def test_plan_restore(tmp_path: Path, fixed_now) -> None:
    project = _make_project(tmp_path / "work1")
    created = backup_core.create_backup(project)
    archive_path = created["backup_path"]
    target = tmp_path / "work2" / "restored.cst"

    plan = backup_core.plan_restore(archive_path, target)
    assert plan["project_path"] == str(target)
    assert plan["source_project_path"] == str(project)
    assert plan["results_included"] is False
    assert plan["files"] == 2
    assert plan["target_exists"] is False
    assert plan["overwrites_target"] is False
    assert not target.exists()

    backup_core.restore_backup(archive_path, target)
    with pytest.raises(ValueError, match="--force"):
        backup_core.plan_restore(archive_path, target)
    forced = backup_core.plan_restore(archive_path, target, force=True)
    assert forced["target_exists"] is True
    assert forced["overwrites_target"] is True
