from __future__ import annotations

import hashlib
import importlib.util
import json
import shutil
from pathlib import Path
from typing import Any

import pytest
from cli_util import run_cli, run_json

from cst_studio_cli import __version__
from cst_studio_cli.cli import skill_install as si

REPO_ROOT = Path(__file__).resolve().parents[2]
GENERATOR_PATH = REPO_ROOT / "scripts" / "gen_reference.py"
SKILL_REFERENCE_DIR = REPO_ROOT / "src" / "cst_studio_cli" / "skills" / "cst-cli" / "reference"


@pytest.fixture
def fake_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Path]:
    home = tmp_path / "home"
    project = tmp_path / "project"
    appdata = tmp_path / "appdata"
    localappdata = tmp_path / "localappdata"
    for path in (home, project, appdata, localappdata):
        path.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setenv("APPDATA", str(appdata))
    monkeypatch.setenv("LOCALAPPDATA", str(localappdata))
    monkeypatch.delenv("HERMES_HOME", raising=False)
    for var in ("WORKBUDDY_CONFIG_DIR", "WORKBUDDY_AI_CONFIG_DIR", "CODEBUDDY_CONFIG_DIR"):
        monkeypatch.delenv(var, raising=False)
    return {"home": home, "project": project, "appdata": appdata, "localappdata": localappdata}


def _by_target(results: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {row["target"]: row for row in results}


def _rewrite_manifest_to_match(dest: Path) -> None:
    manifest_path = dest / si.MANIFEST_NAME
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    files: dict[str, str] = {}
    for path in sorted(dest.rglob("*")):
        if path.is_file() and path.name != si.MANIFEST_NAME:
            files[path.relative_to(dest).as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
    manifest["files"] = files
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")


def test_packaged_skill_is_valid_and_reference_is_current() -> None:
    skill_dir = si.packaged_skill_dir()
    skill = skill_dir / "SKILL.md"
    assert skill.is_file()
    text = skill.read_text(encoding="utf-8")
    assert text.startswith("---\n")
    frontmatter = text.split("---", 2)[1]
    assert "name: cst-cli" in frontmatter
    description = si.skill_description()
    assert 0 < len(description) <= 1024
    assert "`reference/` in this skill directory" in text
    assert "cst-cli <command> --help" in text
    assert "tool describe" in text
    assert "| `cli.md` |" in text and "| `workflows.md` |" in text

    spec = importlib.util.spec_from_file_location("gen_reference", GENERATOR_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    expected = module.render_skill_reference_files()
    actual = {
        path.name: path.read_text(encoding="utf-8")
        for path in sorted(SKILL_REFERENCE_DIR.glob("*.md"))
    }
    assert actual == expected
    assert set(actual) == {"cli.md", "workflows.md", "troubleshooting.md"}
    for name in ("cli.md", "workflows.md", "troubleshooting.md"):
        assert "[reference.md](reference.md)" not in actual[name]
        assert "[getting-started.md](getting-started.md" not in actual[name]
    assert "## Dry run" in actual["cli.md"]
    assert "cst-cli tool list" in actual["cli.md"]


def test_target_table_is_consistent() -> None:
    names = [target.name for target in si.TARGETS]
    assert len(names) == len(set(names))
    assert {"claude", "codex", "cursor", "hermes", "opencode", "windsurf", "agents", "omp",
            "workbuddy", "codebuddy"} <= set(names)
    for target in si.TARGETS:
        assert target.user or target.project, target.name
        if target.kind == "skill-dir":
            assert target.user or target.project
        if target.kind == "rules-file":
            assert target.frontmatter.startswith("---\n")
        assert target.kind in ("skill-dir", "rules-file", "instructions-file")


def test_install_claude_user_creates_skill_and_manifest(fake_env: dict[str, Path]) -> None:
    (fake_env["home"] / ".claude").mkdir()
    results = si.install_skill(["claude"], scope="user", root=fake_env["project"])
    assert results[0]["status"] == "installed"
    dest = fake_env["home"] / ".claude" / "skills" / "cst-cli"
    assert (dest / "SKILL.md").is_file()
    assert (dest / "reference" / "cli.md").is_file()
    assert not (dest / "reference" / "README.md").exists()
    manifest = json.loads((dest / si.MANIFEST_NAME).read_text(encoding="utf-8"))
    assert manifest["package_version"] == __version__
    assert manifest["files"] == si.packaged_hashes()

    again = si.install_skill(["claude"], scope="user", root=fake_env["project"])
    assert again[0]["status"] == "current"


def test_shared_agents_dir_serves_codex_and_cursor(fake_env: dict[str, Path]) -> None:
    home = fake_env["home"]
    (home / ".codex").mkdir()
    (home / ".cursor").mkdir()
    results = si.install_skill(["codex", "cursor"], scope="user", root=fake_env["project"])
    rows = _by_target(results)
    assert rows["codex"]["status"] == "installed"
    assert rows["cursor"]["status"] == "installed"
    shared = home / ".agents" / "skills" / "cst-cli"
    assert (shared / "SKILL.md").is_file()
    assert not (home / ".codex" / "skills").exists()
    assert Path(rows["codex"]["path"]) == shared
    assert Path(rows["cursor"]["path"]) == shared

    status = _by_target(si.status_skill(["codex", "cursor"], scope="user", root=fake_env["project"]))
    assert status["codex"]["status"] == "current"
    assert status["cursor"]["status"] == "current"


def test_workbuddy_and_codebuddy_install_to_default_dirs(
    fake_env: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    for var in ("WORKBUDDY_CONFIG_DIR", "WORKBUDDY_AI_CONFIG_DIR", "CODEBUDDY_CONFIG_DIR"):
        monkeypatch.delenv(var, raising=False)
    home = fake_env["home"]
    (home / ".workbuddy").mkdir()
    (home / ".codebuddy").mkdir()
    results = si.install_skill(
        ["workbuddy", "codebuddy"], scope="user", root=fake_env["project"]
    )
    rows = _by_target(results)
    assert rows["workbuddy"]["status"] == "installed"
    assert rows["codebuddy"]["status"] == "installed"
    wb = home / ".workbuddy" / "skills" / "cst-cli"
    cb = home / ".codebuddy" / "skills" / "cst-cli"
    assert Path(rows["workbuddy"]["path"]) == wb
    assert Path(rows["codebuddy"]["path"]) == cb
    assert (wb / "SKILL.md").is_file()
    assert (cb / "SKILL.md").is_file()

    status = _by_target(
        si.status_skill(["workbuddy", "codebuddy"], scope="user", root=fake_env["project"])
    )
    assert status["workbuddy"]["status"] == "current"
    assert status["codebuddy"]["status"] == "current"


def test_workbuddy_ai_edition_and_env_overrides(
    fake_env: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    for var in ("WORKBUDDY_CONFIG_DIR", "WORKBUDDY_AI_CONFIG_DIR", "CODEBUDDY_CONFIG_DIR"):
        monkeypatch.delenv(var, raising=False)
    home = fake_env["home"]
    (home / ".workbuddy-ai" / "skills").mkdir(parents=True)
    results = si.install_skill(["workbuddy"], scope="user", root=fake_env["project"])
    wb_ai = home / ".workbuddy-ai" / "skills" / "cst-cli"
    assert results[0]["status"] == "installed"
    assert Path(results[0]["path"]) == wb_ai
    assert (wb_ai / "SKILL.md").is_file()
    assert not (home / ".workbuddy").exists()

    ai_home = fake_env["project"] / "workbuddy-ai-home"
    shutil.rmtree(home / ".workbuddy-ai")
    monkeypatch.setenv("WORKBUDDY_AI_CONFIG_DIR", str(ai_home))
    results = si.install_skill(["workbuddy"], scope="user", root=fake_env["project"])
    assert Path(results[0]["path"]) == ai_home / "skills" / "cst-cli"

    custom = fake_env["project"] / "codebuddy-home"
    monkeypatch.setenv("CODEBUDDY_CONFIG_DIR", str(custom))
    results = si.install_skill(["codebuddy"], scope="user", root=fake_env["project"])
    cb = custom / "skills" / "cst-cli"
    assert Path(results[0]["path"]) == cb
    assert (cb / "SKILL.md").is_file()
    assert not (home / ".codebuddy").exists()


def test_outdated_copy_is_refreshed_by_install(fake_env: dict[str, Path]) -> None:
    si.install_skill(["claude"], scope="user", root=fake_env["project"])
    dest = fake_env["home"] / ".claude" / "skills" / "cst-cli"
    (dest / "SKILL.md").write_text("old packaged body\n", encoding="utf-8")
    _rewrite_manifest_to_match(dest)

    assert si.status_skill(["claude"], scope="user", root=fake_env["project"])[0]["status"] == "outdated"
    results = si.install_skill(["claude"], scope="user", root=fake_env["project"])
    assert results[0]["status"] == "updated"
    assert (dest / "SKILL.md").read_text(encoding="utf-8").startswith("---\n")


def test_modified_copy_is_skipped_until_forced(fake_env: dict[str, Path]) -> None:
    si.install_skill(["claude"], scope="user", root=fake_env["project"])
    dest = fake_env["home"] / ".claude" / "skills" / "cst-cli"
    skill = dest / "SKILL.md"
    original = skill.read_text(encoding="utf-8")
    skill.write_text(original + "\nlocal note\n", encoding="utf-8")

    assert si.status_skill(["claude"], scope="user", root=fake_env["project"])[0]["status"] == "modified"
    skipped = si.install_skill(["claude"], scope="user", root=fake_env["project"])
    assert skipped[0]["status"] == "skipped"
    assert skill.read_text(encoding="utf-8").endswith("local note\n")

    updated = si.update_skill(["claude"], scope="user", root=fake_env["project"])
    assert updated[0]["status"] == "updated"
    assert skill.read_text(encoding="utf-8") == original


def test_foreign_directory_requires_force(fake_env: dict[str, Path]) -> None:
    dest = fake_env["home"] / ".claude" / "skills" / "cst-cli"
    dest.mkdir(parents=True)
    (dest / "SKILL.md").write_text("hand-written\n", encoding="utf-8")

    assert si.status_skill(["claude"], scope="user", root=fake_env["project"])[0]["status"] == "foreign"
    skipped = si.install_skill(["claude"], scope="user", root=fake_env["project"])
    assert skipped[0]["status"] == "skipped"
    forced = si.install_skill(["claude"], scope="user", root=fake_env["project"], force=True)
    assert forced[0]["status"] == "updated"
    assert (dest / si.MANIFEST_NAME).is_file()


def test_uninstall_removes_managed_copy_and_refuses_modified(
    fake_env: dict[str, Path],
) -> None:
    si.install_skill(["claude"], scope="user", root=fake_env["project"])
    dest = fake_env["home"] / ".claude" / "skills" / "cst-cli"
    (dest / "SKILL.md").write_text("edited\n", encoding="utf-8")
    refused = si.uninstall_skill(["claude"], scope="user", root=fake_env["project"])
    assert refused[0]["status"] == "skipped"
    assert dest.is_dir()
    forced = si.uninstall_skill(["claude"], scope="user", root=fake_env["project"], force=True)
    assert forced[0]["status"] == "removed"
    assert not dest.exists()

    again = si.uninstall_skill(["claude"], scope="user", root=fake_env["project"])
    assert again[0]["status"] == "absent"


def test_agents_md_pointer_block_roundtrip(fake_env: dict[str, Path]) -> None:
    project = fake_env["project"]
    (project / "AGENTS.md").write_text("# My project\n\nKeep these notes.\n", encoding="utf-8")

    results = si.install_skill(["agents"], scope="project", root=project)
    assert results[0]["status"] == "installed"
    text = (project / "AGENTS.md").read_text(encoding="utf-8")
    assert text.startswith("# My project\n\nKeep these notes.")
    assert si.BLOCK_BEGIN in text and si.BLOCK_END in text
    assert "`.agents/skills/cst-cli/SKILL.md`" in text
    assert (project / ".agents" / "skills" / "cst-cli" / "reference" / "cli.md").is_file()

    again = si.install_skill(["agents"], scope="project", root=project)
    assert again[0]["status"] == "current"
    assert (project / "AGENTS.md").read_text(encoding="utf-8") == text

    removed = si.uninstall_skill(["agents"], scope="project", root=project)
    assert removed[0]["status"] == "removed"
    remaining = (project / "AGENTS.md").read_text(encoding="utf-8")
    assert "Keep these notes." in remaining
    assert si.BLOCK_BEGIN not in remaining and si.BLOCK_END not in remaining

    assert si.uninstall_skill(["agents"], scope="project", root=project)[0]["status"] == "absent"


def test_agents_md_is_created_when_missing_and_removed_when_only_ours(
    fake_env: dict[str, Path],
) -> None:
    project = fake_env["project"]
    results = si.install_skill(["agents"], scope="project", root=project)
    assert results[0]["status"] == "installed"
    assert (project / "AGENTS.md").is_file()
    si.uninstall_skill(["agents"], scope="project", root=project)
    assert not (project / "AGENTS.md").exists()


def test_agents_md_refreshes_outdated_block_without_touching_surroundings(
    fake_env: dict[str, Path],
) -> None:
    project = fake_env["project"]
    stale = (
        "# Top\n\n"
        f"{si.BLOCK_BEGIN}\n\nold pointer\n\n{si.BLOCK_END}\n\n"
        "## Bottom\n\nstill here\n"
    )
    (project / "AGENTS.md").write_text(stale, encoding="utf-8")
    rows = si.status_skill(["agents"], scope="project", root=project)
    assert rows[0]["status"] == "outdated"
    results = si.install_skill(["agents"], scope="project", root=project)
    assert results[0]["status"] == "updated"
    text = (project / "AGENTS.md").read_text(encoding="utf-8")
    assert text.startswith("# Top\n")
    assert text.endswith("## Bottom\n\nstill here\n")
    assert "old pointer" not in text


def test_windsurf_rules_file(fake_env: dict[str, Path]) -> None:
    project = fake_env["project"]
    (project / ".windsurf").mkdir()
    results = si.install_skill(["windsurf"], scope="project", root=project)
    assert results[0]["status"] == "installed"
    rule = project / ".windsurf" / "rules" / "cst-cli.md"
    text = rule.read_text(encoding="utf-8")
    assert text.startswith("---\ntrigger: model_decision\ndescription: ")
    assert "`.agents/skills/cst-cli/reference`" in text
    assert "in this skill directory" not in text
    assert (project / ".agents" / "skills" / "cst-cli" / "SKILL.md").is_file()

    assert si.install_skill(["windsurf"], scope="project", root=project)[0]["status"] == "current"
    assert si.status_skill(["windsurf"], scope="project", root=project)[0]["status"] == "current"

    rule.write_text(text + "\nlocal edit\n", encoding="utf-8")
    assert si.uninstall_skill(["windsurf"], scope="project", root=project)[0]["status"] == "skipped"
    assert si.uninstall_skill(["windsurf"], scope="project", root=project, force=True)[0]["status"] == "removed"
    assert not rule.exists()


def test_project_scope_installs_into_detected_project_dirs(fake_env: dict[str, Path]) -> None:
    project = fake_env["project"]
    (project / ".claude").mkdir()
    (project / ".cursor").mkdir()
    results = si.install_skill(None, scope="project", root=project)
    rows = _by_target(results)
    assert rows["claude"]["status"] == "installed"
    assert rows["cursor"]["status"] == "installed"
    assert (project / ".claude" / "skills" / "cst-cli" / "SKILL.md").is_file()
    assert (project / ".agents" / "skills" / "cst-cli" / "SKILL.md").is_file()


def test_auto_scope_installs_user_and_project_when_both_detected(
    fake_env: dict[str, Path],
) -> None:
    home, project = fake_env["home"], fake_env["project"]
    (home / ".claude").mkdir()
    (project / ".claude").mkdir()
    results = si.install_skill(None, scope="auto", root=project)
    claude_rows = [row for row in results if row["target"] == "claude"]
    assert {row["scope"] for row in claude_rows} == {"user", "project"}
    assert all(row["status"] == "installed" for row in claude_rows)


def test_no_detected_targets_yields_no_results(fake_env: dict[str, Path]) -> None:
    assert si.install_skill(None, scope="user", root=fake_env["project"]) == []


def test_cli_skills_install_status_uninstall_json(fake_env: dict[str, Path]) -> None:
    (fake_env["home"] / ".claude").mkdir()
    code, payload, _ = run_json(
        ["skills", "install", "--target", "claude", "--scope", "user"]
    )
    assert code == 0, payload
    assert payload["status"] == "success"
    data = payload["data"]
    assert data["skill"] == "cst-cli"
    assert data["action"] == "install"
    assert data["results"][0]["status"] == "installed"

    code, payload, _ = run_json(
        ["skills", "status", "--target", "claude", "--scope", "user", "--check"]
    )
    assert code == 0
    assert payload["data"]["results"][0]["status"] == "current"

    target = Path(payload["data"]["results"][0]["path"])
    (target / "SKILL.md").write_text("changed\n", encoding="utf-8")
    code, payload, _ = run_json(
        ["skills", "status", "--target", "claude", "--scope", "user", "--check"]
    )
    assert code == 1
    assert payload["status"] == "error"

    code, payload, _ = run_json(
        ["skills", "uninstall", "--target", "claude", "--scope", "user", "--force"]
    )
    assert code == 0
    assert payload["data"]["results"][0]["status"] == "removed"


def test_cli_skills_errors(fake_env: dict[str, Path]) -> None:
    code, payload, _ = run_json(["skills", "install", "--target", "nope"])
    assert code == 1
    assert payload["error"]["type"] == "invalid_argument"
    assert "nope" in payload["error"]["message"]

    code, payload, _ = run_json(["skills", "status", "--root", str(fake_env["project"] / "missing")])
    assert code == 1
    assert payload["error"]["type"] == "file_not_found"


def test_cli_skills_path_and_help(fake_env: dict[str, Path]) -> None:
    code, payload, _ = run_json(["skills", "path", "--target", "claude", "--scope", "user"])
    assert code == 0
    data = payload["data"]
    assert Path(data["source"]) == si.packaged_skill_dir()
    assert data["locations"][0]["path"].endswith(".claude\\skills\\cst-cli") or (
        data["locations"][0]["path"].endswith(".claude/skills/cst-cli")
    )

    code, out, err = run_cli(["skills", "--help"])
    assert code == 0
    assert err == ""
    for name in ("install", "update", "status", "uninstall", "path"):
        assert name in out

    code, out, err = run_cli(["skills", "install", "--help"])
    assert code == 0
    assert "Parameters:" in out
    assert out.index("Parameters:") < out.index("Global options:") < out.index("Other options:")
    for flag in ("--target", "--scope", "--root", "--force"):
        assert flag in out.split("Other options:")[0]


def test_cli_bare_skills_runs_status(fake_env: dict[str, Path], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(fake_env["project"])
    code, payload, _ = run_json(["skills"])
    assert code == 0
    assert payload["data"]["action"] == "status"
    assert isinstance(payload["data"]["results"], list)
    assert any(row["target"] == "claude" for row in payload["data"]["results"])
