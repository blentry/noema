# Process Definitions

Write a `component.json` beside its declared source files. A component names its inputs, outputs, process and claims. Compilation produces a typed `Program` from that definition and the components it explicitly calls.

## A Complete Example

This process computes a peak in millimeters, then checks the peak against a supplied limit.

```json
{
  "format": "noema.component/1",
  "id": "urn:example:peak-check",
  "version": "1.0.0",
  "title": "Peak displacement check",
  "metadata": {"aliases": ["peak-displacement", "Spitzenverschiebung"]},
  "scope": "Peak of the supplied displacement samples in mm",
  "inputs": {
    "samples": {
      "concept": "urn:example:DisplacementSamples",
      "schema": {"type": "array", "minItems": 1, "items": {"type": "number"}},
      "semantics": {"unitCode": "mm"}
    },
    "limit": {
      "concept": "urn:example:DisplacementLimit",
      "schema": {"type": "number", "minimum": 0},
      "semantics": {"unitCode": "mm"}
    }
  },
  "outputs": {
    "peak": {
      "concept": "urn:example:PeakDisplacement",
      "schema": {"type": "number"},
      "semantics": {"unitCode": "mm"},
      "binding": {"step": "measure", "pointer": "/peak_mm"}
    }
  },
  "process": [
    {
      "id": "measure",
      "op": "run",
      "effect": "pure",
      "driver": {"kind": "python", "source": "peak.py", "function": "run"},
      "inputs": {"samples": {"input": "samples"}}
    },
    {
      "id": "limit_check",
      "op": "run",
      "effect": "pure",
      "driver": {"kind": "python", "source": "check.py", "function": "run"},
      "inputs": {"report": {"step": "measure"}, "limit": {"input": "limit"}}
    }
  ],
  "claims": [
    {
      "id": "within-limit",
      "relation": "urn:example:within-limit",
      "scope": "urn:example:supplied-samples",
      "arguments": {
        "report": {"step": "measure"},
        "limit": {"input": "limit"}
      },
      "checks": ["limit_check"],
      "expected": "pass"
    }
  ]
}
```

The contents of `peak.py` are the calculation.

```python
def run(inputs, parameters):
    return {"peak_mm": max(abs(value) for value in inputs["samples"])}
```

The contents of `check.py` define the check and its basis.

```python
def run(inputs, parameters):
    peak = inputs["report"]["peak_mm"]
    limit = inputs["limit"]
    return {
        "verdict": "pass" if peak <= limit else "fail",
        "basis": "Compare the reported absolute peak with the supplied limit in mm",
        "actual": peak,
        "limit": limit,
    }
```

These two functions establish the peak and comparison for the supplied numbers. Sensor calibration and the completeness of the sampling window require their own claims and evidence.

Load and compile the definition through the Python API.

```python
from noema.components import load
from noema.compiler import compile_component

component = load("component.json")
program = compile_component(component)
```

Start the process with `inputs={"samples": [1, -3, 2], "limit": 5}` through `advance`. See the [interface guide](local-interfaces.md) for start, preview and revision requests.

## Value Bindings

| Binding | Selected value |
| --- | --- |
| `{"input":"samples"}` | A named component input. |
| `{"step":"measure"}` | The result of an earlier step. |
| `{"step":"measure","pointer":"/peak_mm"}` | A JSON Pointer within that result. |
| `{"literal":5}` | A fixed literal. |
| `{"environment":"measure"}` | The environment recorded for that step. |
| `{"item":true}` | The current item in a repetition. |
| `{"object":{"peak":{"step":"measure"}}}` | An object assembled from explicit selectors. |
| `{"array":[{"input":"limit"}]}` | An array assembled from explicit selectors. |

The empty JSON Pointer selects the whole value. Use `~0` for a literal `~` and `~1` for a literal `/` within a key.

## Operations

| `op` | Contract |
| --- | --- |
| `run` | Execute a declared Python, command or CWL `driver` using named `inputs`. |
| `call` | Invoke a selected `component` with explicit input bindings, including recursive `self` calls. |
| `ask` | Ask a typed `question` with `purpose` and an `answer` contract. |
| `switch` | Evaluate `value`, select a branch from `cases`, and expose its declared `result`. |
| `repeat` | Execute `body` within `max_iterations`, optionally over `items` or until `until`. |
| `parallel` | Execute named `branches` and expose their selected `results`. |

Step IDs are unique within their sequence. Inputs and outputs are named objects. Every output names its source through a binding.

Inputs are consumed lazily along the selected control path. A branch that is not selected needs no input values. Explicitly invalid values produce errors. JSON `null` is a supplied value, accepted only when its contract allows it. Preview follows the same binding and control rules while leaving computed results deferred.

A `run` step can declare an `output_contract`. Use its `fields` to describe values selected by JSON Pointer. The compiler can then check those explicit field contracts when connecting a result to another component. Runtime values are checked against the receiving port contract as well.

## Questions and Choices

```json
{
  "id": "calibration-policy",
  "op": "ask",
  "purpose": "choice",
  "question": "Which calibration policy should this run use?",
  "answer": {"schema": {"enum": ["factory", "field"]}},
  "basis": "Record the selected policy and the reason for using it"
}
```

`purpose` is `choice`, `fact`, `assumption` or `evidence`. A choice establishes a selected option. Facts and evidence need applicable provenance. Assumptions remain conditions on dependent results. Answers and unresolved questions stay in the ledger.

A method position uses a `call` with a typed `slot` contract. `advance` can pause at that position and return a method question. Select a candidate explicitly, then resume the same run with its exact reference.

```python
selected = api.advance(
    root, request="select-method", action="resume", run=waiting["run"],
    detail=True,
    answers=[{
        "question": method_question["id"],
        "value": {"component": method_ref},
        "source": "urn:example:author",
        "basis": "Use the selected method within the declared slot contract",
        "conditions": [],
    }],
)
```

Here `api` and `root` are from the [interface example](local-interfaces.md), `waiting` is the paused result, `method_question` is its returned method question and `method_ref` is the chosen `{id, revision}` reference. Request `detail=True` when consuming the full result programmatically.

An optional `mapping` inside `value` uses the canonical shape below. Keys are slot port names, and values are offered port names for both inputs and outputs.

```json
{
  "inputs": {"samples": "readings"},
  "outputs": {"peak": "maximum"}
}
```

Unlisted ports receive identity mappings. The completed input and output mappings must each be total bijections. Unknown names, duplicate targets, omitted unmatched ports and incompatible contracts are rejected. The mapping renames ports only. Unit or protocol transformations require declared computation. Actual child events and digests use offered names, while the parent exposes slot names.

Pure preflight rejects an incompatible selection before recording the answer. The original question remains pending. A valid selection records `method_selected`, extends and pins the Program snapshot, then invokes the method. This fills the declared slot without changing the root definition. A different choice for an already pinned position, or a new process outside the slot's contract, requires `revise`.

Selection records the chosen method. Its conditions follow each invocation, iteration and revision that retains this selection. Its scientific claims still require applicable checks and evidence for the new inputs. Definition metadata such as `metadata.reference` and `metadata.quoteconditions` preserves supplied references and quoted conditions without establishing those claims.

## Finite Comparisons

Represent a sweep as a bounded `repeat`, each trial as an explicit `call`, and the comparison as a checking step. Record the scenario, chosen option, units and thresholds as inputs. A common controller across all scenarios and a controller chosen separately for each observable scenario answer different claims. Declare and check those claims separately.

[Drivers](drivers.md) · [Evidence](evidence-and-assessment.md) · [Execution and recovery](execution-and-recovery.md)
