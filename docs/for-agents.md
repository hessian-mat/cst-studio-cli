# cst-studio-cli for agents

You are an AI agent that has found cst-studio-cli, probably because a user wants to drive
CST Studio Suite from the shell. This page is the single place to learn how.

## Check the environment first

- **Windows only**, with a CST Studio Suite installation (tested on CST 2025) and
  Python 3.10–3.12 matching a `_cst_interface.cp3X` build shipped by that CST version.
- Already installed? Run `cst-cli doctor -f json` and check that `diagnosis` is `ready`
  before anything else.
- Not installed? `uv tool install cst-studio-cli` (or `pip install cst-studio-cli`),
  then `cst-cli doctor -f json`.

`doctor` checks the CST install root, the Design Environment executable, Python ABI
compatibility, `cst.interface` / `cst.results` imports, the local help directory and the
materials library. If it fails, read the `error` / `diagnosis` fields and the fix they
name; set `CST_INSTALL_ROOT` when discovery picks the wrong place (see
[troubleshooting.md](troubleshooting.md)).

## Get the bundled skill

The package ships a `cst-cli` skill (a `SKILL.md` plus a `reference/` folder). Install
only the copy for the harness you are running in — pass your own harness on this machine
with `--target`:

```shell
cst-cli skills install --target claude
cst-cli skills status --target claude
```

Use the target name for the harness running you (`claude` for Claude Code, `codex` for
Codex, `omp` for Oh My Pi, ...). `cst-cli skills status` lists every supported target
and `--target` tab-completes in the shell. Only run `cst-cli skills install` without
`--target` if you cannot tell which harness you are.

For a repository-local install add `--scope project --root .` (the copy goes under the
project's skill directory, e.g. `.claude/skills/cst-cli/`, or a shared `.agents/skills/cst-cli/`
plus a pointer block in `AGENTS.md`). `--target` accepts several targets comma-separated
or repeated; `--target all` selects every target. Other commands: `skills update`,
`skills uninstall`, `skills path`; flags and the full target list are in
[cli.md](cli.md#agent-skill).

## Discover commands

`cst-cli` exposes 155 commands across 21 groups. The CLI describes itself:

```shell
cst-cli --help                                       # groups
cst-cli geometry --help                              # commands in a group
cst-cli geometry create brick --help                 # flags, types, choices, defaults
cst-cli tool list --json                             # every tool with a description
cst-cli tool describe --tool geometry-create-brick   # machine-readable schema
cst-cli geometry create brick --dry-run ...          # validate arguments without touching CST
```

Flags always come from `--help` or `tool describe`, never from memory. Workflow recipes 
are in the skill's `SKILL.md` and in [workflows.md](workflows.md); every command and parameter is 
in [reference.md](reference.md).

More: [SKILL.md](../src/cst_studio_cli/skills/cst-cli/SKILL.md), [getting-started.md](getting-started.md),
[cli.md](cli.md), [workflows.md](workflows.md), [reference.md](reference.md),
[troubleshooting.md](troubleshooting.md).
