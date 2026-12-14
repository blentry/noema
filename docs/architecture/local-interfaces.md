# Local MCP interface

Open Codex in the project directory and ask, "Use Noema to help me find out why this device vibrates." For initial server registration, see the [setup instructions](../../README.md). The MCP server provides working instructions during the handshake. The tool list specifies the request format for each tool.

Codex passes the absolute path of the session's project directory as `project_root` on every call. Start with `open-project` to read or create `.noema/project.json` and locate `.noema/tasks/`. Codex maintains one Markdown note per task. Record the user's original request, project-relative paths to materials, sources for the criteria, provisional assumptions, open decisions and receipt IRIs. Write reports and other requested deliverables to the agreed locations in the project directory.

Use absolute paths for `file` and `directory` in MCP requests. The server's `--workspace` argument selects the workspace and `--library` selects the component file library. Paths in `library_files` in tool responses are relative to the selected library root. See [Default paths and file library format](file-library.md).

## Project receipts

Use `explore` to find candidates by `query`, `output`, `relation`, `want`, `given` or an earlier receipt supplied as `base`. For each candidate, `usage` describes port structure and semantics and links to examples. `assertions` lists the relations the candidate can evaluate.

Exploration follows the requirements back to available inputs, historical results and upstream methods. `derivable` lists inputs that the proposed connections can supply. `missing` summarizes the inputs still needed at the ends of those paths. `requirements` lists each alternative's prerequisites separately. You only need to meet those of the method you choose. `conflicts` preserves protocol mismatches and JSON Pointers to structural problems. `truncated` indicates that the returned list is incomplete. Check `coverage` separately for search completeness. A check that has yet to run cannot count as passed.

In these Python examples, `call` supplies `project_root` and returns the `result` from the MCP response. Here the device specification establishes that mass is constant. Use an array of port descriptions to include this kind of constraint. When you have only values, use `given={concept_iri: value}`.

```python
call("explore", query="longitudinal")
mass = "urn:noema:concept:LongitudinalMassProperties"
first = call("advance", task="cart", request="cart/1",
             want=["urn:noema:concept:LongitudinalBalanceModel"],
             given=[{"concept": mass, "protocol": "constant-mass",
                     "value": {"mass_kg": 1000, "rotating_mass_kg": 100}}])
second = call("advance", request="cart/2", base=first["receipt"],
              change={mass: {"mass_kg": 1200, "rotating_mass_kg": 100}})
current = call("inspect", receipt=second["receipt"], current=True)
```

Use a unique `request` key for each new request in the project. Repeating the same request returns the original receipt. Reusing its key with different content raises an error. `task` is a lookup name. For example, `inspect(task="cart")` reads the latest receipt for that task.

To continue an investigation, set `base` to a specific receipt IRI. Multiple branches can start from the same receipt. `change` replaces the entire value at each specified position. `remove` deletes existing positions. `want` and `given` have the same meanings as `requires` and `available`, respectively. See [Decisions and activities](inquiry.md) for other kinds of requirements.

| Receipt content | How to read it |
| --- | --- |
| Question and changes | Read `goal`, `base` and `changes`. If you supply materials before specifying a goal, the receipt retains `materials` and `questions`. |
| Results and new work | `outputs` is keyed by goal position. `work` lists the top-level calls the execution entered. `reused` identifies the original execution, data key and concept for each reused result. |
| Judgments | Check `accepted`, `decisions`, `premises`, `activities`, `derivations`, `claim_results` and `conditions` separately. |
| Open issues | `questions` lists gaps or choices. Supply missing materials or specify a `candidate`, then continue with `base` and a new `request` key. `partial` means an independent result is available while the original question remains open. |
| Pausing and resuming | For `waiting`, `limit` or `recheck_required`, use the paused receipt as `base` in a new request. Supply `answer` or `observed_action` as appropriate and leave the inputs unchanged. `max_steps` is a cumulative ceiling. Omitting it on resume sets the ceiling to the default of 1000. The action budget and deadline remain fixed. |
| Search and execution | `proposals`, `plans` and `executions` list proposals, checked plans and actual runs. `coverage.searches` records why each round stopped. `explored`, `actions` and `steps` track search effort, external actions and execution steps. |
| Underlying records | `inspect(receipt=..., view="records")` returns `request` and `rounds`. Each round has `draft`, `proposal`, `plan` and `run`. Stages never reached are `null`. Partial work has a separate `partial` record. With `current=true`, the `recheck` array shows `then` and `now` side by side for each execution. `current_decisions` reports the rechecked conclusions drawn from conditions. |

`adoption_basis` maps each adopted method graph IRI to a justification. Supply either a short reason or an object with `source`, `reason`, `scope` and `limits`. By default the choice applies to the current question and branches that inherit it. To set defaults for future decisions in this project, explicitly set `project_adoption=true`, list registered method revisions in `adopt` and justify every entry. An explicit empty `adopt` list clears the project convention. Existing branches keep their original justifications. `alternative_methods` points to other declarations. For details on supplying evidence for an open condition, see [Decisions and activities](inquiry.md).

### Finite comparisons

In `advance`, use `study` to declare a `choice` position, `scenarios`, `options` and `metrics`. Identify each scenario and option with `name` and supply its values in `given`. Each metric requires `name`, `output`, `pointer` and `unitCode`. Add `min` or `max` to set bounds. The default `limit` permits up to three options.

`study.rows` reports the measurements and supporting records for each scenario and option. The comparison considers three ways to choose an option.

- `shared` requires a single option that covers every scenario.
- `per_scenario` allows an independent choice for each scenario.
- `adjustable` uses only observations known when the choice is made. Each position in `depends_on` must appear in every scenario's `available` list. Scenarios with identical observations at those positions must use the same option.

Without thresholds, the comparison shows measurements side by side. A complete comparison can give a definite negative answer when all options fall short. A missing check leaves the result `unknown`. See the [runnable comparison examples](../../tests/planning/test_studies.py).

To transfer a receipt to another project, include its `receipt` IRI in `export-bundle.roots`. After import, look it up by the original IRI. See the [interface regression tests](../../tests/interfaces/test_work.py).

### Reading materials

`blob(file=...)` returns a complete material IRI consisting of `urn:noema:blob:sha256:` followed by 64 lowercase hexadecimal characters. Use the same representation for `ref`, for `source` in a graph and for example materials.

```python
source = node["https://w3id.org/noema/source"][0]["@id"]
material = call("blob", ref=source)
```

## Tool reference

| Tool | Key request fields | Result |
| --- | --- | --- |
| `open-project` | Absolute project directory `project_root`, optionally `foundations: true` | Stable `project_id`, task directory `tasks_dir` and list of filenames `tasks`. The three bundled verification methods are registered only on explicit request. |
| `explore` | Partial question and known facts, optionally `limit` | Candidates, contracts, derivable inputs, missing external inputs, conflicts and leads from project history. |
| `advance` | `request`, with the goal and facts on the first call, then `base` and changes | A receipt you can continue from, the work performed, conclusions and open questions. |
| `blob` | `file` or `ref` | Writing returns a complete material IRI. Reading with that IRI as `ref` returns Base64-encoded bytes. |
| `draft-component` | `spec`, `from_receipt` or `from_plan`. The last accepts one plan or an ordered list of plans. | A draft with the selected facts, methods or implementations left open. Extracted drafts list remaining verification obligations. See [Authoring examples](knowledge-and-reuse.md). |
| `publish` | `kind` set to `knowledge`, `goal`, `ontology` or `model`, plus either `document` or `file` | The graph IRI, digest and kind after registration in the current project only. |
| `admit` | `graph` and `preview: true` first, then `graph`, `review` and `decision` after review | The preview contains candidates and a review digest. Admission returns the decision record and `library_files`. |
| `deliver` | `graph`, `implementation` (the declared delivery group IRI) and `directory` | A manifest for the implementation restored from its pinned dependencies and digests. Actual use requires separate evidence. |
| `export-bundle` | `roots` and destination `directory` | An offline bundle directory with a manifest. |
| `import-bundle` | `directory` containing an existing local bundle | Counts of verified and registered graphs and materials. |
| `discover` | Optional `output` concept IRI, `relation` IRI, `query` text, `ontology_graphs` and `limit` | Component revisions, ports, claims, relations, `assertions`, implementations, checks, assessments and gaps. Searching by output also returns `history`. |
| `draft-goal` | `goal` and at least one of `requires`, `activities` or `decide`, supplied directly or inherited with `revises` and `inherit: true`. Optional `available`, `adopt`, `assumptions` and optimization metrics. | An unregistered `document`, known `inputs`, positions with `missing_values`, local `conflicts` and a `revision` report for a revised goal. |
| `classify` | Optional `graphs` and `timeout_seconds` | Ontology judgment, source graphs and evidence references. Omitting `graphs` or passing an empty array checks the base axioms. Specified graphs and their local dependencies join the scope. |
| `propose` | `goal`, optionally `root_goal`, `previous_execution`, `knowledge_graphs`, `ontology_graphs`, `max_calls` and `search_budget` | Candidate routes, the call limit and a selection when authorized. If no complete route is found, the response may list partial contributions. |
| `check-plan` | `goal` and `candidate`, with the same scope options as `propose` and optional `optimality` | Feasibility of the submitted route, unverified items and `optimality_status` when comparison was requested. A `ready` result includes the execution entry point. |
| `run` / `resume` | Both require `plan` and `execution` and accept `max_steps`. Pass `inputs` on the first run or `answer` when resuming a handoff. | Cumulative step count, status, data and any applicable requests or judgments. |
| `assess` | Qualification `case` IRI, optionally `graphs` for knowledge or models and `ontology_graphs` | Case status, actual scope, judgment and assessment graph. |
| `inspect` | One of `graph`, `receipt` or `task`, or none | A graph as JSON-LD, a project receipt or a list of graphs. Receipts and execution graphs support `current: true`. |
| `import-model` | SysML/KerML JSON interchange `file` and target graph `model` | A model graph, provenance of the original bytes and a report of unmapped items and unresolved references. |

`knowledge_graphs` accepts knowledge graphs and model graphs. Planning searches available knowledge by default. A model graph enters the scope through the request or an actual dependency. `ontology_graphs` accepts domain ontologies and unit graphs. The workspace includes assessment graphs according to the goal's evidence requirements.

To obtain an implementation's complete directory layout, entry point, license and dependencies, pass the delivery group from `discover` to `deliver`.

## Running a goal with known inputs

Suppose you know the actual mass and the equivalent mass of the rotating parts and want a standalone longitudinal force balance model. In a library that provides this model, use `discover.output` to look up the output concept. Then submit the following `draft-goal` request, adding the `project_root` required on every call.

```json
{
  "goal": "urn:example:cart:balance",
  "requires": ["urn:noema:concept:LongitudinalBalanceModel"],
  "available": [{
    "concept": "urn:noema:concept:LongitudinalMassProperties",
    "protocol": "constant-mass",
    "value": {"mass_kg": 1000, "rotating_mass_kg": 100}
  }]
}
```

Each `requires` entry can be a concept IRI, a `{graph, port}` reference or a `{name, concept, ...}` object with constraints. In `available`, use `{concept, value}` for a concrete input. From the value alone, Noema infers only JSON encoding and the outer type. A `{graph, port}` reference to a named model port or component output pins its units, fields and other constraints. A port description supplies no runtime value. A consumer's input requirements cannot establish a fact about the supply. Here the `protocol` comes from the known constant-mass operating condition.

Give repeated uses of a concept distinct `name` values, each an absolute IRI. Concrete inputs are fixed by default. Only `parameter: true` permits a different value at run time. Use `acceptance` to list the claim IRIs to check and `simulation: true` to mark a simulation. To select a checked delivery from `history`, supply `{concept, execution, key}`. You may give it a new position name but cannot override its value. To revise a question, you generally need only `revises` pointing to the original goal graph, `inherit: true` and the changed conditions. See [Project context](context.md) and [Decisions and activities](inquiry.md).

Review the constraints and register the goal with `publish(kind="goal", document=...)`. Pass the returned graph IRI to `propose.goal`. This example considers only the model found by discovery and the runner it depends on. In `knowledge_graphs` for both `propose` and `check-plan`, include the candidate's `graph` and the graphs in `relations.usesGraph`. This restricts the comparison to those candidates. Include other relevant knowledge to search for alternative routes.

Pass the selected route's `calls` to `check-plan.candidate`. Check `missing_values` and supply any remaining inputs by position key. Pass the checked `plan_graph` to `run.plan`, a new execution IRI to `run.execution` and the `inputs` object to `run.inputs`.

In this example, `value.variables` reports an inertial mass of 1100 kg and a weight of 9806.65 N. The equivalent rotating mass increases the force needed for acceleration. Only the actual mass contributes to weight. Inspect `value.relations` and `value.sources` for the equations and their basis.

## Submitting candidate routes and connecting stages

Each candidate call specifies `component` and `graph`. For a standalone implementation, also supply `implementation` and `implementation_graph` together. You can call the same component more than once. In each call, use `inputs` and `outputs` to bind local port names to data key IRIs. To reproduce the scope of the proposal when checking a route, use the same `knowledge_graphs`, `ontology_graphs`, `max_calls` and stage fields. You can also submit your own ordered list of calls directly to `check-plan`.

For the first stage, you can set `root_goal` to the overall goal graph. For later stages, set `goal` to the current stage's goal graph and supply `root_goal` and `previous_execution`. All three are top-level request fields. Noema reads the actual deliveries from the previous stage's accepted or conditionally completed execution. It checks inherited values against the original data keys, actual concepts and port constraints and keeps any unverified conditions attached. See [Stage planning](planning-and-composition.md).

## Answering a handoff

When an ordinary handoff enters `waiting`, call `resume` with the same `plan` and `execution`. Read `handoffs` for the question, permitted roles, context, answer port and basis for acceptance. Include these fields in `answer`.

- `request` is the IRI of the handoff request.
- `respondent` is the respondent's IRI. Set `role` to `author` or `ai`.
- `basis` records the actual grounds for the answer. List any additional `conditions`, using `[]` when there are none.
- Supply exactly one of `value` or `unable`. The former must meet the port contract. The latter explains why the respondent could not complete the task.

If the reason for waiting is `outcome_unknown`, return the observed outcome of the external action through `observed_action.action_key` and `observed_action.outputs`. See the [handoff example](execution-and-recovery.md).

Protocol responses wrap the payload in `result` or `error`. MCP flags tool errors with `isError`. Planning statuses include `proposed`, `ready`, `blocked`, `unknown` and `inconsistent`. Execution statuses include `waiting`, `limit`, `recheck_required`, `completed` and `rejected`.

Report the status, reason and evidence together. `waiting` means the workflow needs an external answer or an observation of an external action's outcome. When `accepted` is `null`, the evidence for this execution has yet to establish acceptance.

[Tool dispatch](../../src/noema/api.py) · [Execution states](execution-and-recovery.md)

## Revision availability and execution budgets

Use `disposition` to record a published graph's availability. Supply `graph`, `state` (`active`, `unavailable` or `withdrawn`), `reason` and a stable IRI for this `request`. Repeating an identical request returns the original receipt. Use `impact` with `graph` to find affected components, plans and executions. New runs check the availability of pinned dependencies. Past observations remain traceable.

In planning, `max_calls` bounds the number of top-level calls on a single route. `search_budget` limits the work spent exploring alternatives. If you explicitly request a comparison, read `optimality_status` for its conclusion.

In execution, `max_steps` limits the cumulative number of state transitions. You can raise it on resume. The first run fixes `max_actions` and the absolute, timezone-aware `deadline`. These limits govern the initiation of external actions and handoffs. If a plan dependency has been withdrawn, resuming returns `recheck_required`.

[Feasibility and optimality](planning-and-composition.md) · [Execution and recovery](execution-and-recovery.md)
