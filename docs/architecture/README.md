# Noema architecture

**NOEMA** stands for **N**ested, **O**ntology-guided **E**ngineering **M**ethods **A**rchitecture. A method can solve a goal on its own or supply one part of another method. Its role comes from the connections required by the current goal.

The engineer and an external AI interpret the problem, propose designs and choose acceptance criteria. Noema finds applicable knowledge, checks the proposed connections, runs the selected work and records the evidence for each conclusion. Start with [project receipts](local-interfaces.md#project-receipts) for the public interface or [the dispatcher](../../src/noema/api.py) to follow a request through the code.

| Layer | Responsibility | Main modules |
| --- | --- | --- |
| Knowledge workspace | Register knowledge and materials, compare revisions, track withdrawals and exchange dependency bundles. | `file_library.py`, `graph_workspace.py`, `library_graph.py`, `ontology.py`, `knowledge.py`, `reasoning.py`, `validation.py`, `sysml.py`, `governance.py`, `bundle.py` |
| Project context | Record facts, assumptions, requirements, adopted methods and changes across receipts. | `goal.py`, `context.py`, `work.py` |
| Planning | Work back from a goal to providers and prerequisites. Check calls, connections and sources. | `catalog.py`, `semantic_index.py`, `planning_scope.py`, `requirements.py`, `route.py`, `selected_call.py` |
| Execution | Check effects, dispatch work, track physical states and recover from checkpoints. | `effects.py`, `workflow.py`, `resources.py`, `stages.py`, `cwl.py` |
| Evidence | Evaluate each claim in its scope, preserve proof dependencies and reassess earlier deliveries. | `claim_proofs.py`, `inquiry.py`, `history.py`, `assessment.py`, `scope_evidence.py`, `verifiers/` |

```mermaid
flowchart LR
    A[Engineer and AI] -->|Questions and changes| C[Project context]
    C -->|Goals and adopted methods| P[Planning]
    K[Knowledge workspace] -->|Revisions and materials| P
    P -->|Open choices| A
    P -->|Checked plan| X[Execution]
    X -->|Events and results| E[Evidence]
    E -->|Conclusions and open questions| C
    E -->|Reusable records| K
```

The project identity and task notes travel with the engineering directory. The file library supplies revisions. The workspace stores registered graphs, plans and execution evidence. A component can describe a method, a procedure or an executable workflow, with claims, ports, relationships and implementations as needed.

## Semantic scope

BFO, IAO, PROV-O and Noema Core form the default foundation. A request can bring IOF, the Noema engineering and verifier vocabularies, QUDT and UCUM into scope. OWL 2 expresses classes and relationships. SHACL checks declared structures at publication. HermiT checks consistency and classifies the selected axioms.

The loader installs and verifies pinned modules. Proposals include knowledge candidates within the search scope. A plan check uses the selected component and implementation revisions, their dependencies, and the requested models and domain ontologies. An explicit optimality check also includes comparable alternatives. Each judgment records its scope.

Port matching combines inferred types with explicit subclass and equivalence relationships and port properties. The resulting type witness records the supporting path. Numerical accuracy and physical performance require execution checks, independent references or measurements.

## What the kernel can establish

- `discover` finds components by concept, relation or label. An output query also finds eligible project history, including checked intermediate results.
- `explore` analyzes an unregistered question in memory. `advance` can check and run several rounds. Both use the same scope selection, requirement expansion and port checks as `propose` and `check-plan`.
- Authors and users share [declaration compilation](../../src/noema/authoring.py), [plan extraction](../../src/noema/extraction.py) and [implementation delivery](../../src/noema/delivery.py). Only `admit` writes the author's admission decision to the file library.
- [Representation changes](../../src/noema/mappings.py), [physical resources](../../src/noema/resources.py) and [proofs](../../src/noema/claim_proofs.py) have separate checks. Converting units cannot establish the identity of a physical object or the validity of a measurement.
- A finite study compares a fixed choice with choices that can depend on available observations. Continuous domains, additional cases and physical devices need further evidence.
- Authors evaluate scientific justification and the value of an abstraction. Algorithm synthesis, implementation fusion and joint optimization depend on available methods, implementations and independent checks. Actual reuse across projects must be measured on subsequent deliveries.

## Reading guide

| Question | Guide |
| --- | --- |
| What identifies a revision, plan or run? | [Domain model](domain-model.md) |
| What changes when a fact changes? | [Project context](context.md) |
| How do I ask for a verdict or a fresh activity? | [Decisions and activities](inquiry.md) |
| How do ontologies, units and models enter a project? | [Ontology and interoperability](ontology-and-interoperability.md) |
| How do I select a library and verify a revision? | [File library](file-library.md) |
| How do I compare, write and publish a component? | [Authoring](knowledge-and-reuse.md) |
| How does Noema find and check routes? | [Planning and composition](planning-and-composition.md) |
| How can a study become a component? | [Extraction and finite studies](studies.md) |
| How do checkpoints and handoffs work? | [Execution and recovery](execution-and-recovery.md) |
| What does a run establish? | [Evidence and assessment](evidence-and-assessment.md) |
| Which tools are available through MCP? | [Local interfaces](local-interfaces.md) |

Core `0.6.0` uses semantic and structural contracts `7.0.0`. The file library uses format `2` and identifies each component by its exact revision graph. See the [library manifest](https://github.com/blentry/noema-components/blob/main/library.json) for the published revisions.
