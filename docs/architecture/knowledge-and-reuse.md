# Authoring and Reuse

## One Definition Path

Use `noema.component/1` for the first local process and for a reusable library component. Give it an ID, version, title, scope, typed inputs and outputs, process steps and claims. Place its declared code, modules, resources and delivery materials beside the definition.

Use [explicit selectors](processes.md) to connect inputs and step results. Select dependencies and method implementations by their exact revision. Record the scientific promise as scoped claims with actual checks. Natural-language descriptions help discovery and review.

`define` validates and fixes the supplied definition. `qualify` executes its fixed cases. `publish` installs its content-pinned package in a local library. Each operation has a separate result. Publishing a component does not establish that its cases passed.

Scientific methods and vocabulary materials are ordinary library content under `authoring/`. A selected verification method declares its implementation, reference resources and scoped claims through the same definition path.

## Extend a First Run

Record the initial calculation, then [append a check and claim](local-interfaces.md#append-to-a-run) in a revision. The base run supplies the pinned code even if the original source file has been deleted. Only new declarations can be appended. To change an existing step, supply a replacement `definition` instead.

After executing the revision, inspect `work`, `reused` and the new judgments. Use `extract` with the revised run ID and `open_inputs` to make selected inputs available for another experiment.

## Authoring Checklist

- Give each port a concept, schema and the semantic conditions its consumer needs.
- Declare the actual code, additional modules, reference files and native runtime requirements.
- Mark pure computation, environmental reads and external actions accurately.
- Bind every output and claim argument to its actual source.
- Keep missing premises, scientific assumptions and observational limits visible.
- Include cases for intended success, counterexamples and supported unknown outcomes.
- Preserve the oracle's actual derivation, reference inputs and tolerances.
- Include upstream licenses and attribution with delivered code and resources.

## Explicit Calls

A composite component declares `call` steps with input mappings. A method can be called by itself or as part of a larger process. Reuse of a component does not expand its scientific scope.

When a solver or designer selects among alternatives, encode the selection and comparison as process steps. A finite linear solver, independent proof method or controller search is an ordinary component. The component author determines its inputs, bounds and verification responsibilities.

For a joint implementation, `coverage` maps each pinned member's inputs, outputs, checks and claims to the selected implementation. Preserve the member check programs and the values they check. The invocation record describes the work that actually occurred. Review each member's evidence and the joint outcome separately.

## Extraction and Replacement

`extract` selects an actual completed frame using `invocation`, whose default is `"root"`. A nested invocation uses its recorded frame path. The draft pins that frame's inputs, sources and recursively selected dynamic methods. Missing or incomplete frames cannot supply an extracted result. Fixed values remain fixed. Open inputs receive new values under their contracts. Open methods require an explicitly offered replacement.

For the completed `first` run in the [interface example](local-interfaces.md), reopen the sample and limit inputs together.

```python
draft = api.operate(
    root, operation="extract",
    arguments={
        "run": first["run"], "invocation": "root",
        "open_inputs": ["samples", "limit"],
    },
)
```

The result includes the draft's `definition` and `directory`. Use a nested frame path from the run's recorded invocation when selecting a completed child.

The Python helper `reuse.extract(definition, open_inputs=(), open_methods=(), title=None)` opens uniquely named steps in that definition and returns the extracted definition. Run extraction accepts exact local paths, including nested call paths. Both require named positions. `reuse.replacement(original, offered, mapping)` reports contract issues for the offered replacement. Input and output mappings relate the old and new named ports.

Extraction from a run fixes each dynamically selected method as an explicit dependency, including choices made inside nested calls. The selected calls retain their port mappings, conditions and source provenance when the extracted process runs in another project. A finite nested method path opens only the selected call, including inside recursive processes. Calls outside that path retain their fixed implementations. Opening a method again preserves its interface and proof responsibilities while asking for a new explicit choice.

An input retained from the run carries its `default` value and `default_source` provenance. Conditions apply whenever that value supplies the input. Simulated defaults can only supply simulations. Opening an input removes the default and its source together. A new observation needs its own source.

When a retained value references a file, extraction includes its verified bytes in the draft's declared materials. An open input contributes no observation file. Files required by the implementation or its qualification cases remain pinned. Use the returned `directory` to load the draft together with its files.

An open typed method slot can be filled through a waiting run's `resume` answer. The answer supplies `value={"component":ref}` with an optional `mapping={"inputs":{slot:offered},"outputs":{slot:offered}}`. Identity completion must produce total bijections. Preflight validates the mapping and contracts before the selection extends the pinned Program. Unit and protocol conversions require explicit computation. See [method questions](processes.md#questions-and-choices).

Replacement needs compatible inputs, outputs, scope, claim responsibilities and effects. Checked descendants retain their responsibilities and the bindings connecting their evidence to public outputs. Unrelated unused computations can change independently. The new execution must provide its own applicable evidence. Retaining a proof program or a claim declaration preserves a verification obligation.

Review the extracted definition, then use the same compilation, execution, qualification and publication path as any authored component.

## Sharing Work

Use `deliver` for declared implementation files. Use `export_bundle` for exact components, their dependencies and selected run records. Import through `import_bundle`, inspect what arrived and select its role explicitly.

Library discovery makes methods available for selection. It does not automatically adopt their claims for a new project. Evidence and sources retain their original scope, conditions and simulation mode.

Workspace discovery also returns `leads`. Use `inspect_lead` to read a chosen source record and `select_lead` to record a `reference`, `method` or `evidence` purpose with a reason. Method selection transfers a pinned component closure for new execution and reports `transferred_runs=0`. Reference and evidence selections preserve the source run records and materials with `active_evidence=false` and `applicable_as_new_evidence=false`. A receiving claim needs its own explicit bindings and applicable support.
