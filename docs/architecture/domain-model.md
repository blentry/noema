# Identity of knowledge, materials and executions

Noema keeps separate records of the goal, reusable descriptions of work, the selected route, the actual execution and the judgments supported by evidence. Versioned graphs and content digests link these records.

## Main records

| Record | What it captures |
| --- | --- |
| Component graph | Component identity, revision, scope, claims and the verification method for each claim. It can also declare members, inputs, outputs, resources, side effects and checks. |
| Admission record | A separate decision in the file library manifest that identifies the knowledge revision, the candidates compared, the author and the rationale. |
| Implementation graph | Implementation identity, the component revision it implements, the program or workflow entry point, the environment and runtime dependencies. |
| Goal graph | Required deliveries, activities and decisions, along with the current facts, assumptions, adopted methods and revision history. |
| Knowledge or model graph | Reusable components, domain facts, system models and their provenance. |
| Ontology graph | Domain vocabulary, logical axioms, versions and imports. |
| Material record | Source, media type, units, identity and conditions of use for data, files or physical materials. The record can refer to the physical object it describes. |
| Raw object | The bytes of source code, inputs, references or outputs, addressed by SHA-256. |
| Proposal graph | Search scope, candidate calls, evidence for the proposed connections and reasons the search left requirements unresolved. |
| Plan graph | The checked sequence of calls, exact implementations, actual dependencies, mandatory checks, and the arguments and sources for each decision. A plan can require zero new calls. |
| Execution graph | The plan, events, checkpoints, action receipts and outputs for one run. |
| Assessment graph | Inputs, references, actual run, criteria and judgment for a fixed qualification case. |

Separating a component from its implementation allows several implementations to fulfill the same component's claims. A single implementation can also cover several components through explicit mappings. Components can describe composition patterns. Each candidate call references a component revision and may also reference an implementation revision. The executor follows the choices pinned in the plan graph.

## Graph and file digests

Each published graph has its own IRI. Noema computes its SHA-256 digest after applying RDF Dataset Canonicalization 1.0. For a raw file, it hashes the bytes directly. A retry with identical content reuses the same identity. Publish changed content under a new graph IRI.

The plan references the dependency graphs used during checking. The execution references the plan and the graphs the run actually used. The assessment graph pins the component, implementation, case, materials and basis for the semantic judgment. A later release leaves the identity of the original run intact.

## Material records and physical objects

The water temperature recorded in a file, the tank under test, the act of taking the reading and the resulting report each have a distinct identity. A file can describe the tank's temperature and also be the product of a measurement. Noema represents the tank as a BFO object, the measurement as a BFO process, and the recorded value and report as IAO information entities.

Ports can specify a concept, unit, quantity kind, role, object identity, reference frame, fields and numeric bounds. Planning also accounts for the identity of physical materials and how an operation consumes them. Noema tracks a single-use item by its physical identity. An information record can be read repeatedly, with provenance recorded for each use.

## Connecting stages

Each stage has its own goal and plan and can reference a root goal for the entire sequence. `previous_execution` identifies the preceding stage's run. The pair `fromExecution` and `fromKey` pins a specific earlier delivery, so a stage can combine deliveries from different sources.

`revises` on its own records the revision link. With `inherit: true`, Noema starts from the earlier context and rechecks which results and proofs still apply. It checks deliveries against the actual ports, preserves conditions on the evidence and rejects any attempt to supply simulated materials as physical ones.

Resuming a run keeps its original execution IRI. The execution graph records state transitions and completion. It distinguishes a pause for an answer from a pause to observe the outcome of an external action. See [Execution and recovery](execution-and-recovery.md).
