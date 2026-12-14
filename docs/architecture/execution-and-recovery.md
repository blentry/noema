# Execution and recovery

The executor accepts only plans that `check-plan` has marked `ready`. Each run has its own execution IRI and pins the plan digest, initial inputs, dependency graphs, states, actions, checkpoints, and outputs. Resuming with the same execution IRI continues the original workflow. [Implementation](../../src/noema/workflow.py)

## Workflow states

| State | Function |
| --- | --- |
| `Data` | Reads content by its pinned file digest. Depending on the media type, it decodes JSON or passes on a file reference. |
| `Bound` | Runs a pinned entry point with pinned parameters. This can be a pure local call, an external action, or a CWL workflow. |
| `Invoke` | Enters a workflow defined by another component, supplies data through the call's input ports, and checks outputs against the return ports on completion. |
| `Check` | Checks the current data and records the outcome (pass, fail, or unknown) and the basis for the check. |
| `External` | Issues a request using a question and local inputs declared in advance. Checks the respondent's role, the basis for the answer, and the answer port, and records conditions that still need verification. |
| `Guard`, `Loop` | Selects a branch based on the data or repeats a bounded subworkflow up to a nonnegative iteration limit. |
| `Fork`, `Join` | Advances branches in parallel, then checks and merges their outputs where the branches rejoin. Conflicting writes to the same data key are rejected. |
| `Step`, `Final` | Advances sequentially or ends the current workflow. On final completion, the workflow must still satisfy the plan's mandatory checks and output port contracts. |

Before starting, the executor validates the control graph, entry point, data bindings, handoff declarations, loop bounds, and reachability of mandatory checks. Each state transition records a checkpoint and an event. Execution ends when the workflow reaches the outermost `Final`. Whether the computation finished and whether there is enough evidence to accept the result are separate questions.

## Requests and answers

Suppose the workflow knows an instrument's serial number and needs someone to look up its calibration setting. The component declares the handoff in its published workflow as follows.

```turtle
:ask a n:External ; n:question "Which calibration setting was used for this instrument?" ;
    n:input [ n:portName "serial" ; n:dataKey "instrumentId" ] ;
    n:answerPort :profile ; n:resultKey "setting" ; n:next :check ;
    n:respondentRole "author", "ai" ; n:acceptanceBasis "Check the calibration log against the instrument serial number" ;
    n:onUnable "retry" .
:profile a n:Port ; n:concept :Profile ; n:portName "profile" ;
    n:valueType "integer" ; n:min 0 ; n:max 2 .
```

In a `waiting` response, each entry in `handoffs` contains the request IRI, state, result key, question, `context`, inherited `conditions`, concept, `answer_port` (including the graph, port name, and field constraints), `respondent_roles`, `acceptance_basis`, and `on_unable`. The executor takes only the values mapped by `n:input` and gives them local names. Here the context is `{"serial":"S17"}`. With no mappings it is an empty object. The execution graph pins the request and context together.

Resume with the original `plan` and `execution`. The following example shows the value of `resume.answer`.

```json
{
  "request": "urn:noema:workflow:example",
  "respondent": "urn:lab:operator-2",
  "role": "author",
  "basis": "S17 calibration log, line 4",
  "conditions": ["The validity period of the record still needs to be checked"],
  "value": 2
}
```

For `request`, use the exact IRI of this request. `respondent` is the respondent's absolute IRI. Give the respondent's actual role, `author` or `ai`, which must be among the roles allowed by the declaration. `basis` must be a nonempty statement of the actual grounds for the answer. `conditions` is an array of distinct, nonempty condition strings. Use `[]` if there are no additional conditions.

If the respondent cannot complete the task, replace `value` with a nonempty reason such as `"unable": "No calibration record found"`. The `reject` policy ends the execution as rejected. The `retry` policy retains the receipt and reissues the request with a new IRI under the original action budget and deadline. Neither policy generates a result value.

The request stays open if the role is invalid, a field is missing, or the value violates the port contract. The executor commits the answer, action receipt, and checkpoint together. Replaying the same answer causes no duplicate writes and consumes no further budget. The executor compares conditions as sets. Changing the respondent, role, basis, conditions, value, or reason for being unable to answer causes a conflict. An answer supplies material and cannot set the acceptance judgment. Even if an AI declares no conditions, the kernel adds the request IRI as a condition awaiting verification. Passing an ordinary check cannot remove it.

## How conditions propagate

`output_conditions` lists conditions by the actual delivery key and `claim_conditions` by claim IRI. Both include only the items affected. `conditions` collects the conditions on which the current judgment still depends. `unverified` lists the IRIs of unverified requirements, semantic premises, or mapped claims. The execution graph records `n:condition` on data bindings, check evidence, and judgments.

- `Bound` states and checkers combine the conditions on the keys actually passed in. If the internal dependencies cannot be distinguished, every return value carries the combined conditions. A key-value check depends only on the keys it compares. `External` also incorporates conditions from the context. `Invoke` passes conditions through its input and output mappings.
- Choices made by `Guard` and `Loop` affect writes in the region they control, including old values retained because an update was skipped. Once the paths rejoin, the choice no longer affects new, independent computations. Each branch of a `Fork` computes separately. `Join` merges only actual writes. Equal values combine their conditions, while conflicting values still cause an error.
- The plan locates gaps in evidence by component, revision, and claim. A gap that cannot be localized applies to the entire plan. A call to a joint implementation propagates conditions through `n:internalBinding` from `n:fromCoverage` to `n:toCoverage`. The executor treats member outputs it cannot distinguish as potentially affected.

For example, a computation uses an unconfirmed setting to produce a reading while another branch independently reads a reference value. Even if both values are 2, only the reading and claims that depend on it carry the condition on the setting. That condition remains when a later stage uses the reading under a different name. [Dependency and handoff tests](../../tests/execution/test_conditions.py)

A `Check` in a joint implementation identifies the claim it tests with `n:claim`. When the same claim appears in several mappings, the check can list the original mappings it actually covers with `n:coverage :mappingA, :mappingB`. The executor matches them to the plan's mappings for this call by component, revision graph, and set of claims. Without an explicit reference, the evidence can be assigned only if exactly one mapping matches. `n:coverageResult` records the attribution, conditions, and gaps for each mapping. A check from an earlier call cannot serve as evidence for the current call.

## Run and resume statuses

| Returned status | Meaning and next steps |
| --- | --- |
| `waiting` | The workflow awaits an `External` answer or verification of the actual outcome of an external action. Use `resume.answer` for an ordinary handoff. An action awaiting observation includes `reason: outcome_unknown` and `action_key`. Submit the observed outcome of that action through `resume.observed_action`. |
| `limit` | The cumulative state transition count has reached `max_steps`, or the action budget or deadline prevents the next external action. If more steps are needed, increase `max_steps` and resume. The first run fixes the external action limit and deadline. |
| `recheck_required` | A published revision on which the plan depends is unavailable. Once the dependency is available again, the executor checks it again before continuing the unfinished work. |
| `completed` | The workflow has reached its end and the outputs meet the plan's port contracts. `accepted` also depends on checks, historical evidence, and the decisions and activities required by the goal. It is `null` if evidence is insufficient or conditions remain unresolved and `false` if the acceptance criteria are conclusively unmet. |
| `rejected` | A check failed or produced an unknown result, a port contract was violated, or a mandatory check did not run. The execution graph retains evidence of the failure or a record of the missing check. |

`max_steps` caps the cumulative number of state transitions across all resumptions. `max_actions` and the absolute `deadline` constrain external actions and handoffs. Before starting an action, the executor records its intent and a stable action key. If an external action may have occurred before its receipt was saved, automatic retry is allowed only for an entry point that involves no real physical object, explicitly declares idempotence, and can accept the action key. For `outcome_unknown`, submit the observed output for that action key through `observed_action`. A handoff answer cannot substitute for the observation. Submit only one kind of receipt per resumption. [Execution recovery tests](../../tests/execution/test_graph_workflow.py)

On the first run, the executor fills in inputs from the goal facts pinned by the plan. Fixed facts cannot be overridden. Variable parameters must satisfy the original port constraints. If inputs are resubmitted, the executor fills them in again before comparing them with the initial values for this execution. The judgment stores the `decisions`, `questions`, and `activities` required by the goal. Replay does not repeat the decisions. If a goal asks only for a verdict on a proposition, disproving it also settles the question. If it specifies an expected verdict, the outcome must match. A favorable decision cannot offset a failed mandatory check.

A named activity's `name` corresponds to `derivedFromActivity` on a goal position. At runtime, the executor uses `stepPosition` to locate the `Invoke` that returned in this execution. It then traces the deliverable's `origin` back to the event within that call that actually produced the returned material. `derivations[].verified` records the outcome.

The first measurement may match an old value. Two calls may use the same code. A workflow may even take a measurement and then retrieve old data. None of these facts alone establishes that the deliverable came from this measurement. Provenance shows which calls the data passed through. A checker must still verify the computation itself.

The executor interprets `delegated` in the context of the current `Invoke`. A delegated `Bound` inside the call can run with the corresponding effect only if the call declares `pure` or `read`, `delegatedSource` pins the delegated program, and the actual input includes that material. The external action budget still applies when the delegate is called directly, the pinned source is missing, or an enclosing call has an external effect.

## Retrieving deliverables from earlier executions

Even if you requested only a bill, you can retrieve the readings that went into it. Call `discover(output=reading_concept)` and look in `history`. Supply the selected entry's `concept`, `execution`, and `key` as one item in `draft-goal.available`. Use `name` to give it a different name. The `key` is the key bound in that execution and may differ from the concept. For an internal call, the executor generates the key from the invocation event and the local port. There is no need to guess variable names inside a subworkflow.

On the invocation event, `n:returnedBy` points to the return event. `n:returnedOutput` records the declared ports the call actually wrote to, with the material digests, origins, and conditions. A check on the same material and its origin must have passed during that call. Even a rewrite with an identical value requires a fresh check. A public projection also requires a connection that actually ran and a path through `n:projectFrom` back to the checked original. `source_event` identifies the call that produced the output. Two projections from the same call can therefore share a source, while two calls to the same component remain distinct.

Discovery excludes unfinished executions, temporary keys, calls that never returned, and unchecked return values. Once an execution has ended, independently returned items with complete evidence remain usable even if the overall goal was unmet. Handing off an entire stage through `previous_execution` still requires that stage to have succeeded or completed with explicit conditions.

The checked plan pins sources with `n:stageInput`. At runtime, the executor reads only these bindings and checks the execution, plan digest, ports, and materials. Later runs cannot change the selection. The execution graph's `n:inherited` preserves the original call, checks, judgment, and conditions without recording a new production activity. A delivery-only plan with no new checks can rely on historical evidence for acceptance only if every final position inherits an unchanged, unconditional result supported by evidence. An ordinary input cannot borrow the evidence for a checked material even when their values are identical. Withdrawing an original dependency prevents further reuse and leaves the original execution record intact. [Delivery and replay counterexamples](../../tests/execution/test_historical_deliveries.py)

### Automatic reuse across branches

The search for eligible returns can span studies within the same project. With `revises` and `inherit: true`, the search gives priority to the chain of parent goals. By default, a candidate depends on every position the call actually received. The search traces those dependencies through intermediate deliverables and connections to the original facts. For each position, `dependencies` stores a digest of the fact's contract, source, and value.

Pure computations can ignore differences in the goal IRI used as the default source. Explicit sources must match. If a read or external operation depends on a default source, its result cannot be reused automatically across independent studies. Internal calls conservatively inherit the entire set of dependencies of the enclosing call. Results are ineligible for automatic use if they lack verifiable facts, depend on open parameters, or carry unresolved conditions. On `n:stageInput` and `n:proofSource`, `n:usesGraph` records the revisions on which each item depends. These records identify the items actually affected by a withdrawal. [Cross-study reuse and activity counterexamples](../../tests/execution/test_research_history.py)

Explicit supplies take priority. Earlier deliverables with the same key or concept are no longer added automatically. When a port with `n:preferGiven true` takes an input from a default source, `default_for` also records which explicit supplies must be absent for the default to apply. This dependency propagates downstream. For example, explicitly supplying a settlement price later invalidates the earlier bill. The same run that produced the default price can still supply an independent trajectory. For each position, the search takes the unique eligible source from the nearest generation. It does not break ties.

Both executions and inherited bindings record `n:simulation`. At the point of use, the executor checks the flags on the plan, execution, and source. A real-world goal cannot reference simulated physical objects or simulated readings, even by explicit execution and key. When a fact's source points directly to a simulated execution or an event in it, the same check applies to the original flag. A simulation goal can reference simulation records with complete evidence. Missing or inconsistent execution flags cannot support a claim of an observation in the field. For plain-text sources, the system preserves the statement and its attribution. That alone cannot establish that a measurement took place. [Dependency and exclusion counterexamples](../../tests/execution/test_historical_branches.py) · [History filtering](../../src/noema/history.py)

### Searching execution history

The executor commits the terminal checkpoint and the information needed for historical lookup together. Discovery looks up deliverables by `n:actualConcept` and subclasses. For a revised question, the search narrows the candidates using `n:historyAnchor`, the digest of the first fixed fact for each deliverable, then checks every position in `n:inputDependencies`. Results without inputs use a separate empty key. When rechecking an earlier judgment, the search also looks up `n:proposition` to find new evidence for the same proposition even if the certificate differs.

These RDF index entries travel with the execution graph. `history.index_rows(store, execution)` can recompute them from checkpoints, calls, and the plan without writing to the store. `catalog.metrics()` reports the number of candidate executions matched in `history_candidates` and the number of times the original deliverables were retrieved in `history_reviews`. Checking the same execution separately during planning, execution, and other phases results in multiple reads.

After a match, the system still checks the original return, the provenance of the call, check events, material digests, fixed facts, applicable assumptions, rule versions, and withdrawal status. It revalidates input contracts and concrete values at the point of use. The execution's `n:revision` pins the plan and program graphs. Its `n:rulesDigest` covers the same verification rules used for qualification. Once those rules change, the earlier execution can no longer supply proofs accepted under the current rules.

## Physical resource states and reservations

A sheet of paper trimmed from 100 mm to 98 mm wide is still the same sheet, but its original 100 mm state is no longer available. Use `n:subjectInstance` or `n:subjectResource` to identify the object and `n:resourceState` to identify the state. A state IRI denotes a particular state. Port constraints and actual checks verify dimensions and units separately.

```turtle
:stock n:concept :Sheet ; n:portName "stock" ; n:subjectInstance :P17 ;
    n:resourceState :untrimmed .
:trim n:inputPort [ n:concept :Sheet ; n:portName "raw" ; n:subjectVariable :s ;
    n:resource "consumable" ; n:resourceState :untrimmed ] ;
    n:outputPort [ n:concept :Result ; n:portName "width" ; n:subjectVariable :s ;
    n:resourceState :trimmed ; n:unitCode "mm" ; n:min 98 ; n:max 98 ] .
```

`n:resource` describes the use on this occasion. Reading a record uses `information` and leaves the sheet available. Measuring it uses `exclusive` and returns the sheet unchanged when the call ends. A `consumable` use ends the old state, with or without a successor. An exclusive use also ends the old state if it declares a new state for the same object. When the receiving port omits the use, it inherits the source declaration. A state declared on its own defaults to exclusive use. Declaring exclusive or consumable use without a state selects the object's unique initial state. Use the same object IRI to identify the same physical object across projects.

Checking a plan does not reserve physical objects. On entry to `Invoke`, the executor checks the object again and reserves it until the call ends. Even a plan that only delivers an existing object must recheck it before delivery. During actual execution, the executor searches the execution graphs of all projects in the same workspace for reservations and states that have ended. `n:resourceUse` links to the invocation event, and `n:reservation` records the object and the planned state. The executor commits `n:consumedState`, `n:establishedState`, and `n:releasedBy` with the checkpoint. Conflicts yield `resource_occupied`, `resource_consumed`, or `resource_state_conflict`.

If the measured width is 97 mm, a failed check neither restores the 100 mm state nor records the 98 mm target as the measured result. If the action receipt is lost, the reservation remains in force. Submit the observed result on the original execution using the original action key. Changing the goal, project, or execution ID cannot bypass the reservation.

When a goal declares `n:simulation true`, each execution has independent simulated states and leaves the real records unchanged. Choose an implementation that simulates the device. The flag cannot turn a device driver into a simulator. The kernel can check only recorded changes. [Physical resource states](../../src/noema/resources.py) · [P17 counterexamples](../../tests/execution/test_resource_states.py)

## Native Python and CWL

Native implementations can call subcomponents. A `Bound` state can also pin a CWL 1.2 workflow and its resource files for execution by the local `cwltool`. Noema records the engine version, file digests, inputs and outputs, action receipts, and execution results. [CWL adapter](../../src/noema/cwl.py)

Python `Bound` states and source code checkers can declare package modules and resources with relative paths. The executor verifies the content digests of the source and resources before reconstructing the relative directory layout in a temporary tree. The implementation can then read pinned materials using paths within the package. The entry point keeps the name `__entry__.py`, and modules keep their respective `.py` paths. Resource names must be relative file paths. After normalization, no file path may overlap another. The executor recursively resolves single-field objects of the form `{"@id":"urn:noema:blob:sha256:…"}` in inputs or parameters to bytes. Usage events record the corresponding digests. CWL resources follow the pinning rules for CWL file or directory objects.

CWL manages the workflow inside one implementation. Noema manages the checked outer route, stages, action budget, state recovery, and acceptance. To resume the same stage, use the original execution IRI. A new stage references the preceding execution through `previous_execution` and can continue from accepted results or completed exploratory results with conditions. It inherits only the deliverables bound by the plan. The executor reads their actual values and conditions under the original keys, checks the concepts, ports, and revisions, and prevents the caller from overriding them. An execution cannot supply deliverables if it is unfinished, was rejected, or has neither an affirmative judgment nor grounds for conditional use. [Stage tests](../../tests/planning/test_route_stages.py)
