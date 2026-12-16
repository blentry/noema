# Execution Drivers

A `run` step declares `effect`, `driver` and explicit `inputs`. The driver stages its declared files, executes the selected program and records the result, artifacts, logs and environment. Source files and resources are pinned by the component's asset digests.

## Python

```json
{
  "id": "calculate",
  "op": "run",
  "effect": "pure",
  "driver": {
    "kind": "python",
    "source": "run.py",
    "function": "run",
    "parameters": {"precision": 8},
    "resources": {"data/reference.csv": "resources/reference.csv"},
    "modules": {"helpers.py": "helpers.py"}
  },
  "inputs": {"request": {"input": "request"}}
}
```

The function receives `inputs` and `parameters`. Its native result is preserved. Byte results become content-addressed artifacts. `entry_file` can specify a staged source path when imports or resource lookup depend on a particular directory structure.

`runtime` selects an absolute interpreter or a named `profile:NAME`. Optional `python_version` and `packages` requirements are checked before importing the program. Package requirements map distribution names to exact versions. Modules and resources map staged relative paths to package files or artifact references.

## Commands

```json
{
  "id": "solve",
  "op": "run",
  "effect": "pure",
  "driver": {
    "kind": "command",
    "argv": ["/usr/bin/python3", "solve.py"],
    "resources": {"solve.py": "solve.py"},
    "outputs": {"report": {"path": "out.json", "format": "json"}}
  },
  "inputs": {"request": {"input": "request"}}
}
```

The command receives staged `inputs.json` and `parameters.json`. Top-level artifact inputs are also staged by input name. Output formats are `json`, `text` and `binary`. A command's successful exit is operational evidence. Claims require their declared checks.

Declare `env` for explicit environment settings. Native `tools` map environment-variable names to executable candidates. `options` map parameter names to those tools. Runtime records include the resolved executable and applicable options, so a change in executable or environment can invalidate reuse.

## CWL

A CWL driver declares `kind="cwl"`, a local `main` file and the resources required by that workflow. CWL runs through `cwltool` using local files. A file input can use an artifact reference or a CWL File object with `class`, `artifact` and `basename`. Returned files become artifacts.

The CWL process implements one declared run step. Its output still needs to satisfy the surrounding component's output contracts and scoped claims.

## Artifacts and Runtime Setup

Only an explicit artifact object denotes bytes supplied through an input.

```json
{"artifact": "sha256:0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"}
```

The digest above illustrates the shape. Use the actual reference returned by the ledger. A plain string remains a string. Artifact reads verify content before use.

Configure project runtime profiles through `operate` with `operation="configure_runtime"`. Profiles live in `.noema/runtimes.json`. A profile selects an installed interpreter and its declared identity. Native solvers and their data remain explicit dependencies of the component that uses them.

Set `effect="pure"` only for computations fully determined by their declared inputs and implementation environment. Use `read` for current environmental observations and `external` for state-changing actions. `fresh=true` disables reuse of a pure step for that run.
