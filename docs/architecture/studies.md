# Reopening studies and comparing a finite set of scenarios

A single question can involve several plans, each covering part of the work. An author can extract a regular component from checked work and leave some methods open for selection. An author can also evaluate several named options in turn and check whether they cover the specified scenarios. Both uses go through the existing interfaces for goals, plans, execution, and evidence.

## Extracting a component from checked plans

`draft-component` takes exactly one of `spec`, `from_receipt`, and `from_plan`. Supply either a single plan IRI or an array of plan IRIs in execution dependency order for `from_plan`. With `from_receipt`, the extractor checks the receipt's `plans` against `records.rounds`, then reads the `selectedRoute` of each `ready` plan. Steps are numbered consecutively across rounds in plan order, starting at 0. Only explicit references using `execution` and `key` can connect materials across plans.

For example, a study first derives a model from `urn:lab:input`, then produces a report from the model and a fixed calibration value. The author wants to change the modeling method and the input while keeping the reporting algorithm and the calibration value. The examples omit the `project_root` parameter common to all tools. The first `advance` call returns the receipt IRI.

```json
{
  "from_receipt": "urn:noema:graph:receipt:example",
  "component": "urn:lab:produce-report",
  "version": "1",
  "open_facts": ["urn:lab:input"],
  "open_methods": [0]
}
```

| Parameter | What to check again when using the component |
| --- | --- |
| `open_facts` | Supply new values by position IRI. By default, the original values remain fixed. The component stores fixed internal inputs as content-addressed materials. |
| `open_methods` | Search for other methods under the same contract, starting from the outputs needed. The original relationships between arguments, required checks, and constraints still apply. |
| `open_implementations` | Keep the component and the revision of its declaration fixed and select an implementation again. Each logical obligation it covers must still match. |
| `open_steps` | Explicitly remove the specified steps and let the caller supply inputs at the boundary of the remaining workflow. Used alone, this option opens all inputs at that boundary. Required activities and steps on which proofs depend cannot be removed. |

Review `plans`, `fixed`, `recheck`, `blocked`, and `document` in the draft. The extractor prevents the same position from being both removed and rebound. Give results distinct names if they share a name across plans. The `blocked` list identifies obstacles such as conversions at the workflow boundary that the extractor cannot reconstruct directly or qualification premises that still lack support. Blocked drafts have no execution entry point. The original execution serves only as a record of where the draft came from. Review the scope of applicability, independent checks of the combined result, and qualification under the new conditions separately.

After `publish(kind="knowledge", document=...)`, other components can use the extracted component by output concept. To select a particular study explicitly, set `requiredComponent` and `requiredGraph` on the corresponding goal deliverable. You can also explicitly `adopt` the study revision in a larger goal so that the planner expands its fixed requirements with the goal. When several methods are available, choose and check the actual calls listed in the proposal.

```json
{
  "request": "new-reading",
  "given": {"urn:lab:input": 8},
  "want": [{
    "concept": "urn:lab:report",
    "requiredComponent": "urn:lab:produce-report",
    "requiredGraph": "urn:lab:produce-report:1",
    "requireActivity": true
  }]
}
```

The [extractor](../../src/noema/extraction.py) records open positions, sources, and fixed obligations in the component's `n:study`. `n:derivedPlan` identifies the original plans. The fixed portion uses ordinary `Invoke` and `Data` states and connections. The planner for the new goal handles methods left open for selection, their upstream dependencies, required activities, proof methods, and joint implementations.

During plan checking, the planner traces sources back through the actual connections. If a deliverable must derive from a named activity, the planner binds that requirement to the data key for this execution. A single implementation can meet several logical obligations in one call. The plan and receipt record only the actual calls. If an existing workflow requires particular assumptions or checks, a goal that uses it implicitly must also meet those requirements.

## Comparing a finite set of scenarios

Use `explore` to preview a question and pass the same `study` to `advance`. The example assumes that the project already has a checked model that performs pure computation. Its inputs are a preselected control parameter and a load. Its output includes an error in K. The reading `meter` is available to the decision maker when choosing an option. The scenario fact `load` is needed to evaluate the option.

```json
{
  "request": "two-loads",
  "want": ["urn:lab:performance"],
  "study": {
    "choice": "urn:lab:controller",
    "scenarios": [
      {"name": "urn:lab:low", "given": {"urn:lab:load": 1, "urn:lab:meter": 1}, "available": ["urn:lab:meter"]},
      {"name": "urn:lab:high", "given": {"urn:lab:load": 4, "urn:lab:meter": 4}, "available": ["urn:lab:meter"]}
    ],
    "options": [
      {"name": "urn:lab:first", "given": {"urn:lab:controller": 1}},
      {"name": "urn:lab:second", "given": {"urn:lab:controller": 4}}
    ],
    "depends_on": ["urn:lab:meter"],
    "metrics": [{"name": "urn:lab:error", "output": "urn:lab:performance", "pointer": "/error", "unitCode": "K", "max": 1}]
  }
}
```

Each entry in `options` binds the same named position, either to a concrete value or by reference to a checked `execution` and `key`. Declare each option only once. The common `given` values, scenario facts, and option bindings must occupy distinct positions. By default, a study compares at most three options. Set `study.limit` to change the limit explicitly. All questions share the search, step, action, and time budgets of the entire request.

[Scenario expansion](../../src/noema/studies.py) produces ordinary individual questions in declaration order, iterating over scenarios and then options. Each goal's `n:study` pins the option, the scenario, and a digest of the actual arguments. A metric's `output` names a goal position. Its `pointer` selects a numeric value, with an empty pointer denoting the output itself. Plan checking verifies the units and follows the actual connections to confirm that the metric uses the specified option. Automatic comparison runs only pure computations that can be checked independently. Both `min` and `max` are inclusive. With no bounds, the comparison retains each result and returns `null` for `verdict` without ranking the options.

| Result field | What the comparison tests |
| --- | --- |
| `shared` | A single fixed option satisfies the requirements in every specified scenario. |
| `per_scenario` | Each scenario has at least one qualifying option. It can be chosen separately for each scenario. |
| `adjustable` | Scenarios with the same observable information must share a qualifying option. The comparison takes the intersection of the qualifying sets within each information group. |

`depends_on` defaults to an empty list. It can refer only to named positions with concrete values that every scenario lists in `available`. The values at those positions determine the information groups. Even when the scenarios differ, labels assigned after the fact cannot distinguish scenarios with identical readings. The top-level `study.verdict` takes its conclusion from `adjustable`. A row stays `unknown` if it has yet to run, a check failed, its evidence is conditional, or a numeric value is missing. `remaining` lists the unverified row numbers. `accepted=true` means the comparison has been adequately verified. This includes a conclusive refutation of the existence of a shared option.

Use `inspect(receipt=..., view="records")` to review `request`, `rounds`, and `study`. Each row retains the actual plan, execution, metric values, units, and the results of checking the limits. Retrying the same request retrieves the original receipt. The conclusions apply only to the listed scenarios and options.

## Reproducing the heat pump comparison

Run the following command in the components repository with `NOEMA_RUNTIME` pointing to the directory containing the installed building simulation environment.

```sh
../noema/.venv/bin/python -B tools/compare_policies.py /tmp/policy-comparison --library /path/to/library
```

Without `--library`, the script registers the author's drafts only in the new project. It first pins the IFC content and checks the source code digests for both policies, their respective qualification cases, the implementations used to solve the problem, and the resulting trajectories. The exports for controlled reads and qualification materials are in `preparations/evidence/`. Four questions involving only pure computation retrieve the simulation trajectories by their original `execution` and `key`. They independently recompute electricity consumption and the integral of discomfort during occupied hours in 900-second steps. The comparison evidence is in `comparison/policies/evidence/` and the summary is in `comparison.json`.

| Scenario | Proportional policy, kWh / K·h | Threshold policy, kWh / K·h | Policy meeting both limits of 38.5 kWh and 18 K·h |
| --- | --- | --- | --- |
| Normal feedback | 31.355 / 20.069 | 38.016 / 12.846 | Threshold |
| Clock fault | 35.780 / 17.227 | 38.922 / 12.846 | Proportional |

Each policy qualifies in one scenario. Neither covers both. The conclusion that one can choose a qualifying policy for each scenario assumes that the scenario is known in advance. The simulation used fixed weather and a one-day window. It does not establish that real equipment can anticipate a fault or meet the limits in other weather conditions.
