# Local Interfaces

The CLI commands and MCP tools use the same five names. Every project operation uses an explicit local `project_root`. The core can run with inline definitions and local files. Libraries add discoverable candidates.

| Command or tool | Use |
| --- | --- |
| `open_project` | Read recent runs and configure `libraries`, `workspace` or project guidance. |
| `discover` | Page compact candidates and workspace leads using text, aliases, concepts or relations. |
| `advance` | Start, resume or revise a selected process. |
| `inspect` | Read a selected `component`, a `run` or an `operation` schema. |
| `operate` | Define, qualify, publish, extract, deliver, exchange bundles, configure runtimes, inspect or select leads, and recheck evidence. |

## Project and Discovery

Point `project_root` at an existing engineering directory. `open_project` records its configuration under `.noema/project.json`. Set `libraries` to an array of local library paths. `enabled=true` adds project guidance in `AGENTS.md` and indexes that project's run reports as workspace leads. Setting it to false removes its guidance and derived leads while preserving the original records. `workspace` selects the directory used for lead discovery and shared physical state.

`discover` filters by `query`, `concept` or `relation` and accepts `offset=0` and `limit=20` by default. The offset must be nonnegative and the limit an integer from 1 through 100. Its `components` and `leads` arrays contain compact items. Pagination metadata is under `pages.components` and `pages.leads`, each with `offset`, `limit`, `total` and `next_offset`. `selection_required=true` keeps selection explicit. Candidates have deterministic ordering. Summaries include identity, revision, title, scope, aliases, port names and concepts, and claim summaries. Optional `metadata.aliases` is an array of nonempty multilingual search terms. It leaves scientific contracts unchanged.

Each item's `match` records the normalized `query`, contributing descriptor `fields`, `rank` and any exact `concept` or `relation` filters. These explain retrieval and ordering. They establish no scientific suitability or adopted type relationship.

Review the selected full definition through `inspect(component=ref, libraries=[...])`. This verifies the selected definition and declared assets and returns its typed IR. Component, run and operation inspection are mutually exclusive. Use an absolute path when choosing an authored component outside the server's working directory.

With `root` as the engineering directory and `library` as a local library path, discover a page and inspect the candidate explicitly selected as `chosen`.

```python
from noema import api

page = api.discover(root, libraries=[library], query="longitudinal", offset=0, limit=10)
next_offset = page["pages"]["components"]["next_offset"]
selected = api.inspect(
    root, component={"id": chosen["id"], "revision": chosen["revision"]},
    libraries=[library],
)
definition = selected["definition"]
typed_program = selected["program"]
assets = selected["assets"]
```

Here `api` is `noema.api`. Component inspection returns `component={id, revision}`, `definition`, `assets` and `program`, containing the typed IR.

## Advance

`action` is `start`, `resume` or `revise`. `mode` is `preview` or `run`. A start supplies a fixed `component` reference, an authored component path or an inline `definition`, plus `inputs` and relevant `sources`. A resume identifies its `run` and supplies typed `answers`. A revision identifies its `run` or `base` and supplies `change` or a replacement `definition`.

Keep one request key for an exact retry. Use a new key when submitting a changed payload. The [ledger](execution-and-recovery.md) records the selected process and its recovery state.

`detail=False` is the default compact display. Each `outputs[name]` contains a JSON Pointer under `/run/detail/outputs/`, with the name escaped as a pointer token. Numbers, booleans, nulls and short strings also include their exact `value`. Larger values have a pointer, with no silently truncated value. Judgment summaries carry pointers under `/run/detail/judgments/`.

Use `inspect(run=..., pointer=...)` to read a pointed value or `detail=True` to return the full canonical result. `detail` is excluded from the idempotency digest. Changing only this display option with the same request key returns the same execution.

Preview follows runtime binding and control semantics without scientific execution or changes to answers, caches or material state. It separates missing inputs and choices from deferred computed results and errors. Inputs are consumed only when needed on the selected branch. Explicit invalid values are errors. Python `None` and JSON `null` are supplied values subject to the declared schema.

A preview returns `status="preview"`, `executed=false`, supplied `inputs`, `unresolved`, `deferred` and traversed `calls`. Unresolved entries describe missing inputs or method choices and their contracts. Deferred entries identify actions, questions, iterations or branches that require computed information. A future branch selected by a computed result remains deferred. Known incompatible child values raise the same contract error as execution. Preview writes no answers, result cache, artifact blobs or material reservations. Opening the project can initialize local metadata.

## Start and Revise

With `component.json`, `peak.py` and `check.py` from the [complete example](processes.md) in the current directory, the Python API can preview, run and revise the same process.

```python
from pathlib import Path
from noema import api

root = str(Path.cwd())
component = str(Path(root) / "component.json")
api.open_project(root)

preview = api.advance(
    root, request="peak-preview", component=component,
    inputs={"samples": [1, -3, 2], "limit": 5}, mode="preview", detail=True,
)
first = api.advance(
    root, request="peak-first", component=component,
    inputs={"samples": [1, -3, 2], "limit": 5}, detail=True,
)
revised = api.advance(
    root, request="peak-lower-limit", action="revise",
    run=first["run"], change={"limit": 2}, detail=True,
)
record = api.inspect(root, run=revised["run"])
```

The peak remains 3. The first comparison passes and the revised comparison fails. The unchanged pure calculation is eligible for reuse. Read the returned work and events to confirm what actually ran. `change={"inputs":{"limit":2}}` is also an explicit input amendment.

An exact retry can request a compact display and follow its output pointer without starting new work.

```python
compact = api.advance(
    root, request="peak-first", component=component,
    inputs={"samples": [1, -3, 2], "limit": 5}, detail=False,
)
peak = api.inspect(root, run=compact["run"], pointer=compact["outputs"]["peak"]["pointer"])
```

For an inline process, supply `definition` instead of `component`. Changing code, a previously selected method or process structure uses a revised definition and a new request. Resume preserves the process and inputs while allowing selection within a declared typed method slot.

`sources` is indexed by input name and records the provenance declarations supplied by the caller. The executor retains those declarations and their `conditions`. Direct input values and source labels do not authenticate a measurement or establish an independent observation. Partially answered observations retain their unresolved conditions. Bind source-checking work and its evidence explicitly when the conclusion depends on that provenance.

For a local file input, use `{"file":"samples.json","encoding":"json"}` to read a JSON value, or `{"file":"measurements.bin"}` to store and supply its bytes as an artifact. Paths are resolved against `project_root`. A run pins the bytes it uses.

## Append to a Run

Here `recorded` is the result of the first `advance` call. `check` and `claim` are the new step and claim declarations.

```python
extended = api.advance(
    root, request="add-check", action="revise", base=recorded["run"],
    change={"append": {"process": [check], "claims": [claim]}},
)
```

`change.append` accepts named `inputs`, `materials`, `dependencies`, `outputs` and `delivery` entries, plus `process`, `claims` and `cases` arrays. Declare new input ports in `change.append.inputs` and supply their values in `change.inputs`. Use fresh names and IDs. To replace an existing declaration, revise with a complete `definition` and omit `append`.

## Resume a Question

A waiting run returns typed questions. Answer the actual ID returned for that run. For the policy question in the process guide, the answer value can be `"factory"`.

```python
question = waiting["questions"][0]
continued = api.advance(
    root, request="policy-answer", action="resume", run=waiting["run"],
    answers=[{
        "question": question["id"],
        "value": "factory",
        "source": "urn:example:author",
        "basis": "Use the factory calibration policy for this bench run",
        "conditions": [],
    }],
)
```

Here `waiting` is the result of a run paused at that question. An answer for another run is rejected. When the value is unavailable, supply `unable` with the reason in place of `value`. Both forms require `source` and `basis`. `limits` supplies finite `depth`, `steps`, `calls` and `timeout` bounds. `simulation` marks the execution mode.

A typed method question accepts `value={"component":ref}` with optional `mapping={"inputs":{slot:offered},"outputs":{slot:offered}}`. Identity completion must produce total bijections with compatible port contracts. Pure preflight checks the candidate and mapping before accepting the answer. Rejection leaves the original question pending. Success records `method_selected`, extends the pinned Program snapshot and continues the same run. Mappings do not infer unit or protocol conversions. Use `revise` for a process beyond the declared slot contract. See [method selection](processes.md#questions-and-choices).

## CLI and Inspection

The CLI uses the same operation names. Read arguments from standard input or a file with `--json`. Run this from the directory holding the example definition and source files.

```bash
noema advance --project-root "$PWD" <<'JSON'
{
  "request": "peak-cli",
  "action": "start",
  "component": "component.json",
  "inputs": {"samples": [1, -3, 2], "limit": 5},
  "mode": "run"
}
JSON
```

`inspect` with a component returns the selected full definition, typed IR and declared assets. It accepts explicit `libraries` for resolution. With a run, it returns `run`, `events`, `artifacts`, `questions` and `judgments`. Select a value using `pointer`, or page an array with `pointer`, `offset` and `limit`. For example, `pointer="/events", offset=0, limit=20` returns an event page with `next_offset`.

`current=true` reassesses the recorded evidence and material integrity without executing components or checkers. Its `current` object contains `then`, `now`, `changes`, `integrity`, `reexecuted=false` and `material_integrity`. The original findings are preserved and a `judgment_rechecked` event is appended. Call `inspect` with `operation="qualify"` to read that operation's argument schema without a run ID. Schema inspection cannot be combined with run inspection or paging.

## Specialist Operations

| `operation` | Purpose |
| --- | --- |
| `define` | Validate and fix a component definition. |
| `qualify` | Execute declared cases and report their evidence. |
| `publish` | Install a fixed component in a local library. |
| `extract` | Produce a reusable definition with explicit open positions. |
| `deliver` | Export a declared implementation group and licenses. |
| `export_bundle` | Export components, pinned dependencies and selected run records. |
| `import_bundle` | Verify and import a component bundle. |
| `material` | Read the bytes identified by `ref`, optionally with `encoding="json"`. |
| `configure_runtime` | Set a project's named runtime profile. |
| `inspect_lead` | Read and verify a selected lead's metadata and original record using `id`. |
| `select_lead` | Record `id`, `purpose` and `reason`, then take the selected materials or method. |
| `impact` | Find exact references to `identity` in explicitly connected project records, with optional `projects`, `offset` and `limit`. |
| `withdraw` | Append a workspace withdrawal for `identity` with a required `reason`. |
| `restore` | Restore a withdrawal by `withdrawal_id`, appending a separate reasoned event. |
| `withdrawals` | Read withdrawal records and their event history, optionally filtering with `active_only`. |
| `delivery_records` | Read this project's immutable records of Noema-delivered files. |
| `recheck` | Reassess recorded evidence for `run`, with optional `additional` citations and `withdrawn` identities. |

`operate` takes the operation name and its `arguments`. Keep `project_root` at the outer request level.

```json
{
  "project_root": "/absolute/path/to/project",
  "operation": "configure_runtime",
  "arguments": {"profile": "analysis", "python": "/absolute/path/to/venv/bin/python"}
}
```

A Python driver selects this profile with `runtime="profile:analysis"`. `qualify` takes `arguments.component` as a component reference. `extract` takes `arguments.run`, `invocation="root"` by default, and explicit `open_inputs` or `open_methods` as needed. Use an actual completed nested frame path to extract that invocation. `open_methods` accepts exact local method paths, including nested call paths. Numeric positions are invalid. Extraction recursively pins its dynamic choices and sources. Opening an input removes both its default and default source. Inspect the operation contract when choosing its arguments.

## Select a Workspace Lead

Use a lead's actual `id` from `discover(...)["leads"]`. `inspect_lead` returns `metadata` and `record`, checking the recorded source digest. `select_lead` requires a purpose and a nonempty reason. In this example, `chosen_lead` is the metadata item you explicitly selected and `root` is the receiving engineering directory.

```python
details = api.operate(
    root, operation="inspect_lead", arguments={"id": chosen_lead["id"]},
)
selection = api.operate(
    root, operation="select_lead",
    arguments={
        "id": chosen_lead["id"],
        "purpose": "method",
        "reason": "Recompute with the selected method on this project's inputs",
    },
)
```

| `purpose` | Selected material and role |
| --- | --- |
| `reference` | Pinned source records and materials for examination. |
| `method` | The pinned component and dependency closure, added as a receiving project library for new execution. `transferred_runs` is zero. |
| `evidence` | Pinned source records and materials for explicit applicability assessment. |

Selections record `source_project`, `source_run`, `source_record` and `active_evidence=false`. Reference and evidence selections also return `applicable_as_new_evidence=false`. A source label, selection reason or transferred result establishes no receiving claim on its own. New execution or explicit evidence reassessment must establish the applicable proposition, contracts, sources, conditions and simulation mode.

## Recheck Recorded Evidence

```python
review = api.operate(
    root, operation="recheck", arguments={"run": revised["run"]},
)
```

Here `revised` is the run result from the earlier example. Optional `additional` is an array of `{run, support}` citations. Each `support` is the `noema.evidence.support_identity` of a recorded judgment in the cited run. Optional `withdrawn` is an array of source, material or support identities to exclude. Reassessment rebuilds cited support from actual records, requires proposition and simulation-mode compatibility, and retains conflicts and unresolved conditions.

The result contains `then`, `now`, `changes`, `integrity` and `reexecuted=false`. It preserves the original findings and records a `judgment_rechecked` event. See the [evidence contract](evidence-and-assessment.md#current-reassessment) for its scope.

## Impact and Withdrawal

`impact` searches exact values and object keys in runs, events, frames, findings, answered questions, artifact records and delivery receipts from projects explicitly registered in the selected workspace. Run and delivery matches share one deterministic page and are distinguished by `kind`. Each match returns record names and JSON Pointers, with finding summaries for runs. Answer values and complete file maps are not copied into matches. Results identify candidate references only. The query does not decide whether a claim is invalid, inspect delivered file contents, execute a component, or modify project and workspace databases. Results use `offset` and `limit` from 1 through 100.

`withdraw` records an exact identity and reason in `.noema/workspace.sqlite3`. The record cannot be deleted or rewritten. `restore` appends a restoration reason and keeps the withdrawal history. The active set is shared only by projects explicitly connected to that workspace. `recheck` and `inspect(current=true)` include active workspace withdrawals automatically. New work that directly depends on an active withdrawn identity is rejected until restoration. Historical run findings remain unchanged. A current assessment can report affected support as unknown while the withdrawal is active.

```python
matches = api.operate(
    root, operation="impact",
    arguments={"identity": "urn:example:calibration:bench-4", "offset": 0, "limit": 20},
)
withdrawal = api.operate(
    root, operation="withdraw",
    arguments={"identity": "urn:example:calibration:bench-4", "reason": "Calibration was superseded"},
)
```

## Delivery Records

`deliver` records the fixed component ID and revision, exact component dependency closure, selected group, destination, manifest digest, file digests and recording time in the project's ledger. Repeating the same delivery operation returns the same record only when its manifest digest is unchanged. `impact` can locate exact references in these receipts across connected projects, including dependency revisions, file digests and destination paths. These records describe files Noema wrote to the declared destination. They do not establish that the files still exist, or establish installation, deployment or use by another system. Read full receipts with `operate(operation="delivery_records")`.

## Results

Read `status`, `outputs`, pending `questions`, `judgments` and `acceptance` separately. Inspect actual events and artifacts when reviewing a result. A reused value identifies its original run and event. A waiting question identifies the required answer contract and context.

[Complete process example](processes.md) · [Drivers](drivers.md) · [Evidence](evidence-and-assessment.md)
