from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import tempfile
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ... import __version__
from .cst import abs_project_path, companion_dir, find_lock_files

MANIFEST_NAME = "manifest.json"
MANIFEST_FORMAT = 1
BACKUP_DIR_NAME = "backups"
_RESULT_DIR_NAMES = frozenset({"result"})
_LABEL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,39}$")


def validate_label(label: str | None) -> str | None:
    if label is None:
        return None
    cleaned = str(label).strip()
    if not _LABEL_RE.match(cleaned):
        raise ValueError("label must be 1-40 characters: letters, digits, '.', '_' or '-'")
    return cleaned


def default_backup_dir(project_path: str | Path) -> Path:
    path = Path(abs_project_path(project_path))
    return path.parent / BACKUP_DIR_NAME / path.stem


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _stamp(now: datetime) -> str:
    return now.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _resolve_target(project_path: str | Path, backup_dir: str | None) -> tuple[Path, Path]:
    source = Path(abs_project_path(project_path))
    if source.suffix.lower() != ".cst":
        raise ValueError(f"project path must end with .cst: {source}")
    if not source.is_file():
        raise FileNotFoundError(f"project file does not exist: {source}")
    root = (
        Path(abs_project_path(backup_dir)) if backup_dir else default_backup_dir(source)
    )
    companion = companion_dir(source).resolve()
    resolved_root = root.resolve()
    if resolved_root == companion or companion in resolved_root.parents:
        raise ValueError(
            "backup directory must be outside the project companion directory: "
            f"{root}"
        )
    return source, root


def _collect_entries(
    source: Path, *, include_results: bool
) -> tuple[list[tuple[Path, str]], list[str]]:
    stem = source.stem
    entries: list[tuple[Path, str]] = [(source, source.name)]
    excluded: list[str] = []
    companion = companion_dir(source)
    if companion.is_dir():
        for dirpath, dirnames, filenames in os.walk(companion):
            dirnames.sort()
            current = Path(dirpath)
            relative = current.relative_to(companion)
            if current == companion and not include_results:
                kept: list[str] = []
                for name in dirnames:
                    if name.lower() in _RESULT_DIR_NAMES:
                        excluded.append((Path(name)).as_posix())
                    else:
                        kept.append(name)
                dirnames[:] = kept
            for filename in sorted(filenames):
                file_path = current / filename
                relative_name = (relative / filename).as_posix()
                if file_path.suffix.lower() == ".lok":
                    excluded.append(relative_name)
                    continue
                entries.append((file_path, f"{stem}/{relative_name}"))
    return entries, sorted(excluded)


def _unique_target(root: Path, stem: str, label: str | None, stamp: str) -> Path:
    base = f"{stamp}-{label}" if label else stamp
    candidate = root / f"{base}.zip"
    counter = 2
    while candidate.exists():
        candidate = root / f"{base}-{counter}.zip"
        counter += 1
    return candidate


def plan_backup(
    project_path: str | Path,
    *,
    backup_dir: str | None = None,
    label: str | None = None,
    include_results: bool = False,
) -> dict[str, Any]:
    label = validate_label(label)
    source, root = _resolve_target(project_path, backup_dir)
    entries, excluded = _collect_entries(source, include_results=bool(include_results))
    target = _unique_target(root, source.stem, label, _stamp(_utc_now()))
    locks = find_lock_files(source)
    return {
        "project_path": str(source),
        "backup_path": str(target),
        "backup_dir": str(root),
        "label": label,
        "include_results": bool(include_results),
        "files": len(entries),
        "bytes": sum(path.stat().st_size for path, _ in entries),
        "excluded": excluded,
        "locked": bool(locks),
        "lock_files": [lock.as_posix() for lock in locks],
    }


def create_backup(
    project_path: str | Path,
    *,
    backup_dir: str | None = None,
    label: str | None = None,
    include_results: bool = False,
) -> dict[str, Any]:
    label = validate_label(label)
    source, root = _resolve_target(project_path, backup_dir)
    entries, excluded = _collect_entries(source, include_results=bool(include_results))
    total_bytes = sum(path.stat().st_size for path, _ in entries)
    now = _utc_now()
    created = now.astimezone(timezone.utc).isoformat(timespec="seconds").replace(
        "+00:00", "Z"
    )
    manifest = {
        "format": MANIFEST_FORMAT,
        "created_utc": created,
        "project_name": source.stem,
        "project_path": str(source),
        "label": label,
        "include_results": bool(include_results),
        "excluded": excluded,
        "files": len(entries),
        "bytes": total_bytes,
        "cst_sha256": _sha256(source),
        "cli_version": __version__,
    }
    root.mkdir(parents=True, exist_ok=True)
    target = _unique_target(root, source.stem, label, _stamp(now))
    staging = root / f".{target.name}.{uuid.uuid4().hex}.tmp"
    try:
        with zipfile.ZipFile(staging, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for path, arcname in entries:
                archive.write(path, arcname)
            archive.writestr(
                MANIFEST_NAME, json.dumps(manifest, indent=2, sort_keys=True) + "\n"
            )
        os.replace(staging, target)
    except BaseException:
        staging.unlink(missing_ok=True)
        raise
    return {
        "project_path": str(source),
        "backup_path": str(target),
        "backup_dir": str(root),
        "label": label,
        "include_results": bool(include_results),
        "files": len(entries),
        "bytes": total_bytes,
        "excluded": excluded,
        "created_utc": created,
        "cst_sha256": manifest["cst_sha256"],
    }


def _read_manifest(archive: zipfile.ZipFile) -> dict[str, Any]:
    try:
        raw = archive.read(MANIFEST_NAME)
    except KeyError:
        raise ValueError(f"not a cst-cli backup: missing {MANIFEST_NAME}") from None
    try:
        manifest = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"invalid backup manifest: {exc}") from exc
    if not isinstance(manifest, dict) or manifest.get("format") != MANIFEST_FORMAT:
        raise ValueError("unsupported backup manifest format")
    name = manifest.get("project_name")
    if (
        not isinstance(name, str)
        or not name
        or name in (".", "..")
        or Path(name).name != name
    ):
        raise ValueError("invalid backup manifest: bad project_name")
    return manifest


def _validate_members(
    archive: zipfile.ZipFile, project_name: str
) -> list[zipfile.ZipInfo]:
    project_file = f"{project_name}.cst"
    prefix = f"{project_name}/"
    found_project = False
    files: list[zipfile.ZipInfo] = []
    for info in archive.infolist():
        name = info.filename
        stripped = name.rstrip("/")
        parts = stripped.split("/")
        if (
            not stripped
            or name.startswith("/")
            or "\\" in name
            or ":" in name
            or any(part in ("", ".", "..") for part in parts)
        ):
            raise ValueError(f"backup archive contains an unsafe path: {name!r}")
        allowed = name == MANIFEST_NAME or stripped == project_file or name.startswith(prefix)
        if not allowed:
            raise ValueError(f"backup archive contains an unexpected entry: {name!r}")
        if info.is_dir():
            continue
        if name == project_file:
            found_project = True
        if name != MANIFEST_NAME:
            files.append(info)
    if not found_project:
        raise ValueError(f"backup archive is missing {project_file}")
    return files


def _check_target(target: Path, *, force: bool) -> bool:
    locks = find_lock_files(target)
    if locks:
        names = ", ".join(lock.as_posix() for lock in locks)
        raise RuntimeError(
            f"target project is open (lock files: {names}); "
            "close it before restoring a backup"
        )
    target_dir = companion_dir(target)
    existing = target.exists() or target_dir.exists()
    if existing and not force:
        raise ValueError(
            f"target project already exists: {target}; pass --force to overwrite it"
        )
    return existing


def plan_restore(
    backup_path: str | Path, project_path: str | Path, *, force: bool = False
) -> dict[str, Any]:
    archive_path = Path(abs_project_path(backup_path))
    if not archive_path.is_file():
        raise FileNotFoundError(f"backup archive not found: {archive_path}")
    target = Path(abs_project_path(project_path))
    if target.suffix.lower() != ".cst":
        raise ValueError(f"project path must end with .cst: {target}")
    try:
        archive_context = zipfile.ZipFile(archive_path)
    except zipfile.BadZipFile as exc:
        raise ValueError(f"backup archive is not a valid zip file: {exc}") from exc
    with archive_context as archive:
        manifest = _read_manifest(archive)
        files = _validate_members(archive, manifest["project_name"])
    existing = _check_target(target, force=force)
    return {
        "project_path": str(target),
        "backup_path": str(archive_path),
        "source_project_path": manifest.get("project_path"),
        "created_utc": manifest.get("created_utc"),
        "label": manifest.get("label"),
        "results_included": bool(manifest.get("include_results")),
        "files": len(files),
        "bytes": sum(info.file_size for info in files),
        "target_exists": existing,
        "overwrites_target": existing and bool(force),
    }


def restore_backup(
    backup_path: str | Path, project_path: str | Path, *, force: bool = False
) -> dict[str, Any]:
    archive_path = Path(abs_project_path(backup_path))
    if not archive_path.is_file():
        raise FileNotFoundError(f"backup archive not found: {archive_path}")
    target = Path(abs_project_path(project_path))
    if target.suffix.lower() != ".cst":
        raise ValueError(f"project path must end with .cst: {target}")
    try:
        archive_context = zipfile.ZipFile(archive_path)
    except zipfile.BadZipFile as exc:
        raise ValueError(f"backup archive is not a valid zip file: {exc}") from exc
    with archive_context as archive:
        manifest = _read_manifest(archive)
        files = _validate_members(archive, manifest["project_name"])
        project_name = manifest["project_name"]
        existing = _check_target(target, force=force)
        target_dir = companion_dir(target)
        target.parent.mkdir(parents=True, exist_ok=True)
        staging = Path(tempfile.mkdtemp(prefix=".cst-restore-", dir=target.parent))
        try:
            archive.extractall(staging)
            staged_file = staging / f"{project_name}.cst"
            staged_dir = staging / project_name
            if not staged_file.is_file():
                raise ValueError(f"backup archive is missing {project_name}.cst")
            if existing:
                if target.exists():
                    target.unlink()
                if target_dir.exists():
                    if target_dir.is_dir():
                        shutil.rmtree(target_dir)
                    else:
                        target_dir.unlink()
            os.replace(staged_file, target)
            if staged_dir.is_dir():
                shutil.move(str(staged_dir), str(target_dir))
        finally:
            shutil.rmtree(staging, ignore_errors=True)
    return {
        "project_path": str(target),
        "backup_path": str(archive_path),
        "source_project_path": manifest.get("project_path"),
        "created_utc": manifest.get("created_utc"),
        "label": manifest.get("label"),
        "results_included": bool(manifest.get("include_results")),
        "files": len(files),
        "bytes": sum(info.file_size for info in files),
        "overwritten": existing,
    }


__all__ = [
    "BACKUP_DIR_NAME",
    "MANIFEST_FORMAT",
    "MANIFEST_NAME",
    "create_backup",
    "default_backup_dir",
    "plan_backup",
    "plan_restore",
    "restore_backup",
    "validate_label",
]
