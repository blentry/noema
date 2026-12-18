# Evaluating Engineering Process Reuse

The evaluation scope covers lifecycle correctness and a same-source ordinary-code cost audit. It includes no paid model study. These checks cannot establish human or AI efficiency gains. [Product scope](../architecture/README.md)

## Lifecycle Checks

Follow one process through its first result, a changed criterion, changed inputs, a method replacement, reopening and transfer to another project. Verify values, sources, required checks, conditions and actual reuse at each step.

Include missing inputs, an unresolved method choice, invalid supplied values, unused branches and nullable values. Check that preview separates unresolved work, deferred computation and errors without executing scientific code or changing answers, caches or material state.

Check renamed method ports with explicit total mappings, nested dynamic selections and extraction of a completed invocation. Reopen an input with new data and source provenance. A reusable definition must preserve its verification responsibilities.

## Same-Source Cost Audit

Use the same scientific source files, algorithms, inputs, references and environment for the Noema process and an ordinary-code implementation. Keep orchestration and checking code visible. Record setup and authoring alongside subsequent work.

| Measure | Record |
| --- | --- |
| Correctness | Outputs, independent references, counterexamples and applicability limits. |
| Safety of conclusions | Incorrectly accepted claims, missing premises, lost conditions and substituted sources. |
| Declarations | Definition, wiring, checking and source declarations required for each task. |
| Execution | Actual new calls, check events and reuse links to original events. |
| Resources | Wall and monotonic time, process launches, artifact reads and stored bytes. |
| Maintenance | Initial component authoring, reference preparation, contract revisions and future updates. |
| Transfer | Selected methods, pinned assets, reopened inputs and the receiving project's checks. |

Use fixed inputs and scoring rules. Include failed and incomplete attempts. Separate setup cost from repeated-task cost and report the complete lifecycle total. Account for library work and custom ordinary-code caching wherever used.

One lifecycle or cost result applies only to its recorded source, environment and task. It does not measure engineering judgment, usability or general human or AI productivity. A correct deliverable alone does not establish a reduction in work.

## Cross-Project Accumulation

The [three-project example](https://github.com/blentry/noema-components/tree/main/examples/accumulation) carries a sampled-window assessment from a rotor to a heating schedule, then a finite schedule comparison to two coupled tanks. These are simulated tasks. The kernel receives ordinary explicit processes. The physical models, applicability restrictions and balance checks belong to their respective examples.

Compare three paths in new directories: the existing library plus reusable predecessor files, that library plus frozen method packages, and ordinary Python with the same numerical programs, checks and persistent caching. A predecessor's source and wiring remain available to the file control. Importing a reusable function, submitting changed facts or generating a declaration automatically is not a manual rewrite. Identify repeated responsibilities in actual source and bindings; keep work shifted into preparation, testing or maintenance visible.

Judge a method's incremental value separately from the value of the execution architecture. A newly packaged method must have a subsequent consumer using the exact checked revision, an independently verified result and demonstrably less repeated work than the file control before library admission. A tie or inconclusive result leaves the package in the example. Stronger provenance and higher runtime costs are separate observations, not substitutions for a reduction in repeated engineering.

## Evidence Limits

A checker can share errors with the subject calculation. Reuse can carry those errors into later tasks. Independent references, counterexamples, uncertainty and applicability limits therefore remain part of the assessment.

Identical values or quantity names do not establish a common source. Read the actual bindings and events when attributing reuse. A receiving process must establish support for its own scoped claims. [Evidence contract](../architecture/evidence-and-assessment.md)
