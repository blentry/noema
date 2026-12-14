# What does an execution prove?

Read the individual claims in `claim_results` before looking at `accepted` for the goal. Suppose an AI suggests setting an instrument to 2 and an independent lab log also records 2. This supports the claim that the setting agrees with the log. It does not establish that the instrument has been calibrated. The AI remains the source of the original answer, and that attribution stays visible whenever the original value is used again.

In the execution graph exported by `inspect`, follow these relations to trace a judgment back to its premises, execution steps, and check results.

| Start at | Follow | What to look for |
| --- | --- | --- |
| The current `WorkflowRun` | `n:executesPlan`, `n:usesGraph` | The plan and its pinned dependency graphs. |
| The current execution | `n:event` → `n:state` | The state executed at this step, the event sequence number, and the action key. |
| An action event | `prov:used`, `prov:generated` | The inputs or source files the action used and the artifacts it generated. Follow `portName` and `artifact` on `n:artifactBinding` to the named port and the digest of the bytes. |
| The execution | `n:judgment` → `n:evidence` | The `CheckEvidence` cited by the judgment. It identifies the check state and `outcome` and may also identify a claim, checker, and reference source. |
| The overall judgment | `n:claimJudgment` → `n:claimInstance` | The invocation, graph revisions of the component and implementation, coverage mapping, scope of applicability, actual keys, artifact digests, and `n:origin`. |
| An individual claim judgment | `n:proof` → `n:evidence`, `n:premise` | The check events and premise instances used in each proof. The judgment's direct `n:evidence` references identify the evidence selected for this conclusion. |
| A judgment | `n:accepted`, `n:missingCheck`, `n:unverified` | Whether the result passed, which mandatory check has no record of passing, and which claims or semantic premises still need verification. |
| Output bindings, check evidence, and judgments | `n:condition` | Which results depend on premises that have yet to be established. |

A handoff answer can propose a new solution or state that the respondent cannot complete the task. `basis` records the respondent's grounds for the answer. An AI answer carries the request IRI to mark it as awaiting verification. Conditions propagate along the actual data and control dependencies. Consult `output_conditions` for the affected results and `claim_conditions` for the affected claims. A result completed with conditions can support exploration in the next stage. Passing a check alone does not turn it into unconditional evidence.

A `Check` can compare values by key or call a checker. Checker return values `True`, `False`, and `None` map to `pass`, `fail`, and `unknown`, respectively. Both `fail` and `unknown` end the run as `rejected`. A mandatory check affects the final judgment even if a branch skips it. A plan that lacks qualification evidence or a semantic basis can run for exploration, but the judgment retains `unverified` and cannot return an affirmative `accepted`. A workflow with no checks and no unverified gaps can reach its end with `accepted: null` in the protocol response. A subcomponent called separately must satisfy its own checks during that invocation. Workflow completion, the checks on the current artifact, and an applicable conclusion from another experiment each have their own evidentiary basis. [Execution and judgment](../../src/noema/workflow.py) · [Tests for skipped checks and replay](../../tests/execution/test_graph_workflow.py)

## Claim judgments and acceptance

A goal or a handwritten plan can use `n:acceptance` to reference one or more named claims. Each required current instance must pass. A missing instance counts as `unknown`. Conditions that affect only other claims do not prevent these requirements from passing. Execution errors, skipped mandatory checks, and missing evidence required by the plan still affect the overall judgment. Without `acceptance`, the overall judgment combines the checks actually performed, unverified items, and conditions on the deliverables. A component's written promise does not automatically count as a check.

Each entry in `claim_results` contains `claim`, `judgment`, `verdict`, `conditions`, `evidence`, and `proofs`. Checks that actually ran also report `invocation` and `bindings`. Several instances can share a claim name, so storing results by name alone can overwrite them.

- `pass` means there is unconditional support.
- `conditional` means the conclusion still depends on premises.
- `unknown` means the available evidence is insufficient.
- `fail` means there is a counterexample.
- `conflict` means the same instance has both support and a counterexample. The judgment retains the evidence on both sides.

If the tested value is replaced before the call returns, the new source needs a new proof even when the content is identical. The old instance points to the new one through `n:supersededBy`.

In the following fragment, `sample` is the value under test. A separate `Data` step reads `reference` from a pinned material. Use `n:checker` on the claim to supply a default checker or on a particular `Check` to select the checker for that comparison.

```turtle
:goal n:acceptance :matchesLog .
:matchesLog n:scope :bench ; n:portName "sample" ; n:checker :compare .
:verify a n:Check ; n:claim :matchesLog ; n:independent true ; n:next :done ;
    n:input [ n:portName "sample" ; n:dataKey "setting" ],
            [ n:portName "reference" ; n:dataKey "labLog" ] .
```

An ordinary check that names no port under test covers all its actual inputs. An independent check must name the port under test. Declaring `independent` alone cannot discharge a condition. The check must actually receive a separate pinned reference whose provenance does not overlap that of the tested value. The checking code must not reuse the computation under test.

A successful independent check can add a proof that no longer relies on the original guess. Conditions on the control path, the reference, and other inputs remain. The original answer, data bindings, initial check, and other claims stay unchanged. The kernel checks the provenance links it can trace. Establishing whether a checker actually tests the scientific claim still requires review of its code and materials.

A claim or check can declare prerequisite claims with `n:premise`. Each premise needs support for the same invocation, mapping, scope, and actual bindings. Its conditions and evidence travel with the proof. Derivation starts from evidence already obtained. A cycle of references alone cannot establish any of the claims. Conditional results retain their conditions after projection, conversion, or renaming through `stageInput`. Each pair of `fromExecution` and `fromKey` identifies a historical source. [Proofs for individual claims](../../src/noema/claim_proofs.py) · [Counterexample tests](../../tests/evidence/test_claim_proofs.py)

## Propositions and their evidence

A component's `assertions[].arguments` maps each named argument to a local port. The form `"candidate"` selects the entire value, while `{"port":"candidate","pointer":"/point"}` selects only the candidate point. `decisions[].identity` includes the relation, scope, semantic contract of each argument, and digest of each selected value. The port contract preserves object identity. The digest of this structure determines `proposition`. The method revision, proof materials, and actual events are recorded separately in `evidence`. When another solution is submitted as a counterexample for the same point, `materials` can change while the identity of the optimality proposition stays the same. Reusing an earlier proof requires a separate check of its full input dependencies.

An assertion can use `premises` to specify prerequisites that must all hold together. Each has a `relation`, a `scope`, `arguments` mapped to local input names of the method, and an optional `expect`. The required verdict defaults to `pass` and can be set to `fail`. See `evidence[].requirements` for the actual proposition, required verdict, and source of the check for each premise. Conditions propagate to the proof that relies on them. If a premise lacks evidence or has the wrong verdict, other independent proofs can still hold. Opposing unconditional evidence creates a conflict. While verification of the evidence pinned by the plan is incomplete, no single piece of that evidence suffices for unconditional support. Additional decisions needed to establish a conclusion appear separately under `premises`. Goal acceptance checks only the questions originally asked, one by one.

Call `inspect` with the execution graph and `current: true`. `recheck.then` preserves the acceptance result, decisions, and questions as they stood at the time. `recheck.now` checks the existing deliverables and proofs again using the methods adopted for the original question. If you specify a work receipt, each execution in it is rechecked separately. For each proposition, `now.changes` lists the original and current judgments, grounds that have lost validity, new proofs, and counterexamples. Withdrawing a method can resolve a conflict or leave a conclusion with no support at all. This read operation neither calls components again nor modifies the earlier execution.

When a new certificate arrives for the same candidate point, the checker can use the entire certificate. Rechecking verifies the point using the originally declared pointer and argument contracts, then compares the remaining dependencies, sources, and scientific assumptions. Each proof's `materials` references the materials actually used in that check. Other fields in the new certificate cannot overwrite the original computation result. The system validates input structure at the point of use. Only the relevant semantic properties and argument digests enter the identity of the proposition for those inputs. [Proposition and withdrawal counterexamples](../../tests/evidence/test_proposition_support.py)

### Resolving a narrower condition

When a specialist method returns `unknown`, it can include in `questions` a condition sufficient to decide the original proposition. `condition` has the same structure as a decision requirement. `given` supplies the arguments already known. `branches` lists only the directions of inference the checker has verified. Each branch must specify a `verdict` and a `basis`. If only one direction has been verified, the other remains unknown. `concept` preserves the option of obtaining the concrete value directly.

In the two-day water allocation example, the second day's unit price lies between 2 and 5. A better allocation at a price of 2 has already refuted the universal claim. Whether the allocation is optimal at the actual price is a separate question. The water exchange certificate and an independent check show that it suffices to know whether the unit price is at least 3. A tie at 3 is allowed. If the first day's external purchase has already taken place as recorded in the receipt, that day's choice is fixed and the threshold price in this example drops to 1. An exact cost still requires enough information to determine the bill.

An answer to a condition must match the same relation, scope, named arguments, and pinned values. A verified answer from a specialist method retains the original check event. An external answer preserves the question, source, respondent, role, basis, and conditions. An AI suggestion automatically carries the question identifier as a condition awaiting verification. A derived proof stores the answer used and the grounds for the branch in `evidence[].condition_answer`. The original proof remains available. Opposing unconditional proofs yield `conflict`. [Condition tests](../../tests/evidence/test_decision_conditions.py)

## Tracing evidence for a joint implementation

`n:internalBinding` describes how information moves inside an implementation. In the execution graph, `n:coverageResult` distinguishes the checks, conditions, and gaps for each mapping. When different members have claims with the same name, check the obligations by mapping. A shared check must identify the mappings it covers.

First find the selected joint implementation and its `n:coverage` mappings in the plan. Then locate the event in the execution graph that actually entered that `Invoke`. Each mapping node in the plan identifies the claims it covers through `n:component`, `n:componentGraph`, and `n:claim`. The actual invocation event references the plan's mappings through `n:coverage`. Follow `n:evidence` from the final judgment to the check evidence. Its `n:claim`, `n:coverage`, and `n:outcome` show which check produced which result for each promise.

When the joint implementation returns, mapped claims without a successful supporting check in this invocation go into `unverified`. For example, if one import delivers both a mass value and a timestamp, evidence checking the mass supports only the corresponding claim. The timestamp and the correct pairing of the two still need their own applicable checks. A substep skipped in a branch cannot count as executed merely because it is part of the component. [Writing coverage mappings](knowledge-and-reuse.md) · [Execution and recovery](execution-and-recovery.md)

## How qualification cases use independent references

`assess` takes a pinned `QualificationCase`. The workspace locates the unique graph defining the case, the component revision, and the declared materials and dependencies. It retrieves the inputs, reference materials, and checkers locally. The checks cover the port conditions, objects, units, input bounds, and reference sources declared by the case. Once the interface requirements are met, the same runner executes the component and the case checks. It saves the assessment graph, judgment, and a reference to the actual execution. [Qualification assessment](../../src/noema/assessment.py) · [Assessment cases](../../tests/evidence/test_assessment.py)

The planner compiles the case's `acceptance` requirements into the actual plan. Steps that check return values use `n:assessesInvocation` to identify the call under test. For a `projectFrom` output, a connection step extracts the value from the actual output and checks the port contract. The qualification judgment references the specific run judgment through `n:executionJudgment`. Use `execution_judgment` in the receipt to trace it back. Failure of a conjunction does not refute every constituent claim. Claims that lack support are ineligible for reuse.

The qualification graph pins the execution graph with `n:executionDigest`. Reuse requires checking the graph digest, the specific proofs, and the scope of applicability. When applicable judgments disagree, `entails` returns `conflict` and the `judgments` on both sides. It cannot select one side and report a pass.

A qualification checker can pin `n:module`, `n:resource`, Python distributions, and executables. Noema passes these dependencies to the assessment workflow and reconstructs resources at their declared relative paths. SHA-256 still pins the resource bytes, and the execution graph retains the record of checker use. The checker reads packaged files relative to the directory containing its own `__file__`.

To check independence, Noema compares the material digests of the checker's entry point, modules, and `.py` resources against those of the entry points, modules, resources, and materials in nested parameters of all reachable computation steps. It returns `same_source` if it detects reuse of checker code. Two algorithms can each use the same raw observations. The case's provenance provides a separate check on the independence of data acquisition.

A case can expect success or expect invalid input to be rejected at a specific stage for a specific reason. Read `status`, `positive`, `stage`, `code`, and `scope` together. A negative case rejected as expected can be marked `passed` with `positive` set to false. Evidence eligibility depends on factors such as whether the independent reference and the code under test share a source, whether the input and the reference share an acquisition source, and whether there is sufficient measurement evidence. Historical checks on a published graph also have their own scope of applicability. [Assessment semantics](../../src/noema/assessment.py)

For a claim of physical accuracy, trace the specific object measured, unit, acquisition, instrument, calibration, and uncertainty. Compare the outputs in the same coordinate system. Let d be the absolute difference, u the bound on the reference's absolute error, and t the allowed deviation. If d + u ≤ t, the entire error interval lies within tolerance. If d − u > t, the entire interval lies outside tolerance. In the remaining cases the interval overlaps the tolerance boundary and the conclusion is unknown. [Measurement criteria](../../src/noema/verifiers/measurement.py) · [Measurement evidence tests](../../tests/evidence/test_measurement_evidence.py)

A goal can declare prerequisites for reusing evidence through `n:requiresEvidence`. These include the component revision, implementation, claim, kind of evidence, assessment dimension, and scope of applicability. The planner looks for actual judgments that cover that scope and records any gaps and their reasons in the evidence judgment. When a scope certificate is available, the verified bounds govern the use of affine intervals. Finite population sampling preserves the sampling assumptions and the original result. The goal must explicitly accept a conditional conclusion.

## Using specialist verifiers as ordinary components

A qualification case pins the component graph under test, the actual implementation graph, the example, the independent reference, the verification method, the claim, and the scope. A component's own entry point and a separate implementation use the same ports, effects, and mandatory checks. A component typed only as a member of a domain-specific subclass of the component class is also eligible for assessment. The current semantic scope supplies the basis for its type.

An empty project has no methods installed by default. Pass `foundations: true` to `open-project` to register the [declarations shipped with the core](../../src/noema/datasets/semantic/verifiers.json), their implementations, and the [output checkers](../../src/noema/verifiers/checks.py) in the project. Repeating the call returns the same revisions and requires no shared library. Registration establishes availability only.

For a measurement example, pass `relation: "urn:noema:check:measurement.within_tolerance"` to `discover` to find the method, ports, revision graph, and `assertions`. Supply the following arguments to `draft-goal`, publish the goal, then call `propose`, `check-plan`, and `run` in order.

```json
{
  "goal": "urn:bench:guard-band",
  "adopt": ["urn:noema:verifier:measurement:2"],
  "available": [
    {"concept": "urn:noema:verification:AbsoluteErrorObservation",
     "value": {"observed": "5.7", "bound": "0.2", "tolerance": "0.5"}},
    {"concept": "urn:noema:verification:Prediction", "valueType": "number", "value": 6}
  ],
  "decide": [{
    "relation": "urn:noema:check:measurement.within_tolerance",
    "scope": "urn:noema:scope:absolute-error-bound",
    "arguments": {"observation": "urn:noema:verification:AbsoluteErrorObservation",
                  "prediction": "urn:noema:verification:Prediction"}
  }]
}
```

This question checks only the numbers. The result `0.3 + 0.2 = 0.5` meets the tolerance exactly. It does not establish that the instrument was calibrated. A physical verification case must also pin and check the measurement provenance described above.

Similarly, the integer affine method checks a single direct expression. It extends the conclusion to a closed interval only when the input port, output port, and witness value all match. The same method determines scope containment and overlap.

The finite population method checks the population digest, the ordered sample, and each binary observation. It computes the hypergeometric tail probability exactly. Even when the result meets the threshold, two `conditions` remain. The sample must have been drawn with equal probability and without replacement before observation. Each sampled unit must have exactly one correctly classified outcome, with none missing. Reuse requires the goal to accept the conditions explicitly. The original conditions remain on record.

### Adding a project method

The core manifest needs no changes. Pin the implementation and checker with `blob`. Specify the entry point and `checker` in the ordinary `execution` declaration for `draft-component`, and use `assertions` to declare where to find the verdict. For example, the two inputs to a gain check have the same concept, so the declaration must distinguish the stimulus from the response.

```json
{
  "assertions": [{
    "relation": "urn:test:gain-within-limit", "scope": "urn:test:positive-gain",
    "arguments": {"x": "stimulus", "y": "response"},
    "output": "report", "pointer": "/gain"
  }]
}
```

`report.gain` returns an object containing `verdict` and optionally `conditions` and `questions`. After publication of the knowledge graph, the goal uses `adopt` to select the exact graph revision. Its `decide.arguments` reference the input positions for this question. When the goal asks only whether a condition holds, a verified `fail` also answers the question. It cannot satisfy an explicit `expect: "pass"`. Merely declaring `assertions` cannot establish the output. The return value must actually be checked, and the checker itself must succeed.

### Pinned qualification cases and reuse

To add a check of a fixed qualification claim, point `n:adopt` and `n:usesGraph` on the `QualificationCase` to the same method revision. Point `n:verifier` to the component. Use `n:verifierVersion` to pin the version and `n:verifierDigest` to pin the `sha256:` digest of the entry point code. For the bundled methods, `noema.verifiers.descriptor` supplies these fields. When a certificate is required, the case provides `n:certificate` and the independent reference checker must confirm both the scope and the certificate. The qualification inputs for the bundled methods come from checked, pinned materials, coordinates, and actual outputs.

For a project method, the case also declares one decision in `n:decide` (an `rdf:JSON` array). The relation must match the claim's `n:predicate`, and the scope must match the method's assertion. In the example above, set `arguments.x` and `arguments.y` to the IRIs of the input and output ports of the component under test, respectively. Bind all verification inputs and test at least one actual output. This mechanism supports only the existing fixed scope. It cannot extend that scope. To reuse the result, the goal must also adopt this revision of the project method. A check from the wrong revision, a method the goal has not adopted, or a withdrawn method cannot support either a positive or a negative conclusion for that goal.

After the independent reference check, the qualification plan runs an ordinary `Invoke`. The [same assertion evaluator](../../src/noema/inquiry.py) produces a `decisionRecord`. An error in the verifier itself leaves qualification unknown and provides no counterexample against the component under test. The `verifier` and `decisions` in the `assess` receipt trace back to the adopted graph, actual events, result artifacts, and check evidence. The assessment graph pins the version, graph digest, and execution digest together.

To compute `rulesDigest`, concatenate the raw bytes of the files in the order given by `_RULE_FILES` in [assessment.py](../../src/noema/assessment.py), then take the SHA-256 digest. The offline audit reads this list and the `_ORACLE` literal directly. [Complete project cases and counterexamples](../../tests/evidence/test_verification_methods.py) · [Scopes and certificates](../../tests/evidence/test_qualification_scope.py)

Follow the plan's dependencies to find the adopted assessment graph, judgment, verifier, and sources. If an adopted assessment graph is withdrawn, `impact` identifies affected plans. They need to be rechecked before a new execution starts. Materials for alternatives that were not selected stay in the proposal record. Receipts for completed executions preserve the facts observed at the time.
