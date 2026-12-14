# Decisions and activities

In the same project, you might ask for the bill, request a fresh calculation under current conditions or ask whether the bill is within budget. Each request calls for different evidence.

| `draft-goal` requirement | What satisfies it | Can earlier work count? |
| --- | --- | --- |
| `requires` | A delivery that meets the contract at the specified position | Yes, after checking the delivery's dependencies and provenance. |
| `activities` | A call that actually ran and returned during this execution | The call must be new. It may consume existing results. |
| `decide` | An adopted method's judgment on the same proposition, backed by evidence | Yes, after rechecking applicability. |

You can use these requirements separately or together. They describe what the current goal requires. The same component can serve different roles in other goals. `acceptance` checks instances of named claims in an execution. `requiresEvidence` sets the threshold for using existing qualification evidence. Both requirements still apply when you add `decide`.

## Choosing a method for a question

Suppose the original goal `urn:site:bill` required only a comparison of electricity costs. The run has finished. You now want to know whether the unrounded cost with storage enabled is at most 55. Use `discover` with `relation: "urn:noema:relation:within-cost-ceiling"` and check the billing unit, metering point and decision criterion. Once you have chosen the method, you can use these `draft-goal` arguments. The example omits the common `project_root` field.

```json
{
  "goal": "urn:site:budget",
  "revises": "urn:site:bill",
  "inherit": true,
  "available": [
    {"concept": "urn:noema:concept:StorageCostCeiling", "value": {"max_active_cost": 55}}
  ],
  "adopt": ["urn:noema:component:storage-cost-ceiling:6.0.0"],
  "decide": [{
    "relation": "urn:noema:relation:within-cost-ceiling",
    "scope": "urn:noema:component:storage-cost-ceiling/scope",
    "arguments": {
      "bill": "urn:noema:concept:StorageGridCostComparison",
      "budget": "urn:noema:concept:StorageCostCeiling"
    }
  }]
}
```

`arguments` maps each argument name to a data position. Unless you name a position explicitly, its key is the concept IRI. The example inherits the original delivery requirement. The bill can come from a new call or from a checked output of an earlier execution. You can leave the historical key to the planner.

`adopt` identifies the exact method revisions you agree to use. Adopting a method neither runs it nor checks its results. A route with no new calls is possible only when the previous context and evidence still apply. Submit the route from `propose` to `check-plan` even when the selected `calls` array is empty.

On the component side, the author maps the relation's named arguments to local ports in `draft-component.spec`. This excerpt shows the `assertions` for the same method.

```json
[
  {
    "relation": "urn:noema:relation:within-cost-ceiling",
    "scope": "urn:noema:component:storage-cost-ceiling/scope",
    "arguments": {"budget": "request", "bill": "bill"},
    "output": "report",
    "pointer": "/value/decision"
  }
]
```

`output` names the checked output port. `pointer` locates the judgment within that value using JSON Pointer. Omit it to read the entire value. The returned judgment includes `verdict` and may include `basis`, `conditions` and `questions`.

Checks can use references, certificates and auxiliary inputs without making them arguments of the proposition. For example, two proofs can address the optimality of the same water allocation plan under the same facts and prices. Replacing a certificate leaves the question unchanged, but you must check that the new certificate applies.

## Evidence and acceptance

`decisionPlan` pins the arguments, the sources for each decision and the positions of the requested activities. Each actual `Invoke` has a `stepPosition`. Its return record links `returnedOutput` to the materials and check events. `decisionRecord` keeps each decision with its evidence.

The identity of a proposition depends on the relation, scope, named arguments, objects and semantic contracts of the original ports. By default, the digest for an argument covers the entire port value. With `"candidate": {"port": "candidate", "pointer": "/point"}`, the digest for that argument covers only the candidate point at `/point`. Adding a cheaper alternative changes the evidence and can refute the original proposition. The computation's dependencies and the materials used for checking still pin the full input.

Each entry in `assertions[].premises` gives a `relation`, a `scope` and an `arguments` mapping from argument names to local input names. For a premise, `expect` defaults to `pass`. The planner expands premises using the adopted methods and shares subquestions bound to the same positions. At run time, Noema evaluates each proof's premises individually. It reports the requested questions in `decisions` and additional premises in `premises`. A cycle of references provides no support on its own.

For a top-level question, omit `expect` if either a positive or a negative answer settles the question.

| `decisions[].verdict` | Is the proposition true? | With `expect: "pass"` |
| --- | --- | --- |
| `pass` | Yes | Satisfied |
| `fail` | No | Unsatisfied |
| `unknown` | The evidence is insufficient. | Unproven |
| `conditional` | The answer depends on unverified conditions. | No unconditional proof |
| `conflict` | The evidence disagrees. Both sides remain on record. | Unproven |

You can also require `expect: "fail"`. Overall acceptance depends on deliveries, activities, checks, scope and conditions as well. A `completed` run can still fall short of acceptance. A method error or an unchecked output provides no basis for declaring a proposition false.

Within a project, Noema can recheck individual pieces of evidence from other branches and from runs whose overall question remains unresolved. Withdrawal blocks new executions that depend on the withdrawn evidence. Independent proofs may still support the original conclusion. When evidence conflicts, Noema retains both sides. Use `inspect(receipt=..., current=true)` to compare the evidence at the time of execution with the evidence that applies now.

## Resolving open conditions

Suppose a price lies in `[2,5]`. A counterexample at 2 is enough to refute the claim that a plan is optimal at every price in the interval. Optimality at the actual price remains unknown. A domain method can list facts to establish in `questions`. For questions with a `concept`, Noema provides draft arguments in `subgoals`.

If a checked `unknown` result supplies a `condition`, fixed `given` values and `branches`, `advance` recursively seeks evidence using the adopted methods. Each branch specifies a `verdict` and a `basis`. When a method declares only a sufficient condition, failure to meet it leaves the answer unknown. In the water allocation example, knowing whether the price is at least 3 settles the original plan's optimality. Once an action has taken place, the feasible set changes and the decision requires a new certificate.

You can also submit `observations`. Each entry includes the `question` ID from the original receipt, `source`, `role`, `respondent`, `basis`, `conditions` and `verdict`. Use the original receipt as `base` and submit any changes to operating conditions in a separate request. The record preserves the original checks and the provenance of the response. For an AI response, Noema automatically adds the question ID as a condition that still needs verification. You can retrieve the original domain judgment with `inspect`. See [Tests for conditional reasoning and withdrawal](../../tests/planning/test_inquiry.py).

## Requiring a new activity

Two separately declared activities require distinct call positions. Even if two readings are equal, the execution records two events. Multiple deliveries may refer to one named activity. Establishing statistical independence requires additional evidence.

To require a new measurement and a report based on that reading, name the activity and reference it from the delivery position.

```json
{
  "activities": [{"name":"urn:lab:fresh", "component":"urn:lab:measure",
                  "graph":"urn:lab:measure:1", "arguments":{"sample":"urn:lab:batch-7"}}],
  "requires": [{"concept":"urn:lab:Report", "derivedFromActivity":"urn:lab:fresh"}]
}
```

Both `graph` and `arguments` are optional. Use `graph` to pin the revision and `arguments` to specify which positions supply the local inputs. Planning checks the connection path. Execution checks the actual sources identified by `activities[].event` and `derivations`. An old reading cannot stand in for the new one, even if the values match. Use `requireActivity: true` when you only need the port value to come from work done in this execution. Actual physical effects require a separate check or independent observation.

[Project context](context.md) · [Verification methods and qualification](evidence-and-assessment.md) · [Matching and decisions](../../src/noema/inquiry.py) · [Public interface counterexamples](../../tests/planning/test_inquiry.py)
