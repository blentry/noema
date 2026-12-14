# Component authoring guide

Start with one sentence that states what the component delivers, the conditions under which it works and how to verify the result. Those three points define its boundary. You can describe a method, a model generator, a finished implementation, a tool integration or an independent verifier this way. The same component can supply an entire route for one goal and a single step for another.

## When to split a component

Split a component only when someone needs to **use, replace, verify or combine a part independently**. Identify who will use that part and what they need to vary.

For example, an automotive application calculates the force required at the wheels to follow a drive cycle. A railway application calculates acceleration from tractive force. Both can call a common procedure that builds a longitudinal force balance model from the actual mass and the equivalent mass of rotating parts. The model exposes its variables, units, relations, bound parameters, assumptions and sources. Each application decides which variable to solve for. Keep trip control, positive mechanical work at the wheels and battery energy distinct. Changing the solver's programming language leaves the force balance intact. Applying the model to a vehicle whose mass varies over time requires revisiting the assumptions.

Use `discover` to search by output concept, an intermediate result needed upstream or a keyword. Check `ports`, `claims`, `relations`, `entries`, `implementations`, `checks`, `assessments` and `gaps`. Names are clues. For a judgment from a fixed case, check whether the conclusion, subject, scope and implementation apply to your question. Discovery includes current assessments. The review for library admission compares only knowledge revisions and drafts.

In `assessments`, `positive` indicates whether a judgment provides positive evidence. A case designed to reject an input can receive a `verdict` of `pass` when `expectedOutcome` is `reject`. In that case `positive` is false. Trace the reason through `condition`, `stage` and `code`. The gap `no_claim_assessment` indicates that no claim assessment exists. `no_positive_assessment` means assessments exist but none provides positive evidence. Even a positive assessment may cover only some claims or different operating conditions.

When an existing revision meets the need, reference it in the candidate call. If only the implementation differs, you can publish a standalone implementation for the same component revision. If the promised delivery or scope changes, document why you chose to revise, refine, compose, replace, complement or create a component.

Separate inputs according to which facts can change independently. A baseline with storage disabled needs only the load and feeder data. If you pass the entire battery control request, a run that happens to ignore the tariff cannot establish independence from that tariff. Give each independently usable output or projection a name, a contract and a check. In a decision method's `assertions`, distinguish the proposition's arguments from extra materials used to prove it. Both are execution dependencies. Changing the extra materials leaves the question itself unchanged. See the [assertion example](inquiry.md).

Reuse existing vocabulary for objects, information, provenance and quantities. Where domains differ, specify the relationships and constraints in a local model or ontology. Introduce shared terms once several consumers need the same semantics. See [Ontology and interoperability](ontology-and-interoperability.md).

Leave deterministic computation, wiring, checks and recovery to the core or a pinned implementation. For a task that requires creation, investigation or judgment, you can declare the whole task as `External`. Specify the permitted respondents, the context they receive, the delivery port, the basis for acceptance and what to do if they cannot complete it. A response is material with provenance and still needs checking. An AI must not assume a second identity to vouch for its own output. See [Handoffs and condition propagation](execution-and-recovery.md).

## Trying a component in a project

Use a stable component IRI to identify a contribution. Give each revision its own named graph and `n:version`. Define its scope with `n:scope` and link at least one named, independently verifiable claim through `n:claim`. Each claim specifies its own `n:scope`, `n:statement` and `n:verificationMethod`. The method tells readers how to check the claim. The evidence obtained has its own provenance and identity.

For example, you can make an installation procedure discoverable by documenting the fixtures its steps apply to, the claims it makes and how to check them. To make it executable, declare inputs, outputs, an entry point and mandatory checks. For quantities, specify the unit, quantity kind, whether the value represents a point or a difference, the subject, reference frame, fields and any necessary bounds on the relevant port.

Declare resource conditions separately for samples that are consumed, equipment that requires exclusive use and files that can be read repeatedly. Pin programs, reference files and checkers by the SHA-256 of their raw bytes. Record the source and license with each material.

`draft-component` accepts a `spec`. The example below has no implementation. Once registered, it is discoverable and you can check what each of the two input positions still needs. It cannot run yet. Each input `name` is local to the component. Supply an independent basis for `role`, units and constraints on the subject.

```json
{"spec": {
  "component": "urn:bench:comparison", "version": "1",
  "scope": "Same billing point, time window, purchase and sale prices, and final stored energy",
  "promise": "Compare the net cost of electricity purchases under two strategies",
  "verification": "Check time alignment and energy boundary conditions, then independently integrate power at the sending end",
  "inputs": [
    {"name": "baseline", "concept": "urn:bench:Bill", "role": "disabled"},
    {"name": "experiment", "concept": "urn:bench:Bill", "role": "enabled"}
  ],
  "outputs": [{"name": "difference", "concept": "urn:bench:Difference"}]
}}
```

Ports default to JSON objects used as information. Override `valueType`, `encoding` or `resource` as needed. To deliver the model inside an existing report independently, add a port to `outputs` with `projectFrom: "report", pointer: "/value/model"`. Declare the projected port's concept and constraints. Similar field names alone never create a projection.

For a bound implementation, set `execution` to an object with `mode: "bound"`, `source`, `function` and optional `parameters`. The `ref` returned by `blob(file=absolute_path)` is already a complete `urn:noema:blob:sha256:...` IRI. Pass it unchanged as `source` or to `blob(ref=...)`. An embedded `checker` also specifies a source and function. It receives the named inputs and outputs. Use a native graph for other workflows. Both entry points undergo the same component graph and port checks.

Automatic execution relies on `effect` declarations. Use `pure` for computation, `read` for external reads and `external` for external writes. In a `bound` implementation the execution step inherits the component's declaration by default. Declare the checker's effect separately. A general-purpose runner can declare `delegated`. Its caller specifies the effect of the current job on `Invoke` and pins the entry material with `delegatedSource`.

Noema checks all reachable calls and checkers, including nested calls. Missing or unknown effects pause automatic execution. Physical state changes and external writes require an explicit activity request. Authors remain responsible for the accuracy of their declarations.

## Describing inputs for users

Put a self-contained JSON Schema 2020-12 object in the port's `schema`. Explain how to supply the value in `description` and constrain its structure with `required`, `properties`, `items` and other schema keywords. A port can reference shared definitions through local `#/$defs/...` pointers. Runtime resolution of unpinned references from the network or file system is prohibited. Batch authoring tools can inline shared definitions after verifying their digests. The published graph stores `n:schema` as `rdf:JSON`, pinning the schema with the graph revision.

```json
{
  "name": "window", "concept": "urn:bench:Window",
  "schema": {
    "type": "object", "description": "Enter active power at regular intervals starting at time zero. Use positive values for imports from the grid.",
    "properties": {
      "period_s": {"type": "number", "minimum": 1},
      "power_kw": {"type": "array", "minItems": 1, "items": {"type": "number"}}
    },
    "required": ["period_s", "power_kw"], "additionalProperties": false
  },
  "fields": [{"pointer": "/period_s", "unitCode": "s"}]
}
```

`fields` identifies the positions whose semantics matter for wiring. At each position, the compiler maps a single declared type and inclusive lower and upper bounds to `valueType`, `min` and `max`. Inconsistent declarations of the same constraint cause the compiler to reject the draft. Include a field in `fields` only when it occurs in every valid value.

The RDF contract constrains the protocol, subject, units and direction. Questions such as whether two time series share a clock or a conservation law holds require checks by the declared domain program. Structural validation alone cannot establish either conclusion.

Each `discover` candidate provides `effect` and `usage`. Look up the structure and position rules by local name in `usage.inputs` and `usage.outputs`. Check the semantic constraints in `ports`. For each fixed example, `usage.examples` lists `case`, `basis` and `inputs`. Pass a complete reference from `inputs` to `blob` and decode `data_base64` to inspect the original material.

Noema never fills in goal values from examples or a schema's `default`. Declare default behavior through an explicit supply or a pinned implementation. For example, `preferGiven` lets an explicitly supplied settlement price take precedence over the default. A `no_input_schema` gap means that at least one input lacks a machine-checkable schema.

Applications can call `usage.check_inputs(facts, component, values)` to check concrete values keyed by local input name. `usage.issues(port)` lists missing inputs. `usage.issues(port, value)` checks the supplied value and distinguishes an explicit `null` from an omitted value. Exploration and execution both check structure through `material_values.point_port`.

In an error, `pointer` locates the value, `keyword` identifies the constraint and `schema_pointer`, when available, points to the declaration. For example, `/power_kw/2` identifies the third sample. See the [usage contract tests](../../tests/knowledge/test_usage.py) for examples and counterexamples.

You can also extract a component with `from_plan` or `from_receipt`. Specify which facts, methods or implementation choices to leave open. Review what remains pinned and what needs verification. The original plans and judgments remain unchanged. Recheck any proof that cannot carry over to the new context.

## Admitting a revision to the library

| Stage | What to record |
| --- | --- |
| Project registration | Call `publish` with `kind: "knowledge"` and either `document` or `file`. This pins the immutable graph and material identities. You can discover and verify the revision in the current project before admission. |
| Preview | Call `admit` with `graph` and `preview: true`. Review the revisions and matches in `reuse_candidates` and compare inputs, outputs and scopes. The `review` digest pins the revision and the comparison results. |
| Decision | Set `decision.author` to the author's absolute IRI. For `choice`, use `create`, `revise`, `refine`, `compose`, `replace` or `complement`. Explain the choice in `reason`, the applicable conditions and common misuses in `boundary`, and the evidence still needed in `evidence_limits`. |
| Admission | Call `admit` again with the same `graph`, the exact `review` returned by the preview and the complete `decision`. If you receive `review_changed`, examine the new differences first. The manifest stores the decision separately, leaving the knowledge graph digest unchanged. |
| Later revisions | Update claims, scope, ports or implementations in a new version. Preserve the identities of the supporting materials and earlier revisions. Use `n:refines`, `n:replaces`, `n:complements` or `n:member` to describe relationships to existing components. To deactivate a revision, record the reason with `disposition` and use `impact` to identify affected plans and executions. |

The admission receipt lists paths relative to the library root in `library_files`. When transferring a revision, include the manifest and the corresponding files.

[File library specification](file-library.md) · [Author decisions](../../src/noema/file_library.py) · [Candidate comparison](../../src/noema/library_graph.py)

## Attributing work in composite and joint implementations

A composition can reference existing components and call them explicitly with `Invoke`. When you fuse several operations into a joint implementation, a single call can fulfill several components' claims. Use `n:coverage` on the selected implementation to point to each mapping node. Put it on the component itself when the component provides its own entry point. Each mapping identifies the component, revision graph and covered claims through `n:component`, `n:componentGraph` and `n:claim`.

Each mapping must name at least one claim declared by the member revision. A joint solver can deliver the overall result directly. If only the next member needs an intermediate reading, declare the internal connection as shown below. The solver can then pass the reading without writing an intermediate report to disk.

```turtle
:solver n:coverage :measure, :summarize ; n:internalBinding [
    n:fromCoverage :measure ; n:sourcePort :reading ;
    n:toCoverage :summarize ; n:targetPort :sample ] .
```

Noema resolves each port in the revision named by its mapping and checks types, units, subjects and numeric bounds. Internal bindings apply only to information. Preserve consumable and exclusive resources, unconnected interfaces, quantities still required as external deliveries and their constraints. Verification also covers the members' required side effects and mandatory checks. If one check fulfills multiple obligations, identify each with `n:coverage`. Execution records reflect only the calls that actually ran.

[Joint implementation tests](../../tests/planning/test_joint_implementation.py) · [Evidence and assessment](evidence-and-assessment.md)

## Evaluating reuse

Choose a task that played no part in developing the component. Compare results under the same delivery requirements and independent evaluation criteria. Track the costs of finding and invoking existing knowledge, building new components, modeling and implementing outside components, wiring, verification and rework. Record unclassified costs separately. Distinguish reading a component, adapting it, running it directly and using only a general-purpose runner.

Check delivery quality first. After accounting for component development separately, list the repeated work still done by hand, the work specific to the new task and anything left unmeasured. Call counts or a single timing measurement cannot establish the value of reuse on their own.

## Transferring an offline bundle

1. Put the IRIs of the assessment, execution or plan graphs you want to transfer in `export-bundle.roots`. Choose a destination directory that does not yet exist.
2. Check `manifest.json` in the exported directory. It lists the root graphs, dependency graphs, graph digests, pinned ontology modules and digests of the original materials. `graphs/` contains the graphs and `objects/` contains the materials.
3. Copy the entire directory to a workspace with the same pinned ontology modules. Use `import-bundle` to verify the dependency closure, modules, graph identities, registration records and material bytes.
4. After import, use `inspect` to review the judgments and `blob` to retrieve the original bytes. Importing identical content again is idempotent.

The import receipt confirms that the transferred content passed integrity checks. Each judgment retains its original scope of applicability.

[Bundle implementation](../../src/noema/bundle.py) · [Offline transfer tests](../../tests/knowledge/test_knowledge_bundle.py)
