# Workflows

Recipes for common tasks. Every command below assumes CST is running with the target project
open (see [getting-started.md](getting-started.md#connect-to-cst)); replace
`D:/work/patch.cst` with your project path. For the complete parameter list of any command
use `cst-cli <command> --help` or see [reference.md](reference.md).

## Project lifecycle

```shell
cst-cli project create --project-path D:/work/patch.cst --project-type mws
cst-cli project open --project-path D:/work/patch.cst
cst-cli project info --project-path D:/work/patch.cst
cst-cli project list
cst-cli project tree --project-path D:/work/patch.cst        # optional --path "Components"
cst-cli project verify --project-path D:/work/patch.cst      # sole open project check

cst-cli project units --project-path D:/work/patch.cst --length mm --frequency GHz
cst-cli project frequency --project-path D:/work/patch.cst --f-min 1 --f-max 10
cst-cli project bounding-box --project-path D:/work/patch.cst --enabled true
cst-cli project postprocess --project-path D:/work/patch.cst --operation vswr --enabled true

cst-cli project save --project-path D:/work/patch.cst
cst-cli project save --project-path D:/work/patch.cst --output D:/work/patch_v2.cst
cst-cli project close --project-path D:/work/patch.cst --save
```

- `project create` accepts `--project-type` in `mws`, `ems`, `ps`, `mps`, `cs`, `pcbs`, `ds`.
- `project verify` fails unless the target is the only project open in the Design
  Environment — call it before batch writes if other projects might be open.
- `project wait-unlocked --project-path ...` waits for `.lok` files to disappear (for
  example after another CST process closed the project).
- `project rebuild-model --project-path ...` replays history after parameter changes without
  starting the solver (`--full-rebuild true` replays everything and drops results).
- `project capture-view --project-path ... --preset-name Isometric` saves a PNG and JSON
  metadata under `<project_dir>/exports/screenshots/`; `--preset-name
  Isometric,Front,Top` captures several views, `--mode inline` returns base64.

## Parameters

Dimensions across the geometry and port tools accept numbers **or CST parameter
expressions** (`L/2`, `-w/2`, `2*pi*r`). Quote values that start with `-` using
`--flag=value`.

```shell
cst-cli parameter set --project-path D:/work/patch.cst --name L --value 20
cst-cli parameter set --project-path D:/work/patch.cst --name W --value 12
cst-cli parameter set-batch --project-path D:/work/patch.cst \
  --names L --names W --names h --values 20 --values 12 --values 0.035
cst-cli parameter list --project-path D:/work/patch.cst
cst-cli parameter get --project-path D:/work/patch.cst --name L
cst-cli parameter delete --project-path D:/work/patch.cst --name h
```

`set-batch` writes all parameters in one `StoreParameters` history step, so dependent
expressions resolve together. After changing parameters that drive existing geometry, call
`project rebuild-model`.

## Geometry

```shell
# Primitives (all bounds accept parameter expressions)
cst-cli geometry create brick --project-path D:/work/patch.cst --name patch \
  --x-min=-L/2 --x-max=L/2 --y-min=-W/2 --y-max=W/2 --z-min 0 --z-max 0.035
cst-cli geometry create cylinder --project-path D:/work/patch.cst --name via \
  --axis z --outer-radius 0.5 --range-min 0 --range-max 1.6
cst-cli geometry create component --project-path D:/work/patch.cst --name feed

# 2D curve items on the active working plane (XY at z = 0 by default)
cst-cli geometry create line --project-path D:/work/patch.cst --name l1 --x1 0 --y1 0 --x2 10 --y2 0
cst-cli geometry create circle --project-path D:/work/patch.cst --name c1 --radius 2 --center-y 5
cst-cli geometry create edge-curve --project-path D:/work/patch.cst --name ec1 \
  --edges "component1:patch@0,0,0"
cst-cli geometry project --project-path D:/work/patch.cst --curves "Curves:l1" \
  --target-solid component1:box
cst-cli geometry thicken-sheet --project-path D:/work/patch.cst \
  --solid component1:sheet1 --thickness 1 --side centered
cst-cli geometry fillet --project-path D:/work/patch.cst --solid component1:box \
  --radius 1 --edges "component1:box@0,0,0"
cst-cli geometry chamfer --project-path D:/work/patch.cst --solid component1:box \
  --depth 0.5 --angle-deg 45 --face component1:box:1 --edges "component1:box@0,0,0"

# Picked-face extrude and rotate (the Pick commands are embedded in the history step;
# a face spec is 'component:solid:face_id' or 'component:solid@x,y,z' resolved at run time)
cst-cli geometry create extrude --project-path D:/work/patch.cst --name post \
  --faces component1:patch:1 --height 2
cst-cli geometry create rotate --project-path D:/work/patch.cst --name knob \
  --points "[[2,0],[3,0],[3,1],[2,1]]" --angle 90 --axis z
cst-cli geometry create rotate --project-path D:/work/patch.cst --name horn \
  --face component1:patch:1 --angle 180 --axis z --origin-x 0

# Inspect and validate
cst-cli geometry list --project-path D:/work/patch.cst --details true
cst-cli geometry validate --project-path D:/work/patch.cst --solid patch

# Booleans (solids are 'component:solid')
cst-cli geometry subtract --project-path D:/work/patch.cst \
  --target component1:patch --tool component1:via

# Transforms
cst-cli geometry transform translate --project-path D:/work/patch.cst \
  --solid component1:patch --dx 0 --dy 0 --dz 1.6 --copy true
cst-cli geometry transform rotate --project-path D:/work/patch.cst \
  --solid component1:patch --axis z --angle-deg 45

# Edits and exchange
cst-cli geometry rename --project-path D:/work/patch.cst --solid component1:patch --new-name component1:patch_top
cst-cli geometry set-color --project-path D:/work/patch.cst --solid component1:patch --color-r 1.0 --color-g 0.5 --color-b 0.0
cst-cli geometry delete --project-path D:/work/patch.cst --solid component1:via
cst-cli geometry export --project-path D:/work/patch.cst --file-format stp --output D:/work/patch.stp
cst-cli geometry import --project-path D:/work/patch.cst --file-format stp --file-path D:/work/in.stp
```

`geometry export` supports `stl`, `sat`, `stp`, `igs` and `nas`; OBJ is import-only. STL
export writes one solid, so pass `--solid component:solid`. `geometry import` accepts
`--name` (object name) for `stl`, `igs` and `obj`, and `--component` for `stl` only;
omit both for `stp`, `sat` and `dxf`.
`geometry create face --curve` takes one closed curve reference (`Curves:rect1` or
`container:item`).

The geometry group also covers cones, spheres, tori, elliptical cylinders, wires,
2D rectangles and polygons, analytical curves, faces, extrudes, lofts,
horns, unions/intersections/inserts, mirrors and scaling. See the `geometry` section of
[reference.md](reference.md). `geometry validate` rejects sheets, hybrid objects and solids
with zero volume; pass `--check-intersections true` to detect overlaps or cell overflow.

## Materials

```shell
cst-cli material list --source library                   # installed CST library
cst-cli material list --source bundled --type substrate  # bundled JSON database
cst-cli material list --source project --detail full --project-path D:/work/patch.cst
cst-cli material info --name FR-4 --source bundled

cst-cli material load --project-path D:/work/patch.cst --library-name "FR-4 (lossy)"
cst-cli material create --project-path D:/work/patch.cst --name substrate \
  --model basic --epsilon 4.4 --tan-d-e 0.02 --mu 1.0
cst-cli material assign --project-path D:/work/patch.cst \
  --solid component1:patch --material substrate
cst-cli material delete --project-path D:/work/patch.cst --name substrate
```

`material create --model` supports `basic`, `lossy_metal`, `anisotropic`, `debye`,
`lorentz`, `drude`, `ferrite`, `cole_cole` and `temp_dependent`; the relevant fields for
each model are listed in the `material create` reference. A `ferrite` takes
`applied_field_ka_m` along `applied_field_axis` (`x`, `y` or `z`, default `z`). The
bundled database lives in `src/cst_studio_cli/data/materials/` (`common_metals`,
`common_dielectrics`, `substrates`, `ferrites`) and works without a CST installation.

## Picking

The `pick` group inspects and edits the live CST selection list (edges, faces, points).
Picks are session state: they are not saved in the `.cst` project and are lost when CST
closes. Tools that need picks for history steps embed their own `Pick.*` commands;
`pick` is for discovery and inspection.

```shell
cst-cli pick resolve --project-path D:/work/patch.cst --type edge \
  --at "ground:ground@-32,0,-0.035"
cst-cli pick add --project-path D:/work/patch.cst --type face \
  --at "ground:ground@20,0,-0.035"
cst-cli pick add --project-path D:/work/patch.cst --type point --x 1 --y 2 --z 3
cst-cli pick add --project-path D:/work/patch.cst --type edge \
  --solid ground:ground --id 140 --vertex 90
cst-cli pick list --project-path D:/work/patch.cst
cst-cli pick clear --project-path D:/work/patch.cst
```

- `pick resolve` is read-only: it returns the nearest edge/face id at the point given as
  `--at "component:solid@x,y,z"` (a point that is not on the element still resolves to
  the nearest one).
- Coordinate picks use `Pick.PickEdgeFromPoint`/`PickFaceFromPoint` (global coordinates,
  parameter expressions allowed); id picks use `--solid` with `--id` (`PickEdgeFromId`,
  needs `--vertex`, the edge start vertex id) or `PickFaceFromId`. `pick add` returns the
  picked ids and warns when the nearest id at the coordinate differs from the picked one.
- Use `pick resolve` to find `component:solid:face_id` values for `geometry loft --faces`.

## Ports and boundaries

```shell
cst-cli port create waveguide --project-path D:/work/patch.cst --port-number 1 \
  --orientation zmin --x-min=-L/2 --x-max=L/2 --y-min=-W/2 --y-max=W/2 --z-min 0 --z-max 0
cst-cli port create discrete --project-path D:/work/patch.cst --port-number 2 \
  --x1 0 --y1 0 --z1 0 --x2 0 --y2 0 --z2 1.6
# discrete face port between two edges (edge spec: component:solid@x,y,z, a point on the edge)
cst-cli port create discrete-face --project-path D:/work/patch.cst --port-number 3 \
  --port-type s_parameter --impedance 50 \
  --edge1 "component1:strip@0,0,0" --edge2 "component1:strip@1,0,0"
cst-cli port list --project-path D:/work/patch.cst
cst-cli port delete --project-path D:/work/patch.cst --port-number 2

cst-cli boundary conditions --project-path D:/work/patch.cst \
  --x-min electric --x-max electric --y-min electric --y-max electric \
  --z-min electric --z-max expanded_open
cst-cli boundary space --project-path D:/work/patch.cst \
  --x-min-space 10 --x-max-space 10 --y-min-space 10 --y-max-space 10 --z-min-space 10 --z-max-space 20
cst-cli boundary symmetry --project-path D:/work/patch.cst --x-plane electric
cst-cli boundary unit-cell --project-path D:/work/patch.cst --fit-to-bounding-box true --with-floquet true
cst-cli boundary periodic --project-path D:/work/patch.cst --phase-x-deg 0 --phase-y-deg 0
```

Boundary type choices for each face: `electric`, `magnetic`, `tangential`, `normal`, `open`,
`expanded_open`, `periodic`, `conducting_wall`, `unit_cell`. Symmetries: `none`, `electric`,
`magnetic`. Ports also cover lumped RLC elements, plane-wave excitation and Floquet
ports (`port create ...`).

## Mesh

```shell
cst-cli mesh type --project-path D:/work/patch.cst --mesh-type tetrahedral
cst-cli mesh density --project-path D:/work/patch.cst \
  --steps-per-wave-near 10 --steps-per-wave-far 5
cst-cli mesh adaptive --project-path D:/work/patch.cst --enabled true --max-passes 6 --threshold 0.01
cst-cli mesh refinement --project-path D:/work/patch.cst --solid component1:patch --refinement-factor 2
cst-cli mesh info --project-path D:/work/patch.cst
cst-cli mesh quality --project-path D:/work/patch.cst
```

Other mesh commands: `mesh pml`, `mesh min-step`, `mesh fpbavoid`, `mesh fixpoint`,
`mesh group`.

`mesh pml --reflection-level-db -30` takes the level in dB and converts it to CST 2025's
`Boundary.Reflection` amplitude factor `10^(dB/20)`.

## Solver, monitors and simulation

```shell
cst-cli solver type --project-path D:/work/patch.cst --solver-type "HF Time Domain"
cst-cli solver td --project-path D:/work/patch.cst --accuracy -40 --stimulation-port 1
cst-cli solver fd --project-path D:/work/patch.cst --f-max 12 --sweep-type interpolated
cst-cli solver acceleration --project-path D:/work/patch.cst \
  --use-parallelization true --max-cpu-devices 4 --max-gpus 1
cst-cli solver info --project-path D:/work/patch.cst

cst-cli monitor create farfield --project-path D:/work/patch.cst --f-min 2 --f-max 6
cst-cli monitor create field --project-path D:/work/patch.cst --quantity E --f-min 2 --f-max 6
cst-cli monitor list --project-path D:/work/patch.cst
cst-cli monitor probe set --project-path D:/work/patch.cst --field-type E --x 0 --y 0 --z 1

cst-cli simulation start --project-path D:/work/patch.cst
cst-cli simulation status --project-path D:/work/patch.cst
cst-cli simulation status --project-path D:/work/patch.cst --details
cst-cli simulation wait --project-path D:/work/patch.cst --timeout-seconds 600
cst-cli simulation pause --project-path D:/work/patch.cst
cst-cli simulation resume --project-path D:/work/patch.cst
cst-cli simulation stop --project-path D:/work/patch.cst
```

`simulation start` returns immediately; `simulation wait` polls until the solver finishes
or the timeout expires. `simulation status --details` adds `phase`
(`started`/`adaptive_meshing`/`frequency_sweep`/`postprocessing`/`finished`/`error`/
`unknown`), `adaptive` (`pass`, `mesh_cells`, `delta_s`), `progress` (`calculation`,
`total`, `frequency_ghz`) and `last_log_line`, parsed from `<project>/Result/Model.log`;
it reports the last logged phase, so combine it with `running`. Solver configuration is
also available per solver type:
`solver eigenmode`, `solver eigenmode-advanced`, `solver ie`, `solver ie-advanced`,
`solver multilayer`, `solver options`, `solver fd`, `solver td`.

## Results

The result group has five commands: `result list` (discover), `result get` (read as
JSON), `result export` (CST ASCII / far-field-source / Touchstone files), `result runs`
(run IDs and parameter combinations) and `result clear` (delete results).

1D results (`1D Results\...`) are read from the project file; when the project is open in
CST they are read through the running instance automatically. 2D/3D field nodes,
far-field monitors and the live half of `result list` go through the running CST
instance (its result tree and ASCIIExport), so they require the project to be open in
CST.

```shell
# Discover: 1D items from the project file + field/far-field nodes from the live tree
cst-cli result list --project-path D:/work/patch.cst
cst-cli result list --project-path D:/work/patch.cst --result-path "1D Results\S-Parameters"
cst-cli result list --project-path D:/work/patch.cst --type farfield

# Read: the type is picked from the path branch
cst-cli result get --project-path D:/work/patch.cst \
  --result-path "1D Results\S-Parameters\S1,1" --output D:/work/s11.json
cst-cli result get --project-path D:/work/patch.cst \
  --result-path "Farfields\farfield (f=4.2) [1]" --quantity realized_gain --output D:/work/ff_4p2.json
cst-cli result get --project-path D:/work/patch.cst \
  --result-path "2D/3D Results\E-Field\e-field (f=5) [1]"

# Export through CST's exporters (project must be open in CST)
cst-cli result export --project-path D:/work/patch.cst \
  --result-path "Farfields\farfield (f=4.2) [1]" --quantity realized_gain --output D:/work/ff.csv
cst-cli result export --project-path D:/work/patch.cst \
  --result-path "2D/3D Results\E-Field\e-field (f=5) [1]" --file-format ascii --output D:/work/e.txt
cst-cli result export --project-path D:/work/patch.cst \
  --file-format touchstone --output D:/work/patch.s2p --impedance 50 --num-samples 401

# Runs, parameters and cleanup
cst-cli result runs --project-path D:/work/patch.cst
cst-cli result runs --project-path D:/work/patch.cst --run-id 1
cst-cli result clear --project-path D:/work/patch.cst
```

`result get --output` writes the same `{"status": "success", "data": {...}}` document the
CLI prints. On a 1D curve it returns `xdata`/`ydata`; on a 2D/3D field node it returns
numeric `rows`; on a far-field monitor it returns `columns`, `theta_deg`, `phi_deg` and
`rows`. Exact tree paths come from `result list`. A relative `--output` path (on
`result get` and `result export` alike) is resolved against the project directory, the
folder that contains the `.cst` file.

## Design Studio (ds)

`project create --project-type ds` creates a schematic project; the `ds` group adds
blocks, wires nets, configures sweeps, runs the circuit and exports Touchstone. Every
`ds` write runs an immediate schematic VBA macro (`schematic.execute_vba_code`); for
anything the structured commands do not cover use `vba execute --target ds`.

```shell
cst-cli project create --project-path D:/work/filter.cst --project-type ds

# Blocks: resistor/capacitor/inductor/diode/ground/external port
cst-cli ds create resistor --project-path D:/work/filter.cst --name R1 --resistance 50
cst-cli ds create capacitor --project-path D:/work/filter.cst --name C1 --capacitance 1.5
cst-cli ds create port --project-path D:/work/filter.cst --name P1 --label in
# External ports are a separate CST component type ("Externalport"); R, L, C, grounds and
# subcircuit blocks use "Block".
cst-cli ds connect --project-path D:/work/filter.cst \
  --endpoints '[{"component_type":"Externalport","name":"P1","port_index":0},{"component_type":"Block","name":"R1","port_index":0}]' \
  --net in

# Import an S-parameter file as a Touchstone block, then wire it with ds connect
cst-cli ds insert-block --project-path D:/work/filter.cst \
  --name B1 --type touchstone --input D:/work/amp.s2p

# Sweeps: S-parameter frequency sweep task and parameter sweep task
cst-cli ds sweep freq --project-path D:/work/filter.cst \
  --task SPara1 --f-min 0.1 --f-max 6 --samples 201
cst-cli ds sweep param --project-path D:/work/filter.cst \
  --task PowerSweep1 --parameter input_power_dbm --points "[-20,-10,0,10]"

# Run the task (or update all schematic results) and export S-parameters to Touchstone
cst-cli ds simulate --project-path D:/work/filter.cst --task SPara1
cst-cli result list --project-path D:/work/filter.cst --module-type schematic
cst-cli ds export-touchstone --project-path D:/work/filter.cst \
  --result-path "Tasks\SPara1\S-Parameters" --output D:/work/exports/s2p --impedance 50
```

`ds insert-block --relative-path true` stores `--input` untouched relative to the project;
otherwise the file must exist and its absolute path is stored. Reading schematic results 
uses the `result` commands with `--module-type schematic` (`result runs`, `result get --run-id`).

## Parameter sweeps and the optimizer

Parameter sweeps are configured through `simulation sweep set`, which sets one parameter with 
`--name --start --stop --steps`; `--simulation-type` defaults to the active HF solver. 
`simulation sweep start` launches the sweep and returns while CST continues solving, and each 
sample is stored as its own run id, which can be read with `result runs` and `result get --run-id`.

`simulation optimize set` configures parameter bounds, goals (`minimize`, `maximize`, or
`target` on a result tree path), and optional constraints. `simulation optimize start` launches 
the optimization with the same results guard, refusing a project with existing results unless 
`--clear-results true` is specified, so poll with `simulation wait` and read each run by id. 
`--method` selects the algorithm and its budget.

| `--method` | Budget options |
| --- | --- |
| `trust-region`, `nelder-mead`, `cmaes` | `--max-evaluations` (default 100) |
| `genetic`, `particle-swarm` | `--max-iterations`, `--population-size` (genetic requires a multiple of 4); plus `--use-interpolation`, `--initial-distribution` |
| `quasi-newton` | `--anchors` (default 5), `--passes` (1-10, default 1) |
| `powell` | `--accuracy` (default 0.01) |

```shell
cst-cli simulation optimize set --project-path D:/work/patch.cst \
  --parameters '[{"name":"L","min":8,"max":12},{"name":"W","min":4,"max":8}]' \
  --goals '[{"result_path":"1D Results\\S-Parameters\\S1,1","type":"minimize"}]' \
  --method cmaes --max-evaluations 100
cst-cli simulation optimize start --project-path D:/work/patch.cst
cst-cli simulation wait --project-path D:/work/patch.cst --timeout-seconds 3600
```

## Batch pipeline

A JSON batch runs several tools sequentially in one process and stops at the first failure.
Validate the file first with `--dry-run`:

```json
{
  "steps": [
    {"tool": "project units", "args": {"project_path": "D:/work/patch.cst", "length": "mm", "frequency": "GHz"}},
    {"tool": "project frequency", "args": {"project_path": "D:/work/patch.cst", "f_min": 1, "f_max": 10}},
    {"tool": "parameter set-batch", "args": {"project_path": "D:/work/patch.cst", "names": ["L", "W"], "values": [20, 12]}},
    {"tool": "geometry create brick", "args": {
      "project_path": "D:/work/patch.cst", "name": "patch",
      "x_min": "-L/2", "x_max": "L/2", "y_min": "-W/2", "y_max": "W/2", "z_min": 0, "z_max": 0.035
    }}
  ]
}
```

```shell
cst-cli batch --file-path D:/work/steps.json --dry-run
cst-cli batch --file-path D:/work/steps.json --json
```

Every batch that targets an existing project first archives it under
`<project_dir>/backups/<project_name>/` with label `pre-batch`; the archive path is in
`data.backups`. Restore it after a bad run (see [Project backup](#project-backup)):

```shell
cst-cli project backup restore --project-path D:/work/patch.cst \
  --backup-path D:/work/backups/patch/<stamp>-pre-batch.zip --force
```

Pass `--no-backup` to skip the automatic pre-batch backup.

See [cli.md](cli.md#batch-files) for the response shape and failure semantics.

## Project backup

Take a manual checkpoint before a risky edit, or roll back to an archive:

```shell
cst-cli project backup create --project-path D:/work/patch.cst --label before-layout
cst-cli project backup restore --project-path D:/work/patch.cst \
  --backup-path D:/work/backups/patch/<stamp>-before-layout.zip --force
cst-cli project backup restore --backup-path D:/work/backups/patch/<stamp>-pre-batch.zip \
  --project-path D:/work/restored.cst
```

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

## Scripting with the `python` tool

`cst-cli python` executes Python inside the CLI process with CST's Python packages on the
import path (`cst.interface`, `cst.results`) and returns `result`, captured `stdout`/`stderr`,
`cst_imports_enabled` and any non-callable variables as JSON:

```shell
cst-cli python --code '
import cst.results
prj = cst.results.ProjectFile(r"D:/work/patch.cst", allow_interactive=False)
result = {"sheets": len(prj.get_all_result_ids())}
'
cst-cli python --project-path D:/work/patch.cst --code '
result = {"filename": str(project.filename()) if hasattr(project, "filename") else None}
'
```

When `--project-path` is given (or the project is already open) the attached project is
available as `project`/`prj`, with `model3d` and `executor` exposed as well. Exceptions in
user code are reported as `execution_failed`.

## Offline help and raw VBA

```shell
cst-cli docs search "waveguide port"           # offline full-text search of CST help
cst-cli docs read "VBA/..." --max-chars 8000   # use a topic path returned by docs search
cst-cli docs vba Boundary                      # VBA object reference from local help
cst-cli vba objects                            # list VBA objects from local help
cst-cli vba execute --project-path D:/work/patch.cst --code 'MsgBox "hello"'
cst-cli vba add-history --project-path D:/work/patch.cst --code '...'
```

`vba execute` and `vba add-history` run the VBA safety check by default
(`--validate false` disables it). Add `-v` to any command to print the generated VBA block
to stderr before it runs. `docs vba` and `vba objects` are built from the installed CST
Online Help, the same help root used by `docs search`/`docs read` (`CST_HELP_ROOT`
overrides the location); if the Online Help is missing they fail with a clear error.
