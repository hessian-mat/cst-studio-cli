# Getting started

## Requirements

- **Windows** with a CST Studio Suite installation. The CLI looks for
  `<CST_ROOT>/AMD64/CST DESIGN ENVIRONMENT_AMD64.exe` and uses the Python packages in
  `<CST_ROOT>/AMD64/python_cst_libraries` (`cst.interface`, `cst.results`).
- **Python 3.10–3.12**. It must match one of the `_cst_interface.cp3X-*.pyd` builds inside
  your CST installation. `cst-cli doctor` lists the supported versions for the detected
  installation (CST 2025, for example, ships libraries for Python 3.8–3.12).
- CST-specific environment variables are optional; see [cli.md](cli.md#environment-variables)
  when discovery does not find your installation.

## Install

Install the tool with uv:

```shell
uv tool install cst-studio-cli    # or: pip install cst-studio-cli
```

## Verify the setup

```shell
cst-cli doctor
cst-cli doctor --format json-pretty
```

`doctor` returns a dataset with the discovered installation and a single `diagnosis`:

| `diagnosis` | Meaning | Next step |
| --- | --- | --- |
| `ready` | `cst.interface` imported successfully | Run a tool with `--dry-run`, then against CST |
| `python_abi_mismatch` | CST libraries exist but no build matches this Python | Use one of `supported_python_versions`, or another CST version |
| `not_found` | No CST installation was discovered | Set `CST_INSTALL_ROOT` to the folder containing `AMD64` |
| `root_missing` | The configured root does not exist | Fix `CST_INSTALL_ROOT` / `CST_DESIGN_ENVIRONMENT_EXE` |
| `executable_missing` | Root exists but the Design Environment executable is missing | Point `CST_INSTALL_ROOT` at the real install (or check `CST_DISCOVER=0` overrides) |
| `import_failed` | The executable exists but `cst.interface` failed to import | Read the `error` field; usually Python version or PATH/DLL issues |

The response also includes `cst_root`, `cst_root_source` (`env:CST_INSTALL_ROOT`,
`env:CST_DESIGN_ENVIRONMENT_EXE`, `discovered` or `unresolved`), `cst_exe`,
`python_version`, `supported_python_versions`, `python_version_supported`,
`cst_interface_importable`, `cst_results_importable`, `materials_count`,
`help_dir_exists`, and an `error` string when an import was attempted and failed.

To diagnose a specific installation without changing your environment:

```shell
cst-cli doctor --cst-root "D:/Program Files/CST Studio Suite 2025"
```

## Connect to CST

Tools do not start CST by themselves. Start a **CST Design Environment** first — either
open CST Studio Suite normally, or let the CLI launch one with `cst-cli env launch`. The
running Design Environment is the session every subsequent command connects to.

Tools that take `--project-path` attach to the project **already open** in that running
Design Environment. Create, open or attach the project first:

```shell
cst-cli env list                         # running Design Environments, PIDs, open projects
cst-cli env launch                       # start a Design Environment, returns PID
cst-cli env connect --launch             # start one if needed and connect

cst-cli project create --project-path D:/work/patch.cst --project-type mws
# or, for an existing project:
cst-cli project open --project-path D:/work/patch.cst
cst-cli session attach --project-path D:/work/patch.cst

cst-cli session status --project-path D:/work/patch.cst
cst-cli session detach --project-path D:/work/patch.cst --save
```

If the project is not open, a tool fails with `expected project is not open in CST: ...;
open projects: [...]`. `project verify` checks that the target is the sole open project —
run it before writes when other projects might be open; `project list` lists what the
Design Environment currently has open.

Notes:

- CST shows blocking dialogs on some operations. `env dialogs dismiss` dismisses the
  visible ones and returns their titles and text; `env dialogs watch` runs a background
  watcher that dismisses them as they appear, and `env dialogs stop` stops it and returns
  the dismissal log. Dialog automation is Windows-only; on other platforms
  `platform_supported` is `false`.
- `session detach` waits for `.lok` lock files to disappear by default
  (`--wait-unlock true`, `--timeout-seconds 30`). `project wait-unlocked` does the same
  wait without detaching.
- Live-modeler result tools need an open CST project to function:

| Kind         | Needs open project?                                | Commands                                                     |
| ------------ | -------------------------------------------------- | ------------------------------------------------------------ |
| Read-only    | No                                                 | `result list runs/sparams/items/subprojects`, `result get 1d`, `result export sparams`, `result show-parameters` |
| Live-modeler | Yes (+ `--allow-interactive true` where available) | `result list fields`, `result clear`, `result export field/farfield/touchstone/voltage`, `result get 2d` |

## First project

A minimal walkthrough; see [workflows.md](workflows.md) for every area.

```shell
# 0. Start CST (skip if a Design Environment is already running)
cst-cli env launch

# 1. Create the project and set units / frequency range
cst-cli project create --project-path D:/work/patch.cst --project-type mws
cst-cli project units --project-path D:/work/patch.cst --length mm --frequency GHz
cst-cli project frequency --project-path D:/work/patch.cst --f-min 1 --f-max 10

# 2. Dry-run a geometry call to check the arguments
cst-cli geometry create brick --project-path D:/work/patch.cst --name patch \
  --x-min 0 --x-max 20 --y-min 0 --y-max 20 --z-min 0 --z-max 0.035 --dry-run

# 3. Create it for real, then inspect and render the project
cst-cli geometry create brick --project-path D:/work/patch.cst --name patch \
  --x-min 0 --x-max 20 --y-min 0 --y-max 20 --z-min 0 --z-max 0.035
cst-cli geometry list --project-path D:/work/patch.cst
cst-cli project capture-view --project-path D:/work/patch.cst --preset-name Isometric

# 4. Save and close
cst-cli project save --project-path D:/work/patch.cst
cst-cli project close --project-path D:/work/patch.cst
```

If a value starts with `-` (for example a parameter expression `-L/2`), write it as
`--x-min="-L/2"`.

## Next steps

- [cli.md](cli.md) — argument sources, output formats, dry-run, batch files, errors.
- [workflows.md](workflows.md) — modeling, simulation and result recipes.
- [reference.md](reference.md) — every command and parameter.
- [troubleshooting.md](troubleshooting.md) — when something fails.
