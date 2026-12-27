# Troubleshooting

Start with `cst-cli doctor --format json-pretty`. It reports the discovered CST root,
executable, Python compatibility, `cst.interface` / `cst.results` import probes, help
directory and materials library, plus a single `diagnosis`.

## CST discovery and imports

| Symptom | Likely cause | Fix |
| --- | --- | --- |
| `diagnosis: not_found` | CST is not under the scanned Program Files locations (or `CST_DISCOVER=0` is set) | Set `CST_INSTALL_ROOT` to the folder that contains `AMD64` (for example `D:\Program Files\CST Studio Suite 2025`) |
| `diagnosis: root_missing` | `CST_INSTALL_ROOT` / `CST_DESIGN_ENVIRONMENT_EXE` points at a missing path | Correct the variable; check `cst_root_source` in the doctor output |
| `diagnosis: executable_missing` | Root exists but `AMD64\CST DESIGN ENVIRONMENT_AMD64.exe` is absent | Point the root at the actual installation; check `cst_exe` |
| `diagnosis: python_abi_mismatch` | This Python version has no matching `_cst_interface.cp3X-*.pyd` | Recreate the environment with one of `supported_python_versions`, or use a CST release that supports your Python |
| `diagnosis: import_failed` | `cst.interface` exists but fails to import | Read the `error` field; usually a missing DLL/PATH entry or a 32/64-bit mismatch — try `CST_INSTALL_ROOT` explicitly |
| Tool error `dependency_unavailable` | `cst.interface` / `cst.results` could not be imported when the tool ran | Same as above; `cst-cli doctor` shows the probe error |

`CST_DISCOVER=0` skips scanning; combine it with `CST_INSTALL_ROOT` to pin one install when
several CST versions are present. `CST_DESIGN_ENVIRONMENT_EXE` overrides only the
executable path and implies its grandparent as the install root.

## Finding the running session

| Symptom | Cause | Fix |
| --- | --- | --- |
| `no running CST Design Environment; pass launch=True to start one` | No Design Environment process is running | Start CST, or `cst-cli env launch` / `cst-cli env connect --launch` |
| `expected project is not open in CST: <path>; open projects: [...]` | The project is not open in the running Design Environment | `cst-cli project open --project-path <path>` or `cst-cli session attach --project-path <path>`; `project list` shows what is open |
| `expected project is not the sole open project; other open projects: [...]` | `project verify` found another open project | Close the other projects, or use a separate Design Environment |
| `could not connect to CST Design Environment pid <n>` | The process disappeared or belongs to another user/session | `cst-cli env list` for live PIDs; pass a valid `--pid` to `env connect` |

`cst-cli session status --project-path <path>` summarises processes, lock files, open
projects, connection state and whether the target project is open. `cst-cli env list`
lists Design Environments with their open projects.

## Locks and blocking dialogs

- **`.lok` files in the companion directory** — CST writes lock files while a project is
  open. `cst-cli project wait-unlocked --project-path <path> --timeout-seconds 60` polls
  until they disappear; `cst-cli session detach --project-path <path> --save` closes the
  project and waits by default (`--wait-unlock true`).
- **Modal dialogs stall automation** — dismiss currently visible dialogs with
  `cst-cli env dialogs dismiss` (returns titles and text), or run a background watcher:
  `cst-cli env dialogs watch --poll-interval-seconds 0.5`, then
  `cst-cli env dialogs stop` to stop it and retrieve the log. Dialog automation is
  Windows-only (`platform_supported: false` elsewhere).
- **Results reads while the project is open** — read-only result tools read a closed
  project from disk, and switch to the running CST instance automatically when the
  project is open there. If that fails as well, the error asks to close the project.
  Live-modeler result tools (`list fields`, `clear`, `export field/farfield/touchstone/voltage`,
  `get 2d`) require the project to be open in CST.

## Argument and output problems

- **Unknown arguments are rejected.** A misspelled key in `--args-json`, `--args-file`,
  `--args-stdin` or a batch step fails with `invalid_argument` and lists the unknown
  field under `error.details.errors`. Check the accepted key names with
  `cst-cli tool describe --tool <slug>` or `cst-cli <command> --help`.
- **Values starting with `-`** (for example `-L/2`) are parsed as options unless you use
  `--flag=value`: `--x-min=-L/2`.
- **Validation errors** come back as `invalid_argument` with per-field entries in
  `error.details.errors` (`field`, `message`, `type`); in text mode only the first problem
  is shown in the message.
- **Errors in text mode go to stderr**; stdout stays empty. In JSON modes both success and
  error envelopes go to stdout. Exit code is `1` for any error.
- **`CST_FORMAT` invalid** — only `text`, `json`, `json-pretty` are accepted; an invalid
  value fails with `invalid_argument` before the command runs. Empty values are ignored.
- **`batch` stopped early** — batches stop at the first failing step. The error message
  names the step and command; `error.details.steps` contains the successful steps and the
  failing step's error. Validate the file first with `batch --dry-run`.

## Offline help

`docs search`, `docs read`, `docs vba` and `vba objects` read the local CST Online Help
(`vba objects` / `docs vba` build the VBA object reference from it). If the topic path is
wrong or the help root is not found, `doctor` shows `help_dir_exists: false`; set
`CST_HELP_ROOT` to the `Online Help` directory of your CST installation.
