---
name: cst-cli
description: Drive CST Studio Suite from the shell with the `cst-cli` command - check the installation, create and open projects, build and edit geometry, assign materials, configure ports, boundaries, mesh, solvers and monitors, run simulations, and read or export results. Use whenever the user asks about CST Studio Suite, electromagnetic simulation, RF, antenna or microwave modeling, S-parameters, far-field results, or a `.cst` project.
---

# CST Studio Suite from the shell

When you have shell access, prefer `cst-cli` over pasting VBA into CST.

Before touching CST, check the installation:

```bash
cst-cli doctor -f json
```

`doctor` checks the CST install root, the Design Environment executable,
Python ABI compatibility with CST's libraries, `cst.interface` / `cst.results`
imports, the local help directory and the materials library. If it fails, read
`error.message` and the fix it names. Useful environment variables:
`CST_INSTALL_ROOT` (pin an install), `CST_DISCOVER=0` (skip the Program Files
scan), `CST_DESIGN_ENVIRONMENT_EXE`, `CST_HELP_ROOT`,
`CST_MATERIALS_LIBRARY`. Tested on Windows only.

## Read the output

`-f/--format json` (or `--json`) prints one object to stdout:

```json
{"status": "success", "data": {...}}
{"status": "error", "error": {"type": "invalid_argument", "message": "...", "hint": "..."}}
```

Check `status == "success"` before using `data`. A failed command exits 1.
`error.type` names the cause (`unknown_command`, `invalid_argument`,
`file_not_found`, `dependency_unavailable`, `execution_failed`).

## Discover commands

`cst-cli` exposes 171 commands across 22 groups. The CLI describes itself; do
not invent flags:

```bash
cst-cli --help                                    # groups
cst-cli geometry --help                           # commands in a group
cst-cli geometry create brick --help              # flags, types, choices, defaults
cst-cli tool list --json                          # every tool with a description
cst-cli tool describe --tool geometry-create-brick   # machine-readable schema
```

If a flag is still uncertain, run `--help` or a `--dry-run` check instead of
guessing.

## Recommended workflow

Almost every task carries a project path from start to finish. A typical run:

```bash
cst-cli env launch
cst-cli project create --project-path D:/work/patch.cst --project-type mws
cst-cli project units --project-path D:/work/patch.cst --length mm --frequency GHz
cst-cli project frequency --project-path D:/work/patch.cst --f-min 1 --f-max 10

cst-cli geometry create brick --project-path D:/work/patch.cst --name patch \
  --x-min 0 --x-max 20 --y-min 0 --y-max 20 --z-min 0 --z-max 0.035
cst-cli material list --project-path D:/work/patch.cst --source project
cst-cli port create waveguide --project-path D:/work/patch.cst --port-number 1 \
  --orientation zmin --x-min 0 --x-max 20 --y-min 0 --y-max 20 --z-min 0 --z-max 0
cst-cli boundary open-bc --project-path D:/work/patch.cst --enabled true
cst-cli solver td --project-path D:/work/patch.cst
cst-cli simulation start --project-path D:/work/patch.cst
cst-cli simulation wait --project-path D:/work/patch.cst
cst-cli result list --project-path D:/work/patch.cst
```

Group overview: `project` (lifecycle, units, frequency, settings), `geometry`
(primitives, booleans, transforms, import/export, curves), `material`,
`parameter`, `pick`, `port`,
`boundary`, `mesh`, `solver`, `monitor`, `simulation` (runs and parameter sweeps),
`ds` (Design Studio schematics), `result`, `session`, `env`,
`docs`, `vba`, `python`, `batch`, `doctor`, `tool`, `skills`.

Dimensions accept numbers or CST parameter expressions such as `"2*L"`; set
parameters first when you use them.

## Validate before you run

- `--dry-run` on any tool command validates the arguments and prints the call
  without touching CST. Use it to check flags and types cheaply.
- `-v/--verbose` prints the VBA the command generates.
- Complex inputs can go through `--args-json '<object>'`, `--args-file PATH`
  or `--args-stdin` instead of many flags.
- For many steps use `cst-cli batch --file-path calls.json` (a JSON list of
  tool calls), which runs them in order and reports each step. `batch` first
  backs up every existing target project into `<project_dir>/backups/<name>/`
  (path in `data.backups`; `--no-backup` skips it), and
  `project backup restore --backup-path <zip> --project-path <target> --force`
  rolls back to an archive.

## Long runs, sessions and dialogs

- `simulation start` returns once the solver is launched; poll with
  `simulation status` / `simulation wait`, and `simulation stop` to abort.
- One Design Environment per project. Use `env list` / `session status` to see
  running sessions before launching another.
- A modal dialog blocks CST calls: `env dialogs dismiss` closes visible ones;
  `env dialogs watch` runs a background watcher; `env dialogs stop` ends it and
  returns its log.

## Analyze results

Use the `result` group rather than parsing CST files yourself:
`result list` (discover items), `result get --result-path ...` (read any item as
JSON), `result export --result-path ... --output PATH` (ASCII, far-field source or
Touchstone files), `result runs` (run IDs, parameter combinations) and `result clear`.
2D/3D field nodes and far-field monitors need the project open in CST. Frequencies come
from `cst-cli project frequency`. Ask before overwriting an existing export.

## Rules that prevent mistakes

- Prefer the structured tools; `vba` is an escape hatch and `python` runs code
  inside the runtime process - use both only when no structured tool fits.
- Confirm destructive actions (`delete`, imports that overwrite, new project
  at an existing path) with the user first.
- Do not guess tool names or flags: `tool list`, `tool describe`, `--help`.
- On `dependency_unavailable`, run `cst-cli doctor` and report the ABI or
  installation problem; do not retry blindly.

## References

Longer docs live in `reference/` in this skill directory; read only the one you
need. Command flags always come from `cst-cli <command> --help` or
`cst-cli tool describe --tool <slug>` - read the docs for how commands fit
together, not for flag lists.

| File | Contents |
| --- | --- |
| `cli.md` | Argument parsing, output envelope, errors, argument sources, batch files and verbose mode. |
| `workflows.md` | End-to-end recipes: project lifecycle, geometry, materials, ports, solver, results and scripting. |
| `troubleshooting.md` | Diagnosing CST discovery, Python ABI mismatch, locking, dialogs and argument problems. |
