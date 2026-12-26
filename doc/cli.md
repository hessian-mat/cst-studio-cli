# CLI behavior

This page describes how `cst-cli` parses arguments, formats output, and reports errors.
For the list of commands see [reference.md](reference.md); for the interactive help use
`cst-cli --help` and `cst-cli <command...> --help`.

## Invocation

```
cst-cli [GLOBAL OPTIONS] <namespace> [<subcommand>...] [TOOL OPTIONS]
```

Examples:

```shell
cst-cli geometry create brick --project-path D:/work/a.cst --name block ...
cst-cli tool describe --tool geometry-create-brick
cst-cli docs search "waveguide port"
```

Global options are accepted before or after the command path. `--json`, `--format`, and
`--verbose` are extracted from anywhere in `argv`; `--help` on any command prints its
parameters and options.

## Output formats and exit codes

| Format | Selected by | Success | Error |
| --- | --- | --- | --- |
| `text` (default) | `-f text` | stdout | stderr |
| `json` | `--json`, `-f json` | stdout (one line) | stdout (one line) |
| `json-pretty` | `-f json-pretty` | stdout (indented) | stdout (indented) |

- **Envelope** — success is `{"status": "success", "data": {...}}`; failure is
  `{"status": "error", "error": {"type": ..., "message": ..., "details"?, "hint"?}}`.
  `details` is present only when the error carries structured context (for example
  `{"errors": [...]}` for validation failures or the per-step summary for a failed batch).
  `hint` is present only when the CLI can suggest a next step.
- **Exit codes** — `0` for success, `1` for any error (including argument-parsing errors and
  a failed step in `batch`). `Ctrl+C` returns `1`.
- **Text rendering** — dictionaries render as `key: value` lines, lists of records as
  aligned tables, `true`/`false` as `yes`/`no`, empty results as `ok`. Non-ASCII
  characters are transliterated to ASCII (`->`, `>=`, `ohm`, ...). Errors render as
  `error: <type>` plus the message and optional hint.
- **`CST_FORMAT`** — sets the default format when no flag is given. Precedence is
  `--json` > `-f/--format` > `CST_FORMAT` > `text`. A blank environment value is ignored;
  any other value must be one of `text`, `json`, `json-pretty` or the call fails with
  `invalid_argument`. Help output is always plain text.

### Error types

| Type | Meaning |
| --- | --- |
| `unknown_command` | Unknown subcommand, or `tool describe` for an unknown tool name |
| `invalid_argument` | Bad flag value, invalid JSON, missing/unknown arguments, failed pydantic validation, or a pydantic `ValueError` from a tool |
| `file_not_found` | A referenced file (for example `--args-file` or a batch file) does not exist |
| `dependency_unavailable` | `cst.interface` / `cst.results` cannot be imported, or an import is missing |
| `execution_failed` | The tool handler raised an unexpected runtime error, or a batch step failed |

Validation failures put per-field problems in `error.details.errors`:

```json
{"status": "error", "error": {"type": "invalid_argument", "message": "...", "details": {"errors": [{"field": "x_max", "message": "...", "type": "..."}]}}}
```

Argument-parsing failures (click) put the command usage in `error.details.usage`.

## Supplying arguments

A tool's parameters can be given four ways. Later sources override earlier ones:

1. `--args-stdin` — JSON object on stdin (stdin is read only when this flag is passed)
2. `--args-json '<object>'` — inline JSON object
3. `--args-file <path>` — UTF-8 JSON file, optional BOM
4. direct flags — `--name value`, matching the tool's parameter names

Rules:

- **Flag naming** — parameter `x_min` becomes `--x-min`. Parameter flags never collide
  with CLI options (`--format`, `--json`, `--verbose`, `--args-*`, `--dry-run`, `--help`).
- **Unknown keys** — keys not declared by the tool are rejected with `invalid_argument`
  before validation (pydantic `extra_forbidden`), listing each unknown key in
  `error.details.errors`. This matches `batch` steps and applies to every JSON source;
  direct flags can only name declared parameters. Check accepted names with `--help` or
  `cst-cli tool describe --tool <slug>`.
- **Booleans** — accept a bare flag (`--launch`) or an explicit value (`--launch false`,
  `--launch true`). Bare flags mean `true`.
- **Lists** — flat lists accept repeated flags (`--names a --names b`) or one JSON array
  (`--names '["a", "b"]'`). Lists of objects and nested structures take a JSON string
  (`--faces '[{"component": "c", "face_id": 1}]'`).
- **Choices** — fields typed as `Literal` or `Enum` become click choices and are validated
  by click before pydantic runs.
- **Positional arguments** — `docs search` accepts `QUERY` positionally (as well as
  `--query`), `docs read` accepts `TOPIC` positionally.
- **Negative or leading-dash values** — use `--flag=value` (for example
  `--x-min="-L/2"`) so click does not read the value as an option.

## Dry run

`--dry-run` validates the merged arguments with pydantic and returns them without calling
the tool:

```json
{"status": "success", "data": {"dry_run": true, "args": {"project_path": "D:/work/a.cst", "name": "block", ...}}}
```

Tools with a dry-run planner add their plan to `data`. `batch --dry-run` loads the batch
file, validates every step and returns:

```json
{"dry_run": true, "args": {...}, "file": "...", "total": 2, "steps": [{"step": 1, "tool": "project create", "status": "planned", "args": {...}}]}
```

Dry-run never requires CST and never writes to a project; use it to check expressions,
choices and required fields in CI.

## Batch files

`cst-cli batch --file-path <path>` runs the tool calls in a JSON file sequentially in one
process. The file is either a JSON array of steps or `{"steps": [...]}`:

```json
{
  "steps": [
    {"tool": "project create", "args": {"project_path": "D:/work/patch.cst", "project_type": "mws"}},
    {"tool": "parameter set", "args": {"project_path": "D:/work/patch.cst", "name": "L", "value": 20}},
    {"tool": "geometry create brick", "args": {
      "project_path": "D:/work/patch.cst", "name": "patch",
      "x_min": "-L/2", "x_max": "L/2", "y_min": "-L/2", "y_max": "L/2", "z_min": 0, "z_max": 0.035
    }}
  ]
}
```

- `tool` accepts a slug (`geometry-create-brick`) or a command path (`geometry create brick`).
- `args` has the same shape as an `--args-file` object. Each step is validated before the
  first step runs; an unknown tool or invalid step fails immediately.
- Steps run in order. **The batch stops at the first failing step.** On success the
  envelope data is a summary:

```json
{"file": "...", "total": 3, "succeeded": 3, "failed": 0, "elapsed_seconds": 0.42,
 "backups": [{"project_path": "...", "backup_path": "...", "label": "pre-batch", "saved_before_copy": false, ...}],
 "steps": [{"step": 1, "tool": "project create", "status": "success", "elapsed_seconds": 0.12, "data": {...}}]}
```

  On failure the envelope is `status: "error"`, `error.type: "execution_failed"`,
  `error.message: "step N of M (<command>) failed: ..."`, and `error.details` is the
  summary above with the failing step recorded as `status: "error"` and an `error` object.
  Steps that succeeded before the failure keep their `data` in the summary; `backups`
  is kept too so a failed batch can be rolled back by restoring the archive.
- **Pre-batch backup** — before the first step runs, every existing `.cst` project
  targeted by the steps is archived (see [Project backup](#project-backup)). Records are
  reported under `backups` in the summary, with `backup_path`, `saved_before_copy` and the
  archive stats. A project open in CST (`*.lok` files present) is saved in place first.
  If a backup cannot be created the batch fails before running any step; the error hints
  at `--no-backup`.
- `--no-backup` skips the automatic pre-batch backups.
- `--dry-run` validates the whole file without running any handler; its plan lists the
  would-be backups under `backups` and writes no archive.

## Project backup

`project backup create` archives a project as
`<project_dir>/backups/<project_name>/<UTC-timestamp>[-<label>].zip` (override the root
with `--backup-dir`). The zip holds the `.cst` file, the companion directory and a
`manifest.json` (source path, timestamp, label, file and byte counts, excluded paths,
`.cst` SHA-256). Lock files (`*.lok`) are always skipped, and the top-level `Result`
companion directory is skipped unless `--include-results` is passed. When lock files are
present the open project is saved in place before copying (`saved_before_copy: true`).
`--label` (1-40 letters, digits, `.`, `_` or `-`) tags the archive name.

`project backup restore --backup-path <zip> --project-path <target.cst>` extracts an
archive to a project path. The target must not be open (no `*.lok` files) and must not
already exist unless `--force` is passed; restoring to a new path never needs `--force`.
`--dry-run` on either command validates the archive/target and reports the plan without
writing anything.

## Verbose mode

`-v/--verbose` prints each VBA block to **stderr** right before it is inserted into project
history or executed; stdout keeps the normal text/JSON envelope. Verbose mode is ignored
by tools that do not emit VBA (for example `docs search`).

## Environment variables

| Variable | Effect |
| --- | --- |
| `CST_FORMAT` | Default output format: `text`, `json`, `json-pretty` |
| `CST_PROJECT_PATH` | Default `project_path` for tools that require it, when the argument is omitted |
| `CST_INSTALL_ROOT` | Pin the CST Studio Suite installation root instead of discovery |
| `CST_DISCOVER=0` | Skip scanning Program Files / mounted drives for CST installations |
| `CST_MATERIALS_LIBRARY` | Override the materials library directory |
| `CST_HELP_ROOT` | Override the local CST help root directory |
| `CST_DESIGN_ENVIRONMENT_EXE` | Override the Design Environment executable path |

All `CST_*` variables are read through one pydantic-settings model in
`src/cst_studio_cli/settings.py`: case-insensitive, empty values ignored, unknown variables
ignored. `CST_DISCOVER` accepts standard boolean spellings (`0`, `false`, `no`, `off`);
`CST_FORMAT` and `CST_PROJECT_PATH` treat whitespace-only values as unset.

`CST_PROJECT_PATH` fills `project_path` for tools that require it, where no explicit value
was given by a flag or `--args-*`; the resolved value appears in `--dry-run` output. It also
fills `batch` steps that omit `project_path`. Because `project create` takes `project_path`
too, a bare `cst-cli project create --project-type mws` creates the project at that path
when the variable is set. Tools whose `project_path` is optional (`python`, `session status`,
`material list`, `material info`) are not filled and keep explicit opt-in. Relative paths
resolve against the current directory, exactly like `--project-path`.

## Discovering commands

| Command | Purpose |
| --- | --- |
| `cst-cli --version` | Print the CLI version (`-V`) |
| `cst-cli --help` | List namespaces and environment variables |
| `cst-cli <namespace> --help` | List commands in a namespace |
| `cst-cli <command> --help` | Parameters, choices, defaults and required flags |
| `cst-cli tool list` | All tools as `{name, command, description}` pairs with `count` |
| `cst-cli tool describe --tool <name>` | `name`, `command`, `description`, `requires_project`, and the pydantic JSON schema under `parameters` |

`--tool` accepts the slug (`geometry-create-brick`) or the command path
(`geometry create brick`).

## Shell completion

`cst-cli completion <shell>` prints a completion script for `bash`, `zsh`, `fish`
or `powershell` (raw script output, no result envelope). Commands, options and
choice values complete automatically; `tool describe --tool` completes tool names.

```shell
eval "$(cst-cli completion bash)"
cst-cli completion zsh > ~/.zfunc/_cst-cli     # then run: compinit
cst-cli completion fish | source
cst-cli completion powershell | Out-String | Invoke-Expression
```

## Agent skill

`cst-cli` ships an agent skill (`skills/cst-cli/SKILL.md` plus a `reference/`
folder copied from `cli.md`, `workflows.md` and `troubleshooting.md`). Command
flags are not duplicated in the skill: the agent discovers them from the CLI
itself (`--help`, `tool list`, `tool describe`). Install the skill into AI
coding harnesses with:

```shell
cst-cli skills status              # what is detected, installed, current
cst-cli skills install             # install into detected harnesses (user scope)
cst-cli skills install --target claude --scope project --root .
cst-cli skills update              # refresh installed copies from this package
cst-cli skills uninstall --target claude
cst-cli skills path                # packaged skill dir and install locations
```

Supported targets: `claude`, `codex`, `cursor`, `pi`, `omp`, `dsh`, `zcode`,
`kimi`, `amp`, `opencode`, `openclaw`, `hermes`, `prime`, `antigravity`,
`antigravity-cli`, `gemini`, `qwen`, `copilot`, `droid`, `muse` (each reads a
`SKILL.md` directory), `windsurf` (rules file), and `agents` / `gemini-md`
(pointer block in `AGENTS.md` / `GEMINI.md`). Harnesses that read
`.agents/skills` share one copy there. Installations record a manifest
(`.skill-install.json`) so `update` can refresh outdated copies without
touching modified or hand-written directories; `--force` overrides that.
`skills status --check` exits 1 unless every detected target is current.
