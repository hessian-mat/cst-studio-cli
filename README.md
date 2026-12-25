# cst-studio-cli

[![PyPI version](https://img.shields.io/pypi/v/cst-studio-cli.svg)](https://pypi.org/project/cst-studio-cli/)
[![Python versions](https://img.shields.io/pypi/pyversions/cst-studio-cli.svg)](https://pypi.org/project/cst-studio-cli/)
[![License: AGPL v3](https://img.shields.io/badge/license-AGPL--3.0--or--later-blue.svg)](https://github.com/hessian-mat/cst-studio-cli/blob/main/LICENSE)
[![CI](https://github.com/hessian-mat/cst-studio-cli/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/hessian-mat/cst-studio-cli/actions/workflows/ci.yml)
[![codecov](https://codecov.io/gh/hessian-mat/cst-studio-cli/graph/badge.svg?token=ZW3QWO2SKD)](https://codecov.io/gh/hessian-mat/cst-studio-cli)
[![Codacy Badge](https://app.codacy.com/project/badge/Grade/f5abe7e788994ab184d53e74a7acc2d0)](https://app.codacy.com/gh/hessian-mat/cst-studio-cli/dashboard?utm_source=gh&utm_medium=referral&utm_content=&utm_campaign=Badge_grade)

A command-line interface for driving [CST Studio Suite](https://www.3ds.com/products/simulia/cst-studio-suite) — project lifecycle, geometry,
materials, ports, boundaries, mesh, solvers, monitors, simulation runs, and result export.

> **Not affiliated with CST Studio Suite:** this is an independent, community-built project. It is not affiliated with, endorsed by, or sponsored by Dassault Systèmes or the CST Studio Suite team. "CST Studio Suite" is a registered trademark of its owner.

> **AI agents:** read [doc/for-agents.md](https://github.com/hessian-mat/cst-studio-cli/blob/main/doc/for-agents.md) first. It covers whether this machine can run CST, setup, the bundled agent skill, the output and where the workflow rules live.

## Requirements

- Windows with a CST Studio Suite installation (the Design Environment executable and its
  `python_cst_libraries`). The project is tested on CST Studio Suite 2025.
- Python 3.10–3.12, matching a `_cst_interface.cp3X` build shipped by your CST version.
  `cst-cli doctor` reports which Python versions your CST installation supports.

## Installation

```shell
uv tool install cst-studio-cli    # or pip install cst-studio-cli
```

For development:

```shell
git clone https://github.com/hessian-mat/cst-studio-cli.git cst-studio-cli
cd cst-studio-cli
uv sync --extra dev    # or pip install -e ".[dev]"
```

Verify the installation and CST discovery:

```shell
cst-cli doctor
cst-cli doctor --format json-pretty
```

`doctor` checks the CST install root, the Design Environment executable, Python ABI
compatibility with CST's libraries, `cst.interface` / `cst.results` imports, the local
help directory, and the materials library. If discovery fails, set `CST_INSTALL_ROOT` (see
[doc/troubleshooting.md](https://github.com/hessian-mat/cst-studio-cli/blob/main/doc/troubleshooting.md)).

## Quick start

```shell
# Start a Design Environment if CST is not already running
cst-cli env launch

# Create a project and set units / frequency range
cst-cli project create --project-path D:/work/patch.cst --project-type mws
cst-cli project units --project-path D:/work/patch.cst --length mm --frequency GHz
cst-cli project frequency --project-path D:/work/patch.cst --f-min 1 --f-max 10

# Validate a call without touching CST
cst-cli geometry create brick --project-path D:/work/patch.cst --name patch \
  --x-min 0 --x-max 20 --y-min 0 --y-max 20 --z-min 0 --z-max 0.035 --dry-run

# Inspect the tool catalog
cst-cli tool list
cst-cli tool describe --tool geometry-create-brick
cst-cli geometry create brick --help

# Optional: shell completion (bash, zsh, fish, powershell)
eval "$(cst-cli completion bash)"
```

Every invocation returns one JSON document, displayed as text by default. Format 
with `-f/--format text|json|json-pretty`, `--json`, or `CST_FORMAT`:

```json
{"status": "success", "data": {...}}
```

```json
{"status": "error", "error": {"type": "invalid_argument", "message": "..."}}
```

Exit code is `0` for success and `1` for an error. Arguments can be passed as direct flags,
`--args-json <object>`, `--args-file <path>`, or `--args-stdin`; add `--dry-run` to validate
a call without invoking the tool.

## Documentation

| Document | Contents |
| --- | --- |
| [doc/for-agents.md](https://github.com/hessian-mat/cst-studio-cli/blob/main/doc/for-agents.md) | Entry point for AI agents: environment check, bundled agent skill, output contract, pointers to the skill and its rules |
| [doc/getting-started.md](https://github.com/hessian-mat/cst-studio-cli/blob/main/doc/getting-started.md) | Requirements, installation, `doctor`, connecting to CST |
| [doc/cli.md](https://github.com/hessian-mat/cst-studio-cli/blob/main/doc/cli.md) | Output formats, argument sources, types, dry-run, batch, errors, environment variables |
| [doc/workflows.md](https://github.com/hessian-mat/cst-studio-cli/blob/main/doc/workflows.md) | End-to-end recipes per area: modeling, simulation, results, scripting |
| [doc/reference.md](https://github.com/hessian-mat/cst-studio-cli/blob/main/doc/reference.md) | Generated reference for all 149 tools across 20 groups and their parameters |
| [doc/troubleshooting.md](https://github.com/hessian-mat/cst-studio-cli/blob/main/doc/troubleshooting.md) | Diagnosing discovery, ABI, locking, dialog and argument problems |

## Licensing

AGPL-3.0-or-later — see [LICENSE](LICENSE).

## Acknowledgements

This project was inspired by and references the following open-source projects:

- [RFingAdam/mcp-cst-studio](https://github.com/RFingAdam/mcp-cst-studio)
- [bbl21/cst-runtime-cli](https://github.com/bbl21/cst-runtime-cli)
