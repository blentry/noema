# Execution and Recovery

## Run Lifecycle

`advance` starts, resumes or revises an explicit process. `start` chooses a component or inline definition and supplies inputs and sources. `resume` continues the saved frames of a run. `revise` creates a new run from a base with explicit changes.

| Status | Meaning |
| --- | --- |
| `running` | The executor is advancing the declared process. |
| `waiting` | A typed answer, method selection or observed external outcome is needed. |
| `limit` | A declared execution bound prevents further work. |
| `interrupted` | The recorded owner ended before the run completed. |
| `completed` | The process returned its declared outputs. Read claim judgments and acceptance separately. |
| `failed` | An execution or contract error prevented completion. Recorded diagnostics remain available. |

`mode="preview"` validates the selected process and exposes unresolved positions. `mode="run"` executes it. Preview does not carry out the component's commands or external actions.

## Checkpoints and Requests

The SQLite ledger stores runs, ordered events, nested frames, questions, findings and artifact references. Frames record the next step and previously obtained results for each invocation, branch and iteration. A resume continues from those checkpoints.

A request key identifies one exact request payload. Repeating that key with the same payload retrieves its recorded receipt. Reusing the key for a different payload is rejected. Use a new request for an answer, revision or changed execution limit.

A run pins its Program snapshot. Resuming a declared typed method slot validates the selection, records `method_selected` and pins the extended snapshot before the call. Changing an already selected method or extending the process beyond that slot uses `revise`. Keep the original run as the record of what actually happened.

## Cache Identity

Only pure computations are eligible for automatic result reuse. Their identity includes exact input values, source and port contracts, code and resources, applicable conditions and runtime environment. Unchanged work can remain reusable when another independent input or check changes.

The new run records a reuse event pointing to the original event and run. Reuse preserves conditions and source identities. Equal values from different experiments do not establish equal provenance.

Environmental reads and external actions run fresh. Cache availability does not establish a scientific claim. Required checks, premises and scope still determine each judgment.

## Questions and External Outcomes

Questions retain their ID, purpose, answer contract and context. Resume with an answer tied to that question, including the respondent and basis. A choice records an explicit selection. An assumption remains a condition. A fact or evidence answer needs provenance appropriate to its claim.

An external action can start before the process is interrupted. When its outcome is missing, recovery asks for the observed outcome of that action. It preserves the started event and avoids silently repeating a possibly completed physical action.

The recovered observation references the original action, its inputs and the recorded answer. Reassessment checks those links. Conclusions depending on an unverified observation remain conditional. Withdrawing the observation source leaves those conclusions unknown.

## Bounds and Physical State

Finite limits bound call depth, executed steps, calls and driver time. Repetition also declares `max_iterations`. Exhausting a bound leaves unfinished work and its reason visible.

For a one-step pause, pass `limits={"steps":1}` to `advance`. After restarting the service, resume the returned run with a new request and a larger step bound. The ledger retains its pinned Program and completed events across service instances.

Digital artifacts live under `.noema/objects/`. Physical reservations, state transitions and consumption are separate records. When a workspace is supplied, shared physical state is stored in its `.noema/physical.sqlite3`. Simulation state occupies a separate simulation domain. A simulated object or observation cannot silently establish real inventory or real-world evidence.

Use [inspect](local-interfaces.md) to trace events, pending questions and findings before continuing interrupted work.
