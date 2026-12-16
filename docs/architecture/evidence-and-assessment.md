# Evidence and Assessment

## A Scoped Claim

A claim defines a `relation`, `scope` and named `arguments`. Bind each argument to the exact input or step value being judged. JSON Pointers can select a field from a larger report. The proposition digest includes those selected values, semantic requirements and assumptions.

`checks` names the process steps that supply observations. `premises` names other claims that must satisfy their expectations. `expected` defaults to `pass`. Set it to `fail` for a required refutation or `any` when either conclusive verdict answers the question. `required` determines whether the claim contributes to overall acceptance.

```json
{
  "id": "within-budget",
  "relation": "urn:example:within-budget",
  "scope": "urn:example:energy-charges-only",
  "arguments": {
    "bill": {"step": "settlement"},
    "budget": {"input": "budget"}
  },
  "checks": ["budget-check"],
  "expected": "pass",
  "required": true
}
```

The check's observation retains the actual result, event, origins, conditions and independence information. Evidence can identify the program and environment that produced it without putting those implementation identities into the proposition itself.

## Verdicts

| Verdict | Meaning |
| --- | --- |
| `pass` | The recorded evidence supports the claim in its stated scope. |
| `fail` | The recorded evidence refutes the claim in its stated scope. |
| `conditional` | A conclusion depends on unresolved conditions or assumptions. |
| `unknown` | Evidence, a required check, an argument or a premise is insufficient. |
| `conflict` | Applicable evidence supports incompatible conclusions. |

Every listed check is required. Missing, skipped or unrecognized results remain unknown. Cyclic or unsatisfied premises leave a visible limit. Multiple copies of the same proof do not constitute independent support. Opposing applicable proofs remain visible together.

Checkers can return a boolean or a verdict report. A report can include `verdict`, `basis`, `conditions` and domain-specific values. Conditions on a passing or failing observation keep its conclusion conditional until adequately supported.

## Status and Acceptance

`status="completed"` means the process finished. The `acceptance` object evaluates required claim expectations and records `satisfied`, `violated`, `conditional`, `unknown` and `conflict` groups. `accepted` is true for satisfied expectations, false for a conclusive violation, and null while unresolved conditions or conflicts prevent acceptance.

A case designed to demonstrate a counterexample can expect `fail`. Correctly establishing that failure satisfies that expectation. An optional descriptive claim uses `required=false` and retains its actual verdict without imposing a passing acceptance requirement.

For a report that contains a domain verdict, bind `result` to that verdict using a step selector and pointer. The listed checks must establish the report's validity before the evaluator uses its conclusion. For example, a verified water allocation report can refute optimality over an interval while leaving optimality at the actual price unknown.

## Independence and Sources

Independence is a claim-specific property with a stated basis. Identify the subject calculation, reference method, shared raw inputs, separately produced results and scope of comparison. A second filename or invocation of the same algorithm is insufficient to establish independent scientific support.

An independent reference can share the original observations while independently deriving the checked quantity. A program that consumes the subject's answer as its reference needs a different justification. Preserve the programs, bindings, reference provenance and actual check events.

Distinguish source evidence from method selection. Choosing a solver records a decision. A factual observation, adopted assumption or proposed evidence carries its own source and limitations. A simulated observation remains simulated through reuse and exchange.

Caller-supplied `sources` preserve a provenance declaration and its conditions. A source name alone supplies no scientific verification. Claims about acquisition, identity or authenticity need their own applicable observations and checks.

`metadata.reference` and `metadata.quoteconditions` preserve cited sources and quoted conditions as supplied. They retain their stated limitations. Scientific support still depends on applicable observations, checks and premises.

## Current Reassessment

`operate(operation="recheck")` takes a `run`, optional `additional` citations and optional `withdrawn` identities. An additional citation is `{run, support}`, where `support` is the `evidence.support_identity` of a recorded finding in the cited run. The evaluator rebuilds that support from its recorded events and materials, checks proposition identity and requires matching simulation mode. Imported reference or evidence materials become active only through an applicable, explicit assessment.

The result contains `then`, `now`, `changes`, `integrity` and `reexecuted=false`. It preserves the original findings and appends a `judgment_rechecked` event. No component or checker is executed. Missing, changed or withdrawn support remains visible in the current result. `inspect(current=true)` uses the same reassessment and includes it under `current`.

## Qualification

Qualification runs declared fixed cases against the exact component revision. Check the original request, additional inputs, reference, tolerances, scientific basis, outputs and checker behavior. Preserve actual oracle calculations and reference-sensitivity checks where the method requires them.

Each case supplies `id`, `inputs`, `basis` and a `checker` driver. `checker_inputs` can select a declared input or use `{"output":"peak"}` to select the returned peak. The case's `expected_outcome` is `pass` by default or `fail` for an expected acceptance violation. The case checker must return true in either case. A descriptive field inside a verified report may itself be `unknown`.

A manifest, successful publication or a count of cases cannot establish qualification. Read the resulting run records and claim findings. Qualification supports the cases and environment actually tested. Wider application needs its own evidence.
