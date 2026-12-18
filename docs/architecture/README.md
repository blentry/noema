# Noema Architecture

Noema compiles and executes an explicitly selected engineering process. Authors and external AI tools supply component definitions, code and local materials. Discovery helps them select components. The compiler follows the calls and bindings present in the definition.

## Kernel

| Module | Responsibility |
| --- | --- |
| `model.py` | `Component`, typed `Program`, canonical JSON, content digests and explicit value selectors. |
| `compiler.py` | Definition validation, port contracts, declared dependencies, recursive calls and open method positions. |
| `semantics.py` | Port and field semantics, explicitly adopted type witnesses, source identity and physical resource declarations. |
| `coverage.py` | Input, output, claim and check mappings for a selected joint implementation. |
| `executor.py` | Step execution, nested frames, bounded control flow, questions, checkpoints and scoped reuse. |
| `ledger.py` | SQLite runs, events, requests, findings, artifacts, explicit workspace registrations, withdrawals and physical state records. |
| `drivers.py` | Python functions, command-line programs and CWL processes with pinned resources and runtime records. |
| `evidence.py` | Claim identity, checks, premises, conditions, conflicts and acceptance expectations. |
| `components.py` | Component packages, library discovery, publication, deliveries and bundles. |
| `reuse.py` | Extraction and checking an explicitly offered replacement. |
| `knowledge_index.py` | Workspace lead metadata and selected source inspection. |
| `api.py` and `interface.py` | The five public entry points, operation schemas, impact queries, explicit withdrawal and lead selection. |
| `reports.py`, `transfer.py` and `delivery_records.py` | Run reports, transfer of pinned programs/materials/records, and immutable delivery receipts. |

```mermaid
flowchart LR
    S[Selected definition] --> C[Compiler]
    C --> P[Program]
    P --> X[Executor]
    X --> D[Drivers]
    X <--> L[SQLite ledger]
    D --> A[SHA-256 artifacts]
    X --> E[Claim judgments]
```

The component format is `noema.component/1`. The library and bundle formats are `noema.library/1` and `noema.bundle/1`. A first local process and an extracted reusable method use the same definition format.

Scientific methods and vocabulary materials belong to ordinary library components under `authoring/`. Their definitions declare their code, resources, calls and checks. The kernel can execute a local definition independently of a cloned library.

## Design Boundaries

- The root component and each method choice are explicit. Discovery pages compact summaries, and inspection reads the selected definition. An unresolved choice becomes a typed question.
- Port contracts keep structure and meaning together. Units and protocol conversions require explicit operations.
- Recursive `call`, executable `run` and typed `ask` compose with `switch`, bounded `repeat` and named `parallel` branches.
- Preview shares runtime binding and control semantics without scientific execution or changes to answers, caches or physical state. Inputs are consumed only when the selected branch needs them.
- Slot mappings explicitly connect input and output names. Port renaming preserves the declared units, protocols, sources and proof responsibilities.
- A run's status records operational progress. Each claim has a separate scientific judgment and evidence scope.
- Pure computations can reuse exact results. Environmental reads and external actions run fresh.
- Digital artifacts, physical material state and simulation provenance retain separate identities.
- Impact queries inspect only explicitly connected workspace projects. Withdrawals are append-only and affect current assessment and new work without rewriting historical findings.
- The core works with local definitions. A cloned library is optional.

Lifecycle validation and a same-source ordinary-code cost audit define the [evaluation scope](../research/evaluating-process-reuse.md). It includes no paid model study and makes no claim of human or AI efficiency gains.

Noema is intended for one person working locally and offline after setup. Local code and files are direct inputs to the work. Account permissions, approval systems and mandatory isolation are outside the product contract.

## Reading Guide

| Question | Guide |
| --- | --- |
| What is a component, Program or run? | [Domain model](domain-model.md) |
| How do I write and connect steps? | [Process definitions](processes.md) |
| How do Python, command and CWL steps run? | [Drivers](drivers.md) |
| How do I resume or revise work? | [Execution and recovery](execution-and-recovery.md) |
| What does a check establish? | [Evidence and assessment](evidence-and-assessment.md) |
| How do I find or transfer components? | [Libraries and artifacts](file-library.md) |
| How do I publish or extract a method? | [Authoring and reuse](knowledge-and-reuse.md) |
| What do clients call? | [Local interfaces](local-interfaces.md) |
