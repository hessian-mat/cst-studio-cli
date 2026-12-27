from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Sequence

from .. import __version__

SKILL_NAME = "cst-cli"

MANIFEST_NAME = ".skill-install.json"

BLOCK_BEGIN = f"<!-- BEGIN {SKILL_NAME} skill (managed by `cst-cli skills`) -->"
BLOCK_END = f"<!-- END {SKILL_NAME} skill -->"

PROJECT_SHARED = (".agents", "skills")

SCOPES: tuple[str, ...] = ("auto", "user", "project")



def packaged_skill_dir() -> Path:
    return Path(__file__).resolve().parent.parent / "skills" / SKILL_NAME


def packaged_hashes() -> dict[str, str]:
    return _file_hashes(packaged_skill_dir())


def skill_description() -> str:
    text = (packaged_skill_dir() / "SKILL.md").read_text(encoding="utf-8")
    match = re.search(r"^description:\s*(.+?)\s*$", text, re.MULTILINE)
    return match.group(1) if match else "Drive CST Studio Suite from the shell."



@dataclass(frozen=True)
class Target:
    name: str
    label: str
    kind: str = "skill-dir"  # skill-dir | rules-file | instructions-file
    user: tuple[str, ...] = ()
    project: tuple[str, ...] = ()
    markers: tuple[str, ...] = ()
    project_markers: tuple[str, ...] = ()
    frontmatter: str = ""


def _targets() -> tuple[Target, ...]:
    description = skill_description()
    windsurf_frontmatter = (
        f"---\ntrigger: model_decision\ndescription: {description}\n---\n"
    )
    return (
        Target(
            "claude", "Claude Code",
            user=("~/.claude/skills",), project=(".claude/skills",),
            markers=("~/.claude",), project_markers=(".claude",),
        ),
        Target(
            "codex", "Codex",
            user=("~/.agents/skills", "~/.codex/skills"),
            project=(".agents/skills", ".codex/skills"),
            markers=("~/.codex",), project_markers=(".codex",),
        ),
        Target(
            "cursor", "Cursor",
            user=("~/.agents/skills", "~/.cursor/skills"),
            project=(".agents/skills", ".cursor/skills"),
            markers=("~/.cursor",), project_markers=(".cursor",),
        ),
        Target(
            "pi", "Pi",
            user=("~/.agents/skills", "~/.pi/agent/skills"),
            project=(".agents/skills", ".pi/skills"),
            markers=("~/.pi",), project_markers=(".pi",),
        ),
        Target(
            "omp", "Oh My Pi",
            user=("~/.agents/skills", "~/.omp/agent/skills"),
            project=(".agents/skills", ".omp/skills"),
            markers=("~/.omp",), project_markers=(".omp",),
        ),
        Target(
            "dsh", "DeepSeek Harness",
            user=("~/.agents/skills", "~/.dsh/skills"),
            project=(".agents/skills",),
            markers=("~/.dsh",),
        ),
        Target(
            "zcode", "ZCode",
            user=("~/.agents/skills", "~/.zcode/skills"),
            project=(".agents/skills", ".zcode/skills"),
            markers=("~/.zcode",), project_markers=(".zcode",),
        ),
        Target(
            "kimi", "Kimi Code",
            user=("~/.kimi/skills", "~/.config/agents/skills"),
            project=(".kimi/skills", ".agents/skills"),
            markers=("~/.kimi", "~/.kimi-code"), project_markers=(".kimi",),
        ),
        Target(
            "amp", "Amp",
            user=("~/.config/agents/skills",),
            project=(".agents/skills",),
            markers=("~/.config/agents", "~/.amp"), project_markers=(".amp",),
        ),
        Target(
            "opencode", "OpenCode",
            user=("%APPDATA%/opencode/skills", "~/.config/opencode/skills"),
            project=(".opencode/skills",),
            markers=("%APPDATA%/opencode", "~/.config/opencode"),
            project_markers=(".opencode",),
        ),
        Target(
            "openclaw", "OpenClaw",
            user=("~/.openclaw/skills",), project=("skills",),
            markers=("~/.openclaw",), project_markers=(".openclaw",),
        ),
        Target(
            "hermes", "Hermes",
            user=(
                "$HERMES_HOME/skills",
                "%LOCALAPPDATA%/hermes/skills",
                "~/.hermes/skills",
            ),
            markers=("$HERMES_HOME", "%LOCALAPPDATA%/hermes", "~/.hermes"),
        ),
        Target(
            "prime", "Prime Agent",
            user=("~/.prime/agent/skills",), markers=("~/.prime",),
        ),
        Target(
            "antigravity", "Antigravity IDE",
            user=("~/.gemini/config/skills", "~/.gemini/antigravity/skills"),
            project=(".agent/skills",),
            markers=("~/.gemini/config", "~/.gemini/antigravity"),
            project_markers=(".gemini", ".agent"),
        ),
        Target(
            "antigravity-cli", "Antigravity CLI",
            user=("~/.gemini/antigravity-cli/skills",),
            markers=("~/.gemini/antigravity-cli",),
        ),
        Target(
            "gemini", "Gemini CLI",
            user=("~/.gemini/skills",), project=(".gemini/skills",),
            markers=("~/.gemini",), project_markers=(".gemini",),
        ),
        Target(
            "qwen", "Qwen Code",
            user=("~/.qwen/skills",), project=(".qwen/skills",),
            markers=("~/.qwen",), project_markers=(".qwen",),
        ),
        Target(
            "copilot", "GitHub Copilot CLI",
            user=("~/.copilot/skills",), project=(".github/skills",),
            markers=("~/.copilot",), project_markers=(".github",),
        ),
        Target(
            "workbuddy", "WorkBuddy",
            user=(
                "$WORKBUDDY_CONFIG_DIR/skills",
                "$WORKBUDDY_AI_CONFIG_DIR/skills",
                "~/.workbuddy/skills",
                "~/.workbuddy-ai/skills",
            ),
            markers=(
                "$WORKBUDDY_CONFIG_DIR",
                "$WORKBUDDY_AI_CONFIG_DIR",
                "~/.workbuddy",
                "~/.workbuddy-ai",
            ),
        ),
        Target(
            "codebuddy", "CodeBuddy CLI",
            user=("$CODEBUDDY_CONFIG_DIR/skills", "~/.codebuddy/skills"),
            markers=("$CODEBUDDY_CONFIG_DIR", "~/.codebuddy"),
        ),
        Target(
            "droid", "Factory Droid",
            user=("~/.factory/skills",), project=(".factory/skills",),
            markers=("~/.factory",), project_markers=(".factory",),
        ),
        Target(
            "muse", "Muse Code",
            user=("~/.config/muse/skills",), project=(".muse/skills",),
            markers=("~/.config/muse",), project_markers=(".muse",),
        ),
        Target(
            "windsurf", "Windsurf", kind="rules-file",
            project=(".windsurf/rules",),
            markers=("~/.codeium/windsurf",),
            project_markers=(".windsurf",),
            frontmatter=windsurf_frontmatter,
        ),
        Target(
            "agents", "AGENTS.md (Codex, Amp, OpenCode, ...)",
            kind="instructions-file",
            project=("AGENTS.md",), project_markers=("AGENTS.md",),
        ),
        Target(
            "gemini-md", "GEMINI.md (Gemini CLI)",
            kind="instructions-file",
            project=("GEMINI.md",), project_markers=("GEMINI.md",),
        ),
    )


TARGETS: tuple[Target, ...] = _targets()
TARGETS_BY_NAME: dict[str, Target] = {target.name: target for target in TARGETS}

__all__ = [
    "BLOCK_BEGIN",
    "BLOCK_END",
    "MANIFEST_NAME",
    "SCOPES",
    "SKILL_NAME",
    "TARGETS",
    "TARGETS_BY_NAME",
    "Target",
    "install_skill",
    "packaged_skill_dir",
    "skill_paths",
    "status_skill",
    "uninstall_skill",
    "update_skill",
]


def _home() -> Path:
    return Path.home()


def _expand(raw: str, base: Path) -> Path | None:
    raw = raw.replace("\\", "/")
    if raw == "~":
        return _home()
    if raw.startswith("~/"):
        return _home().joinpath(*raw[2:].split("/"))
    if raw.startswith("$"):
        var, _, rest = raw[1:].partition("/")
        value = os.environ.get(var)
        if not value:
            return None
        path = Path(value)
        return path.joinpath(*rest.split("/")) if rest else path
    if raw.startswith("%"):
        var, sep, rest = raw[1:].partition("%")
        if not sep:
            return base.joinpath(*raw.split("/"))
        value = os.environ.get(var)
        if not value:
            return None
        rest = rest.lstrip("/")
        path = Path(value)
        return path.joinpath(*rest.split("/")) if rest else path
    return base.joinpath(*raw.split("/"))


def _expand_all(raws: Iterable[str], base: Path) -> list[Path]:
    paths: list[Path] = []
    for raw in raws:
        path = _expand(raw, base)
        if path is not None and path not in paths:
            paths.append(path)
    return paths


def _norm_key(path: Path) -> str:
    return os.path.normcase(str(path))


def _scope_base(scope: str, root: Path) -> Path:
    return _home() if scope == "user" else root


def _is_detected(target: Target, scope: str, root: Path) -> bool:
    if scope == "user":
        paths = _expand_all(target.user, _home()) + _expand_all(target.markers, _home())
    else:
        paths = _expand_all(target.project, root) + _expand_all(
            target.project_markers, root
        )
    return any(path.exists() for path in paths)


def _placement(target: Target, scope: str, root: Path) -> tuple[Path, Path] | None:
    if scope == "user":
        if target.kind != "skill-dir" or not target.user:
            return None
        candidates = _expand_all(target.user, _home())
        if not candidates:
            return None
        base = next((p for p in candidates if p.exists()), candidates[0])
        destination = base / SKILL_NAME
        return destination, destination

    if not target.project:
        return None
    candidates = _expand_all(target.project, root)
    if not candidates:
        return None
    chosen = next((p for p in candidates if p.exists()), candidates[0])
    shared = root.joinpath(*PROJECT_SHARED, SKILL_NAME)
    if target.kind == "skill-dir":
        destination = chosen / SKILL_NAME
        return destination, destination
    if target.kind == "rules-file":
        return chosen / f"{SKILL_NAME}.md", shared
    return chosen, shared


def _resolve_names(targets: Sequence[str] | None) -> list[str] | None:
    if not targets:
        return None
    names: list[str] = []
    for raw in targets:
        for part in str(raw).split(","):
            part = part.strip()
            if not part:
                continue
            if part == "all":
                return None
            if part not in TARGETS_BY_NAME:
                raise ValueError(
                    f"unknown target {part!r}; known targets: "
                    + ", ".join(t.name for t in TARGETS)
                )
            if part not in names:
                names.append(part)
    return names or None


def _validate_scope(scope: str) -> None:
    if scope not in SCOPES:
        raise ValueError(f"unknown scope {scope!r}; expected one of: {', '.join(SCOPES)}")


def _file_hashes(directory: Path) -> dict[str, str]:
    hashes: dict[str, str] = {}
    if not directory.is_dir():
        return hashes
    for path in sorted(directory.rglob("*")):
        if path.is_file() and path.name != MANIFEST_NAME:
            rel = path.relative_to(directory).as_posix()
            hashes[rel] = hashlib.sha256(path.read_bytes()).hexdigest()
    return hashes


def _copy_packaged(dest: Path) -> None:
    source = packaged_skill_dir()
    if dest.exists():
        shutil.rmtree(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(source, dest)
    manifest = {
        "skill": SKILL_NAME,
        "source": "cst-cli",
        "package_version": __version__,
        "files": packaged_hashes(),
    }
    (dest / MANIFEST_NAME).write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )


def _display_path(path: Path, root: Path) -> str:
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return path.as_posix()


def _skill_body(*, reference_dir: Path, root: Path) -> str:
    source = (packaged_skill_dir() / "SKILL.md").read_text(encoding="utf-8")
    parts = source.split("---", 2)
    body = parts[2].lstrip("\n") if len(parts) > 2 else source
    return body.replace(
        "`reference/` in this skill directory",
        f"`{_display_path(reference_dir, root)}`",
    )


def _pointer_block(skill_md: Path, root: Path) -> str:
    rel = _display_path(skill_md, root)
    return "\n".join([
        BLOCK_BEGIN,
        "",
        "## CST Studio Suite access",
        "",
        skill_description(),
        "",
        f"Read `{rel}` before using it. Prefer `cst-cli` over raw VBA: every "
        "command accepts `-f json` and `--dry-run`, so arguments are validated "
        "without touching CST.",
        "",
        "Quick check that it is set up: `cst-cli doctor -f json`.",
        "",
        BLOCK_END,
    ])


def _rules_content(target: Target, shared: Path, root: Path) -> str:
    body = _skill_body(reference_dir=shared / "reference", root=root)
    return target.frontmatter + "\n" + body


def _skill_dir_state(dest: Path) -> str:
    if not dest.is_dir():
        return "absent"
    manifest_path = dest / MANIFEST_NAME
    if not manifest_path.is_file():
        return "foreign"
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return "foreign"
    recorded = manifest.get("files") if isinstance(manifest, dict) else None
    if not isinstance(recorded, dict):
        return "foreign"
    actual = _file_hashes(dest)
    if actual == packaged_hashes():
        return "current"
    if actual == recorded:
        return "outdated"
    return "modified"


def _split_block(existing: str) -> tuple[str, str, str] | None:
    start = existing.find(BLOCK_BEGIN)
    end_marker = existing.find(BLOCK_END)
    if start == -1 or end_marker == -1 or end_marker < start:
        return None
    end = end_marker + len(BLOCK_END)
    return existing[:start], existing[start:end], existing[end:]


def _instructions_state(path: Path, shared: Path, root: Path) -> str:
    if not path.is_file():
        return "absent"
    existing = path.read_text(encoding="utf-8")
    has_begin, has_end = BLOCK_BEGIN in existing, BLOCK_END in existing
    if not has_begin and not has_end:
        return "absent"
    parts = _split_block(existing)
    if parts is None:
        return "modified"
    block = _pointer_block(shared / "SKILL.md", root)
    return "current" if parts[1] == block else "outdated"


def _rules_state(path: Path, target: Target, shared: Path, root: Path) -> str:
    if not path.is_file():
        return "absent"
    try:
        existing = path.read_text(encoding="utf-8")
    except OSError:
        return "modified"
    return "current" if existing == _rules_content(target, shared, root) else "modified"


def _placement_state(
    target: Target, destination: Path, shared: Path, root: Path
) -> str:
    if target.kind == "skill-dir":
        return _skill_dir_state(destination)
    if target.kind == "rules-file":
        return _rules_state(destination, target, shared, root)
    return _instructions_state(destination, shared, root)


def _iter_selected(
    explicit: list[str] | None, scope: str, root: Path
) -> Iterable[tuple[Target, str, tuple[Path, Path] | None]]:
    names = explicit if explicit is not None else [t.name for t in TARGETS]
    scopes = ("user", "project") if scope == "auto" else (scope,)
    for name in names:
        target = TARGETS_BY_NAME[name]
        yielded = False
        for current in scopes:
            if explicit is None and not _is_detected(target, current, root):
                continue
            placement = _placement(target, current, root)
            if placement is None:
                if explicit is not None:
                    yield target, current, None
                continue
            yielded = True
            yield target, current, placement
        if explicit is not None and scope == "auto" and not yielded:
            fallback = "user" if target.kind == "skill-dir" and target.user else "project"
            yield target, fallback, _placement(target, fallback, root)


def _result(
    target: Target,
    scope: str,
    status: str,
    path: Path | None,
    detail: str,
    *,
    shared: Path | None = None,
) -> dict[str, Any]:
    row: dict[str, Any] = {
        "target": target.name,
        "scope": scope,
        "status": status,
        "path": str(path) if path is not None else None,
        "detail": detail,
    }
    if shared is not None and path is not None and shared != path:
        row["skill_dir"] = str(shared)
    return row


def _package_problem() -> dict[str, Any] | None:
    if not (packaged_skill_dir() / "SKILL.md").is_file():
        return {
            "target": "-",
            "scope": "-",
            "status": "error",
            "path": str(packaged_skill_dir()),
            "detail": (
                "The packaged skill is missing from this installation (looked in "
                f"{packaged_skill_dir()}). Reinstall cst-studio-cli."
            ),
        }
    return None


def _install_skill_dir(dest: Path, force: bool) -> tuple[str, str]:
    state = _skill_dir_state(dest)
    if state == "current":
        return "current", f"already up to date: {dest}"
    if state == "absent":
        _copy_packaged(dest)
        return "installed", f"skill directory at {dest}"
    if state == "outdated":
        _copy_packaged(dest)
        return "updated", f"refreshed outdated copy at {dest}"
    if not force:
        if state == "foreign":
            return (
                "skipped",
                f"{dest} exists and is not managed by cst-cli skills. "
                "Re-run with --force to replace it.",
            )
        return (
            "skipped",
            f"{dest} has local modifications. Re-run with --force to overwrite them.",
        )
    _copy_packaged(dest)
    return "updated", f"replaced {state} copy at {dest}"


def _install_rules_file(
    target: Target, path: Path, shared: Path, root: Path, force: bool
) -> tuple[str, str]:
    skill_status, skill_detail = _install_skill_dir(shared, force)
    if skill_status == "skipped":
        return "skipped", skill_detail
    content = _rules_content(target, shared, root)
    if path.is_file():
        existing = path.read_text(encoding="utf-8")
        if existing == content:
            return "current", f"already up to date: {path}"
        if not force:
            return (
                "skipped",
                f"{path} exists and differs from the packaged skill. "
                "Re-run with --force to overwrite it.",
            )
        path.write_text(content, encoding="utf-8")
        return "updated", f"rule file at {path}"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return "installed", f"rule file at {path} (skill in {shared})"


def _install_instructions_file(
    path: Path, shared: Path, root: Path, force: bool
) -> tuple[str, str]:
    skill_status, skill_detail = _install_skill_dir(shared, force)
    if skill_status == "skipped":
        return "skipped", skill_detail
    block = _pointer_block(shared / "SKILL.md", root)
    if not path.is_file():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(block + "\n", encoding="utf-8")
        return "installed", f"pointer block in {path} (skill in {shared})"

    existing = path.read_text(encoding="utf-8")
    parts = _split_block(existing)
    if parts is not None:
        before, current_block, after = parts
        if current_block == block:
            return "current", f"already up to date: {path}"
        path.write_text(before + block + after, encoding="utf-8")
        return "updated", f"refreshed pointer block in {path}"

    if (BLOCK_BEGIN in existing or BLOCK_END in existing) and not force:
        return (
            "skipped",
            f"{path} has an incomplete {SKILL_NAME} marker block. Fix it by hand "
            "or re-run with --force to rewrite the block.",
        )
    if BLOCK_BEGIN in existing or BLOCK_END in existing:
        existing = existing.replace(BLOCK_BEGIN, "").replace(BLOCK_END, "")

    separator = "" if existing.endswith("\n\n") else (
        "\n" if existing.endswith("\n") else "\n\n"
    )
    path.write_text(existing + separator + block + "\n", encoding="utf-8")
    return "installed", f"pointer block in {path} (skill in {shared})"


def _finish_install(
    targets: Sequence[str] | None, scope: str, root: Path, force: bool
) -> list[dict[str, Any]]:
    _validate_scope(scope)
    problem = _package_problem()
    if problem is not None:
        return [problem]
    explicit = _resolve_names(targets)
    results: list[dict[str, Any]] = []
    performed: dict[str, tuple[str, str]] = {}
    for target, current_scope, placement in _iter_selected(explicit, scope, root):
        if placement is None:
            results.append(
                _result(
                    target, current_scope, "skipped", None,
                    f"no {current_scope}-scope location for this harness",
                )
            )
            continue
        destination, shared = placement
        if target.kind == "skill-dir":
            key = _norm_key(destination)
            if key in performed:
                status, detail = performed[key]
                results.append(
                    _result(
                        target, current_scope, status, destination,
                        f"shared location: {detail}",
                    )
                )
                continue
            status, detail = _install_skill_dir(destination, force)
            if status in ("installed", "updated"):
                performed[key] = (status, detail)
            results.append(_result(target, current_scope, status, destination, detail))
        elif target.kind == "rules-file":
            status, detail = _install_rules_file(
                target, destination, shared, root, force
            )
            results.append(
                _result(target, current_scope, status, destination, detail, shared=shared)
            )
        else:
            status, detail = _install_instructions_file(destination, shared, root, force)
            results.append(
                _result(target, current_scope, status, destination, detail, shared=shared)
            )
    return results


def install_skill(
    targets: Sequence[str] | None = None,
    *,
    scope: str = "user",
    root: Path | None = None,
    force: bool = False,
) -> list[dict[str, Any]]:
    return _finish_install(
        targets, scope, Path(root) if root else Path.cwd(), force
    )


def update_skill(
    targets: Sequence[str] | None = None,
    *,
    scope: str = "user",
    root: Path | None = None,
) -> list[dict[str, Any]]:
    return _finish_install(
        targets, scope, Path(root) if root else Path.cwd(), force=True
    )


def _uninstall_skill_dir(dest: Path, force: bool) -> tuple[str, str]:
    state = _skill_dir_state(dest)
    if state == "absent":
        return "absent", f"nothing installed at {dest}"
    if state in ("modified", "foreign") and not force:
        reason = (
            "has local modifications"
            if state == "modified"
            else "is not managed by cst-cli skills"
        )
        return "skipped", f"{dest} {reason}; re-run with --force to remove it"
    shutil.rmtree(dest)
    return "removed", f"removed {dest}"


def uninstall_skill(
    targets: Sequence[str] | None = None,
    *,
    scope: str = "user",
    root: Path | None = None,
    force: bool = False,
) -> list[dict[str, Any]]:
    _validate_scope(scope)
    root_path = Path(root) if root else Path.cwd()
    explicit = _resolve_names(targets)
    results: list[dict[str, Any]] = []
    performed: dict[str, tuple[str, str]] = {}
    for target, current_scope, placement in _iter_selected(explicit, scope, root_path):
        if placement is None:
            results.append(
                _result(
                    target, current_scope, "skipped", None,
                    f"no {current_scope}-scope location for this harness",
                )
            )
            continue
        destination, shared = placement
        if target.kind == "skill-dir":
            key = _norm_key(destination)
            if key in performed:
                status, detail = performed[key]
                results.append(
                    _result(
                        target, current_scope, status, destination,
                        f"shared location: {detail}",
                    )
                )
                continue
            status, detail = _uninstall_skill_dir(destination, force)
            performed[key] = (status, detail)
            results.append(_result(target, current_scope, status, destination, detail))
        elif target.kind == "rules-file":
            state = _rules_state(destination, target, shared, root_path)
            if state == "absent":
                status, detail = "absent", f"nothing installed at {destination}"
            elif state == "modified" and not force:
                status, detail = (
                    "skipped",
                    f"{destination} has local modifications; re-run with --force "
                    "to remove it",
                )
            else:
                destination.unlink()
                status, detail = "removed", f"removed {destination}"
            results.append(
                _result(target, current_scope, status, destination, detail, shared=shared)
            )
        else:
            status, detail = _uninstall_instructions_file(destination)
            results.append(
                _result(target, current_scope, status, destination, detail, shared=shared)
            )
    return results


def _uninstall_instructions_file(path: Path) -> tuple[str, str]:
    if not path.is_file():
        return "absent", f"nothing installed at {path}"
    existing = path.read_text(encoding="utf-8")
    has_begin, has_end = BLOCK_BEGIN in existing, BLOCK_END in existing
    if not has_begin and not has_end:
        return "absent", f"no {SKILL_NAME} block in {path}"
    parts = _split_block(existing)
    if parts is None:
        return (
            "skipped",
            f"{path} has an incomplete {SKILL_NAME} marker block; remove it by hand",
        )
    before, _, after = parts
    remaining = (before.rstrip("\n") + "\n" + after.lstrip("\n")).strip()
    if not remaining:
        path.unlink()
        return "removed", f"removed the {SKILL_NAME} block and empty {path}"
    path.write_text(remaining + "\n", encoding="utf-8")
    return "removed", f"removed the {SKILL_NAME} block from {path}"


def status_skill(
    targets: Sequence[str] | None = None,
    *,
    scope: str = "auto",
    root: Path | None = None,
) -> list[dict[str, Any]]:
    _validate_scope(scope)
    root_path = Path(root) if root else Path.cwd()
    explicit = _resolve_names(targets)
    names = explicit if explicit is not None else [t.name for t in TARGETS]
    scopes = ("user", "project") if scope == "auto" else (scope,)
    rows: list[dict[str, Any]] = []
    for name in names:
        target = TARGETS_BY_NAME[name]
        for current_scope in scopes:
            placement = _placement(target, current_scope, root_path)
            if placement is None:
                continue
            destination, shared = placement
            state = _placement_state(target, destination, shared, root_path)
            detected = _is_detected(target, current_scope, root_path)
            status = "not-detected" if (not detected and state == "absent") else state
            rows.append(
                _result(
                    target, current_scope, status, destination,
                    _state_detail(state), shared=shared,
                )
            )
    return rows


def _state_detail(state: str) -> str:
    return {
        "absent": "not installed",
        "current": "up to date",
        "outdated": "installed copy differs from this package",
        "modified": "installed copy has local modifications",
        "foreign": "path exists but was not installed by cst-cli skills",
    }.get(state, state)


def skill_paths(
    targets: Sequence[str] | None = None,
    *,
    scope: str = "auto",
    root: Path | None = None,
) -> dict[str, Any]:
    _validate_scope(scope)
    root_path = Path(root) if root else Path.cwd()
    explicit = _resolve_names(targets)
    names = explicit if explicit is not None else [t.name for t in TARGETS]
    scopes = ("user", "project") if scope == "auto" else (scope,)
    locations: list[dict[str, Any]] = []
    for name in names:
        target = TARGETS_BY_NAME[name]
        for current_scope in scopes:
            placement = _placement(target, current_scope, root_path)
            if placement is None:
                continue
            destination, shared = placement
            entry: dict[str, Any] = {
                "target": target.name,
                "scope": current_scope,
                "path": str(destination),
                "exists": destination.exists(),
            }
            if shared != destination:
                entry["skill_dir"] = str(shared)
            locations.append(entry)
    return {
        "skill": SKILL_NAME,
        "package_version": __version__,
        "source": str(packaged_skill_dir()),
        "locations": locations,
    }
