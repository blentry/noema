# Domain Model

## Definition and Program

A `Component` carries `id`, `revision`, `definition`, `directory` and `assets`. Its definition uses `format="noema.component/1"`. Named `inputs` and `outputs` describe concepts, structure and semantic constraints. Every output has an explicit `binding`. The `process` array declares operations and `claims` describe what their checks can establish.

`revision` is the digest of the normalized definition and its asset digest map. Labels, human-readable versions and optional `metadata.aliases` help discovery. Aliases can contain multilingual search terms. They leave the component's scientific contracts unchanged. The content digest pins the exact revision used by a run.

`Program` contains the chosen `root`, resolved `components`, `fingerprint`, `bindings`, `mappings` and `unresolved` positions. The fingerprint includes component revisions, method bindings and canonical mappings. Compilation resolves only dependencies and calls named in the definition. Recursive calls retain their identity and execute through nested frames. A finite depth limit bounds recursion.

## Contracts and Bindings

A port contract has a `concept`, optional `schema` and optional `semantics`. Schemas use JSON Schema Draft 2020-12. A schema can validate a value's shape and bounds. Semantic fields describe its interpretation, such as unit, quantity kind, protocol and the object or window to which it belongs.

Two equal numbers can describe different sensors or acquisitions. Reusing one binding preserves one source identity. Independent experiments require independent source records.

Bindings name the supplying input or step. JSON Pointers select fields without changing their meaning. Numerical transformations, reference changes and conversions are explicit process operations.

A method slot uses a canonical mapping with `inputs` and `outputs`. Both map slot names to offered names. Explicit entries plus identity completion must form a total bijection for each interface. Actual child frames use offered names, and the parent retains its slot names. Mapping never infers a unit or protocol conversion.

Input consumption follows the selected control path. An unused branch does not require its inputs. An explicitly supplied invalid value is an error. JSON `null`, represented as Python `None`, is a supplied value and must satisfy the receiving schema.

Use `fields` to attach a contract to a JSON Pointer. `sameSourceAs` and `differentFromPort` compare source occurrences. `projectFrom` and `pointer` identify a projection of another port's source. A nominal type relationship can use an explicitly adopted `witnesses` entry with `id`, `source`, `target`, `relation` and `adopted=true`. Such a relationship leaves unit, protocol and reference-frame requirements intact.

## Execution Records

The ledger records a run's selected component revision, Program fingerprint, inputs, base run, simulation mode and status. Events identify actual invocations, actions, answers and reused results. Frames store progress through nested processes.

Artifacts are immutable bytes with `sha256:` references. A file path identifies where bytes can be obtained. Its digest identifies which bytes were used. Events and findings refer to the exact artifacts and environment behind the result.

An input source records provenance and outstanding conditions. An answer identifies its `question`, `source`, `basis`, `value` and `conditions`. Recording a choice establishes the selection. Recording an assumption retains that assumption in dependent conclusions.

## Claims and State

A claim names a relation, scope and arguments, plus the checks and premises required to support it. Its proposition identity includes the selected values, semantics and assumptions. Check implementation and run identity remain in the evidence.

Process status, claim verdict and acceptance are separate. See [evidence](evidence-and-assessment.md) for expectations and conflicting proof.

Physical objects have identity and state independent of files describing them. Reservations and consumption track physical use. Simulation state is stored separately from real physical state. A simulated result carries simulation provenance through reuse and delivery.

Ordinary information is a JSON value without a `resource` declaration. It never reserves or consumes a resource. An explicit `resource` declaration identifies `object_id`, `state` and a `mode` of `read`, `exclusive` or `consumable`. An object's identity and state can be supplied by selectors into the value. A record describing an object can be read without consuming that object.
