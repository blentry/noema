# Noema Glossary

**NOEMA** expands to **Nested, Ontology-guided Engineering Methods Architecture**. The final A means Architecture.

| Term | Meaning |
| --- | --- |
| Component | A reusable `noema.component/1` JSON definition with identity, typed ports, an explicit process and claims. |
| Revision | The SHA-256 identity of the normalized definition and its declared asset digests. |
| Contract | A port's concept, JSON Schema and semantic requirements, including relevant units, protocol or object identity. |
| Binding | An explicit reference from an input, earlier step, literal or selected structure to its consumer. |
| Program | The typed result of compiling a selected root component and resolving its declared calls and method positions. |
| Slot mapping | Complete input and output bijections from a method slot's port names to the offered method's port names, with compatible contracts. |
| Preview | Read-only evaluation of binding and control semantics that separates missing inputs or choices, deferred computation and errors. |
| Run | One execution of a Program using particular inputs, sources, environment and simulation mode. |
| Event | A recorded activity, answer, completed action or reuse relationship within a run. |
| Artifact | Immutable bytes addressed by a `sha256:` digest. |
| Source | The provenance and conditions attached to supplied data or material. |
| Claim | A relation about named arguments within a stated scope, supported by specified checks and premises. |
| Proposition | The identity of that relation, scope, selected argument values, semantics and assumptions. |
| Evidence | Recorded observations and check events that support or limit a claim. |
| Judgment | A claim's `pass`, `fail`, `conditional`, `unknown` or `conflict` result with its evidence. |
| Acceptance | Whether the required claim expectations are satisfied for this use. |
| Question | A typed `ask` for a fact, choice, assumption or evidence. |
| Effect | `pure`, `read` or `external`, describing how a step interacts with its environment. |
| Cache | Reusable pure results indexed by exact contracts, inputs, code and environment, with original provenance. |
| Ledger | The local SQLite record of runs, events, checkpoints, questions and findings. |
| Material state | A physical object's identity, state, reservation or consumption record. |
| Library | A `noema.library/1` manifest and its content-pinned component packages. |
| Lead | Discoverable workspace metadata pointing to a source project's recorded run. Inspect and select it explicitly before use. |
| Impact query | Read-only exact-identity search over explicitly connected project records, returning source locations without judging them. |
| Withdrawal | Append-only workspace state marking one exact identity unavailable until an explicit restoration. |
| Recheck | Reassessment of recorded evidence and explicitly cited support without executing scientific code, preserving original findings. |
| Extraction | Producing a reusable definition from a completed selected invocation, retaining nested choices, input sources and verification responsibilities. |
| Delivery | Exporting declared files and dependency licenses for a selected component. |
| Delivery record | Immutable project record of the selected component revision, delivery group, destination and file digests written by Noema. |
| Bundle | A `noema.bundle/1` directory containing selected components, their pinned dependency closure and optional run records. |

Discovery supplies deterministic pages of compact candidates, including optional multilingual aliases. Full selected definitions are available through component inspection. The author or an external AI selects the root and methods. Numerical optimization and method comparison are explicit component processes.

[Architecture](docs/architecture/README.md) · [Process definitions](docs/architecture/processes.md) · [Evidence](docs/architecture/evidence-and-assessment.md)
