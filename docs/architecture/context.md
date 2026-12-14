# Project context and goal revisions

`draft-goal` records the facts you supply for a particular question. A requirement alone cannot establish a fact. Each value in `available` belongs to a position identified by `name`, which defaults to `concept`. These keys are absolute IRIs. In this example, dispatch and settlement use the same price concept and initially have the same value. Separate names let you change either price independently.

```json
{
  "goal": "urn:plant:day1",
  "requires": ["urn:plant:Bill"],
  "available": [
    {"name":"urn:plant:dispatch", "concept":"urn:plant:Price", "value":1, "source":"Clause 3 of the contract"},
    {"name":"urn:plant:settle", "concept":"urn:plant:Price", "value":1, "valueType":"number", "min":0, "max":2}
  ],
  "assumptions": [{"name":"urn:plant:no-tax", "value":true, "source":"Assumption for this example"}]
}
```

The goal stores `n:inputValues` as an `rdf:JSON` literal. Each position with a concrete value has a `value`, a `parameter` flag and a `source`. If you omit the source, Noema records the IRI of the goal that declared the value.

A source port with only a name and a contract still appears in `missing_values`. For a historical result, Noema checks the port's `fromExecution` and `fromKey` and keeps the reference to the original delivery. The draft returns all known values in `inputs`. Once you register the goal, you can run its plan without resubmitting them.

At run time, `context.inputs` reads the values from the plan's `goalGraph`. You can omit a fixed value or resubmit it unchanged. Object key order is immaterial. Array order, numeric representation and the distinction between booleans and numbers all matter.

Only `parameter: true` allows a different value at run time. The declared value serves as the default. If you omit the type, Noema infers it from that value. A replacement must satisfy the same type, encoding and inclusive bounds for the port and its fields. A retry uses the actual inputs from the first attempt, even for parameters. Changing a parameter cannot rewrite a checkpoint.

## Branching from a previous goal

With `advance`, pass the IRI of an immutable receipt as `base` and include only the updated positions in `change`. Use `inspect(task=...)` to find the latest receipt. See [Project receipts](local-interfaces.md#project-receipts).

The planner can use checked deliveries from other studies in the project after rechecking their actual dependencies and scope. When reusing a result across studies, identify the source explicitly if the result depends on where it came from, as an external observation does. Independent observations retain distinct identities even when their values coincide.

To branch explicitly with `draft-goal`, register the original goal first. The following draft changes only the settlement price.

```json
{
  "goal":"urn:plant:day2", "revises":"urn:plant:day1", "inherit":true,
  "available":[{"name":"urn:plant:settle", "concept":"urn:plant:Price", "value":1.5}]
}
```

`revises` alone records provenance. Add `inherit: true` to carry over the previous context. The branch retains positions, sources and constraints you leave unchanged. Noema merges port attributes by position name and field attributes by JSON Pointer. It always replaces `value` in full. If a value changes without a new source, the new goal becomes its source.

`remove` lists the existing position IRIs to delete before applying updates. An unknown key is an error. To discard an old contract, remove the position and declare it again. The branch inherits omitted acceptance criteria, simulation settings, optimization objectives, decisions, activities and justifications for adopting methods. Supplying a new list of criteria, objectives, decisions, activities or adopted methods replaces the corresponding set. The goal must still require at least one delivery, decision or activity.

## Assumptions and changes

Each entry in `assumptions` identifies an assumption by `name` and records a `source` and a non-null JSON `value`. Several sources may make statements under the same name. Updating a name on a branch replaces the entire group of statements for that name. An empty array `[]` clears all assumptions.

`conflicts` lists only names for which the stated values differ. It includes fixed facts with the same name and preserves each source. Noema leaves the disagreement unresolved and treats assumptions as unverified. Each IRI in `adopt` identifies a method revision chosen for this question. Adoption alone provides no evidence of execution.

`revision.changed_inputs` and `revision.changed_requirements` compare positions. A contract covers the concept, fields, role, units, object and state, scope, relations, source bindings and activity constraints. For concrete inputs, Noema also compares the source, value and `parameter` flag. `revision.changes` distinguishes additions, removals and modifications and reports changes to acceptance criteria, assumptions and hard constraints.

The list of previous deliveries identifies candidates for rechecking. The new goal still requires a checked plan and a fresh evaluation of the evidence. Branching leaves the original graph, execution and receipts for physical operations intact.

[Goal drafting](../../src/noema/goal.py) · [Reading facts](../../src/noema/context.py) · [Context tests and counterexamples](../../tests/planning/test_context.py)
